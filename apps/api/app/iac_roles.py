"""Render and verify least-privilege deployment roles per catalog template."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .iac_catalog import SLUG, Template

SLUG_RE = re.compile(f"^{SLUG}$")
ACTION_PATTERNS = {
    "aws": re.compile(r"^[a-z0-9]+:[A-Z][A-Za-z0-9]+$"),
    "azure": re.compile(r"^Microsoft\.[A-Za-z0-9]+(/[A-Za-z0-9]+)+/(read|write|delete|action)$"),
    "gcp": re.compile(r"^[a-z][a-z0-9]+(\.[A-Za-z0-9]+){2,}$"),
}


class RoleScopeRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    tenant: str = Field(pattern=f"^{SLUG}$", max_length=48)
    environment: Literal["dev", "staging"]
    project: str = Field(pattern=f"^{SLUG}$", max_length=48)
    name: str = Field(pattern=f"^{SLUG}$", max_length=48)
    account: str | None = Field(default=None, max_length=12)
    region: str | None = Field(default=None, max_length=32)
    subscription_id: str | None = Field(default=None, max_length=36)
    resource_group: str | None = Field(default=None, max_length=48)
    project_id: str | None = Field(default=None, max_length=30)

    @model_validator(mode="after")
    def reject_wildcards(self):
        for value in self.model_dump().values():
            if isinstance(value, str) and "*" in value:
                raise ValueError("wildcard is prohibited in role scope")
        return self


def _target_resource(provider: str, scope: RoleScopeRequest) -> str:
    if provider == "aws":
        if not scope.account or not re.fullmatch(r"[0-9]{12}", scope.account):
            raise ValueError("invalid AWS account ID")
        if (
            not scope.region
            or not re.fullmatch(r"[a-z]{2}(?:-[a-z]+){1,3}-[1-9][0-9]?", scope.region)
            or scope.region.startswith(("cn-", "us-gov-"))
            or "-iso" in scope.region
        ):
            raise ValueError("invalid AWS region")
        return f"arn:aws:ec2:{scope.region}:{scope.account}:vpc/{scope.name}"
    if provider == "azure":
        if not scope.subscription_id or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", scope.subscription_id
        ):
            raise ValueError("invalid Azure subscription_id")
        if not scope.resource_group or not SLUG_RE.fullmatch(scope.resource_group):
            raise ValueError("invalid Azure resource_group")
        return (
            f"/subscriptions/{scope.subscription_id}/resourceGroups/{scope.resource_group}"
            f"/providers/Microsoft.Network/virtualNetworks/{scope.name}"
        )
    if provider == "gcp":
        if not scope.project_id or not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", scope.project_id):
            raise ValueError("invalid GCP project_id")
        return f"//compute.googleapis.com/projects/{scope.project_id}/global/networks/{scope.name}"
    raise ValueError("unsupported provider")


def _policy_document(provider: str, role_name: str, template: Template, scope: RoleScopeRequest, res: str) -> dict:
    actions = list(template.manifest.permissions)
    if provider == "aws":
        return {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": role_name.replace("-", ""),
                    "Effect": "Allow",
                    "Action": actions,
                    "Resource": [res],
                    "Condition": {
                        "StringEquals": {
                            "aws:ResourceAccount": scope.account,
                            "aws:RequestedRegion": scope.region,
                        }
                    },
                }
            ],
        }
    if provider == "azure":
        return {
            "roleName": role_name,
            "description": f"Scoped role for {template.provider}/{template.slug}@{template.manifest.version}",
            "permissions": [
                {
                    "actions": actions,
                    "notActions": [],
                    "dataActions": [],
                    "notDataActions": [],
                }
            ],
            "assignableScopes": [res],
        }
    return {
        "name": f"projects/{scope.project_id}/roles/{role_name.replace('-', '_')}",
        "title": role_name,
        "stage": "GA",
        "includedPermissions": actions,
        "resourceScope": res,
    }


def render_template_role(template: Template, scope: RoleScopeRequest) -> dict:
    pattern = ACTION_PATTERNS.get(template.provider)
    if pattern is None:
        raise ValueError("unsupported provider")
    actions = list(template.manifest.permissions)
    if not actions or any("*" in action or not pattern.fullmatch(action) for action in actions):
        raise ValueError("invalid or wildcard template permission")
    res = _target_resource(template.provider, scope)
    if "*" in res:
        raise ValueError("wildcard resource is prohibited")
    role_name = f"aiops-{scope.tenant}-{scope.environment}-{scope.project}-{template.provider}-{template.slug}"
    doc = _policy_document(template.provider, role_name, template, scope, res)
    return {
        "role_name": role_name,
        "provider": template.provider,
        "template": template.slug,
        "version": template.manifest.version,
        "template_sha256": template.digest,
        "actions": actions,
        "resources": [res],
        "policy_document": doc,
    }
