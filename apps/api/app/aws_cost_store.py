"""Durable admission and snapshots for billable AWS reads."""
from uuid import uuid4

from psycopg.types.json import Jsonb

from . import db
from .aws_costs import CostContractError

# Serializes budget reservations across workers without holding a lock during AWS calls.
BUDGET_LOCK = 727_081


class CostSnapshotStore:
    def __init__(self, url: str):
        self.url = url

    def get(self, key: str):
        db.ensure_schema(self.url)
        with db.connect(self.url) as conn:
            row = conn.execute(
                """SELECT snapshot, collected_at FROM aws_cost_reads
                   WHERE request_key=%s AND collected_at > now() - interval '24 hours'
                   ORDER BY collected_at DESC LIMIT 1""", (key,),
            ).fetchone()
        if row:
            return {**row["snapshot"], "collected_at": row["collected_at"].isoformat()}
        return None

    def reserve(self, key: str, daily_limit: int) -> str:
        db.ensure_schema(self.url)
        claim = str(uuid4())
        with db.connect(self.url) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (BUDGET_LOCK,))
            conn.execute("DELETE FROM aws_cost_reads WHERE day < (now() AT TIME ZONE 'UTC')::date - 30")
            rows = conn.execute(
                "SELECT request_key FROM aws_cost_reads WHERE day=(now() AT TIME ZONE 'UTC')::date"
            ).fetchall()
            if any(row["request_key"] == key for row in rows):
                raise CostContractError("aws_refresh_already_attempted")
            if len(rows) >= daily_limit:
                raise CostContractError("aws_daily_quota_exhausted")
            conn.execute(
                "INSERT INTO aws_cost_reads (id, day, request_key) VALUES (%s, (now() AT TIME ZONE 'UTC')::date, %s)",
                (claim, key),
            )
        return claim

    def save(self, claim: str, snapshot: dict):
        with db.connect(self.url) as conn:
            row = conn.execute(
                """UPDATE aws_cost_reads SET snapshot=%s, collected_at=now()
                   WHERE id=%s AND collected_at IS NULL RETURNING collected_at""", (Jsonb(snapshot), claim),
            ).fetchone()
            if row is None:
                raise CostContractError("aws_snapshot_store_unavailable")
        return {**snapshot, "collected_at": row["collected_at"].isoformat()}
