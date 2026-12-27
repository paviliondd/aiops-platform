"""Service level objectives: how much failure is acceptable, how much was used, and an alert when it is used too fast.

The failure ratio comes from one of two sources:
  prometheus  a query with {window}, for example the share of 5xx requests
  readiness   checks made by the collector every minute: does the workload have the pods it asked for?
Alerts use two windows at once (Google SRE workbook, multi-window burn rate). The long window shows that it matters,
the short one that it is still happening.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import prom
from .clusters import KINDS, LABEL, NAME, ClusterError
from .incidents import SLO_BURN, new_incident
from .logscan import bucket_of
from .workloads import workload_key
from aiops_actions import content_hash

# (long window, short window, burn rate, severity). 14.4 spends 2% of a 30-day budget in one hour.
RULES = (("1h", "5m", 14.4, "critical"), ("6h", "30m", 6.0, "critical"), ("3d", "6h", 1.0, "warning"))
SPAN = {"5m": timedelta(minutes=5), "30m": timedelta(minutes=30), "1h": timedelta(hours=1), "6h": timedelta(hours=6), "3d": timedelta(days=3)}
HOLD = timedelta(minutes=15)


class Slo(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$")
    name: str = Field(min_length=1, max_length=120)
    cluster_id: str = Field(pattern=LABEL)
    namespace: str = Field(pattern=LABEL)
    kind: Literal["Deployment", "StatefulSet", "DaemonSet", "Service"]
    workload: str = Field(pattern=NAME)
    source: Literal["prometheus", "readiness"]
    query: str = Field(default="", max_length=2000)
    target: float = Field(ge=50, lt=100, allow_inf_nan=False)  # percent
    window_days: Literal[7, 14, 28, 30] = 30
    alerting: bool = True

    @model_validator(mode="after")
    def source_fits(self):
        if self.source == "prometheus" and "{window}" not in self.query: raise ValueError("query needs {window}")
        if self.source == "readiness" and (self.query or self.kind == "Service"): raise ValueError("readiness watches a workload")
        return self

    @property
    def allowed(self) -> float:
        return 1 - self.target / 100


def failure_ratio(slo, window, cfg, telemetry, now, transport=None) -> float | None:
    """Share of failures in a window, or None when nothing was measured. Never guesses."""
    if slo.source == "prometheus":
        value = prom.single(cfg, slo.query.replace("{window}", window), transport)
        return None if value is None else min(1.0, max(0.0, value))
    span = SPAN.get(window) or timedelta(days=int(window[:-1]))
    rows = telemetry.sli(slo.id, bucket_of(now - span))
    total = sum(r[2] for r in rows)
    return None if not total else 1 - sum(r[1] for r in rows) / total


def evaluate(slo, cfg, telemetry, now=None, transport=None) -> dict:
    now = now or datetime.now(timezone.utc)
    cache = {}

    def burn(window):
        if window not in cache:
            ratio = failure_ratio(slo, window, cfg, telemetry, now, transport)
            cache[window] = None if ratio is None else ratio / slo.allowed
        return cache[window]
    firing = None
    for long, short, limit, severity in RULES:
        a, b = burn(long), burn(short)
        if firing is None and a is not None and b is not None and a >= limit and b >= limit:
            firing = {"severity": severity, "long": long, "short": short, "limit": limit, "burn_long": round(a, 1), "burn_short": round(b, 1)}
    whole = failure_ratio(slo, f"{slo.window_days}d", cfg, telemetry, now, transport)
    used = None if whole is None else whole / slo.allowed
    state = "unknown" if burn("1h") is None else "burning" if firing else "exhausted" if used is not None and used >= 1 else "healthy"
    return {"checked_at": now.isoformat(), "state": state, "success": None if whole is None else round(100 * (1 - whole), 4),
            "budget_used": None if used is None else round(100 * used, 1), "burn_1h": None if burn("1h") is None else round(burn("1h"), 2), "firing": firing,
            "full_outage_minutes": round(slo.window_days * 1440 * slo.allowed)}


def record_readiness(slos, inventories, telemetry, now) -> int:
    """One check per SLO per collector pass. A workload scaled to zero on purpose is not a failure and not a success."""
    known = {(s["cluster_id"], s["namespace"], w["kind"], w["name"]): w for s in inventories for w in s["workloads"]}
    count = 0
    for slo in slos:
        w = known.get((slo.cluster_id, slo.namespace, slo.kind, slo.workload))
        if slo.source != "readiness" or w is None or not w["replicas"]: continue
        # Losing one of several replicas degrades the service, it does not stop it: count what is actually serving.
        telemetry.add_sli(slo.id, bucket_of(now), min(1.0, w["ready"] / w["replicas"]), 1.0)
        count += 1
    return count


def load(documents) -> list[Slo]:
    return sorted((Slo.model_validate(doc["spec"]) for _, doc in documents.list("slo")), key=lambda s: (s.namespace, s.name))


def run(documents, registry, telemetry, service, now=None, transport=None) -> dict:
    """Evaluate every SLO, keep one history point per hour and open an incident when the budget burns too fast."""
    now = now or datetime.now(timezone.utc)
    burning = failed = 0
    slos = load(documents)
    for slo in slos:
        cfg = registry.clusters.get(slo.cluster_id)
        if cfg is None or not cfg.allows(slo.namespace): continue
        try:
            status = evaluate(slo, cfg, telemetry, now, transport)
        except ClusterError as error:
            failed += 1
            status = {"checked_at": now.isoformat(), "state": "unknown", "error": error.code, "success": None, "budget_used": None, "burn_1h": None, "firing": None,
                      "full_outage_minutes": round(slo.window_days * 1440 * slo.allowed)}

        def store(doc):
            if doc is None: return None
            history = doc.get("history", [])
            if status["budget_used"] is not None and (not history or history[-1]["at"][:13] != now.isoformat()[:13]):
                history = [*history, {"at": now.isoformat(), "budget_used": status["budget_used"]}][-24 * 35:]
            return {**doc, "status": status, "history": history}
        # An SLO deleted during this pass must not come back.
        if documents.get("slo", slo.id) is not None: documents.update("slo", slo.id, store)
        if status["firing"] and slo.alerting:
            burning += 1
            open_incident(slo, status["firing"], service, now)
    return {"slos": len(slos), "burning": burning, "failed": failed}


def open_incident(slo, firing, service, now):
    fingerprint = content_hash(workload_key(slo.cluster_id, slo.namespace, slo.kind, slo.workload))
    summary = (f"SLO '{slo.name}' burns its error budget {firing['burn_long']}x too fast over {firing['long']} and {firing['burn_short']}x over {firing['short']} "
               f"(limit {firing['limit']}x, target {slo.target}% in {slo.window_days} days)")
    evidence = {"pod": {"metadata": {"name": slo.workload, "namespace": slo.namespace}, "source": "slo"}, "events": [], "logs": {}, "logs_unavailable": [],
                "metrics": {"status": "unavailable", "reason": "slo_source"}, "gitops": [], "owner": {"status": "unavailable", "reason": "slo_source", "gitops": []},
                "alert": {"name": "SLO " + slo.name, "severity": firing["severity"], "summary": summary, "description": ""}}
    doc = new_incident(fingerprint=fingerprint, cluster_id=slo.cluster_id, namespace=slo.namespace, pod=slo.workload, workload=(slo.kind, slo.workload),
                       found=[SLO_BURN], evidence=evidence, at=now.isoformat(), severity=firing["severity"])
    doc["held_until"] = (now + HOLD).isoformat()
    return service.save(doc, "slo")[0]


# Request metrics that common proxies and frameworks export: (name, total series, failing series, namespace label, service label)
FAMILIES = (
    ("istio", 'istio_requests_total{reporter="destination"}', 'istio_requests_total{reporter="destination",response_code=~"5.."}', "destination_service_namespace", "destination_service_name"),
    ("ingress-nginx", "nginx_ingress_controller_requests", 'nginx_ingress_controller_requests{status=~"5.."}', "exported_namespace", "exported_service"),
    ("traefik", "traefik_service_requests_total", 'traefik_service_requests_total{code=~"5.."}', "exported_namespace", "exported_service"),
    ("opentelemetry", "http_server_request_duration_seconds_count", 'http_server_request_duration_seconds_count{http_response_status_code=~"5.."}', "namespace", "service"),
    ("http", "http_requests_total", 'http_requests_total{code=~"5.."}', "namespace", "service"),
)


def select(series, extra):
    return series[:-1] + "," + extra + "}" if series.endswith("}") else series + "{" + extra + "}"


def suggest_target(success: float) -> float:
    """The strictest common target the service already meets with room to spare."""
    failure = 100 - success
    return next((t for t in (99.9, 99.5, 99.0, 98.0, 95.0) if failure * 2 <= 100 - t), 90.0)


def propose(cfg, namespaces, inventories, existing, transport=None) -> dict:
    """Suggestions from what is already measured. Nothing is stored until a person adopts one."""
    taken, items, coverage = {(s.namespace, s.workload) for s in existing if s.cluster_id == cfg.id}, [], "prometheus_not_configured"
    if cfg.prometheus_url:
        coverage = "available"
        for name, total, failing, ns_label, svc_label in FAMILIES:
            scope = f'{ns_label}=~"{"|".join(map(re.escape, namespaces))}"'.replace("\\", "\\\\")
            by = f"sum by ({ns_label}, {svc_label})"
            try:
                volume = prom.query(cfg, f"{by}(increase({select(total, scope)}[1d]))", transport)
                errors = {tuple(sorted(l.items())): v for l, v in prom.query(cfg, f"{by}(increase({select(failing, scope)}[1d]))", transport)} if volume else {}
            except ClusterError as error:
                coverage = error.code
                break
            for labels, requests in volume:
                ns, service = labels.get(ns_label, ""), labels.get(svc_label, "")
                if ns not in namespaces or not re.fullmatch(NAME, service) or requests < 100 or (ns, service) in taken: continue
                taken.add((ns, service))
                success = 100 * (1 - min(1.0, errors.get(tuple(sorted(labels.items())), 0.0) / requests))
                exact = f'{ns_label}="{ns}",{svc_label}="{service}"'
                # "or vector(0)": no failing series means no failures. No traffic leaves the result empty, which stays unknown.
                query = f"(sum(rate({select(failing, exact)}[{{window}}])) or vector(0)) / (sum(rate({select(total, exact)}[{{window}}])) > 0)"
                items.append({"id": f"{ns}-{service}-availability"[:80].strip("-"), "name": service, "cluster_id": cfg.id, "namespace": ns, "kind": "Service", "workload": service,
                              "source": "prometheus", "query": query, "target": suggest_target(success), "window_days": 30,
                              "basis": {"metric": name, "requests_24h": round(requests), "success_24h": round(success, 3)}})
    for s in inventories:
        for w in s["workloads"]:
            if w["kind"] in KINDS and w["replicas"] and (s["namespace"], w["name"]) not in taken and s["cluster_id"] == cfg.id:
                items.append({"id": f"{s['namespace']}-{w['name']}-readiness"[:80].strip("-").replace(".", "-"), "name": w["name"], "cluster_id": cfg.id, "namespace": s["namespace"],
                              "kind": w["kind"], "workload": w["name"], "source": "readiness", "query": "", "target": 99.0 if w["replicas"] > 1 else 98.0, "window_days": 30,
                              "basis": {"metric": "readiness", "replicas": w["replicas"]}})
    return {"items": items[:200], "metrics": coverage}
