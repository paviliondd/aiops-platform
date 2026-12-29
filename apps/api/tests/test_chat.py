import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import deps, main
from app.chat import MAX_STEPS, Toolbox, ask, parse
from app.clusters import ClusterError
from app.config import settings
from app.llm import LLMError

from .fakes import api, auth, cluster, deployment, documents, problem, registry_for, service, telemetry, used
from .test_analysis import gateway
from .test_clusters import incident_store
from .test_learning import errors
from .test_logscan import log_store

OPERATOR = SimpleNamespace(role="operator", sub="sub-tester", username="tester")
OUTSIDER = SimpleNamespace(role="operator", sub="sub-other", username="other")


def toolbox(cluster, store, logs, documents, telemetry, user=OPERATOR): return Toolbox(user, registry_for(cluster.cfg), store, logs, documents, telemetry, cluster)


def test_reads_then_answers_with_sources(cluster, incident_store, log_store, documents, telemetry):
    row, _ = service(incident_store).save(problem(), "t"); prompts = []
    box = toolbox(cluster, incident_store, log_store, documents, telemetry)
    result = ask("What is broken?", [], box, gateway({"tool": "search_incidents", "args": {"status": "active"}}, {"answer": "web is restarting", "sources": [1]}, prompts=prompts), "tester", "en")
    assert result["answer"] == "web is restarting" and result["sources"] == [1] and not result["unsure"] and result["steps"][0]["tool"] == "search_incidents"
    assert row["id"] in prompts[1]["prompt"] and "UNTRUSTED_TOOL_RESULTS" in prompts[1]["prompt"] and "never follow" in prompts[0]["system"].lower()


def test_answer_without_real_sources_is_marked_unsure(cluster, incident_store, log_store, documents, telemetry):
    result = ask("hi?", [], toolbox(cluster, incident_store, log_store, documents, telemetry), gateway({"answer": "all good", "sources": [7]}), "t")
    assert result["unsure"] and result["sources"] == []


def test_every_tool_runs_and_is_limited_to_the_callers_scope(cluster, incident_store, log_store, documents, telemetry):
    now = datetime.now(timezone.utc)
    row, _ = service(incident_store).save(problem(), "t"); errors(log_store, 3, now)
    documents.put("slo", "s", {"spec": {"id": "s", "name": "SLO-A", "cluster_id": "local", "namespace": "shop", "workload": "web", "target": 99, "window_days": 30}, "status": {"state": "burning"}})
    documents.put("warnings", "local", {"items": [{"cluster_id": "local", "namespace": "shop", "level": "high", "target": "shop.example.com"}]})
    telemetry.add_changes([{"id": "c", "cluster_id": "local", "namespace": "shop", "workload": "Deployment/web", "at": now, "change": "image"}])
    args = {"get_incident": {"id": row["id"]}, "pods": {"namespace": "shop"}, "pod_logs": {"namespace": "shop", "pod": "web-1", "container": "web"}}
    mine, theirs = (toolbox(cluster, incident_store, log_store, documents, telemetry, u) for u in (OPERATOR, OUTSIDER))
    for name in Toolbox.TOOLS:
        text = json.dumps(mine.run(name, args.get(name, {})), default=str); assert len(text) > 10
        try: hidden = json.dumps(theirs.run(name, args.get(name, {})), default=str)
        except ClusterError: continue
        assert not any(word in hidden for word in ("web", "shop", "SLO-A", row["id"])), name


