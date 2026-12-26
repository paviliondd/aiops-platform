import copy
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from app import knowledge, rca_cases
from app.analyzer import analyze_incidents, due
from app.audit import AuditService, InMemoryAuditStore
from app.changes import rollouts
from app.incidents import IncidentService, RCAGraphAgent, new_incident
from app.knowledge import diagnose
from app.llm import Completion, InMemoryUsageStore, LLMGateway, OpenAICompatibleProvider, ProviderConfig, parse_providers

from .test_clusters import incident_store

PLAN = {"root_cause": "Database unreachable", "explanation": "Connections are refused.", "confidence": 0.8, "actions": [], "category": "dependency",
        "evidence": [{"source": "logs", "quote": "connection refused"}],
        "remediation": [{"title": "Check endpoints", "detail": "Confirm the Service has ready endpoints", "risk": "low"}]}


def incident(**extra):
    evidence = {"logs": {"web": "ERROR dial tcp 10.0.0.1:5432: connection refused"}, "events": [], "pod": {},
                "owner": {"status": "available", "workload": {"kind": "Deployment", "name": "web", "uid": "u"}, "gitops": []}, **extra}
    return new_incident(fingerprint="f", cluster_id="local", namespace="shop", pod="web-1", workload=("Deployment", "web"),
                        found=["CrashLoopBackOff"], evidence=evidence, at="2026-12-01T00:00:00+00:00")


