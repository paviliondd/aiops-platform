from functools import lru_cache
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from .auth import User, require_role
from .clusters import ClusterError, KubeReader, Registry, safe_manifest
from .config import settings
from .deps import get_audit_service, get_llm_gateway
from .incidents import IncidentService, PostgresIncidentStore
from .notifications import get_notifier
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
    return {"items": [c.public() for c in registry.clusters.values() if user.role == "admin" or user.sub in c.subjects]}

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
    allowed = {c.id for c in registry.clusters.values() if user.role == "admin" or user.sub in c.subjects}
    cluster_id=query.cluster_id
    if cluster_id is not None:
        reader_for(cluster_id,user,registry)
        allowed={cluster_id}
    # Namespace scope is enforced even if configuration has narrowed since collection.
    scopes={c.id:set(c.namespaces) for c in registry.clusters.values() if c.id in allowed}
    audit.record(user.username,"incident.history_read","",{'cluster_id':cluster_id,'namespace':query.namespace,'limit':query.limit,'offset':query.offset})
    return store.search(scopes,query)

@router.get("/incidents/{incident_id}")
def incident(incident_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store)):
    row = store.get(incident_id)
    if not row: raise HTTPException(404,detail={"code":"incident_not_found"})
    reader=reader_for(row["cluster_id"],user,registry)
    checked(lambda:reader.namespace(row["namespace"]))
    return history_view(row)

@router.post("/incidents/{incident_id}/analyze")
def analyze(incident_id: str, user: User = Depends(require_role("operator")), registry=Depends(get_registry), store=Depends(get_incident_store), audit=Depends(get_audit_service), gateway=Depends(get_llm_gateway)):
    row = incident(incident_id,user,registry,store)
    return checked(lambda: IncidentService(store,audit).analyze(row["id"],gateway,user.username))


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
