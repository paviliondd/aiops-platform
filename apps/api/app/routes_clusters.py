from functools import lru_cache
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from aiops_scrubber import scrub_text
from .auth import User, require_role
from datetime import datetime, timedelta, timezone
from typing import Literal
from . import lifecycle
from .clusters import CLUSTER_WIDE, EXTERNAL, ClusterError, KubeReader, Registry, safe_manifest, seen_by, visible_scopes
from .config import settings
from .deps import get_audit_service, get_documents, get_llm_gateway, get_telemetry
from .incidents import IncidentService, PostgresIncidentStore
from .notifications import get_notifier
from .traces import load_sources
from .incident_history import IncidentQuery,history_view

router = APIRouter(prefix="/api")

@lru_cache
def get_registry():
    return Registry(settings.k8s_clusters)

@lru_cache
def get_incident_store():
    return PostgresIncidentStore(settings.database_url)


def reader_for(cluster_id, user, registry):
    try: return KubeReader(registry.get(cluster_id, user))
    except ClusterError as e: raise HTTPException(e.status, detail={"code": e.code})


def checked(fn):
    try: return fn()
    except ClusterError as e: raise HTTPException(e.status, detail={"code": e.code}) from None

@router.get("/clusters")
def clusters(user: User = Depends(require_role("viewer")), registry=Depends(get_registry)):
    return {"items": [c.public() for c in seen_by(registry, user)]}

@router.get("/clusters/{cluster_id}/pods")
def pods(cluster_id: str, namespace: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), audit=Depends(get_audit_service)):
    reader = reader_for(cluster_id,user,registry)
    audit.record(user.username,"cluster.pods_read",cluster_id,{"namespace":namespace})
    return {"items": checked(lambda: [safe_manifest(p) for p in reader.pods(namespace)])}

@router.get("/clusters/{cluster_id}/logs")
def logs(cluster_id: str, namespace: str, pod: str, container: str, previous: bool = False,
         user: User = Depends(require_role("viewer")), registry=Depends(get_registry), audit=Depends(get_audit_service)):
    reader = reader_for(cluster_id,user,registry)
    audit.record(user.username,"cluster.logs_read",cluster_id,{"namespace":namespace,"pod":pod,"container":container,"previous":previous})
    return {"text": checked(lambda: reader.logs(namespace,pod,container,previous))}

@router.post("/clusters/{cluster_id}/collect")
def collect(cluster_id: str, namespace: str, user: User = Depends(require_role("operator")), registry=Depends(get_registry), store=Depends(get_incident_store), audit=Depends(get_audit_service)):
    reader = reader_for(cluster_id,user,registry)
    return {"items": checked(lambda: IncidentService(store,audit,get_notifier()).collect(reader,namespace,user.username))}

@router.get("/incidents")
def incidents(query: IncidentQuery = Query(),
              user: User = Depends(require_role("viewer")), registry=Depends(get_registry),
              store=Depends(get_incident_store),audit=Depends(get_audit_service)):
    cluster_id=query.cluster_id
    if cluster_id not in (None,EXTERNAL):
        reader_for(cluster_id,user,registry)
    # Namespace scope is enforced even if configuration has narrowed since collection.
    scopes={k:v for k,v in visible_scopes(registry,user).items() if cluster_id in (None,k)}
    audit.record(user.username,"incident.history_read","",{'cluster_id':cluster_id,'namespace':query.namespace,'limit':query.limit,'offset':query.offset})
    return store.search(scopes,query)

