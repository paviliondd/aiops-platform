"""Audit Log append-only, noi chuoi hash (muc 1.3).

Moi ban ghi: hash = SHA256(prev_hash | JSON chuan hoa cua cac truong). Sua/xoa/chen giua chung
lam chuoi vo -> verify_chain() phat hien. Postgres co them trigger chan UPDATE/DELETE/TRUNCATE.

Gioi han: chuoi hash khong phat hien viec CAT BO cac ban ghi CUOI (xoa duoi) neu ke tan cong co quyen
superuser; can "neo" hash dau chuoi ra ngoai (vd. S3 Object Lock) o giai doan sau.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Iterator, Protocol

from aiops_scrubber import scrub_obj

from . import db

GENESIS_HASH = "0" * 64
ADVISORY_LOCK_KEY = 727_001  # tuan tu hoa viec noi chuoi giua nhieu tien trinh


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(prev_hash: str, seq: int, ts: str, actor: str, action: str, target: str, details: str) -> str:
    doc = _canon(
        {"seq": seq, "ts": ts, "actor": actor, "action": action, "target": target, "details": details}
    )
    return hashlib.sha256(f"{prev_hash}|{doc}".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AuditEntry:
    seq: int
    ts: str
    actor: str
    action: str
    target: str
    details: str  # JSON chuan hoa (da scrub)
    prev_hash: str
    hash: str

    def to_dict(self) -> dict[str, Any]:
        try:
            details: Any = json.loads(self.details)
        except ValueError:
            details = self.details
        return {
            "seq": self.seq,
            "ts": self.ts,
            "actor": self.actor,
            "action": self.action,
            "target": self.target,
            "details": details,
            "prev_hash": self.prev_hash,
            "hash": self.hash,
        }


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    checked: int
    head: str | None
    bad_seq: int | None = None
    reason: str | None = None


def verify_chain(entries: Iterable[AuditEntry]) -> VerifyResult:
    """Kiem tra toan bo chuoi: seq lien tuc tu 1, prev_hash khop, hash tinh lai khop."""
    prev = GENESIS_HASH
    expected_seq = 1
    checked = 0
    for e in entries:
        if e.seq != expected_seq:
            return VerifyResult(False, checked, prev if checked else None, e.seq, f"seq khong lien tuc (mong doi {expected_seq})")
        if e.prev_hash != prev:
            return VerifyResult(False, checked, prev if checked else None, e.seq, "prev_hash khong khop ban ghi truoc")
        if compute_hash(e.prev_hash, e.seq, e.ts, e.actor, e.action, e.target, e.details) != e.hash:
            return VerifyResult(False, checked, prev if checked else None, e.seq, "noi dung ban ghi da bi sua (hash khong khop)")
        prev = e.hash
        expected_seq += 1
        checked += 1
    return VerifyResult(True, checked, prev if checked else None)


@dataclass(frozen=True)
class AuditFilter:
    actor: str | None = None
    action: str | None = None
    since: str | None = None
    until: str | None = None

    def matches(self, entry: AuditEntry) -> bool:
        return (
            (self.actor is None or entry.actor == self.actor)
            and (self.action is None or entry.action == self.action)
            and (self.since is None or entry.ts >= self.since)
            and (self.until is None or entry.ts < self.until)
        )


class AuditStore(Protocol):
    def append(self, ts: str, actor: str, action: str, target: str, details: str) -> AuditEntry: ...

    def list(self, limit: int, before_seq: int | None = None, filters: AuditFilter = AuditFilter()) -> list[AuditEntry]: ...

    def iter_all(self) -> Iterator[AuditEntry]: ...


# ------------------------------------------------------------------ in-memory (test/dev)
class InMemoryAuditStore:
    def __init__(self) -> None:
        self._rows: list[AuditEntry] = []
        self._lock = threading.Lock()

    def append(self, ts: str, actor: str, action: str, target: str, details: str) -> AuditEntry:
        with self._lock:
            seq = len(self._rows) + 1
            prev = self._rows[-1].hash if self._rows else GENESIS_HASH
            e = AuditEntry(seq, ts, actor, action, target, details, prev, compute_hash(prev, seq, ts, actor, action, target, details))
            self._rows.append(e)
            return e

    def list(self, limit: int, before_seq: int | None = None, filters: AuditFilter = AuditFilter()) -> list[AuditEntry]:
        with self._lock:
            rows = [r for r in self._rows if (before_seq is None or r.seq < before_seq) and filters.matches(r)]
        return list(reversed(rows))[:limit]

    def iter_all(self) -> Iterator[AuditEntry]:
        with self._lock:
            snapshot = list(self._rows)
        return iter(snapshot)


# ------------------------------------------------------------------ Postgres
def _row(r: dict[str, Any]) -> AuditEntry:
    return AuditEntry(r["seq"], r["ts"], r["actor"], r["action"], r["target"], r["details"], r["prev_hash"], r["hash"])


class PostgresAuditStore:
    def __init__(self, url: str) -> None:
        self.url = url

    def append(self, ts: str, actor: str, action: str, target: str, details: str) -> AuditEntry:
        db.ensure_schema(self.url)
        with db.connect(self.url) as conn:
            # Tuan tu hoa: chi mot giao dich noi chuoi tai mot thoi diem
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADVISORY_LOCK_KEY,))
            last = conn.execute("SELECT seq, hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
            seq = (last["seq"] + 1) if last else 1
            prev = last["hash"] if last else GENESIS_HASH
            h = compute_hash(prev, seq, ts, actor, action, target, details)
            conn.execute(
                "INSERT INTO audit_log (seq, ts, actor, action, target, details, prev_hash, hash) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (seq, ts, actor, action, target, details, prev, h),
            )
            return AuditEntry(seq, ts, actor, action, target, details, prev, h)

    def list(self, limit: int, before_seq: int | None = None, filters: AuditFilter = AuditFilter()) -> list[AuditEntry]:
        db.ensure_schema(self.url)
        predicates = (
            ("seq < %s", before_seq), ("actor = %s", filters.actor),
            ("action = %s", filters.action), ("ts >= %s", filters.since),
            ("ts < %s", filters.until),
        )
        where = " AND ".join(sql for sql, value in predicates if value is not None)
        args = [value for _, value in predicates if value is not None]
        query = "SELECT * FROM audit_log"
        if where:
            query += " WHERE " + where
        with db.connect(self.url) as conn:
            rows = conn.execute(query + " ORDER BY seq DESC LIMIT %s", (*args, limit)).fetchall()
            return [_row(row) for row in rows]

    def iter_all(self) -> Iterator[AuditEntry]:
        db.ensure_schema(self.url)
        last = 0
        while True:
            with db.connect(self.url) as conn:
                rows = conn.execute(
                    "SELECT * FROM audit_log WHERE seq > %s ORDER BY seq ASC LIMIT 1000", (last,)
                ).fetchall()
            if not rows:
                return
            for r in rows:
                yield _row(r)
            last = rows[-1]["seq"]


# ------------------------------------------------------------------ dich vu
def _utc_iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class AuditService:
    """Ghi su kien. Chi tiet luon di qua scrubber truoc khi luu (nguyen tac P7)."""

    def __init__(self, store: AuditStore, clock: Callable[[], datetime] | None = None) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def record(self, actor: str, action: str, target: str = "", details: dict[str, Any] | None = None) -> AuditEntry:
        clean = scrub_obj(details or {})
        return self.store.append(_utc_iso(self._clock()), actor, action, target, _canon(clean))

    def list(self, limit: int = 50, before_seq: int | None = None, filters: AuditFilter = AuditFilter()) -> list[AuditEntry]:
        return self.store.list(max(1, min(limit, 200)), before_seq, filters)

    def verify(self) -> VerifyResult:
        return verify_chain(self.store.iter_all())
