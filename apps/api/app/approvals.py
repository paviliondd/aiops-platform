"""Engine phe duyet (muc 1.7).

Quy tac:
- Phe duyet GAN voi noi dung: luu sha256 cua {environment, actions}; thuc thi chi khi hash con khop.
- Het han sau 10 phut: cua so cho du so phieu, va 10 phut ke tu khi du phieu de thuc thi.
- Nguoi duyet != nguoi yeu cau; moi nguoi chi bo phieu mot lan.
- Production can 2 nguoi duyet khac nhau; moi truong khac can 1.
- Mot phe duyet chi thuc thi DUOC MOT LAN (chong replay).
- Chinh sach OPA duoc kiem tra luc tao VA luc thuc thi (phong thu nhieu lop). Loi OPA = tu choi.
"""

from __future__ import annotations

import copy
import json
import threading
import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator, Protocol

from aiops_actions import build_argv, content_hash, parse_action
from aiops_actions.models import canonical_json
from aiops_scrubber import scrub_text

from . import db
from .audit import AuditService
from .policy import Decision

APPROVER_ROLES = ("approver", "admin")
TTL = timedelta(minutes=10)

PENDING, APPROVED, REJECTED, EXECUTED = "pending", "approved", "rejected", "executed"


class ApprovalError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 409, reasons: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.reasons = reasons or []


@dataclass
class Vote:
    approver: str
    at: datetime


@dataclass
class Approval:
    id: str
    payload: str  # JSON chuan hoa cua {environment, actions}
    action_hash: str
    environment: str
    requested_by: str
    required_approvals: int
    status: str
    created_at: datetime
    expires_at: datetime
    votes: list[Vote] = field(default_factory=list)
    decided_by: str | None = None
    decided_reason: str | None = None
    executed_at: datetime | None = None

    def effective_status(self, now: datetime) -> str:
        if self.status in (PENDING, APPROVED) and now >= self.expires_at:
            return "expired"
        return self.status

    def doc(self) -> dict[str, Any]:
        return json.loads(self.payload)


# ================================================================== stores
class Tx(Protocol):
    def insert(self, a: Approval) -> None: ...
    def get(self, approval_id: str) -> Approval | None: ...
    def save(self, a: Approval) -> None: ...


class ApprovalStore(Protocol):
    def transaction(self) -> "Any": ...  # context manager -> Tx
    def list(self, limit: int) -> list[Approval]: ...
    def counts(self, now: datetime) -> dict[str, int]: ...
    def get(self, approval_id: str) -> Approval | None: ...


class InMemoryApprovalStore:
    def __init__(self) -> None:
        self._data: dict[str, Approval] = {}
        self._lock = threading.RLock()

    @contextmanager
    def transaction(self) -> Iterator["_MemTx"]:
        with self._lock:
            tx = _MemTx(self._data)
            yield tx
            tx.commit()  # chi chay neu khong co ngoai le (giong rollback cua DB)

    def list(self, limit: int) -> list[Approval]:
        with self._lock:
            rows = sorted(self._data.values(), key=lambda a: a.created_at, reverse=True)
            return [copy.deepcopy(a) for a in rows[:limit]]

    def counts(self, now: datetime) -> dict[str, int]:
        with self._lock:
            return dict(Counter(a.effective_status(now) for a in self._data.values()))

    def get(self, approval_id: str) -> Approval | None:
        with self._lock:
            a = self._data.get(approval_id)
            return copy.deepcopy(a) if a else None


class _MemTx:
    def __init__(self, data: dict[str, Approval]) -> None:
        self._data = data
        self._pending: dict[str, Approval] = {}

    def insert(self, a: Approval) -> None:
        self._pending[a.id] = copy.deepcopy(a)

    def get(self, approval_id: str) -> Approval | None:
        a = self._pending.get(approval_id) or self._data.get(approval_id)
        return copy.deepcopy(a) if a else None

    def save(self, a: Approval) -> None:
        self._pending[a.id] = copy.deepcopy(a)

    def commit(self) -> None:
        self._data.update(self._pending)


