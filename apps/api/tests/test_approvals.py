import threading
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from aiops_actions import content_hash

from app.approvals import ApprovalError, ApprovalService, InMemoryApprovalStore
from app.audit import AuditService, InMemoryAuditStore
from app.policy import Decision

from .conftest import TEST_DB_URL

RESTART = {"type": "rollout_restart", "kind": "Deployment", "namespace": "shop", "name": "web"}
SCALE = {"type": "scale", "kind": "Deployment", "namespace": "shop", "name": "web", "replicas": 3}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


class Policy:
    def __init__(self):
        self.allow = True
        self.calls = 0

    def __call__(self, doc):
        self.calls += 1
        return Decision(True, []) if self.allow else Decision(False, ["forbidden_resource_kind"])


@pytest.fixture
def ctx(approval_store):
    clock, policy = Clock(), Policy()
    audit = AuditService(InMemoryAuditStore(), clock=clock)
    svc = ApprovalService(approval_store, audit, policy, clock=clock)
    return svc, clock, policy, audit


def new(svc, env="staging", user="operator1", actions=None):
    return svc.create(requested_by=user, role="operator", environment=env, actions=actions or [RESTART])


def code(exc_info):
    return exc_info.value.code


def tamper_payload(store, approval_id, payload):
    if isinstance(store, InMemoryApprovalStore):
        store._data[approval_id].payload = payload
        return
    with psycopg.connect(TEST_DB_URL, autocommit=True) as c:
        c.execute("UPDATE approvals SET payload = %s WHERE id = %s", (payload, approval_id))


# ------------------------------------------------------------------ tao
def test_create_staging_needs_one_approval_and_has_hash(ctx):
    svc, clock, *_ = ctx
    a = new(svc)
    assert a.status == "pending" and a.required_approvals == 1
    assert a.action_hash == content_hash(a.doc())
    assert a.expires_at == clock.now + timedelta(minutes=10)


def test_create_production_needs_two_approvals(ctx):
    assert new(ctx[0], env="production").required_approvals == 2


def test_create_rejects_unknown_fields_and_types(ctx):
    svc = ctx[0]
    for bad in (
        {**RESTART, "command": "rm -rf /"},
        {**RESTART, "type": "delete_namespace"},
        {**RESTART, "name": "-A"},
        {**SCALE, "replicas": "3"},
    ):
        with pytest.raises(ApprovalError) as e:
            new(svc, actions=[bad])
        assert code(e) == "invalid_action" and e.value.http_status == 422
    assert svc.list() == []


def test_create_rejects_empty_actions(ctx):
    with pytest.raises(ApprovalError) as e:
        ctx[0].create(requested_by="op", role="operator", environment="dev", actions=[])
    assert code(e) == "no_actions"


def test_create_denied_by_policy_stores_nothing_and_audits(ctx):
    svc, _, policy, audit = ctx
    policy.allow = False
    with pytest.raises(ApprovalError) as e:
        new(svc)
    assert code(e) == "policy_denied" and e.value.http_status == 403
    assert e.value.reasons == ["forbidden_resource_kind"]
    assert svc.list() == []
    assert any(x.action == "approval.create_denied_policy" for x in audit.list(10))


# ------------------------------------------------------------------ duyet
def test_requester_cannot_approve_own_request(ctx):
    svc = ctx[0]
    a = new(svc, user="approver1")
    with pytest.raises(ApprovalError) as e:
        svc.approve(a.id, user="approver1", role="approver")
    assert code(e) == "self_approval_forbidden"


def test_admin_requester_cannot_self_approve_either(ctx):
    svc = ctx[0]
    a = new(svc, user="admin1")
    with pytest.raises(ApprovalError) as e:
        svc.approve(a.id, user="admin1", role="admin")
    assert code(e) == "self_approval_forbidden"


@pytest.mark.parametrize("role", ["viewer", "operator", None])
def test_only_approver_or_admin_can_approve(ctx, role):
    svc = ctx[0]
    a = new(svc)
    with pytest.raises(ApprovalError) as e:
        svc.approve(a.id, user="someone", role=role)
    assert code(e) == "role_forbidden" and e.value.http_status == 403


def test_staging_single_approval_makes_it_approved(ctx):
    svc, clock, *_ = ctx
    a = new(svc)
    clock.advance(minutes=4)
    a = svc.approve(a.id, user="approver1", role="approver")
    assert a.status == "approved"
    assert a.expires_at == clock.now + timedelta(minutes=10)  # cua so thuc thi 10 phut moi


