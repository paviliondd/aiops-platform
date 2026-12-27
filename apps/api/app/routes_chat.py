"""Saved conversations with the read-only assistant. A thread is visible to its owner only."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal

from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .auth import User, require_role
from .chat import Toolbox, ask
from .config import settings
from .deps import get_audit_service, get_documents, get_llm_gateway, get_log_store, get_telemetry
from .llm import LLMError
from .routes_clusters import get_incident_store, get_registry

router = APIRouter(prefix="/api/chat", tags=["chat"])
MAX_MESSAGES = 40


class Question(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=1000)
    thread_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    language: Literal["vi", "en"] | None = None


def owned(documents, thread_id, user):
    doc = documents.get("chat", thread_id)
    if doc is None or doc["owner"] != user.sub: raise HTTPException(404, detail={"code": "thread_not_found"})
    return doc


@router.get("/threads")
def threads(user: User = Depends(require_role("operator")), documents=Depends(get_documents), gateway=Depends(get_llm_gateway)):
    mine = [{"id": key, "title": doc["title"], "updated_at": doc["updated_at"]} for key, doc in documents.list("chat", 5000) if doc["owner"] == user.sub]
    return {"items": mine[:50], "available": gateway.available(), "configured": bool(gateway.providers), "tools": Toolbox.TOOLS}


@router.get("/threads/{thread_id}")
def thread(thread_id: str, user: User = Depends(require_role("operator")), documents=Depends(get_documents)):
    return {"id": thread_id, **{k: v for k, v in owned(documents, thread_id, user).items() if k != "owner"}}


@router.post("/threads/{thread_id}/delete")
def delete(thread_id: str, user: User = Depends(require_role("operator")), documents=Depends(get_documents)):
    owned(documents, thread_id, user)
    documents.delete("chat", thread_id)
    return {"deleted": thread_id}


@router.post("")
def question(body: Question, response: Response, user: User = Depends(require_role("operator")), registry=Depends(get_registry), incidents=Depends(get_incident_store), logs=Depends(get_log_store),
             documents=Depends(get_documents), telemetry=Depends(get_telemetry), gateway=Depends(get_llm_gateway), audit=Depends(get_audit_service)):
    if scrub_text(body.question) != body.question: raise HTTPException(422, detail={"code": "incident_question_sensitive"})
    doc = owned(documents, body.thread_id, user) if body.thread_id else {"owner": user.sub, "title": body.question[:80], "messages": [], "updated_at": ""}
    if len(doc["messages"]) >= MAX_MESSAGES: raise HTTPException(409, detail={"code": "thread_full"})
    response.headers["Cache-Control"] = "private, no-store"
    toolbox = Toolbox(user, registry, incidents, logs, documents, telemetry)
    try:
        result = ask(body.question, doc["messages"], toolbox, gateway, user.username, body.language or settings.default_language)
    except LLMError as error:
        audit.record(user.username, "chat.failed", body.thread_id or "", {"code": error.code})
        raise HTTPException(error.http_status, detail={"code": "llm_" + error.code}) from None
    at, key = datetime.now(timezone.utc).isoformat(), body.thread_id or str(uuid.uuid4())
    reply = {"role": "assistant", "text": result["answer"], "at": at, **{k: result[k] for k in ("sources", "unsure", "steps", "model", "cost_usd")}}
    doc = {**doc, "messages": [*doc["messages"], {"role": "user", "text": body.question, "at": at}, reply], "updated_at": at}
    documents.put("chat", key, doc)
    audit.record(user.username, "chat.answered", key, {"tools": [s["tool"] for s in result["steps"]], "model": result["model"]})
    return {"id": key, "title": doc["title"], "messages": doc["messages"], "updated_at": at}
