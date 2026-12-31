"""Postgres connection, idempotent baseline schema, and ordered migrations.

SCHEMA_SQL is the frozen baseline. Every later change is a new entry in MIGRATIONS: applied once,
in order, inside one transaction, and recorded in schema_migrations. Never edit a released entry.
The audit log is protected by triggers that block UPDATE/DELETE/TRUNCATE.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

SCHEMA_LOCK_KEY = 727_000  # khoa advisory de nhieu tien trinh khong tao schema cung luc

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS audit_log (
    seq        BIGINT PRIMARY KEY,
    ts         TEXT   NOT NULL,
    actor      TEXT   NOT NULL,
    action     TEXT   NOT NULL,
    target     TEXT   NOT NULL DEFAULT '',
    details    TEXT   NOT NULL DEFAULT '{}',
    prev_hash  TEXT   NOT NULL,
    hash       TEXT   NOT NULL UNIQUE
);

CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log la append-only: thao tac % bi cam', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_log_no_update_delete ON audit_log;
CREATE TRIGGER audit_log_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_immutable();

DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log;
CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_immutable();

CREATE TABLE IF NOT EXISTS approvals (
    id                 TEXT PRIMARY KEY,
    payload            TEXT        NOT NULL,
    action_hash        TEXT        NOT NULL,
    environment        TEXT        NOT NULL,
    requested_by       TEXT        NOT NULL,
    required_approvals INTEGER     NOT NULL CHECK (required_approvals >= 1),
    status             TEXT        NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL,
    expires_at         TIMESTAMPTZ NOT NULL,
    decided_by         TEXT,
    decided_reason     TEXT,
    executed_at        TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS approval_votes (
    approval_id TEXT        NOT NULL REFERENCES approvals(id),
    approver    TEXT        NOT NULL,
    at          TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (approval_id, approver)
);

-- Nhat ky su dung LLM (muc 1.9): token, chi phi, trang thai tung lan goi. KHONG luu noi dung prompt.
CREATE TABLE IF NOT EXISTS executions (
    approval_id TEXT PRIMARY KEY REFERENCES approvals(id),
    document JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS executions_runbook_origin_idx
ON executions ((document->'runbook_origin'->>'id'), (document->'runbook_origin'->>'revision'));

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    document JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS notification_outbox (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    document JSONB NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending','sending','sent','failed','unknown','canceled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_at TIMESTAMPTZ NOT NULL,
    lease_until TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS notification_outbox_due_idx ON notification_outbox(state,next_at);

CREATE INDEX IF NOT EXISTS incidents_scope_seen_idx
ON incidents ((document->>'cluster_id'), (document->>'namespace'), (document->>'last_seen'));

CREATE TABLE IF NOT EXISTS llm_usage (
    id            BIGSERIAL PRIMARY KEY,
    at            TIMESTAMPTZ   NOT NULL,
    actor         TEXT          NOT NULL,
    purpose       TEXT          NOT NULL DEFAULT '',
    provider      TEXT          NOT NULL,
    model         TEXT          NOT NULL,
    status        TEXT          NOT NULL,
    input_tokens  INTEGER       NOT NULL DEFAULT 0,
    output_tokens INTEGER       NOT NULL DEFAULT 0,
    cost_usd      NUMERIC(12,6) NOT NULL DEFAULT 0,
    error         TEXT
);
CREATE INDEX IF NOT EXISTS llm_usage_at_idx ON llm_usage (at);
CREATE TABLE IF NOT EXISTS aws_cost_reads (
    id TEXT PRIMARY KEY,
    day DATE NOT NULL,
    request_key TEXT NOT NULL,
    snapshot JSONB,
    collected_at TIMESTAMPTZ,
    UNIQUE (day, request_key)
);
CREATE INDEX IF NOT EXISTS aws_cost_reads_snapshot_idx
    ON aws_cost_reads (request_key, collected_at DESC)
    WHERE collected_at IS NOT NULL;
-- Optional extension is installed by a database administrator, never runtime.
DO $runbooks$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname='vector') THEN
        EXECUTE 'CREATE TABLE IF NOT EXISTS runbooks (
            id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
            document JSONB NOT NULL, embedding vector(64) NOT NULL)';
    END IF;
END $runbooks$;
"""

