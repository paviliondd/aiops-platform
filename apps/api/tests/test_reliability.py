from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import capacity, foresight, prom, slo
from app.capacity import Prices, recommend, report
from app.clusters import ClusterError
from app.inventory import refresh, snapshot
from app.slo import Slo, evaluate, propose, suggest_target

from .fakes import NOW, api, auth, cluster, deployment, documents, registry_for, service, telemetry, used
from .test_clusters import incident_store

READY = dict(id="web", name="Web", cluster_id="local", namespace="shop", kind="Deployment", workload="web", source="readiness", target=99.0)
QUERY = {**READY, "source": "prometheus", "query": "errors[{window}] / total[{window}]"}


def with_prometheus(cfg): return type(cfg)(**{**cfg.model_dump(), "prometheus_url": "https://prom.example"})


def prometheus(answers, calls=None):
    """answers: {text in the query: value or rows}. The first match wins; no match is an empty result."""
    def handle(request):
        query = httpx.QueryParams(request.content.decode())["query"]
        if calls is not None: calls.append(query)
        for part, value in answers.items():
            if part in query:
                if isinstance(value, httpx.Response): return value
                rows = value if isinstance(value, list) else [({}, value)]
                return httpx.Response(200, json={"status": "success", "data": {"resultType": "vector", "result": [{"metric": l, "value": [0, str(v)]} for l, v in rows]}})
        return httpx.Response(200, json={"status": "success", "data": {"resultType": "vector", "result": []}})
    return httpx.MockTransport(handle)


def checks(telemetry, minutes, good, until=NOW, key="web"):
    for i in range(minutes): telemetry.add_sli(key, slo.bucket_of(until - timedelta(minutes=i)), good, 1)


def test_budget_and_burn_from_readiness_checks(cluster, telemetry):
    checks(telemetry, 1440, 1, NOW - timedelta(hours=2)); checks(telemetry, 60, 0)
    result = evaluate(Slo(**READY), cluster.cfg, telemetry, NOW)
    assert result["state"] == "burning" and result["firing"]["severity"] == "critical" and result["firing"]["long"] == "1h"
    assert result["success"] == pytest.approx(96, abs=0.1) and result["budget_used"] == pytest.approx(400, abs=2) and result["full_outage_minutes"] == 432


def test_no_data_is_unknown_and_never_healthy(cluster, telemetry):
    result = evaluate(Slo(**READY), cluster.cfg, telemetry, NOW)
    assert result["state"] == "unknown" and result["success"] is None and result["firing"] is None


@pytest.mark.parametrize("ratios,expected", [
    ({"[1h]": 0.2, "[5m]": 0.2}, ("critical", "1h")),
    ({"[1h]": 0.2, "[5m]": 0.0}, None),                    # already recovered
    ({"[1h]": 0.0, "[5m]": 0.9}, None),                    # a short blip
    ({"[6h]": 0.07, "[30m]": 0.07, "[1h]": 0.07}, ("critical", "6h")),
    ({"[3d]": 0.012, "[6h]": 0.012, "[1h]": 0.012}, ("warning", "3d")),
])
def test_both_windows_must_burn(cluster, telemetry, ratios, expected):
    rows = {k: ratios.get(k, 0.0) for k in ("[1h]", "[5m]", "[6h]", "[30m]", "[3d]", "[30d]")}
    firing = evaluate(Slo(**QUERY), with_prometheus(cluster.cfg), telemetry, NOW, prometheus(rows))["firing"]
    assert (firing and (firing["severity"], firing["long"])) == expected


def test_exhausted_budget_without_fast_burn(cluster, telemetry):
    result = evaluate(Slo(**QUERY), with_prometheus(cluster.cfg), telemetry, NOW, prometheus({"[30d]": 0.02, "[": 0.0}))
    assert result["state"] == "exhausted" and result["budget_used"] == 200


@pytest.mark.parametrize("bad", [{"target": 100}, {"target": 10}, {"source": "prometheus"}, {"query": "x"}, {"kind": "Service"}, {"window_days": 3}, {"id": "A B"}, {"target": float("nan")}])
def test_invalid_slos(bad):
    with pytest.raises(ValueError): Slo(**{**READY, **bad})


