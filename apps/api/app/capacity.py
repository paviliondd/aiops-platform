"""Compare what containers ask for with what they use. Suggestions only; a change still goes through approval."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field

from .inventory import quantity

LOOKBACK = timedelta(days=7)
MIN_HOURS = 24
MI = 2**20


class Prices(BaseModel):
    """What one CPU core and one GiB cost per month. Unset until someone enters real prices; no default is assumed."""
    model_config = ConfigDict(extra="forbid")
    cpu_core_month: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)
    memory_gib_month: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(share * len(ordered)) - 1)]


def cpu_text(cores): return f"{max(10, math.ceil(cores * 1000 / 5) * 5)}m"
def memory_text(size): return f"{max(16, math.ceil(size / MI / 8) * 8)}Mi"


def recommend(hours, current) -> dict:
    """hours: usage rows of one container. CPU can be squeezed, memory cannot, so memory follows the highest value seen."""
    cpu_p90, memory_peak = percentile([h["cpu_max"] for h in hours], 0.9), max(h["memory_max"] for h in hours)
    requests, limits = current.get("requests") or {}, current.get("limits") or {}
    cpu_request, memory_request, memory_limit = quantity(requests.get("cpu")), quantity(requests.get("memory")), quantity(limits.get("memory"))
    target_cpu, target_memory = cpu_text(cpu_p90 * 1.2), memory_text(memory_peak * 1.2)
    target_limit = memory_text(max(memory_peak * 1.5, quantity(target_memory)))
    result = {"hours": len(hours), "cpu_p90": round(cpu_p90, 4), "cpu_average": round(sum(h["cpu_sum"] for h in hours) / sum(h["samples"] for h in hours), 4),
              "memory_peak": round(memory_peak), "current": {"cpu": requests.get("cpu"), "memory": requests.get("memory"), "memory_limit": limits.get("memory")},
              "suggested": {"cpu": target_cpu, "memory": target_memory, "memory_limit": target_limit}}
    reasons = []
    if memory_limit and memory_peak >= 0.9 * memory_limit: reasons.append("memory_near_limit")
    if memory_request is None or cpu_request is None: reasons.append("no_requests")
    if memory_limit is None: reasons.append("no_memory_limit")
    if cpu_request and quantity(target_cpu) > cpu_request * 1.25: reasons.append("cpu_above_request")
    # Small differences are not worth a restart.
    if cpu_request and cpu_request - quantity(target_cpu) >= max(0.05, 0.3 * cpu_request): reasons.append("cpu_oversized")
    if memory_request and memory_request - quantity(target_memory) >= max(64 * MI, 0.3 * memory_request): reasons.append("memory_oversized")
    result["reasons"] = reasons
    result["verdict"] = "collecting" if len(hours) < MIN_HOURS else "risk" if {"memory_near_limit", "cpu_above_request"} & set(reasons) \
        else "oversized" if {"cpu_oversized", "memory_oversized"} & set(reasons) else "unset" if reasons else "fits"
    # Freed per replica; negative means it needs more.
    result["cpu_saved"] = round((cpu_request or 0) - quantity(target_cpu), 4) if cpu_request else 0
    result["memory_saved"] = round((memory_request or 0) - quantity(target_memory)) if memory_request else 0
    return result


def report(telemetry, inventories, scopes, prices, now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    rows = {}
    for r in telemetry.usage(scopes, now - LOOKBACK): rows.setdefault((r["cluster_id"], r["namespace"], r["workload"], r["container"]), []).append(r)
    items, cpu, memory = [], 0.0, 0.0
    for s in inventories:
        for w in s["workloads"]:
            for container, resources in w["resources"].items():
                hours = rows.get((s["cluster_id"], s["namespace"], w["kind"] + "/" + w["name"], container))
                if not hours: continue
                item = {"cluster_id": s["cluster_id"], "namespace": s["namespace"], "kind": w["kind"], "name": w["name"], "container": container,
                        "replicas": w["replicas"] or 0, "gitops": bool(w["gitops"]), **recommend(hours, resources)}
                item["monthly"] = None
                if item["verdict"] == "oversized":
                    saved_cpu, saved_memory = max(0, item["cpu_saved"]) * item["replicas"], max(0, item["memory_saved"]) * item["replicas"]
                    cpu, memory = cpu + saved_cpu, memory + saved_memory
                    if prices.cpu_core_month is not None and prices.memory_gib_month is not None:
                        item["monthly"] = round(saved_cpu * prices.cpu_core_month + saved_memory / 2**30 * prices.memory_gib_month, 2)
                items.append(item)
    order = {"risk": 0, "oversized": 1, "unset": 2, "collecting": 3, "fits": 4}
    items.sort(key=lambda i: (order[i["verdict"]], -(i["cpu_saved"] * i["replicas"]), i["namespace"], i["name"]))
    priced = [i["monthly"] for i in items if i["monthly"] is not None]
    return {"items": items[:500], "total": len(items), "days": LOOKBACK.days, "min_hours": MIN_HOURS, "measured": bool(rows),
            "savings": {"cpu_cores": round(cpu, 2), "memory_gib": round(memory / 2**30, 2), "monthly": round(sum(priced), 2) if priced else None, "currency": prices.currency},
            "prices": prices.model_dump()}
