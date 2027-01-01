"""People and messages: on-call, silences, repeated alerts, channels, templates and scheduled reports."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import digest, oncall
from .auth import ROLE_RANK, User, get_local_auth, require_role
from .clusters import covers, visible_scopes
from .config import settings
from .deps import get_audit_service, get_documents
from .noise import FatigueSettings
from .notifications import CHAT_CHANNELS, REQUIRED, TEMPLATE_FIELDS, get_notifier, message, render
from .routes_clusters import get_incident_store, get_registry

router = APIRouter(prefix="/api", tags=["response"])


def now(): return datetime.now(timezone.utc)


def get_accounts(request: Request) -> list[str] | None:
    """Who can sign in. None when the accounts live in another system and their names are not known here."""
    if settings.auth_mode != "local": return None
    auth = request.app.dependency_overrides.get(get_local_auth, get_local_auth)()
    return sorted(u["username"] for u in auth.store.list() if u["status"] == "active" and not u["disabled"])


def must_exist(names, accounts):
    """A name with a typing mistake would be on duty without anybody hearing about it."""
    unknown = sorted({n for n in names if accounts is not None and n not in accounts})
    if unknown: raise HTTPException(422, detail={"code": "person_not_found", "reasons": unknown[:10]})


def contact_view(username, contact, user):
    """Phone numbers and addresses are visible to their owner and administrators only."""
    kinds = [k for k, field in (("telegram", "telegram_chat_id"), ("email", "email"), ("phone", "phone")) if contact.get(field)]
    return {"username": username, "kinds": kinds, "details": contact if user.role == "admin" or user.username == username else None}


@router.get("/oncall")
def read_oncall(user: User = Depends(require_role("viewer")), accounts=Depends(get_accounts), documents=Depends(get_documents), notifier=Depends(get_notifier)):
    at, result = now(), []
    for s in sorted(oncall.load_schedules(documents).values(), key=lambda s: s.name):
        result.append({**s.model_dump(mode="json"), "now": oncall.on_duty(s, at), "upcoming": oncall.upcoming(s, at)})
    contacts = {key: doc for key, doc in documents.list("contact")}
    people = sorted({*contacts, user.username, *(m for s in result for m in s["members"])})
    return {"schedules": result, "policy": oncall.load_policy(documents).model_dump(), "contacts": [contact_view(p, contacts.get(p, {}), user) for p in people],
            "accounts": accounts if ROLE_RANK[user.role] >= ROLE_RANK["operator"] else None,
            "delivery": {"enabled": bool(notifier.enabled and notifier.outbox_enabled), **{k: notifier.configured(v) for k, v in (("telegram", "telegram"), ("email", "email"), ("phone", "twilio"))},
                         "platforms": [k for k in oncall.ONCALL_PLATFORMS if notifier.configured(k)]}}


@router.post("/oncall/schedules")
def save_schedule(body: oncall.Schedule, user: User = Depends(require_role("admin")), accounts=Depends(get_accounts), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    must_exist(body.members, accounts)
    documents.put("schedule", body.id, body.model_dump(mode="json"))
    audit.record(user.username, "oncall.schedule_saved", body.id, {"members": body.members, "shift_days": body.shift_days})
    return body


@router.post("/oncall/schedules/{schedule_id}/delete")
def delete_schedule(schedule_id: str, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    if any(s.kind == "schedule" and s.target == schedule_id for s in oncall.load_policy(documents).steps): raise HTTPException(409, detail={"code": "schedule_in_use"})
    if not documents.delete("schedule", schedule_id): raise HTTPException(404, detail={"code": "schedule_not_found"})
    audit.record(user.username, "oncall.schedule_deleted", schedule_id, {})
    return {"deleted": schedule_id}


class Swap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=oncall.USERNAME)
    start: datetime
    end: datetime


@router.post("/oncall/schedules/{schedule_id}/overrides")
def add_override(schedule_id: str, body: Swap, user: User = Depends(require_role("operator")), accounts=Depends(get_accounts), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    """Anyone on the team may swap a shift; the audit log shows who did."""
    must_exist([body.username], accounts)
    try: item = oncall.Override(id=str(uuid.uuid4()), **body.model_dump())
    except ValueError: raise HTTPException(422, detail={"code": "invalid_period"}) from None
    if documents.get("schedule", schedule_id) is None: raise HTTPException(404, detail={"code": "schedule_not_found"})

    def change(doc):
        current = [o for o in doc["overrides"] if oncall.Override.model_validate(o).end > now()]
        if len(current) >= 100: raise HTTPException(409, detail={"code": "too_many_overrides"})
        return {**doc, "overrides": [*current, item.model_dump(mode="json")]}
    documents.update("schedule", schedule_id, change)
    audit.record(user.username, "oncall.override_added", schedule_id, {"username": body.username, "start": body.start.isoformat(), "end": body.end.isoformat()})
    return item


@router.post("/oncall/schedules/{schedule_id}/overrides/{override_id}/delete")
def delete_override(schedule_id: str, override_id: str, user: User = Depends(require_role("operator")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    if documents.get("schedule", schedule_id) is None: raise HTTPException(404, detail={"code": "schedule_not_found"})
    documents.update("schedule", schedule_id, lambda doc: {**doc, "overrides": [o for o in doc["overrides"] if o["id"] != override_id]})
    audit.record(user.username, "oncall.override_removed", schedule_id, {"override": override_id})
    return {"deleted": override_id}


@router.post("/oncall/policy")
def save_policy(body: oncall.Policy, user: User = Depends(require_role("admin")), accounts=Depends(get_accounts), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    must_exist([s.target for s in body.steps if s.kind == "user"], accounts)
    known = oncall.load_schedules(documents)
    if any(s.kind == "schedule" and s.target not in known for s in body.steps): raise HTTPException(422, detail={"code": "schedule_not_found"})
    body.steps.sort(key=lambda s: s.after_minutes)
    documents.put("settings", "escalation", body.model_dump())
    audit.record(user.username, "oncall.policy_saved", "", {"enabled": body.enabled, "steps": len(body.steps)})
    return body


@router.post("/oncall/contacts/{username}")
def save_contact(username: str, body: oncall.Contact, user: User = Depends(require_role("viewer")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    if not re.fullmatch(oncall.USERNAME, username): raise HTTPException(422, detail={"code": "invalid_username"})
    if username != user.username and user.role != "admin": raise HTTPException(403, detail={"code": "own_contact_only"})
    documents.put("contact", username, body.model_dump())
    # Which details exist, not what they are.
    audit.record(user.username, "oncall.contact_saved", username, {"kinds": contact_view(username, body.model_dump(), user)["kinds"]})
    return contact_view(username, body.model_dump(), user)


@router.post("/oncall/contacts/{username}/test")
def test_contact(username: str, user: User = Depends(require_role("viewer")), documents=Depends(get_documents), notifier=Depends(get_notifier), audit=Depends(get_audit_service)):
    if username != user.username and user.role != "admin": raise HTTPException(403, detail={"code": "own_contact_only"})
    if not notifier.enabled: raise HTTPException(409, detail={"code": "notifications_disabled"})
    contact = documents.get("contact", username) or {}
    row = {"id": "", "event": "test", "severity": "warning", "workload": "Test/test", "namespace": "-", "cluster_id": "-", "signals": []}
    # The test never places a phone call.
    results = [notifier.attempt(f"page:{kind}:{username}", row) for kind, field in (("telegram", "telegram_chat_id"), ("email", "email")) if contact.get(field)]
    audit.record(user.username, "oncall.contact_tested", username, {"results": {r["channel"].split(":")[1]: r["status"] for r in results}})
    return {"results": [{"kind": r["channel"].split(":")[1], "status": r["status"]} for r in results]}


class SilenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    cluster_id: str = Field(max_length=63)
    namespace: str = Field(default="", max_length=63)
    workload: str = Field(default="", max_length=253)
    reason: str = Field(min_length=3, max_length=300)
    start: datetime
    end: datetime

    @model_validator(mode="after")
    def period(self):
        if self.start.tzinfo is None or self.end.tzinfo is None or not self.start < self.end <= self.start + timedelta(days=30): raise ValueError("invalid period")
        if self.workload and not self.namespace: raise ValueError("a workload needs its namespace")
        return self


@router.get("/noise")
def noise(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents)):
    scopes, at = visible_scopes(registry, user), now().isoformat()
    seen = [{"id": key, **doc, "sent": len(doc["sent"])} for key, doc in documents.list("noise") if doc["namespace"] in scopes.get(doc["cluster_id"], ())]
    silences = [{"id": key, **doc, "active": doc["from"] <= at < doc["until"]} for key, doc in documents.list("silence") if covers(scopes, doc["cluster_id"], doc["namespace"]) and doc["until"] > at]
    return {"settings": FatigueSettings.model_validate(documents.get("settings", "fatigue", {})).model_dump(), "silences": silences,
            "items": sorted((n for n in seen if n["total"] > 1 or n["decision"]), key=lambda n: -n["total"])[:200]}


@router.post("/noise/settings")
def save_fatigue(body: FatigueSettings, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    documents.put("settings", "fatigue", body.model_dump())
    audit.record(user.username, "noise.settings_changed", "", body.model_dump())
    return body


class NoiseDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["hold", "send"] | None


@router.post("/noise/items/{fingerprint}")
def decide_noise(fingerprint: str, body: NoiseDecision, user: User = Depends(require_role("operator")), registry=Depends(get_registry), documents=Depends(get_documents),
                 audit=Depends(get_audit_service)):
    doc = documents.get("noise", fingerprint)
    if doc is None or doc["namespace"] not in visible_scopes(registry, user).get(doc["cluster_id"], ()): raise HTTPException(404, detail={"code": "alert_not_found"})
    documents.update("noise", fingerprint, lambda d: {**d, "decision": body.decision, "decided_by": user.username if body.decision else None})
    audit.record(user.username, "noise.decided", doc["incident_id"], {"decision": body.decision})
    return {"id": fingerprint, "decision": body.decision}


@router.post("/silences")
def silence(body: SilenceRequest, user: User = Depends(require_role("operator")), registry=Depends(get_registry), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    scopes = visible_scopes(registry, user)
    if not covers(scopes, body.cluster_id, body.namespace): raise HTTPException(404, detail={"code": "scope_not_found"})
    if not body.namespace and ROLE_RANK.get(user.role or "", 0) < ROLE_RANK["approver"]: raise HTTPException(403, detail={"code": "cluster_silence_needs_approver"})
    key = str(uuid.uuid4())
    doc = {"cluster_id": body.cluster_id, "namespace": body.namespace, "workload": body.workload, "reason": scrub_text(body.reason), "created_by": user.username,
           "from": body.start.astimezone(timezone.utc).isoformat(), "until": body.end.astimezone(timezone.utc).isoformat()}
    documents.put("silence", key, doc)
    audit.record(user.username, "silence.created", key, {k: doc[k] for k in ("cluster_id", "namespace", "workload", "from", "until")})
    return {"id": key, **doc}


@router.post("/silences/{silence_id}/end")
def end_silence(silence_id: str, user: User = Depends(require_role("operator")), registry=Depends(get_registry), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    doc = documents.get("silence", silence_id)
    if doc is None or not covers(visible_scopes(registry, user), doc["cluster_id"], doc["namespace"]): raise HTTPException(404, detail={"code": "silence_not_found"})
    documents.delete("silence", silence_id)
    audit.record(user.username, "silence.ended", silence_id, {})
    return {"ended": silence_id}


SAMPLE = {"id": "sample", "event": "detected", "cluster_id": "production", "namespace": "shop", "pod": "checkout-7d9f", "severity": "critical", "signals": ["CrashLoopBackOff"],
          "workload": "Deployment/checkout", "diagnosis": {"vi": "Không phân giải được tên miền", "en": "A host name could not be resolved"}}


@router.get("/channels")
def channels(user: User = Depends(require_role("admin")), documents=Depends(get_documents), notifier=Depends(get_notifier)):
    return {"enabled": notifier.enabled, "items": notifier.available(), "templates": documents.get("settings", "templates", {}), "fields": TEMPLATE_FIELDS, "default": message(SAMPLE)}


class Template(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(default="", max_length=2000)


def check_channel(kind):
    if kind not in REQUIRED: raise HTTPException(404, detail={"code": "channel_not_found"})


@router.post("/channels/{kind}/preview")
def preview(kind: str, body: Template, _: User = Depends(require_role("admin"))):
    check_channel(kind)
    return {"text": render(body.text, SAMPLE) if body.text.strip() else message(SAMPLE)}


@router.post("/channels/{kind}/template")
def save_template(kind: str, body: Template, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    check_channel(kind)
    unknown = sorted(set(re.findall(r"\{(\w+)\}", body.text)) - set(TEMPLATE_FIELDS))
    if unknown: raise HTTPException(422, detail={"code": "unknown_template_field", "fields": unknown[:10]})
    documents.update("settings", "templates", lambda d: {**{k: v for k, v in d.items() if k != kind}, **({kind: body.text} if body.text.strip() else {})}, {})
    audit.record(user.username, "notification.template_saved", kind, {"custom": bool(body.text.strip())})
    return {"kind": kind}


@router.post("/channels/{kind}/test")
def test_channel(kind: str, user: User = Depends(require_role("admin")), notifier=Depends(get_notifier), audit=Depends(get_audit_service)):
    if kind not in CHAT_CHANNELS or kind not in {c["type"] for c in notifier.channels}: raise HTTPException(404, detail={"code": "channel_not_found"})
    if not notifier.enabled: raise HTTPException(409, detail={"code": "notifications_disabled"})
    result = notifier.attempt(kind, {**SAMPLE, "event": "test"})
    audit.record(user.username, "notification.tested", kind, {"status": result["status"]})
    return result


@router.get("/reports/schedule")
def report_settings(_: User = Depends(require_role("viewer")), documents=Depends(get_documents)):
    return digest.ReportSettings.model_validate(documents.get(*digest.SETTINGS, {}))


@router.post("/reports/schedule")
def save_report(body: digest.ReportSettings, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    documents.put(*digest.SETTINGS, body.model_dump())
    audit.record(user.username, "report.settings_changed", "", {"enabled": body.enabled, "hour": body.hour, "days": body.days})
    return body


@router.get("/reports/preview")
def report_preview(days: Literal["1", "7"] = "1", language: Literal["vi", "en"] = Query(default="vi"), user: User = Depends(require_role("viewer")), registry=Depends(get_registry),
                   store=Depends(get_incident_store), documents=Depends(get_documents)):
    return {"text": digest.build(store, documents, int(days), language, now(), visible_scopes(registry, user))}


class SendReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: Literal[1, 7] = 1
    language: Literal["vi", "en"] = "vi"


@router.post("/reports/send")
def send_report(body: SendReport, user: User = Depends(require_role("admin")), store=Depends(get_incident_store), documents=Depends(get_documents), notifier=Depends(get_notifier),
                audit=Depends(get_audit_service)):
    if not notifier.enabled: raise HTTPException(409, detail={"code": "notifications_disabled"})
    results = notifier.broadcast(digest.build(store, documents, body.days, body.language, now()))
    for r in results: audit.record(user.username, "report." + r["status"], "", {"channel": r["channel"]})
    return {"results": results}
