import threading
from dataclasses import replace

import psycopg
import pytest

from app import main
from app.audit import GENESIS_HASH, AuditService, InMemoryAuditStore, compute_hash, verify_chain

from .conftest import TEST_DB_URL


@pytest.fixture
def svc(audit_store):
    return AuditService(audit_store)


def _tamper(store, seq, **changes):
    """Gia lap ke tan cong co quyen DB sua truc tiep mot ban ghi."""
    if isinstance(store, InMemoryAuditStore):
        store._rows[seq - 1] = replace(store._rows[seq - 1], **changes)
        return
    with psycopg.connect(TEST_DB_URL, autocommit=True) as c:
        c.execute("ALTER TABLE audit_log DISABLE TRIGGER USER")
        for col, val in changes.items():
            c.execute(f"UPDATE audit_log SET {col} = %s WHERE seq = %s", (val, seq))
        c.execute("ALTER TABLE audit_log ENABLE TRIGGER USER")


def _delete(store, seq):
    if isinstance(store, InMemoryAuditStore):
        del store._rows[seq - 1]
        return
    with psycopg.connect(TEST_DB_URL, autocommit=True) as c:
        c.execute("ALTER TABLE audit_log DISABLE TRIGGER USER")
        c.execute("DELETE FROM audit_log WHERE seq = %s", (seq,))
        c.execute("ALTER TABLE audit_log ENABLE TRIGGER USER")


def _fill(svc, n=5):
    return [svc.record("alice", "test.event", f"t{i}", {"i": i}) for i in range(1, n + 1)]


# ------------------------------------------------------------- chuoi hop le
def test_empty_log_verifies_ok(svc):
    r = svc.verify()
    assert r.ok and r.checked == 0 and r.head is None


def test_entries_are_chained_from_genesis(svc):
    e = _fill(svc, 3)
    assert e[0].prev_hash == GENESIS_HASH
    assert e[1].prev_hash == e[0].hash and e[2].prev_hash == e[1].hash
    assert [x.seq for x in e] == [1, 2, 3]


def test_valid_chain_verifies(svc):
    e = _fill(svc, 5)
    r = svc.verify()
    assert r.ok and r.checked == 5 and r.head == e[-1].hash


def test_hash_is_recomputable_from_fields(svc):
    e = svc.record("bob", "x", "y", {"k": "v"})
    assert e.hash == compute_hash(e.prev_hash, e.seq, e.ts, e.actor, e.action, e.target, e.details)


# ------------------------------------------------------------- phat hien pha chuoi
def test_detects_modified_details(svc, audit_store):
    _fill(svc, 5)
    _tamper(audit_store, 3, details='{"i":999}')
    r = svc.verify()
    assert not r.ok and r.bad_seq == 3 and "hash" in r.reason


def test_detects_modified_actor(svc, audit_store):
    _fill(svc, 5)
    _tamper(audit_store, 2, actor="mallory")
    assert svc.verify().bad_seq == 2


def test_detects_deleted_middle_entry(svc, audit_store):
    _fill(svc, 5)
    _delete(audit_store, 3)
    r = svc.verify()
    assert not r.ok and r.bad_seq == 4  # seq nhay tu 2 sang 4


def test_detects_deleted_first_entry(svc, audit_store):
    _fill(svc, 3)
    _delete(audit_store, 1)
    r = svc.verify()
    assert not r.ok and r.bad_seq == 2


def test_detects_broken_link_even_if_hash_recomputed(svc, audit_store):
    """Ke tan cong sua noi dung VA tinh lai hash cua chinh ban ghi do van bi lo o ban ghi ke tiep."""
    e = _fill(svc, 4)
    forged_details = '{"i":777}'
    forged_hash = compute_hash(e[1].prev_hash, 2, e[1].ts, e[1].actor, e[1].action, e[1].target, forged_details)
    _tamper(audit_store, 2, details=forged_details, hash=forged_hash)
    r = svc.verify()
    assert not r.ok and r.bad_seq == 3 and "prev_hash" in r.reason


def test_verify_chain_pure_function_on_empty():
    assert verify_chain([]).ok


# ------------------------------------------------------------- scrub + doc
def test_details_are_scrubbed_before_storage(svc, audit_store):
    e = svc.record("alice", "chat.message", "", {"text": "password=hunter2secret and AKIAIOSFODNN7EXAMPLE"})
    assert "hunter2secret" not in e.details and "AKIAIOSFODNN7EXAMPLE" not in e.details
    stored = audit_store.list(1)[0]
    assert "hunter2secret" not in stored.details
    assert svc.verify().ok


def test_list_is_newest_first_and_paginates(svc):
    _fill(svc, 5)
    first = svc.list(2)
    assert [e.seq for e in first] == [5, 4]
    nxt = svc.list(2, before_seq=first[-1].seq)
    assert [e.seq for e in nxt] == [3, 2]


def test_concurrent_appends_keep_chain_valid(svc):
    errors = []

    def work(n):
        try:
            for i in range(5):
                svc.record(f"user{n}", "concurrent", "", {"i": i})
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    r = svc.verify()
    assert r.ok and r.checked == 30


# ------------------------------------------------------------- Postgres: trigger chan sua/xoa
def test_postgres_blocks_update(svc, pg_only):
    _fill(svc, 2)
    with pytest.raises(psycopg.errors.RaiseException), psycopg.connect(TEST_DB_URL) as c:
        c.execute("UPDATE audit_log SET actor = 'mallory' WHERE seq = 1")


def test_postgres_blocks_delete(svc, pg_only):
    _fill(svc, 2)
    with pytest.raises(psycopg.errors.RaiseException), psycopg.connect(TEST_DB_URL) as c:
        c.execute("DELETE FROM audit_log WHERE seq = 1")


def test_postgres_blocks_truncate(svc, pg_only):
    _fill(svc, 2)
    with pytest.raises(psycopg.errors.RaiseException), psycopg.connect(TEST_DB_URL) as c:
        c.execute("TRUNCATE audit_log")


def test_postgres_still_has_rows_after_blocked_attempts(svc, pg_only):
    _fill(svc, 3)
    for sql in ("UPDATE audit_log SET actor='x'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        try:
            with psycopg.connect(TEST_DB_URL) as c:
                c.execute(sql)
        except psycopg.errors.RaiseException:
            pass
    assert svc.verify().checked == 3


# ------------------------------------------------------------- API khong co sua/xoa
def test_no_mutating_routes_on_audit_api():
    for r in main.app.routes:
        path = getattr(r, "path", "")
        if path.startswith("/api/audit"):
            assert getattr(r, "methods", set()) <= {"GET", "HEAD"}, f"{path} cho phep {r.methods}"
