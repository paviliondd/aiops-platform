"""Bounded AWS calls using an explicitly mounted workload identity."""
import json
from datetime import datetime, timezone
from pathlib import Path
import re
from time import monotonic
from xml.etree import ElementTree

import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

from .aws_costs import BillingScope, CostContractError

STS_URL = "https://sts.us-east-1.amazonaws.com/"
COST_URL = "https://ce.us-east-1.amazonaws.com/"
STS_NAMESPACE = {"sts": "https://sts.amazonaws.com/doc/2011-06-15/"}


def _identity_token(path: str) -> str:
    try:
        file = Path(path)
        if not file.is_absolute() or not file.is_file():
            raise ValueError()
        with file.open("rb") as source:
            token = source.read(20_001).decode("ascii").strip()
        if len(token) > 20_000 or not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, re.ASCII):
            raise ValueError()
        return token
    except (OSError, ValueError):
        raise CostContractError("aws_identity_unavailable") from None


def _response(client: httpx.Client, url: str, limit: int, **kwargs) -> bytes:
    deadline = monotonic() + 10
    try:
        with client.stream("POST", url, **kwargs) as response:
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise CostContractError("aws_response_limit")
            output = bytearray()
            for part in response.iter_bytes():
                if len(output) + len(part) > limit or monotonic() > deadline:
                    raise CostContractError("aws_response_limit")
                output.extend(part)
        return bytes(output)
    except httpx.HTTPError:
        raise CostContractError("aws_provider_unavailable") from None


def _credentials(raw: bytes, role_arn: str) -> Credentials:
    try:
        xml = raw.decode("utf-8")
        if "<!" in xml:
            raise ValueError()
        result = ElementTree.fromstring(xml).find("sts:AssumeRoleWithWebIdentityResult", STS_NAMESPACE)
        if result is None:
            raise ValueError()
        arn = result.findtext("sts:AssumedRoleUser/sts:Arn", namespaces=STS_NAMESPACE)
        account = role_arn.split(":")[4]
        role = role_arn.rsplit("/", 1)[1]
        if arn != f"arn:aws:sts::{account}:assumed-role/{role}/aiops-finops":
            raise ValueError()
        values = result.find("sts:Credentials", STS_NAMESPACE)
        if values is None:
            raise ValueError()
        expires = datetime.fromisoformat(values.findtext("sts:Expiration", namespaces=STS_NAMESPACE))
        remaining = (expires - datetime.now(timezone.utc)).total_seconds()
        if not 30 < remaining <= 930:
            raise ValueError()
        access, secret, token = [
            values.findtext(f"sts:{name}", namespaces=STS_NAMESPACE)
            for name in ("AccessKeyId", "SecretAccessKey", "SessionToken")
        ]
        if not all(value and len(value) <= 10_000 and value.isascii() and value.isprintable()
                   and not any(char.isspace() for char in value) for value in (access, secret, token)):
            raise ValueError()
        return Credentials(access, secret, token)
    except (ElementTree.ParseError, UnicodeError, TypeError, ValueError):
        raise CostContractError("aws_invalid_role_session") from None


def fetch_costs(scope: BillingScope, request: dict, token_file: str, *, transport=None) -> dict:
    token = _identity_token(token_file)
    # The session policy restricts this session even if its parent role grants more.
    with httpx.Client(timeout=5, trust_env=False, follow_redirects=False, transport=transport,
                      headers={"Accept-Encoding": "identity"}) as client:
        raw = _response(client, STS_URL, 32_768, data={
            "Action": "AssumeRoleWithWebIdentity", "Version": "2011-06-15",
            "RoleArn": scope.reader_role_arn, "RoleSessionName": "aiops-finops",
            "DurationSeconds": "900", "WebIdentityToken": token,
            "Policy": json.dumps(scope.read_policy(), separators=(",", ":")),
        })
        credentials = _credentials(raw, scope.reader_role_arn)
        signed = AWSRequest(method="POST", url=COST_URL, data=json.dumps(request).encode("utf-8"),
                            headers={"Content-Type": "application/x-amz-json-1.1",
                                     "X-Amz-Target": "AWSInsightsIndexService.GetCostAndUsage"})
        SigV4Auth(credentials, "ce", "us-east-1").add_auth(signed)
        raw = _response(client, COST_URL, 524_288, headers=dict(signed.headers), content=signed.body)
    try:
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (ValueError, RecursionError):
        raise CostContractError("invalid_cost_response") from None
