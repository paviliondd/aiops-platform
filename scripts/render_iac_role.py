#!/usr/bin/env python3
"""Render and OPA-verify a scoped least-privilege deployment role for a catalog template."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from app.iac_catalog import catalog
from app.iac_roles import RoleScopeRequest, render_template_role

POLICY = Path(__file__).resolve().parents[1] / "packages/policies/iac_role.rego"


def render(provider: str, slug: str, scope: dict) -> dict:
    template = catalog().get((provider, slug))
    if template is None:
        raise ValueError("unknown catalog template")
    request = RoleScopeRequest.model_validate(scope)
    bundle = render_template_role(template, request)
    if shutil.which("opa"):
        manifest_input = {
            "provider": template.provider,
            "slug": template.slug,
            "version": template.manifest.version,
            "permissions": list(template.manifest.permissions),
        }
        role_input = {k: v for k, v in bundle.items() if k != "template_sha256"}
        result = subprocess.run(
            ["opa", "eval", "--format", "raw", "--data", str(POLICY),
             "--stdin-input", "data.aiops.iac_role.allow"],
            input=json.dumps({"manifest": manifest_input, "scope": request.model_dump(exclude_none=True), "role": role_input}),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
        )
        if result.stdout.strip() != "true":
            raise ValueError("OPA policy denied role bundle")
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, choices=("aws", "azure", "gcp"))
    parser.add_argument("--template", required=True)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--environment", required=True, choices=("dev", "staging"))
    parser.add_argument("--project", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--account")
    parser.add_argument("--region")
    parser.add_argument("--subscription-id", dest="subscription_id")
    parser.add_argument("--resource-group", dest="resource_group")
    parser.add_argument("--project-id", dest="project_id")
    args = parser.parse_args()
    scope = {
        k: v for k, v in vars(args).items()
        if k not in ("provider", "template") and v is not None
    }
    try:
        print(json.dumps(render(args.provider, args.template, scope), indent=2))
    except Exception:
        parser.exit(1, "Rejected: invalid template scope or role policy denied\n")


if __name__ == "__main__":
    main()
