import os

import psycopg
import pytest

from app import auth, clusters, connections, db, deps, main
from app.approvals import InMemoryApprovalStore, PostgresApprovalStore
from app.audit import AuditService, InMemoryAuditStore, PostgresAuditStore
from app.collector_status import MemoryStatusStore
from app.llm import InMemoryUsageStore, PostgresUsageStore
from app.documents import MemoryDocuments
from app.logscan import MemoryLogStore
from app.telemetry import MemoryTelemetry

from . import helpers

TEST_DB_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def _isolate_app(monkeypatch):
    """Moi test: Audit Log trong RAM (khong cham DB that) va khoa JWKS gia lap."""
    audit = AuditService(InMemoryAuditStore())
    main.app.dependency_overrides[deps.get_audit_service] = lambda: audit
    # Background stores default to RAM so no test reaches a real database by accident.
    logs, status = MemoryLogStore(), MemoryStatusStore()
    main.app.dependency_overrides[deps.get_log_store] = lambda: logs
    main.app.dependency_overrides[deps.get_status_store] = lambda: status
    documents, telemetry = MemoryDocuments(), MemoryTelemetry()
    main.app.dependency_overrides[deps.get_documents] = lambda: documents
    main.app.dependency_overrides[deps.get_telemetry] = lambda: telemetry
    clusters.namespace_directory.rows.clear()
    monkeypatch.setattr(auth, "get_signing_key", lambda token: helpers.good_key.public_key())
    yield audit
    main.app.dependency_overrides.clear()
    connections.live.reset()


def _reset_pg() -> None:
    with psycopg.connect(TEST_DB_URL, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS schema_migrations, documents, pod_usage, resource_usage, cluster_changes, usage_samples, sli_samples, incident_analyses, incident_evidence, error_pattern_buckets, error_patterns, log_cursors, "
                  "local_users, collector_status, aws_cost_reads, notification_outbox, runbooks, executions, incidents, approval_votes, approvals, audit_log, llm_usage CASCADE")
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


def pytest_collection_modifyitems(config, items):
    """scripts/dev/check.sh runs the database tests in equal parts at once. TEST_SHARE=2/10 keeps every tenth test."""
    part = os.environ.get("TEST_SHARE")
    if not part: return
    chosen = [i for i in items if "postgres" in i.name]
    keep = {id(i) for i in chosen[int(part.split("/")[0])::int(part.split("/")[1])]}
    config.hook.pytest_deselected(items=[i for i in items if id(i) not in keep])
    items[:] = [i for i in items if id(i) in keep]


def pytest_terminal_summary(terminalreporter):
    """On GitHub, name each failed test in the public list of annotations. The full log needs a sign-in to read."""
    if os.environ.get("GITHUB_ACTIONS") != "true": return
    for report in [*terminalreporter.stats.get("failed", []), *terminalreporter.stats.get("error", [])][:10]:
        reason = str(getattr(getattr(report.longrepr, "reprcrash", None), "message", ""))[:600]
        terminalreporter.write_line(f"::error title={report.nodeid}::" + (reason or "failed").replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