def test_production_needs_two_distinct_approvers(ctx):
    svc = ctx[0]
    a = new(svc, env="production")
    a = svc.approve(a.id, user="approver1", role="approver")
    assert a.status == "pending" and len(a.votes) == 1
    with pytest.raises(ApprovalError) as e:
        svc.approve(a.id, user="approver1", role="approver")  # cung mot nguoi bo phieu lan 2
    assert code(e) == "already_voted"
    a = svc.approve(a.id, user="admin1", role="admin")
    assert a.status == "approved" and {v.approver for v in a.votes} == {"approver1", "admin1"}


def test_production_not_executable_with_one_approval(ctx):
    svc = ctx[0]
    a = new(svc, env="production")
    svc.approve(a.id, user="approver1", role="approver")
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="approver1", role="approver")
    assert code(e) == "not_approved"


def test_approve_unknown_id(ctx):
    with pytest.raises(ApprovalError) as e:
        ctx[0].approve("khong-ton-tai", user="approver1", role="approver")
    assert code(e) == "not_found" and e.value.http_status == 404


# ------------------------------------------------------------------ het han
def test_pending_expires_after_10_minutes(ctx):
    svc, clock, *_ = ctx
    a = new(svc)
    clock.advance(minutes=10)
    with pytest.raises(ApprovalError) as e:
        svc.approve(a.id, user="approver1", role="approver")
    assert code(e) == "expired"
    assert svc.get(a.id).effective_status(clock.now) == "expired"


def test_pending_still_valid_just_before_10_minutes(ctx):
    svc, clock, *_ = ctx
    a = new(svc)
    clock.advance(minutes=9, seconds=59)
    assert svc.approve(a.id, user="approver1", role="approver").status == "approved"


def test_approved_expires_if_not_executed_within_10_minutes(ctx):
    svc, clock, *_ = ctx
    a = new(svc)
    svc.approve(a.id, user="approver1", role="approver")
    clock.advance(minutes=10, seconds=1)
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="approver1", role="approver")
    assert code(e) == "expired"


# ------------------------------------------------------------------ thuc thi
def test_consume_requires_approved_state(ctx):
    svc = ctx[0]
    a = new(svc)
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="approver1", role="approver")
    assert code(e) == "not_approved"


def test_consume_returns_validated_argv_and_marks_executed(ctx):
    svc, _, _, audit = ctx
    a = new(svc, actions=[RESTART, SCALE])
    svc.approve(a.id, user="approver1", role="approver")
    done, argv = svc.consume(a.id, user="approver1", role="approver", expected_hash=a.action_hash)
    assert done.status == "executed"
    assert argv == [
        ["kubectl", "-n", "shop", "rollout", "restart", "deployment/web"],
        ["kubectl", "-n", "shop", "scale", "deployment/web", "--replicas=3"],
    ]
    assert [e.action for e in reversed(audit.list(10))] == ["approval.created", "approval.approved", "approval.executed"]


def test_replay_is_rejected(ctx):
    svc = ctx[0]
    a = new(svc)
    svc.approve(a.id, user="approver1", role="approver")
    svc.consume(a.id, user="approver1", role="approver")
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="approver1", role="approver")
    assert code(e) == "already_executed"


def test_only_approver_or_admin_can_execute(ctx):
    svc = ctx[0]
    a = new(svc)
    svc.approve(a.id, user="approver1", role="approver")
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="operator1", role="operator")
    assert code(e) == "role_forbidden"


def test_expected_hash_mismatch_is_rejected_and_not_consumed(ctx):
    svc = ctx[0]
    a = new(svc)
    svc.approve(a.id, user="approver1", role="approver")
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="approver1", role="approver", expected_hash="0" * 64)
    assert code(e) == "hash_mismatch"
    # chua bi tieu thu: dung hash dung van thuc thi duoc
    done, _ = svc.consume(a.id, user="approver1", role="approver", expected_hash=a.action_hash)
    assert done.status == "executed"