class PostgresApprovalStore:
    def __init__(self, url: str) -> None:
        self.url = url

    @contextmanager
    def transaction(self) -> Iterator["_PgTx"]:
        db.ensure_schema(self.url)
        with db.connect(self.url) as conn:  # commit khi thanh cong, rollback khi co ngoai le
            yield _PgTx(conn)

    def list(self, limit: int) -> list[Approval]:
        db.ensure_schema(self.url)
        with db.connect(self.url) as conn:
            rows = conn.execute("SELECT * FROM approvals ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall()
            return _hydrate(conn, rows)

    def counts(self, now: datetime) -> dict[str, int]:
        db.ensure_schema(self.url)
        with db.connect(self.url) as conn:
            rows = conn.execute("SELECT CASE WHEN status IN ('pending','approved') AND expires_at<=%s THEN 'expired' ELSE status END AS state, "
                                "count(*) AS n FROM approvals GROUP BY 1", (now,)).fetchall()
        return {r["state"]: r["n"] for r in rows}

    def get(self, approval_id: str) -> Approval | None:
        db.ensure_schema(self.url)
        with db.connect(self.url) as conn:
            rows = conn.execute("SELECT * FROM approvals WHERE id = %s", (approval_id,)).fetchall()
            out = _hydrate(conn, rows)
            return out[0] if out else None


def _hydrate(conn: Any, rows: list[dict[str, Any]]) -> list[Approval]:
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    votes: dict[str, list[Vote]] = {i: [] for i in ids}
    for v in conn.execute(
        "SELECT approval_id, approver, at FROM approval_votes WHERE approval_id = ANY(%s) ORDER BY at", (ids,)
    ).fetchall():
        votes[v["approval_id"]].append(Vote(v["approver"], v["at"]))
    return [
        Approval(
            id=r["id"], payload=r["payload"], action_hash=r["action_hash"], environment=r["environment"],
            requested_by=r["requested_by"], required_approvals=r["required_approvals"], status=r["status"],
            created_at=r["created_at"], expires_at=r["expires_at"], votes=votes[r["id"]],
            decided_by=r["decided_by"], decided_reason=r["decided_reason"], executed_at=r["executed_at"],
        )
        for r in rows
    ]


class _PgTx:
    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def insert(self, a: Approval) -> None:
        self.conn.execute(
            "INSERT INTO approvals (id, payload, action_hash, environment, requested_by, required_approvals, "
            "status, created_at, expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (a.id, a.payload, a.action_hash, a.environment, a.requested_by, a.required_approvals,
             a.status, a.created_at, a.expires_at),
        )

    def get(self, approval_id: str) -> Approval | None:
        # FOR UPDATE: khoa dong de hai nguoi cung bam Approve/Execute khong chay dua
        rows = self.conn.execute("SELECT * FROM approvals WHERE id = %s FOR UPDATE", (approval_id,)).fetchall()
        out = _hydrate(self.conn, rows)
        return out[0] if out else None

    def save(self, a: Approval) -> None:
        self.conn.execute(
            "UPDATE approvals SET status=%s, expires_at=%s, decided_by=%s, decided_reason=%s, executed_at=%s "
            "WHERE id=%s",
            (a.status, a.expires_at, a.decided_by, a.decided_reason, a.executed_at, a.id),
        )
        for v in a.votes:
            self.conn.execute(
                "INSERT INTO approval_votes (approval_id, approver, at) VALUES (%s,%s,%s) "
                "ON CONFLICT (approval_id, approver) DO NOTHING",
                (a.id, v.approver, v.at),
            )


# ================================================================== service
PolicyFn = Callable[[dict[str, Any]], Decision]


def required_approvals_for(environment: str) -> int:
    return 2 if environment.lower() == "production" else 1


def _policy_input(environment: str, actor: str, role: str | None, action: dict[str, Any]) -> dict[str, Any]:
    return {"domain": "k8s", "environment": environment, "actor": {"username": actor, "role": role}, "action": action}


