import base64
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.approvals import ApprovalService, InMemoryApprovalStore
from app.audit import AuditService, InMemoryAuditStore
from app.clusters import ClusterConfig, KubeReader, Registry
from app.deps import get_approval_service, get_audit_service, get_llm_gateway
from app.execution import ExecutionService, MemoryExecutionStore
from app.incidents import IncidentService, MemoryIncidentStore
from app.main import app
from app.routes_clusters import get_incident_store, get_registry
from app.routes_execution import get_execution_service
from .helpers import bearer, make_token
from .test_llm import ANTHROPIC_OK, Net, cfg, make_gw

POD = {
    "kind": "Pod",
    "metadata": {"name": "web-1", "namespace": "shop", "uid": "uid-1", "resourceVersion": "42"},
    "spec": {"containers": [{"name": "web", "image": "nginx:stable"}]},
    "status": {
        "containerStatuses": [
            {
                "name": "web",
                "state": {"waiting": {"reason": "CrashLoopBackOff"}},
                "lastState": {"terminated": {"reason": "OOMKilled"}},
            }
        ]
    },
}


def setup_env(tmp_path):
    token = tmp_path / "token"
    payload = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 600}).encode()).decode().rstrip("=")
    token.write_text("header." + payload + ".signature")
    c_shop = ClusterConfig(
        id="local",
        display_name="Local",
        environment="dev",
        server="https://cluster.example",
        ca_file=str(tmp_path / "ca"),
        token_file=str(token),
        namespaces=("shop",),
        subjects=("sub-tester",),
    )
    c_other = ClusterConfig(
        id="other",
        display_name="Other",
        environment="dev",
        server="https://other.example",
        ca_file=str(tmp_path / "ca"),
        token_file=str(token),
        namespaces=("payments",),
        subjects=("sub-other",),
    )
    reg = Registry(json.dumps([c_shop.model_dump(mode="json"), c_other.model_dump(mode="json")]))
    inc_store = MemoryIncidentStore()
    audit = AuditService(InMemoryAuditStore())
    approvals = ApprovalService(InMemoryApprovalStore(), audit, lambda _doc: {"allow": True, "reasons": []})
    exec_store = MemoryExecutionStore()
    exec_svc = ExecutionService(approvals, reg, exec_store, audit)

    def handle(req):
        if req.url.path.endswith("/log"):
            return httpx.Response(200, text="container exited with code 137")
        if req.url.path.endswith("/events"):
            return httpx.Response(200, json={"items": [{"reason": "BackOff", "message": "Back-off restarting failed container"}]})
        return httpx.Response(200, json={"items": [POD]})

    svc = IncidentService(inc_store, audit)
    items = svc.collect(KubeReader(c_shop, httpx.MockTransport(handle)), "shop", "tester")
    inc_id = items[0]["id"]
    return reg, inc_store, approvals, exec_svc, audit, inc_id


def test_incident_ask_enforces_acl_schema_and_citation_grounding(tmp_path):
    reg, inc_store, approvals, exec_svc, audit, inc_id = setup_env(tmp_path)
    valid_answer = {
        "answer": "Container web bị OOMKilled và đang ở trạng thái CrashLoopBackOff theo pod status và events.",
        "cited_evidence": ["pod", "events", "logs"],
        "insufficient_evidence": True,
        "missing_telemetry": ["Prometheus container_memory_working_set_bytes"],
    }
    provider = Net(anthropic=(200, {**ANTHROPIC_OK, "content": [{"type": "text", "text": json.dumps(valid_answer)}]}))
    gateway, _ = make_gw([cfg()], net=provider)

    app.dependency_overrides[get_registry] = lambda: reg
    app.dependency_overrides[get_incident_store] = lambda: inc_store
    app.dependency_overrides[get_audit_service] = lambda: audit
    app.dependency_overrides[get_llm_gateway] = lambda: gateway
    try:
        client = TestClient(app)
        viewer = bearer(make_token(["viewer"]))
        operator = bearer(make_token(["operator"]))
        outsider = bearer(make_token(["operator"], sub="sub-outsider"))

        assert client.post(f"/api/incidents/{inc_id}/ask", headers=viewer, json={"question": "Tại sao pod lỗi?"}).status_code == 403
        assert client.post(f"/api/incidents/{inc_id}/ask", headers=outsider, json={"question": "Tại sao pod lỗi?"}).status_code == 403
        assert client.post(f"/api/incidents/{inc_id}/ask", headers=operator, json={"question": "password=my-secret-123"}).status_code == 422

        res = client.post(f"/api/incidents/{inc_id}/ask", headers=operator, json={"question": "Tại sao pod lỗi?"})
        assert res.status_code == 200
        assert res.headers["cache-control"] == "private, no-store"
        body = res.json()
        assert body["incident_id"] == inc_id
        assert body["cited_evidence"] == ["pod", "events", "logs"]
        assert body["insufficient_evidence"] is True

        # Cite an empty/unavailable evidence key ('metrics' is empty {}) -> must fail closed with 502
        bad_cite = {**valid_answer, "cited_evidence": ["metrics"]}
        provider_bad = Net(anthropic=(200, {**ANTHROPIC_OK, "content": [{"type": "text", "text": json.dumps(bad_cite)}]}))
        gw_bad, _ = make_gw([cfg()], net=provider_bad)
        app.dependency_overrides[get_llm_gateway] = lambda: gw_bad
        res_bad = client.post(f"/api/incidents/{inc_id}/ask", headers=operator, json={"question": "Metrics có gì?"})
        assert res_bad.status_code == 502
        assert res_bad.json() == {"detail": {"code": "investigation_failed_review_required"}}
    finally:
        app.dependency_overrides.clear()


def test_decisions_overview_correlates_rca_and_filters_by_cluster_acl(tmp_path):
    reg, inc_store, approvals, exec_svc, audit, inc_id = setup_env(tmp_path)
    inc_store.finish_rca(
        inc_id,
        {"root_cause": "Container OOMKilled under load", "confidence": 0.85, "actions": []},
        "complete",
    )
    app.dependency_overrides[get_registry] = lambda: reg
    app.dependency_overrides[get_incident_store] = lambda: inc_store
    app.dependency_overrides[get_approval_service] = lambda: approvals
    app.dependency_overrides[get_execution_service] = lambda: exec_svc
    app.dependency_overrides[get_audit_service] = lambda: audit
    try:
        client = TestClient(app)
        viewer = bearer(make_token(["viewer"]))
        outsider = bearer(make_token(["viewer"], sub="sub-outsider"))

        res = client.get("/api/decisions", headers=viewer)
        assert res.status_code == 200
        assert res.headers["cache-control"] == "private, no-store"
        data = res.json()
        assert data["summary"]["incidents_total"] == 1
        assert data["summary"]["rca_completed"] == 1
        assert data["incidents"][0]["id"] == inc_id
        assert data["incidents"][0]["root_cause"] == "Container OOMKilled under load"

        res_outsider = client.get("/api/decisions", headers=outsider)
        assert res_outsider.status_code == 200
        assert res_outsider.json()["summary"]["incidents_total"] == 0
        assert res_outsider.json()["incidents"] == []
    finally:
        app.dependency_overrides.clear()
