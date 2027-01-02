import copy
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import lifecycle, main
from app.audit import AuditService, InMemoryAuditStore
from app.clusters import ClusterError, Registry
from app.incidents import IncidentService
from app.incident_history import history_view
from app.notifications import Notifier
from app.routes_clusters import get_incident_store, get_registry

from .helpers import bearer, make_token
from .test_clusters import POD, config, incident_store, reader

GOOD = {"root_cause": "Memory limit too low", "explanation": "x", "confidence": 0.4, "actions": []}


def pod(name, uid, replica="web-6d4cf56db6", reason="CrashLoopBackOff", healthy=False):
    row = copy.deepcopy(POD)
    row["metadata"].update(name=name, uid=uid, labels={"pod-template-hash": replica.rsplit("-", 1)[1]},
                           ownerReferences=[{"apiVersion": "apps/v1", "kind": "ReplicaSet", "name": replica, "uid": "rs", "controller": True}])
    row["status"] = {"phase": "Running", "containerStatuses": [{"name": "web", "ready": healthy, "restartCount": 0,
                     "state": {"running": {}} if healthy else {"waiting": {"reason": reason}}}]}
    if healthy:
        row["status"]["conditions"] = [{"type": "Ready", "status": "True"}]
    return row


def reader_with(tmp_path, *pods):
    r = reader(config(tmp_path))
    r.pods = lambda ns: list(pods)
    r.events = lambda ns, uid: []
    return r


def service(store, notifier=None):
    return IncidentService(store, AuditService(InMemoryAuditStore()), notifier)


def test_replaced_pods_stay_one_incident_per_workload(incident_store, tmp_path):
    svc = service(incident_store)
    ids = {svc.collect(reader_with(tmp_path, pod(f"web-{i}", f"u{i}")), "shop", "op")[0]["id"] for i in range(3)}
    assert len(ids) == 1 and len(incident_store.list()) == 1
    assert incident_store.list()[0]["workload"] == {"kind": "Deployment", "name": "web"}


def test_different_workloads_are_separate_incidents(incident_store, tmp_path):
    rows = service(incident_store).collect(reader_with(tmp_path, pod("web-1", "u1"), pod("api-1", "u2", "api-7f9c6b5d44")), "shop", "op")
    assert {r["workload"]["name"] for r in rows} == {"web", "api"}


def test_polling_does_not_grow_the_audit_log(incident_store, tmp_path, monkeypatch):
    svc, start = service(incident_store), datetime.now(timezone.utc)
    for i in range(12):
        monkeypatch.setattr("app.incidents.utcnow", lambda i=i: start + timedelta(seconds=30 * i))
        svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")
    assert [e.action for e in svc.audit.list()] == ["incident.created"]
    assert incident_store.list()[0]["occurrences"] == 6  # one per minute, however often the cluster is read


def test_repeat_sightings_do_not_reread_logs(incident_store, tmp_path):
    svc, calls = service(incident_store), []
    r = reader_with(tmp_path, pod("web-1", "u1"))
    r.logs = lambda *a: calls.append(a) or "x"
    svc.collect(r, "shop", "op"); first = len(calls)
    svc.collect(r, "shop", "op")
    assert first > 0 and len(calls) == first


def test_a_replaced_pod_that_fails_for_another_reason_gets_a_new_diagnosis(incident_store, tmp_path):
    svc, log = service(incident_store), ["getaddrinfo ENOTFOUND db"]
    def look(name):
        r = reader_with(tmp_path, pod(name, name)); r.logs = lambda *a: log[0]
        return svc.collect(r, "shop", "op")[0]
    first = look("web-1"); same = look("web-2")
    assert [d["diagnosis"]["findings"][0]["rule"] for d in (first, same)] == ["dns", "dns"] and same["pod"] == "web-2" and same["evidence_hash"] == first["evidence_hash"]
    log[0] = "FATAL: password authentication failed for user shop"
    changed = look("web-3")
    assert changed["id"] == first["id"] and changed["diagnosis"]["findings"][0]["rule"] == "db-auth" and changed["timeline"][-1]["kind"] == "cause_changed"
    assert [e.action for e in reversed(svc.audit.list())] == ["incident.created", "incident.cause_changed"] and len(incident_store.evidence_history(first["id"])) == 2