@router.get("/incidents/stats")
def incident_stats(days: int = Query(default=30, ge=1, le=365), user: User = Depends(require_role("viewer")),
                   registry=Depends(get_registry), store=Depends(get_incident_store)):
    """Response times from recorded events. A missing value means nothing was measured, not zero."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows, offset = [], 0
    scopes = visible_scopes(registry, user)
    while offset is not None and offset < 2000:
        page = store.search(scopes, IncidentQuery(limit=100, offset=offset))
        fresh = [r for r in page["items"] if r["last_seen"] >= since]
        rows += fresh
        offset = page["next_offset"] if len(fresh) == len(page["items"]) else None

    def summary(key):
        values = sorted(v for v in (lifecycle.durations(r)[key] for r in rows) if v is not None)
        if not values: return {"samples": 0, "mean_seconds": None, "median_seconds": None}
        return {"samples": len(values), "mean_seconds": round(sum(values) / len(values)), "median_seconds": values[len(values) // 2]}
    noisy = {}
    for r in rows:
        name = f"{r['cluster_id']}/{r['namespace']}/{r['workload']['name']}"
        noisy[name] = noisy.get(name, 0) + 1 + r["reopened_count"]
    return {"days": days, "total": len(rows), "by_status": {s: sum(r["status"] == s for r in rows) for s in lifecycle.STATUSES},
            "critical_active": sum(r["severity"] == "critical" and r["status"] != "resolved" for r in rows),
            "acknowledge": summary("time_to_acknowledge_seconds"), "resolve": summary("time_to_resolve_seconds"),
            "auto_resolved": sum(r["resolved_by"] == lifecycle.COLLECTOR for r in rows),
            "noisiest": [{"workload": k, "incidents": n} for k, n in sorted(noisy.items(), key=lambda x: (-x[1], x[0]))[:5]],
            "truncated": offset is not None}


@router.get("/incidents/{incident_id}")
def incident(incident_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store)):
    row = store.get(incident_id)
    if not row: raise HTTPException(404,detail={"code":"incident_not_found"})
    if row["cluster_id"] == EXTERNAL:
        if row["namespace"] not in visible_scopes(registry, user).get(EXTERNAL, ()): raise HTTPException(404, detail={"code": "incident_not_found"})
    elif row["namespace"] == CLUSTER_WIDE:
        # Problems of nodes belong to no namespace. Whoever may see the whole cluster may see them.
        if CLUSTER_WIDE not in visible_scopes(registry, user).get(row["cluster_id"], ()): raise HTTPException(403, detail={"code": "namespace_forbidden"})
    else:
        reader=reader_for(row["cluster_id"],user,registry)
        checked(lambda:reader.namespace(row["namespace"]))
    view = history_view(row)
    return {**view, "durations": lifecycle.durations(view)}


class IncidentAction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    action: Literal["acknowledge", "assign", "resolve", "reopen", "note"]
    text: str = Field(default="", max_length=2000)
    assignee: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._@-]+$")


@router.post("/incidents/{incident_id}/lifecycle")
def change_incident(incident_id: str, body: IncidentAction, user: User = Depends(require_role("operator")), registry=Depends(get_registry),
                    store=Depends(get_incident_store), audit=Depends(get_audit_service), notifier=Depends(get_notifier)):
    before = incident(incident_id, user, registry, store)["status"]
    now, text = datetime.now(timezone.utc), scrub_text(body.text)
    if body.action in ("note", "resolve") and not text:
        # A resolution without a reason is useless to the next person who meets the same incident.
        raise HTTPException(422, detail={"code": "incident_text_required"})
    changes = {"acknowledge": lambda d: lifecycle.acknowledge(d, user.username, now),
               "assign": lambda d: lifecycle.assign(d, user.username, body.assignee, now),
               "resolve": lambda d: lifecycle.resolve(d, user.username, text, now),
               "reopen": lambda d: lifecycle.reopen(d, user.username, now),
               "note": lambda d: lifecycle.add_note(d, user.username, text, now)}
    row = checked(lambda: store.mutate(incident_id, changes[body.action]))
    audit.record(user.username, "incident." + body.action, incident_id, {"assignee": body.assignee} if body.action == "assign" else {})
    if body.action == "resolve" and before != "resolved" and settings.notify_resolved:
        IncidentService(store, audit, notifier).announce(row, "resolved")
    return {**row, "durations": lifecycle.durations(row)}


@router.get("/incidents/{incident_id}/analyses")
def analyses(incident_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store)):
    """Every analysis attempt with the evidence hash, model, tokens and cost it used."""
    incident(incident_id, user, registry, store)
    return {"items": store.list_analyses(incident_id),
            "evidence_versions": [{"at": e["at"], "evidence_hash": e["evidence_hash"]} for e in store.evidence_history(incident_id)]}


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    force: bool = False
    language: Literal["vi", "en"] | None = None


@router.post("/incidents/{incident_id}/analyze")
def analyze(incident_id: str, body: AnalyzeRequest | None = None, user: User = Depends(require_role("operator")), registry=Depends(get_registry), store=Depends(get_incident_store), audit=Depends(get_audit_service), gateway=Depends(get_llm_gateway), documents=Depends(get_documents), telemetry=Depends(get_telemetry)):
    row = incident(incident_id,user,registry,store)
    return checked(lambda: IncidentService(store,audit).analyze(row["id"],gateway,user.username,(body or AnalyzeRequest()).force,(body and body.language) or settings.default_language, documents, telemetry, load_sources(settings.trace_sources)))


class IncidentAskRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=500)


@router.post("/incidents/{incident_id}/ask")
def ask_incident(incident_id: str, body: IncidentAskRequest, response: Response,
                 user: User = Depends(require_role("operator")), registry=Depends(get_registry),
                 store=Depends(get_incident_store), audit=Depends(get_audit_service), gateway=Depends(get_llm_gateway)):
    row = incident(incident_id, user, registry, store)
    response.headers["Cache-Control"] = "private, no-store"
    return checked(lambda: IncidentService(store, audit).investigate(row["id"], body.question, gateway, user.username))


@router.get("/incidents/{incident_id}/timeline")
def timeline(incident_id: str,user: User=Depends(require_role("viewer")),registry=Depends(get_registry),
             store=Depends(get_incident_store),audit=Depends(get_audit_service)):
    row=incident(incident_id,user,registry,store)
    audit.record(user.username,"incident.timeline_read",incident_id,{})
    return {'incident_id':row['id'],'items':sorted(row['timeline'],key=lambda event:event['at']),'omitted':row['timeline_omitted'],
            'observation':row['observation'],'evidence_hash':row['evidence_hash']}
