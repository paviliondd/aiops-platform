"""Five independent looks at one incident, and how far it has come.

Each look answers one question from stored data: does this source point at the cause? They need no AI provider and cost
nothing. The AI reads the same evidence and is told which neighbouring incidents are connected.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from .correlate import Map, name_of
from .incident_history import _time

STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\S+ ")
LOOKS = ("metrics", "logs", "state", "changes", "dependencies")


def _look(look, result, **facts): return {"look": look, "result": result, **facts}


def _metrics(row, evidence, stored):
    measured, usage = evidence.get("metrics") or {}, evidence.get("resource_usage") or {}
    for container, u in usage.items():
        top, limit = u.get("memory_max_bytes_1h"), u.get("memory_limit_bytes")
        if top and limit and top >= .9 * limit: return _look("metrics", "suspect", fact="memory_near_limit", percent=round(100 * top / limit), container=container)
        if (u.get("cpu_throttled_ratio_10m") or 0) >= .25: return _look("metrics", "suspect", fact="cpu_throttled", percent=round(100 * u["cpu_throttled_ratio_10m"]), container=container)
    if "OOMKilled" in row["signals"]: return _look("metrics", "suspect", fact="memory_limit_hit")
    # What metrics-server or the kubelet reported around the start. Limits are per pod here, not per container.
    for what in ("memory", "cpu"):
        used = [(r[f"{what}_max"] / r[f"{what}_limit"], r["pod"]) for r in stored if r.get(f"{what}_limit") and r.get(f"{what}_max")]
        if used and max(used)[0] >= .9: return _look("metrics", "suspect", fact=f"pod_{what}_near_limit", percent=round(100 * max(used)[0]), pod=max(used)[1])
    if usage or stored or measured.get("status") == "available": return _look("metrics", "clear", fact="within_limits")
    return _look("metrics", "no_data", fact="no_metrics")


def _logs(row, evidence):
    logs = [str(v) for v in (evidence.get("logs") or {}).values() if v]
    findings = (row.get("diagnosis") or {}).get("findings") or []
    line = next((f["facts"]["log_line"] for f in findings if (f.get("facts") or {}).get("log_line")), None)
    if line: return _look("logs", "suspect", fact="line_explains", line=STAMP.sub("", str(line))[:300])
    if evidence.get("error_patterns"): return _look("logs", "suspect", fact="error_patterns", count=len(evidence["error_patterns"]))
    return _look("logs", "clear" if logs else "no_data", fact="nothing_known" if logs else "no_logs")


def _state(row, evidence):
    events = evidence.get("events") or []
    strong = sorted(set(row["signals"]) - {"LogErrorSpike", "NewErrorPattern", "PrometheusAlert", "SLOBurn", "EarlyWarning"})
    if strong: return _look("state", "suspect", fact="signals", signals=strong, events=len(events))
    return _look("state", "clear" if (evidence.get("pod") or {}).get("status") else "no_data", fact="runs_normally" if (evidence.get("pod") or {}).get("status") else "no_state")


def _changes(row, found):
    if found is None: return _look("changes", "no_data", fact="no_history")
    if not found: return _look("changes", "clear", fact="nothing_changed")
    c, facts = found[0], {}
    if c["confidence"] == "weak": return _look("changes", "clear", fact="only_unrelated", count=len(found))
    facts = {"minutes": max(0, c["minutes_before"]), "change": c["change"], "workload": c["workload"].split("/")[1], "confidence": c["confidence"], "count": len(found)}
    return _look("changes", "suspect", fact="changed_before" if c["relation"] == "same" else "changed_" + c["relation"], **facts)


def _dependencies(row, snapshots, related, services):
    if related and related["origin"]: return _look("dependencies", "suspect", fact="follows", **{k: related["origin"][k] for k in ("id", "name", "how", "via")})
    places = Map(snapshots)
    called = [*dict.fromkeys([*places.in_errors(row), *places.calls.get((row["cluster_id"], row["namespace"], name_of(row)), [])])]
    if not called: return _look("dependencies", "no_data", fact="calls_unknown")
    state = {(s["cluster_id"], s["namespace"], s["kind"] + "/" + s["name"]): s["state"] for s in services}
    for service in called:
        targets = places.targets.get((row["cluster_id"], service), set())
        if not targets: return _look("dependencies", "suspect", fact="empty_service", via=service.split("/")[1])
        if any(state.get((row["cluster_id"], *t)) in ("degraded", "critical") for t in targets): return _look("dependencies", "suspect", fact="unhealthy_service", via=service.split("/")[1])
    return _look("dependencies", "clear", fact="all_healthy", count=len(called))


def looks(row, suspects, snapshots, related, services, usage=()) -> list[dict]:
    evidence = row.get("evidence") or {}
    return [_metrics(row, evidence, usage), _logs(row, evidence), _state(row, evidence), _changes(row, suspects), _dependencies(row, snapshots, related, services)]


def explained(row) -> bool:
    plan, findings = row.get("plan") or {}, (row.get("diagnosis") or {}).get("findings") or []
    return bool(plan and not plan.get("rejected")) or bool(findings and findings[0]["rule"] not in ("crash-generic", "log-spike", "alert", "new-error"))


def stage(row, change=None) -> str:
    """Where an incident stands: analyze, resolve, validate or done. Detection is over once there is an incident."""
    if row["status"] == "resolved": return "done"
    if row["observation"]["state"] == "not_observed" or (change or {}).get("state") == "watching": return "validate"
    return "resolve" if explained(row) else "analyze"


def change_of(row, approvals, executions) -> dict | None:
    """The newest change that was requested for this occurrence of the incident, and how it went."""
    since = _time(row.get("opened_at") or row["first_seen"])
    mine = [a for a in approvals if (a.doc().get("binding") or {}).get("incident_id") == row["id"] and a.created_at >= since]
    if not mine: return None
    a = max(mine, key=lambda x: x.created_at)
    doc, done = a.doc(), executions(a.id) or {}
    verdict, rollback = (done.get("recovery") or {}), done.get("rollback") or {}
    state = "rolled_back" if rollback.get("state") == "succeeded" else verdict.get("verdict") or ("watching" if done.get("state") == "succeeded" else done.get("state")) or a.effective_status(datetime.now(timezone.utc))
    return {"approval_id": a.id, "state": state, "action": doc["actions"][0] if doc["actions"] else None, "requested_by": a.requested_by, "requested_at": a.created_at.isoformat(),
            "approvals": len(a.votes), "required_approvals": a.required_approvals, "started_at": done.get("claimed_at"), "watch": done.get("watch") or [],
            "recovery": verdict or None, "rollback": rollback or None, "auto_rollback": bool(doc["binding"].get("rollback"))}
