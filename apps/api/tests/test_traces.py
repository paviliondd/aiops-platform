"""A failed request is followed to the service where it broke; the trace system is only read."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from app import traces
from app.config import settings
from app.incidents import MemoryIncidentStore

from .fakes import api, auth, cluster, problem

T = datetime(2026, 12, 28, 10, tzinfo=timezone.utc)
NS = int(T.timestamp() * 1e9)
ROW = {"id": "i", "cluster_id": "local", "namespace": "shop", "workload": {"kind": "Deployment", "name": "web"}, "first_seen": T.isoformat()}
TEMPO, JAEGER = {"id": "tempo", "type": "tempo", "url": "http://tempo.monitoring.svc:3200"}, {"id": "jaeger", "type": "jaeger", "url": "https://jaeger.example.com"}
PLACE = [{"cluster_id": "local", "namespace": "shop", "services": [{"name": "web-http", "targets": ["Deployment/web"]}, {"name": "other", "targets": ["Deployment/other"]}], "workloads": []}]


def span(key, parent, service, name, start=0, error=False, message=""):
    return {"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]}, "scopeSpans": [{"spans": [
        {"spanId": key, "parentSpanId": parent, "name": name, "startTimeUnixNano": str(NS + start), "endTimeUnixNano": str(NS + start + 2_000_000), "status": {"code": "STATUS_CODE_ERROR", "message": message} if error else {},
         "attributes": [{"key": "http.request.header.authorization", "value": {"stringValue": "Bearer hunter2-secret"}}]}]}]}


CHAIN = {"batches": [span("a", "", "web", "GET /pay", error=True), span("b", "a", "payment", "charge", 1, True), span("c", "b", "orders-db", "INSERT", 2, True, "connection refused password=hunter2-secret"), span("d", "a", "cache", "GET", 0)]}


def server(answers, asked=None):
    def handle(request):
        if asked is not None: asked.append(request)
        answer = next((a for path, a in answers.items() if request.url.path.startswith(path)), None)
        if isinstance(answer, int): return httpx.Response(answer)
        return httpx.Response(200, json=answer) if answer is not None else httpx.Response(404)
    return httpx.MockTransport(handle)


def look(source, answers, asked=None, env=None): return traces.around(ROW, traces.load_sources(json.dumps([source])), PLACE, T + timedelta(minutes=5), env or {}, server(answers, asked))


@pytest.mark.parametrize("change", [{"url": "http://tempo.example.com"}, {"url": "https://user:pass@x.example.com"}, {"type": "zipkin"}, {"link": "javascript:alert({id})"}, {"link": "https://x.example.com/"}, {"token": "x"}])
def test_a_wrong_source_is_refused(change):
    with pytest.raises(ValueError): traces.load_sources(json.dumps([TEMPO | change]))


def test_the_service_at_the_bottom_of_the_errors_is_named():
    asked = []
    found = look(TEMPO | {"link": "https://grafana.example.com/t/{id}"}, {"/api/search": {"traces": [{"traceID": "abcdef0123456789"}, {"traceID": "../../admin"}]}, "/api/traces/abcdef0123456789": CHAIN}, asked)
    assert found["state"] == "ready" and found["broke_in"] == [{"service": "orders-db", "operation": "INSERT", "count": 1}]
    item = found["items"][0]
    assert item["path"] == ["web", "payment", "orders-db"] and item["entry"] == "GET /pay" and item["link"] == "https://grafana.example.com/t/abcdef0123456789"
    assert "hunter2" not in json.dumps(found) and len(asked) == 2 and {r.method for r in asked} == {"GET"}
    query = asked[0].url.params["q"]
    assert '"web"' in query and '"web-http"' in query and "other" not in query


def test_jaeger_is_read_the_same_way():
    trace = {"traceID": "t1", "processes": {"p1": {"serviceName": "web"}, "p2": {"serviceName": "payment"}}, "spans": [
        {"spanID": "a", "processID": "p1", "operationName": "GET /pay", "startTime": NS // 1000, "duration": 5000, "tags": [{"key": "error", "value": True}]},
        {"spanID": "b", "processID": "p2", "operationName": "charge", "startTime": NS // 1000 + 1, "duration": 10, "references": [{"refType": "CHILD_OF", "spanID": "a"}], "tags": [{"key": "otel.status_code", "value": "ERROR"}]}]}
    assert look(JAEGER, {"/api/traces": {"data": [trace]}})["broke_in"] == [{"service": "payment", "operation": "charge", "count": 1}]


@pytest.mark.parametrize("answer,code", [(401, "trace_access_denied"), (500, "trace_request_failed"), ([], "trace_request_failed")])
def test_a_failure_is_told_and_is_not_an_empty_list_of_problems(answer, code):
    assert look(TEMPO, {"/api/search": answer}) == {"state": code, "items": [], "broke_in": []}


def test_no_source_a_missing_key_and_a_cluster_without_traces():
    assert traces.around(ROW, [], PLACE)["state"] == "not_configured"
    assert look(TEMPO | {"clusters": ["other"]}, {})["state"] == "not_configured"
    assert look(TEMPO | {"token_env": "TEMPO_TOKEN"}, {})["state"] == "trace_credential_missing"
    asked = []; look(TEMPO | {"token_env": "TEMPO_TOKEN"}, {"/api/search": {}}, asked, {"TEMPO_TOKEN": "key"})
    assert asked[0].headers["authorization"] == "Bearer key"


def test_a_loop_of_spans_ends_and_a_trace_without_errors_is_left_out():
    loop = {"batches": [span("a", "b", "web", "x", error=True), span("b", "a", "pay", "y", error=True)]}
    answers = {"/api/search": {"traces": [{"traceID": "aaaaaaaaaaaaaaaa"}, {"traceID": "bbbbbbbbbbbbbbbb"}]}, "/api/traces/aaaaaaaaaaaaaaaa": loop, "/api/traces/bbbbbbbbbbbbbbbb": {"batches": [span("a", "", "web", "x")]}}
    assert len(look(TEMPO, answers)["items"]) == 1


def test_the_analysis_is_told_where_requests_broke():
    from app.incidents import RCAGraphAgent
    found = look(TEMPO, {"/api/search": {"traces": [{"traceID": "abcdef0123456789"}]}, "/api/traces/abcdef0123456789": CHAIN})
    told = traces.for_model(found)
    assert told[0]["broke_in"] == "orders-db" and "hunter2" not in json.dumps(told) and set(told[0]) == {"broke_in", "operation", "message", "path"}
    assert RCAGraphAgent(None, failed_requests=told).failed_requests == told


def test_the_endpoint_follows_the_access_to_the_incident(cluster, monkeypatch):
    monkeypatch.setattr(settings, "trace_sources", "[]")
    store = MemoryIncidentStore(); key = store.observe(problem())["id"] if hasattr(store, "observe") else None
    client = api(cluster.cfg, store)
    assert client.get("/api/incidents/00000000-0000-0000-0000-000000000000/traces").status_code == 401
    if key: assert client.get(f"/api/incidents/{key}/traces", headers=auth()).json()["state"] == "not_configured"
