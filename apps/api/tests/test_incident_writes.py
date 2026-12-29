"""Looking at a cluster must not rewrite incidents that did not change, and old incidents must not pile up."""
from datetime import datetime, timedelta, timezone

import pytest

from app import watcher
from app.documents import MemoryDocuments
from app.incidents import WATCHED, MemoryIncidentStore, PostgresIncidentStore
from app.telemetry import MemoryTelemetry

from .conftest import TEST_DB_URL
from .test_clusters import incident_store  # noqa: F401

T = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)


def at(seconds): return (T + timedelta(seconds=seconds)).isoformat()


def incident(key, status="open", state="observed", seen=0):
    return {"id": key, "fingerprint": "f-" + key, "cluster_id": "c", "namespace": "shop", "pod": key, "severity": "warning", "signals": ["CrashLoopBackOff"],
            "workload": {"kind": "Deployment", "name": key}, "status": status, "first_seen": at(seen), "last_seen": at(seen), "occurrences": 1,
            "resolved_at": at(seen) if status == "resolved" else None, "analysis_status": "not_started", "evidence": {"pod": {"metadata": {"uid": "u-" + key}}},
            "evidence_hash": "h", "observation": {"state": state, "checked_at": at(seen), "changed_at": at(seen)}, "timeline": []}


def checked(store, key): return store.get(key)["observation"]["checked_at"]


def test_an_unchanged_incident_is_written_once_a_minute(incident_store):
    incident_store.record(incident("web"))
    for second in range(5, 60, 5): assert incident_store.observe_scope("c", "shop", {"f-web": "observed"}, at(second)) == []
    assert checked(incident_store, "web") == at(0)
    incident_store.observe_scope("c", "shop", {"f-web": "observed"}, at(60))
    assert checked(incident_store, "web") == at(60)


def test_a_change_is_written_at_once(incident_store):
    incident_store.record(incident("web"))
    assert incident_store.observe_scope("c", "shop", {"f-web": "not_observed"}, at(5)) == [{"id": "web", "state": "not_observed"}]
    row = incident_store.get("web")
    assert row["observation"] == {"state": "not_observed", "checked_at": at(5), "changed_at": at(5)} and row["timeline"][-1]["kind"] == "observation_changed"


def test_a_closed_incident_is_left_alone_once_its_workload_is_healthy(incident_store):
    incident_store.record(incident("old", "resolved", "not_observed")); incident_store.record(incident("closed-by-hand", "resolved", "observed"))
    found = {"f-old": "unknown", "f-closed-by-hand": "not_observed"}
    assert incident_store.observe_scope("c", "shop", found, at(3600)) == [{"id": "closed-by-hand", "state": "not_observed"}]
    assert checked(incident_store, "old") == at(0)
    assert incident_store.observe_scope("c", "shop", found, at(7200)) == [] and checked(incident_store, "closed-by-hand") == at(3600)


@pytest.mark.skipif(not TEST_DB_URL, reason="needs Postgres")
def test_postgres_finds_open_incidents_through_the_small_index(backend):
    if backend != "postgres": pytest.skip("Postgres only")
    store = PostgresIncidentStore(TEST_DB_URL)
    with store.conn() as c:
        c.execute("SET enable_seqscan=off"); c.execute("DROP INDEX incidents_scope_seen_idx")
        plan = "\n".join(r["QUERY PLAN"] for r in c.execute("EXPLAIN SELECT id FROM incidents WHERE document->>'cluster_id'='c' AND document->>'namespace'='shop' AND " + WATCHED).fetchall())
        c.rollback()
    assert "incidents_watched_idx" in plan


def test_old_resolved_incidents_are_forgotten_with_everything_that_belongs_to_them(incident_store):
    for key, status, seen in (("old", "resolved", 0), ("taught", "resolved", 0), ("open", "open", 0), ("recent", "resolved", 90 * 86400)):
        incident_store.record(incident(key, status, seen=seen), [{"id": "n-" + key, "incident_id": key, "channel": "slack", "revision": "1", "metadata": {}}])
    incident_store.add_analysis("old", {"id": "a", "at": at(0)})
    assert incident_store.prune(T + timedelta(days=30), {"taught"}) == 1
    assert incident_store.get("old") is None and incident_store.list_analyses("old") == [] and incident_store.evidence_history("old") == []
    assert all(incident_store.get(k) for k in ("taught", "open", "recent")) and incident_store.outbox.counts()["pending"] == 3
    assert incident_store.prune(T + timedelta(days=30), {"taught"}) == 0


def test_only_the_evidence_that_can_be_shown_is_kept(backend):
    if backend != "postgres": pytest.skip("Postgres only")
    store = PostgresIncidentStore(TEST_DB_URL); store.record(incident("web"))
    with store.conn() as c:
        for i in range(30): c.execute("INSERT INTO incident_evidence VALUES ('web', %s, %s, '{}')", (f"v{i}", T + timedelta(minutes=i + 1)))
    before = store.evidence_history("web"); store.prune(T - timedelta(days=1))
    with store.conn() as c: assert c.execute("SELECT count(*) AS n FROM incident_evidence").fetchone()["n"] == 20
    assert store.evidence_history("web") == before


@pytest.mark.parametrize("days, left", [(30, 0), (0, 1)])
def test_the_hourly_clean_up_follows_the_setting(monkeypatch, days, left):
    monkeypatch.setattr(watcher.settings, "incident_retention_days", days)
    store, documents = MemoryIncidentStore(), MemoryDocuments()
    store.record(incident("old", "resolved")); store.record(incident("taught", "resolved")); documents.put("lesson", "l", {"incident_id": "taught"})
    watcher.prune(documents, MemoryTelemetry(), T + timedelta(days=60), store)
    assert (store.get("old") is not None) == bool(left) and store.get("taught")
