from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from app import db

from .conftest import TEST_DB_URL
from .fakes import NOW, documents, telemetry


def test_documents_round_trip_and_order(documents):
    assert documents.get("a", "1") is None and documents.get("a", "1", {"x": 0}) == {"x": 0}
    documents.put("a", "1", {"x": 1}); documents.put("a", "2", {"x": 2}); documents.put("b", "1", {"x": 9})
    documents.put("a", "1", {"x": 3})
    assert documents.list("a") == [("1", {"x": 3}), ("2", {"x": 2})]
    assert documents.delete("a", "1") and not documents.delete("a", "1") and documents.get("b", "1") == {"x": 9}


def test_concurrent_updates_lose_nothing(documents):
    def add(_): documents.update("n", "count", lambda d: {"n": d["n"] + 1}, {"n": 0})
    with ThreadPoolExecutor(8) as pool: list(pool.map(add, range(40)))
    assert documents.get("n", "count") == {"n": 40}


def test_changing_a_returned_document_does_not_change_the_store(documents):
    documents.put("a", "1", {"x": [1]}); documents.get("a", "1")["x"].append(2)
    assert documents.get("a", "1") == {"x": [1]}


def test_changes_are_scoped_filtered_and_idempotent(telemetry):
    rows = [{"id": f"c{i}", "cluster_id": "local", "namespace": ns, "workload": "Deployment/web", "at": NOW - timedelta(minutes=i), "change": "image", "by": "helm", "details": []}
            for i, ns in enumerate(("shop", "other", "shop"))]
    telemetry.add_changes(rows); telemetry.add_changes(rows)
    found = telemetry.changes({"local": {"shop"}})
    assert [r["id"] for r in found] == ["c0", "c2"] and found[0]["at"] == NOW and found[0]["change"] == "image"
    assert [r["id"] for r in telemetry.changes({"local": {"shop"}}, since=NOW - timedelta(minutes=1))] == ["c0"]
    assert telemetry.changes({"local": {"shop"}}, workload="Deployment/api") == [] and telemetry.changes({}) == []


def test_usage_keeps_hourly_peaks(telemetry):
    row = {"cluster_id": "local", "namespace": "shop", "workload": "Deployment/web", "container": "web"}
    telemetry.add_usage(NOW, [{**row, "cpu": 0.1, "memory": 100.0}]); telemetry.add_usage(NOW, [{**row, "cpu": 0.3, "memory": 50.0}])
    telemetry.add_usage(NOW + timedelta(hours=1), [{**row, "cpu": 0.2, "memory": 10.0}])
    first, second = telemetry.usage({"local": {"shop"}}, NOW - timedelta(hours=1))
    assert (first["samples"], round(first["cpu_sum"], 3), first["cpu_max"], first["memory_max"]) == (2, 0.4, 0.3, 100.0) and second["samples"] == 1
    assert telemetry.usage({"local": {"other"}}, NOW - timedelta(hours=1)) == []


def test_sli_adds_up_and_old_rows_are_pruned(telemetry, documents):
    telemetry.add_sli("s", NOW, 1, 1); telemetry.add_sli("s", NOW, 0.5, 1); telemetry.add_sli("s", NOW - timedelta(days=40), 1, 1)
    assert [tuple(r)[1:] for r in telemetry.sli("s", NOW - timedelta(days=50))] == [(1, 1), (1.5, 2)]
    telemetry.prune(NOW - timedelta(days=35))
    assert len(telemetry.sli("s", NOW - timedelta(days=50))) == 1
    documents.put("chat", "1", {}); documents.prune("chat", NOW + timedelta(days=3650)); assert documents.get("chat", "1") is None


def test_errors_stored_before_the_upgrade_count_as_known(pg_only):
    """Otherwise every old error would be reported as new on the first day."""
    with db.connect(TEST_DB_URL) as c:
        c.execute("DELETE FROM schema_migrations WHERE version=5")
        c.execute("DROP TABLE documents, cluster_changes, usage_samples, sli_samples"); c.execute("ALTER TABLE error_patterns DROP COLUMN known")
        c.execute("INSERT INTO error_patterns (id,cluster_id,namespace,workload,container,severity,template,sample,pod,total,first_seen,last_seen) "
                  "VALUES ('old','local','shop','Deployment/web','web','error','t','s','p',1,now(),now())")
    db.reset_initialized_cache(); db.ensure_schema(TEST_DB_URL)
    with db.connect(TEST_DB_URL) as c:
        assert c.execute("SELECT known FROM error_patterns WHERE id='old'").fetchone()["known"] is True
        assert c.execute("SELECT column_default FROM information_schema.columns WHERE table_name='error_patterns' AND column_name='known'").fetchone()["column_default"] is None
