from datetime import datetime, timedelta, timezone

import pytest

from app import inventory, watcher
from app.inventory import quantity, refresh, snapshot
from app.services import heatmap, topology

from .fakes import NOW, api, auth, cluster, deployment, documents, problem, registry_for, service, telemetry, used
from .test_clusters import incident_store
from .test_learning import errors
from .test_lifecycle import pod
from .test_logscan import log_store

SCOPE = {"local": {"shop"}}


@pytest.mark.parametrize("text,value", [("250m", 0.25), ("2", 2), ("123456789n", 0.123456789), ("128Mi", 128 * 2**20), ("1Gi", 2**30), ("1500k", 1.5e6), ("", None), (None, None), ("abc", None)])
def test_quantity(text, value): assert quantity(text) == (pytest.approx(value) if value is not None else None)


def test_first_snapshot_is_a_starting_point_and_later_ones_show_changes(cluster, documents, telemetry):
    assert refresh(cluster, "shop", documents, telemetry, NOW)["changes"] == 0
    assert refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=1))["changes"] == 0
    cluster.deployments = [deployment(image="shop/web:2", replicas=5, by="argocd-controller", revision="2"), deployment("api")]
    refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=2))
    found = {(c["workload"], c["change"]): c for c in telemetry.changes(SCOPE)}
    assert set(found) == {("Deployment/web", "image"), ("Deployment/web", "scaled"), ("Deployment/api", "created")}
    assert found["Deployment/web", "image"]["details"][0] == {"field": "image", "container": "web", "before": "shop/web:1", "after": "shop/web:2"}
    cluster.deployments = [deployment("api", resources={"limits": {"memory": "1Gi"}})]
    refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=3))
    assert {(c["workload"], c["change"]) for c in telemetry.changes(SCOPE, since=NOW + timedelta(minutes=3))} == {("Deployment/web", "deleted"), ("Deployment/api", "resources")}


def test_autoscaler_changes_are_marked(cluster, documents, telemetry):
    cluster.extra["autoscalers"] = [{"metadata": {"name": "web"}, "spec": {"scaleTargetRef": {"kind": "Deployment", "name": "web"}, "minReplicas": 2, "maxReplicas": 9}, "status": {"currentReplicas": 2}}]
    refresh(cluster, "shop", documents, telemetry, NOW); cluster.deployments = [deployment(replicas=4)]
    refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=1))
    change, = telemetry.changes(SCOPE)
    assert change["automatic"]


def test_an_unreadable_autoscaler_does_not_blame_a_person(cluster, documents, telemetry):
    scaler = [{"metadata": {"name": "web"}, "spec": {"scaleTargetRef": {"kind": "Deployment", "name": "web"}, "minReplicas": 2, "maxReplicas": 9}, "status": {}}]
    cluster.extra["autoscalers"] = scaler; refresh(cluster, "shop", documents, telemetry, NOW)
    del cluster.extra["autoscalers"]; cluster.deployments = [deployment(replicas=4)]
    refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=1))
    assert telemetry.changes(SCOPE)[0]["automatic"] is True  # it was read a minute earlier
    documents.delete("inventory", "local/shop"); refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=2))
    cluster.deployments = [deployment(replicas=6)]; refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=3))
    assert telemetry.changes(SCOPE)[0]["automatic"] is None  # never read: said, not guessed


def test_only_names_of_configmaps_are_kept(cluster, documents):
    pod_spec = cluster.deployments[0]["spec"]["template"]["spec"]
    pod_spec["volumes"] = [{"name": "a", "configMap": {"name": "files"}}, {"name": "b", "projected": {"sources": [{"configMap": {"name": "mixed"}}, {"secret": {"name": "s"}}]}}]
    pod_spec["containers"][0].update(envFrom=[{"configMapRef": {"name": "all"}}, {"secretRef": {"name": "s"}}], env=[{"name": "A", "valueFrom": {"configMapKeyRef": {"name": "one", "key": "k"}}}])
    assert snapshot(cluster, "shop", NOW)["workloads"][0]["configs"] == ["all", "files", "mixed", "one"]


def test_configmaps_only_when_asked_and_never_their_contents(cluster, documents, telemetry):
    cluster.configmaps = {"app": "1", "app-leader": "1"}
    assert "configmaps" not in snapshot(cluster, "shop", NOW)
    refresh(cluster, "shop", documents, telemetry, NOW, True); cluster.configmaps = {"app": "2", "app-leader": "2"}
    refresh(cluster, "shop", documents, telemetry, NOW + timedelta(minutes=1), True)
    assert [c["workload"] for c in telemetry.changes(SCOPE)] == ["ConfigMap/app"]


def test_missing_optional_apis_are_reported_not_hidden(cluster):
    result = snapshot(cluster, "shop", NOW)
    assert result["coverage"]["services"] == "kubernetes_unavailable" and result["services"] == [] and len(result["workloads"]) == 1


