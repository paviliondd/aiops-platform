"""The audit page names what an id stands for, without changing the log and without showing what the reader may not see."""
import uuid
from types import SimpleNamespace

from app import audit_names, experience, main, routes_audit
from app.approvals import ApprovalService
from app.audit import AuditService, InMemoryAuditStore
from app.auth import User
from app.deps import get_approval_service, get_audit_service, get_documents, get_log_store
from app.logscan import MemoryLogStore
from app.policy import Decision

from .fakes import api, auth, documents, problem, registry_for  # noqa: F401
from .test_approvals import RESTART
from .test_clusters import config, incident_store  # noqa: F401

LESSON = {"cluster_id": "local", "namespace": "shop", "workload": "Deployment/web"}


def prepared(approval_store, incident_store, documents, tmp_path):  # noqa: F811
    audit = AuditService(InMemoryAuditStore())
    approvals = ApprovalService(approval_store, audit, lambda *_: Decision(True, []))
    request = approvals.create(requested_by="operator1", role="operator", environment="staging", actions=[RESTART])
    row = incident_store.record(problem("web"))[0]
    patterns = MemoryLogStore(); patterns.patterns["p" * 32] = {"id": "p" * 32, "cluster_id": "local", "namespace": "shop", "workload": "Deployment/web", "template": "could not reach <*>"}
    documents.put(experience.KIND, "lesson-1", LESSON)
    for action, target in (("incident.acknowledge", row["id"]), ("error_pattern.muted", "p" * 32), ("lesson.voted", "lesson-1"), ("incident.note", str(uuid.uuid4())), ("auth.login", "")): audit.record("lan", action, target)
    return SimpleNamespace(audit=audit, approvals=approvals, request=request, row=row, patterns=patterns, cfg=config(tmp_path))


def test_ids_in_the_log_get_names(approval_store, incident_store, documents, tmp_path, monkeypatch):  # noqa: F811
    w = prepared(approval_store, incident_store, documents, tmp_path)
    client = api(w.cfg, incident_store)
    main.app.dependency_overrides |= {get_audit_service: lambda: w.audit, get_approval_service: lambda: w.approvals, get_log_store: lambda: w.patterns, get_documents: lambda: documents}
    body = client.get("/api/audit", headers=auth("approver")).json()
    names = body["names"]
    assert names[w.row["id"]] == {"kind": "incident", "id": w.row["id"], "name": "web", "cluster_id": "local", "namespace": "shop"}
    asked = names[w.request.id]
    assert asked["kind"] == "approval" and asked["requested_by"] == "operator1" and asked["actions"][0]["type"] == RESTART["type"] and asked["actions"][0]["name"] == RESTART["name"]
    assert names["p" * 32]["text"] == "could not reach <*>" and names["lesson-1"]["name"] == "web"
    assert len(names) == 4 and "" not in names and body["people"] == {}  # an incident that is gone keeps its id
    # The stored entries and the export are as they were written.
    assert w.audit.verify().ok and "names" not in client.get("/api/audit/export", headers=auth("approver")).json()
    assert client.get("/api/audit", headers=auth("operator")).status_code == 403


def test_names_are_not_shown_to_people_who_may_not_see_the_thing(approval_store, incident_store, documents, tmp_path):  # noqa: F811
    w = prepared(approval_store, incident_store, documents, tmp_path)
    registry = registry_for(w.cfg.model_copy(update={"subjects": ("someone-else",)}))
    stranger = User(sub="x", username="x", email=None, roles=["approver"], role="approver")
    found = audit_names.Names(stranger, registry, w.approvals, incident_store, w.patterns, documents).of(w.audit.list(50))
    assert {n["kind"] for n in found.values()} <= {"approval"}  # this request names no cluster, so it is open to everyone who may approve
    limited = User(sub="x", username="x", email=None, roles=["approver"], role="approver", scopes={"local": ["pay"]})
    assert audit_names.Names(limited, registry, w.approvals, incident_store, w.patterns, documents).of(w.audit.list(50)) == {}


def test_local_accounts_are_shown_by_the_name_people_know(monkeypatch):
    monkeypatch.setattr(routes_audit.settings, "auth_mode", "local")
    rows = [{"username": "lan", "display_name": "Lan (on-call)"}, {"username": "minh", "display_name": ""}, {"username": "other", "display_name": "Not in the log"}]
    monkeypatch.setattr(routes_audit, "get_local_auth", lambda: SimpleNamespace(store=SimpleNamespace(list=lambda: rows)))
    assert routes_audit.people({"lan", "minh"}) == {"lan": "Lan (on-call)"}
    monkeypatch.setattr(routes_audit.settings, "auth_mode", "oidc"); assert routes_audit.people({"lan"}) == {}
