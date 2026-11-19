from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


CHART = Path(__file__).resolve().parents[3] / "deploy/helm/aiops-community"
HELM = shutil.which("helm")
pytestmark = pytest.mark.skipif(HELM is None, reason="Install Helm to test the Community chart")
BASE = [
    "images.api=example.invalid/api:fixture", "images.web=example.invalid/web:fixture",
    "runtime.connectionSecret=fixture-connections", "runtime.opaUrl=http://opa:8181",
    "runtime.oidcIssuer=https://auth.example.invalid/realms/aiops",
    "runtime.oidcJwksUrl=https://auth.example.invalid/realms/aiops/protocol/openid-connect/certs",
    "runtime.webOrigin=https://web.example.invalid",
]
AWS = ["awsFinOps.enabled=true", "awsFinOps.billingScopesSecret=fixture-scopes"]
READER = ["reader.enabled=true", "reader.namespace=workloads"]


def render(*values):
    flags = [arg for value in [*BASE, *values] for arg in ("--set", value)]
    return subprocess.run(
        [HELM, "template", "demo", str(CHART), "--namespace", "aiops", *flags],
        capture_output=True, text=True, check=False,
    )


def manifests(*values):
    result = render(*values)
    assert result.returncode == 0, result.stderr
    return {(doc["kind"], doc["metadata"]["name"]): doc for doc in yaml.safe_load_all(result.stdout) if doc}


@pytest.mark.parametrize("reader", [False, True])
def test_aws_identity_is_scoped_to_api(reader):
    documents = manifests(*AWS, *(READER if reader else []))
    api = documents["Deployment", "demo-api"]["spec"]["template"]["spec"]
    web = documents["Deployment", "demo-web"]["spec"]["template"]["spec"]
    assert api["serviceAccountName"] == "demo-finops"
    assert not api["automountServiceAccountToken"]
    assert not web.get("volumes")
    assert not documents["ServiceAccount", "demo-finops"]["automountServiceAccountToken"]
    volumes = {item["name"]: item for item in api["volumes"]}
    assert volumes["aws-finops-identity"]["projected"]["sources"] == [{
        "serviceAccountToken": {"path": "token", "audience": "sts.amazonaws.com", "expirationSeconds": 900}
    }]
    env = {item["name"]: item for item in api["containers"][0]["env"]}
    assert env["AWS_BILLING_SCOPES"]["valueFrom"]["secretKeyRef"] == {
        "name": "fixture-scopes", "key": "AWS_BILLING_SCOPES"
    }
    assert env["AWS_COST_TRANSPORT_ENABLED"]["value"] == "true"
    assert env["AWS_COST_TOKEN_FILE"]["value"] == "/run/aiops/aws-finops/token"
    if reader:
        collector = documents["Deployment", "demo-collector"]["spec"]["template"]["spec"]
        assert collector["serviceAccountName"] == "demo-reader"
        assert [volume["name"] for volume in collector["volumes"]] == ["kubernetes-reader"]
        assert {subject["name"] for subject in documents["RoleBinding", "demo-reader"]["subjects"]} == {
            "demo-finops", "demo-reader"
        }
    else:
        assert ("RoleBinding", "demo-reader") not in documents
        assert ("Deployment", "demo-collector") not in documents


def test_aws_disabled_omits_identity():
    documents = manifests(*READER)
    assert ("ServiceAccount", "demo-finops") not in documents
    api = documents["Deployment", "demo-api"]["spec"]["template"]["spec"]
    assert api["serviceAccountName"] == "demo-reader"
    assert [volume["name"] for volume in api["volumes"]] == ["kubernetes-reader"]


@pytest.mark.parametrize(("values", "message"), [
    (["awsFinOps.enabled=true"], "awsFinOps.billingScopesSecret is required"),
    ([*AWS, "awsFinOps.dailyLimit=0"], "awsFinOps.dailyLimit must be an integer"),
    ([*AWS, "awsFinOps.dailyLimit=11"], "awsFinOps.dailyLimit must be an integer"),
])
def test_aws_rejects_missing_secret_or_invalid_quota(values, message):
    result = render(*values)
    assert result.returncode != 0
    assert message in result.stderr


def test_public_web_endpoints_are_only_passed_to_web():
    docs = manifests(*READER, "web.publicApiUrl=https://api.example.invalid",
                     "web.keycloakUrl=https://auth.example.invalid",
                     "web.keycloakRealm=community", "web.keycloakClientId=demo-web")
    for component in ("api", "collector", "web"):
        spec = docs["Deployment", f"demo-{component}"]["spec"]["template"]["spec"]
        public = {item["name"]: item["value"] for item in spec["containers"][0]["env"]
                  if item["name"].startswith("AIOPS_PUBLIC_")}
        assert public == ({
            "AIOPS_PUBLIC_API_URL": "https://api.example.invalid",
            "AIOPS_PUBLIC_KEYCLOAK_URL": "https://auth.example.invalid",
            "AIOPS_PUBLIC_KEYCLOAK_REALM": "community",
            "AIOPS_PUBLIC_KEYCLOAK_CLIENT_ID": "demo-web",
        } if component == "web" else {})