MIGRATIONS: tuple[tuple[int, str, str], ...] = (
    (1, "incident analyses and evidence snapshots", """
        CREATE TABLE incident_analyses (
            id TEXT PRIMARY KEY,
            incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
            at TIMESTAMPTZ NOT NULL,
            document JSONB NOT NULL
        );
        CREATE INDEX incident_analyses_incident_idx ON incident_analyses (incident_id, at DESC);
        CREATE TABLE incident_evidence (
            incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
            evidence_hash TEXT NOT NULL,
            at TIMESTAMPTZ NOT NULL,
            document JSONB NOT NULL,
            PRIMARY KEY (incident_id, evidence_hash)
        );
    """),
    (2, "error log patterns", """
        CREATE TABLE error_patterns (
            id TEXT PRIMARY KEY,
            cluster_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            workload TEXT NOT NULL,
            container TEXT NOT NULL,
            severity TEXT NOT NULL,
            template TEXT NOT NULL,
            sample TEXT NOT NULL,
            pod TEXT NOT NULL,
            total BIGINT NOT NULL,
            first_seen TIMESTAMPTZ NOT NULL,
            last_seen TIMESTAMPTZ NOT NULL,
            muted BOOLEAN NOT NULL DEFAULT FALSE,
            analysis JSONB
        );
        CREATE INDEX error_patterns_scope_idx ON error_patterns (cluster_id, namespace, last_seen DESC);
        CREATE TABLE error_pattern_buckets (
            pattern_id TEXT NOT NULL REFERENCES error_patterns(id) ON DELETE CASCADE,
            bucket TIMESTAMPTZ NOT NULL,
            count BIGINT NOT NULL,
            PRIMARY KEY (pattern_id, bucket)
        );
        CREATE TABLE log_cursors (
            id TEXT PRIMARY KEY,
            at TIMESTAMPTZ NOT NULL
        );
    """),
    (3, "local accounts", """
        CREATE TABLE local_users (
            username TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('viewer','operator','approver','admin')),
            disabled BOOLEAN NOT NULL DEFAULT FALSE,
            must_change BOOLEAN NOT NULL DEFAULT FALSE,
            token_version INTEGER NOT NULL DEFAULT 1,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """),
    (4, "collector heartbeats", """
        CREATE TABLE collector_status (
            id TEXT PRIMARY KEY,
            at TIMESTAMPTZ NOT NULL,
            document JSONB NOT NULL
        );
    """),
    (5, "configuration documents, change feed, usage and SLI samples", """
        CREATE TABLE documents (
            kind TEXT NOT NULL,
            id TEXT NOT NULL,
            document JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (kind, id)
        );
        CREATE INDEX documents_recent_idx ON documents (kind, updated_at DESC);
        CREATE TABLE cluster_changes (
            id TEXT PRIMARY KEY,
            cluster_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            workload TEXT NOT NULL,
            at TIMESTAMPTZ NOT NULL,
            document JSONB NOT NULL
        );
        CREATE INDEX cluster_changes_scope_idx ON cluster_changes (cluster_id, namespace, at DESC);
        CREATE TABLE usage_samples (
            cluster_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            workload TEXT NOT NULL,
            container TEXT NOT NULL,
            hour TIMESTAMPTZ NOT NULL,
            samples INTEGER NOT NULL,
            cpu_sum DOUBLE PRECISION NOT NULL,
            cpu_max DOUBLE PRECISION NOT NULL,
            memory_max DOUBLE PRECISION NOT NULL,
            PRIMARY KEY (cluster_id, namespace, workload, container, hour)
        );
        CREATE TABLE sli_samples (
            slo_id TEXT NOT NULL,
            bucket TIMESTAMPTZ NOT NULL,
            good DOUBLE PRECISION NOT NULL,
            total DOUBLE PRECISION NOT NULL,
            PRIMARY KEY (slo_id, bucket)
        );
        -- NULL: decided by how often the pattern was seen. TRUE or FALSE: decided by a person.
        ALTER TABLE error_patterns ADD COLUMN known BOOLEAN;
        -- Everything collected before learning existed is part of normal, or the upgrade itself would raise alerts.
        UPDATE error_patterns SET known=TRUE;
    """),
    (6, "cpu and memory per pod", """
        CREATE TABLE pod_usage (
            cluster_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            bucket TIMESTAMPTZ NOT NULL,
            pod TEXT NOT NULL,
            workload TEXT NOT NULL,
            samples INTEGER NOT NULL,
            cpu_sum DOUBLE PRECISION NOT NULL,
            cpu_max DOUBLE PRECISION NOT NULL,
            memory_max DOUBLE PRECISION NOT NULL,
            cpu_request DOUBLE PRECISION,
            cpu_limit DOUBLE PRECISION,
            memory_request DOUBLE PRECISION,
            memory_limit DOUBLE PRECISION,
            PRIMARY KEY (cluster_id, namespace, bucket, pod)
        );
        CREATE INDEX pod_usage_bucket_idx ON pod_usage (bucket);
    """),
    (7, "nodes, volumes, network and temporary storage over time", """
        CREATE TABLE resource_usage (
            cluster_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            namespace TEXT NOT NULL,
            name TEXT NOT NULL,
            metric TEXT NOT NULL,
            bucket TIMESTAMPTZ NOT NULL,
            samples INTEGER NOT NULL,
            value_sum DOUBLE PRECISION NOT NULL,
            value_max DOUBLE PRECISION NOT NULL,
            total DOUBLE PRECISION,
            PRIMARY KEY (cluster_id, kind, namespace, name, metric, bucket)
        );
        CREATE INDEX resource_usage_bucket_idx ON resource_usage (bucket);
        -- NULL: not measured, which is different from no traffic.
        ALTER TABLE pod_usage ADD COLUMN network_samples INTEGER NOT NULL DEFAULT 0,
            ADD COLUMN rx_sum DOUBLE PRECISION, ADD COLUMN tx_sum DOUBLE PRECISION, ADD COLUMN storage_max DOUBLE PRECISION;
    """),
    (8, "indexes for the incidents that are still open", """
        -- The collector reads these every few seconds. Closed incidents stay out, so old ones cost nothing.
        CREATE INDEX incidents_watched_idx ON incidents ((document->>'cluster_id'), (document->>'namespace'))
            WHERE (COALESCE(document->>'status','open')<>'resolved' OR document->'observation'->>'state'='observed');
        CREATE INDEX incidents_active_idx ON incidents ((document->>'last_seen') DESC)
            WHERE COALESCE(document->>'status','open')<>'resolved';
    """),
    (9, "people who sign themselves up, and teams", """
        ALTER TABLE local_users
            ADD COLUMN status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','pending')),
            ADD COLUMN display_name TEXT NOT NULL DEFAULT '',
            ADD COLUMN note TEXT NOT NULL DEFAULT '',
            -- NULL: everything the role allows. A list, even an empty one: only what these teams may see.
            ADD COLUMN teams JSONB CHECK (teams IS NULL OR jsonb_typeof(teams) = 'array'),
            ADD COLUMN last_login_at TIMESTAMPTZ;
    """),
)