def test_an_incident_recovers_when_its_workload_was_deleted(incident_store, tmp_path):
    from app.clusters import ClusterError
    svc = service(incident_store); svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")
    r, answer = reader_with(tmp_path), [ClusterError("kubernetes_unavailable", 502)]
    def workload(ns, kind, name): raise answer[0]
    r.workload = workload
    def state(): svc.collect(r, "shop", "op", incident_store.active()); return incident_store.list()[0]["observation"]["state"]
    assert state() == "unknown"  # the cluster did not say that it is gone
    answer[0] = ClusterError("kubernetes_unavailable", 502, missing=True)
    assert state() == "not_observed"


def test_new_signal_updates_evidence_and_asks_for_new_analysis(incident_store, tmp_path):
    svc = service(incident_store)
    row = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]
    svc.analyze(row["id"], SimpleNamespace(complete=lambda **k: {"text": json.dumps(GOOD), "model": "m"}), "op")
    updated = svc.collect(reader_with(tmp_path, pod("web-2", "u2", reason="OOMKilled")), "shop", "op")[0]
    assert updated["signals"] == ["CrashLoopBackOff", "OOMKilled"] and updated["severity"] == "critical"
    assert updated["analysis_status"] == "not_started" and updated["plan"] is None
    assert len(incident_store.evidence_history(row["id"])) == 2
    # The earlier analysis is still there with the evidence hash it was based on.
    assert incident_store.list_analyses(row["id"])[0]["evidence_hash"] == row["evidence_hash"]


def test_failed_analysis_can_be_retried(incident_store, tmp_path):
    svc = service(incident_store)
    row = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]
    with pytest.raises(ClusterError):
        svc.analyze(row["id"], SimpleNamespace(complete=lambda **k: {"text": "not json", "model": "m"}), "op")
    failed = incident_store.get(row["id"])
    assert failed["analysis_status"] == "failed" and failed["analysis_error"] == "invalid_model_output"
    done = svc.analyze(row["id"], SimpleNamespace(complete=lambda **k: {"text": json.dumps(GOOD), "model": "m"}), "op")
    assert done["analysis_status"] == "complete"
    assert [a["status"] for a in incident_store.list_analyses(row["id"])] == ["complete", "failed"]


def test_abandoned_analysis_is_reclaimed_only_after_the_lease(incident_store, tmp_path):
    svc = service(incident_store)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    assert incident_store.claim_rca(key) and not incident_store.claim_rca(key) and not incident_store.claim_rca(key, force=True)
    stale = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
    incident_store.mutate(key, lambda d: {**d, "analysis_started_at": stale})
    assert incident_store.claim_rca(key)


def test_failed_rerun_keeps_the_previous_good_plan(incident_store, tmp_path):
    svc = service(incident_store)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    svc.analyze(key, SimpleNamespace(complete=lambda **k: {"text": json.dumps(GOOD), "model": "m"}), "op")
    with pytest.raises(ClusterError):
        svc.analyze(key, SimpleNamespace(complete=lambda **k: {"text": "{}", "model": "m"}), "op", force=True)
    row = incident_store.get(key)
    assert row["analysis_status"] == "complete" and row["plan"]["root_cause"] == GOOD["root_cause"] and row["analysis_error"]


def test_auto_resolve_after_sustained_health_then_reopen_on_recurrence(incident_store, tmp_path):
    svc = service(incident_store)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    svc.collect(reader_with(tmp_path, pod("web-1", "u1", healthy=True)), "shop", "op")
    now = datetime.now(timezone.utc)
    svc.tick(now, auto_resolve_minutes=10)
    assert incident_store.get(key)["status"] == "open"
    svc.tick(now + timedelta(minutes=11), auto_resolve_minutes=10)
    row = incident_store.get(key)
    assert row["status"] == "resolved" and row["resolved_by"] == "collector"
    doc = {**copy.deepcopy(row), "last_seen": (now + timedelta(minutes=12)).isoformat()}
    again, change = incident_store.record(doc)
    assert change == "reopened" and again["id"] == key and again["status"] == "open" and again["reopened_count"] == 1


