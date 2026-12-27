"""Lessons from past incidents: confirm, find, rate, share and export them. Also CPU and memory per pod."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from . import experience, usage
from .auth import ROLE_RANK, User, require_role
from .clusters import visible_scopes
from .deps import get_audit_service, get_documents, get_telemetry
from .routes_clusters import get_incident_store, get_registry, incident

router = APIRouter(prefix="/api", tags=["memory"])
ID = r"^[0-9a-f]{32}$"


def rank_of(user): return ROLE_RANK.get(user.role or "", 0)


def readable_lesson(key, user, registry, documents):
    doc, scopes = documents.get(experience.KIND, key), visible_scopes(registry, user)
    if doc is None or not experience.readable(doc, scopes): raise HTTPException(404, detail={"code": "lesson_not_found"})
    return doc, scopes


def owned_lesson(key, user, registry, documents):
    """Changing a lesson needs access to the namespace it came from; reading a shared one is not enough."""
    doc, scopes = readable_lesson(key, user, registry, documents)
    if doc["namespace"] not in scopes.get(doc["cluster_id"], ()): raise HTTPException(404, detail={"code": "lesson_not_found"})
    return doc, scopes


@router.get("/incidents/{incident_id}/similar")
def similar(incident_id: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), store=Depends(get_incident_store), documents=Depends(get_documents)):
    row, scopes = incident(incident_id, user, registry, store), visible_scopes(registry, user)
    own = documents.get(experience.KIND, experience.lesson_id(row))
    known = row.get("known_lesson") or {}
    current = known.get("id") if known.get("opened_at") == experience.opened_at(row) else None
    return {"lesson": experience.view(own, scopes) if own else None, "ai_skipped": bool(current) and row["analysis_status"] == "not_started",
            "items": [{"lesson": experience.view(m["lesson"], scopes), "score": m["score"], "strong": m["strong"], "why": m["why"], "same_incident": m["lesson"]["incident_id"] == incident_id,
                       "my_vote": (m["lesson"]["votes"].get(incident_id) or {}).get("useful")} for m in experience.similar(documents, row, scopes)]}


@router.post("/incidents/{incident_id}/lesson")
def confirm(incident_id: str, body: experience.Confirmation, user: User = Depends(require_role("operator")), registry=Depends(get_registry), store=Depends(get_incident_store),
            documents=Depends(get_documents), audit=Depends(get_audit_service)):
    row = incident(incident_id, user, registry, store)
    if body.shared and rank_of(user) < ROLE_RANK["approver"]: raise HTTPException(403, detail={"code": "sharing_needs_approver"})
    lesson = experience.remember(documents, row, body, user.username)
    audit.record(user.username, "lesson.confirmed", lesson["id"], {"incident_id": incident_id, "category": body.category, "ai_verdict": body.ai_verdict, "shared": body.shared, "revision": lesson["revision"]})
    return experience.view(lesson, visible_scopes(registry, user))


class Vote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    incident_id: str = Field(max_length=64)
    useful: bool


@router.post("/lessons/{key}/vote")
def vote(key: str, body: Vote, user: User = Depends(require_role("operator")), registry=Depends(get_registry), store=Depends(get_incident_store), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    _, scopes = readable_lesson(key, user, registry, documents)
    incident(body.incident_id, user, registry, store)
    lesson = experience.vote(documents, key, body.incident_id, user.username, body.useful)
    audit.record(user.username, "lesson.voted", key, {"incident_id": body.incident_id, "useful": body.useful})
    return experience.view(lesson, scopes)


class LessonState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    shared: bool


@router.post("/lessons/{key}/state")
def change_state(key: str, body: LessonState, user: User = Depends(require_role("approver")), registry=Depends(get_registry), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    _, scopes = owned_lesson(key, user, registry, documents)
    lesson = documents.update(experience.KIND, key, lambda d: {**d, "enabled": body.enabled, "shared": body.shared})
    audit.record(user.username, "lesson.state_changed", key, body.model_dump())
    return experience.view(lesson, scopes)


@router.post("/lessons/{key}/delete")
def delete(key: str, user: User = Depends(require_role("admin")), registry=Depends(get_registry), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    owned_lesson(key, user, registry, documents)
    documents.delete(experience.KIND, key)
    audit.record(user.username, "lesson.deleted", key, {})
    return {"deleted": key}


@router.get("/lessons")
def lessons(q: str = Query(default="", max_length=200), limit: int = Query(default=50, ge=1, le=200), user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents)):
    scopes = visible_scopes(registry, user)
    found = experience.recent_first(doc for _, doc in documents.list(experience.KIND, experience.LIMIT) if experience.readable(doc, scopes))
    views, needle = [experience.view(d, scopes) for d in found], q.strip().casefold()
    views = [v for v in views if needle in " ".join(str(v[k]) for k in ("root_cause", "fix", "workload", "namespace", "category") if v[k]).casefold()]
    return {"items": views[:limit], "matched": len(views), "total": len(found), "quality": experience.quality(found), "settings": experience.load_settings(documents).model_dump()}


@router.post("/memory/settings")
def save_settings(body: experience.MemorySettings, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    documents.put(*experience.SETTINGS, body.model_dump())
    audit.record(user.username, "memory.settings_changed", "", body.model_dump())
    return body


@router.get("/memory/training-set")
def training_set(user: User = Depends(require_role("admin")), registry=Depends(get_registry), store=Depends(get_incident_store), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    """Chat examples as JSON lines for fine-tuning an open model. Only namespaces the administrator may read are included."""
    scopes = visible_scopes(registry, user)
    mine = [doc for _, doc in documents.list(experience.KIND, experience.LIMIT) if doc["namespace"] in scopes.get(doc["cluster_id"], ())]

    def evidence_of(lesson):
        return next((e["evidence"] for e in store.evidence_history(lesson["incident_id"]) if e["evidence_hash"] == lesson["evidence_hash"]), None)
    rows, skipped = experience.training_set(mine, evidence_of)
    audit.record(user.username, "memory.training_set_exported", "", {"examples": len(rows), **skipped})
    return Response("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), media_type="application/x-ndjson",
                    headers={"Cache-Control": "private, no-store", "Content-Disposition": 'attachment; filename="aiops-training-set.jsonl"', "X-Examples": str(len(rows)),
                             **{"X-Skipped-" + k.replace("_", "-").title(): str(v) for k, v in skipped.items()}})


@router.get("/usage/pods")
def pod_usage(cluster_id: str = Query(max_length=63), namespace: str = Query(max_length=63), hours: int = Query(default=6, ge=1, le=336), workload: str | None = Query(default=None, max_length=320),
              pod: str | None = Query(default=None, max_length=253), around: datetime | None = None, user: User = Depends(require_role("viewer")), registry=Depends(get_registry), telemetry=Depends(get_telemetry)):
    """around: centre the period on a moment, such as the start of an incident, instead of ending now."""
    if namespace not in visible_scopes(registry, user).get(cluster_id, ()): raise HTTPException(404, detail={"code": "scope_not_found"})
    now = datetime.now(timezone.utc)
    if around is not None and around.tzinfo is None: raise HTTPException(422, detail={"code": "invalid_period"})
    end = min(now, around + timedelta(hours=hours) / 2) if around else now
    rows = telemetry.pod_usage(cluster_id, namespace, end - timedelta(hours=hours), end, workload, pod)
    # One pod or one workload is drawn large, so it gets every step.
    return {"hours": hours, "from": (end - timedelta(hours=hours)).isoformat(), "until": end.isoformat(), **usage.report(rows, now, 600 if pod or workload else usage.SPARK)}