def test_burning_opens_one_incident_that_closes_after_it_stops(cluster, telemetry, documents, incident_store):
    svc, registry = service(incident_store), registry_for(cluster.cfg)
    documents.put("slo", "web", {"spec": Slo(**READY).model_dump(), "status": None, "history": []})
    checks(telemetry, 60, 0)
    for minute in range(3): assert slo.run(documents, registry, telemetry, svc, NOW + timedelta(minutes=minute))["burning"] == 1
    row, = incident_store.list()
    assert row["signals"] == ["SLOBurn"] and row["diagnosis"]["findings"][0]["rule"] == "slo-burn" and row["severity"] == "critical"
    doc = documents.get("slo", "web")
    assert doc["status"]["state"] == "burning" and len(doc["history"]) == 1
    svc.collect(cluster, "shop", "t"); assert incident_store.get(row["id"])["observation"]["state"] in ("observed", "not_observed", "unknown")
    documents.put("slo", "web", {**doc, "spec": {**doc["spec"], "alerting": False}})
    assert slo.run(documents, registry, telemetry, svc, NOW + timedelta(minutes=5))["burning"] == 0


def test_prometheus_failure_is_reported_for_that_slo_only(cluster, telemetry, documents, incident_store):
    cfg = with_prometheus(cluster.cfg); checks(telemetry, 60, 1)
    for key, spec in (("q", {**QUERY, "id": "q"}), ("web", READY)): documents.put("slo", key, {"spec": Slo(**spec).model_dump(), "status": None, "history": []})
    result = slo.run(documents, registry_for(cfg), telemetry, service(incident_store), NOW, httpx.MockTransport(lambda r: httpx.Response(500)))
    assert result["failed"] == 1 and documents.get("slo", "q")["status"]["error"] == "prometheus_unavailable" and documents.get("slo", "web")["status"]["state"] == "healthy"


def test_readiness_counts_serving_replicas_and_skips_scaled_to_zero(cluster, telemetry):
    spec = Slo(**READY); cluster.deployments = [deployment(replicas=4, ready=3)]
    assert slo.record_readiness([spec], [snapshot(cluster, "shop", NOW)], telemetry, NOW) == 1
    assert tuple(telemetry.sli("web", NOW - timedelta(hours=1))[0])[1:] == (0.75, 1)
    cluster.deployments = [deployment(replicas=0, ready=0)]
    assert slo.record_readiness([spec], [snapshot(cluster, "shop", NOW)], telemetry, NOW) == 0


def test_proposals_from_metrics_and_readiness(cluster):
    label = {"exported_namespace": "shop", "exported_service": "checkout"}; calls = []
    found = propose(with_prometheus(cluster.cfg), ["shop"], [snapshot(cluster, "shop", NOW)], [], prometheus({
        'status=~"5.."': [(label, 3)], "nginx_ingress_controller_requests": [(label, 10000), ({**label, "exported_namespace": "other"}, 9999)]}, calls))
    metric, ready = found["items"]
    assert (metric["workload"], metric["target"], metric["basis"]["success_24h"]) == ("checkout", 99.9, 99.97) and "{window}" in metric["query"]
    assert ready["source"] == "readiness" and Slo(**{k: v for k, v in metric.items() if k != "basis"}) and Slo(**{k: v for k, v in ready.items() if k != "basis"})
    assert all('exported_namespace=~"shop"' in q for q in calls if "nginx" in q)
    assert propose(cluster.cfg, ["shop"], [snapshot(cluster, "shop", NOW)], [Slo(**READY)])["items"] == []


@pytest.mark.parametrize("success,target", [(100, 99.9), (99.96, 99.9), (99.9, 99.5), (99.0, 98.0), (70, 90)])
def test_suggested_target_leaves_room(success, target): assert suggest_target(success) == target


def test_prometheus_errors(cluster):
    cfg = with_prometheus(cluster.cfg)
    for status, code in ((400, "prometheus_query_rejected"), (503, "prometheus_unavailable")):
        with pytest.raises(ClusterError, match=code): prom.query(cfg, "x", httpx.MockTransport(lambda r: httpx.Response(status)))
    with pytest.raises(ClusterError, match="prometheus_not_configured"): prom.query(cluster.cfg, "x")
    assert prom.single(cfg, "x", prometheus({"x": float("nan")})) is None


