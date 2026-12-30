import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import clusters, db, deps, main, posture, watcher
from app.approvals import ApprovalService, InMemoryApprovalStore
from app.audit import AuditService, InMemoryAuditStore
from app.clusters import ClusterConfig, ClusterError, KubeReader, NamespaceDirectory, Registry
from app.collector_status import MemoryStatusStore, PostgresStatusStore, view
from app.incidents import IncidentService, MemoryIncidentStore
from app.logscan import LogScanner, MemoryLogStore
from app.policy import Decision
from app.execution import ExecutionService, MemoryExecutionStore
from app.routes_execution import get_execution_service
from app.routes_clusters import get_incident_store, get_registry

from .conftest import TEST_DB_URL
from .helpers import bearer, make_token
from .test_clusters import config, incident_store
from .test_lifecycle import pod, reader_with


def wildcard(tmp_path, **extra):
    return ClusterConfig(**{**config(tmp_path).model_dump(), "namespaces": ("*",), "subjects": ("*",), **extra})


def namespaces(*names):
    return httpx.MockTransport(lambda q: httpx.Response(200, json={"items": [{"metadata": {"name": n}, "status": {"phase": "Active"}} for n in names]}))


def test_discovery_skips_system_and_excluded_namespaces(tmp_path):
    cfg = wildcard(tmp_path, exclude_namespaces=("private",))
    r = KubeReader(cfg, namespaces("shop", "kube-system", "private", "api"))
    assert r.list_namespaces() == ("api", "shop")
    for blocked in ("kube-system", "kube-public", "private", "*", "Bad_Name"):
        with pytest.raises(ClusterError): r.namespace(blocked)


@pytest.mark.parametrize("names", [["*", "shop"], ["kube-system"], [""]])
def test_invalid_namespace_configuration(tmp_path, names):
    with pytest.raises(ValueError): ClusterConfig(**{**config(tmp_path).model_dump(), "namespaces": tuple(names)})


def test_unreachable_cluster_keeps_last_known_names_and_retries_soon(tmp_path):
    cfg, clock, up = wildcard(tmp_path), [0.0], [True]
    class R:
        def __init__(self, _): pass
        def list_namespaces(self):
            if not up[0]: raise ClusterError("kubernetes_unavailable", 502)
            return ("shop",)
    directory = NamespaceDirectory(R, lambda: clock[0])
    assert directory.lookup(cfg) == (("shop",), True)
    up[0], clock[0] = False, 61
    assert directory.lookup(cfg) == (("shop",), False)
    up[0], clock[0] = True, 72
    assert directory.lookup(cfg) == (("shop",), True)


def test_wildcard_subject_gives_every_signed_in_account_read_scope(tmp_path):
    from types import SimpleNamespace
    user = SimpleNamespace(role="viewer", sub="anyone")
    assert wildcard(tmp_path).visible_to(user) and not config(tmp_path).visible_to(user)


@pytest.fixture
def status_store(backend):
    return MemoryStatusStore() if backend == "memory" else PostgresStatusStore(TEST_DB_URL)


def test_heartbeat_states(status_store):
    now = datetime.now(timezone.utc)
    status_store.beat("collector", {"n": 1}, now - timedelta(seconds=10)); status_store.beat("log-scanner", {}, now - timedelta(hours=1))
    status_store.beat("collector", {"n": 2}, now)
    rows = view(status_store.all(), now)
    assert rows["collector"]["state"] == "up" and rows["collector"]["n"] == 2 and rows["log-scanner"]["state"] == "down"


def test_overview_and_metrics_report_measurements(tmp_path):
    store, audit = MemoryIncidentStore(), AuditService(InMemoryAuditStore())
    IncidentService(store, audit).collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")
    approvals = ApprovalService(InMemoryApprovalStore(), audit, lambda _: Decision(True, []))
    status = MemoryStatusStore(); status.beat("collector", {})
    over = main.app.dependency_overrides
    over[get_registry] = lambda: Registry(json.dumps([config(tmp_path).model_dump(mode="json")]))
    over[get_incident_store] = lambda: store; over[deps.get_approval_service] = lambda: approvals; over[deps.get_status_store] = lambda: status
    from .test_logscan import unavailable
    over[deps.get_llm_gateway] = unavailable
    over[get_execution_service] = lambda: ExecutionService(approvals, over[get_registry](), MemoryExecutionStore(), audit)
    client = TestClient(main.app)
    body = client.get("/api/overview", headers=bearer(make_token(["viewer"]))).json()
    assert body["incidents"]["critical"] == 1 and body["incidents"]["items"][0]["title"]["vi"] and body["approvals_pending"] is None
    assert body["workers"] == {"collector": "up", "log-scanner": "unknown", "auto-analyst": "unknown", "backup": "off"} and body["llm_configured"] is False
    assert body["services"]["degraded"] == 1 and body["oncall"] == [] and body["slos_at_risk"] == [] and body["warnings"] == {"high": 0, "medium": 0}
    assert client.get("/api/overview", headers=bearer(make_token(["viewer"], username="outsider"))).json()["incidents"]["active"] == 0
    metrics = client.get("/metrics").text
    assert 'aiops_incidents_active{severity="critical",status="open"} 1' in metrics and 'worker="collector"' in metrics
    assert "shop" not in metrics and "web" not in metrics


