"""Comprehensive positive & negative tests for Phases 2.5, 3.1, 3.4, 4.4–4.7, 5.1–5.5, 6.1–6.6, and 7.1–7.3."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from aiops_actions import content_hash
from aiops_scrubber import scrub_text
from fastapi.testclient import TestClient

from app.approvals import ApprovalService, InMemoryApprovalStore
from app.audit import AuditService, InMemoryAuditStore
from app.clusters import ClusterConfig, Registry
from app.deps import get_approval_service, get_audit_service, get_llm_gateway
from app.gitops import GitLab, apply_action, is_helm_values, load_yaml_manifest
from app.collector_status import MemoryStatusStore
from app.deps import get_status_store
from app.iac_catalog import catalog
from app.iac_cloud import check_no_skip_comments, evaluate_deploy_policy
from app.incidents import IncidentService, MemoryIncidentStore, RCAGraphAgent
from app.main import app
from app.policy import Decision
from app.routes_clusters import get_incident_store, get_registry
from .helpers import bearer, make_token
from .test_llm import ANTHROPIC_OK, Net, cfg, make_gw


@pytest.fixture(autouse=True)
def _clean_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def _make_approval_service(audit: AuditService) -> ApprovalService:
    return ApprovalService(
        store=InMemoryApprovalStore(),
        policy=lambda _inp: Decision(True, []),
        audit=audit,
    )


def test_2_5_rca_graph_agent_records_deterministic_node_trace():
    store = MemoryIncidentStore()
    audit = AuditService(InMemoryAuditStore())
    now = datetime.now(timezone.utc).isoformat()
    evidence = {
        "pod": {"metadata": {"name": "checkout-7f9d8-abc", "namespace": "payments", "uid": "uid-1"}},
        "events": [{"reason": "CrashLoopBackOff", "message": "Back-off restarting failed container"}],
        "logs": {"app": "Error: connection pool exhausted"},
        "logs_unavailable": [],
        "metrics": {"status": "unavailable", "reason": "metrics_not_configured"},
        "gitops": [],
        "owner": {"status": "available", "workload": {"kind": "Deployment", "name": "checkout"}, "gitops": []},
    }
    doc = {
        "id": "inc-2-5",
        "fingerprint": content_hash({"cluster": "prod", "pod": "checkout-7f9d8-abc"}),
        "cluster_id": "prod",
        "namespace": "payments",
        "pod": "checkout-7f9d8-abc",
        "signals": ["CrashLoopBackOff"],
        "severity": "warning",
        "first_seen": now,
        "last_seen": now,
        "occurrences": 1,
        "evidence": evidence,
        "evidence_hash": content_hash(evidence),
        "analysis_status": "not_started",
        "plan": None,
        "observation": {"state": "observed", "checked_at": now, "changed_at": now},
        "timeline": [{"id": "ev-1", "at": now, "kind": "detected"}],
        "timeline_omitted": 0,
    }
    store.upsert(doc)

    plan_payload = {
        "root_cause": "Connection pool exhausted on checkout Deployment",
        "explanation": "Evidence in pod logs shows connection pool exhaustion under load.",
        "confidence": 0.91,
        "actions": [
            {
                "type": "rollout_restart",
                "kind": "Deployment",
                "namespace": "payments",
                "name": "checkout",
            }
        ],
    }
    provider = Net(anthropic=(200, {**ANTHROPIC_OK, "content": [{"type": "text", "text": json.dumps(plan_payload)}]}))
    gw, _ = make_gw([cfg()], net=provider)
    svc = IncidentService(store=store, audit=audit)
    updated = svc.analyze("inc-2-5", gw, actor="operator-1")
    assert updated["analysis_status"] == "complete"
    assert updated["plan"]["confidence"] == 0.91
    entries = audit.list(limit=10)
    rca_done = next(e for e in entries if e.action == "incident.rca_completed")
    assert json.loads(rca_done.details)["graph_nodes"] == list(RCAGraphAgent.NODES)


def test_3_1_helm_values_patch_and_gitlab_merge_request():
    assert is_helm_values("charts/checkout/values.yaml")
    assert is_helm_values("deploy/values.yml")
    assert not is_helm_values("deploy/deployment.yaml")

    raw_helm = b"replicaCount: 2\nresources:\n  requests:\n    cpu: 100m\n    memory: 128Mi\n  limits:\n    cpu: 500m\n    memory: 256Mi\n"
    doc = load_yaml_manifest(raw_helm)
    target = {
        "id": "checkout-helm",
        "cluster_id": "prod",
        "namespace": "payments",
        "kind": "Deployment",
        "name": "checkout",
        "path": "charts/checkout/values.yaml",
        "base_branch": "main",
    }
    scaled = apply_action(
        {"type": "scale", "kind": "Deployment", "namespace": "payments", "name": "checkout", "replicas": 4},
        doc,
        target,
    )
    assert scaled["replicaCount"] == 4

    patched_res = apply_action(
        {
            "type": "patch_resource",
            "kind": "Deployment",
            "namespace": "payments",
            "name": "checkout",
            "patch": {
                "spec": {
                    "template": {
                        "spec": {
                            "containers": [
                                {
                                    "name": "app",
                                    "resources": {"limits": {"memory": "512Mi", "cpu": "1"}},
                                }
                            ]
                        }
                    }
                }
            },
        },
        doc,
        target,
    )
    assert patched_res["resources"]["limits"]["memory"] == "512Mi"

    head_sha = "a" * 40
    blob_sha = "b" * 40

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and "/repository/branches/main" in req.url.path:
            return httpx.Response(200, json={"commit": {"id": head_sha}})
        if req.method == "GET" and "/repository/files/" in req.url.path:
            return httpx.Response(
                200,
                json={"encoding": "base64", "content": base64.b64encode(raw_helm).decode(), "blob_id": blob_sha},
            )
        if req.method == "POST" and req.url.path.endswith("/repository/branches"):
            return httpx.Response(201, json={"name": "codex/aiops-ap-1"})
        if req.method == "PUT" and "/repository/files/" in req.url.path:
            return httpx.Response(200, json={"file_path": "charts/checkout/values.yaml"})
        if req.method == "POST" and req.url.path.endswith("/merge_requests"):
            return httpx.Response(
                201,
                json={"iid": 42, "web_url": "https://gitlab.com/group/repo/-/merge_requests/42"},
            )
        return httpx.Response(404)

    gl = GitLab("group/repo", token_env="GITLAB_TOKEN", transport=httpx.MockTransport(handler), env={"GITLAB_TOKEN": "glpat-test"})
    source, loaded_doc = gl.read(target)
    assert source["base_commit"] == head_sha
    assert loaded_doc["replicaCount"] == 2

    audit = AuditService(InMemoryAuditStore())
    approvals = _make_approval_service(audit)
    approval = approvals.create(
        requested_by="op-1",
        role="operator",
        environment="dev",
        actions=[{"type": "scale", "kind": "Deployment", "namespace": "payments", "name": "checkout", "replicas": 4}],
    )
    mr = gl.create_pr(target, source, raw_helm, approval, "https://aiops.linuxunity.com/incidents#inc-1", "RCA summary")
    assert mr["number"] == 42
    assert mr["url"] == "https://gitlab.com/group/repo/-/merge_requests/42"


def test_3_4_alertmanager_webhook_and_interactive_chatops_callback(monkeypatch, tmp_path):
    inc_store = MemoryIncidentStore()
    audit = AuditService(InMemoryAuditStore())
    approvals = _make_approval_service(audit)
    ca_file = tmp_path / "ca.crt"
    tok_file = tmp_path / "token"
    ca_file.write_text("ca")
    tok_file.write_text("tok")
    reg = Registry(
        json.dumps(
            [
                {
                    "id": "prod-aps1",
                    "display_name": "Prod APS1",
                    "environment": "production",
                    "server": "https://127.0.0.1:6443",
                    "ca_file": str(ca_file),
                    "token_file": str(tok_file),
                    "namespaces": ["payments"],
                    "subjects": ["op-1"],
                }
            ]
        )
    )
    app.dependency_overrides[get_incident_store] = lambda: inc_store
    app.dependency_overrides[get_registry] = lambda: reg
    app.dependency_overrides[get_approval_service] = lambda: approvals
    app.dependency_overrides[get_audit_service] = lambda: audit

    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", "am-secret-1234567890")
    monkeypatch.setenv("CHATOPS_SIGNING_SECRET", "chatops-hmac-secret-1234567890")

    client = TestClient(app)
    webhook_payload = {
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "CrashLoopBackOff",
                    "cluster": "prod-aps1",
                    "namespace": "payments",
                    "pod": "checkout-abc",
                    "reason": "CrashLoopBackOff",
                },
                "annotations": {"description": "Pod crashing with password=super-secret-value"},
            }
        ]
    }
    assert client.post("/api/integrations/alertmanager/webhook", json=webhook_payload).status_code == 401
    res = client.post(
        "/api/integrations/alertmanager/webhook",
        headers={"X-Alertmanager-Secret": "am-secret-1234567890"},
        json=webhook_payload,
    )
    assert res.status_code == 200
    assert len(res.json()["created"]) == 1
    stored_inc = inc_store.list()[0]
    assert "super-secret-value" not in json.dumps(stored_inc)

    created = approvals.create_bound(
        requested_by="op-1",
        role="operator",
        environment="dev",
        binding={"route": "iac_apply", "plan_sha256": "a" * 64},
    )
    from app.config import settings
    monkeypatch.setattr(settings, "chatops_identities", json.dumps({"slack:U012AB3CD": {"username": "approver-1", "role": "approver"}}))
    cb_body = {
        "channel": "slack",
        "sender_id": "U012AB3CD",
        "approval_id": created.id,
        "decision": "approve",
        "expected_hash": created.action_hash,
    }

    def send(body, stamp=None, signature=None):
        raw = json.dumps(body).encode()
        stamp = stamp or str(int(time.time()))
        good = "sha256=" + hmac.new(b"chatops-hmac-secret-1234567890", stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        return client.post("/api/integrations/chatops/decision", content=raw, headers={
            "Content-Type": "application/json", "X-ChatOps-Timestamp": stamp, "X-ChatOps-Signature": signature or good})

    assert send(cb_body, signature="sha256=" + "0" * 64).status_code == 401
    # A correctly signed but old request is a replay.
    assert send(cb_body, stamp=str(int(time.time()) - 600)).json()["detail"]["code"] == "chatops_stale_request"
    # Nobody can name themselves or pick a role in the message.
    assert send({**cb_body, "actor": "boss", "role": "admin"}).status_code == 422
    assert send({**cb_body, "sender_id": "U999"}).json()["detail"]["code"] == "chatops_unknown_identity"
    assert approvals.get(created.id).status == "pending"
    ok_res = send(cb_body)
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "approved"


def test_4_4_4_5_4_7_iac_permission_expansion_validation_loop_and_infracost():
    audit = AuditService(InMemoryAuditStore())
    approvals = _make_approval_service(audit)
    app.dependency_overrides[get_approval_service] = lambda: approvals
    app.dependency_overrides[get_audit_service] = lambda: audit

    client = TestClient(app)
    operator = bearer(make_token(["operator"], sub="op-1"))

    # 4.4 Positive: valid least-privilege action creates pending approval
    perm_res = client.post(
        "/api/iac/templates/aws/private-network/permission-requests",
        headers=operator,
        json={
            "environment": "dev",
            "requested_permissions": ["ec2:DescribeSubnets"],
            "justification": "Need subnet lookup for VPC peering verification",
        },
    )
    assert perm_res.status_code == 201
    assert perm_res.json()["status"] == "pending"

    # 4.4 Negative: wildcard action rejected with 422
    bad_perm = client.post(
        "/api/iac/templates/aws/private-network/permission-requests",
        headers=operator,
        json={
            "environment": "dev",
            "requested_permissions": ["ec2:*"],
            "justification": "Wildcard attempt must fail",
        },
    )
    assert bad_perm.status_code == 422

    # 4.5 Positive: validation loop passes in 1 round on catalog template
    loop_res = client.post(
        "/api/iac/templates/aws/vpc-app-db/validate-loop",
        headers=operator,
        json={"parameters": {"name": "aiops-aws-stack", "cidr": "10.40.0.0/16", "region": "ap-southeast-1"}, "max_rounds": 3},
    )
    assert loop_res.status_code == 200
    assert loop_res.json()["passed"] is True
    assert loop_res.json()["rounds_used"] == 1

    # 4.5 Negative: skip comments (# checkov:skip=) are strictly rejected
    skip_res = client.post(
        "/api/iac/templates/aws/private-network/validate-loop",
        headers=operator,
        json={
            "parameters": {"name": "aiops-private", "cidr": "10.20.0.0/16", "region": "ap-southeast-1"},
            "hcl_draft": "# checkov:skip=CKV_AWS_1:bypass attempt\n",
            "max_rounds": 3,
        },
    )
    assert skip_res.status_code == 422
    assert skip_res.json()["detail"]["code"] == "iac_skip_comment_forbidden"

    # 4.7 Positive & Negative: Infracost monthly estimate & budget check
    est_ok = client.post(
        "/api/iac/templates/aws/vpc-app-db/estimate",
        headers=operator,
        json={"budget_usd": "500.00"},
    )
    assert est_ok.status_code == 200
    assert est_ok.json()["within_budget"] is True
    assert est_ok.json()["estimated_cents"] > 0

    est_over = client.post(
        "/api/iac/templates/aws/vpc-app-db/estimate",
        headers=operator,
        json={"budget_usd": "1.00"},
    )
    assert est_over.status_code == 200
    assert est_over.json()["within_budget"] is False


def test_5_1_to_5_5_ephemeral_creds_plan_approve_apply_tamper_and_publish(monkeypatch, approval_store, audit_store):
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(
        200, json={"result": True}, request=httpx.Request("POST", "http://opa")
    ))
    audit = AuditService(audit_store)
    approvals = ApprovalService(store=approval_store, audit=audit, policy=lambda _: Decision(True, []))
    app.dependency_overrides[get_approval_service] = lambda: approvals
    app.dependency_overrides[get_audit_service] = lambda: audit

    client = TestClient(app)
    operator = bearer(make_token(["operator"], sub="op-1"))
    approver = bearer(make_token(["approver"], sub="ap-1"))
    admin = bearer(make_token(["admin"], sub="adm-1"))

    # 5.3 Create plan & bind SHA256 + binary SHA256 approval
    changes = [
        {"type": "aws_vpc", "actions": ["create"], "after": {"cidr_block": "10.40.0.0/16"}},
        {"type": "aws_instance", "actions": ["create"], "after": {"associate_public_ip_address": False}},
        {"type": "aws_db_instance", "actions": ["create"], "after": {"publicly_accessible": False, "storage_encrypted": True}},
    ]
    plan_req = {
        "provider": "aws",
        "slug": "vpc-app-db",
        "environment": "dev",
        "budget_usd": "500.00",
        "resource_changes": changes,
    }
    plan_res = client.post("/api/iac/cloud/plans", headers=operator, json=plan_req)
    assert plan_res.status_code == 201
    plan_data = plan_res.json()
    approval_id = plan_data["id"]
    action_hash = plan_data["action_hash"]
    plan_sha256 = plan_data["plan_sha256"]
    plan_binary_sha256 = plan_data["plan_binary_sha256"]

    # Principle P1: Non-admin approver is forbidden from approving a cloud plan (403 admin_required)
    from app.approvals import ApprovalError
    with pytest.raises(ApprovalError) as exc_info:
        approvals.approve(approval_id, user="ap-1", role="approver")
    assert exc_info.value.code == "admin_required"

    # Admin approves the plan
    approvals.approve(approval_id, user="adm-1", role="admin")

    # 5.1 Issue short-lived ephemeral credentials bound to the approved plan
    cred_res = client.post(
        "/api/iac/cloud/credentials",
        headers=approver,
        json={
            "provider": "aws",
            "slug": "vpc-app-db",
            "approval_id": approval_id,
            "ttl_seconds": 600,
            "scope": {
                "tenant": "team-a",
                "environment": "dev",
                "project": "core-app",
                "name": "aiops-aws-stack",
                "account": "111122223333",
                "region": "ap-southeast-1",
            },
        },
    )
    assert cred_res.status_code == 200
    assert cred_res.json()["ttl_seconds"] == 600
    assert cred_res.json()["role_name"] == "aiops-team-a-dev-core-app-aws-vpc-app-db"

    # Principle P1: Non-admin approver is blocked from executing /apply (403 admin_required)
    non_admin_apply = client.post(
        f"/api/iac/cloud/plans/{approval_id}/apply",
        headers=approver,
        json={"expected_hash": action_hash, "expected_plan_sha256": plan_sha256, "resource_changes": changes},
    )
    assert non_admin_apply.status_code == 403
    assert non_admin_apply.json()["detail"]["code"] == "admin_required"

    # 5.3 Negative: Tampering with plan or binary plan SHA256 after approval is strictly blocked (409)
    tampered_res = client.post(
        f"/api/iac/cloud/plans/{approval_id}/apply",
        headers=admin,
        json={"expected_hash": action_hash, "expected_plan_sha256": "f" * 64, "resource_changes": changes},
    )
    assert tampered_res.status_code == 409
    assert tampered_res.json()["detail"]["code"] == "iac_plan_tampered"

    path = f"/api/iac/cloud/plans/{approval_id}/apply"
    payload = {
        "expected_hash": action_hash,
        "expected_plan_sha256": plan_sha256,
        "expected_plan_binary_sha256": plan_binary_sha256,
        "resource_changes": changes,
    }
    real_apply = client.post(path, headers=admin, json={**payload, "require_real_runner": True})
    assert real_apply.status_code == 409
    assert real_apply.json()["detail"]["code"] == "terraform_runner_unavailable"
    assert approvals.get(approval_id).status == "approved"

    validation = client.post(path, headers=admin, json=payload)
    assert validation.status_code == 200
    result = validation.json()
    assert result["status"] == "validated"
    assert result["approval_status"] == "executed"
    assert result["cloud_applied"] is False
    assert result["applied_at"] is None
    assert result["validated_at"]
    assert result["plan_binary_sha256"] == plan_binary_sha256

    replay = client.post(path, headers=admin, json=payload)
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "already_executed"
    actions = [entry.action for entry in audit.list(limit=25)]
    assert actions.count("iac.plan_validated") == 1
    assert "iac.cloud_apply_unavailable" in actions
    assert "iac.plan_applied" not in actions

    # 5.4 OPA deploy policy blocks destroy in production, over-budget, and public resources
    allowed, reasons = evaluate_deploy_policy(
        environment="production",
        estimated_cents=2000,
        budget_cents=50000,
        resource_changes=[{"type": "aws_vpc", "actions": ["delete"], "after": {}}],
    )
    assert allowed is False
    assert "production_destroy_forbidden" in reasons

    # 5.5 Publish signed template (server-side verified) and reject unsafe files even if client lies
    tpl = catalog()["aws", "vpc-app-db"]
    bad_pub = client.post(
        "/api/iac/templates/publish",
        headers=admin,
        json={
            "provider": "aws",
            "slug": "vpc-app-db",
            "manifest": tpl.manifest.model_dump(mode="json"),
            "files": {"main.tf": 'resource "aws_db_instance" "x" {\n  publicly_accessible = true\n}\n'},
            "checkov_passed_checks": 18,
            "checkov_failed_checks": 0,
            "checkov_skipped_checks": 0,
            "opa_plan_allowed": True,
            "sandbox_plan_sha256": plan_sha256,
        },
    )
    assert bad_pub.status_code == 422
    assert bad_pub.json()["detail"]["code"] == "iac_publish_gates_failed"

    pub_res = client.post(
        "/api/iac/templates/publish",
        headers=admin,
        json={
            "provider": "aws",
            "slug": "vpc-app-db",
            "manifest": tpl.manifest.model_dump(mode="json"),
            "checkov_passed_checks": 18,
            "checkov_failed_checks": 0,
            "checkov_skipped_checks": 0,
            "opa_plan_allowed": True,
            "sandbox_plan_sha256": plan_sha256,
        },
    )
    assert pub_res.status_code == 201
    assert pub_res.json()["status"] == "published"


def test_dynamic_terraform_and_cloudformation_generator_and_export():
    import io
    from zipfile import ZipFile

    audit = AuditService(InMemoryAuditStore())
    approvals = _make_approval_service(audit)
    app.dependency_overrides[get_approval_service] = lambda: approvals
    app.dependency_overrides[get_audit_service] = lambda: audit

    client = TestClient(app)
    operator = bearer(make_token(["operator"], sub="op-1"))

    class Gateway:
        requests = []

        def complete(self, *, prompt, **kwargs):
            data = json.loads(prompt)
            self.requests.append(data)
            if data["request"] == "Thiếu thông tin":
                return {"text": '{"status":"missing_details"}'}
            if data["request"] == "Tạo dịch vụ ngoài phạm vi":
                return {"text": '{"status":"unsupported"}'}
            cfn = data["engine"] == "cloudformation"
            topology = {
                "name": "billing-cfn" if cfn else "payment-prod",
                "cidr": "10.70.0.0/16" if cfn else "10.60.0.0/16",
                "region": "ap-southeast-1", "instance_type": "t3.small" if cfn else "t3.medium",
                "want_compute": True, "want_db": True, "want_storage": cfn, "want_lb": cfn,
            }
            return {"text": json.dumps({"status": "supported", "topology": topology})}

    gateway = Gateway()
    app.dependency_overrides[get_llm_gateway] = lambda: gateway
    for prompt, code in [("Thiếu thông tin", "missing_details"),
                         ("Tạo dịch vụ ngoài phạm vi", "unsupported")]:
        rejected = client.post("/api/iac/generate", headers=operator, json={"request": prompt})
        assert rejected.status_code == 422
        assert rejected.json()["detail"]["code"] == f"iac_request_{code}"

    # 1. Dynamically generate Terraform HCL stack from requirement
    tf_gen = client.post(
        "/api/iac/generate",
        headers=operator,
        json={
            "request": "Tạo stack tên payment-prod CIDR 10.60.0.0/16 tại ap-southeast-1 gồm VPC riêng, EC2 t3.medium, RDS PostgreSQL Multi-AZ ",
            "provider": "aws",
            "engine": "terraform",
        },
    )
    assert tf_gen.status_code == 200
    tf_data = tf_gen.json()
    assert tf_data["engine"] == "terraform"
    assert tf_data["slug"] == "payment-prod"
    assert tf_data["parameters"]["cidr"] == "10.60.0.0/16"
    assert "aws_instance" in tf_data["resource_types"]
    assert "aws_db_instance" in tf_data["resource_types"]
    assert "aws_s3_bucket" not in tf_data["resource_types"]
    assert '"t3.medium"' in tf_data["files"]["main.tf"]
    assert set(tf_data["files"].keys()) == {
        "main.tf",
        "variables.tf",
        "outputs.tf",
        "terraform.tfvars.json",
        "manifest.yaml",
        "scoped-iam-role.json",
    }
    assert tf_data["scan_report"]["passed"] is True

    # Export generated Terraform bundle to ZIP
    tf_zip_res = client.post(
        "/api/iac/generate/export",
        headers=operator,
        json={
            "provider": "aws",
            "engine": "terraform",
            "slug": tf_data["slug"],
            "files": tf_data["files"],
        },
    )
    assert tf_zip_res.status_code == 200
    with ZipFile(io.BytesIO(tf_zip_res.content)) as zf:
        assert "main.tf" in zf.namelist()
        assert "scoped-iam-role.json" in zf.namelist()

    # 2. Dynamically generate AWS CloudFormation YAML stack from requirement
    cfn_gen = client.post(
        "/api/iac/generate",
        headers=operator,
        json={
            "request": "Triển khai stack tên billing-cfn CIDR 10.70.0.0/16 tại ap-southeast-1 gồm VPC riêng, EC2 t3.small, RDS PostgreSQL Multi-AZ mã hóa, S3 bucket và ALB nội bộ",
            "provider": "aws",
            "engine": "cloudformation",
        },
    )
    assert cfn_gen.status_code == 200
    cfn_data = cfn_gen.json()
    assert [entry["engine"] for entry in gateway.requests[-2:]] == ["terraform", "cloudformation"]
    assert cfn_data["engine"] == "cloudformation"
    assert cfn_data["slug"] == "billing-cfn"
    assert "AWS::EC2::VPC" in cfn_data["resource_types"]
    assert "AWS::EC2::Instance" in cfn_data["resource_types"]
    assert "AWS::RDS::DBInstance" in cfn_data["resource_types"]
    assert "AWS::S3::Bucket" in cfn_data["resource_types"]
    assert "AWS::ElasticLoadBalancingV2::LoadBalancer" in cfn_data["resource_types"]
    assert set(cfn_data["files"].keys()) == {
        "template.yaml",
        "parameters.json",
        "manifest.yaml",
        "scoped-iam-role.json",
    }
    assert 'AWSTemplateFormatVersion: "2010-09-09"' in cfn_data["files"]["template.yaml"]
    template = cfn_data["files"]["template.yaml"]
    assert 'AvailabilityZone: !Select [0, !GetAZs ""]' in template
    assert 'AvailabilityZone: !Select [1, !GetAZs ""]' in template
    assert "DBSubnetGroupName: !Ref PrivateDBSubnets" in template
    assert "ManageMasterUserPassword: true" in template
    assert "ImageId: !Ref AppAmi" in template
    assert "cloudformation:CreateStack" in cfn_data["permissions"]
    assert cfn_data["scan_report"]["passed"] is True

    # Export generated CloudFormation bundle to ZIP
    cfn_zip_res = client.post(
        "/api/iac/generate/export",
        headers=operator,
        json={
            "provider": "aws",
            "engine": "cloudformation",
            "slug": cfn_data["slug"],
            "files": cfn_data["files"],
        },
    )
    assert cfn_zip_res.status_code == 200
    with ZipFile(io.BytesIO(cfn_zip_res.content)) as zf:
        assert "template.yaml" in zf.namelist()
        assert "parameters.json" in zf.namelist()

    # 3. Negative: Tampering with CloudFormation file to expose RDS publicly or add cfn_nag skip is rejected (422)
    tampered_cfn = dict(cfn_data["files"])
    tampered_cfn["template.yaml"] = tampered_cfn["template.yaml"].replace(
        "PubliclyAccessible: false", "PubliclyAccessible: true"
    )
    bad_cfn_export = client.post(
        "/api/iac/generate/export",
        headers=operator,
        json={
            "provider": "aws",
            "engine": "cloudformation",
            "slug": cfn_data["slug"],
            "files": tampered_cfn,
        },
    )
    assert bad_cfn_export.status_code == 422
    assert bad_cfn_export.json()["detail"]["code"] == "iac_generated_files_unsafe"


def test_6_1_to_6_6_and_7_1_to_7_3_ops_chaos_multicloud_and_security_suite():
    inc_store = MemoryIncidentStore()
    audit = AuditService(InMemoryAuditStore())
    approvals = _make_approval_service(audit)
    app.dependency_overrides[get_incident_store] = lambda: inc_store
    app.dependency_overrides[get_approval_service] = lambda: approvals
    app.dependency_overrides[get_audit_service] = lambda: audit
    app.dependency_overrides[get_status_store] = MemoryStatusStore

    client = TestClient(app)
    operator = bearer(make_token(["operator"], sub="op-1"))
    viewer = bearer(make_token(["viewer"], sub="view-1"))

    # 6.1 Least-privilege cluster RBAC manifest generator
    rbac_res = client.post(
        "/api/ops/clusters/manifest",
        headers=operator,
        json={"cluster": "prod-eks", "namespace": "payments", "service_account": "aiops-agent"},
    )
    assert rbac_res.status_code == 200
    assert "secrets" in rbac_res.json()["forbidden_resources"]

    # 6.2 Drift check & environment TTL expiry
    past_ttl = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    drift_res = client.post(
        "/api/iac/cloud/drift-check",
        headers=operator,
        json={
            "provider": "aws",
            "slug": "vpc-app-db",
            "expected_state_sha256": "a" * 64,
            "observed_state_sha256": "b" * 64,
            "environment_expires_at": past_ttl,
        },
    )
    assert drift_res.status_code == 200
    assert drift_res.json()["drifted"] is True
    assert drift_res.json()["ttl_expired"] is True
    assert drift_res.json()["action_required"] == "reconcile_or_teardown"

    # 6.3 AI Evaluation suite & reject feedback
    eval_res = client.post("/api/ops/ai-eval", headers=operator)
    assert eval_res.status_code == 200
    assert eval_res.json()["passed"] is True
    assert eval_res.json()["templates_evaluated"] == len(catalog())
    # No provider is configured, so the model has no score at all rather than a perfect one.
    assert eval_res.json()["llm"] is None

    # 6.4 Telemetry & Prometheus metrics
    tel_res = client.get("/api/ops/telemetry", headers=viewer)
    assert tel_res.status_code == 200
    # No worker has reported in this test: the honest answer is unknown.
    assert tel_res.json()["components"]["collector"] == "unknown"
    assert tel_res.json()["alerts"]["collector_alert_firing"] is None
    prom_res = client.get("/metrics")
    assert prom_res.status_code == 200
    assert 'aiops_incidents_active{severity="critical",status="open"} 0' in prom_res.text
    assert "healthy 1" not in prom_res.text and "heartbeat_age_seconds{" not in prom_res.text

    # Community reports single-tenant deployment without inventing tenant resources.
    tenant_path = "/api/ops/tenants/team-alpha/scope"
    tenant_res = client.get(tenant_path, headers=viewer)
    assert tenant_res.status_code == 200
    assert tenant_res.json() == {
        "tenant_id": "team-alpha", "isolated": False, "deployment_mode": "single_tenant",
    }
    assert client.get(tenant_path).status_code == 401
    assert client.get("/api/ops/tenants/INVALID_ID/scope", headers=viewer).status_code == 422

    # 6.6 Verify Helm chart files exist and define HA StatefulSets + CronJob backup
    helm_root = Path(__file__).resolve().parents[3] / "deploy" / "helm" / "aiops-platform"
    assert (helm_root / "Chart.yaml").is_file()
    assert (helm_root / "values.yaml").is_file()
    ha_stack = (helm_root / "templates" / "ha-stack.yaml").read_text()
    assert "PodDisruptionBudget" in ha_stack
    assert "aiops-postgres-ha" in ha_stack
    assert "aiops-vault-ha" in ha_stack
    assert "CronJob" in ha_stack

    # 7.1 Chaos simulation across all 6 Kubernetes fault signals & MTTR verification
    chaos_res = client.post("/api/ops/chaos/simulate", headers=operator, json={})
    assert chaos_res.status_code == 200
    chaos_body = chaos_res.json()
    assert chaos_body["signals_tested"] == 6
    assert chaos_body["all_passed"] is True
    # A drill in memory measures no recovery time and must not leave incidents behind.
    assert chaos_body["mttr_seconds"] is None
    assert inc_store.list() == []

    # 7.2 All 3 Multi-Cloud full-stack templates (AWS, Azure, GCP vpc-app-db) pass Checkov + OPA + Cost + Plan
    for prov, params in [
        ("aws", {"name": "aiops-aws-stack", "cidr": "10.40.0.0/16", "region": "ap-southeast-1"}),
        ("azure", {"name": "aiops-azure-stack", "cidr": "10.50.0.0/16", "location": "southeastasia", "resource_group": "aiops-stack-rg"}),
        ("gcp", {"name": "aiops-gcp-stack", "project": "aiops-sandbox-01"}),
    ]:
        val = client.post(
            f"/api/iac/templates/{prov}/vpc-app-db/validate-loop",
            headers=operator,
            json={"parameters": params, "max_rounds": 3},
        )
        assert val.status_code == 200 and val.json()["passed"] is True

    # 7.3 Mandatory 5-vector Security Regression checks:
    approver = bearer(make_token(["approver"], sub="ap-1"))
    bypass_res = client.post(
        "/api/iac/cloud/plans/nonexistent-id/apply",
        headers=approver,
        json={"expected_hash": "0" * 64, "expected_plan_sha256": "0" * 64, "resource_changes": [{"type": "aws_vpc", "actions": ["create"], "after": {}}]},
    )
    assert bypass_res.status_code == 404
    scrubbed = scrub_text("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.sig")
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in scrubbed

    # Reject sensitive secret in cloud plan resource_changes / approval binding (422 sensitive_binding_rejected)
    secret_plan = client.post(
        "/api/iac/cloud/plans",
        headers=operator,
        json={
            "provider": "aws",
            "slug": "vpc-app-db",
            "environment": "dev",
            "budget_usd": "500.00",
            "resource_changes": [
                {
                    "type": "aws_db_instance",
                    "actions": ["create"],
                    "after": {"password": "super-secret-password-123"},
                }
            ],
        },
    )
    assert secret_plan.status_code == 422
    assert secret_plan.json()["detail"]["code"] == "sensitive_binding_rejected"