# --- right-sizing ---

def hours(count, cpu=0.05, memory=100 * 2**20): return [{"samples": 60, "cpu_sum": 60 * cpu, "cpu_max": cpu, "memory_max": memory} for _ in range(count)]


@pytest.mark.parametrize("rows,current,verdict,reason", [
    (hours(5), {"requests": {"cpu": "2", "memory": "4Gi"}}, "collecting", "cpu_oversized"),
    (hours(48), {"requests": {"cpu": "2", "memory": "4Gi"}, "limits": {"memory": "4Gi"}}, "oversized", "memory_oversized"),
    (hours(48), {"requests": {"cpu": "60m", "memory": "128Mi"}, "limits": {"memory": "256Mi"}}, "fits", None),
    (hours(48), {"requests": {"cpu": "60m", "memory": "100Mi"}, "limits": {"memory": "105Mi"}}, "risk", "memory_near_limit"),
    (hours(48, cpu=1.0), {"requests": {"cpu": "100m", "memory": "128Mi"}, "limits": {"memory": "1Gi"}}, "risk", "cpu_above_request"),
    (hours(48), {}, "unset", "no_requests"),
])
def test_verdicts(rows, current, verdict, reason):
    result = recommend(rows, current)
    assert result["verdict"] == verdict and (reason is None or reason in result["reasons"])


def test_suggestion_covers_the_highest_memory_seen_and_one_cpu_burst_does_not_count():
    rows = hours(47) + [{"samples": 1, "cpu_sum": 3, "cpu_max": 3, "memory_max": 900 * 2**20}]
    result = recommend(rows, {"requests": {"cpu": "2", "memory": "4Gi"}})
    assert result["suggested"] == {"cpu": "60m", "memory": "1080Mi", "memory_limit": "1352Mi"}


def test_money_only_after_someone_enters_prices(cluster, telemetry):
    cluster.deployments = [deployment(replicas=3, resources={"requests": {"cpu": "1", "memory": "2Gi"}, "limits": {"memory": "2Gi"}})]
    for h in range(30): telemetry.add_usage(NOW - timedelta(hours=h), [{"cluster_id": "local", "namespace": "shop", "workload": "Deployment/web", "container": "web", "cpu": 0.1, "memory": 100 * 2**20}])
    found, scope = [snapshot(cluster, "shop", NOW)], {"local": {"shop"}}
    free = report(telemetry, found, scope, Prices(), NOW); priced = report(telemetry, found, scope, Prices(cpu_core_month=20, memory_gib_month=3), NOW)
    assert free["savings"]["monthly"] is None and free["savings"]["cpu_cores"] == pytest.approx(3 * 0.88)
    assert priced["savings"]["monthly"] == pytest.approx(3 * 0.88 * 20 + 3 * (2 - 120 / 1024) * 3, abs=0.05)
    assert report(telemetry, found, {"local": {"other"}}, Prices(), NOW)["items"] == []


# --- early warnings ---

CONFIG = foresight.ForesightSettings()


def scan(cluster, telemetry, found=None, transport=None, probe=None, config=CONFIG, **ends):
    def look(host):
        if host not in ends: raise OSError("unreachable")
        return NOW + timedelta(days=ends[host])
    return foresight.scan(cluster, found if found is not None else [snapshot(cluster, "shop", NOW)], telemetry, config, NOW, probe or look, transport)


def ingress(*hosts): return [{"metadata": {"name": "site"}, "spec": {"tls": [{"hosts": list(hosts)}], "rules": []}}]


def test_certificates(cluster, telemetry):
    cluster.extra["ingresses"] = ingress("a.example.com", "b.example.com", "c.example.com", "down.example.com", "*.example.com")
    config = foresight.ForesightSettings(hosts=["Extra.example.com"])
    result = scan(cluster, telemetry, config=config, **{"a.example.com": 3, "b.example.com": 15, "c.example.com": 80, "extra.example.com": -1})
    assert [(i["target"], i["level"], i["facts"]["days"]) for i in result["items"]] == [("extra.example.com", "high", -1), ("a.example.com", "high", 3), ("b.example.com", "medium", 15)]
    assert result["unreachable_hosts"] == ["down.example.com"]


