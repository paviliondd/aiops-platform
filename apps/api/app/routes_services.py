"""Services, topology, changes and the learning agent."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from . import correlate, suspects
from .auth import User, require_role
from .clusters import visible_scopes
from .deps import get_audit_service, get_documents, get_log_store, get_telemetry
from .incident_history import IncidentQuery, _time
from .inventory import snapshots
from .learning import HISTORY, KIND as DETECTION, SETTINGS, AgentSettings, baseline, load_settings, pattern_status
from .logscan import pattern_view
from .routes_clusters import get_incident_store, get_registry, incident
from .routes_logs import scoped
from .services import change_view, heatmap, topology
from .version import VERSION

router = APIRouter(prefix="/api", tags=["services"])


@router.get("/version")
def version(_: User = Depends(require_role("viewer"))):
    return {"version": VERSION}


def active_incidents(incidents, scopes):
    return incidents.search(scopes, IncidentQuery(status="active", limit=100))["items"]


@router.get("/services")
def services(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), incidents=Depends(get_incident_store),
             logs=Depends(get_log_store), documents=Depends(get_documents)):
    scopes = visible_scopes(registry, user)
    found = snapshots(documents, scopes)
    items = heatmap(found, active_incidents(incidents, scopes), logs, documents, scopes)
    return {"items": items[:1000], "total": len(items), "updated_at": max((s["at"] for s in found), default=None)}


@router.get("/services/detail")
def service_detail(cluster_id: str, namespace: str, workload: str = Query(max_length=320), user: User = Depends(require_role("viewer")), registry=Depends(get_registry),
                   incidents=Depends(get_incident_store), logs=Depends(get_log_store), documents=Depends(get_documents), telemetry=Depends(get_telemetry)):
    scopes, now = visible_scopes(registry, user), datetime.now(timezone.utc)
    kind, _, name = workload.partition("/")
    if namespace not in scopes.get(cluster_id, ()): raise HTTPException(404, detail={"code": "service_not_found"})
    row = next((r for r in heatmap(snapshots(documents, scopes), active_incidents(incidents, scopes), logs, documents, scopes, now)
                if (r["cluster_id"], r["namespace"], r["kind"], r["name"]) == (cluster_id, namespace, kind, name)), None)
    if row is None: raise HTTPException(404, detail={"code": "service_not_found"})
    patterns, _ = logs.search(scopes, cluster_id=cluster_id, namespace=namespace, workload=workload, since=now - timedelta(hours=24), limit=10)
    settings = load_settings(documents)
    slos = [doc for _, doc in documents.list("slo") if (doc["spec"]["cluster_id"], doc["spec"]["namespace"], doc["spec"]["workload"]) == (cluster_id, namespace, name)]
    return {**row, "changes": [change_view(c) for c in telemetry.changes(scopes, cluster_id=cluster_id, namespace=namespace, workload=workload, since=now - timedelta(days=7), limit=30)],
            "patterns": [pattern_view(p) | {"analysis": None, "learning": pattern_status(p, settings)} for p in patterns],
            "slos": [{"id": d["spec"]["id"], "name": d["spec"]["name"], "target": d["spec"]["target"], "status": d.get("status")} for d in slos]}


@router.get("/topology")
def map_namespace(cluster_id: str, namespace: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), incidents=Depends(get_incident_store),
                  logs=Depends(get_log_store), documents=Depends(get_documents)):
    scopes = visible_scopes(registry, user)
    snapshot = documents.get("inventory", f"{cluster_id}/{namespace}") if namespace in scopes.get(cluster_id, ()) else None
    if snapshot is None: raise HTTPException(404, detail={"code": "inventory_not_ready"})
    return topology(snapshot, heatmap([snapshot], active_incidents(incidents, scopes), logs, documents, scopes))


@router.get("/changes")
def changes(cluster_id: str | None = None, namespace: str | None = None, workload: str | None = Query(default=None, max_length=320), hours: int = Query(default=24, ge=1, le=840),
            limit: int = Query(default=200, ge=1, le=500), user: User = Depends(require_role("viewer")), registry=Depends(get_registry), incidents=Depends(get_incident_store),
            telemetry=Depends(get_telemetry)):
    """The change feed with the incidents of the same period, so both can be drawn on one time axis."""
    scopes, since = visible_scopes(registry, user), datetime.now(timezone.utc) - timedelta(hours=hours)
    rows = telemetry.changes(scopes, cluster_id=cluster_id, namespace=namespace, workload=workload, since=since, limit=limit)
    found = incidents.search({k: v for k, v in scopes.items() if cluster_id in (None, k)}, IncidentQuery(namespace=namespace, limit=100))["items"]
    problems = [{"id": r["id"], "namespace": r["namespace"], "workload": r["workload"]["kind"] + "/" + r["workload"]["name"], "severity": r["severity"], "status": r["status"],
                 "at": r.get("opened_at") or r["first_seen"], "resolved_at": r["resolved_at"]} for r in found]
    problems = [p for p in problems if p["at"] >= since.isoformat() and workload in (None, p["workload"])]
    return {"items": [change_view(r) for r in rows], "incidents": problems, "since": since.isoformat(), "truncated": len(rows) == limit}


@router.get("/incidents/{incident_id}/suspects")
def incident_suspects(incident_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store), telemetry=Depends(get_telemetry), documents=Depends(get_documents)):
    """Changes shortly before the incident opened, most likely cause first."""
    row = incident(incident_id, user, registry, store)
    scopes = visible_scopes(registry, user); found = snapshots(documents, scopes)
    links = correlate.related(active_incidents(store, scopes), found).get(row["id"]) if row["status"] != "resolved" else None
    return {"items": suspects.of_incident(row, scopes, telemetry, found, correlate.origin_of(links, row), documents) or []}


@router.get("/agent")
def agent(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), logs=Depends(get_log_store), documents=Depends(get_documents)):
    scopes, settings = visible_scopes(registry, user), load_settings(documents)
    found = [{"id": key, **doc} for key, doc in documents.list(DETECTION) if doc["namespace"] in scopes.get(doc["cluster_id"], ())]
    patterns, total = logs.search(scopes, limit=200)
    return {"settings": settings.model_dump(), "detections": found[:200], "patterns": {"total": total, "sampled": len(patterns),
            "known": sum(pattern_status(p, settings) == "known" for p in patterns)}}


@router.post("/agent/settings")
def save_agent(body: AgentSettings, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    before = load_settings(documents).mode
    documents.put(*SETTINGS, body.model_dump())
    audit.record(user.username, "agent.settings_changed", "", {"mode": body.mode, "previous_mode": before})
    return body


class Known(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    decision: Literal["known", "watch", "auto"]


@router.post("/error-logs/{pattern_id}/learning")
def decide(pattern_id: str, body: Known, user: User = Depends(require_role("operator")), registry=Depends(get_registry), logs=Depends(get_log_store),
           documents=Depends(get_documents), audit=Depends(get_audit_service)):
    scoped(pattern_id, user, registry, logs)
    logs.set_known(pattern_id, {"known": True, "watch": False, "auto": None}[body.decision])
    for verdict in ("new",) if body.decision == "known" else (): documents.delete(DETECTION, f"{pattern_id}:{verdict}")
    audit.record(user.username, "error_pattern.learning_" + body.decision, pattern_id, {})
    return {"id": pattern_id, "decision": body.decision}


@router.get("/error-logs/{pattern_id}/baseline")
def usual(pattern_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), logs=Depends(get_log_store), documents=Depends(get_documents)):
    row, now = scoped(pattern_id, user, registry, logs), datetime.now(timezone.utc)
    return {"status": pattern_status(row, load_settings(documents)), "decided_by_person": row.get("known") is not None,
            **baseline(logs.series([pattern_id], now - HISTORY)[pattern_id], row["first_seen"], now)}
