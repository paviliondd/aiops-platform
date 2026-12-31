import hmac
import hashlib
import json
import time
from typing import Literal
from urllib.parse import urlsplit

from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .approvals import ApprovalError
from .auth import User, account_user, get_local_auth, require_role
from .clusters import ClusterError, check_document
from .config import settings
from .deps import get_approval_service, get_audit_service, get_documents, get_llm_gateway
from .gitops import targets
from .intake import AlertmanagerPayload, receive
from .notifications import get_notifier
from .routes_clusters import get_incident_store, get_registry
from .runtime_env import ENV

router = APIRouter(prefix="/api")


@router.get("/integrations/status")
def status(
    user: User = Depends(require_role("admin")),
    audit=Depends(get_audit_service),
    gateway=Depends(get_llm_gateway),
):
    audit.record(user.username, "integrations.status_read", "", {})
    try:
        origin = urlsplit(settings.public_url)
        ready = bool(
            settings.gitops_repository
            and targets(settings.gitops_targets)
            and ENV.get(settings.gitops_token_env)
            and origin.scheme == "https"
            and origin.hostname
            and not origin.username
            and not origin.password
            and origin.path in ("", "/")
            and not origin.query
            and not origin.fragment
        )
    except (ClusterError, ValueError):
        ready = False
    return {
        "llm": gateway.status(),
        "notifications": get_notifier().status(),
        "gitops": {
            "repository": settings.gitops_repository or None,
            "pr_execution_enabled": ready,
            "live_verified": False,
        },
        "on_call": {"voice_enabled": False, "escalation_enabled": bool(settings.escalate_minutes and settings.notification_outbox_enabled)},
        "alertmanager": {"configured": len(ENV.get("ALERTMANAGER_WEBHOOK_SECRET", "")) >= 16},
        "chatops": {"configured": len(ENV.get("CHATOPS_SIGNING_SECRET", "")) >= 16 and settings.chatops_identities.strip() not in ("", "{}")},
    }


@router.get("/notifications/outbox")
def outbox_status(user: User = Depends(require_role("admin")), audit=Depends(get_audit_service)):
    from .routes_clusters import get_incident_store

    audit.record(user.username, "notification.outbox_status_read", "", {})
    try:
        return {
            "enabled": settings.notification_outbox_enabled,
            "counts": get_incident_store().outbox.counts(),
            "max_attempts": 3,
            "ambiguous_delivery": "unknown_no_retry",
            "acknowledgement_enabled": False,
            "voice_enabled": False,
        }
    except Exception:
        raise HTTPException(503, detail={"code": "notification_outbox_unavailable"}) from None


@router.post("/integrations/alertmanager/webhook")
def alertmanager_webhook(
    body: AlertmanagerPayload,
    x_alertmanager_secret: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    audit=Depends(get_audit_service),
    registry=Depends(get_registry),
    store=Depends(get_incident_store),
):
    """Accept any alert that names a watched namespace and a pod or workload: 5xx rate, latency, disk, SLO burn..."""
    secret = ENV.get("ALERTMANAGER_WEBHOOK_SECRET", "")
    if len(secret) < 16:
        raise HTTPException(503, detail={"code": "alertmanager_webhook_not_configured"})
    # Alertmanager itself can only send standard credentials: http_config.authorization.
    given = x_alertmanager_secret or (authorization or "").removeprefix("Bearer ")
    if not given or not hmac.compare_digest(given.encode(), secret.encode()):
        audit.record("alertmanager", "alertmanager.webhook_rejected", "", {"reason": "invalid_secret"})
        raise HTTPException(401, detail={"code": "alertmanager_webhook_unauthorized"})

    return receive(body.alerts, "alertmanager", registry, store, audit, get_notifier())