def test_cert_manager_renewal_that_is_failing(cluster, telemetry):
    end = lambda days: (NOW + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cluster.extra["certificates"] = [{"metadata": {"name": n}, "spec": {"dnsNames": [n + ".internal.example"]}, "status": {"notAfter": end(d)}} for n, d in (("late", 5), ("fine", 60))]
    assert [(i["target"], i["level"]) for i in scan(cluster, telemetry)["items"]] == [("late", "high")]


def test_volumes_by_level_and_by_growth(cluster, telemetry):
    cluster.cfg = with_prometheus(cluster.cfg); claim = lambda n: {"namespace": "shop", "persistentvolumeclaim": n}
    result = scan(cluster, telemetry, transport=prometheus({"deriv(": [(claim("fast"), 3600 * 10), (claim("full"), 1e12)], "kubelet_volume_stats_used": [(claim("fast"), 0.5), (claim("full"), 0.95), (claim("ok"), 0.4)]}))
    found = {i["target"]: (i["level"], i["facts"]) for i in result["items"]}
    assert found == {"fast": ("high", {"used_percent": 50.0, "days_left": 0.4}), "full": ("high", {"used_percent": 95.0})} and result["coverage"]["volumes"] == "available"
    cluster.cfg = type(cluster.cfg)(**{**cluster.cfg.model_dump(), "prometheus_url": None})
    assert scan(cluster, telemetry)["coverage"]["volumes"] == "prometheus_not_configured"


@pytest.mark.parametrize("version,level", [("v1.27.3", "high"), ("v1.33.1+k3s1", "medium"), ("v1.36.0", None), ("v1.99.0", None), ("", None)])
def test_kubernetes_version(cluster, telemetry, version, level):
    cluster.gitversion = version
    assert [i["level"] for i in scan(cluster, telemetry)["items"]] == ([level] if level else [])


def test_deprecated_api_limits_and_maxed_autoscaler(cluster, telemetry):
    cluster.cfg = with_prometheus(cluster.cfg); cluster.deployments = [deployment(resources={"limits": {"memory": "100Mi"}})]
    cluster.extra["autoscalers"] = [{"metadata": {"name": "h"}, "spec": {"scaleTargetRef": {"kind": "Deployment", "name": "web"}, "minReplicas": 2, "maxReplicas": 6}, "status": {"currentReplicas": 6}}]
    telemetry.add_usage(NOW, [{"cluster_id": "local", "namespace": "shop", "workload": "Deployment/web", "container": "web", "cpu": 0.1, "memory": 95 * 2**20}])
    result = scan(cluster, telemetry, transport=prometheus({"apiserver_requested": [({"group": "flowcontrol.apiserver.k8s.io", "version": "v1beta3", "resource": "flowschemas", "removed_release": "1.32"}, 1)]}))
    assert {i["check"]: i["target"] for i in result["items"]} == {"deprecated_api": "flowcontrol.apiserver.k8s.io/v1beta3 flowschemas", "memory_limit": "Deployment/web", "autoscaler_maxed": "Deployment/web"}


def test_only_breaking_findings_open_incidents_and_repeats_join(cluster, telemetry, incident_store):
    cluster.extra["ingresses"] = ingress("a.example.com", "b.example.com"); cluster.gitversion = "v1.27.1"
    result = scan(cluster, telemetry, **{"a.example.com": 2, "b.example.com": 15}); svc = service(incident_store)
    for _ in range(3): assert foresight.open_incidents(result, svc, NOW) == 1
    row, = incident_store.list()
    assert (row["workload"], row["signals"], row["diagnosis"]["findings"][0]["rule"]) == ({"kind": "Certificate", "name": "a.example.com"}, ["EarlyWarning"], "early-warning")


@pytest.mark.parametrize("host", ["localhost", "10.0.0.1/x", "a b.com", "http://x.com", "-a.com", "x"])
def test_invalid_hosts(host):
    with pytest.raises(ValueError): foresight.ForesightSettings(hosts=[host])


def test_api(cluster, incident_store):
    client = api(cluster.cfg, incident_store); docs, tele, now = used("get_documents"), used("get_telemetry"), datetime.now(timezone.utc)
    refresh(cluster, "shop", docs, tele, now)
    proposal = client.get("/api/slos/proposals?cluster_id=local", headers=auth("operator")).json()["items"][0]
    assert client.get("/api/slos/proposals?cluster_id=local", headers=auth("viewer")).status_code == 403
    assert client.get("/api/slos/proposals?cluster_id=local", headers=auth("operator", "outsider")).status_code in (403, 404)
    body = {k: v for k, v in proposal.items() if k != "basis"}
    save = lambda role="operator", name="tester", **change: client.post("/api/slos", json={**body, **change}, headers=auth(role, name))
    assert save("viewer").status_code == 403 and save(name="outsider").status_code in (403, 404) and save(namespace="other").status_code == 403 and save(target=100).status_code == 422
    assert save(workload="khong-co-that", id="typo").json()["detail"]["code"] == "workload_not_in_namespace"  # it would count as a complete outage
    assert save().json()["status"]["state"] == "unknown"
    assert save(source="prometheus", query="x{window}").json()["detail"]["code"] == "prometheus_not_configured"
    assert len(client.get("/api/slos", headers=auth()).json()["items"]) == 1 and client.get("/api/slos", headers=auth(name="outsider")).json()["items"] == []
    remove = lambda name: client.post(f"/api/slos/{body['id']}/delete", headers=auth("operator", name)).status_code
    assert (remove("outsider"), remove("tester"), remove("tester")) == (404, 200, 404)
    docs.put("warnings", "local", scan(cluster, tele, **{}) | {"items": [foresight._item("certificate", "high", ("local", ns), ns) for ns in ("shop", "other", "")]})
    assert {i["namespace"] for i in client.get("/api/warnings", headers=auth()).json()["items"]} == {"", "shop"}
    assert client.get("/api/warnings", headers=auth(name="outsider")).json()["items"] == []
    assert client.post("/api/warnings/settings", json={"hosts": ["x.example.com"]}, headers=auth("operator")).status_code == 403
    assert client.post("/api/warnings/settings", json={"hosts": ["bad host"]}, headers=auth("admin")).status_code == 422
    assert client.post("/api/capacity/prices", json={"cpu_core_month": 20, "memory_gib_month": 3}, headers=auth("admin")).status_code == 200
    assert client.get("/api/capacity", headers=auth()).json()["prices"]["cpu_core_month"] == 20
    assert client.post("/api/capacity/prices", json={"cpu_core_month": -1}, headers=auth("admin")).status_code == 422


def test_a_deployment_whose_pods_are_refused_opens_an_incident(cluster, telemetry, incident_store):
    d = deployment(ready=0); d["status"]["conditions"] = [{"type": "ReplicaFailure", "status": "True", "reason": "FailedCreate", "message": 'pods "web-1" is forbidden: exceeded quota: team'}]
    cluster.deployments = [d]
    from app import inventory
    found = foresight.blocked_items([inventory.snapshot(cluster, "shop", NOW)])
    foresight.open_incidents({"items": found}, service(incident_store), NOW)
    row = incident_store.list()[0]
    first = row["diagnosis"]["findings"][0]
    assert (row["workload"], first["rule"]) == ({"kind": "Deployment", "name": "web"}, "pods-not-created") and "exceeded quota" in first["facts"]["event"]


def test_a_service_without_pods_is_a_warning(cluster, telemetry):
    def svc(name, selector): return {"metadata": {"name": name}, "spec": {"selector": selector, "ports": [{"port": 80}]}}
    leader = {"metadata": {"name": "db-0", "uid": "db-0", "labels": {"app": "db", "role": "leader"}}, "spec": {"containers": [{"name": "db"}]}, "status": {"phase": "Running"}}
    cluster.podlist = [leader]
    cluster.extra["services"] = [svc("web", {"app": "web"}), svc("typo", {"app": "wbe"}), svc("leader", {"role": "leader"}), svc("external", None)]
    assert [(i["check"], i["target"]) for i in scan(cluster, telemetry)["items"]] == [("service_empty", "typo")]
