"""Nodes, volumes, quotas and jobs: measured by the kubelet, judged, stored and shown to the right people."""
import copy
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import foresight, resources
from app.chat import Toolbox
from app.clusters import CLUSTER_WIDE, ClusterError, KubeReader
from app.knowledge import diagnose
from app.watcher import scan_inventory

from .fakes import NOW, Cluster, api, auth, documents, registry_for, service, telemetry, used
from .test_chat import OPERATOR
from .test_clusters import config, incident_store

GIB = 2**30


def node(name="n1", ready="True", cordoned=False, **conditions):
    return {"metadata": {"name": name, "creationTimestamp": "2026-11-01T00:00:00Z", "labels": {"node-role.kubernetes.io/control-plane": "true", "topology.kubernetes.io/zone": "a"}},
            "spec": {"unschedulable": True} if cordoned else {},
            "status": {"addresses": [{"type": "InternalIP", "address": "10.0.0.7"}], "capacity": {"cpu": "4", "memory": "8Gi", "pods": "110", "nvidia.com/gpu": "2"},
                       "allocatable": {"cpu": "3800m", "memory": "7Gi", "pods": "110", "nvidia.com/gpu": "2"},
                       "conditions": [{"type": "Ready", "status": ready, "lastTransitionTime": "2026-12-01T07:00:00Z"}, *({"type": k, "status": v} for k, v in conditions.items())],
                       "nodeInfo": {"kubeletVersion": "v1.37.0", "osImage": "Ubuntu 24.04", "kernelVersion": "6.8", "architecture": "amd64", "containerRuntimeVersion": "containerd://2"}}}


def pod(name="web-1", ns="shop", claim=None, phase="Running", gpu=None):
    return {"metadata": {"name": name, "namespace": ns, "labels": {"app": "web"}},
            "spec": {"nodeName": "n1", "containers": [{"name": "web", "resources": {"requests": {"cpu": "500m", "memory": "1Gi", **({"nvidia.com/gpu": gpu} if gpu else {})}}}],
                     "volumes": [{"name": "d", "persistentVolumeClaim": {"claimName": claim}}] if claim else []},
            "status": {"phase": phase, "containerStatuses": [{"name": "web", "ready": True, "restartCount": 3}]}}


def stats(at=NOW, rx=1000, disk=50, volume=20, claim="data"):
    stamp = at.isoformat()
    def fs(used, inodes=10): return {"capacityBytes": 100 * GIB, "availableBytes": (100 - used) * GIB, "usedBytes": GIB, "inodes": 1000, "inodesFree": 1000 - 10 * inodes}
    return {"node": {"cpu": {"usageNanoCores": 2_000_000_000, "psi": {"some": {"avg60": 1.25}}}, "memory": {"workingSetBytes": 4 * GIB}, "fs": fs(disk), "runtime": {"imageFs": fs(disk)}, "rlimit": {"maxpid": 1000, "curproc": 100},
                     "network": {"time": stamp, "rxBytes": rx, "txBytes": 2 * rx}},
            "pods": [{"podRef": {"name": "web-1", "namespace": "shop"}, "containers": [{"name": "web", "cpu": {"usageNanoCores": 250_000_000}, "memory": {"workingSetBytes": GIB}}],
                      "network": {"time": stamp, "rxBytes": rx, "txBytes": rx}, "ephemeral-storage": {"usedBytes": 5000}, "volume": [{"name": "d", "pvcRef": {"name": claim, "namespace": "shop"}, **fs(volume)}]},
                     {"podRef": {"name": "secret-thing", "namespace": "kube-system"}, "containers": [{"name": "x", "cpu": {"usageNanoCores": 1}, "memory": {"workingSetBytes": 1}}]}]}


class Machines(Cluster):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.machines, self.measured, self.podlist, self.metrics = [node()], {"n1": stats()}, [pod(claim="data")], None
        self.system = [pod("secret-thing", "kube-system")]
        self.extra = {"volumes": [{"metadata": {"name": "data", "creationTimestamp": "2026-11-01T00:00:00Z"}, "spec": {"storageClassName": "ssd", "accessModes": ["ReadWriteOnce"]}, "status": {"phase": "Bound", "capacity": {"storage": "100Gi"}}}],
                      "quotas": [{"metadata": {"name": "team"}, "status": {"hard": {"requests.cpu": "1", "pods": "10"}, "used": {"requests.cpu": "950m", "pods": "1"}}}], "jobs": [], "cronjobs": []}
    def nodes(self): return copy.deepcopy(self.machines)
    def all_pods(self): return copy.deepcopy(self.podlist + self.system)
    def node_metrics(self):
        if self.metrics is None: raise ClusterError("kubernetes_unavailable", 502)
        return self.metrics
    def node_stats(self, n):
        found = self.measured.get(n["metadata"]["name"])
        if found is None: raise ClusterError("node_unreachable", 502)
        return copy.deepcopy(found)