def test_one_failing_replica_keeps_the_workload_unhealthy(incident_store, tmp_path):
    svc = service(incident_store)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    svc.collect(reader_with(tmp_path, pod("web-1", "u1"), pod("web-2", "u2", healthy=True)), "shop", "op")
    assert incident_store.get(key)["observation"]["state"] == "observed"


def test_unknown_pods_never_auto_resolve(incident_store, tmp_path):
    svc = service(incident_store)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    svc.collect(reader_with(tmp_path), "shop", "op")
    svc.tick(datetime.now(timezone.utc) + timedelta(days=1), auto_resolve_minutes=10)
    assert incident_store.get(key)["status"] == "open"


def test_escalates_unacknowledged_critical_once(incident_store, tmp_path):
    sent = Notifier([{"type": "telegram"}], True, {"TELEGRAM_BOT_TOKEN": "123:x", "TELEGRAM_CHAT_ID": "1"}, post=lambda *a: None, outbox_enabled=True, revision="r1")
    svc = service(incident_store, sent)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    later = datetime.now(timezone.utc) + timedelta(minutes=16)
    svc.tick(later, escalate_minutes=15); svc.tick(later, escalate_minutes=15)
    assert [e["kind"] for e in incident_store.get(key)["timeline"]].count("escalated") == 1
    assert sum(incident_store.outbox.counts().values()) == 2  # detected + escalated


def test_acknowledged_incident_is_not_escalated(incident_store, tmp_path):
    svc = service(incident_store)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    now = datetime.now(timezone.utc)
    incident_store.mutate(key, lambda d: lifecycle.acknowledge(d, "alice", now))
    svc.tick(now + timedelta(hours=1), escalate_minutes=15)
    assert incident_store.get(key)["escalated_at"] is None


def test_recent_resolution_gets_a_grace_period():
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    doc = history_view({"id": "a", "fingerprint": "f", "signals": ["OOMKilled"], "severity": "critical", "evidence_hash": "h", "analysis_status": "complete",
                        "first_seen": base.isoformat(), "last_seen": base.isoformat()})
    lifecycle.resolve(doc, "alice", "raised limit", base)
    seen = {"signals": ["OOMKilled"], "severity": "critical", "last_seen": (base + timedelta(minutes=5)).isoformat()}
    assert lifecycle.merge_detection(doc, seen)[1] == "seen"
    assert lifecycle.merge_detection(doc, {**seen, "last_seen": (base + timedelta(minutes=11)).isoformat()})[1] == "reopened"


def test_another_fault_of_a_finished_workload_is_an_incident_of_its_own(incident_store, tmp_path):
    sent = Notifier([{"type": "telegram"}], True, {"TELEGRAM_BOT_TOKEN": "123:x", "TELEGRAM_CHAT_ID": "1"}, post=lambda *a: None, outbox_enabled=True, revision="r1")
    svc = service(incident_store, sent)
    old = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]
    incident_store.mutate(old["id"], lambda d: lifecycle.resolve(d, "alice", "done", datetime.now(timezone.utc) - timedelta(hours=1)))
    again = {**copy.deepcopy(old), "id": "other", "signals": ["FailedScheduling"], "severity": "warning", "last_seen": datetime.now(timezone.utc).isoformat()}
    row, change = svc.save(again, "op")
    assert change == "created" and row["id"] == "other" and row["previous_incident"] == old["id"]
    done = incident_store.get(old["id"])
    # The finished incident is not watched any more: it must not follow the new one, and its closing time stays.
    assert done["status"] == "resolved" and done["superseded_by"] == "other" and done["observation"]["state"] == "unknown" and done["last_seen"] == old["last_seen"]
    assert incident_store.find(old["fingerprint"])["id"] == "other" and sum(incident_store.outbox.counts().values()) == 2
    incident_store.observe_scope("local", "shop", {old["fingerprint"]: "not_observed"}, datetime.now(timezone.utc).isoformat())
    assert incident_store.get(old["id"])["observation"]["state"] == "unknown" and incident_store.get("other")["observation"]["state"] == "not_observed"
    # A signal both have in common is the same problem coming back.
    incident_store.mutate("other", lambda d: lifecycle.resolve(d, "alice", "done", datetime.now(timezone.utc) - timedelta(hours=1)))
    back, change = svc.save({**again, "id": "third", "signals": ["FailedScheduling", "OOMKilled"], "last_seen": datetime.now(timezone.utc).isoformat()}, "op")
    assert change == "reopened" and back["id"] == "other"