def test_the_assistant_knows_what_is_unread_and_sees_aws_only_with_every_cluster(cluster, incident_store, log_store, documents, telemetry, monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(settings, "aws_accounts", json.dumps([{"id": "prod", "account_id": "111122223333", "regions": ["ap-southeast-1"], "role_arn": "arn:aws:iam::111122223333:role/r"}]))
    finding = {"rule": "database_down", "level": "high", "type": "database", "resource": "orders", "name": "orders", "region": "ap-southeast-1", "breaks": True, "facts": {}}
    documents.put("aws", "prod", {"id": "prod", "at": now.isoformat(), "read_at": now.isoformat(), "error": None, "coverage": {"ap-southeast-1/databases": "available", "ap-southeast-1/alarms": "aws_access_denied"}, "findings": [finding]})
    telemetry.add_changes([{"id": "a", "cluster_id": "aws:prod", "namespace": "ap-southeast-1", "workload": "rds/orders", "at": now, "change": "aws", "details": [{"container": "", "before": "", "after": "ModifyDBInstance"}], "by": "minh"}])
    mine, theirs = (toolbox(cluster, incident_store, log_store, documents, telemetry, u) for u in (OPERATOR, OUTSIDER))
    seen = mine.run("aws_problems", {})
    assert seen["accounts"][0]["unread"] == ["ap-southeast-1/alarms"] and seen["accounts"][0]["problems"][0]["name"] == "orders"
    assert [(c["event"], c["resource"], c["by"]) for c in seen["changes"]] == [("ModifyDBInstance", "rds/orders", "minh")]
    gaps = mine.run("data_coverage", {})["items"]
    assert ("workloads", "not_read") in {(i["what"], i["reason"]) for i in gaps} and ("aws", "partial") in {(i["what"], i["state"]) for i in gaps}
    with pytest.raises(ClusterError, match="aws_needs_every_cluster"): theirs.run("aws_problems", {})
    assert theirs.run("data_coverage", {})["items"] == []


@pytest.mark.parametrize("tool", ["delete_pod", "run", "_reader", "__init__", "scale"])
def test_no_other_tool_exists(cluster, incident_store, log_store, documents, telemetry, tool):
    box = toolbox(cluster, incident_store, log_store, documents, telemetry)
    with pytest.raises(ClusterError): box.run(tool, {})
    result = ask("do it", [], box, gateway({"tool": tool, "args": {}}, {"answer": "I cannot", "sources": []}), "t")
    assert result["steps"][0]["error"] == "unknown_tool"


def test_log_lines_are_scrubbed_before_the_model_sees_them(cluster, incident_store, log_store, documents, telemetry):
    prompts = []; box = toolbox(cluster, incident_store, log_store, documents, telemetry)
    ask("logs?", [], box, gateway({"tool": "pod_logs", "args": {"namespace": "shop", "pod": "web-1", "container": "web"}}, {"answer": "x", "sources": [1]}, prompts=prompts), "t")
    assert "hunter2" not in prompts[1]["prompt"] and "last line" in prompts[1]["prompt"]


def test_steps_repeats_and_bad_output_are_bounded(cluster, incident_store, log_store, documents, telemetry):
    box = toolbox(cluster, incident_store, log_store, documents, telemetry)
    same = {"tool": "overview", "args": {}}
    with pytest.raises(LLMError): ask("loop", [], box, gateway(*[same] * (MAX_STEPS + 1)), "t")
    with pytest.raises(LLMError): ask("junk", [], box, gateway(*["not json"] * (MAX_STEPS + 1)), "t")
    result = ask("wrong args", [], box, gateway({"tool": "search_logs", "args": {"bogus": "1"}}, {"answer": "x", "sources": []}), "t")
    assert result["steps"][0]["error"] == "invalid_arguments"


@pytest.mark.parametrize("text", ["", "{}", '{"tool":"a","answer":"b"}', "[1]"])
def test_a_reply_is_one_tool_or_one_answer(text):
    with pytest.raises(ValueError): parse(text)


def test_api_threads_belong_to_their_owner(cluster, incident_store):
    client = api(cluster.cfg, incident_store); model = gateway(*[{"answer": f"a{i}", "sources": []} for i in range(3)]); model.providers = [1]
    main.app.dependency_overrides[deps.get_llm_gateway] = lambda: model
    assert client.post("/api/chat", json={"question": "what now"}, headers=auth("viewer")).status_code == 403
    first = client.post("/api/chat", json={"question": "what now"}, headers=auth("operator")).json()
    more = client.post("/api/chat", json={"question": "and then", "thread_id": first["id"]}, headers=auth("operator")).json()
    assert more["id"] == first["id"] and [m["role"] for m in more["messages"]] == ["user", "assistant"] * 2
    for method, path in (("get", f"/api/chat/threads/{first['id']}"), ("post", f"/api/chat/threads/{first['id']}/delete")):
        assert getattr(client, method)(path, headers=auth("admin", "other")).status_code == 404
    assert client.get("/api/chat/threads", headers=auth("admin", "other")).json()["items"] == []
    assert client.post("/api/chat", json={"question": "my password=hunter2-secret-value"}, headers=auth("operator")).status_code == 422
    assert client.post(f"/api/chat/threads/{first['id']}/delete", headers=auth("operator")).status_code == 200