def test_posture_flags_risks_and_accepts_a_hardened_workload():
    risky = {"metadata": {"name": "a"}, "spec": {"replicas": 1, "template": {"spec": {"hostNetwork": True, "containers": [
        {"name": "c", "image": "nginx", "ports": [{"containerPort": 80}], "securityContext": {"privileged": True}}]}}}}
    checks = {f["check"] for f in posture.inspect("Deployment", risky)}
    assert checks == {"host_access", "single_replica", "privileged", "run_as_root", "no_memory_limit", "no_requests", "no_readiness", "no_liveness", "mutable_tag"}
    probe = {"httpGet": {"path": "/", "port": 80}}
    good = {"metadata": {"name": "b"}, "spec": {"replicas": 2, "template": {"spec": {"securityContext": {"runAsNonRoot": True}, "containers": [
        {"name": "c", "image": "registry:5000/web@sha256:" + "a" * 64, "ports": [{}], "readinessProbe": probe, "livenessProbe": probe,
         "resources": {"limits": {"memory": "1Gi"}, "requests": {"cpu": "1", "memory": "1Gi"}}}]}}}}
    assert posture.inspect("Deployment", good) == []
    assert posture._mutable("registry:5000/web") and not posture._mutable("registry:5000/web:1.2")


def test_posture_reports_missing_permission_instead_of_a_clean_result(tmp_path):
    r = KubeReader(config(tmp_path), httpx.MockTransport(lambda q: httpx.Response(403)))
    result = posture.scan(r, "shop")
    assert result["coverage"]["Deployment"] == "kubernetes_request_denied" and result["workloads"] == 0


def test_collector_audits_failure_once_and_recovery_once(tmp_path):
    audit, fail = AuditService(InMemoryAuditStore()), [True]
    class R:
        def __init__(self, cfg): self.cfg = cfg
        def pods(self, ns):
            if fail[0]: raise ClusterError("kubernetes_unavailable", 502)
            return []
        def namespace(self, ns): pass
    reg, failures = Registry(json.dumps([config(tmp_path).model_dump(mode="json")])), watcher.FailureLog(audit)
    svc = IncidentService(MemoryIncidentStore(), audit)
    for _ in range(3): status = watcher.scan_pods(svc, reg, failures, R)
    assert status == {"local": {"namespaces": 1, "failed": 1}}
    fail[0] = False
    for _ in range(3): watcher.scan_pods(svc, reg, failures, R)
    assert [e.action for e in reversed(audit.list())] in (["collector.failed", "collector.recovered"], ["collector.recovered", "collector.failed"])


def test_incidents_of_a_deleted_namespace_recover_but_not_while_the_cluster_is_silent(tmp_path, monkeypatch):
    from .fakes import problem
    cfg = config(tmp_path).model_copy(update={"namespaces": ("*",)})
    svc, registry = IncidentService(MemoryIncidentStore(), AuditService(InMemoryAuditStore())), Registry(json.dumps([cfg.model_dump(mode="json")]))
    svc.store.record(problem(namespace="gone"))
    seen = {"names": ("shop",), "reachable": False}
    monkeypatch.setattr(watcher.namespace_directory, "lookup", lambda c: (seen["names"], seen["reachable"]))
    class R:
        def __init__(self, cfg): self.cfg = cfg
        def pods(self, ns): return []
    def state(): watcher.scan_pods(svc, registry, watcher.FailureLog(svc.audit), R); return svc.store.list()[0]["observation"]["state"]
    assert state() == "observed"
    seen["reachable"] = True
    assert state() == "not_observed"


def test_log_scan_totals_and_failed_namespace(tmp_path):
    class R:
        def __init__(self, cfg): self.cfg = cfg
        def pods(self, ns): raise ClusterError("kubernetes_unavailable", 502)
    reg = Registry(json.dumps([config(tmp_path).model_dump(mode="json")]))
    totals = watcher.scan_logs(None, LogScanner(MemoryLogStore()), reg, 5, R)
    assert totals["failed_namespaces"] == 1 and totals["errors"] == 0


