import io
import json
import shutil
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.iac_catalog import ROOT, catalog
from app.main import app
from .helpers import bearer, make_token


def test_catalog_refuses_missing_manifest_and_wildcard(tmp_path):
    shutil.copytree(ROOT, tmp_path, dirs_exist_ok=True)
    path = tmp_path / "aws" / "private-network" / "manifest.yaml"
    document = json.loads(path.read_text())
    document["permissions"] = ["ec2:*"]
    path.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="wildcard"):
        catalog(tmp_path)
    path.unlink()
    with pytest.raises(ValueError, match="missing"):
        catalog(tmp_path)


def test_catalog_access_and_zip_are_bound_to_source():
    client = TestClient(app)
    path = "/api/iac/templates"
    assert client.get(path).status_code == 401
    viewer = bearer(make_token(["viewer"]))
    operator = bearer(make_token(["operator"]))
    response = client.get(path, headers=viewer)
    assert response.status_code == 200
    assert {item["provider"] for item in response.json()["items"]} == {"aws", "azure", "gcp"}
    aws = client.get(path + "/aws/private-network", headers=viewer).json()
    assert "resource \"aws_vpc\"" in aws["files"]["main.tf"]
    export = path + "/aws/private-network/export"
    body = {"digest": aws["digest"], "parameters": {"name": "network-lab", "cidr": "10.31.0.0/16"}}
    assert client.post(export, headers=viewer, json=body).status_code == 403
    assert client.post(export, headers=operator, json={**body, "digest": "0" * 64}).status_code == 409
    response = client.post(export, headers=operator, json=body)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    with ZipFile(io.BytesIO(response.content)) as bundle:
        assert set(bundle.namelist()) == {*aws["files"], "terraform.tfvars.json"}
        variables = json.loads(bundle.read("terraform.tfvars.json"))
        assert variables == {"name": "network-lab", "cidr": "10.31.0.0/16", "region": "ap-southeast-1"}
        assert bundle.read("main.tf").decode() == aws["files"]["main.tf"]


@pytest.mark.parametrize("parameters", [
    {"name": "${file(\"/etc/passwd\")}"}, {"cidr": "8.8.0.0/16"}, {"cidr": "10.0.0.1/16"},
    {"region": "bad"}, {"backend": "secret"}, {"name": 1},
])
def test_iac_export_validates_parameters(parameters):
    template = catalog()["aws", "private-network"]
    response = TestClient(app).post("/api/iac/templates/aws/private-network/export",
        headers=bearer(make_token(["operator"])), json={"digest": template.digest, "parameters": parameters})
    assert response.status_code == 422
