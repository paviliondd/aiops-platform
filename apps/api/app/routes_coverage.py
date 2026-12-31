"""What AIOps can read, the AWS accounts it watches and the failed requests of an incident."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from . import aws_setup, aws_watch, coverage, traces
from .auth import User, require_role
from .clusters import EXTERNAL, visible_scopes
from .config import settings
from .deps import get_documents, get_status_store, get_telemetry
from .inventory import snapshots
from .routes_clusters import get_incident_store, get_registry, incident
from .services import change_view

router = APIRouter(prefix="/api", tags=["coverage"])


@router.get("/coverage")
def what_is_read(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents), heartbeats=Depends(get_status_store)):
    """Every source with its state. Built from stored notes, so it never contacts a cluster or an account."""
    now = datetime.now(timezone.utc)
    return coverage.report(coverage.items_for(visible_scopes(registry, user), registry, documents, heartbeats.all(), now), now)


def everything(user, registry):
    if EXTERNAL not in visible_scopes(registry, user): raise HTTPException(403, detail={"code": "aws_needs_every_cluster"})


@router.get("/aws")
def accounts(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents)):
    everything(user, registry)
    items = []
    for a in aws_watch.load_accounts(settings.aws_accounts):
        found = documents.get(aws_watch.KIND, a.id)
        nodes = {n.get("instance"): {"cluster_id": key, "node": n["name"]} for key, doc in documents.list("resources") for n in doc["nodes"] if n.get("instance")}
        items.append({"id": a.id, "account_id": a.account_id, "regions": a.regions, "at": None, "read_at": None, "error": None, "coverage": {}, "resources": [], "findings": [], "truncated": False,
                      **{k: v for k, v in (found or {}).items() if k != "cursors"}, "nodes": {k: v for k, v in nodes.items() if any(r["id"] == k for r in (found or {}).get("resources", []))}})
    return {"items": items, "policy": aws_watch.policy()}


@router.post("/aws/setup")
def setup(body: aws_setup.Setup, _: User = Depends(require_role("viewer"))):
    """The documents and commands for this account, each with its place in AWS. Nothing is stored and AWS is not contacted."""
    return aws_setup.guide(body)


@router.get("/aws/changes")
def changes(hours: int = Query(default=24, ge=1, le=840), user: User = Depends(require_role("viewer")), registry=Depends(get_registry), telemetry=Depends(get_telemetry)):
    everything(user, registry)
    scope = {f"aws:{a.id}": set(a.regions) for a in aws_watch.load_accounts(settings.aws_accounts)}
    rows = telemetry.changes(scope, since=datetime.now(timezone.utc) - timedelta(hours=hours), limit=300) if scope else []
    return {"items": [change_view(r) for r in rows], "truncated": len(rows) == 300}


@router.get("/incidents/{incident_id}/traces")
def failed_requests(incident_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store), documents=Depends(get_documents)):
    row = incident(incident_id, user, registry, store)
    return traces.around(row, traces.load_sources(settings.trace_sources), snapshots(documents, visible_scopes(registry, user)))
