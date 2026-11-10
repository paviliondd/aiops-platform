#!/usr/bin/env python3
"""Render reviewed AWS sandbox state configuration and its scoped IAM policy."""

import argparse
import json
import subprocess
from pathlib import Path

from app.iac_catalog import catalog


POLICY = Path(__file__).resolve().parents[1] / "packages/policies/iac_state.rego"


def render(scope):
    template = catalog().get(("aws", scope["template"]))
    if template is None:
        raise ValueError("unknown AWS template")
    result = subprocess.run(
        ["opa", "eval", "--format", "raw", "--data", str(POLICY),
         "--stdin-input", "data.aiops.iac_state.bundle"],
        input=json.dumps({"scope": scope}), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
    )
    bundle = json.loads(result.stdout)
    return {
        "template": template.slug,
        "template_sha256": template.digest,
        "backend_tf_json": {"terraform": {"backend": {"s3": bundle["backend"]}}},
        "iam_policy": bundle["policy"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("account", "region", "bucket", "tenant", "project", "template", "kms-key"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--environment", required=True, choices=("dev", "staging"))
    args = parser.parse_args()
    try:
        print(json.dumps(render(vars(args)), indent=2))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        parser.exit(1, "Rejected: invalid AWS sandbox scope or state policy unavailable\n")


if __name__ == "__main__":
    main()