@pytest.fixture
def cluster(tmp_path): return Machines(config(tmp_path))


def test_one_reading_covers_the_whole_cluster(cluster):
    rates = resources.Rates()
    resources.collect(cluster, ("shop",), rates, NOW)
    cluster.measured["n1"] = stats(NOW + timedelta(seconds=60), rx=7000)
    doc, usage = resources.collect(cluster, ("shop",), rates, NOW + timedelta(seconds=60))
    n = doc["nodes"][0]
    assert (n["cpu"]["percent"], n["memory"]["percent"], n["disk"]["percent"], n["pids"]["percent"], n["cpu"]["waiting"]) == (50.0, 50.0, 50.0, 10.0, 1.2)
    assert n["network"] == {"rx": 100.0, "tx": 200.0} and n["image_disk"] is None and n["roles"] == ["control-plane"]
    # Requests of system pods fill the node too, although nobody sees those pods.
    assert (n["pods"]["used"], n["cpu"]["requested"], n["memory"]["requested"]) == (2, 1.0, 2.0 * GIB)
    assert "secret-thing" not in str(doc) and set(usage) == {("shop", "web-1")}
    assert usage["shop", "web-1"] == {"containers": {"web": (0.25, float(GIB))}, "storage": 5000, "rx": 100.0, "tx": 100.0}
    v, space = doc["volumes"][0], doc["namespaces"][0]
    assert (v["percent"], v["used_by"], v["size"]) == (20.0, ["Pod/web-1"], 100.0 * GIB)
    assert (space["cpu"], space["pods"], space["restarts"], space["rx"], space["cpu_requested"]) == (0.25, 1, 3, 100.0, 0.5)
    assert [(q["resource"], q["percent"]) for q in doc["quotas"]] == [("pods", 10.0), ("requests.cpu", 95.0)]
    assert set(doc["coverage"].values()) == {"available"}


def test_counters_that_restart_give_no_rate_and_nothing_measured_is_not_zero(cluster):
    rates = resources.Rates()
    assert resources.collect(cluster, ("shop",), rates, NOW)[0]["nodes"][0]["network"] == {"rx": None, "tx": None}
    cluster.measured["n1"] = stats(NOW + timedelta(seconds=60), rx=10)
    assert resources.collect(cluster, ("shop",), rates, NOW)[0]["nodes"][0]["network"]["rx"] is None
    cluster.measured = {}
    doc, usage = resources.collect(cluster, ("shop",), rates, NOW)
    n = doc["nodes"][0]
    assert n["cpu"]["percent"] is n["disk"]["used"] is n["source"] is doc["namespaces"][0]["cpu"] is None and usage == {}
    assert doc["coverage"]["stats"] == "node_unreachable" and doc["volumes"][0]["percent"] is None
    cluster.machines, cluster.measured = [node(), node("n2")], {"n1": stats()}
    assert resources.collect(cluster, ("shop",), rates, NOW)[0]["coverage"] | {"stats": "partial", "stats_reason": "node_unreachable"} == resources.collect(cluster, ("shop",), rates, NOW)[0]["coverage"]
    cluster.machines, cluster.measured = [node()], {}
    cluster.metrics = [{"metadata": {"name": "n1"}, "usage": {"cpu": "1", "memory": "2Gi"}}]
    n = resources.collect(cluster, ("shop",), rates, NOW)[0]["nodes"][0]
    assert (n["source"], n["cpu"]["percent"], n["memory"]["percent"]) == ("metrics-server", 25.0, 25.0)


def test_without_access_to_nodes_the_namespaces_are_still_measured(cluster):
    def denied(): raise ClusterError("kubernetes_request_denied", 502)
    cluster.nodes = denied
    doc, _ = resources.collect(cluster, ("shop",), resources.Rates(), NOW)
    assert doc["nodes"] == [] and doc["coverage"]["nodes"] == "kubernetes_request_denied"
    assert doc["namespaces"][0]["cpu_requested"] == 0.5 and len(doc["volumes"]) == 1 and resources.summary(doc)["cpu"]["used"] is None


def test_a_starting_container_and_sidecars_count_the_way_the_scheduler_counts():
    p = {"spec": {"containers": [{"resources": {"requests": {"cpu": "1"}}}], "overhead": {"cpu": "100m"},
                  "initContainers": [{"resources": {"requests": {"cpu": "3"}}}, {"restartPolicy": "Always", "resources": {"requests": {"cpu": "500m"}}}]}}
    assert resources.pod_request(p) == {"cpu": 3.1}