def test_migrations_apply_once_and_upgrade_an_existing_database(pg_only):
    with db.connect(TEST_DB_URL) as c:
        assert [r["version"] for r in c.execute("SELECT version FROM schema_migrations ORDER BY version")] == [m[0] for m in db.MIGRATIONS]
        assert db.migrate(c) == []
        c.execute("DROP INDEX incidents_watched_idx, incidents_active_idx")
        c.execute("DROP TABLE schema_migrations, documents, pod_usage, resource_usage, cluster_changes, usage_samples, sli_samples, incident_analyses, incident_evidence, error_pattern_buckets, error_patterns, log_cursors, local_users, collector_status")
    db.reset_initialized_cache(); db.ensure_schema(TEST_DB_URL)
    with db.connect(TEST_DB_URL) as c:
        assert c.execute("SELECT count(*) AS n FROM incident_analyses").fetchone()["n"] == 0


def test_migration_versions_are_ordered_and_unique():
    versions = [m[0] for m in db.MIGRATIONS]
    assert versions == list(range(1, len(versions) + 1))


def alert(status="firing", **labels):
    return {"status": status, "labels": {"alertname": "HighErrorRate", "namespace": "shop", "deployment": "web", "severity": "critical", **labels},
            "annotations": {"summary": "5xx above 5%"}, "startsAt": "2026-12-01T00:00:00Z", "generatorURL": "http://x", "fingerprint": "abc"}


def test_alertmanager_native_payload_groups_with_the_workload(incident_store, tmp_path, monkeypatch):
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", "alert-secret-123456")
    main.app.dependency_overrides[get_registry] = lambda: Registry(json.dumps([config(tmp_path).model_dump(mode="json")]))
    main.app.dependency_overrides[get_incident_store] = lambda: incident_store
    client, headers = TestClient(main.app), {"Authorization": "Bearer alert-secret-123456"}
    def send(*alerts): return client.post("/api/integrations/alertmanager/webhook", headers=headers, json={"version": "4", "groupKey": "g", "alerts": list(alerts)}).json()
    first = send(alert(), alert(namespace="other"), {"status": "firing", "labels": {"alertname": "X", "namespace": "shop"}})
    assert len(first["created"]) == 1 and first["ignored"] == 2
    row = incident_store.get(first["created"][0])
    assert row["signals"] == ["PrometheusAlert"] and row["severity"] == "critical" and row["evidence"]["alert"]["summary"] == "5xx above 5%"
    # The collector sees the same Deployment crash: still one incident, and healthy pods do not hide a firing alert.
    svc = IncidentService(incident_store, AuditService(InMemoryAuditStore()))
    svc.collect(reader_with(tmp_path, pod("web-1", "u1", healthy=True)), "shop", "op")
    assert incident_store.get(row["id"])["observation"]["state"] == "observed"
    svc.collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")
    assert len(incident_store.list()) == 1 and "CrashLoopBackOff" in incident_store.get(row["id"])["signals"]
    assert incident_store.get(row["id"])["evidence"]["alert"]["summary"] == "5xx above 5%"  # the scan keeps the alert
    assert send(alert("resolved"))["resolved"] == [row["id"]]
    assert incident_store.get(row["id"])["observation"]["state"] == "not_observed"


def test_alert_on_an_open_incident_keeps_the_cluster_evidence(incident_store, tmp_path, monkeypatch):
    monkeypatch.setenv("ALERTMANAGER_WEBHOOK_SECRET", "alert-secret-123456")
    main.app.dependency_overrides[get_registry] = lambda: Registry(json.dumps([config(tmp_path).model_dump(mode="json")]))
    main.app.dependency_overrides[get_incident_store] = lambda: incident_store
    IncidentService(incident_store, AuditService(InMemoryAuditStore())).collect(reader_with(tmp_path, pod("web-1", "u1")), "shop", "op")
    before = incident_store.list()[0]
    body = {"version": "4", "groupKey": "g", "alerts": [alert()]}
    TestClient(main.app).post("/api/integrations/alertmanager/webhook", headers={"Authorization": "Bearer alert-secret-123456"}, json=body)
    row = incident_store.get(before["id"])
    assert row["signals"] == ["CrashLoopBackOff", "PrometheusAlert"] and row["severity"] == "critical"
    assert row["evidence"]["pod"] == before["evidence"]["pod"] and row["evidence"]["logs"] == before["evidence"]["logs"]
    assert row["evidence"]["alert"]["summary"] == "5xx above 5%" and row["evidence_hash"] != before["evidence_hash"] and row["pod"] == before["pod"]
    assert {f["rule"] for f in before["diagnosis"]["findings"]} <= {f["rule"] for f in row["diagnosis"]["findings"]}
    assert len(incident_store.evidence_history(row["id"])) == 2