def test_topology_links_ingress_service_and_workload_and_shows_a_broken_link(cluster):
    cluster.extra = {"services": [{"metadata": {"name": "web"}, "spec": {"selector": {"app": "web"}, "ports": [{"port": 80}]}}, {"metadata": {"name": "headless"}, "spec": {}}],
                     "ingresses": [{"metadata": {"name": "site"}, "spec": {"rules": [{"host": "shop.example.com", "http": {"paths": [
                         {"backend": {"service": {"name": "web"}}}, {"backend": {"service": {"name": "gone"}}}]}}]}}]}
    found = topology(snapshot(cluster, "shop", NOW), [])
    links = {(e["from"], e["to"]): e["broken"] for e in found["edges"]}
    assert links == {("Ingress/site", "Service/web"): False, ("Ingress/site", "Service/gone"): True, ("Service/web", "Deployment/web"): False}
    assert next(n for n in found["nodes"] if n["id"] == "Service/gone")["missing"]


def states(cluster, documents, logs, active=(), at=NOW, taken=NOW):
    documents.put("inventory", "local/shop", snapshot(cluster, "shop", taken))
    return {r["name"]: r for r in heatmap([documents.get("inventory", "local/shop")], active, logs, documents, SCOPE, at)}


def test_heatmap_states(cluster, documents, log_store):
    cluster.deployments = [deployment(n, ready=r) for n, r in (("ok", 2), ("down", 0), ("partial", 1), ("hurt", 2), ("failing", 2))] + [deployment("off", replicas=0, ready=0)]
    errors(log_store, 1, NOW, "FATAL out of disk", "Deployment/failing", level="fatal")
    rows = states(cluster, documents, log_store, [{**problem("hurt"), "status": "open"}])
    assert {k: v["state"] for k, v in rows.items()} == {"ok": "normal", "down": "critical", "partial": "warning", "hurt": "degraded", "failing": "critical", "off": "normal"}
    assert rows["down"]["reasons"] == ["no_ready_pods"] and rows["hurt"]["incidents"][0]["severity"] == "critical"


def test_old_data_is_unknown_never_normal(cluster, documents, log_store):
    assert states(cluster, documents, log_store, taken=NOW - timedelta(hours=1))["web"]["state"] == "unknown"


def test_usage_follows_the_busiest_pod(cluster, documents, telemetry):
    cluster.podlist = [pod("web-1", "u1", healthy=True), pod("web-2", "u2", healthy=True)]
    cluster.extra["usage"] = [{"metadata": {"name": n}, "containers": [{"name": "web", "usage": {"cpu": c, "memory": m}}]} for n, c, m in (("web-1", "100m", "64Mi"), ("web-2", "300m", "32Mi"), ("gone", "9", "9Gi"))]
    failures = watcher.FailureLog(service(None).audit)
    totals = watcher.scan_inventory(registry_for(cluster.cfg), documents, telemetry, failures, cluster, NOW)
    assert totals["usage_rows"] == 1 and totals["failed"] == 0
    row, = telemetry.usage(SCOPE, NOW - timedelta(hours=1))
    assert (row["workload"], row["cpu_max"], row["memory_max"]) == ("Deployment/web", 0.3, 64 * 2**20)


def test_one_unreadable_namespace_does_not_stop_the_job(cluster, documents, telemetry):
    def broken(*a): raise inventory.ClusterError("kubernetes_request_denied", 502)
    cluster.workloads = broken; audit = service(None).audit
    for _ in range(3): totals = watcher.scan_inventory(registry_for(cluster.cfg), documents, telemetry, failures := watcher.FailureLog(audit), cluster, NOW)
    assert totals["failed"] == 1 and documents.list("inventory") == []


def test_api(cluster, incident_store):
    client = api(cluster.cfg, incident_store); docs, tele, now = used("get_documents"), used("get_telemetry"), datetime.now(timezone.utc)
    refresh(cluster, "shop", docs, tele, now - timedelta(minutes=5)); cluster.deployments = [deployment(image="shop/web:2")]
    refresh(cluster, "shop", docs, tele, now - timedelta(minutes=2))
    row, _ = service(incident_store).save(problem(at=now), "test")
    items = client.get("/api/services", headers=auth()).json()["items"]
    assert [(i["name"], i["state"], i["images"]) for i in items] == [("web", "degraded", ["shop/web:2"])]
    assert client.get("/api/services", headers=auth(name="outsider")).json()["items"] == []
    detail = client.get("/api/services/detail?cluster_id=local&namespace=shop&workload=Deployment/web", headers=auth()).json()
    assert [c["change"] for c in detail["changes"]] == ["image"]
    assert client.get("/api/services/detail?cluster_id=local&namespace=shop&workload=Deployment/web", headers=auth(name="outsider")).status_code == 404
    assert client.get("/api/topology?cluster_id=local&namespace=shop", headers=auth()).json()["nodes"][0]["state"] == "degraded"
    assert client.get("/api/topology?cluster_id=local&namespace=shop", headers=auth(name="outsider")).status_code == 404
    feed = client.get("/api/changes", headers=auth()).json()
    assert len(feed["items"]) == 1 and [i["id"] for i in feed["incidents"]] == [row["id"]]
    found = client.get(f"/api/incidents/{row['id']}/suspects", headers=auth()).json()["items"]
    assert found[0]["change"] == "image" and found[0]["minutes_before"] == 2 and (found[0]["relation"], found[0]["confidence"]) == ("same", "likely")
    assert client.get(f"/api/incidents/{row['id']}/suspects", headers=auth(name="outsider")).status_code in (403, 404)
    assert client.get("/api/version", headers=auth()).json()["version"] and client.get("/api/version").status_code == 401
