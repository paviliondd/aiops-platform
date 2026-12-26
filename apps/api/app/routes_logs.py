"""Stored error log patterns: search, trend, mute and analyse."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from .analyzer import analyze_pattern
from .auth import User, require_role
from .clusters import visible_scopes
from .config import settings
from .deps import get_audit_service, get_llm_gateway, get_log_store
from .logscan import pattern_view
from .routes_clusters import get_registry

router = APIRouter(prefix="/api/error-logs", tags=["error-logs"])


def scoped(pattern_id, user, registry, store):
    row = store.get(pattern_id)
    # The same answer for "missing" and "not yours", so ids cannot be probed.
    if row is None or row["namespace"] not in visible_scopes(registry, user).get(row["cluster_id"], ()):
        raise HTTPException(404, detail={"code": "error_pattern_not_found"})
    return row


@router.get("")
def search(cluster_id: str | None = None, namespace: str | None = None, workload: str | None = Query(default=None, max_length=300),
           severity: Literal["error", "fatal"] | None = None, q: str = Query(default="", max_length=200), hours: int = Query(default=24, ge=1, le=720),
           muted: bool = False, limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0, le=10000),
           user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_log_store)):
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    rows, total = store.search(visible_scopes(registry, user), cluster_id=cluster_id, namespace=namespace, workload=workload,
                               severity=severity, q=q.strip(), since=since, muted=muted, limit=limit, offset=offset)
    series = store.series([r["id"] for r in rows], since)
    return {"items": [pattern_view(r, series[r["id"]]) for r in rows], "total": total, "hours": hours,
            "next_offset": offset + limit if offset + limit < total else None, "retention_days": settings.log_retention_days,
            "collection_enabled": settings.log_scan_enabled}


@router.get("/{pattern_id}")
def detail(pattern_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_log_store)):
    row = scoped(pattern_id, user, registry, store)
    return pattern_view(row, store.series([pattern_id], datetime.now(timezone.utc) - timedelta(hours=24))[pattern_id])


class Mute(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    muted: bool


@router.post("/{pattern_id}/mute")
def mute(pattern_id: str, body: Mute, user: User = Depends(require_role("operator")), registry=Depends(get_registry),
         store=Depends(get_log_store), audit=Depends(get_audit_service)):
    scoped(pattern_id, user, registry, store)
    store.set_muted(pattern_id, body.muted)
    audit.record(user.username, "error_pattern." + ("muted" if body.muted else "unmuted"), pattern_id, {})
    return {"id": pattern_id, "muted": body.muted}


class Analyze(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    language: Literal["vi", "en"] | None = None


@router.post("/{pattern_id}/analyze")
def analyze(pattern_id: str, body: Analyze, user: User = Depends(require_role("operator")), registry=Depends(get_registry),
            store=Depends(get_log_store), audit=Depends(get_audit_service), gateway=Depends(get_llm_gateway)):
    row = scoped(pattern_id, user, registry, store)
    return analyze_pattern(store, audit, gateway, row, user.username, body.language or settings.default_language)