def judged(cluster, **kwargs): return {(i["check"], i["target"]): i for i in resources.judge(resources.collect(cluster, ("shop",), resources.Rates(), NOW)[0], now=NOW, **kwargs)}


def test_what_needs_attention(cluster):
    assert {k[0] for k in judged(cluster)} == {"quota"}
    cluster.measured["n1"] = stats(disk=89, volume=91)
    found = judged(cluster)
    assert (found["node_disk", "n1"]["level"], found["volume", "data"]["level"], found["quota", "team"]["level"]) == ("high", "high", "medium")
    assert judged(cluster, full_in={("node", "", "n1"): 2.5})["node_disk", "n1"]["facts"] == {"used_percent": 89.0, "days_left": 2.5}
    cluster.machines = [node(ready="Unknown", DiskPressure="True")]
    assert ("node_down", "n1") in judged(cluster) and ("node_disk", "n1") not in judged(cluster)
    cluster.machines = [node(DiskPressure="True")]
    assert judged(cluster)["node_pressure", "n1"]["facts"] == {"condition": "DiskPressure"}
    cluster.extra["volumes"][0]["status"]["phase"] = "Pending"
    assert judged(cluster)["volume_unbound", "data"]["level"] == "high"


def test_whether_the_cluster_survives_losing_a_node(cluster):
    cluster.machines, cluster.measured = [node(), node("n2")], {"n1": stats(), "n2": stats()}
    doc = resources.collect(cluster, ("shop",), resources.Rates(), NOW)[0]
    assert resources.summary(doc)["survives_node_loss"] is True and resources.summary(doc)["cpu"]["used"] == 4.0
    cluster.podlist = [pod(f"web-{i}") for i in range(9)]
    doc = resources.collect(cluster, ("shop",), resources.Rates(), NOW)[0]
    assert resources.summary(doc)["survives_node_loss"] is False and "node_loss" in {i["check"] for i in resources.judge(doc, now=NOW)}


def test_a_gpu_is_counted_and_failed_jobs_are_named(cluster):
    cluster.podlist = [pod(gpu="1")]
    owner = [{"kind": "CronJob", "name": "night"}]
    failed = {"startTime": "2026-12-01T01:00:00Z", "conditions": [{"type": "Failed", "status": "True", "reason": "BackoffLimitExceeded"}]}
    cluster.extra["jobs"] = [{"metadata": {"name": "night-1", "ownerReferences": owner}, "status": {"startTime": "2026-11-30T01:00:00Z", "completionTime": "2026-11-30T01:01:00Z"}}, {"metadata": {"name": "night-2", "ownerReferences": owner}, "status": failed}]
    cluster.extra["cronjobs"] = [{"metadata": {"name": "night"}, "spec": {"schedule": "0 1 * * *"}, "status": {"lastSuccessfulTime": "2026-11-30T01:01:00Z"}}]
    doc = resources.collect(cluster, ("shop",), resources.Rates(), NOW)[0]
    assert doc["nodes"][0]["gpus"] == [{"name": "nvidia.com/gpu", "total": 2.0, "allocatable": 2.0, "used": 1.0}]
    assert [(j["kind"], j["name"], j["failed"], j["reason"]) for j in doc["jobs"]] == [("CronJob", "night", True, "BackoffLimitExceeded")]
    assert ("job_failed", "CronJob/night") in judged(cluster)


def test_the_day_a_disk_is_full():
    def rows(start, per_step, n=60): return [{"bucket": NOW + timedelta(minutes=5 * i), "samples": 2, "value_sum": 2 * (start + per_step * i), "total": 100.0} for i in range(n)]
    assert resources.days_until_full(rows(50, 0.05)) == pytest.approx(3.3, abs=0.1)
    assert resources.days_until_full(rows(50, 0)) is resources.days_until_full(rows(50, -1)) is resources.days_until_full(rows(50, 1, 5)) is None


class Failures:
    def __init__(self): self.bad = []
    def ok(self, *a): pass
    def failed(self, key, target, details): self.bad.append(details)