class ApprovalService:
    def __init__(
        self,
        store: ApprovalStore,
        audit: AuditService,
        policy: PolicyFn,
        clock: Callable[[], datetime] | None = None,
        ttl: timedelta = TTL,
    ) -> None:
        self.store = store
        self.audit = audit
        self.policy = policy
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.ttl = ttl

    def _now(self) -> datetime:
        return self._clock()

    # ---------------------------------------------------------------- tao
    def create(self, *, requested_by: str, role: str | None, environment: str, actions: list[dict[str, Any]], binding: dict[str, Any] | None = None) -> Approval:
        env = environment.lower()
        if not actions:
            raise ApprovalError("no_actions", "Can it nhat mot hanh dong", 422)

        parsed = []
        for raw in actions:  # schema nghiem ngat (muc 1.5): hanh dong la bi tu choi
            try:
                parsed.append(parse_action(raw))
            except Exception as e:  # pydantic.ValidationError
                self.audit.record(requested_by, "approval.create_rejected_schema", "", {"environment": env, "error": str(e)[:500]})
                raise ApprovalError("invalid_action", f"Hanh dong khong hop le: {str(e)[:300]}", 422)

        norm = [a.model_dump(mode="json", exclude_none=True) for a in parsed]
        for a in norm:
            d = self.policy(_policy_input(env, requested_by, role, a))
            if not d.allow:
                self.audit.record(requested_by, "approval.create_denied_policy", "", {"environment": env, "action": a, "reasons": d.reasons})
                raise ApprovalError("policy_denied", "Chinh sach OPA tu choi hanh dong", 403, d.reasons)

        doc = {"environment": env, "actions": norm}
        if binding is not None:
            raw_binding = canonical_json(binding)
            if scrub_text(raw_binding) != raw_binding:
                self.audit.record(requested_by, "approval.create_rejected_sensitive", "", {"environment": env})
                raise ApprovalError("sensitive_binding_rejected", "Binding chua du lieu nhay cam", 422)
            doc["binding"] = binding
        now = self._now()
        approval = Approval(
            id=str(uuid.uuid4()),
            payload=canonical_json(doc),
            action_hash=content_hash(doc),
            environment=env,
            requested_by=requested_by,
            required_approvals=required_approvals_for(env),
            status=PENDING,
            created_at=now,
            expires_at=now + self.ttl,
        )
        with self.store.transaction() as tx:
            tx.insert(approval)
        self.audit.record(
            requested_by, "approval.created", approval.id,
            {"environment": env, "action_hash": approval.action_hash, "required_approvals": approval.required_approvals,
             "actions": norm},
        )
        return approval

    def create_bound(self, *, requested_by: str, role: str | None, environment: str, binding: dict[str, Any]) -> Approval:
        env = environment.lower()
        if env not in ("dev", "staging", "production"):
            raise ApprovalError("invalid_environment", "Environment khong hop le", 422)
        raw_binding = canonical_json(binding)
        if scrub_text(raw_binding) != raw_binding:
            self.audit.record(requested_by, "approval.create_rejected_sensitive", "", {"environment": env, "route": binding.get("route")})
            raise ApprovalError("sensitive_binding_rejected", "Binding chua du lieu nhay cam", 422)
        doc = {"environment": env, "actions": [], "binding": binding}
        now = self._now()
        approval = Approval(
            id=str(uuid.uuid4()),
            payload=canonical_json(doc),
            action_hash=content_hash(doc),
            environment=env,
            requested_by=requested_by,
            required_approvals=required_approvals_for(env),
            status=PENDING,
            created_at=now,
            expires_at=now + self.ttl,
        )
        with self.store.transaction() as tx:
            tx.insert(approval)
        self.audit.record(
            requested_by,
            "approval.created",
            approval.id,
            {
                "environment": env,
                "action_hash": approval.action_hash,
                "required_approvals": approval.required_approvals,
                "route": binding.get("route"),
            },
        )
        return approval

    # ---------------------------------------------------------------- duyet
    def approve(self, approval_id: str, *, user: str, role: str | None) -> Approval:
        if role not in APPROVER_ROLES:
            self.audit.record(user, "approval.approve_denied", approval_id, {"reason": "role_forbidden"})
            raise ApprovalError("role_forbidden", "Chi approver/admin moi duoc duyet", 403)

        now = self._now()
        with self.store.transaction() as tx:
            a = tx.get(approval_id)
            if a is None:
                raise ApprovalError("not_found", "Khong tim thay phe duyet", 404)
            self._require_open(a, now, expect=PENDING)
            if user == a.requested_by:
                self._deny_audit(user, "approval.approve_denied", a, "self_approval_forbidden")
                raise ApprovalError("self_approval_forbidden", "Nguoi yeu cau khong duoc tu duyet", 403)
            if (a.doc().get("binding") or {}).get("require_admin") is True and role != "admin":
                self._deny_audit(user, "approval.approve_denied", a, "admin_required")
                raise ApprovalError("admin_required", "Thao tac nay bat buoc Admin duyet", 403)
            if any(v.approver == user for v in a.votes):
                raise ApprovalError("already_voted", "Ban da bo phieu cho phe duyet nay", 409)
            # Chong sua noi dung giua luc duyet: hash phai con khop
            if content_hash(a.doc()) != a.action_hash:
                self._deny_audit(user, "approval.approve_denied", a, "hash_mismatch")
                raise ApprovalError("hash_mismatch", "Noi dung khong khop hash da ghi (co the bi sua)", 409)

            a.votes.append(Vote(user, now))
            if len(a.votes) >= a.required_approvals:
                a.status = APPROVED
                a.expires_at = now + self.ttl  # cua so 10 phut de thuc thi
            tx.save(a)
        self.audit.record(user, "approval.approved", a.id, {"votes": len(a.votes), "required": a.required_approvals, "status": a.status, "action_hash": a.action_hash})
        return a

    def reject(self, approval_id: str, *, user: str, role: str | None, reason: str = "") -> Approval:
        now = self._now()
        with self.store.transaction() as tx:
            a = tx.get(approval_id)
            if a is None:
                raise ApprovalError("not_found", "Khong tim thay phe duyet", 404)
            if role not in APPROVER_ROLES and user != a.requested_by:
                raise ApprovalError("role_forbidden", "Chi approver/admin hoac nguoi yeu cau moi duoc tu choi", 403)
            self._require_open(a, now, expect=None)
            a.status = REJECTED
            a.decided_by = user
            a.decided_reason = scrub_text(reason)[:500]
            tx.save(a)
        self.audit.record(user, "approval.rejected", a.id, {
            "reason": a.decided_reason, "action_hash": a.action_hash,
            "requester_cancelled": user == a.requested_by,
        })
        return a

    # ---------------------------------------------------------------- thuc thi (mot lan)
    def consume(self, approval_id: str, *, user: str, role: str | None, expected_hash: str | None = None) -> tuple[Approval, list[list[str]]]:
        """Kiem tra moi dieu kien roi danh dau da thuc thi. Tra ve (approval, argv cho tung hanh dong).

        Viec chay lenh that nam o Sandbox Runner (muc 2.8); o day chi dung argv da kiem tra.
        """
        if role not in APPROVER_ROLES:
            raise ApprovalError("role_forbidden", "Chi approver/admin moi duoc thuc thi", 403)

        now = self._now()
        with self.store.transaction() as tx:
            a = tx.get(approval_id)
            if a is None:
                raise ApprovalError("not_found", "Khong tim thay phe duyet", 404)
            if a.status == EXECUTED:
                self._deny_audit(user, "approval.execute_denied", a, "already_executed")
                raise ApprovalError("already_executed", "Phe duyet nay da duoc thuc thi", 409)
            self._require_open(a, now, expect=APPROVED)

            doc = a.doc()
            if (doc.get("binding") or {}).get("require_admin") is True and role != "admin":
                self._deny_audit(user, "approval.execute_denied", a, "admin_required")
                raise ApprovalError("admin_required", "Thao tac nay bat buoc Admin thuc thi", 403)
            recomputed = content_hash(doc)
            if recomputed != a.action_hash or (expected_hash is not None and expected_hash != a.action_hash):
                self._deny_audit(user, "approval.execute_denied", a, "hash_mismatch")
                raise ApprovalError("hash_mismatch", "Noi dung khong khop hash da duyet -> tu choi thuc thi", 409)

            # Kiem tra lai chinh sach luc thuc thi (chinh sach co the da doi tu luc duyet)
            argvs: list[list[str]] = []
            for raw in doc["actions"]:
                d = self.policy(_policy_input(a.environment, user, role, raw))
                if not d.allow:
                    self._deny_audit(user, "approval.execute_denied", a, "policy_denied:" + ",".join(d.reasons))
                    raise ApprovalError("policy_denied", "Chinh sach OPA tu choi luc thuc thi", 403, d.reasons)
                argvs.append(build_argv(parse_action(raw)))

            a.status = EXECUTED
            a.executed_at = now
            a.decided_by = user
            tx.save(a)
        self.audit.record(user, "approval.executed", a.id, {"action_hash": a.action_hash, "environment": a.environment, "argv": argvs, "mode": "dry-validated (sandbox runner o muc 2.8)"})
        return a, argvs

    def consume_bound(self, approval_id: str, *, user: str, role: str | None, expected_hash: str) -> Approval:
        if role not in APPROVER_ROLES:
            raise ApprovalError("role_forbidden", "Chi approver/admin moi duoc thuc thi", 403)
        now = self._now()
        with self.store.transaction() as tx:
            a = tx.get(approval_id)
            if a is None:
                raise ApprovalError("not_found", "Khong tim thay phe duyet", 404)
            if a.status == EXECUTED:
                self._deny_audit(user, "approval.execute_denied", a, "already_executed")
                raise ApprovalError("already_executed", "Phe duyet nay da duoc thuc thi", 409)
            self._require_open(a, now, expect=APPROVED)
            doc = a.doc()
            if (doc.get("binding") or {}).get("require_admin") is True and role != "admin":
                self._deny_audit(user, "approval.execute_denied", a, "admin_required")
                raise ApprovalError("admin_required", "Thao tac nay bat buoc Admin thuc thi", 403)
            recomputed = content_hash(doc)
            if recomputed != a.action_hash or expected_hash != a.action_hash:
                self._deny_audit(user, "approval.execute_denied", a, "hash_mismatch")
                raise ApprovalError("hash_mismatch", "Noi dung khong khop hash da duyet -> tu choi thuc thi", 409)
            a.status = EXECUTED
            a.executed_at = now
            a.decided_by = user
            tx.save(a)
        self.audit.record(user, "approval.executed", a.id, {"action_hash": a.action_hash, "environment": a.environment, "route": (doc.get("binding") or {}).get("route")})
        return a

    # ---------------------------------------------------------------- doc
    def list(self, limit: int = 50) -> list[Approval]:
        return self.store.list(max(1, min(limit, 200)))

    def counts(self) -> dict[str, int]:
        """Every request by the state it is in now; one that ran out of time counts as expired, not as waiting."""
        return self.store.counts(self._now())

    def get(self, approval_id: str) -> Approval:
        a = self.store.get(approval_id)
        if a is None:
            raise ApprovalError("not_found", "Khong tim thay phe duyet", 404)
        return a

    # ---------------------------------------------------------------- noi bo
    def _require_open(self, a: Approval, now: datetime, expect: str | None) -> None:
        eff = a.effective_status(now)
        if eff == "expired":
            raise ApprovalError("expired", "Phe duyet da het han", 409)
        if expect is None:
            if eff not in (PENDING, APPROVED):
                raise ApprovalError("not_open", f"Phe duyet o trang thai {eff}", 409)
        elif eff != expect:
            code = "not_approved" if expect == APPROVED else "not_pending"
            raise ApprovalError(code, f"Phe duyet dang o trang thai {eff} (can {expect})", 409)

    def _deny_audit(self, user: str, action: str, a: Approval, reason: str) -> None:
        # Ghi nhan viec bi tu choi; loi ghi log khong duoc che mat loi nghiep vu chinh
        try:
            self.audit.record(user, action, a.id, {"reason": reason, "action_hash": a.action_hash})
        except Exception:  # pragma: no cover
            pass
