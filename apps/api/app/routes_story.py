"""The four stages of an incident on one page: detected, analyzed, fixed, verified."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from . import correlate, experience, viewpoints
from .auth import User, require_role
from .clusters import EXTERNAL, visible_scopes
from .deps import get_documents, get_log_store, get_telemetry
from .incident_history import _time
from .inventory import snapshots
from .routes_clusters import get_incident_store, get_registry, incident
from .routes_execution import get_execution_service
from .routes_services import active_incidents
from .services import heatmap, suspects

router = APIRouter(prefix="/api", tags=["incidents"])


def draft(row, change, language_pair) -> dict | None:
    """A lesson to correct and confirm, offered once the fix has held. Nothing is saved until a person agrees."""
    plan, findings = row.get("plan") or {}, (row.get("diagnosis") or {}).get("findings") or []
    fixed = change and change["state"] == "healthy"
    if not fixed and not (row["status"] == "resolved" and row.get("resolution")): return None
    if plan and not plan.get("rejected"): cause, category, source = {k: plan["root_cause"] for k in language_pair}, plan.get("category"), "ai"
    elif findings:
        line = (findings[0].get("facts") or {}).get("log_line")
        cause, category, source = {k: findings[0]["cause"][k] + (f" ({str(line)[:300]})" if line else "") for k in language_pair}, findings[0]["category"], "rules"
    else: return None
    return {"root_cause": cause, "category": category or "unknown", "source": source, "fix": row.get("resolution"), "action": change["action"] if fixed else None}


@router.get("/incidents/{incident_id}/story")
def story(incident_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store), documents=Depends(get_documents),
          logs=Depends(get_log_store), telemetry=Depends(get_telemetry), service=Depends(get_execution_service)):
    row, scopes = incident(incident_id, user, registry, store), visible_scopes(registry, user)
    active, found = active_incidents(store, scopes), snapshots(documents, scopes)
    # A closed incident is compared with what was open while it was, which is no longer known, so it stands alone.
    together = correlate.related(active, found).get(row["id"]) if row["status"] != "resolved" else None
    opened, changes, usage = _time(row.get("opened_at") or row["first_seen"]), None, []
    if row["cluster_id"] != EXTERNAL:
        changes = suspects(telemetry.changes({row["cluster_id"]: {row["namespace"]}}, since=opened - timedelta(hours=2), until=opened + timedelta(minutes=2), limit=100), opened)
        usage = telemetry.pod_usage(row["cluster_id"], row["namespace"], opened - timedelta(hours=1), opened + timedelta(minutes=10), row["workload"]["kind"] + "/" + row["workload"]["name"])
    change = viewpoints.change_of(row, service.approvals.store.list(200), service.store.get)
    return {"stage": viewpoints.stage(row, change), "related": together or {"origin": None, "affected": []}, "change": change,
            "looks": viewpoints.looks(row, changes, found, together, heatmap(found, active, logs, documents, scopes), usage),
            "lesson_draft": draft(row, change, ("vi", "en")) if documents.get(experience.KIND, experience.lesson_id(row)) is None else None}


def changes_of(active, service) -> dict:
    """The newest change of each open incident. Approvals are read once for all of them."""
    recent = service.approvals.store.list(200)
    return {r["id"]: c for r in active if (c := viewpoints.change_of(r, recent, service.store.get))}


def board(active, found, changes=None) -> dict:
    """Open incidents by stage, with the ones that follow from another placed under it."""
    changes = changes or {}
    links = correlate.related(active, found)
    stages = {r["id"]: viewpoints.stage(r, changes.get(r["id"])) for r in active}
    roots = [r["id"] for r in active if not (links.get(r["id"]) or {}).get("origin")]
    return {"stages": stages, "related": links, "problems": len(roots), "counts": {s: sum(stages[i] == s for i in roots) for s in ("analyze", "resolve", "validate")}}


@router.get("/incident-board")
def incident_board(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store), documents=Depends(get_documents), service=Depends(get_execution_service)):
    scopes = visible_scopes(registry, user)
    active = active_incidents(store, scopes)
    return {**board(active, snapshots(documents, scopes), changes_of(active, service)), "at": datetime.now(timezone.utc).isoformat()}
