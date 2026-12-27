from datetime import timedelta

import pytest

from app import learning, watcher
from app.learning import BUCKET, AgentSettings, baseline, evaluate, judge
from app.logscan import LogScanner, add_line, bucket_of

from .fakes import NOW, Cluster, auth, api, cluster, documents, registry_for, service, used
from .test_clusters import incident_store
from .test_logscan import log_store

SETTINGS = AgentSettings()


def errors(store, count, at=NOW, text="ERROR payment failed", workload="Deployment/web", cluster_id="local", namespace="shop", level="error"):
    groups = {}
    for _ in range(count): add_line(groups, cluster_id, namespace, workload, "web", "web-1", at, level, text, text)
    store.save(f"x/{at}/{text}", at, list(groups.values()))
    return next(iter(groups))


def usual_traffic(store, per_bucket=4, days=2, **extra):
    start = bucket_of(NOW - timedelta(days=days))
    for i in range(int(timedelta(days=days) / BUCKET) - 3): key = errors(store, per_bucket, start + i * BUCKET, **extra)
    return key


def mode(documents, value): documents.put("settings", "agent", {"mode": value})


def test_usual_amount_of_a_known_error_is_quiet_and_a_jump_is_a_spike(log_store, documents):
    key = usual_traffic(log_store); mode(documents, "detect")
    errors(log_store, 9)
    assert evaluate(log_store, documents, NOW)["findings"] == 0
    errors(log_store, 60)
    result = evaluate(log_store, documents, NOW)
    (finding, count, row), = result["incidents"]["local", "shop", "Deployment/web"]
    assert (finding["verdict"], count, row["id"]) == ("spike", 69, key) and 7.5 < finding["usual"] <= 8 and finding["score"] > 3


def test_new_error_needs_a_few_lines_but_a_fatal_one_does_not(log_store, documents):
    mode(documents, "detect")
    errors(log_store, 2)
    assert evaluate(log_store, documents, NOW)["findings"] == 0
    errors(log_store, 1)
    assert evaluate(log_store, documents, NOW)["incidents"]["local", "shop", "Deployment/web"][0][0]["verdict"] == "new"
    row = {"known": None, "total": 1, "first_seen": NOW, "severity": "fatal"}
    assert judge(row, 1, SETTINGS, None, NOW)["verdict"] == "new"


@pytest.mark.parametrize("value,opens,recorded", [("training", 0, 0), ("shadow", 0, 1), ("detect", 1, 1)])
def test_modes(log_store, documents, value, opens, recorded):
    mode(documents, value); errors(log_store, 5)
    assert len(evaluate(log_store, documents, NOW)["incidents"]) == opens and len(documents.list("detection")) == recorded


def test_shadow_is_the_default_and_repeated_sightings_update_one_record(log_store, documents):
    errors(log_store, 5)
    for _ in range(3): evaluate(log_store, documents, NOW)
    (_, doc), = documents.list("detection")
    assert doc["mode"] == "shadow" and doc["sightings"] == 3 and doc["peak"] == 5


def test_new_workload_gets_a_grace_period(log_store, documents):
    mode(documents, "detect"); errors(log_store, 5)
    def seen(minutes): documents.put("inventory", "local/shop", {"cluster_id": "local", "namespace": "shop", "workloads": [
        {"kind": "Deployment", "name": "web", "first_seen": (NOW - timedelta(minutes=minutes)).isoformat()}]})
    seen(5); assert evaluate(log_store, documents, NOW)["findings"] == 0
    seen(45); assert evaluate(log_store, documents, NOW)["findings"] == 1


def test_person_decides(log_store, documents):
    mode(documents, "detect"); key = errors(log_store, 5)
    log_store.set_known(key, True); assert evaluate(log_store, documents, NOW)["findings"] == 0
    log_store.set_known(key, False); assert evaluate(log_store, documents, NOW)["findings"] == 1
    assert evaluate(log_store, documents, NOW + timedelta(minutes=5))["findings"] == 1  # watched: keeps reporting


