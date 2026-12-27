"""Incident state machine. Pure functions over incident documents; stores apply them under a row lock.

Two independent facts are kept apart:
- observation: what the collector currently sees in the cluster;
- status: what people (or the auto-resolve rule) decided about the incident.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta

from aiops_actions import content_hash

from .clusters import ClusterError
from .incident_history import _time, event, history_view
from .knowledge import diagnose

STATUSES = ("open", "acknowledged", "resolved")
SEVERITY_RANK = {"warning": 1, "critical": 2}
# After a person resolves an incident, give the fix time to roll out before calling it a regression.
RESOLVE_GRACE = timedelta(minutes=10)
ANALYSIS_LEASE = timedelta(minutes=10)
COLLECTOR = "collector"


def reported(evidence) -> bool:
    """True when the evidence was sent in (alert, SLO, early warning), not read from the cluster."""
    return bool((evidence.get("pod") or {}).get("source"))


def combine(existing: dict, detected: dict) -> dict:
    """Keep what was read from the cluster and what was reported about the same open incident.

    An alert carries no logs or pod status, so it must not replace them; a pod scan must not drop the alert."""
    old, new = existing.get("evidence") or {}, detected["evidence"]
    keep_old = reported(new) and old and not reported(old)
    base, other = (old, new) if keep_old else (new, old)
    evidence = copy.deepcopy(base)
    for key in ("alert", "error_patterns", "finding"):
        newest = new.get(key) or other.get(key) or base.get(key)
        if newest: evidence[key] = copy.deepcopy(newest)
    merged = {**detected, "evidence": evidence, "evidence_hash": content_hash(evidence), "signals": sorted({*existing["signals"], *detected["signals"]})}
    if keep_old: merged["pod"] = existing.get("pod")
    return {**merged, "diagnosis": diagnose({**existing, **merged})}


def cause_of(doc) -> str | None:
    findings = (doc.get("diagnosis") or {}).get("findings") or []
    return findings[0]["rule"] if findings else None


def merge_detection(existing: dict, detected: dict) -> tuple[dict, str]:
    """Fold a new detection into the incident for the same workload.

    Returns (document, change) where change is seen, signals_changed, reopened, pod_replaced or cause_changed.
    """
    doc = history_view(existing)
    now = detected["last_seen"]
    doc["last_seen"] = max(doc["last_seen"], now)
    doc["occurrences"] = doc.get("occurrences", 1) + 1
    if detected.get("held_until"):
        doc["held_until"] = max(detected["held_until"], doc.get("held_until") or "")
    change = "seen"
    if doc["status"] == "resolved":
        resolved_at, seen_at = _time(doc.get("resolved_at")), _time(now)
        grace = timedelta(0) if doc.get("resolved_by") == COLLECTOR else RESOLVE_GRACE
        if resolved_at and seen_at and seen_at <= resolved_at + grace:
            return doc, "seen"
        change = "reopened"
        doc.update(status="open", assignee=doc.get("assignee"), acknowledged_at=None, acknowledged_by=None,
                   resolved_at=None, resolved_by=None, resolution=None, escalated_at=None, opened_at=now,
                   reopened_count=doc.get("reopened_count", 0) + 1)
        event(doc, "reopened", now)
    new_signals = sorted(set(detected["signals"]) - set(doc["signals"]))
    if new_signals and change == "seen":
        change = "signals_changed"
        event(doc, "signals_changed", now, added=new_signals)
    if change == "seen" and detected.get("pod_replaced"):
        # The pod this incident was read from is gone, often because someone deployed a fix. The new one may fail for another reason.
        detected = combine(doc, detected)
        if cause_of(detected) == cause_of(doc):
            doc.update(pod=detected["pod"], diagnosis=copy.deepcopy(detected["diagnosis"]))
            return doc, "pod_replaced"
        change = "cause_changed"
        event(doc, "cause_changed", now)
    if change == "seen":
        return doc, change
    if change == "signals_changed" and "evidence" in detected:
        detected = combine(doc, detected)
    # Every analysis stores the evidence hash it used, and old snapshots are kept separately,
    # so refreshing the working evidence never rewrites what an earlier analysis was based on.
    doc["signals"] = sorted(set(detected["signals"]) | (set(doc["signals"]) if change == "signals_changed" else set()))
    doc["severity"] = max((doc["severity"], detected["severity"]), key=lambda s: SEVERITY_RANK.get(s, 0)) \
        if change == "signals_changed" else detected["severity"]
    for key in ("evidence", "evidence_hash", "pod", "diagnosis", "workload"):
        if key in detected:
            doc[key] = copy.deepcopy(detected[key])
    if doc["analysis_status"] != "running":
        doc.update(analysis_status="not_started", plan=None, analysis_attempts=0)
    return doc, change


def can_claim(doc: dict, now: datetime, force: bool = False) -> bool:
    """A failed or abandoned analysis can always be retried; a finished one needs an explicit request."""
    status = doc["analysis_status"]
    if status in ("not_started", "failed"):
        return True
    if status == "running":
        started = _time(doc.get("analysis_started_at"))
        return started is not None and now - started > ANALYSIS_LEASE
    return force


def acknowledge(doc: dict, actor: str, now: datetime) -> dict:
    if doc["status"] != "open":
        raise ClusterError("incident_not_open", 409)
    at = now.isoformat()
    doc.update(status="acknowledged", acknowledged_at=at, acknowledged_by=actor, assignee=doc.get("assignee") or actor)
    event(doc, "acknowledged", at, actor=actor)
    return doc


def assign(doc: dict, actor: str, assignee: str | None, now: datetime) -> dict:
    if doc["status"] == "resolved":
        raise ClusterError("incident_already_resolved", 409)
    doc["assignee"] = assignee
    event(doc, "assigned", now.isoformat(), actor=actor, assignee=assignee)
    return doc


def resolve(doc: dict, actor: str, resolution: str, now: datetime) -> dict:
    if doc["status"] == "resolved":
        raise ClusterError("incident_already_resolved", 409)
    at = now.isoformat()
    doc.update(status="resolved", resolved_at=at, resolved_by=actor, resolution=resolution)
    event(doc, "resolved", at, actor=actor)
    return doc


def reopen(doc: dict, actor: str, now: datetime) -> dict:
    if doc["status"] != "resolved":
        raise ClusterError("incident_not_resolved", 409)
    at = now.isoformat()
    doc.update(status="open", acknowledged_at=None, acknowledged_by=None, resolved_at=None, resolved_by=None,
               resolution=None, escalated_at=None, opened_at=at, reopened_count=doc.get("reopened_count", 0) + 1)
    event(doc, "reopened", at, actor=actor)
    return doc


def add_note(doc: dict, actor: str, text: str, now: datetime) -> dict:
    notes = doc.setdefault("notes", [])
    if len(notes) >= 100:
        raise ClusterError("incident_note_limit", 409)
    at = now.isoformat()
    notes.append({"at": at, "actor": actor, "text": text})
    event(doc, "note_added", at, actor=actor)
    return doc


def should_auto_resolve(doc: dict, now: datetime, minutes: int) -> bool:
    if not minutes or doc["status"] == "resolved" or doc["observation"]["state"] != "not_observed":
        return False
    since = _time(doc["observation"].get("changed_at"))
    return since is not None and now - since >= timedelta(minutes=minutes)


def should_escalate(doc: dict, now: datetime, minutes: int) -> bool:
    if not minutes or doc["status"] != "open" or doc["severity"] != "critical" or doc.get("escalated_at"):
        return False
    opened = _time(doc.get("opened_at") or doc["first_seen"])
    return opened is not None and now - opened >= timedelta(minutes=minutes)


def durations(doc: dict) -> dict:
    """Seconds to acknowledge and to resolve, from recorded times only. None means it has not happened."""
    opened = _time(doc.get("opened_at") or doc["first_seen"])

    def since(value):
        at = _time(value)
        return None if at is None or opened is None else max(0, round((at - opened).total_seconds()))
    return {"time_to_acknowledge_seconds": since(doc.get("acknowledged_at")),
            "time_to_resolve_seconds": since(doc.get("resolved_at"))}
