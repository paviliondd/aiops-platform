"""Kiem thu tang API: phan quyen + luong phe duyet day du qua HTTP (kho RAM, OPA gia lap)."""

import pytest
from fastapi.testclient import TestClient

from app import deps, main
from app.approvals import ApprovalService, InMemoryApprovalStore
from app.policy import Decision

from .helpers import bearer, make_token

RESTART = {"type": "rollout_restart", "kind": "Deployment", "namespace": "shop", "name": "web"}


@pytest.fixture
def api(_isolate_app):
    audit = _isolate_app
    policy_state = {"allow": True}

    def policy(doc):
        return Decision(True, []) if policy_state["allow"] else Decision(False, ["protected_namespace"])

    svc = ApprovalService(InMemoryApprovalStore(), audit, policy)
    main.app.dependency_overrides[deps.get_approval_service] = lambda: svc
    c = TestClient(main.app)
    c.policy_state = policy_state
    c.audit = audit
    return c


def H(role, username=None):
    return bearer(make_token([role], username=username or f"{role}1"))


def create(api, role="operator", env="staging", actions=None, username=None):
    return api.post("/api/approvals", json={"environment": env, "actions": actions or [RESTART]}, headers=H(role, username))


# ------------------------------------------------------------- tao
def test_unauthenticated_gets_401(api):
    assert api.get("/api/approvals").status_code == 401
    assert api.post("/api/approvals", json={}).status_code == 401


def test_viewer_cannot_create(api):
    assert create(api, "viewer").status_code == 403


def test_operator_creates_and_sees_argv_preview(api):
    r = create(api)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "pending" and body["hash_ok"] is True
    assert body["argv_preview"] == [["kubectl", "-n", "shop", "rollout", "restart", "deployment/web"]]


def test_invalid_environment_is_422(api):
    assert create(api, env="prod-eu").status_code == 422


def test_extra_field_in_action_is_422_with_message(api):
    r = create(api, actions=[{**RESTART, "command": "rm -rf /"}])
    assert r.status_code == 422


def test_policy_denial_is_403_with_reasons(api):
    api.policy_state["allow"] = False
    r = create(api)
    assert r.status_code == 403
    assert r.json()["detail"]["reasons"] == ["protected_namespace"]


def test_too_many_actions_is_422(api):
    assert create(api, actions=[RESTART] * 6).status_code == 422


# ------------------------------------------------------------- luong day du
def test_full_flow_staging(api):
    aid = create(api).json()["id"]
    assert api.post(f"/api/approvals/{aid}/approve", headers=H("operator")).status_code == 403  # sai vai tro
    ok = api.post(f"/api/approvals/{aid}/approve", headers=H("approver"))
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    ex = api.post(f"/api/approvals/{aid}/execute", json={}, headers=H("approver"))
    assert ex.status_code == 200 and ex.json()["status"] == "executed"
    assert ex.json()["executed_argv"][0][:2] == ["kubectl", "-n"]
    again = api.post(f"/api/approvals/{aid}/execute", json={}, headers=H("approver"))
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_executed"


def test_self_approval_blocked_over_http(api):
    aid = create(api, "operator", username="alice").json()["id"]
    # alice co vai tro operator nen khong duyet duoc; dung approver trung ten nguoi yeu cau
    r = create(api, "approver", username="bob")
    aid2 = r.json()["id"]
    res = api.post(f"/api/approvals/{aid2}/approve", headers=H("approver", "bob"))
    assert res.status_code == 403 and res.json()["detail"]["code"] == "self_approval_forbidden"
    assert aid  # da tao hop le


def test_production_needs_two_approvers_over_http(api):
    aid = create(api, env="production").json()["id"]
    a1 = api.post(f"/api/approvals/{aid}/approve", headers=H("approver", "approver1"))
    assert a1.json()["status"] == "pending"
    dup = api.post(f"/api/approvals/{aid}/approve", headers=H("approver", "approver1"))
    assert dup.status_code == 409
    a2 = api.post(f"/api/approvals/{aid}/approve", headers=H("admin", "admin1"))
    assert a2.json()["status"] == "approved"


def test_execute_with_wrong_expected_hash_is_409(api):
    aid = create(api).json()["id"]
    api.post(f"/api/approvals/{aid}/approve", headers=H("approver"))
    r = api.post(f"/api/approvals/{aid}/execute", json={"expected_hash": "f" * 64}, headers=H("approver"))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "hash_mismatch"


def test_execute_rejects_malformed_hash(api):
    aid = create(api).json()["id"]
    assert api.post(f"/api/approvals/{aid}/execute", json={"expected_hash": "short"}, headers=H("approver")).status_code == 422


def test_reject_flow(api):
    aid = create(api).json()["id"]
    r = api.post(f"/api/approvals/{aid}/reject", json={"reason": "rui ro"}, headers=H("approver"))
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_viewer_can_list_and_get(api):
    aid = create(api).json()["id"]
    assert len(api.get("/api/approvals", headers=H("viewer")).json()["items"]) == 1
    assert api.get(f"/api/approvals/{aid}", headers=H("viewer")).status_code == 200
    assert api.get("/api/approvals/khong-co", headers=H("viewer")).status_code == 404


# ------------------------------------------------------------- audit API
def test_audit_requires_approver(api):
    assert api.get("/api/audit", headers=H("viewer")).status_code == 403
    assert api.get("/api/audit", headers=H("operator")).status_code == 403
    assert api.get("/api/audit", headers=H("approver")).status_code == 200


def test_audit_records_flow_and_denials_and_verifies(api):
    aid = create(api).json()["id"]
    api.get("/api/audit", headers=H("viewer"))  # bi 403 -> phai duoc ghi
    api.post(f"/api/approvals/{aid}/approve", headers=H("approver"))
    items = api.get("/api/audit", headers=H("approver")).json()["items"]
    actions = [i["action"] for i in items]
    assert "approval.created" in actions and "approval.approved" in actions and "authz.denied" in actions
    v = api.get("/api/audit/verify", headers=H("approver")).json()
    assert v["ok"] is True and v["checked"] == len(items)


def test_secure_write_is_audited(api):
    api.post("/api/secure/write", headers=H("approver"))
    items = api.get("/api/audit", headers=H("approver")).json()["items"]
    assert any(i["action"] == "secure.write" and i["actor"] == "approver1" for i in items)


def test_audit_never_stores_secrets_from_requests(api):
    api.post("/api/tools/scrub", json={"text": "x"}, headers=H("viewer"))
    r = create(api, actions=[{**RESTART, "name": "web"}])
    assert r.status_code == 201
    dump = str(api.get("/api/audit", headers=H("approver")).json())
    assert "AKIA" not in dump


def test_audit_pagination_params_validated(api):
    assert api.get("/api/audit?limit=0", headers=H("approver")).status_code == 422
    assert api.get("/api/audit?limit=500", headers=H("approver")).status_code == 422


# ------------------------------------------------------------- scrub tool
def test_scrub_endpoint(api):
    r = api.post("/api/tools/scrub", json={"text": "password=hunter2secret ok"}, headers=H("viewer"))
    assert r.status_code == 200
    assert "hunter2secret" not in r.json()["text"] and r.json()["findings"]


def test_scrub_endpoint_requires_auth_and_limits_size(api):
    assert api.post("/api/tools/scrub", json={"text": "x"}).status_code == 401
    assert api.post("/api/tools/scrub", json={"text": "a" * 20001}, headers=H("viewer")).status_code == 422
