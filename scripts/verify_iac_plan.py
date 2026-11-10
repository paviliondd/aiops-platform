#!/usr/bin/env python3
"""Check a Terraform binary plan in an isolated, initialized workspace."""

import argparse
import hashlib
import hmac
import json
import os
import re
import subprocess
import tempfile
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

PLAN_LIMIT = 32 * 1024 * 1024
JSON_LIMIT = 4 * 1024 * 1024
REPORT_LIMIT = 1024 * 1024
BUDGET_POLICY = Path(__file__).resolve().parents[1] / "packages/policies/iac_budget.rego"


class PlanRejected(Exception):
    pass


def read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as file:
        value = file.read(limit + 1)
    if not value or len(value) > limit:
        raise PlanRejected("invalid artifact size")
    return value


def verify(plan: Path, expected_sha256: str, workspace: Path, policy: Path) -> str:
    return inspect_plan(plan, expected_sha256, workspace, policy)[0]


def inspect_plan(plan: Path, expected_sha256: str, workspace: Path, policy: Path,
                 max_monthly_usd: str | None = None) -> tuple[str, int | None]:
    budget = usd(max_monthly_usd) if max_monthly_usd is not None else None
    if budget is not None and budget * 100 != (budget * 100).to_integral_value():
        raise PlanRejected("budget requires whole cents")
    if not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise PlanRejected("invalid expected SHA-256")
    binary = read_bounded(plan, PLAN_LIMIT)
    digest = hashlib.sha256(binary).hexdigest()
    if not hmac.compare_digest(digest, expected_sha256):
        raise PlanRejected("plan SHA-256 mismatch")

    # The caller mounts the workspace read-only. Private temporary files bind
    # Terraform and OPA to the same bytes and keep raw output out of logs.
    with tempfile.TemporaryDirectory(prefix="aiops-plan-") as directory:
        work = Path(directory)
        snapshot = work / "verified.tfplan"
        snapshot.write_bytes(binary)
        snapshot.chmod(0o400)
        projection = work / "plan.json"
        with projection.open("wb") as output:
            subprocess.run(["terraform", "show", "-json", str(snapshot)], cwd=workspace,
                           stdout=output, stderr=subprocess.DEVNULL, check=True, timeout=60)
        document = json.loads(read_bounded(projection, JSON_LIMIT))
        policy_input = work / "opa-input.json"
        policy_input.write_text(json.dumps({"plan": document}), encoding="utf-8")
        result = subprocess.run(
            ["opa", "eval", "--format", "raw", "--data", str(policy.resolve()),
             "--input", str(policy_input), "data.aiops.iac_plan.allow"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=10,
        )
        if result.stdout.strip() != b"true":
            raise PlanRejected("plan policy denied")

        # Checkov receives only Terraform's JSON projection of the same
        # digest-verified plan. Isolate scanner settings and credentials.
        scanner_config = work / "checkov.yml"
        scanner_config.write_text("{}\n", encoding="utf-8")
        report_path = work / "checkov-report.json"
        with report_path.open("wb") as report:
            subprocess.run(
                ["checkov", "--framework", "terraform_plan", "--file", str(projection),
                 "--output", "json", "--config-file", str(scanner_config),
                 "--skip-download", "--skip-results-upload"],
                cwd=work, env={"PATH": os.environ.get("PATH", os.defpath), "HOME": str(work), "TMPDIR": str(work)},
                stdout=report, stderr=subprocess.DEVNULL,
                check=True, timeout=60,
            )
        report = json.loads(read_bounded(report_path, REPORT_LIMIT))
        if not isinstance(report, dict) or report.get("check_type") != "terraform_plan":
            raise PlanRejected("invalid Checkov report")
        results = report.get("results")
        if not isinstance(results, dict) or not isinstance(results.get("parsing_errors"), list):
            raise PlanRejected("invalid Checkov report")
        if results["parsing_errors"]:
            raise PlanRejected("Checkov parsing errors")
        passed = results.get("passed_checks")
        failed = results.get("failed_checks")
        skipped = results.get("skipped_checks")
        if not isinstance(passed, list) or not isinstance(failed, list) or not isinstance(skipped, list):
            raise PlanRejected("invalid Checkov report")
        if not passed and not failed and not skipped:
            raise PlanRejected("Checkov scanned no checks")
        if skipped:
            raise PlanRejected("Checkov skipped checks")
        if failed:
            raise PlanRejected("Checkov findings denied plan")
        if budget is not None:
            estimate = verify_budget(work, projection, document, int(budget * 100))
            return digest, estimate
    return digest, None


def usd(value) -> Decimal:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,18})?", value):
        raise PlanRejected("missing or invalid USD amount")
    return Decimal(value)


