import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/verify_iac_plan.py"
spec = importlib.util.spec_from_file_location("verify_iac_plan", SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def checkov_report(*, passed=1, failed=0, skipped=0, parsing_errors=()):
    return json.dumps({"check_type": "terraform_plan", "results": {
        "passed_checks": [{}] * passed, "failed_checks": [{}] * failed,
        "skipped_checks": [{}] * skipped, "parsing_errors": list(parsing_errors),
    }}).encode()


def test_modified_plan_is_rejected_before_terraform(monkeypatch, tmp_path):
    plan = tmp_path / "original.tfplan"
    plan.write_bytes(b"replaced")
    approved = hashlib.sha256(b"approved").hexdigest()
    monkeypatch.setattr(guard.subprocess, "run", lambda *args, **kwargs: pytest.fail("ran Terraform"))
    with pytest.raises(guard.PlanRejected, match="mismatch"):
        guard.verify(plan, approved, tmp_path, tmp_path / "policy.rego")


@pytest.mark.parametrize("decision", [b"true\n", b"false\n", b"undefined\n"])
def test_verifier_uses_the_digest_matched_copy_and_requires_explicit_allow(decision, monkeypatch, tmp_path):
    monkeypatch.setenv("CKV_SKIP_CHECK", "CKV2_AWS_11")
    monkeypatch.setenv("BC_API_KEY", "synthetic-key")
    (tmp_path / ".checkov.yml").write_text("soft-fail: true\n")
    original = b"approved plan content"
    plan = tmp_path / "original.tfplan"
    plan.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()

    def run(argv, **kwargs):
        if argv[0] == "terraform":
            plan.write_bytes(b"mutated after approval verification")
            assert Path(argv[-1]).read_bytes() == original
            kwargs["stdout"].write(b'{"format_version":"1.2","resource_changes":[]}')
        elif argv[0] == "opa":
            assert argv[0] == "opa"
            assert Path(argv[argv.index("--input") + 1]).is_file()
        else:
            assert argv[:4] == ["checkov", "--framework", "terraform_plan", "--file"]
            config = Path(argv[argv.index("--config-file") + 1])
            assert kwargs["cwd"] == config.parent != tmp_path
            assert json.loads(config.read_text()) == {}
            assert "CKV_SKIP_CHECK" not in kwargs["env"] and "BC_API_KEY" not in kwargs["env"]
            kwargs["stdout"].write(checkov_report())
        return subprocess.CompletedProcess(argv, 0, stdout=decision)

    monkeypatch.setattr(guard.subprocess, "run", run)
    if decision == b"true\n":
        assert guard.verify(plan, digest, tmp_path, tmp_path / "policy.rego") == digest
    else:
        with pytest.raises(guard.PlanRejected, match="policy denied"):
            guard.verify(plan, digest, tmp_path, tmp_path / "policy.rego")


@pytest.mark.parametrize(
    ("report", "error"),
    [
        (checkov_report(passed=0, failed=1), "findings denied"),
        (checkov_report(passed=0), "scanned no checks"),
        (checkov_report(skipped=1), "skipped checks"),
        (checkov_report(parsing_errors=["/workspace/plan.json"]), "parsing errors"),
        (b'{"unexpected":true}', "invalid Checkov report"),
    ],
)
def test_checkov_rejects_findings_empty_and_malformed_reports(report, error, monkeypatch, tmp_path):
    original = b"approved plan"
    plan = tmp_path / "plan.tfplan"
    plan.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()

    def run(argv, **kwargs):
        if argv[0] == "terraform":
            kwargs["stdout"].write(b'{"format_version":"1.2","resource_changes":[]}')
        elif argv[0] == "opa":
            return subprocess.CompletedProcess(argv, 0, stdout=b"true\n")
        else:
            kwargs["stdout"].write(report)
        return subprocess.CompletedProcess(argv, 0, stdout=b"")

    monkeypatch.setattr(guard.subprocess, "run", run)
    with pytest.raises(guard.PlanRejected, match=error):
        guard.verify(plan, digest, tmp_path, tmp_path / "policy.rego")


def cost_plan():
    return {"planned_values": {"root_module": {"resources": [
        {"address": "aws_vpc.private", "mode": "managed"},
    ]}}}


def cost_report(amount="12.00001"):
    return {
        "version": "0.2", "currency": "USD", "totalMonthlyCost": amount,
        "summary": {"totalDetectedResources": 1, "totalSupportedResources": 1, "totalUnsupportedResources": 0,
                    "totalNoPriceResources": 0, "totalUsageBasedResources": 0},
        "projects": [{"breakdown": {"totalMonthlyCost": amount, "resources": [
            {"name": "aws_vpc.private", "monthlyCost": amount,
             "costComponents": [{"priceNotFound": False, "monthlyCost": amount}]},
        ]}}],
    }


@pytest.mark.parametrize("issue", ["currency", "no_price", "usage", "wrong_resource", "component", "total", "empty"])
def test_budget_rejects_missing_or_unreconciled_costs(issue):
    report = cost_report()
    resource = report["projects"][0]["breakdown"]["resources"][0]
    if issue == "currency":
        report["currency"] = "EUR"
    elif issue == "no_price":
        report["summary"]["totalNoPriceResources"] = 1
    elif issue == "usage":
        report["summary"]["totalUsageBasedResources"] = 1
    elif issue == "wrong_resource":
        resource["name"] = "aws_vpc.another"
    elif issue == "component":
        resource["costComponents"][0]["priceNotFound"] = True
    elif issue == "total":
        resource["monthlyCost"] = "0"
    else:
        report["projects"] = []
    with pytest.raises(guard.PlanRejected):
        guard.monthly_estimate(report, cost_plan())


@pytest.mark.parametrize(("max_usd", "decision"), [("12.01", b"true"), ("12.00", b"false")])
def test_budget_uses_checked_plan_projection_and_rounds_up(monkeypatch, tmp_path, max_usd, decision):
    monkeypatch.setenv("HTTPS_PROXY", "http://egress-proxy:3128")
    monkeypatch.setenv("INFRACOST_API_KEY", "synthetic-cost-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "must-not-reach-infracost")
    monkeypatch.setenv("INFRACOST_PRICING_API_ENDPOINT", "https://untrusted.example")
    plan = tmp_path / "approved.tfplan"
    plan.write_bytes(b"bound plan")
    digest = hashlib.sha256(plan.read_bytes()).hexdigest()
    calls = []

    def run(argv, **kwargs):
        calls.append(argv[0])
        if argv[0] == "terraform":
            kwargs["stdout"].write(json.dumps(cost_plan()).encode())
        elif argv[0] == "checkov":
            kwargs["stdout"].write(checkov_report())
        elif argv[0] == "infracost":
            assert json.loads(Path(argv[argv.index("--path") + 1]).read_text()) == cost_plan()
            assert "AWS_SECRET_ACCESS_KEY" not in kwargs["env"]
            assert "INFRACOST_PRICING_API_ENDPOINT" not in kwargs["env"]
            assert kwargs["env"]["INFRACOST_ENABLE_CLOUD_UPLOAD"] == "false"
            kwargs["stdout"].write(json.dumps(cost_report()).encode())
        elif argv[-1] == "data.aiops.iac_budget.allow":
            payload = json.loads(Path(argv[argv.index("--input") + 1]).read_text())
            assert payload == {"estimated_cents": 1201, "budget_cents": 1201 if max_usd == "12.01" else 1200}
            return subprocess.CompletedProcess(argv, 0, stdout=decision)
        return subprocess.CompletedProcess(argv, 0, stdout=b"true")

    monkeypatch.setattr(guard.subprocess, "run", run)
    args = (plan, digest, tmp_path, tmp_path / "policy.rego", max_usd)
    if decision == b"true":
        assert guard.inspect_plan(*args) == (digest, 1201)
    else:
        with pytest.raises(guard.PlanRejected, match="monthly budget denied"):
            guard.inspect_plan(*args)
    assert calls == ["terraform", "opa", "checkov", "infracost", "opa"]


def test_budget_requires_key_and_proxy(monkeypatch, tmp_path):
    monkeypatch.delenv("INFRACOST_API_KEY", raising=False)
    monkeypatch.setattr(guard.subprocess, "run", lambda *args, **kwargs: pytest.fail("ran Infracost without a key"))
    with pytest.raises(guard.PlanRejected, match="sandbox egress proxy unavailable"):
        guard.verify_budget(tmp_path, tmp_path / "plan.json", cost_plan(), 100)