def test_payload_tampered_in_db_after_approval_is_rejected(ctx, approval_store):
    """DoD 1.7: sua noi dung sau khi duyet thi thuc thi bi tu choi."""
    svc, _, _, audit = ctx
    a = new(svc, actions=[RESTART])
    svc.approve(a.id, user="approver1", role="approver")
    evil = {"environment": "staging", "actions": [{**RESTART, "name": "payments-db"}]}
    from aiops_actions.models import canonical_json

    tamper_payload(approval_store, a.id, canonical_json(evil))
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="approver1", role="approver")
    assert code(e) == "hash_mismatch"
    assert svc.get(a.id).status == "approved"  # khong bi danh dau da thuc thi
    assert any(x.action == "approval.execute_denied" for x in audit.list(10))


def test_payload_tampered_before_vote_blocks_approval(ctx, approval_store):
    svc = ctx[0]
    a = new(svc)
    tamper_payload(approval_store, a.id, '{"actions":[],"environment":"staging"}')
    with pytest.raises(ApprovalError) as e:
        svc.approve(a.id, user="approver1", role="approver")
    assert code(e) == "hash_mismatch"


def test_policy_is_rechecked_at_execution(ctx):
    svc, _, policy, _ = ctx
    a = new(svc)
    svc.approve(a.id, user="approver1", role="approver")
    policy.allow = False  # chinh sach doi sau khi duyet
    with pytest.raises(ApprovalError) as e:
        svc.consume(a.id, user="approver1", role="approver")
    assert code(e) == "policy_denied" and e.value.http_status == 403
    assert svc.get(a.id).status == "approved"


# ------------------------------------------------------------------ tu choi
def test_reject_then_cannot_approve_or_execute(ctx):
    svc = ctx[0]
    a = new(svc)
    r = svc.reject(a.id, user="approver1", role="approver", reason="khong an toan")
    assert r.status == "rejected" and r.decided_reason == "khong an toan"
    with pytest.raises(ApprovalError) as e1:
        svc.approve(a.id, user="admin1", role="admin")
    assert code(e1) == "not_pending"
    with pytest.raises(ApprovalError) as e2:
        svc.consume(a.id, user="admin1", role="admin")
    assert code(e2) == "not_approved"


def test_requester_can_cancel_own_but_other_operator_cannot(ctx):
    svc = ctx[0]
    a = new(svc, user="operator1")
    with pytest.raises(ApprovalError) as e:
        svc.reject(a.id, user="operator2", role="operator")
    assert code(e) == "role_forbidden"
    assert svc.reject(a.id, user="operator1", role="operator").status == "rejected"


@pytest.mark.parametrize("cancelled", [False, True])
def test_rejection_feedback_redacts_secrets_before_storage_and_audit(ctx, cancelled):
    svc, _, _, audit = ctx
    a = new(svc)
    actor, role = ("operator1", "operator") if cancelled else ("approver1", "approver")
    svc.reject(a.id, user=actor, role=role, reason="Wrong limit. password=synthetic-secret")
    reason = svc.get(a.id).decided_reason
    assert reason == "Wrong limit. password=***REDACTED***"
    entry = audit.list(1)[0].to_dict()
    assert entry["action"] == "approval.rejected" and entry["target"] == a.id
    assert entry["details"]["requester_cancelled"] is cancelled
    assert "synthetic-secret" not in entry["details"]["reason"]


def test_approved_request_can_still_be_rejected_before_execution(ctx):
    svc = ctx[0]
    a = new(svc)
    svc.approve(a.id, user="approver1", role="approver")
    assert svc.reject(a.id, user="admin1", role="admin").status == "rejected"


# ------------------------------------------------------------------ dong thoi
def _race(n, fn):
    results, lock = [], threading.Lock()

    def run(i):
        try:
            out = fn(i)
            with lock:
                results.append(("ok", out))
        except ApprovalError as e:
            with lock:
                results.append(("err", e.code))

    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return results


def test_concurrent_execute_runs_exactly_once(ctx):
    svc = ctx[0]
    a = new(svc)
    svc.approve(a.id, user="approver1", role="approver")
    res = _race(6, lambda i: svc.consume(a.id, user=f"approver{i}", role="approver"))
    assert [r[0] for r in res].count("ok") == 1
    assert all(r[1] == "already_executed" for r in res if r[0] == "err")


def test_concurrent_votes_do_not_exceed_requirement(ctx):
    svc = ctx[0]
    a = new(svc, env="production")  # can 2 phieu
    _race(6, lambda i: svc.approve(a.id, user=f"approver{i}", role="approver"))
    final = svc.get(a.id)
    assert final.status == "approved" and len(final.votes) == 2
