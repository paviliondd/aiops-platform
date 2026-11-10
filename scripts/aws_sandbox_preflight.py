#!/usr/bin/env python3
"""Read-only verification of the AIOps AWS sandbox prerequisites."""

from __future__ import annotations

import os
import re
import sys

import botocore.session
from botocore.exceptions import BotoCoreError, ClientError


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Required environment variable is missing: {name}")
    return value


def check() -> None:
    account_id = required("AWS_SANDBOX_ACCOUNT_ID")
    role_arn = required("AWS_SANDBOX_PREFLIGHT_ROLE_ARN")
    region = required("AWS_SANDBOX_REGION")
    state_bucket = required("AWS_SANDBOX_STATE_BUCKET")
    flow_bucket = required("AWS_SANDBOX_FLOW_LOGS_BUCKET")
    key_arn = required("AWS_SANDBOX_STATE_KMS_KEY_ARN")
    if not re.fullmatch(r"[0-9]{12}", account_id):
        raise ValueError("AWS_SANDBOX_ACCOUNT_ID must contain exactly 12 digits")
    if state_bucket == flow_bucket:
        raise ValueError("State and flow logs must use separate buckets")
    if not role_arn.startswith(f"arn:aws:iam::{account_id}:role/"):
        raise ValueError("Preflight role ARN must belong to the configured account")
    expected_role_name = role_arn.rsplit("/", 1)[-1]
    if expected_role_name != "aiops-sandbox-preflight":
        raise ValueError("Configured role must be aiops-sandbox-preflight")
    if not key_arn.startswith(f"arn:aws:kms:{region}:{account_id}:key/"):
        raise ValueError("State KMS key ARN must match the configured account and region")

    session = botocore.session.get_session()
    sts = session.create_client("sts", region_name=region)
    identity = sts.get_caller_identity()
    if identity["Account"] != account_id:
        raise ValueError("AWS caller account does not match AWS_SANDBOX_ACCOUNT_ID")
    expected = f"arn:aws:sts::{account_id}:assumed-role/{expected_role_name}/"
    if not identity["Arn"].startswith(expected) or identity["Arn"] == expected:
        raise ValueError("AWS caller is not using the aiops-sandbox-preflight role")

    s3 = session.create_client("s3", region_name=region)
    for name, is_state in ((state_bucket, True), (flow_bucket, False)):
        bucket = {"Bucket": name, "ExpectedBucketOwner": account_id}
        location = s3.get_bucket_location(**bucket).get("LocationConstraint")
        bucket_region = {None: "us-east-1", "EU": "eu-west-1"}.get(location, location)
        if bucket_region != region:
            raise ValueError(f"Bucket {name} is in {bucket_region}, expected {region}")

        block = s3.get_public_access_block(**bucket)["PublicAccessBlockConfiguration"]
        public_flags = (
            "BlockPublicAcls",
            "IgnorePublicAcls",
            "BlockPublicPolicy",
            "RestrictPublicBuckets",
        )
        if not all(block.get(flag) is True for flag in public_flags):
            raise ValueError(f"Bucket {name} must enable all four Block Public Access flags")

        ownership = s3.get_bucket_ownership_controls(**bucket)["OwnershipControls"]
        if not any(rule.get("ObjectOwnership") == "BucketOwnerEnforced" for rule in ownership["Rules"]):
            raise ValueError(f"Bucket {name} must use BucketOwnerEnforced ownership")

        try:
            policy_status = s3.get_bucket_policy_status(**bucket)["PolicyStatus"]
            if policy_status.get("IsPublic") is not False:
                raise ValueError(f"Bucket {name} policy is public or could not be verified")
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "NoSuchBucketPolicy":
                raise

        encryption = s3.get_bucket_encryption(**bucket)["ServerSideEncryptionConfiguration"]["Rules"]
        algorithms = {
            rule.get("ApplyServerSideEncryptionByDefault", {}).get("SSEAlgorithm")
            for rule in encryption
        }
        if not algorithms or not algorithms.issubset({"aws:kms", "AES256"}):
            raise ValueError(f"Bucket {name} has unsupported or missing default encryption")
        if is_state:
            if algorithms != {"aws:kms"}:
                raise ValueError("State bucket must use the configured customer managed KMS key")
            configured_key = encryption[0]["ApplyServerSideEncryptionByDefault"].get("KMSMasterKeyID")
            if configured_key != key_arn:
                raise ValueError("State bucket default KMS key does not match AWS_SANDBOX_STATE_KMS_KEY_ARN")
            versioning = s3.get_bucket_versioning(**bucket)
            if versioning.get("Status") != "Enabled":
                raise ValueError("State bucket versioning must be Enabled")

    kms = session.create_client("kms", region_name=region)
    rotation = kms.get_key_rotation_status(KeyId=key_arn)
    if rotation.get("KeyRotationEnabled") is not True:
        raise ValueError("State KMS key automatic rotation must be enabled")

    print("AWS sandbox role, region, bucket access, encryption and state versioning verified")


if __name__ == "__main__":
    try:
        check()
    except (ValueError, BotoCoreError, ClientError) as exc:
        print(f"AWS sandbox preflight failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
