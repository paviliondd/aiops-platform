"""CPU and memory per pod: storage, gaps, limits and access."""
from datetime import datetime, timedelta, timezone

import pytest

from app import usage, watcher
from app.audit import AuditService, InMemoryAuditStore
from app.inventory import pod_sizes

from .fakes import NOW, api, auth, cluster, documents, registry_for, telemetry, used
from .test_clusters import incident_store
from .test_lifecycle import pod

MI = 2**20


def row(name="web-1", cpu=0.1, memory=64 * MI, limit=128 * MI, namespace="shop", workload="Deployment/web"):
    return {"cluster_id": "local", "namespace": namespace, "pod": name, "workload": workload, "cpu": cpu, "memory": memory, "cpu_request": 0.1, "cpu_limit": None, "memory_request": 64 * MI, "memory_limit": limit}


def test_samples_share_a_step_and_old_steps_are_removed(telemetry):
    telemetry.add_pod_usage(NOW, []); telemetry.add_pod_usage(NOW, [row(cpu=0.1), row("web-2")])
    telemetry.add_pod_usage(NOW + timedelta(minutes=1), [row(cpu=0.3, memory=32 * MI)])
    telemetry.add_pod_usage(NOW + timedelta(minutes=10), [row(cpu=0.2)])
    rows = telemetry.pod_usage("local", "shop", NOW - timedelta(hours=1), pod="web-1")
    assert [r["samples"] for r in rows] == [2, 1] and rows[0]["cpu_sum"] == pytest.approx(0.4) and rows[0]["cpu_max"] == 0.3 and rows[0]["memory_max"] == 64 * MI
    assert telemetry.pod_usage("local", "other", NOW - timedelta(hours=1)) == [] and telemetry.pod_usage("local", "shop", NOW - timedelta(hours=1), workload="Deployment/x") == []
    assert len(telemetry.pod_usage("local", "shop", NOW - timedelta(hours=1), NOW)) == 2
    telemetry.prune_pod_usage(NOW + timedelta(minutes=5))
    assert len(telemetry.pod_usage("local", "shop", NOW - timedelta(hours=1))) == 1


def test_report_puts_pods_near_their_limit_first_and_keeps_gaps(telemetry):
    for minutes in (0, 5, 60): telemetry.add_pod_usage(NOW + timedelta(minutes=minutes), [row("calm", memory=10 * MI), row("full", memory=120 * MI), row("free", memory=900 * MI, limit=None)])
    telemetry.add_pod_usage(NOW, [row("stopped", memory=127 * MI)])
    result = usage.report(telemetry.pod_usage("local", "shop", NOW - timedelta(hours=1)), NOW + timedelta(minutes=61))
    assert [p["pod"] for p in result["pods"]] == ["full", "calm", "free", "stopped"] and result["live_pods"] == 3
    full = result["pods"][0]
    assert full["memory_percent"] == 93.8 and full["cpu_percent"] is None and len(full["points"]) == 3  # nothing is invented for the missing 55 minutes
    assert result["totals"][0][3] == (10 + 120 + 900 + 127) * MI
    assert usage.report([], NOW) == {"measured": False, "step_seconds": 300, "pods": [], "total_pods": 0, "live_pods": 0, "totals": []}


def test_long_periods_are_merged_without_losing_the_peak(telemetry):
    for i in range(100): telemetry.add_pod_usage(NOW + timedelta(minutes=5 * i), [row(cpu=2.0 if i == 50 else 0.1)])
    points = usage.report(telemetry.pod_usage("local", "shop", NOW - timedelta(hours=1)), NOW)["pods"][0]["points"]
    assert len(points) <= usage.SPARK and max(p[2] for p in points) == 2.0


def test_a_pod_has_a_limit_only_when_every_container_has_one():
    def spec(*resources): return {"spec": {"containers": [{"name": str(i), "resources": r} for i, r in enumerate(resources)]}}
    assert pod_sizes(spec({"limits": {"memory": "64Mi", "cpu": "100m"}}, {"limits": {"memory": "64Mi"}})) == {"cpu_request": None, "cpu_limit": None, "memory_request": None, "memory_limit": 128 * MI}
    assert pod_sizes(spec())["memory_limit"] is None


def test_the_collector_records_each_pod(cluster, documents, telemetry):
    cluster.podlist = [pod("web-1", "u1"), pod("web-2", "u2")]
    cluster.extra["usage"] = [{"metadata": {"name": n}, "containers": [{"name": "web", "usage": {"cpu": c, "memory": "64Mi"}}, {"name": "side", "usage": {"cpu": "50m", "memory": "1Mi"}}]} for n, c in (("web-1", "100m"), ("web-2", "300m"), ("gone", "9"))]
    watcher.scan_inventory(registry_for(cluster.cfg), documents, telemetry, watcher.FailureLog(AuditService(InMemoryAuditStore())), lambda cfg: cluster, NOW)
    found = {r["pod"]: r for r in telemetry.pod_usage("local", "shop", NOW - timedelta(hours=1))}
    assert set(found) == {"web-1", "web-2"} and found["web-2"]["cpu_max"] == pytest.approx(0.35) and found["web-1"]["memory_max"] == 65 * MI


def test_only_people_with_access_to_the_namespace_can_read_usage(cluster, incident_store):
    client, now = api(cluster.cfg, incident_store), datetime.now(timezone.utc)
    used("get_telemetry").add_pod_usage(now, [row()]); used("get_telemetry").add_pod_usage(now, [row(namespace="payments")])
    body = client.get("/api/usage/pods?cluster_id=local&namespace=shop", headers=auth()).json()
    assert [p["pod"] for p in body["pods"]] == ["web-1"] and body["pods"][0]["live"]
    assert client.get("/api/usage/pods?cluster_id=local&namespace=payments", headers=auth()).status_code == 404
    assert client.get("/api/usage/pods?cluster_id=local&namespace=shop").status_code == 401
    past = {"cluster_id": "local", "namespace": "shop", "hours": 2, "around": (now - timedelta(days=1)).isoformat()}
    assert client.get("/api/usage/pods", params=past, headers=auth()).json()["measured"] is False
    assert client.get("/api/usage/pods", params={**past, "around": "2026-12-01T00:00:00"}, headers=auth()).status_code == 422
