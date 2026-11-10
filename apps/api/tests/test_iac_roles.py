import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.iac_catalog import Manifest, Template
from app.iac_roles import RoleScopeRequest, render_template_role
from app.main import app
from .helpers import bearer, make_token

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/render_iac_role.py"
SPEC = importlib.util.spec_from_file_location("render_iac_role", SCRIPT)
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


def test_role_endpoint_requires_operator_and_produces_distinct_zero_wildcard_roles():
    client = TestClient(app)
    viewer = bearer(make_token(["viewer"]))
    operator = bearer(make_token(["operator"]))

    aws_scope = {
        "tenant": "team-a",
        "environment": "dev",
        "project": "core-net",
        "name": "lab-vpc",
        "account": "111122223333",
        "region": "ap-southeast-1",
    }
    assert client.post("/api/iac/templates/aws/private-network/role", headers=viewer, json=aws_scope).status_code == 403

    aws_res = client.post("/api/iac/templates/aws/private-network/role", headers=operator, json=aws_scope)
    assert aws_res.status_code == 200
    assert aws_res.headers["cache-control"] == "no-store"
    aws_body = aws_res.json()
    assert aws_body["role_name"] == "aiops-team-a-dev-core-net-aws-private-network"
    assert aws_body["resources"] == ["arn:aws:ec2:ap-southeast-1:111122223333:vpc/lab-vpc"]
    assert all("*" not in action for action in aws_body["actions"])
    assert all("*" not in res for res in aws_body["resources"])

    azure_res = client.post(
        "/api/iac/templates/azure/private-network/role",
        headers=operator,
        json={
            "tenant": "team-a",
            "environment": "staging",
            "project": "core-net",
            "name": "lab-vnet",
            "subscription_id": "00000000-1111-2222-3333-444444444444",
            "resource_group": "rg-network",
        },
    )
    assert azure_res.status_code == 200
    azure_body = azure_res.json()
    assert azure_body["role_name"] == "aiops-team-a-staging-core-net-azure-private-network"
    assert azure_body["role_name"] != aws_body["role_name"]

    gcp_res = client.post(
        "/api/iac/templates/gcp/private-network/role",
        headers=operator,
        json={
            "tenant": "team-a",
            "environment": "dev",
            "project": "core-net",
            "name": "lab-vpc",
            "project_id": "aiops-sandbox-01",
        },
    )
    assert gcp_res.status_code == 200
    gcp_body = gcp_res.json()
    assert gcp_body["role_name"] == "aiops-team-a-dev-core-net-gcp-private-network"
    assert gcp_body["resources"] == ["//compute.googleapis.com/projects/aiops-sandbox-01/global/networks/lab-vpc"]


@pytest.mark.parametrize(
    ("provider", "payload"),
    [
        ("aws", {"tenant": "team-a", "environment": "production", "project": "core-net", "name": "lab-vpc", "account": "111122223333", "region": "ap-southeast-1"}),
        ("aws", {"tenant": "team-a", "environment": "dev", "project": "core-net", "name": "lab-vpc", "account": "bad-account", "region": "ap-southeast-1"}),
        ("aws", {"tenant": "team-a", "environment": "dev", "project": "core-net", "name": "lab-vpc", "account": "111122223333", "region": "us-gov-west-1"}),
        ("azure", {"tenant": "team-a", "environment": "dev", "project": "core-net", "name": "lab-vnet", "subscription_id": "not-a-uuid", "resource_group": "rg-net"}),
        ("gcp", {"tenant": "team-a", "environment": "dev", "project": "core-net", "name": "lab-vpc", "project_id": "bad"}),
    ],
)
def test_role_endpoint_rejects_invalid_or_production_scopes(provider, payload):
    client = TestClient(app)
    operator = bearer(make_token(["operator"]))
    res = client.post(f"/api/iac/templates/{provider}/private-network/role", headers=operator, json=payload)
    assert res.status_code == 422


def test_render_template_role_rejects_tampered_permissions():
    manifest = Manifest(
        version="1.0.0",
        title="Tampered",
        description="Tampered template",
        parameters={"name": "aiops-private"},
        permissions=["ec2:CreateVpc"],
        resource_types=["aws_vpc"],
    )
    object.__setattr__(manifest, "permissions", ["ec2:*"])
    template = Template(provider="aws", slug="private-network", manifest=manifest, files={})
    scope = RoleScopeRequest(
        tenant="team-a",
        environment="dev",
        project="core-net",
        name="lab-vpc",
        account="111122223333",
        region="ap-southeast-1",
    )
    with pytest.raises(ValueError, match="wildcard"):
        render_template_role(template, scope)


def test_cli_render_verifies_aws_template():
    bundle = cli.render(
        "aws",
        "private-network",
        {
            "tenant": "team-a",
            "environment": "dev",
            "project": "core-net",
            "name": "lab-vpc",
            "account": "111122223333",
            "region": "ap-southeast-1",
        },
    )
    assert bundle["role_name"] == "aiops-team-a-dev-core-net-aws-private-network"
    assert "ec2:CreateFlowLogs" in bundle["actions"]