def test_a_full_disk_becomes_an_incident_of_the_cluster_and_is_shown(cluster, incident_store, backend):
    store, now = incident_store, datetime.now(timezone.utc).replace(microsecond=0)
    client, person = api(cluster.cfg, store), auth()
    documents, telemetry = used("get_documents"), used("get_telemetry")
    rates, failures, registry = resources.Rates(), Failures(), registry_for(cluster.cfg)
    for step in range(2):
        at = now - timedelta(seconds=60 * (1 - step)); cluster.measured["n1"] = stats(at, rx=1000 * (step + 1), disk=92)
        scan_inventory(registry, documents, telemetry, failures, cluster, at, rates, service(store))
    assert failures.bad == []
    found = store.active()
    assert [(i["namespace"], i["workload"]["kind"], i["pod"], i["occurrences"]) for i in found] == [(CLUSTER_WIDE, "Node", "n1", 2)]
    told = diagnose(found[0])
    assert told["findings"][0]["rule"] == "node-disk-full" and "n1" in str(told["findings"][0]) and told["checks"][0]["command"] == "kubectl describe node n1"
    asked = Toolbox(OPERATOR, registry, store, None, documents, telemetry, cluster, now).run("resources", {})["items"][0]
    assert asked["nodes"][0]["disk"] == 92 and asked["needs_attention"][0]["check"] == "node_disk"
    seen = client.get("/api/resources?cluster_id=local", headers=person)
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["findings"][0]["check"] == "node_disk" and body["summary"]["disk"]["used"] == 92 * GIB and body["stale"] is False and body["volumes"][0]["days_left"] is None
    history = client.get("/api/resources/history?cluster_id=local&kind=node&name=n1", headers=person).json()["metrics"]
    assert set(history) == {"cpu", "memory", "disk", "pids", "rx", "tx"} and history["rx"][-1][1] == pytest.approx(16.6667) and history["disk"][-1][3] == 100 * GIB
    assert client.get("/api/resources/history?cluster_id=local&kind=volume&name=data&namespace=other", headers=person).status_code == 404
    assert [i["id"] for i in client.get("/api/incidents", headers=person).json()["items"]] == [found[0]["id"]]
    one = client.get("/api/usage/pods?cluster_id=local&namespace=shop&pod=web-1", headers=person).json()["pods"][0]
    assert one["rx"] == pytest.approx(16.7) and one["storage"] == 5000 and one["network"][-1][1] == one["rx"]
    warned = foresight.scan(cluster, [], telemetry, foresight.ForesightSettings(), now, probe=None, measured=documents.get(resources.KIND, "local"))
    assert {"node_disk", "quota"} <= {i["check"] for i in warned["items"]} and warned["coverage"]["volumes"] == "available"
    telemetry.prune_pod_usage(now + timedelta(days=1)); assert telemetry.resource_usage("local", now - timedelta(days=1)) == []


def test_a_person_without_the_cluster_sees_none_of_it(tmp_path, documents, telemetry, incident_store):
    closed = config(tmp_path).model_copy(update={"subjects": ("someone-else",)})
    client, person = api(closed, incident_store), auth()
    assert client.get("/api/resources?cluster_id=local", headers=person).status_code == 403
    assert client.get("/api/resources/history?cluster_id=local&kind=node&name=n1", headers=person).status_code == 404


def test_nodes_are_asked_with_an_account_that_can_do_nothing_else(tmp_path):
    calls = []
    def answer(request):
        calls.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/token"): return httpx.Response(201, json={"status": {"token": "narrow"}})
        return httpx.Response(200, json=stats())
    reader = KubeReader(config(tmp_path).model_copy(update={"stats_account": "aiops/aiops-node-stats"}), httpx.MockTransport(answer))
    assert reader.node_stats(node())["node"]["rlimit"]["maxpid"] == 1000
    assert calls[0][0] == "POST" and calls[0][1].endswith("/api/v1/namespaces/aiops/serviceaccounts/aiops-node-stats/token")
    assert calls[1] == ("GET", "https://10.0.0.7:10250/stats/summary", "Bearer narrow")
    with pytest.raises(ClusterError, match="node_stats_not_configured"): KubeReader(config(tmp_path), httpx.MockTransport(answer)).node_stats(node())
    with pytest.raises(ClusterError, match="node_address_unknown"): reader.node_stats({"status": {"addresses": [{"type": "InternalIP", "address": "evil.example/x"}]}})


@pytest.mark.parametrize("problem", [httpx.ConnectError("refused"), httpx.ConnectTimeout("dropped by a firewall")])
def test_a_blocked_kubelet_port_is_named_as_the_reason(tmp_path, problem):
    def answer(request):
        if request.url.path.endswith("/token"): return httpx.Response(201, json={"status": {"token": "short"}})
        raise problem
    r = KubeReader(config(tmp_path).model_copy(update={"stats_account": "aiops/aiops-node-stats"}), httpx.MockTransport(answer))
    with pytest.raises(ClusterError) as error: r.node_stats(node())
    assert error.value.code == "node_unreachable"
