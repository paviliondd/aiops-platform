"""Request -> design -> Terraform. Real `terraform test` and Checkov runs over the same output live in CI."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app.audit import AuditService, InMemoryAuditStore
from app.deps import get_audit_service, get_llm_gateway
from app.iac_architect import ArchitectError, Architecture, Compute, Database, LoadBalancer, facts, limits, lost_facts, normalize, parse
from app.iac_bundle import ACCEPTED, build, inspect
from app.llm import LLMError
from app.main import app
from .helpers import bearer, make_token

PROMPT = "tạo 2 EC2 trên 2 AZ có ALB chuẩn least privillage"


def test_the_owners_example_becomes_two_servers_in_two_zones_behind_a_public_https_balancer():
    result = build(parse(PROMPT))
    plan, files = result["plan"], result["files"]
    assert (plan["provider"], plan["zones"], plan["compute"]["count"], plan["compute"]["kind"], plan["load_balancer"]["scheme"]) == ("aws", 2, 2, "vm", "public")
    text = "\n".join(files.values())
    assert "referenced_security_group_id = aws_security_group.lb.id" in files["load_balancer.tf"]
    assert 'http_tokens                 = "required"' in text and "associate_public_ip_address = false" in text
    assert json.loads(files["terraform.tfvars.json"])["app_count"] == 2
    assert result["missing_inputs"] == ["certificate_arn"] and not result["not_covered"] and result["scan"]["passed"]
    assert not re.search(r"from_port\s*=\s*22\b", text)


@pytest.mark.parametrize("text,expected", [
    ("Create three t3.medium servers across 3 AZs with an internal load balancer", dict(count=3, zones=3, machine_type="t3.medium", load_balancer="internal", kind="vm")),
    ("hai máy chủ và một database MySQL ở Singapore, không cần load balancer", dict(count=2, database="mysql", region="ap-southeast-1", removed=["load_balancer"])),
    ("ECS Fargate từ 2 đến 6 container, Redis, S3, SQS, production", dict(kind="container", count=2, max_count=6, cache=True, storage=True, queue=True, environment="production")),
    ("GKE cluster with 3 nodes in asia-southeast1", dict(provider="gcp", kind="kubernetes", count=3, region="asia-southeast1")),
    ("AKS 2 node, PostgreSQL", dict(provider="azure", kind="kubernetes", count=2, database="postgres")),
    ("VPC 10.60.0.0/16 tên payment-prod, 2 ec2 cổng 9000, domain shop.example.com", dict(cidr="10.60.0.0/16", name="payment-prod", port=9000, domain="shop.example.com")),
])
def test_facts_are_read_from_vietnamese_and_english(text, expected):
    found = facts(text)
    assert {key: found.get(key) for key in expected} == expected


@pytest.mark.parametrize("text,label", [("thêm Lambda và API Gateway", "Functions (Lambda)"), ("EC2 with a Kafka cluster", "Event streaming"), ("2 máy chủ Windows", "Windows servers")])
def test_what_cannot_be_generated_is_reported(text, label):
    assert label in facts(text)["unsupported"]
    assert any(label in item["en"] for item in build(parse("2 ec2, " + text))["not_covered"])


def test_a_follow_up_changes_only_what_it_mentions():
    first = parse(PROMPT + " tên shop, production")
    second = parse("thêm PostgreSQL và Redis", base=first)
    assert second.database and second.cache and second.compute == first.compute and second.name == "shop" and second.environment == "production"
    third = parse("bỏ load balancer", base=second)
    assert third.load_balancer is None and third.database


def test_nothing_recognisable_is_refused():
    with pytest.raises(ArchitectError, match="iac_request_not_understood"):
        parse("xin chào bạn khỏe không")


@pytest.mark.parametrize("change,code", [
    (dict(cidr="8.8.0.0/16"), "iac_cidr_invalid"), (dict(cidr="10.0.0.0/28"), "iac_cidr_invalid"), (dict(cidr="x"), "iac_cidr_invalid"), (dict(region='eu"}\n'), "iac_region_invalid"),
    (dict(compute=Compute(machine_type='t3.small"'), ), "iac_machine_type_invalid"), (dict(load_balancer=LoadBalancer()), "iac_load_balancer_needs_compute"),
    (dict(compute=Compute(), load_balancer=LoadBalancer(domain="a b.com")), "iac_domain_invalid"),
])
def test_unsafe_or_impossible_values_are_refused(change, code):
    with pytest.raises(ArchitectError, match=code):
        normalize(Architecture(**change))


def test_corrections_are_never_silent():
    plan, notes = normalize(Architecture(zones=1, compute=Compute(port=80), load_balancer=LoadBalancer(scheme="internal", waf=True)))
    assert plan.zones == 2 and plan.compute.port == 8080 and plan.load_balancer.waf is False
    assert len(notes) == 4 and all(note["vi"] and note["en"] for note in notes)


def test_a_model_answer_that_drops_a_requirement_is_noticed():
    plan = parse(PROMPT)
    assert lost_facts(PROMPT, plan) == []
    plan.compute.count = 3
    plan.load_balancer = None
    assert {item.split(":")[0] for item in lost_facts(PROMPT, plan)} == {"count", "load_balancer"}


FULL = dict(name="shop", compute=Compute(), database=Database(), cache=True, storage=True, queue=True)


@pytest.mark.parametrize("provider", ["aws", "azure", "gcp"])
@pytest.mark.parametrize("environment", ["dev", "production"])
@pytest.mark.parametrize("kind", ["vm", "container", "kubernetes"])
def test_every_combination_is_complete_and_passes_the_rules(provider, environment, kind):
    result = build(Architecture(**{**FULL, "provider": provider, "environment": environment, "compute": Compute(kind=kind, max_count=5), "load_balancer": LoadBalancer(domain="shop.example.com")}))
    assert result["scan"] == {"passed": True, "findings": [], "files_checked": len(result["files"])}
    assert not any("#if" in text or "__" in text.replace("__init__", "") for text in result["files"].values())
    code = "\n".join(text for name, text in result["files"].items() if name.endswith(".tf") and "/" not in name)
    declared, used = set(re.findall(r'^variable "(\w+)"', code, re.M)), set(re.findall(r"\bvar\.(\w+)", code))
    assert used <= declared
    given = set(json.loads(result["files"]["terraform.tfvars.json"])) | set(result["missing_inputs"])
    assert given <= declared and declared - given <= {"permissions_boundary", "kubernetes_version"}
    assert set(re.findall(r"\blocal\.(\w+)", code)) <= set(re.findall(r"^  (\w+)\s*=", code, re.M))
    assert result["cost"]["monthly_usd"] > 0 and result["controls"]
    if provider == "aws":
        roles = code.count('resource "aws_iam_role" ')
        assert roles and code.count("= var.permissions_boundary") == roles


def test_production_is_stricter_and_costs_more():
    dev, prod = (build(Architecture(**{**FULL, "environment": env})) for env in ("dev", "production"))
    assert prod["plan"]["database"]["multi_zone"] and not dev["plan"]["database"]["multi_zone"]
    assert prod["cost"]["monthly_usd"] > dev["cost"]["monthly_usd"]


def test_an_unknown_price_is_listed_instead_of_guessed():
    result = build(Architecture(compute=Compute(machine_type="x9g.4xlarge")))
    assert "x9g.4xlarge" in result["cost"]["unpriced"][0]["en"]


def test_limits_of_a_cloud_are_reported():
    plan = Architecture(provider="azure", compute=Compute(), load_balancer=LoadBalancer(scheme="internal"), database=Database(engine="mysql"))
    assert len(limits(plan)) == 2 and plan.load_balancer is None and plan.database is None


def test_every_accepted_finding_has_a_reason():
    assert all(len(reason) > 9 for group in ACCEPTED.values() for reason in group.values())


GOOD = build(Architecture(**{**FULL, "load_balancer": LoadBalancer()}))["files"]


@pytest.mark.parametrize("file,old,new,code", [
    ("application.tf", "associate_public_ip_address = false", "associate_public_ip_address = true", "public_exposure"),
    ("application.tf", 'http_tokens                 = "required"', 'http_tokens = "optional"', "imds_v1"),
    ("database.tf", "publicly_accessible    = false", "publicly_accessible = true", "public_exposure"),
    ("database.tf", "storage_encrypted     = true", "storage_encrypted = false", "protection_disabled"),
    ("database.tf", "manage_master_user_password         = true", 'password = "hunter2hunter2"', "secret_in_file"),
    ("load_balancer.tf", "from_port         = 443\n  to_port           = 443", "from_port = 0\n  to_port = 65535", "open_port"),
    ("network.tf", "tags   = { Name = \"${var.name}-default-locked\" }", 'ingress {\n    cidr_blocks = ["0.0.0.0/0"]\n  }', "open_port"),
    ("main.tf", "locals {", 'resource "null_resource" "x" {\n  provisioner "local-exec" {\n    command = "id"\n  }\n}\nlocals {', "runs_commands"),
    ("main.tf", "locals {", "# checkov:skip=CKV_AWS_1\nlocals {", "scanner_disabled"),
    ("storage.tf", '["s3:ListBucket"]', '["*"]', "wildcard_access"),
    ("main.tf", "locals {", 'locals {\n  key = "AKIA' + "ABCDEFGHIJKLMNOP" + '"', "secret_in_file"),
])
def test_an_edit_that_weakens_security_is_caught(file, old, new, code):
    assert old in GOOD[file]
    report = inspect({**GOOD, file: GOOD[file].replace(old, new, 1)})
    assert not report["passed"] and code in {item["code"] for item in report["findings"]}


def test_a_gcp_firewall_opened_to_the_internet_is_caught():
    files = build(Architecture(provider="gcp", compute=Compute()))["files"]
    assert inspect(files)["passed"]
    files["application.tf"] = files["application.tf"].replace('["35.235.240.0/20"]', '["0.0.0.0/0"]')
    assert [item["code"] for item in inspect(files)["findings"]] == ["open_port"]


# ---------------------------------------------------------------- API
class Gateway:
    def __init__(self, *answers): self.answers, self.prompts = list(answers), []

    def complete(self, **kwargs):
        self.prompts.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception): raise answer
        return {"text": answer}


@pytest.fixture
def api():
    audit = AuditService(InMemoryAuditStore())
    app.dependency_overrides[get_audit_service] = lambda: audit
    client = TestClient(app)

    def call(path, body, gateway=None, role="operator"):
        app.dependency_overrides[get_llm_gateway] = lambda: gateway or Gateway(LLMError("not_configured", "", 503))
        return client.post(path, headers=bearer(make_token([role], sub="iac-user")), json=body)

    call.audit = audit
    yield call
    app.dependency_overrides.clear()


def test_generation_works_without_an_ai_provider(api):
    result = api("/api/iac/generate", {"request": PROMPT})
    assert result.status_code == 200 and result.json()["source"] == "rules"
    assert api("/api/iac/generate", {"request": PROMPT}, role="viewer").status_code == 403
    assert api("/api/iac/generate", {"request": "xin chào bạn"}).json()["detail"]["code"] == "not_configured"


def test_the_model_answer_is_used_only_when_it_keeps_the_request(api):
    good = parse(PROMPT)
    bad = good.model_copy(deep=True)
    bad.compute.count = 5
    gateway = Gateway(bad.model_dump_json(), "Here it is: " + good.model_dump_json())
    result = api("/api/iac/generate", {"request": PROMPT}, gateway).json()
    assert result["source"] == "ai" and result["plan"]["compute"]["count"] == 2
    assert "the request says 2" in gateway.prompts[1]["prompt"]
    stubborn = Gateway(bad.model_dump_json(), "rm -rf /")
    result = api("/api/iac/generate", {"request": PROMPT}, stubborn).json()
    assert result["source"] == "rules" and result["plan"]["compute"]["count"] == 2


def test_inputs_are_filled_in_without_reaching_the_model(api):
    first = api("/api/iac/generate", {"request": PROMPT}).json()
    arn = "arn:aws:acm:ap-southeast-1:123456789012:certificate/12345678-1234-1234-1234-123456789012"
    gateway = Gateway()
    second = api("/api/iac/generate", {"previous": first["plan"], "parameters": {"certificate_arn": arn}}, gateway).json()
    assert second["missing_inputs"] == [] and arn in second["files"]["terraform.tfvars.json"] and not gateway.prompts
    assert second["plan"] == first["plan"]


@pytest.mark.parametrize("body,code", [
    ({"request": "2 ec2 password=SuperSecret123"}, "iac_sensitive_input"),
    ({"request": PROMPT, "parameters": {"certificate_arn": "ghp_" + "a" * 36}}, "iac_sensitive_input"),
    ({"request": ""}, "iac_request_not_understood"),
    ({"request": "2 ec2 cidr 8.8.0.0/16"}, "iac_cidr_invalid"),
])
def test_refused_requests_are_explained_and_audited(api, body, code):
    result = api("/api/iac/generate", body)
    assert result.status_code == 422 and result.json()["detail"]["code"] == code
    assert [entry.action for entry in api.audit.store.list(5)] == ["iac.generate_rejected"]


def test_export_checks_edits_and_paths(api):
    files = api("/api/iac/generate", {"request": PROMPT}).json()["files"]
    ok = api("/api/iac/generate/export", {"slug": "app", "files": files})
    assert ok.status_code == 200 and ok.content[:2] == b"PK"
    weak = {**files, "application.tf": files["application.tf"].replace("associate_public_ip_address = false", "associate_public_ip_address = true")}
    refused = api("/api/iac/generate/export", {"slug": "app", "files": weak})
    assert refused.status_code == 422 and refused.json()["detail"]["findings"][0]["file"] == "application.tf"
    assert api("/api/iac/generate/check", {"slug": "app", "files": weak}).json()["passed"] is False
    for path in ("../main.tf", "/etc/passwd", "a/../../b.tf", "bootstrap/../x.tf"):
        assert api("/api/iac/generate/export", {"slug": "app", "files": {path: "x"}}).status_code == 422
