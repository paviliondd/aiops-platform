"""Small keyed JSON documents: settings, on-call schedules, SLOs, silences, chats and the latest inventory snapshots."""
from __future__ import annotations

import copy
import json
import threading
from datetime import datetime, timezone

from . import db


class MemoryDocuments:
    def __init__(self):
        self.rows, self.lock = {}, threading.RLock()

    def get(self, kind, key, default=None):
        with self.lock:
            row = self.rows.get((kind, key))
            return copy.deepcopy(row[0]) if row else default

    def put(self, kind, key, document):
        with self.lock:
            self.rows[(kind, key)] = (copy.deepcopy(document), datetime.now(timezone.utc))
        return document

    def update(self, kind, key, change, default=None):
        """Atomic read-modify-write. change receives the current document (or default) and returns the new one."""
        with self.lock:
            return self.put(kind, key, change(self.get(kind, key, copy.deepcopy(default))))

    def list(self, kind, limit=1000):
        """Newest change first, as (id, document) pairs."""
        with self.lock:
            rows = [(key[1], *row) for key, row in self.rows.items() if key[0] == kind]
        return [(key, copy.deepcopy(doc)) for key, doc, _ in sorted(rows, key=lambda r: r[2], reverse=True)[:limit]]

    def delete(self, kind, key):
        with self.lock:
            return self.rows.pop((kind, key), None) is not None

    def prune(self, kind, before):
        with self.lock:
            old = [key for key, row in self.rows.items() if key[0] == kind and row[1] < before]
            for key in old: del self.rows[key]
            return len(old)


class PostgresDocuments:
    def __init__(self, url):
        self.url = url

    def conn(self):
        db.ensure_schema(self.url)
        return db.connect(self.url)

    PUT = ("INSERT INTO documents (kind, id, document, updated_at) VALUES (%s,%s,%s::jsonb,now()) "
           "ON CONFLICT (kind, id) DO UPDATE SET document=EXCLUDED.document, updated_at=now()")

    def get(self, kind, key, default=None):
        with self.conn() as c:
            row = c.execute("SELECT document FROM documents WHERE kind=%s AND id=%s", (kind, key)).fetchone()
        return row["document"] if row else default

    def put(self, kind, key, document):
        with self.conn() as c:
            c.execute(self.PUT, (kind, key, json.dumps(document)))
        return document

    def update(self, kind, key, change, default=None):
        with self.conn() as c:
            # A row that does not exist yet cannot be locked, so the key itself is.
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (kind + "/" + key,))
            row = c.execute("SELECT document FROM documents WHERE kind=%s AND id=%s", (kind, key)).fetchone()
            document = change(row["document"] if row else copy.deepcopy(default))
            c.execute(self.PUT, (kind, key, json.dumps(document)))
        return document

    def list(self, kind, limit=1000):
        with self.conn() as c:
            rows = c.execute("SELECT id, document FROM documents WHERE kind=%s ORDER BY updated_at DESC, id LIMIT %s", (kind, limit)).fetchall()
        return [(r["id"], r["document"]) for r in rows]

    def delete(self, kind, key):
        with self.conn() as c:
            return c.execute("DELETE FROM documents WHERE kind=%s AND id=%s RETURNING id", (kind, key)).fetchone() is not None

    def prune(self, kind, before):
        with self.conn() as c:
            return len(c.execute("DELETE FROM documents WHERE kind=%s AND updated_at<%s RETURNING id", (kind, before)).fetchall())
