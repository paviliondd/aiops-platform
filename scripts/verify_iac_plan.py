#!/usr/bin/env python3
"""Check a Terraform binary plan in an isolated, initialized workspace."""

import argparse
import hashlib
import hmac
import json
import re
import subprocess
import tempfile
from pathlib import Path

PLAN_LIMIT = 32 * 1024 * 1024
JSON_LIMIT = 4 * 1024 * 1024


class PlanRejected(Exception):
    pass


def read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as file:
        value = file.read(limit + 1)
    if not value or len(value) > limit:
        raise PlanRejected("invalid artifact size")
    return value


def verify(plan: Path, expected_sha256: str, workspace: Path, policy: Path) -> str:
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
        scan_path = work / "checkov.json"
        with scan_path.open("wb") as output:
            scan = subprocess.run(
                ["checkov", "--file", str(projection), "--framework", "terraform_plan",
                 "--skip-download", "--output", "json"],
                cwd=work, stdout=output, stderr=subprocess.DEVNULL, check=False, timeout=90,
            )
        if scan.returncode != 0:
            raise PlanRejected("plan security scan did not pass")
        report = json.loads(read_bounded(scan_path, JSON_LIMIT))
        summary = report.get("summary") if isinstance(report, dict) else None
        if not isinstance(summary, dict) or not all(
            type(summary.get(key)) is int for key in ("passed", "failed", "skipped", "parsing_errors")
        ):
            raise PlanRejected("plan security scan result invalid")
        if summary["passed"] < 1 or any(summary[key] != 0 for key in ("failed", "skipped", "parsing_errors")):
            raise PlanRejected("plan security scan did not pass")
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("expected_sha256")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    args = parser.parse_args()
    try:
        digest = verify(args.plan, args.expected_sha256, args.workspace, args.policy)
    except PlanRejected as error:
        parser.exit(1, f"Rejected: {error}\n")
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "Rejected: plan inspection unavailable\n")
    print(f"Verified SHA-256: {digest}")


if __name__ == "__main__":
    main()