def monthly_estimate(report, plan) -> Decimal:
    try:
        if report["version"] != "0.2" or report["currency"] != "USD":
            raise PlanRejected("unsupported Infracost report or currency")
        project, = report["projects"]
        breakdown = project["breakdown"]
        planned = plan["planned_values"]["root_module"]["resources"]
        expected = {item["address"] for item in planned if item["mode"] == "managed"}
        resources = breakdown["resources"]
        reported = {resource["name"] for resource in resources}
        if not expected or reported != expected or len(resources) != len(expected):
            raise PlanRejected("incomplete Infracost resource coverage")
        summary = report["summary"]
        counts = {
            "totalDetectedResources": len(expected), "totalSupportedResources": len(expected),
            "totalUnsupportedResources": 0, "totalNoPriceResources": 0, "totalUsageBasedResources": 0,
        }
        if any(type(summary[key]) is not int or summary[key] != value for key, value in counts.items()):
            raise PlanRejected("unsupported or unpriced Infracost resources")
        total = usd(report["totalMonthlyCost"])
        if total != usd(breakdown["totalMonthlyCost"]) or total != sum(usd(r["monthlyCost"]) for r in resources):
            raise PlanRejected("inconsistent Infracost totals")
        for resource in resources:
            nodes, components = [resource], []
            while nodes:
                node = nodes.pop()
                components.extend(node.get("costComponents", []))
                nodes.extend(node.get("subresources", []))
            if not components or any(c["priceNotFound"] is not False or c.get("usageBased", False) for c in components):
                raise PlanRejected("unpriced or usage-based cost components")
            if sum(usd(c["monthlyCost"]) for c in components) != usd(resource["monthlyCost"]):
                raise PlanRejected("inconsistent Infracost component costs")
        return total
    except (AttributeError, KeyError, TypeError, ValueError):
        raise PlanRejected("invalid Infracost report") from None


def verify_budget(work: Path, projection: Path, plan, budget_cents: int) -> int:
    key = os.environ.get("INFRACOST_API_KEY")
    proxy = os.environ.get("HTTPS_PROXY")
    if not key or not proxy or not re.fullmatch(r"http://[a-z0-9][a-z0-9.-]*:[0-9]{1,5}", proxy):
        raise PlanRejected("Infracost key or sandbox egress proxy unavailable")
    report = work / "infracost.json"
    env = {
        "PATH": os.environ.get("PATH", os.defpath), "HOME": str(work), "TMPDIR": str(work),
        "INFRACOST_API_KEY": key, "INFRACOST_CURRENCY": "USD",
        "INFRACOST_ENABLE_CLOUD": "false", "INFRACOST_ENABLE_CLOUD_UPLOAD": "false",
        "INFRACOST_DISABLE_ENVFILE": "true", "INFRACOST_SKIP_UPDATE_CHECK": "true", "HTTPS_PROXY": proxy,
    }
    with report.open("wb") as output:
        subprocess.run(
            ["infracost", "breakdown", "--path", str(projection), "--format", "json"],
            cwd=work, env=env, stdout=output, stderr=subprocess.DEVNULL, check=True, timeout=60,
        )
    estimate = monthly_estimate(json.loads(read_bounded(report, REPORT_LIMIT)), plan)
    # Round the estimate up to cents so fractional cents cannot bypass the ceiling.
    cents = int((estimate * 100).to_integral_value(rounding=ROUND_CEILING))
    policy_input = work / "budget-input.json"
    policy_input.write_text(json.dumps({"estimated_cents": cents, "budget_cents": budget_cents}), encoding="utf-8")
    result = subprocess.run(
        ["opa", "eval", "--format", "raw", "--data", str(BUDGET_POLICY),
         "--input", str(policy_input), "data.aiops.iac_budget.allow"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=10,
    )
    if result.stdout.strip() != b"true":
        raise PlanRejected(f"monthly budget denied (USD {cents / 100:.2f} estimate)")
    return cents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("expected_sha256")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--max-monthly-usd", help="Enforce the reviewed monthly budget using Infracost")
    args = parser.parse_args()
    try:
        digest, estimate = inspect_plan(args.plan, args.expected_sha256, args.workspace, args.policy, args.max_monthly_usd)
    except PlanRejected as error:
        parser.exit(1, f"Rejected: {error}\n")
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "Rejected: plan inspection unavailable\n")
    print(f"Verified SHA-256: {digest}")
    if estimate is not None:
        print(f"Estimated monthly cost (USD): {estimate / 100:.2f}")


if __name__ == "__main__":
    main()
