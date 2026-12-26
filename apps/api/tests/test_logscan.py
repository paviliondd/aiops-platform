import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import deps, logscan, main
from app.audit import AuditService, InMemoryAuditStore
from app.clusters import ClusterError, KubeReader, Registry
from app.incidents import IncidentService
from app.logscan import LogScanner, MemoryLogStore, PostgresLogStore, extract, severity, template
from app.routes_clusters import get_incident_store, get_registry

from .conftest import TEST_DB_URL
from .helpers import bearer, make_token
from .test_clusters import config, incident_store
from .test_lifecycle import pod

NOW = datetime(2026, 12, 1, 8, 0, 30, tzinfo=timezone.utc)


@pytest.fixture
def log_store(backend):
    return MemoryLogStore() if backend == "memory" else PostgresLogStore(TEST_DB_URL)


def line(seconds, text):
    return (NOW + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000000001Z") + " " + text


class Reader:
    def __init__(self, cfg, logs, pods=None):
        self.cfg, self.text, self.rows, self.since = cfg, logs, pods or [pod("web-1", "u1", healthy=True)], []

    def namespace(self, ns): assert self.cfg.allows(ns)
    def workload(self, ns, kind, name): raise ClusterError("kubernetes_unavailable", 502)
    def pods(self, ns): return self.rows
    def pod(self, ns, name): return self.rows[0]
    def events(self, ns, uid): return []
    def logs(self, *a): return ""
    def replicasets(self, ns): return []

    def logs_since(self, ns, name, container, since):
        self.since.append(since)
        return self.text


@pytest.mark.parametrize("text,expected", [
    ("ERROR could not connect", "error"), ("2026/12/01 [error] 7#7: upstream timed out", None if not severity("[error]") else "error"),
    ('{"level":"error","msg":"boom"}', "error"), ("level=fatal msg=stop", "fatal"), ("panic: runtime error", "fatal"),
    ("java.lang.NullPointerException: x", "error"), ("ValueError: bad", "error"), ('10.0.0.1 "GET / HTTP/1.1" 503 312 "-"', "error"),
    ("INFO processed 10 rows, 0 errors", None), ('{"level":"info","error":null}', None), ("level=info msg=error budget ok", None),
    ('10.0.0.1 "GET /error HTTP/1.1" 200 12 "-"', None), ("INFO started", None),
])
def test_severity(text, expected):
    assert severity(text) == expected


def test_repeats_collapse_into_one_template():
    a = template("ERROR order 4f1c2d3e-1111-2222-3333-444455556666 failed after 1532 ms at 10.2.3.4:5432")
    b = template("ERROR order 00000000-aaaa-bbbb-cccc-444455556666 failed after 7 ms at 10.2.9.9:5432")
    assert a == b == "ERROR order <uuid> failed after <n> ms at <ip>"
    assert template("ERROR user not found") != template("ERROR order not found")


def test_stack_trace_is_one_entry_named_by_its_exception():
    raw = "\n".join([line(0, "Traceback (most recent call last):"), line(0, '  File "/app/main.py", line 4'), line(0, "KeyError: 'DATABASE_URL'"),
                     line(1, "INFO restarting"), line(2, "ERROR other")])
    entries = list(extract(raw))
    assert [e[2] for e in entries] == ["KeyError: 'DATABASE_URL'", "ERROR other"]
    assert "main.py" in entries[0][3]


def test_counts_are_exact_across_scans_and_restart(log_store, tmp_path):
    cfg = config(tmp_path)
    first = "\n".join(line(i, f"ERROR payment {i} declined") for i in range(3))
    r = Reader(cfg, first)
    assert LogScanner(log_store, now=lambda: NOW).scan(r, "shop") == {"containers": 1, "errors": 3, "new_patterns": 1, "unreadable": 0, "skipped": 0}
    # Kubernetes returns whole seconds, so old lines come back. A new scanner stands for a restarted collector.
    r.text = first + "\n" + line(9, "ERROR payment 9 declined")
    assert LogScanner(log_store, now=lambda: NOW).scan(r, "shop")["errors"] == 1
    rows, total = log_store.search({"local": {"shop"}})
    assert total == 1 and rows[0]["total"] == 4 and rows[0]["workload"] == "Deployment/web"
    assert sum(n for _, n in log_store.series([rows[0]["id"]], NOW - timedelta(hours=1))[rows[0]["id"]]) == 4


def test_secrets_never_reach_storage(log_store, tmp_path):
    raw = line(0, "ERROR login failed password=hunter2-top-secret for postgres://app:s3cretpw@db/shop")
    LogScanner(log_store, now=lambda: NOW).scan(Reader(config(tmp_path), raw), "shop")
    stored = json.dumps(log_store.search({"local": {"shop"}})[0], default=str)
    assert "hunter2" not in stored and "s3cretpw" not in stored and "ERROR login failed" in stored


def test_search_is_limited_to_visible_namespaces(log_store, tmp_path):
    LogScanner(log_store, now=lambda: NOW).scan(Reader(config(tmp_path), line(0, "ERROR x")), "shop")
    assert log_store.search({"local": {"other"}}) == ([], 0) and log_store.search({}) == ([], 0)
    assert log_store.search({"local": {"shop"}}, q="' OR 1=1 --")[1] == 0


def test_unreadable_container_does_not_stop_the_scan(log_store, tmp_path):
    r = Reader(config(tmp_path), "", [pod("web-1", "u1", healthy=True), pod("web-2", "u2", healthy=True)])
    r.logs_since = lambda ns, name, *a: (_ for _ in ()).throw(ClusterError("kubernetes_unavailable", 502)) if name == "web-1" else line(0, "ERROR x")
    stats = LogScanner(log_store, now=lambda: NOW).scan(r, "shop")
    assert stats["unreadable"] == 1 and stats["errors"] == 1


def test_prune_removes_only_expired_patterns(log_store, tmp_path):
    LogScanner(log_store, now=lambda: NOW).scan(Reader(config(tmp_path), line(0, "ERROR old")), "shop")
    assert log_store.prune(NOW - timedelta(days=1)) == 0
    assert log_store.prune(NOW + timedelta(days=1)) == 1 and log_store.search({"local": {"shop"}})[1] == 0


def test_spike_opens_one_incident_with_samples_and_mute_silences_it(log_store, incident_store, tmp_path):
    cfg, now = config(tmp_path), datetime.now(timezone.utc)
    raw = "\n".join((now + timedelta(milliseconds=i)).isoformat().replace("+00:00", "Z") + f" ERROR dial tcp 10.0.0.{i}:5432: connection refused" for i in range(25))
    r, scanner = Reader(cfg, raw), LogScanner(log_store)
    scanner.scan(r, "shop")
    spikes = scanner.spikes(20)
    assert list(spikes) == [("local", "shop", "Deployment/web")] and scanner.spikes(100) == {}
    svc = IncidentService(incident_store, AuditService(InMemoryAuditStore()))
    for _ in range(2):
        row = svc.log_spike(r, "shop", "Deployment/web", spikes["local", "shop", "Deployment/web"])
    assert len(incident_store.list()) == 1 and row["signals"] == ["LogErrorSpike"]
    assert row["evidence"]["error_patterns"][0]["recent_count"] == 25
    assert row["diagnosis"]["findings"][0]["rule"] == "connection"
    # Pods look healthy, but the incident stays active while errors keep coming.
    svc.collect(r, "shop", "op")
    assert incident_store.get(row["id"])["observation"]["state"] == "observed"
    log_store.set_muted(log_store.search({"local": {"shop"}})[0][0]["id"], True)
    assert scanner.spikes(20) == {}


def test_logs_since_request_is_bounded_and_namespace_checked(tmp_path):
    calls = []
    r = KubeReader(config(tmp_path), httpx.MockTransport(lambda q: calls.append(q) or httpx.Response(200, text="x")))
    r.logs_since("shop", "web-1", "web", NOW)
    assert calls[0].url.params["limitBytes"] == "400000" and calls[0].url.params["sinceTime"] == "2026-12-01T08:00:30Z"
    with pytest.raises(ClusterError):
        r.logs_since("other", "web-1", "web", NOW)


def test_error_log_routes(log_store, tmp_path):
    cfg, now = config(tmp_path), datetime.now(timezone.utc)
    LogScanner(log_store).scan(Reader(cfg, now.isoformat().replace("+00:00", "Z") + " ERROR write /data: no space left on device"), "shop")
    main.app.dependency_overrides[get_registry] = lambda: Registry(json.dumps([cfg.model_dump(mode="json")]))
    main.app.dependency_overrides[deps.get_log_store] = lambda: log_store
    main.app.dependency_overrides[deps.get_llm_gateway] = lambda: unavailable()
    client = TestClient(main.app)
    viewer, operator = bearer(make_token(["viewer"])), bearer(make_token(["operator"]))
    outsider = bearer(make_token(["operator"], username="outsider"))
    assert client.get("/api/error-logs").status_code == 401
    item = client.get("/api/error-logs", headers=viewer).json()["items"][0]
    url = "/api/error-logs/" + item["id"]
    assert client.get("/api/error-logs", headers=outsider).json()["total"] == 0
    assert client.get(url, headers=outsider).status_code == 404 and client.post(url + "/mute", headers=outsider, json={"muted": True}).status_code == 404
    assert client.post(url + "/mute", headers=viewer, json={"muted": True}).status_code == 403
    # Without an AI provider the built-in rules still answer.
    result = client.post(url + "/analyze", headers=operator, json={"language": "en"}).json()
    assert result["diagnosis"]["findings"][0]["rule"] == "disk-full" and result["error"] == "not_configured"
    assert client.get(url, headers=viewer).json()["analysis"]["diagnosis"]["findings"]
    assert client.post(url + "/mute", headers=operator, json={"muted": True}).json()["muted"] is True
    assert client.get("/api/error-logs", headers=viewer).json()["total"] == 0


def unavailable():
    from app.llm import InMemoryUsageStore, LLMGateway
    return LLMGateway([], InMemoryUsageStore())
