#!/usr/bin/env python3
"""Read-only AWS sandbox preflight. Run with the sandbox's assumed role."""

import argparse
import re

import botocore.session
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

PUBLIC_BLOCKS = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
ROLE = re.compile(r"arn:aws:iam::([0-9]{12}):role/([A-Za-z0-9_+=,.@-]{1,64})")
REGION = re.compile(r"[a-z]{2}(?:-[a-z]+)+-[1-9][0-9]?")
KEY_ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
BUCKET = re.compile(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]")


class PreflightRejected(Exception):
    pass


def verify(sts, s3, role_arn, region, state_bucket, flow_logs_bucket, kms_key_arn):
    role = ROLE.fullmatch(role_arn)
    if not role or not REGION.fullmatch(region):
        raise PreflightRejected("expected a standard AWS sandbox role ARN and region")
    account, role_name = role.groups()
    if not all(BUCKET.fullmatch(name) for name in (state_bucket, flow_logs_bucket)) or state_bucket == flow_logs_bucket:
        raise PreflightRejected("state and flow logs require two distinct bucket names")
    if not re.fullmatch(rf"arn:aws:kms:{re.escape(region)}:{account}:key/{KEY_ID}", kms_key_arn):
        raise PreflightRejected("state KMS key must be in the sandbox account and region")

    caller = sts.get_caller_identity()
    expected = f"arn:aws:sts::{account}:assumed-role/{role_name}/"
    if caller.get("Account") != account or not caller.get("Arn", "").startswith(expected):
        raise PreflightRejected("STS caller is not the expected sandbox role")

    for label, bucket in (("state", state_bucket), ("flow logs", flow_logs_bucket)):
        target = {"Bucket": bucket, "ExpectedBucketOwner": account}
        location = s3.get_bucket_location(**target).get("LocationConstraint")
        location = {None: "us-east-1", "EU": "eu-west-1"}.get(location, location)
        if location != region:
            raise PreflightRejected(f"{label} bucket region mismatch")
        public = s3.get_public_access_block(**target).get("PublicAccessBlockConfiguration", {})
        try:
            policy = s3.get_bucket_policy_status(**target).get("PolicyStatus", {})
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "NoSuchBucketPolicy":
                raise
            policy = {"IsPublic": False}
        if not all(public.get(flag) is True for flag in PUBLIC_BLOCKS) or policy.get("IsPublic") is not False:
            raise PreflightRejected(f"{label} bucket public access settings are not verified")
        rules = s3.get_bucket_encryption(**target)["ServerSideEncryptionConfiguration"]["Rules"]
        defaults = [rule["ApplyServerSideEncryptionByDefault"] for rule in rules]
        if label == "state":
            if s3.get_bucket_versioning(**target).get("Status") != "Enabled":
                raise PreflightRejected("state bucket versioning is not enabled")
            if len(defaults) != 1 or defaults[0].get("SSEAlgorithm") != "aws:kms" or defaults[0].get("KMSMasterKeyID") != kms_key_arn:
                raise PreflightRejected("state bucket encryption does not match the expected KMS key")
        elif len(defaults) != 1 or defaults[0].get("SSEAlgorithm") not in {"AES256", "aws:kms"}:
            raise PreflightRejected("flow logs bucket encryption is not verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role-arn", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--state-bucket", required=True)
    parser.add_argument("--flow-logs-bucket", required=True)
    parser.add_argument("--kms-key-arn", required=True)
    args = parser.parse_args()
    session = botocore.session.get_session()
    config = Config(connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 2})
    try:
        verify(
            session.create_client("sts", region_name=args.region, config=config),
            session.create_client("s3", region_name=args.region, config=config),
            args.role_arn, args.region, args.state_bucket, args.flow_logs_bucket, args.kms_key_arn,
        )
    except PreflightRejected as error:
        parser.exit(1, f"Rejected: {error}\n")
    except ClientError as error:
        # Operation names are SDK constants. Avoid logging AWS response bodies.
        parser.exit(1, f"Rejected: AWS operation {error.operation_name} failed\n")
    except (BotoCoreError, KeyError, TypeError, ValueError):
        parser.exit(1, "Rejected: credentials, connection, or AWS response unavailable\n")
    print("AWS sandbox role, region, bucket access, encryption and state versioning verified")


if __name__ == "__main__":
    main()
