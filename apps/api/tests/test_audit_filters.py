from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.audit import AuditService
from app.deps import get_audit_service
from app.main import app
from .helpers import bearer, make_token


def test_audit_filters_before_pagination_and_export_is_read_only(audit_store):
    def clock(day):
        return lambda: datetime(2026, 11, day, 12, tzinfo=timezone.utc)

    for day, actor, action in [
        (1, "alice", "job.started"),
        (2, "alice", "job.started"),
        (3, "alice", "job.started"),
        (4, "alice", "job.started"),
        (3, "bob", "job.started"),
        (3, "alice", "job.completed"),
    ]:
        AuditService(audit_store, clock(day)).record(actor, action)
    audit = AuditService(audit_store)
    app.dependency_overrides[get_audit_service] = lambda: audit
    client = TestClient(app)
    filters = {"actor": "alice", "action": "job.started", "since": "2026-11-02T19:00:00+07:00", "until": "2026-11-04T12:00:00Z"}
    approver = bearer(make_token(["approver"]))
    first = client.get("/api/audit", params={**filters, "limit": 1}, headers=approver)
    assert [entry["seq"] for entry in first.json()["items"]] == [3]
    next_page = client.get("/api/audit", params={**filters, "before": first.json()["next_before"]}, headers=approver)
    assert [entry["seq"] for entry in next_page.json()["items"]] == [2]
    assert client.get("/api/audit/export", headers=bearer(make_token(["viewer"]))).status_code == 403
    assert client.get("/api/audit/export", params={"since": "2026-11-04T12:00:00"}, headers=approver).status_code == 422
    report = client.get("/api/audit/export", params=filters, headers=approver)
    assert report.headers["cache-control"] == "no-store"
    assert [entry["seq"] for entry in report.json()["items"]] == [3, 2]
    assert audit.list(1)[0].action == "audit.exported"
    assert audit.verify().ok