def test_resource_usage_is_read_per_container_and_names_are_validated(tmp_path):
    from app.watchdog import resource_metrics
    cfg = config(tmp_path).model_copy(update={"prometheus_url": "http://prometheus.monitoring.svc:9090"})
    queries = []
    def handle(q):
        queries.append(q.url.params["query"])
        return httpx.Response(200, json={"data": {"result": [{"metric": {"container": "web"}, "value": [0, "NaN" if "throttled" in queries[-1] else "5"]}]}})
    usage = resource_metrics(cfg, "shop", "web-1", httpx.MockTransport(handle))
    assert usage == {"web": {"memory_max_bytes_1h": 5.0, "memory_limit_bytes": 5.0, "cpu_cores_avg_10m": 5.0}}
    before = len(queries)
    assert resource_metrics(cfg, "shop", 'x"} or vector(1)', httpx.MockTransport(handle)) == {} and len(queries) == before


@pytest.mark.parametrize("url,valid", [("http://prom.monitoring.svc:9090", True), ("http://prom.monitoring.svc.cluster.local", True),
                                       ("http://prom.example.com", False), ("http://user:pw@prom.monitoring.svc", False), ("https://prom.example.com", True)])
def test_plain_http_prometheus_only_inside_the_cluster(tmp_path, url, valid):
    data = {**config(tmp_path).model_dump(), "prometheus_url": url}
    if valid: ClusterConfig(**data)
    else:
        with pytest.raises(ValueError): ClusterConfig(**data)


def test_counts_do_not_stop_at_a_page(backend):
    from app.approvals import PostgresApprovalStore
    from app.incidents import PostgresIncidentStore
    from .fakes import problem
    from .test_approvals import RESTART
    store = MemoryIncidentStore() if backend == "memory" else PostgresIncidentStore(TEST_DB_URL)
    now = datetime.now(timezone.utc)
    for i in range(150): store.record({**problem(f"done-{i}"), "status": "resolved", "resolved_at": now.isoformat()})
    store.record({**problem("old"), "status": "resolved", "resolved_at": (now - timedelta(days=2)).isoformat()})
    store.record({**problem("hidden", namespace="secret"), "status": "resolved", "resolved_at": now.isoformat()})
    store.record(problem("open")); store.record(problem("mild", severity="warning"))
    since = now - timedelta(hours=24)
    assert store.resolved_count({"local": {"shop"}}, since) == 150 and store.resolved_count({}, since) == 0
    assert store.active_counts() == {("critical", "open"): 1, ("warning", "open"): 1}

    clock = [now]
    approvals = ApprovalService(InMemoryApprovalStore() if backend == "memory" else PostgresApprovalStore(TEST_DB_URL), AuditService(InMemoryAuditStore()),
                                lambda *_: Decision(True, []), clock=lambda: clock[0])
    def ask(): return approvals.create(requested_by="operator1", role="operator", environment="staging", actions=[RESTART])
    ask(); clock[0] = now + timedelta(minutes=5)
    for _ in range(205): approvals.reject(ask().id, user="approver1", role="approver", reason="no")
    counts = approvals.counts()
    assert counts["pending"] == 1 and sum(counts.values()) == 206
    clock[0] = now + timedelta(minutes=11)
    assert approvals.counts().get("pending", 0) == 0 and approvals.counts()["expired"] == 1


def test_a_hanging_namespace_does_not_hold_up_the_others(tmp_path):
    import threading
    names, done, release = tuple(f"ns-{i:02}" for i in range(40)), [], threading.Event()
    reg = Registry(json.dumps([config(tmp_path).model_copy(update={"namespaces": names}).model_dump(mode="json")]))
    class R:
        def __init__(self, cfg): self.cfg = cfg
        def pods(self, ns):
            if ns != "ns-00": done.append(ns); len(done) == 39 and release.set(); return []
            if not release.wait(20): raise AssertionError("the others waited for this one")
            raise ClusterError("kubernetes_unavailable", 502)
        def namespace(self, ns): pass
    audit = AuditService(InMemoryAuditStore())
    status = watcher.scan_pods(IncidentService(MemoryIncidentStore(), audit), reg, watcher.FailureLog(audit), R)
    assert status == {"local": {"namespaces": 40, "failed": 1}} and [e.details for e in audit.list()] and len(done) == 39
    done.clear(); release.clear()
    assert watcher.scan_logs(None, LogScanner(MemoryLogStore()), reg, 5, R)["failed_namespaces"] == 1
