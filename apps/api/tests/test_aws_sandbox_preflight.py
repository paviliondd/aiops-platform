import importlib.util
from pathlib import Path

import botocore.session
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/aws_sandbox_preflight.py"
SPEC = importlib.util.spec_from_file_location("aws_sandbox_preflight", SCRIPT)
preflight = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(preflight)

ACCOUNT = "111122223333"
REGION = "ap-southeast-2"
KEY = f"arn:aws:kms:{REGION}:{ACCOUNT}:key/00000000-0000-0000-0000-000000000000"
STATE = "test-state-bucket"
FLOW = "test-flow-bucket"


@pytest.fixture
def clients(monkeypatch):
    values = {
        "ACCOUNT_ID": ACCOUNT, "REGION": REGION, "STATE_KMS_KEY_ARN": KEY,
        "PREFLIGHT_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/aiops-sandbox-preflight",
        "STATE_BUCKET": STATE, "FLOW_LOGS_BUCKET": FLOW,
    }
    for key, value in values.items():
        monkeypatch.setenv("AWS_SANDBOX_" + key, value)
    session = botocore.session.get_session()
    aws_clients = {
        name: session.create_client(name, region_name=REGION,
                                    aws_access_key_id="synthetic", aws_secret_access_key="synthetic")
        for name in ("sts", "s3", "kms")
    }

    class StubSession:
        def create_client(self, name, *, region_name):
            assert region_name == REGION
            return aws_clients[name]

    monkeypatch.setattr(botocore.session, "get_session", StubSession)
    return {name: Stubber(client) for name, client in aws_clients.items()}


def identity(sts, role="aiops-sandbox-preflight"):
    sts.add_response("get_caller_identity", {
        "Account": ACCOUNT,
        "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/{role}/session",
    }, {})


def test_preflight_binds_every_bucket_read_to_the_sandbox_account(clients):
    sts, s3, kms = (clients[name] for name in ("sts", "s3", "kms"))
    identity(sts)
    for name in (STATE, FLOW):
        params = {"Bucket": name, "ExpectedBucketOwner": ACCOUNT}
        s3.add_response("get_bucket_location", {"LocationConstraint": REGION}, params)
        s3.add_response("get_public_access_block", {"PublicAccessBlockConfiguration": {
            flag: True for flag in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
        }}, params)
        s3.add_response("get_bucket_ownership_controls",
                        {"OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}}, params)
        s3.add_client_error("get_bucket_policy_status", service_error_code="NoSuchBucketPolicy", expected_params=params)
        encryption = ({"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": KEY} if name == STATE
                      else {"SSEAlgorithm": "AES256"})
        s3.add_response("get_bucket_encryption", {"ServerSideEncryptionConfiguration": {
            "Rules": [{"ApplyServerSideEncryptionByDefault": encryption}],
        }}, params)
        if name == STATE:
            s3.add_response("get_bucket_versioning", {"Status": "Enabled"}, params)
    kms.add_response("get_key_rotation_status", {"KeyRotationEnabled": True}, {"KeyId": KEY})
    with sts, s3, kms:
        preflight.check()
    for stub in clients.values():
        stub.assert_no_pending_responses()


def test_preflight_fails_closed_on_wrong_bucket_owner(clients):
    sts, s3 = clients["sts"], clients["s3"]
    identity(sts)
    s3.add_client_error("get_bucket_location", service_error_code="AccessDenied", http_status_code=403,
                        expected_params={"Bucket": STATE, "ExpectedBucketOwner": ACCOUNT})
    with sts, s3, pytest.raises(ClientError, match="AccessDenied"):
        preflight.check()
    s3.assert_no_pending_responses()


def test_preflight_refuses_a_different_role_before_bucket_reads(clients):
    sts = clients["sts"]
    identity(sts, role="other-role")
    with sts, clients["s3"], pytest.raises(ValueError, match="not using"):
        preflight.check()