def migrate(conn) -> list[int]:
    """Apply pending migrations. The caller owns the transaction and the advisory lock."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                 "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
    done = {row["version"] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    applied = []
    for version, name, sql in MIGRATIONS:
        if version in done:
            continue
        conn.execute(sql)
        conn.execute("INSERT INTO schema_migrations (version, name) VALUES (%s, %s)", (version, name))
        applied.append(version)
    return applied


_init_lock = threading.Lock()
_initialized_urls: set[str] = set()


# client_encoding=UTF8: du Postgres duoc cai voi bang ma khac (vd. SQL_ASCII), cot text van tra ve str
_OPTIONS = {"row_factory": dict_row, "connect_timeout": 5, "client_encoding": "UTF8"}
KEEP, KEEP_SECONDS = 10, 300  # open connections kept for the next caller, per process
_idle: dict[str, list[tuple["psycopg.Connection", float]]] = {}
_idle_lock = threading.Lock()


def _alive(conn) -> bool:
    """A restarted database leaves dead connections behind. Asked outside a transaction, so none is left open."""
    try:
        conn.autocommit = True
        conn.execute("")
        conn.autocommit = False
        return True
    except psycopg.Error:
        return False


def _take(url: str) -> "psycopg.Connection":
    while True:
        with _idle_lock:
            conn, since = _idle[url].pop() if _idle.get(url) else (None, 0.0)
        # No prepared statements: a kept plan fails once an upgrade changes the table it reads.
        if conn is None: return psycopg.connect(url, prepare_threshold=None, **_OPTIONS)
        if time.monotonic() - since < KEEP_SECONDS and _alive(conn): return conn
        conn.close()


def _give_back(url: str, conn) -> None:
    drop = []
    with _idle_lock:
        rows, now = _idle.setdefault(url, []), time.monotonic()
        while rows and now - rows[0][1] >= KEEP_SECONDS: drop.append(rows.pop(0)[0])
        usable = not conn.closed and not conn.autocommit and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        if usable and len(rows) < KEEP: rows.append((conn, now))
        else: drop.append(conn)
    for old in drop: old.close()


@contextmanager
def connect(url: str):
    """A connection for one `with` block: committed at its end, rolled back on an error, then used again by the next caller.

    Opening one takes some 20 ms, a question on an open one 0.3 ms. Nothing may outlive the block, such as a session-level
    lock: use dedicated() for that. There is no upper bound to wait for: more callers than kept connections open their own."""
    conn = _take(url)
    try:
        yield conn
        conn.commit()
    except BaseException:
        try: conn.rollback()
        except psycopg.Error: pass  # a broken connection is not kept
        raise
    finally:
        _give_back(url, conn)


def dedicated(url: str) -> "psycopg.Connection":
    """A connection of its own that is closed at the end, for a lock that lives as long as the connection."""
    return psycopg.connect(url, **_OPTIONS)


def ensure_schema(url: str) -> None:
    """Tao bang neu chua co (chay mot lan moi tien trinh)."""
    with _init_lock:
        if url in _initialized_urls:
            return
        with connect(url) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK_KEY,))
            conn.execute(SCHEMA_SQL)
            migrate(conn)
        _initialized_urls.add(url)


def reset_initialized_cache() -> None:
    """Chi dung trong test sau khi xoa bang."""
    with _init_lock:
        _initialized_urls.clear()
    with _idle_lock:
        rows = [conn for kept in _idle.values() for conn, _ in kept]
        _idle.clear()
    for conn in rows: conn.close()
