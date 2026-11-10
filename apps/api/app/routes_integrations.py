from datetime import datetime, timezone
import hmac
import hashlib
import json
import os
import uuid
from typing import Literal
from urllib.parse import urlsplit

from aiops_actions import content_hash
from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .approvals import ApprovalError
from .auth import User, require_role
from .clusters import ClusterError
from .config import settings
from .deps import get_approval_service, get_audit_service, get_llm_gateway
from .gitops import targets
from .incidents import SIGNALS
from .notifications import get_notifier
from .routes_clusters import get_incident_store, get_registry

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
            and os.environ.get(settings.gitops_token_env)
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
        "on_call": {"voice_enabled": False, "escalation_enabled": False},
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


class AlertItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(min_length=1, max_length=20)
    annotations: dict[str, str] = Field(default_factory=dict, max_length=10)


class AlertmanagerPayload(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    alerts: list[AlertItem] = Field(min_length=1, max_length=25)


@router.post("/integrations/alertmanager/webhook")
def alertmanager_webhook(
    body: AlertmanagerPayload,
    x_alertmanager_secret: str | None = Header(default=None),
    audit=Depends(get_audit_service),
    registry=Depends(get_registry),
    store=Depends(get_incident_store),
):
    secret = os.environ.get("ALERTMANAGER_WEBHOOK_SECRET", "")
    if len(secret) < 16:
        raise HTTPException(503, detail={"code": "alertmanager_webhook_not_configured"})
    if not x_alertmanager_secret or not hmac.compare_digest(x_alertmanager_secret.encode(), secret.encode()):
        audit.record("alertmanager", "alertmanager.webhook_rejected", "", {"reason": "invalid_secret"})
        raise HTTPException(401, detail={"code": "alertmanager_webhook_unauthorized"})

    now = datetime.now(timezone.utc).isoformat()
    created_ids: list[str] = []
    deduped_ids: list[str] = []

    for alert in body.alerts:
        if alert.status != "firing":
            continue
        cluster_id = scrub_text(alert.labels.get("cluster", "")).strip()
        namespace = scrub_text(alert.labels.get("namespace", "")).strip()
        pod = scrub_text(alert.labels.get("pod", "")).strip()
        reason = scrub_text(alert.labels.get("reason") or alert.labels.get("alertname", "")).strip()
        cfg = registry.clusters.get(cluster_id)
        if cfg is None or namespace not in cfg.namespaces or not pod or reason not in SIGNALS:
            continue
        summary = scrub_text(alert.annotations.get("summary") or alert.annotations.get("description", ""))[:500]
        evidence = {
            "pod": {"metadata": {"name": pod, "namespace": namespace}, "source": "alertmanager_webhook"},
            "events": [{"reason": reason, "message": summary}],
            "logs": {},
            "logs_unavailable": [],
            "metrics": {"status": "unavailable", "reason": "alertmanager_source"},
            "gitops": [],
            "owner": {"status": "unavailable", "reason": "alertmanager_source", "gitops": []},
        }
        fingerprint = content_hash(
            {"source": "alertmanager", "cluster": cluster_id, "namespace": namespace, "pod": pod, "signals": [reason]}
        )
        doc = {
            "id": str(uuid.uuid4()),
            "fingerprint": fingerprint,
            "cluster_id": cluster_id,
            "namespace": namespace,
            "pod": pod,
            "signals": [reason],
            "severity": "critical" if reason == "OOMKilled" else "warning",
            "first_seen": now,
            "last_seen": now,
            "occurrences": 1,
            "evidence": evidence,
            "evidence_hash": content_hash(evidence),
            "analysis_status": "not_started",
            "plan": None,
            "observation": {"state": "observed", "checked_at": now, "changed_at": now},
            "timeline": [{"id": str(uuid.uuid4()), "at": now, "kind": "detected"}],
            "timeline_omitted": 0,
        }
        row, created = store.upsert(doc)
        if created:
            created_ids.append(row["id"])
        else:
            deduped_ids.append(row["id"])

    audit.record(
        "alertmanager",
        "alertmanager.webhook_received",
        "",
        {"created": len(created_ids), "deduplicated": len(deduped_ids)},
    )
    return {"created": created_ids, "deduplicated": deduped_ids}


class ChatOpsDecisionPayload(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    channel: Literal["slack", "teams"]
    actor: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9._@-]+$")
    role: Literal["approver", "admin"]
    approval_id: str = Field(min_length=1, max_length=100)
    decision: Literal["approve", "reject"]
    expected_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(default="", max_length=500)


@router.post("/integrations/chatops/decision")
async def chatops_decision(
    request: Request,
    x_chatops_signature: str | None = Header(default=None),
    approvals=Depends(get_approval_service),
    audit=Depends(get_audit_service),
):
    secret = os.environ.get("CHATOPS_SIGNING_SECRET", "")
    if len(secret) < 16:
        raise HTTPException(503, detail={"code": "chatops_not_configured"})
    raw_body = await request.body()
    expected_sig = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not x_chatops_signature or not hmac.compare_digest(x_chatops_signature.encode(), expected_sig.encode()):
        audit.record("chatops", "chatops.decision_rejected", "", {"reason": "invalid_signature"})
        raise HTTPException(401, detail={"code": "chatops_invalid_signature"})

    try:
        payload = ChatOpsDecisionPayload.model_validate_json(raw_body)
    except Exception:
        raise HTTPException(422, detail={"code": "chatops_payload_invalid"}) from None

    try:
        item = approvals.get(payload.approval_id)
        if item.action_hash != payload.expected_hash:
            raise ApprovalError("hash_mismatch", "Action hash mismatch", 409)
        if payload.decision == "approve":
            updated = approvals.approve(payload.approval_id, user=payload.actor, role=payload.role)
        else:
            updated = approvals.reject(
                payload.approval_id, user=payload.actor, role=payload.role, reason=scrub_text(payload.reason)
            )
    except ApprovalError as error:
        raise HTTPException(error.http_status, detail={"code": error.code}) from None

    audit.record(
        payload.actor,
        f"chatops.{payload.decision}",
        payload.approval_id,
        {"channel": payload.channel, "action_hash": updated.action_hash},
    )
    return {"id": updated.id, "status": updated.status, "action_hash": updated.action_hash}
