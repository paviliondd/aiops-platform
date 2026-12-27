"""Heartbeats written by background workers, so health pages report what was measured instead of assuming it."""
from __future__ import annotations

import copy
import json
import threading
from datetime import datetime, timezone

from . import db


class MemoryStatusStore:
    def __init__(self):
        self.rows, self.lock = {}, threading.Lock()

    def beat(self, key, document, at=None):
        with self.lock:
            self.rows[key] = {"id": key, "at": at or datetime.now(timezone.utc), "document": copy.deepcopy(document)}

    def all(self):
        with self.lock:
            return copy.deepcopy(sorted(self.rows.values(), key=lambda r: r["id"]))


class PostgresStatusStore:
    def __init__(self, url):
        self.url = url

    def conn(self):
        db.ensure_schema(self.url)
        return db.connect(self.url)

    def beat(self, key, document, at=None):
        with self.conn() as c:
            c.execute("INSERT INTO collector_status (id, at, document) VALUES (%s,%s,%s::jsonb) "
                      "ON CONFLICT (id) DO UPDATE SET at=EXCLUDED.at, document=EXCLUDED.document",
                      (key, at or datetime.now(timezone.utc), json.dumps(document)))

    def all(self):
        with self.conn() as c:
            return c.execute("SELECT id, at, document FROM collector_status ORDER BY id").fetchall()


STALE_SECONDS = 180


def view(rows, now=None):
    """state is unknown when a worker never reported, down when its last report is too old."""
    now = now or datetime.now(timezone.utc)

    def limit(row): return max(STALE_SECONDS, 3 * row["document"].get("every_seconds", 0))  # a slow job is allowed to be quiet for longer
    return {r["id"]: {"at": r["at"].isoformat(), "age_seconds": max(0, round((now - r["at"]).total_seconds())),
                      "state": "up" if (now - r["at"]).total_seconds() <= limit(r) else "down", **r["document"]} for r in rows}


def worker_state(rows, key, now=None):
    return view(rows, now).get(key, {}).get("state", "unknown")
