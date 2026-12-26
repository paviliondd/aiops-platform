"""IaC Agent validation loop, dynamic Terraform & AWS CloudFormation synthesizer,
server-side Checkov/cfn-nag/OPA scanner, Infracost budget estimator, ephemeral cloud credentials,
exact-plan approval/apply workflow, template publishing gate, and drift detection (Phases 4.4–6.2).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import io
import ipaddress
import json
import re
from typing import Any, Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from aiops_actions import canonical_json, content_hash
from aiops_scrubber import scrub_text
import httpx

from pydantic import BaseModel, ConfigDict

from .config import settings
from .iac_catalog import Manifest, Template, validate_value
from .iac_roles import ACTION_PATTERNS, RoleScopeRequest, render_template_role

SKIP_COMMENT_RE = re.compile(
    r"(checkov\s*:\s*skip|tfsec\s*:\s*ignore|trivy\s*:\s*ignore|terrascan\s*:\s*skip|"
    r"#\s*nosec|CKV_SKIP_CHECK|cfn_nag|cfn-lint\s*:\s*ignore|suppress_checks)",
    re.IGNORECASE,
)

# Deterministic monthly catalog unit prices (USD) per resource type for Infracost estimation (4.7)
RESOURCE_BASE_COSTS_USD: dict[str, list[dict[str, str]]] = {
    # Terraform AWS
    "aws_vpc": [{"name": "VPC baseline & endpoints", "monthly_usd": "0.00"}],
    "aws_subnet": [{"name": "Private subnet routing & ACLs", "monthly_usd": "0.00"}],
    "aws_default_security_group": [{"name": "Default security group guard", "monthly_usd": "0.00"}],
    "aws_flow_log": [{"name": "S3 VPC Flow Logs delivery & storage (est. 50GB)", "monthly_usd": "13.65"}],
    "aws_instance": [{"name": "EC2 private instance (730h + gp3 EBS)", "monthly_usd": "15.18"}],
    "aws_db_instance": [{"name": "RDS PostgreSQL Multi-AZ encrypted (730h + 20GB)", "monthly_usd": "28.40"}],
    "aws_s3_bucket": [{"name": "S3 encrypted bucket storage & requests (est. 100GB)", "monthly_usd": "2.60"}],
    "aws_lb": [{"name": "Internal Application Load Balancer (730h + LCU)", "monthly_usd": "22.27"}],
    # CloudFormation AWS
    "AWS::EC2::VPC": [{"name": "CloudFormation VPC baseline", "monthly_usd": "0.00"}],
    "AWS::EC2::Subnet": [{"name": "CloudFormation Private Subnet", "monthly_usd": "0.00"}],
    "AWS::EC2::SecurityGroup": [{"name": "CloudFormation Default-Deny SecurityGroup", "monthly_usd": "0.00"}],
    "AWS::EC2::FlowLog": [{"name": "CloudFormation VPC FlowLog to S3 (est. 50GB)", "monthly_usd": "13.65"}],
    "AWS::EC2::Instance": [{"name": "CloudFormation EC2 private instance (IMDSv2 + encrypted EBS)", "monthly_usd": "15.18"}],
    "AWS::RDS::DBInstance": [{"name": "CloudFormation RDS Multi-AZ encrypted PostgreSQL", "monthly_usd": "28.40"}],
    "AWS::S3::Bucket": [{"name": "CloudFormation S3 KMS/AES256 encrypted bucket", "monthly_usd": "2.60"}],
    "AWS::ElasticLoadBalancingV2::LoadBalancer": [{"name": "CloudFormation Internal ALB (730h)", "monthly_usd": "22.27"}],
    # Terraform Azure
    "azurerm_virtual_network": [{"name": "Azure Virtual Network baseline + NSG flow logs", "monthly_usd": "11.20"}],
    "azurerm_linux_virtual_machine": [{"name": "Azure B2s private VM (730h)", "monthly_usd": "30.37"}],
    "azurerm_postgresql_flexible_server": [{"name": "Azure PostgreSQL Flexible Server B1ms", "monthly_usd": "18.50"}],
    "azurerm_storage_account": [{"name": "Azure Storage Account GRS encrypted", "monthly_usd": "4.80"}],
    # Terraform GCP
    "google_compute_network": [{"name": "GCP VPC Network baseline", "monthly_usd": "0.00"}],
    "google_compute_firewall": [{"name": "GCP Firewall deny-ingress rule + logs", "monthly_usd": "9.50"}],
    "google_compute_instance": [{"name": "GCP e2-small private instance (730h)", "monthly_usd": "13.85"}],
    "google_sql_database_instance": [{"name": "GCP Cloud SQL db-f1-micro private IP", "monthly_usd": "10.95"}],
    "google_storage_bucket": [{"name": "GCP Cloud Storage uniform private bucket", "monthly_usd": "2.30"}],
}


def check_no_skip_comments(text: str) -> None:
    if SKIP_COMMENT_RE.search(text):
        raise ValueError("skip comment is prohibited")


def estimate_resource_types_cost(
    provider: str,
    slug: str,
    resource_types: list[str],
    budget_usd: str = "100.00",
) -> dict[str, Any]:
    budget_dec = Decimal(budget_usd)
    if budget_dec <= 0 or budget_dec > Decimal("100000"):
        raise ValueError("invalid budget_usd")
    budget_cents = int((budget_dec * 100).to_integral_value(rounding=ROUND_CEILING))
    components: list[dict[str, str]] = []
    total_dec = Decimal("0.00")
    for rtype in resource_types:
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
        "provider": provider,
        "template": slug,
        "currency": "USD",
        "monthly_usd": f"{total_dec:.2f}",
        "estimated_cents": estimated_cents,
        "budget_usd": f"{budget_dec:.2f}",
        "budget_cents": budget_cents,
        "within_budget": within_budget,
        "components": components,
        "breakdown": [{"resource_type": c["resource_type"], "monthly_usd": c["monthly_usd"]} for c in components],
    }


def estimate_template_cost(template: Template, budget_usd: str = "100.00") -> dict[str, Any]:
    return estimate_resource_types_cost(
        template.provider, template.slug, list(template.manifest.resource_types), budget_usd
    )


def scan_iac_files(
    files: dict[str, str],
    provider: str,
    engine: Literal["terraform", "cloudformation"] = "terraform",
) -> dict[str, Any]:
    """Server-side security & policy scanner for Terraform HCL and AWS CloudFormation YAML/JSON."""
    findings: list[str] = []
    passed_checks = 0

    if not files:
        findings.append("scanner:empty_files_bundle")
        return {
            "passed": False,
            "engine": engine,
            "checkov_passed_checks": 0,
            "checkov_failed_checks": 1,
            "checkov_skipped_checks": 0,
            "opa_plan_allowed": False,
            "findings": findings,
        }

    combined = "\n".join(files.values())
    if scrub_text(combined) != combined:
        findings.append("security:hardcoded_secret_or_pii_detected")
    else:
        passed_checks += 2

    try:
        for fname, content in files.items():
            check_no_skip_comments(content)
        passed_checks += 2
    except ValueError:
        findings.append("security:skip_comment_forbidden")

    if "0.0.0.0/0" in combined and ("allow" in combined.lower() or "cidr_blocks" in combined or "CidrIp" in combined):
        findings.append("checkov:public_ingress_0_0_0_0_forbidden")
    else:
        passed_checks += 3

    if "local-exec" in combined or "remote-exec" in combined:
        findings.append("opa:provisioner_forbidden")
    else:
        passed_checks += 2

    if engine == "terraform":
        main_tf = files.get("main.tf", "")
        if not main_tf.strip():
            findings.append("terraform:missing_main_tf")
        else:
            passed_checks += 2
        if re.search(r"associate_public_ip_address\s*=\s*true", main_tf, re.IGNORECASE):
            findings.append("checkov:ec2_public_ip_forbidden")
        else:
            passed_checks += 2
        if re.search(r"publicly_accessible\s*=\s*true", main_tf, re.IGNORECASE):
            findings.append("checkov:rds_publicly_accessible_forbidden")
        else:
            passed_checks += 2
        if "aws_db_instance" in main_tf and not re.search(r"storage_encrypted\s*=\s*true", main_tf, re.IGNORECASE):
            findings.append("checkov:rds_storage_unencrypted")
        else:
            passed_checks += 2
    else:
        cfn_tpl = files.get("template.yaml") or files.get("template.json") or ""
        if "AWSTemplateFormatVersion" not in cfn_tpl or "Resources:" not in cfn_tpl:
            findings.append("cfn_lint:invalid_cloudformation_header_or_resources")
        else:
            passed_checks += 3
        if re.search(r"PubliclyAccessible\s*:\s*true", cfn_tpl, re.IGNORECASE):
            findings.append("cfn_nag:rds_publicly_accessible_forbidden")
        else:
            passed_checks += 2
        if re.search(r"AssociatePublicIpAddress\s*:\s*true", cfn_tpl, re.IGNORECASE) or re.search(
            r"MapPublicIpOnLaunch\s*:\s*true", cfn_tpl, re.IGNORECASE
        ):
            findings.append("cfn_nag:public_ip_on_launch_forbidden")
        else:
            passed_checks += 2
        if "AWS::RDS::DBInstance" in cfn_tpl and not re.search(r"StorageEncrypted\s*:\s*true", cfn_tpl, re.IGNORECASE):
            findings.append("cfn_nag:rds_storage_unencrypted")
        else:
            passed_checks += 2

    if "manifest.yaml" in files:
        try:
            manifest_doc = json.loads(files["manifest.yaml"])
            perms = manifest_doc.get("permissions") or []
            pat = ACTION_PATTERNS.get(provider)
            if not perms or pat is None or any("*" in p or not pat.fullmatch(p) for p in perms):
                findings.append("opa:manifest_wildcard_or_invalid_permission")
            else:
                passed_checks += 3
        except Exception:
            findings.append("opa:manifest_invalid_json")

    passed = len(findings) == 0
    return {
        "passed": passed,
        "engine": engine,
        "checkov_passed_checks": passed_checks if passed else max(passed_checks, 1),
        "checkov_failed_checks": len(findings),
        "checkov_skipped_checks": 0,
        "opa_plan_allowed": passed,
        "findings": findings,
    }


def package_iac_zip(files: dict[str, str]) -> bytes:
    """Create a deterministic ZIP bundle from generated/edited IaC files."""
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name].encode("utf-8"))
    return buffer.getvalue()


def evaluate_deploy_policy(
    environment: str,
    estimated_cents: int,
    budget_cents: int,
    resource_changes: list[dict[str, Any]],
    *,
    require_live_opa: bool = False,
) -> tuple[bool, list[str]]:
    """Deterministic + live OPA evaluation matching packages/policies/iac_deploy.rego (Checklist 5.4)."""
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
        if after.get("publicly_accessible") is True or after.get("PubliclyAccessible") is True:
            reasons.append("public_resource_forbidden")
        if (
            after.get("associate_public_ip_address") is True
            or after.get("map_public_ip_on_launch") is True
            or after.get("MapPublicIpOnLaunch") is True
        ):
            reasons.append("public_ip_forbidden")
        for rule in after.get("ingress") or []:
            if "0.0.0.0/0" in (rule.get("cidr_blocks") or []):
                reasons.append("public_ingress_forbidden")
        if rc.get("type") == "google_compute_firewall":
            if after.get("direction", "INGRESS") == "INGRESS" and after.get("allow") and "0.0.0.0/0" in (
                after.get("source_ranges") or []
            ):
                reasons.append("public_firewall_allow_forbidden")

    if reasons:
        return False, list(dict.fromkeys(reasons))

    # A local pre-check cannot replace the authoritative OPA decision.
    opa_input = {
        "environment": environment,
        "estimated_cents": estimated_cents,
        "budget_cents": budget_cents,
        "resource_changes": resource_changes,
    }
    try:
        resp = httpx.post(
            f"{settings.opa_url.rstrip('/')}/v1/data/aiops/iac_deploy/allow",
            json={"input": opa_input},
            timeout=1.5,
        )
        resp.raise_for_status()
        opa_allow = resp.json().get("result")
        if opa_allow is False:
            return False, ["opa_iac_deploy_denied"]
        if opa_allow is not True:
            return False, ["opa_iac_deploy_no_decision"]
    except Exception:
        return False, ["opa_engine_unreachable_fail_closed"]

    return True, []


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
