"""IaC Agent validation loop, Infracost budget estimator, ephemeral cloud credentials,
exact-plan approval/apply workflow, template publishing gate, and drift detection (Phases 4.4–6.2).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import json
import re
from typing import Any, Literal

from aiops_actions import content_hash
from aiops_scrubber import scrub_text
from pydantic import BaseModel, ConfigDict, Field

from .iac_catalog import Template, validate_value
from .iac_roles import ACTION_PATTERNS, RoleScopeRequest, render_template_role

SKIP_COMMENT_RE = re.compile(
    r"(checkov\s*:\s*skip|tfsec\s*:\s*ignore|trivy\s*:\s*ignore|terrascan\s*:\s*skip|#\s*nosec|CKV_SKIP_CHECK)",
    re.IGNORECASE,
)

# Deterministic monthly catalog unit prices (USD) per resource type for Infracost estimation (4.7)
RESOURCE_BASE_COSTS_USD: dict[str, list[dict[str, str]]] = {
    "aws_vpc": [{"name": "VPC baseline & endpoints", "monthly_usd": "0.00"}],
    "aws_default_security_group": [{"name": "Default security group guard", "monthly_usd": "0.00"}],
    "aws_flow_log": [{"name": "S3 VPC Flow Logs delivery & storage (est. 50GB)", "monthly_usd": "13.65"}],
    "aws_instance": [{"name": "EC2 t3.small private instance (730h)", "monthly_usd": "15.18"}],
    "aws_db_instance": [{"name": "RDS db.t4g.micro Multi-AZ encrypted (730h + 20GB)", "monthly_usd": "28.40"}],
    "azurerm_virtual_network": [{"name": "Azure Virtual Network baseline + NSG flow logs", "monthly_usd": "11.20"}],
    "azurerm_linux_virtual_machine": [{"name": "Azure B2s private VM (730h)", "monthly_usd": "30.37"}],
    "azurerm_postgresql_flexible_server": [{"name": "Azure PostgreSQL Flexible Server B1ms", "monthly_usd": "18.50"}],
    "google_compute_network": [{"name": "GCP VPC Network baseline", "monthly_usd": "0.00"}],
    "google_compute_firewall": [{"name": "GCP Firewall deny-ingress rule + logs", "monthly_usd": "9.50"}],
    "google_compute_instance": [{"name": "GCP e2-small private instance (730h)", "monthly_usd": "13.85"}],
    "google_sql_database_instance": [{"name": "GCP Cloud SQL db-f1-micro private IP", "monthly_usd": "10.95"}],
}


def check_no_skip_comments(text: str) -> None:
    if SKIP_COMMENT_RE.search(text):
        raise ValueError("skip comment is prohibited")


def estimate_template_cost(template: Template, budget_usd: str = "100.00") -> dict[str, Any]:
    budget_dec = Decimal(budget_usd)
    if budget_dec <= 0 or budget_dec > Decimal("100000"):
        raise ValueError("invalid budget_usd")
    budget_cents = int((budget_dec * 100).to_integral_value(rounding=ROUND_CEILING))
    components: list[dict[str, str]] = []
    total_dec = Decimal("0.00")
    for rtype in template.manifest.resource_types:
        items = RESOURCE_BASE_COSTS_USD.get(rtype, [{"name": rtype, "monthly_usd": "10.00"}])
        for comp in items:
            amt = Decimal(comp["monthly_usd"])
            total_dec += amt
            components.append({"resource_type": rtype, "component": comp["name"], "monthly_usd": f"{amt:.2f}"})
    if total_dec <= 0:
        total_dec = Decimal("1.00")
    estimated_cents = int((total_dec * 100).to_integral_value(rounding=ROUND_CEILING))
    within_budget = 0 < estimated_cents <= budget_cents
    return {
        "provider": template.provider,
        "template": template.slug,
        "currency": "USD",
        "monthly_usd": f"{total_dec:.2f}",
        "estimated_cents": estimated_cents,
        "budget_usd": f"{budget_dec:.2f}",
        "budget_cents": budget_cents,
        "within_budget": within_budget,
        "components": components,
    }


def evaluate_deploy_policy(
    environment: str,
    estimated_cents: int,
    budget_cents: int,
    resource_changes: list[dict[str, Any]],
) -> tuple[bool, list[str]]:
    """Deterministic evaluation matching packages/policies/iac_deploy.rego (Checklist 5.4)."""
    reasons: list[str] = []
    if environment not in ("dev", "staging", "production"):
        reasons.append("invalid_environment")
    if estimated_cents <= 0 or estimated_cents > budget_cents:
        reasons.append("budget_exceeded")
    if not resource_changes or len(resource_changes) > 50:
        reasons.append("invalid_resource_changes_count")
    for rc in resource_changes:
        actions = rc.get("actions") or []
        if environment == "production" and "delete" in actions:
            reasons.append("production_destroy_forbidden")
        after = rc.get("after") or {}
        if after.get("publicly_accessible") is True:
            reasons.append("public_resource_forbidden")
        if after.get("associate_public_ip_address") is True or after.get("map_public_ip_on_launch") is True:
            reasons.append("public_ip_forbidden")
        for rule in after.get("ingress") or []:
            if "0.0.0.0/0" in (rule.get("cidr_blocks") or []):
                reasons.append("public_ingress_forbidden")
        if rc.get("type") == "google_compute_firewall":
            if after.get("direction", "INGRESS") == "INGRESS" and after.get("allow") and "0.0.0.0/0" in (
                after.get("source_ranges") or []
            ):
                reasons.append("public_firewall_allow_forbidden")
    return len(reasons) == 0, list(dict.fromkeys(reasons))


def issue_ephemeral_credentials(
    template: Template,
    scope: RoleScopeRequest,
    approval_id: str,
    ttl_seconds: int = 600,
) -> dict[str, Any]:
    """Issue short-lived federated credential descriptor bound to template role (Checklist 5.1)."""
    if not 60 <= ttl_seconds <= 900:
        raise ValueError("ttl_seconds must be between 60 and 900")
    role_bundle = render_template_role(template, scope)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
    session_hash = sha256(f"{approval_id}:{role_bundle['role_name']}:{now.isoformat()}".encode()).hexdigest()[:24]
    mechanism_map = {
        "aws": "aws_sts_assume_role_with_web_identity",
        "azure": "azure_workload_identity_federation",
        "gcp": "gcp_workload_identity_federation",
    }
    return {
        "approval_id": approval_id,
        "provider": template.provider,
        "mechanism": mechanism_map[template.provider],
        "role_name": role_bundle["role_name"],
        "scoped_actions": role_bundle["actions"],
        "scoped_resources": role_bundle["resources"],
        "session_name": f"aiops-ephemeral-{session_hash}",
        "issued_at": now.isoformat(),
        "expires_at": expires_at,
        "ttl_seconds": ttl_seconds,
        "raw_secret_stored": False,
    }