class ChatOpsDecisionPayload(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    channel: Literal["slack", "teams", "telegram"]
    # The immutable user id assigned by the chat provider. Names and roles are never accepted from the message.
    sender_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._:@-]+$")
    approval_id: str = Field(min_length=1, max_length=100)
    decision: Literal["approve", "reject"]
    expected_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(default="", max_length=500)


class ChatIdentity(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    username: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9._@-]+$")
    role: Literal["approver", "admin"]


REPLAY_WINDOW = 300


def chat_identities(raw: str) -> dict[str, ChatIdentity]:
    try:
        return {key: ChatIdentity.model_validate(value) for key, value in json.loads(raw).items()}
    except (ValueError, AttributeError):
        raise HTTPException(503, detail={"code": "chatops_identities_invalid"}) from None


def local_account(username, documents):
    """The built-in account behind a chat identity. A disabled one must not keep deciding from a chat; None when accounts live elsewhere."""
    if settings.auth_mode != "local": return None
    row = get_local_auth().store.get(username)
    if row is None or row["disabled"] or row["status"] != "active": raise HTTPException(403, detail={"code": "chatops_unknown_identity"})
    return account_user(row, lambda: documents)


@router.post("/integrations/chatops/decision")
async def chatops_decision(
    request: Request,
    x_chatops_signature: str | None = Header(default=None),
    x_chatops_timestamp: str | None = Header(default=None),
    approvals=Depends(get_approval_service),
    audit=Depends(get_audit_service),
    documents=Depends(get_documents),
):
    secret = ENV.get("CHATOPS_SIGNING_SECRET", "")
    identities = chat_identities(settings.chatops_identities)
    if len(secret) < 16 or not identities:
        raise HTTPException(503, detail={"code": "chatops_not_configured"})
    raw_body = await request.body()
    stamp = x_chatops_timestamp or ""
    expected_sig = "sha256=" + hmac.new(secret.encode(), stamp.encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    if not x_chatops_signature or not hmac.compare_digest(x_chatops_signature.encode(), expected_sig.encode()):
        audit.record("chatops", "chatops.decision_rejected", "", {"reason": "invalid_signature"})
        raise HTTPException(401, detail={"code": "chatops_invalid_signature"})
    if not stamp.isascii() or not stamp.isdigit() or abs(time.time() - int(stamp)) > REPLAY_WINDOW:
        audit.record("chatops", "chatops.decision_rejected", "", {"reason": "stale_timestamp"})
        raise HTTPException(401, detail={"code": "chatops_stale_request"})

    try:
        payload = ChatOpsDecisionPayload.model_validate_json(raw_body)
    except Exception:
        raise HTTPException(422, detail={"code": "chatops_payload_invalid"}) from None
    person = identities.get(f"{payload.channel}:{payload.sender_id}")
    if person is None:
        audit.record("chatops", "chatops.decision_rejected", payload.approval_id, {"reason": "unknown_identity", "channel": payload.channel})
        raise HTTPException(403, detail={"code": "chatops_unknown_identity"})

    account = local_account(person.username, documents)
    role = account.role if account is not None else person.role
    try:
        item = approvals.get(payload.approval_id)
        if account is not None: check_document(get_registry(), account, item.doc())
        if item.action_hash != payload.expected_hash:
            raise ApprovalError("hash_mismatch", "Action hash mismatch", 409)
        if payload.decision == "approve":
            updated = approvals.approve(payload.approval_id, user=person.username, role=role)
        else:
            updated = approvals.reject(
                payload.approval_id, user=person.username, role=role, reason=scrub_text(payload.reason)
            )
    except (ApprovalError, ClusterError) as error:
        raise HTTPException(getattr(error, "http_status", None) or error.status, detail={"code": error.code}) from None

    audit.record(
        person.username,
        f"chatops.{payload.decision}",
        payload.approval_id,
        {"channel": payload.channel, "action_hash": updated.action_hash},
    )
    return {"id": updated.id, "status": updated.status, "action_hash": updated.action_hash}
