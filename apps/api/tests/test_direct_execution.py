import copy
import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from app import executor
from app.clusters import ClusterError
from app.direct_execution import DirectKube
from app.execution import ExecutionService

from .test_clusters import config
from .test_execution import ACTION, AP, OP, FakeReader, execution_store, svc

CURRENT = {"kind": "Deployment", "metadata": {"uid": "uid-web", "resourceVersion": "7", "name": "web", "namespace": "shop"},
           "spec": {"replicas": 2, "template": {"spec": {"containers": [{"name": "web", "image": "nginx:1", "env": [{"name": "K", "value": "do-not-store"}],
                                                                       "resources": {"limits": {"memory": "64Mi"}}}]}}}}
SCALE = {"type": "scale", "kind": "Deployment", "namespace": "shop", "name": "web", "replicas": 3}


def kube(tmp_path, respond, calls):
    cfg = config(tmp_path)
    cfg = cfg.model_copy(update={"write_token_file": cfg.token_file})
    def handle(request):
        calls.append(request)
        result = respond(request)
        if isinstance(result, Exception): raise result
        return result
    return DirectKube(cfg, httpx.MockTransport(handle))


def ok(_): return httpx.Response(200, json={})


def test_preview_is_a_server_dry_run_and_hides_env(tmp_path):
    calls = []
    preview = kube(tmp_path, ok, calls).preview(SCALE, CURRENT)
    assert calls[0].method == "PATCH" and calls[0].url.params["dryRun"] == "All"
    assert calls[0].url.path == "/apis/apps/v1/namespaces/shop/deployments/web"
    assert json.loads(calls[0].content) == {"metadata": {"uid": "uid-web", "resourceVersion": "7"}, "spec": {"replicas": 3}}
    assert "do-not-store" not in json.dumps(preview)


@pytest.mark.parametrize("action,content_type", [
    (SCALE, "application/merge-patch+json"),
    ({"type": "rollout_restart", "kind": "Deployment", "namespace": "shop", "name": "web"}, "application/strategic-merge-patch+json"),
    ({"type": "patch_resource", "kind": "Deployment", "namespace": "shop", "name": "web",
      "patch": {"spec": {"template": {"spec": {"containers": [{"name": "web", "resources": {"limits": {"memory": "128Mi"}}}]}}}}}, "application/strategic-merge-patch+json"),
])
def test_mutation_carries_preconditions_and_no_dry_run(tmp_path, action, content_type):
    calls = []; k = kube(tmp_path, ok, calls)
    preview = k.preview(action, CURRENT)
    assert k.mutate(action, CURRENT, preview=preview)["exit_code"] == 0
    assert "dryRun" not in calls[1].url.params and calls[1].headers["content-type"] == content_type
    assert json.loads(calls[1].content)["metadata"] == {"uid": "uid-web", "resourceVersion": "7"}


def test_changed_target_is_refused_after_preview(tmp_path):
    k = kube(tmp_path, ok, []); preview = k.preview(SCALE, CURRENT)
    changed = copy.deepcopy(CURRENT); changed["spec"]["template"]["spec"]["containers"][0]["image"] = "nginx:2"
    with pytest.raises(ClusterError) as error: k.mutate(SCALE, changed, preview=preview)
    assert error.value.code == "preview_changed"


@pytest.mark.parametrize("response,timed_out", [(httpx.Response(409, text="secret body"), False), (httpx.Response(403), False),
                                                (httpx.Response(500), True), (httpx.ReadTimeout("x"), True), (httpx.ConnectError("x"), False)])
def test_failures_are_bounded_and_lost_answers_are_unknown(tmp_path, response, timed_out):
    result = kube(tmp_path, lambda _: response, []).mutate(SCALE, CURRENT)
    assert result["exit_code"] == 1 and result["timed_out"] is timed_out and "secret body" not in str(result)


def test_no_write_credential_or_foreign_namespace_never_reaches_the_cluster(tmp_path):
    calls = []; k = kube(tmp_path, ok, calls)
    with pytest.raises(ClusterError): k.preview({**SCALE, "namespace": "other"}, CURRENT)
    k.cfg = config(tmp_path)
    with pytest.raises(ClusterError) as error: k.preview(SCALE, CURRENT)
    assert error.value.code == "execution_not_configured" and calls == []


def executed(svc):
    a = svc.propose("local", ACTION, OP); svc.approvals.approve(a.id, user=AP.username, role=AP.role)
    svc.execute(a.id, a.action_hash, AP)
    return a


def test_recovery_is_checked_once_after_the_wait(svc, monkeypatch):
    a, calls = executed(svc), []
    def verify(service, key):
        calls.append(key); row = service.store.get(key); row["recovery"] = {"verdict": "healthy"}; service.store.save(key, row); return row
    monkeypatch.setattr(executor, "verify_execution", verify)
    now = datetime.now(timezone.utc)
    assert executor.verify_due(svc, now) == []
    assert executor.verify_due(svc, now + timedelta(seconds=181)) == [a.id] and executor.verify_due(svc, now + timedelta(seconds=400)) == []
    assert calls == [a.id]


@pytest.mark.parametrize("verdict,expected", [("degraded", 1), ("healthy", 0), ("unknown", 0)])
def test_attached_rollback_runs_only_when_degraded(svc, monkeypatch, verdict, expected):
    a, rolled = executed(svc), []
    row = svc.store.get(a.id)
    row["attached_rollback"] = {"approval_id": "r1", "expected_hash": "h", "actor": {"sub": "s", "username": "u", "email": None, "roles": [], "role": "approver"}}
    svc.store.save(a.id, row)
    def verify(service, key):
        r = service.store.get(key); r["recovery"] = {"verdict": verdict}; service.store.save(key, r); return r
    monkeypatch.setattr(executor, "verify_execution", verify)
    monkeypatch.setattr(executor, "approved_rollback", lambda *args: rolled.append(args[2]) or {"state": "succeeded"})
    executor.verify_due(svc, datetime.now(timezone.utc) + timedelta(seconds=181))
    assert len(rolled) == expected and bool(svc.store.get(a.id).get("rollback")) is bool(expected)