def test_a_scan_right_after_the_end_waits_for_the_fix_to_roll_out():
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    doc = history_view({"id": "a", "fingerprint": "f", "signals": ["OOMKilled"], "severity": "critical", "evidence_hash": "h", "analysis_status": "complete", "first_seen": base.isoformat(), "last_seen": base.isoformat()})
    lifecycle.resolve(doc, "alice", "raised limit", base)
    other = {"signals": ["ImagePullBackOff"], "severity": "warning", "last_seen": (base + timedelta(minutes=5)).isoformat()}
    assert lifecycle.merge_detection(doc, other)[1] == "seen"
    # An alert that is late about the same crash does not count as news either.
    assert lifecycle.merge_detection(doc, {**other, "signals": ["PrometheusAlert"], "alerts": [{"key": "k", "name": "KubePodCrashLooping", "firing": True}]})[1] == "seen"
    assert lifecycle.merge_detection(doc, {**other, "last_seen": (base + timedelta(minutes=11)).isoformat()})[1] == "superseded"


@pytest.fixture
def api(incident_store, tmp_path):
    cfg = config(tmp_path)
    svc = service(incident_store)
    key = svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")[0]["id"]
    main.app.dependency_overrides[get_registry] = lambda: Registry(json.dumps([cfg.model_dump(mode="json")]))
    main.app.dependency_overrides[get_incident_store] = lambda: incident_store
    return TestClient(main.app), key


def test_lifecycle_routes(api):
    client, key = api
    operator, viewer = bearer(make_token(["operator"])), bearer(make_token(["viewer"]))
    url = f"/api/incidents/{key}/lifecycle"
    assert client.post(url, headers=viewer, json={"action": "acknowledge"}).status_code == 403
    assert client.post(url, headers=bearer(make_token(["operator"], username="outsider")), json={"action": "acknowledge"}).status_code == 403
    assert client.post(url, headers=operator, json={"action": "resolve"}).json()["detail"]["code"] == "incident_text_required"
    assert client.post(url, headers=operator, json={"action": "acknowledge"}).json()["assignee"] == "tester"
    assert client.post(url, headers=operator, json={"action": "acknowledge"}).status_code == 409
    noted = client.post(url, headers=operator, json={"action": "note", "text": "password=hunter2-very-secret"}).json()
    assert "hunter2" not in json.dumps(noted)
    done = client.post(url, headers=operator, json={"action": "resolve", "text": "Raised the limit"}).json()
    assert done["status"] == "resolved" and done["durations"]["time_to_resolve_seconds"] >= 0
    stats = client.get("/api/incidents/stats", headers=viewer).json()
    assert stats["by_status"]["resolved"] == 1 and stats["resolve"]["samples"] == 1
    assert client.get("/api/incidents?status=active", headers=viewer).json()["total"] == 0
    assert client.get("/api/incidents?status=resolved&q=web", headers=viewer).json()["total"] == 1


def test_stats_without_data_are_empty_not_zero(incident_store, tmp_path):
    cfg = config(tmp_path)
    main.app.dependency_overrides[get_registry] = lambda: Registry(json.dumps([cfg.model_dump(mode="json")]))
    main.app.dependency_overrides[get_incident_store] = lambda: incident_store
    body = TestClient(main.app).get("/api/incidents/stats", headers=bearer(make_token(["viewer"]))).json()
    assert body["resolve"] == {"samples": 0, "mean_seconds": None, "median_seconds": None}
