"""Automatic diagnosis worker: spends the LLM budget on new incidents and error patterns, most severe first.

Rules have already produced a first diagnosis at detection time. This worker adds the LLM pass when a provider
is configured. It proposes only: every change to a cluster still needs a separate approved request.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aiops_actions import content_hash

from .clusters import ClusterError
from .experience import already_explained, opened_at
from .incident_history import _time, event
from .incidents import LOG_SPIKE, IncidentService, RCAGraphAgent
from .knowledge import diagnose
from .lifecycle import SEVERITY_RANK
from .llm import REFUSALS, LLMError

ACTOR = "auto-analyst"
SETTLE = timedelta(seconds=30)  # wait for the first events and logs before spending tokens


def due(row, now, max_attempts) -> bool:
    if row["analysis_status"] not in ("not_started", "failed") or row["analysis_attempts"] >= max_attempts:
        return False
    opened = _time(row.get("opened_at") or row["first_seen"])
    if opened is not None and now - opened < SETTLE:
        return False
    known = row.get("known_lesson")
    if known and known["opened_at"] == opened_at(row) and known["evidence_hash"] == row["evidence_hash"]:
        return False  # a person already explained this problem; anyone can still ask for an analysis
    last = _time(row.get("analysis_started_at"))
    # Back off 2, 4, 8 ... minutes between attempts.
    return last is None or now - last >= timedelta(minutes=2 ** max(1, row["analysis_attempts"]))


def analyze_incidents(store, audit, gateway, *, language="vi", max_attempts=3, limit=2, now=None, documents=None, telemetry=None, trace_sources=()) -> list[str]:
    now = now or datetime.now(timezone.utc)
    if not gateway.available():
        return []
    rows = sorted((r for r in store.active() if due(r, now, max_attempts)),
                  key=lambda r: (-SEVERITY_RANK.get(r["severity"], 0), r["first_seen"]))
    done, asked = [], 0
    for row in rows:
        if asked >= limit: break
        match = already_explained(documents, row) if documents is not None else None
        if match:
            recognise(store, audit, row, match, now)
            continue
        asked += 1
        try:
            IncidentService(store, audit).analyze(row["id"], gateway, ACTOR, language=language, documents=documents, telemetry=telemetry, trace_sources=trace_sources)
            done.append(row["id"])
        except ClusterError as error:
            if error.code in ("llm_budget_exceeded", "llm_not_configured", *(f"llm_{r}" for r in REFUSALS)):
                break
    return done


def recognise(store, audit, row, match, now):
    lesson = match["lesson"]

    def mark(doc):
        doc["known_lesson"] = {"id": lesson["id"], "score": match["score"], "opened_at": opened_at(doc), "evidence_hash": row["evidence_hash"], "at": now.isoformat()}
        event(doc, "recognised", now.isoformat())
        return doc
    store.mutate(row["id"], mark)
    audit.record(ACTOR, "incident.recognised", row["id"], {"lesson": lesson["id"], "score": match["score"]})


def pattern_incident(row) -> dict:
    """Present one stored error pattern as evidence, so rules and the LLM pipeline treat it like an incident."""
    evidence = {"pod": {"metadata": {"name": row["pod"], "namespace": row["namespace"]}}, "events": [], "logs": {},
                "error_patterns": [{"container": row["container"], "severity": row["severity"], "template": row["template"],
                                    "sample": row["sample"], "total": row["total"]}],
                "owner": {"status": "unavailable", "reason": "log_pattern_only"}, "gitops": []}
    kind, _, name = row["workload"].partition("/")
    return {"id": row["id"], "namespace": row["namespace"], "pod": row["pod"], "workload": {"kind": kind, "name": name},
            "signals": [LOG_SPIKE], "evidence": evidence, "evidence_hash": content_hash(evidence)}


def analyze_pattern(log_store, audit, gateway, row, actor, language="vi", use_llm=True) -> dict:
    incident = pattern_incident(row)
    diagnosis = incident["diagnosis"] = diagnose(incident)
    result = {"at": datetime.now(timezone.utc).isoformat(), "evidence_hash": incident["evidence_hash"], "diagnosis": diagnosis,
              "plan": None, "model": None, "error": None, "language": language}
    if use_llm:
        try:
            state = RCAGraphAgent(gateway, language).run(incident, actor)
            result.update(plan=state["safe_plan"], model=state["model"], cost_usd=state["usage"]["cost_usd"])
        except LLMError as error:
            result["error"] = error.code
        except ValueError:
            result["error"] = "invalid_model_output"
    log_store.set_analysis(row["id"], result)
    audit.record(actor, "error_pattern.analyzed", row["id"], {"model": result["model"], "error": result["error"]})
    return result
