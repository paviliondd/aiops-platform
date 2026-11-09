import importlib.util
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/verify_aws_sandbox.py"
spec = importlib.util.spec_from_file_location("verify_aws_sandbox", SCRIPT)
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)

ACCOUNT = "111122223333"
REGION = "ap-southeast-1"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/aiops-sandbox-preflight"
KEY = f"arn:aws:kms:{REGION}:{ACCOUNT}:key/00000000-0000-0000-0000-000000000000"
STATE, LOGS = "private-test-state", "private-test-flow"


class Sts:
    role = "aiops-sandbox-preflight"

    def get_caller_identity(self):
        return {"Account": ACCOUNT, "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/{self.role}/session"}


class S3:
    region = REGION
    block = True
    public = False
    policy_error = None
    version = "Enabled"
    key = KEY

    def __getattribute__(self, name):
        method = super().__getattribute__(name)
        if not name.startswith("get_bucket_") and name != "get_public_access_block":
            return method

        def checked(Bucket, ExpectedBucketOwner):
            assert ExpectedBucketOwner == ACCOUNT
            assert Bucket in {STATE, LOGS}
            return method(Bucket)

        return checked

    def get_bucket_location(self, bucket):
        return {"LocationConstraint": self.region}

    def get_public_access_block(self, bucket):
        return {"PublicAccessBlockConfiguration": dict.fromkeys(preflight.PUBLIC_BLOCKS, self.block)}

    def get_bucket_policy_status(self, bucket):
        if self.policy_error:
            raise ClientError({"Error": {"Code": self.policy_error}}, "GetBucketPolicyStatus")
        return {"PolicyStatus": {"IsPublic": self.public}}

    def get_bucket_encryption(self, bucket):
        default = {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": self.key} if bucket == STATE else {"SSEAlgorithm": "AES256"}
        return {"ServerSideEncryptionConfiguration": {"Rules": [{"ApplyServerSideEncryptionByDefault": default}]}}

    def get_bucket_versioning(self, bucket):
        return {"Status": self.version}


def test_preflight_accepts_expected_role_and_private_buckets():
    preflight.verify(Sts(), S3(), ROLE, REGION, STATE, LOGS, KEY)


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("role", "different-role", "STS caller"),
    ("region", "us-east-2", "region mismatch"),
    ("block", False, "public access"),
    ("public", True, "public access"),
    ("version", "Suspended", "versioning"),
    ("key", "other-key", "KMS key"),
])
def test_preflight_rejects_wrong_identity_or_bucket_settings(field, value, reason):
    sts, s3 = Sts(), S3()
    setattr(sts if field == "role" else s3, field, value)
    with pytest.raises(preflight.PreflightRejected, match=reason):
        preflight.verify(sts, s3, ROLE, REGION, STATE, LOGS, KEY)


def test_preflight_rejects_reusing_state_bucket_for_logs():
    with pytest.raises(preflight.PreflightRejected, match="distinct"):
        preflight.verify(Sts(), S3(), ROLE, REGION, STATE, STATE, KEY)


def test_preflight_accepts_missing_bucket_policy_but_not_access_denied():
    s3 = S3()
    s3.policy_error = "NoSuchBucketPolicy"
    preflight.verify(Sts(), s3, ROLE, REGION, STATE, LOGS, KEY)
    s3.policy_error = "AccessDenied"
    with pytest.raises(ClientError):
        preflight.verify(Sts(), s3, ROLE, REGION, STATE, LOGS, KEY)
