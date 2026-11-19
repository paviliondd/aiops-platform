import os

import psycopg
import pytest

from app import auth, db, deps, main
from app.approvals import InMemoryApprovalStore, PostgresApprovalStore
from app.audit import AuditService, InMemoryAuditStore, PostgresAuditStore
from app.llm import InMemoryUsageStore, PostgresUsageStore

from . import helpers

TEST_DB_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def _isolate_app(monkeypatch):
    """Moi test: Audit Log trong RAM (khong cham DB that) va khoa JWKS gia lap."""
    audit = AuditService(InMemoryAuditStore())
    main.app.dependency_overrides[deps.get_audit_service] = lambda: audit
    monkeypatch.setattr(auth, "get_signing_key", lambda token: helpers.good_key.public_key())
    yield audit
    main.app.dependency_overrides.clear()


def _reset_pg() -> None:
    with psycopg.connect(TEST_DB_URL, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS aws_cost_reads, notification_outbox, runbooks, executions, incidents, approval_votes, approvals, audit_log, llm_usage CASCADE")
    db.reset_initialized_cache()
    db.ensure_schema(TEST_DB_URL)


@pytest.fixture(params=["memory", "postgres"])
def backend(request):
    if request.param == "postgres":
        if not TEST_DB_URL:
            pytest.skip("Dat TEST_DATABASE_URL de chay test tren Postgres that")
        _reset_pg()
    return request.param


@pytest.fixture
def audit_store(backend):
    return InMemoryAuditStore() if backend == "memory" else PostgresAuditStore(TEST_DB_URL)


@pytest.fixture
def approval_store(backend):
    return InMemoryApprovalStore() if backend == "memory" else PostgresApprovalStore(TEST_DB_URL)


@pytest.fixture
def usage_store(backend):
    return InMemoryUsageStore() if backend == "memory" else PostgresUsageStore(TEST_DB_URL)


@pytest.fixture
def pg_only(backend):
    if backend != "postgres":
        pytest.skip("Chi ap dung cho Postgres")