def test_baseline_ignores_one_past_outage_and_needs_history():
    first, end = NOW - timedelta(days=5), bucket_of(NOW) - 2 * BUCKET
    points = [(end - i * BUCKET, 2) for i in range(int(timedelta(days=5) / BUCKET) - 2)]
    quiet = baseline(points, first, NOW)
    outage = baseline([(at, 900 if i == 700 else n) for i, (at, n) in enumerate(points)], first, NOW)
    assert quiet["in_use"] == "hour" and abs(outage["overall"]["mean"] - quiet["overall"]["mean"]) < 0.2
    assert baseline(points[:3], NOW - timedelta(minutes=20), NOW)["in_use"] is None


@pytest.mark.parametrize("bad", [{"mode": "on"}, {"spike_z": 0}, {"known_after": 1}, {"other": 1}])
def test_invalid_settings(bad):
    with pytest.raises(ValueError): AgentSettings(**bad)


def test_detect_mode_opens_one_incident_and_keeps_the_threshold_for_unknown_errors_only(log_store, documents, incident_store, cluster):
    mode(documents, "detect"); scanner = LogScanner(log_store, lambda: NOW); scanner.scan = lambda *a: {}
    svc, registry = service(incident_store), registry_for(cluster.cfg)
    errors(log_store, 30)
    watcher.learning.evaluate, original = lambda logs, docs: original(logs, docs, NOW), watcher.learning.evaluate
    try:
        totals = watcher.scan_logs(svc, scanner, registry, 20, cluster, documents)
        rows = incident_store.list()
        assert totals["findings"] == 1 and len(rows) == 1 and "NewErrorPattern" in rows[0]["signals"]
        assert rows[0]["diagnosis"]["findings"][0]["rule"]
        # A known error at its usual (high) rate is over the fixed threshold but not unusual.
        usual_traffic(log_store, 15, workload="Deployment/noisy"); errors(log_store, 25, workload="Deployment/noisy")
        watcher.scan_logs(svc, scanner, registry, 20, cluster, documents)
        assert {r["workload"]["name"] for r in incident_store.list()} == {"web"}
    finally: watcher.learning.evaluate = original


def test_fixed_threshold_still_works_in_shadow_mode(log_store, documents, incident_store, cluster):
    scanner = LogScanner(log_store); scanner.scan = lambda *a: {}
    errors(log_store, 25, watcher.datetime.now(watcher.timezone.utc))
    watcher.scan_logs(service(incident_store), scanner, registry_for(cluster.cfg), 20, cluster, documents)
    assert [r["signals"] for r in incident_store.list()] == [["LogErrorSpike"]]


def test_api_roles_and_scope(cluster, incident_store):
    client = api(cluster.cfg, incident_store); logs = used("get_log_store")
    now = learning.datetime.now(learning.timezone.utc)
    mine, other = errors(logs, 5, now), errors(logs, 5, now, namespace="secret")
    learning.evaluate(logs, used("get_documents"))
    body = client.get("/api/agent", headers=auth()).json()
    assert body["settings"]["mode"] == "shadow" and [d["pattern_id"] for d in body["detections"]] == [mine]
    new = {**body["settings"], "mode": "detect"}
    assert client.post("/api/agent/settings", json=new, headers=auth("approver")).status_code == 403
    assert client.post("/api/agent/settings", json=new, headers=auth("admin")).json()["mode"] == "detect"
    assert client.post("/api/agent/settings", json={**new, "spike_z": 0.1}, headers=auth("admin")).status_code == 422
    decide = lambda key, role: client.post(f"/api/error-logs/{key}/learning", json={"decision": "known"}, headers=auth(role)).status_code
    assert (decide(mine, "viewer"), decide(other, "operator"), decide(mine, "operator")) == (403, 404, 200)
    assert client.get("/api/agent", headers=auth()).json()["detections"] == []
    assert client.get(f"/api/error-logs/{mine}/baseline", headers=auth()).json()["status"] == "known"
    assert client.get(f"/api/error-logs/{other}/baseline", headers=auth()).status_code == 404
