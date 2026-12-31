"""The role guide: who may use the role and what it may do are two documents, and neither is wider than needed."""
import json

import pytest
from fastapi.testclient import TestClient

from app import aws_setup, aws_watch, main
from app.aws_setup import Setup

from .fakes import auth

ACCOUNT = "111122223333"


def actions(document): return [a for s in document["Statement"] if s["Effect"] == "Allow" for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"])]


@pytest.mark.parametrize("values", [{}, {"external_id": "aiops-7f2b91c4"}, {"method": "base_role"}, {"method": "web_identity", "issuer": "oidc.eks.ap-southeast-1.amazonaws.com/id/ABC"}, {"purpose": "deploy"}])
def test_each_document_is_what_its_place_in_aws_expects(values):
    found = aws_setup.guide(Setup(account_id=ACCOUNT, **values))
    assert aws_setup.looks_like(found["trust"]) == "trust" and aws_setup.looks_like(found["permissions"]) == "permissions"
    # A trust policy without a principal, or with a resource, is what AWS refuses in the editor.
    assert all("Principal" in s and "Resource" not in s for s in found["trust"]["Statement"])
    assert all("Principal" not in s and "Resource" in s for s in found["permissions"]["Statement"])
    assert "*" not in json.dumps(found["trust"]) and ":root" not in json.dumps(found["trust"])
    # AWS counts a managed policy without spaces; more than this is refused.
    assert len(json.dumps(found["permissions"], separators=(",", ":"))) < 6144


def test_the_read_role_gets_exactly_the_reading_policy_and_the_key_may_only_use_the_role():
    found = aws_setup.guide(Setup(account_id=ACCOUNT, external_id="aiops-7f2b91c4"))
    assert found["permissions"] == aws_watch.policy() and found["role_arn"] == f"arn:aws:iam::{ACCOUNT}:role/aiops-reader"
    assert found["assume"]["Statement"] == [{"Effect": "Allow", "Action": "sts:AssumeRole", "Resource": found["role_arn"]}]
    assert found["trust"]["Statement"][0]["Condition"]["StringEquals"]["sts:ExternalId"] == "aiops-7f2b91c4"
    for text in (found["trust"], found["permissions"], found["assume"]): assert json.dumps(text, indent=2) in found["commands"]


def test_the_deploy_role_cannot_widen_itself():
    s = Setup(account_id=ACCOUNT, purpose="deploy", prefix="team")
    policy = aws_setup.deploy_policy(s)
    assert "*" not in actions(policy) and "iam:*" not in actions(policy) and not {"iam:CreateUser", "iam:CreateAccessKey", "iam:CreatePolicyVersion", "iam:DeleteRolePermissionsBoundary"} & set(actions(policy))
    for statement in policy["Statement"]:
        listed = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
        if statement["Effect"] == "Deny": assert f"arn:aws:iam::{ACCOUNT}:role/aiops-*" in statement["Resource"]
        elif any(a.startswith("iam:") and not a.startswith(("iam:Get", "iam:List")) for a in listed):
            assert all("/team-*" in r or "aws-service-role" in r for r in ([statement["Resource"]] if isinstance(statement["Resource"], str) else statement["Resource"]))
        if {"iam:CreateRole", "iam:AttachRolePolicy"} & set(listed): assert statement["Condition"]["StringEquals"]["iam:PermissionsBoundary"].endswith("policy/aiops-boundary")
    assert "iam:*" in next(s for s in aws_setup.boundary(s)["Statement"] if s["Effect"] == "Deny")["Action"]


@pytest.mark.parametrize("change", [{"account_id": "123"}, {"account_id": "1" * 12, "user": "a'; rm -rf /"}, {"account_id": "1" * 12, "method": "web_identity"}, {"account_id": "1" * 12, "region": "mars"},
                                    {"account_id": "1" * 12, "external_id": "short"}, {"account_id": "1" * 12, "purpose": "deploy", "prefix": "aiops"}, {"account_id": "1" * 12, "issuer": "a$(id)"}])
def test_values_that_could_end_the_quoting_or_open_the_role_are_refused(change):
    with pytest.raises(ValueError): Setup(**change)


def test_the_route_answers_and_refuses():
    api = TestClient(main.app)
    ok = api.post("/api/aws/setup", headers=auth(), json={"account_id": ACCOUNT})
    assert ok.status_code == 200 and ok.json()["user"] == "aiops"
    assert api.post("/api/aws/setup", headers=auth(), json={"account_id": "x"}).status_code == 422
    assert api.post("/api/aws/setup", json={"account_id": ACCOUNT}).status_code == 401
