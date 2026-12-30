"""Connections to Postgres are used again, and nothing of one caller reaches the next."""
import threading

import psycopg
import pytest

from app import db
from .conftest import TEST_DB_URL


@pytest.fixture
def svc(backend):
    if backend == "memory": pytest.skip("needs a database")
    return TEST_DB_URL


def pid(c): return c.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]


def test_the_next_caller_gets_the_same_connection(svc):
    with db.connect(svc) as c: first = pid(c)
    with db.connect(svc) as c: assert pid(c) == first


def test_two_callers_at_once_never_share_one(svc):
    with db.connect(svc) as a, db.connect(svc) as b: assert pid(a) != pid(b)
    seen, gate = [], threading.Barrier(15)
    def work():
        with db.connect(svc) as c: gate.wait(20); seen.append(pid(c))
    threads = [threading.Thread(target=work) for _ in range(15)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert len(set(seen)) == 15 and len(db._idle[svc]) == db.KEEP  # more callers than kept connections wait for nobody


def test_a_failed_block_leaves_nothing_behind(svc):
    with pytest.raises(RuntimeError), db.connect(svc) as c:
        c.execute("INSERT INTO documents (kind, id, document) VALUES ('t', 'half', '{}')")
        raise RuntimeError
    with pytest.raises(psycopg.Error), db.connect(svc) as c: c.execute("SELECT nonsense")
    with db.connect(svc) as c:
        assert c.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")  # only allowed as the very first statement
        assert c.execute("SELECT count(*) AS n FROM documents WHERE id='half'").fetchone()["n"] == 0
    with db.connect(svc) as c: assert c.execute("SHOW transaction_isolation").fetchone()["transaction_isolation"] == "read committed"


def test_connections_that_died_with_the_database_are_replaced(svc):
    with db.connect(svc) as c: dead = pid(c)
    with psycopg.connect(svc, autocommit=True) as admin: admin.execute("SELECT pg_terminate_backend(%s)", (dead,))
    with db.connect(svc) as c: assert pid(c) != dead
    with pytest.raises(psycopg.Error), db.connect(svc) as c:
        with psycopg.connect(svc, autocommit=True) as admin: admin.execute("SELECT pg_terminate_backend(%s)", (pid(c),))
        c.execute("SELECT 1")
    with db.connect(svc) as c: assert c.execute("SELECT 1 AS x").fetchone()["x"] == 1


def test_a_table_changed_by_an_upgrade_does_not_break_kept_connections(svc):
    for _ in range(8):
        with db.connect(svc) as c: c.execute("SELECT * FROM documents WHERE kind=%s", ("t",)).fetchall()
    with psycopg.connect(svc, autocommit=True) as admin: admin.execute("ALTER TABLE documents ADD COLUMN later TEXT")
    with db.connect(svc) as c: c.execute("SELECT * FROM documents WHERE kind=%s", ("t",)).fetchall()


def test_an_absent_database_is_reported_at_once():
    with pytest.raises(psycopg.OperationalError), db.connect("postgresql://x:y@127.0.0.1:1/z") as c: c.execute("SELECT 1")


def test_a_lock_that_lives_as_long_as_its_connection_ends_with_it(svc):
    with db.dedicated(svc) as c:
        c.autocommit = True; c.execute("SELECT pg_advisory_lock(42)"); own = pid(c)
    with db.connect(svc) as c:
        # Postgres lets go a moment after the client has left, up to 80 ms on a busy machine: wait like the real callers do.
        c.execute("SET LOCAL lock_timeout='10s'"); c.execute("SELECT pg_advisory_xact_lock(42)")
        assert pid(c) != own