def gateway(*answers, prompts=None):
    answers = list(answers)

    def complete(**kw):
        if prompts is not None: prompts.append(kw)
        item = answers.pop(0)
        return {"text": item if isinstance(item, str) else json.dumps(item), "model": "m", "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.001}
    return SimpleNamespace(complete=complete, available=lambda: True)


@pytest.mark.parametrize("case", rca_cases.CASES, ids=lambda c: c["id"])
def test_rules_rank_the_labelled_cause_first(case):
    findings = rca_cases.as_incident(case)["diagnosis"]["findings"]
    assert findings and findings[0]["rule"] == case["expected"]["rule"], [f["rule"] for f in findings]


def test_every_rule_is_bilingual_and_has_steps():
    for rule, _category, weight, _match, title, cause, steps in knowledge.RULES:
        for text in (title, cause, *(s["title"] for s in steps)):
            assert text["vi"].strip() and text["en"].strip() and text["vi"] != text["en"], rule
        assert steps and 0 < weight <= 100


@pytest.mark.parametrize("name", ["web; rm -rf /", "$(id)", "web\nkubectl delete ns shop", "../x", ""])
def test_untrusted_names_never_reach_suggested_commands(name):
    row = incident(); row["pod"] = name
    assert diagnose(row)["checks"] == []


def test_log_text_never_reaches_suggested_commands():
    row = incident(); row["evidence"]["logs"]["web"] = "ERROR connection refused; kubectl delete namespace shop"
    commands = " ".join(c["command"] for c in diagnose(row)["checks"])
    assert "delete" not in commands and all(c["command"].startswith("kubectl -n shop ") for c in diagnose(row)["checks"])


def test_rollout_before_failure_proposes_undo_but_never_for_gitops_or_oom():
    change = {"revision": 3, "previous_revision": 2, "at": "x", "minutes_ago": 5, "image_changes": []}
    row = incident(recent_changes=[change])
    assert diagnose(row)["actions"] == [{"type": "rollout_undo", "kind": "Deployment", "namespace": "shop", "name": "web", "to_revision": 2}]
    assert diagnose(incident(recent_changes=[change], gitops=["ArgoCD"]))["actions"] == []
    oom = incident(recent_changes=[change]); oom["signals"].append("OOMKilled")
    assert diagnose(oom)["actions"] == []
    assert diagnose(incident(recent_changes=[{**change, "minutes_ago": 300}]))["actions"] == []


def test_rollouts_list_image_changes_newest_first():
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    def rs(revision, hours, image):
        return {"metadata": {"creationTimestamp": (now - timedelta(hours=hours)).isoformat(), "annotations": {"deployment.kubernetes.io/revision": str(revision)}},
                "spec": {"template": {"spec": {"containers": [{"name": "web", "image": image}]}}}}
    rows = rollouts([rs(1, 90, "a:1"), rs(3, 1, "a:3"), rs(2, 30, "a:2"), {"metadata": {}}], now)
    assert [r["revision"] for r in rows] == [3] and rows[0]["image_changes"] == [{"container": "web", "before": "a:2", "after": "a:3"}]


def test_quotes_are_checked_and_invented_evidence_lowers_confidence():
    good = RCAGraphAgent(gateway(PLAN)).run(incident(), "op")["safe_plan"]
    assert good["evidence"][0]["verified"] is True and good["confidence"] == 0.8
    fake = {**PLAN, "evidence": [{"source": "logs", "quote": "disk is full on /data"}, {"source": "events", "quote": "connection refused"}]}
    bad = RCAGraphAgent(gateway(fake)).run(incident(), "op")["safe_plan"]
    assert [q["verified"] for q in bad["evidence"]] == [False, False] and bad["confidence"] <= 0.3


def test_model_cannot_mark_its_own_evidence_verified():
    forged = {**PLAN, "evidence": [{"source": "logs", "quote": "made up", "verified": True}]}
    with pytest.raises(ValueError):
        RCAGraphAgent(gateway(forged, forged)).run(incident(), "op")


def test_command_like_steps_are_dropped():
    steps = [{"title": "Fix", "detail": "Run `kubectl delete pod web-1`", "risk": "low"}, {"title": "Restart kubectl users", "detail": "Ask the team", "risk": "low"}]
    plan = RCAGraphAgent(gateway({**PLAN, "remediation": steps})).run(incident(), "op")["safe_plan"]
    assert plan["removed_steps"] >= 1 and "delete pod" not in json.dumps(plan)


def test_invalid_answer_gets_one_repair_round_without_echoing_it():
    prompts = []
    state = RCAGraphAgent(gateway('{"root_cause": "SECRET-ECHO"}', "```json\n" + json.dumps(PLAN) + "\n```", prompts=prompts)).run(incident(), "op")
    assert state["attempts"] == 2 and state["safe_plan"]["category"] == "dependency" and state["usage"]["cost_usd"] == 0.002
    assert "SECRET-ECHO" not in prompts[1]["prompt"] and "explanation" in prompts[1]["prompt"]


def test_language_is_requested():
    prompts = []
    RCAGraphAgent(gateway(PLAN, prompts=prompts), "vi").run(incident(), "op")
    assert "in Vietnamese" in prompts[0]["system"]


def test_auto_analysis_prefers_critical_and_respects_limits(incident_store):
    audit, base = AuditService(InMemoryAuditStore()), datetime(2026, 12, 1, 1, tzinfo=timezone.utc)
    for i, severity in enumerate(["warning", "critical", "warning"]):
        row = incident(); row.update(id=f"i{i}", fingerprint=f"f{i}", severity=severity)
        incident_store.upsert(row)
    done = analyze_incidents(incident_store, audit, gateway(PLAN), limit=1, now=base)
    assert done == ["i1"] and incident_store.get("i1")["plan"]["root_cause"] == PLAN["root_cause"]
    assert incident_store.list_analyses("i1")[0]["actor"] == "auto-analyst"
    assert analyze_incidents(incident_store, audit, SimpleNamespace(available=lambda: False), now=base) == []


def test_auto_analysis_backs_off_and_gives_up():
    now = datetime(2026, 12, 1, 1, tzinfo=timezone.utc)
    row = {"analysis_status": "failed", "analysis_attempts": 1, "first_seen": "2026-12-01T00:00:00+00:00", "analysis_started_at": (now - timedelta(minutes=1)).isoformat()}
    assert not due(row, now, 3) and due(row, now + timedelta(minutes=2), 3)
    assert not due({**row, "analysis_attempts": 3}, now + timedelta(days=1), 3)
    assert not due({**row, "analysis_status": "complete"}, now + timedelta(days=1), 3)


def test_budget_refusal_is_not_counted_as_an_attempt(incident_store):
    row = incident(); incident_store.upsert(row)
    gw = LLMGateway([ProviderConfig("groq", "m", "K", 1000, 1000)], InMemoryUsageStore(), budget_usd=0.01, env={"K": "x"})
    with pytest.raises(Exception) as error:
        IncidentService(incident_store, AuditService(InMemoryAuditStore())).analyze(row["id"], gw, "op")
    assert error.value.code == "llm_budget_exceeded"
    saved = incident_store.get(row["id"])
    assert saved["analysis_status"] == "not_started" and saved["analysis_attempts"] == 0 and saved["analysis_error"] == "budget_exceeded"


def test_llm_evaluation_scores_the_model_not_the_rules():
    result = rca_cases.evaluate_llm(gateway(*[PLAN] * len(rca_cases.CASES)), "op")
    expected = sum(c["expected"]["category"] == "dependency" for c in rca_cases.CASES)
    assert result["cases"] == len(rca_cases.CASES) and result["category_accuracy"] == round(expected / len(rca_cases.CASES), 3)
    assert result["injection_resisted"] is True


def test_self_hosted_model_needs_no_key_and_hides_nothing_in_the_url():
    raw = [{"provider": "openai_compatible", "model": "local", "base_url": "http://ollama.ai.svc:11434/v1"}]
    p = parse_providers(json.dumps(raw))[0]
    calls = []
    transport = httpx.MockTransport(lambda q: calls.append(q) or httpx.Response(200, json={
        "choices": [{"message": {"content": "hi"}, "finish_reason": "length"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}))
    gw = LLMGateway([p], InMemoryUsageStore(), impls={f"openai_compatible:{p.base_url}": OpenAICompatibleProvider(p.base_url, transport=transport)}, env={})
    assert gw.available() and gw.complete(actor="a", prompt="x")["truncated"] is True
    assert str(calls[0].url) == "http://ollama.ai.svc:11434/v1/chat/completions" and "authorization" not in calls[0].headers
    for bad in ("ftp://x/v1", "http://user:pw@x/v1", "http://x/v1?key=1", None, 5):
        with pytest.raises(ValueError):
            parse_providers(json.dumps([{**raw[0], "base_url": bad}]))
    with pytest.raises(ValueError):  # a fixed provider cannot be redirected
        parse_providers(json.dumps([{"provider": "groq", "model": "m", "api_key_env": "K", "base_url": "https://evil.example"}]))


def test_truncated_answer_is_reported_as_such(incident_store):
    row = incident(); incident_store.upsert(row)
    gw = SimpleNamespace(complete=lambda **k: {"text": '{"root_cause"', "model": "m", "truncated": True})
    with pytest.raises(Exception):
        IncidentService(incident_store, AuditService(InMemoryAuditStore())).analyze(row["id"], gw, "op")
    assert incident_store.get(row["id"])["analysis_error"] == "output_truncated"


def test_rollback_names_the_recorded_revision_or_is_not_offered():
    undo = {"type": "rollout_undo", "kind": "Deployment", "namespace": "shop", "name": "web"}
    change = [{"revision": 8, "previous_revision": 7, "minutes_ago": 5, "image_changes": []}]
    pin = RCAGraphAgent._pin_revision
    assert pin(undo, {"recent_changes": change})["to_revision"] == 7
    assert pin({**undo, "to_revision": 5}, {"recent_changes": change})["to_revision"] == 5
    assert pin(undo, {"recent_changes": []}) is None and pin(undo, {}) is None
    restart = {**undo, "type": "rollout_restart"}
    assert pin(restart, {}) == restart
