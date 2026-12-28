"""The ten minutes after a change, and the undo step that was approved with it."""
import copy
from datetime import datetime, timedelta, timezone

import pytest

from app import executor, recovery
from app.clusters import ClusterError
from app.policy import Decision

from .test_execution import ACTION, AP, CURRENT, OP, FakeReader, FakeSandbox, execution_store, svc  # noqa: F401

HEALTHY = {"observedGeneration": 1, "replicas": 2, "availableReplicas": 2, "readyReplicas": 2, "updatedReplicas": 2}


def pod(state=None, last=None, created=None):
    return {"metadata": {"name": "web-1-a", "labels": {"pod-template-hash": "1"}, "creationTimestamp": created or "2020-01-01T00:00:00Z", "ownerReferences": [{"kind": "ReplicaSet", "name": "web-1", "controller": True}]},
            "status": {"containerStatuses": [{"name": "web", "state": state or {"running": {}}, "lastState": last or {}}]}}


CRASHED = pod({"waiting": {"reason": "CrashLoopBackOff"}})


@pytest.fixture
def live(svc, monkeypatch):  # noqa: F811
    """A cluster whose workload really changes when an action runs."""
    FakeReader.found = [pod()]
    monkeypatch.setattr(FakeReader, "pods", lambda self, ns: copy.deepcopy(self.found), raising=False)

    def mutate(self, action, current):
        self.calls.append(action)
        FakeReader.current["spec"]["replicas"] = action["replicas"]
        FakeReader.current["status"] = {**HEALTHY, **{k: action["replicas"] for k in ("replicas", "availableReplicas", "readyReplicas", "updatedReplicas")}}
        return {"exit_code": 0, "stdout": "", "stderr": "", "timed_out": False}
    monkeypatch.setattr(FakeSandbox, "mutate", mutate)
    return svc


def run(service, auto=True, approve=True):
    a = service.propose("local", ACTION, OP, auto_rollback=auto)
    if approve:
        service.approvals.approve(a.id, user=AP.username, role=AP.role)
        service.execute(a.id, a.action_hash, AP)
    return a


def pass_time(service, minutes, start=None):
    start = start or datetime.now(timezone.utc)
    for i in range(1, minutes + 1): executor.verify_due(service, start + timedelta(minutes=i, seconds=1))


def test_undo_step_is_part_of_what_people_approve(live):
    with_undo, without = run(live, approve=False), run(live, auto=False, approve=False)
    assert with_undo.doc()["binding"]["rollback"] == {"action": {**ACTION, "replicas": 1}, "window_minutes": 10}
    assert "rollback" not in without.doc()["binding"] and with_undo.action_hash != without.action_hash


def test_healthy_for_ten_minutes_is_recorded_and_nothing_else_runs(live):
    a = run(live)
    pass_time(live, 9)
    assert "recovery" not in live.store.get(a.id) and len(live.store.get(a.id)["watch"]) == 9
    pass_time(live, 11)
    row = live.store.get(a.id)
    assert row["recovery"]["verdict"] == "healthy" and row["recovery"]["basis"] == "workload" and "rollback" not in row
    assert len(FakeSandbox.calls) == 1


def test_crash_after_the_change_restores_the_old_value_once(live):
    a = run(live); FakeReader.found = [CRASHED]
    pass_time(live, 2)
    assert "recovery" not in live.store.get(a.id)  # two bad minutes are not enough
    pass_time(live, 12)
    row = live.store.get(a.id)
    assert row["recovery"]["verdict"] == "degraded" and row["rollback"]["state"] == "succeeded" and row["rollback"]["automatic"]
    assert [c["replicas"] for c in FakeSandbox.calls] == [2, 1]
    recovery.undo(live, a.id)
    assert len(FakeSandbox.calls) == 2


def test_without_approval_for_it_nothing_is_undone(live):
    a = run(live, auto=False); FakeReader.found = [CRASHED]
    pass_time(live, 12)
    assert live.store.get(a.id)["recovery"]["verdict"] == "degraded" and len(FakeSandbox.calls) == 1


@pytest.mark.parametrize("change,reason", [("spec", "target_changed"), ("gitops", "gitops_requires_pr"), ("policy", "policy_denied"), ("uid", "target_changed")])
def test_undo_refuses_when_the_world_changed(live, change, reason):
    a = run(live); FakeReader.found = [CRASHED]
    pass_time(live, 2)
    row = live.store.get(a.id); row["recovery"] = {"verdict": "degraded"}; live.store.save(a.id, row)
    if change == "spec": FakeReader.current["spec"]["replicas"] = 7
    if change == "uid": FakeReader.current["metadata"]["uid"] = "other"
    if change == "gitops": FakeReader.current["metadata"]["labels"] = {"argocd.argoproj.io/instance": "web"}
    if change == "policy": live.approvals.policy = lambda _: Decision(False, ["no"])
    done = recovery.undo(live, a.id)
    assert done["rollback"]["state"] == "refused" and done["rollback"]["reason"] == reason and len(FakeSandbox.calls) == 1


def test_undo_refuses_after_the_window_and_for_a_healthy_change(live):
    for verdict, later in (("degraded", 30), ("healthy", 5)):
        FakeReader.current = copy.deepcopy(CURRENT); FakeSandbox.calls.clear()
        a = run(live); row = live.store.get(a.id); row["recovery"] = {"verdict": verdict}; live.store.save(a.id, row)
        assert recovery.undo(live, a.id, datetime.now(timezone.utc) + timedelta(minutes=later))["rollback"]["reason"] == "rollback_window_closed"
        assert len(FakeSandbox.calls) == 1


