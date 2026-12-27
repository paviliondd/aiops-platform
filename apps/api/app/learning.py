"""Learns which errors are normal for each workload and reports what is new or far above its usual rate.

Three modes, meant to be used in this order:
  training  only learn
  shadow    also record what would have been reported, so people can judge it first
  detect    open incidents
A fixed safety net stays on in every mode: LOG_SPIKE_THRESHOLD errors in ten minutes always open an incident.

The baseline is computed from the stored five-minute counts, so there is no separate state that can drift.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from .logscan import bucket_of

BUCKET = timedelta(minutes=5)
WINDOW = timedelta(minutes=10)
FRESH = timedelta(hours=1)  # a new pattern may need a while to reach new_min
HISTORY = timedelta(days=14)
MIN_HISTORY = 24  # buckets, two hours, before a rate is trusted
SETTINGS = ("settings", "agent")
KIND = "detection"


class AgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["training", "shadow", "detect"] = "shadow"
    known_after: int = Field(default=100, ge=5, le=100000)   # occurrences until a pattern counts as normal
    spike_z: float = Field(default=3.0, ge=1.5, le=20)       # how many usual deviations above normal
    spike_min: int = Field(default=5, ge=2, le=10000)        # lines in ten minutes before a spike can fire
    new_min: int = Field(default=3, ge=1, le=1000)           # lines before a new error is reported; fatal ones at once
    grace_minutes: int = Field(default=30, ge=0, le=10080)   # a new workload is only learned for this long


def load_settings(documents) -> AgentSettings:
    return AgentSettings.model_validate(documents.get(*SETTINGS, {}))


def is_known(row, settings) -> bool:
    return row["known"] if row.get("known") is not None else row["total"] >= settings.known_after


def baseline(points, first_seen, now) -> dict:
    """Usual count per ten-minute window, overall and for this hour of the day. Missing buckets are real zeros."""
    end = bucket_of(now - WINDOW)
    start = max(bucket_of(first_seen), bucket_of(now - HISTORY))
    counts = {at: int(n) for at, n in points if start <= at < end}
    size = max(0, int((end - start) / BUCKET))

    def stats(values, total):
        if total < MIN_HISTORY: return None
        # Leave out the highest percent, so yesterday's outage does not become today's normal.
        kept = sorted(values, reverse=True)[max(1, total // 100):] if values else []
        mean = sum(kept) / total
        variance = max(0.0, sum(v * v for v in kept) / total - mean * mean)
        # Two buckets make one window. Counts vary at least as much as a Poisson process.
        return {"mean": round(2 * mean, 3), "deviation": round(max(math.sqrt(2 * variance), math.sqrt(2 * mean), 1.0), 3)}
    overall = stats(list(counts.values()), size)
    days = int((end - start) / timedelta(days=1))
    # Three full days are needed before one hour of the day says anything.
    hourly = stats([n for at, n in counts.items() if at.hour == now.hour], days * 12) if days >= 3 else None
    return {"buckets": size, "overall": overall, "hour": hourly, "in_use": "hour" if hourly else "overall" if overall else None}


def judge(row, recent, settings, base, now, workload_age=None):
    """Return a finding for one pattern, or None when it is normal."""
    known = is_known(row, settings)
    if not known:
        if now - row["first_seen"] > FRESH and row["known"] is None:
            return None  # reported when it appeared; it is still being learned
        if workload_age is not None and workload_age < timedelta(minutes=settings.grace_minutes):
            return None
        if recent < settings.new_min and row["severity"] != "fatal":
            return None
        return {"verdict": "new", "recent": int(recent), "usual": None, "score": None}
    usual = base.get(base["in_use"]) if base and base["in_use"] else None
    if usual is None or recent < settings.spike_min:
        return None
    score = (recent - usual["mean"]) / usual["deviation"]
    return {"verdict": "spike", "recent": int(recent), "usual": usual["mean"], "score": round(score, 1)} if score >= settings.spike_z else None


def workload_ages(documents, now) -> dict:
    """How long each workload has been watched. Written by the inventory job."""
    ages = {}
    for _, snapshot in documents.list("inventory"):
        for w in snapshot["workloads"]:
            if w.get("first_seen"):
                ages[snapshot["cluster_id"], snapshot["namespace"], w["kind"] + "/" + w["name"]] = now - datetime.fromisoformat(w["first_seen"])
    return ages


def evaluate(logs, documents, now=None) -> dict:
    """One pass over patterns with recent errors. Records findings and returns the ones that should open incidents."""
    now = now or datetime.now(timezone.utc)
    settings = load_settings(documents)
    recent = logs.recent_counts(bucket_of(now - WINDOW))
    if settings.mode == "training" or not recent:
        return {"mode": settings.mode, "checked": len(recent), "findings": 0, "incidents": {}}
    ages = workload_ages(documents, now)
    # History is only read for patterns that could be a spike.
    candidates = [row["id"] for row, n in recent if n >= settings.spike_min and is_known(row, settings)]
    series = logs.series(candidates, now - HISTORY) if candidates else {}
    found, incidents = 0, {}
    for row, n in recent:
        base = baseline(series[row["id"]], row["first_seen"], now) if row["id"] in series else None
        finding = judge(row, n, settings, base, now, ages.get((row["cluster_id"], row["namespace"], row["workload"])))
        if finding is None:
            continue
        found += 1

        def merge(old, finding=finding, row=row):
            fresh = {"mode": settings.mode, **finding, "last_at": now.isoformat(), "severity": row["severity"], "template": row["template"]}
            if old is None:
                old = {"pattern_id": row["id"], "cluster_id": row["cluster_id"], "namespace": row["namespace"], "workload": row["workload"],
                       "first_at": now.isoformat(), "sightings": 0, "peak": 0}
            return {**old, **fresh, "sightings": old["sightings"] + 1, "peak": max(old["peak"], finding["recent"])}
        documents.update(KIND, row["id"] + ":" + finding["verdict"], merge)
        if settings.mode == "detect":
            key = (row["cluster_id"], row["namespace"], row["workload"])
            incidents.setdefault(key, []).append((finding, n, row))
    return {"mode": settings.mode, "checked": len(recent), "findings": found, "incidents": incidents}


def pattern_status(row, settings) -> str:
    return "known" if is_known(row, settings) else "learning"