def test_change_without_exact_inverse_cannot_promise_one(live):
    patch = {"type": "patch_resource", "kind": "Deployment", "namespace": "shop", "name": "web",
             "patch": {"spec": {"template": {"spec": {"containers": [{"name": "web", "resources": {"limits": {"cpu": "1"}}}]}}}}}
    for action in (patch, {"type": "rollout_restart", "kind": "Deployment", "namespace": "shop", "name": "web"}):
        with pytest.raises(ClusterError) as error: live.propose("local", action, OP, auto_rollback=True)
        assert error.value.code == "no_exact_inverse"


def test_inverse_of_memory_and_revision():
    patch = {"type": "patch_resource", "patch": {"spec": {"template": {"spec": {"containers": [{"name": "web", "resources": {"limits": {"memory": "128Mi"}}}]}}}}}
    before = {"resources": [{"name": "web", "resources": {"limits": {"memory": "64Mi", "cpu": "1"}}}]}
    assert recovery.inverse(patch, before)["patch"]["spec"]["template"]["spec"]["containers"] == [{"name": "web", "resources": {"limits": {"memory": "64Mi"}}}]
    assert recovery.inverse({"type": "rollout_undo", "to_revision": 3}, {"revision": 4})["to_revision"] == 4
    assert recovery.inverse({"type": "rollout_undo", "to_revision": 3}, {"revision": None}) is None


def test_look_tells_starting_from_broken():
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    workload = {"kind": "Deployment", "metadata": {"generation": 1}, "spec": {"replicas": 2}, "status": HEALTHY}
    none = {"status": "unavailable"}
    old_crash = pod(last={"terminated": {"finishedAt": "2025-12-31T23:00:00Z", "exitCode": 1}})
    new_crash = pod(last={"terminated": {"finishedAt": "2026-01-01T00:05:00Z", "exitCode": 1}})
    assert recovery.look(workload, [old_crash], none, None, since)["state"] == "healthy"
    assert recovery.look(workload, [new_crash], none, None, since) == {"state": "broken", "reasons": ["restarted"]}
    # The old pod still crashes while its replacement already runs.
    fresh = pod(created="2026-01-01T00:01:00Z")
    assert recovery.look(workload, [CRASHED, fresh], none, None, since)["state"] == "healthy"
    slow = {**workload, "status": {**HEALTHY, "readyReplicas": 1}}
    assert recovery.look(slow, [fresh], none, None, since)["state"] == "progressing"


def test_slow_start_is_not_a_failure_before_the_window_ends():
    slow, bad, good = ({"state": s} for s in ("progressing", "broken", "healthy"))
    m = lambda n: timedelta(minutes=n)  # noqa: E731
    assert recovery.decide([slow] * 8, m(8)) is None and recovery.decide([bad] * 3, m(3)) == "degraded" and recovery.decide([bad] * 2, m(2)) is None
    assert recovery.decide([bad, bad, good, good, good], m(10)) == "healthy" and recovery.decide([good] * 7 + [slow] * 3, m(10)) == "degraded"
    assert recovery.decide([good, good, {"state": "unreadable"}], m(10)) == "unknown"


@pytest.mark.parametrize("language,healthy,undone", [("vi", "phục hồi: chưa khỏe", "hoàn tác: đã hoàn tác"), ("en", "recovery: not healthy", "rollback: undone")])
def test_report_names_the_outcome_of_the_change(language, healthy, undone):
    from app.incidents import new_incident
    from app.postmortem import build_postmortem
    row = new_incident(fingerprint="f", cluster_id="local", namespace="shop", pod="web-1", workload=("Deployment", "web"), found=["CrashLoopBackOff"], evidence={}, at="2026-01-01T00:00:00+00:00")
    row["plan"] = {"root_cause": "invented by the model", "confidence": .3, "rejected": True}

    class Approval:
        id, status = "a", "executed"
        def doc(self): return {"actions": [ACTION], "binding": {"incident_id": row["id"], "cluster_id": "local"}}
    text = build_postmortem(row, [Approval()], {"a": {"state": "succeeded", "recovery": {"verdict": "degraded", "basis": "workload"}, "rollback": {"state": "succeeded"}}}, language)
    assert healthy in text and undone in text and "invented by the model" not in text


def test_undo_still_happens_after_a_restart_between_verdict_and_undo(live):
    a = run(live); FakeReader.found = [CRASHED]
    row = live.store.get(a.id); row["recovery"] = {"verdict": "degraded"}; live.store.save(a.id, row)
    executor.verify_due(live, datetime.now(timezone.utc) + timedelta(minutes=5))
    executor.verify_due(live, datetime.now(timezone.utc) + timedelta(minutes=6))
    assert live.store.get(a.id)["rollback"]["state"] == "succeeded" and len(FakeSandbox.calls) == 2


def test_one_unreadable_record_does_not_stop_the_others(live, monkeypatch):
    broken, fine, real = run(live), None, recovery.watch
    FakeReader.current = copy.deepcopy(CURRENT); fine = run(live)

    def watch(service, key, now):
        if key == broken.id: raise KeyError("registry_hash")
        return real(service, key, now)
    monkeypatch.setattr(executor, "watch", watch)
    pass_time(live, 2)
    assert len(live.store.get(fine.id)["watch"]) == 2
