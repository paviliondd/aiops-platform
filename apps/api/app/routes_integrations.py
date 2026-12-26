from datetime import datetime, timedelta, timezone
import hmac
import hashlib
import json
import os
import re
import time
from typing import Literal
from urllib.parse import urlsplit

from aiops_actions import content_hash
from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .approvals import ApprovalError
from .auth import User, require_role
from .clusters import NAME, ClusterError, KubeReader
from .config import settings
from .deps import get_approval_service, get_audit_service, get_llm_gateway
from .gitops import targets
from .incident_history import observe
from .incidents import ALERT, POD_SIGNALS, IncidentService, new_incident
from .notifications import get_notifier
from .routes_clusters import get_incident_store, get_registry
from .workloads import workload_key, workload_of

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
        "on_call": {"voice_enabled": False, "escalation_enabled": bool(settings.escalate_minutes and settings.notification_outbox_enabled)},
        "alertmanager": {"configured": len(os.environ.get("ALERTMANAGER_WEBHOOK_SECRET", "")) >= 16},
        "chatops": {"configured": len(os.environ.get("CHATOPS_SIGNING_SECRET", "")) >= 16 and settings.chatops_identities.strip() not in ("", "{}")},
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
    # Alertmanager adds fields between versions; unknown ones are dropped, not stored.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(min_length=1, max_length=64)
    annotations: dict[str, str] = Field(default_factory=dict, max_length=32)


class AlertmanagerPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    alerts: list[AlertItem] = Field(min_length=1, max_length=100)


WORKLOAD_LABELS = (("deployment", "Deployment"), ("statefulset", "StatefulSet"), ("daemonset", "DaemonSet"), ("cronjob", "CronJob"),
                   ("job_name", "Job"), ("service", "Service"), ("persistentvolumeclaim", "PersistentVolumeClaim"))
ALERT_HOLD = timedelta(hours=5)  # longer than Alertmanager's default 4 hour repeat interval


def _alert_target(alert, cfg, namespace, pods):
    """Return (pod name, (kind, name)) so the alert joins the incident the collector already has for that workload."""
    pod = alert.labels.get("pod", "").strip()
    if re.fullmatch(NAME, pod or ""):
        if pod not in pods:
            try:
                pods[pod] = workload_of(KubeReader(cfg).pod(namespace, pod))
            except ClusterError:
                pods[pod] = ("Pod", pod)
        return pod, pods[pod]
    for label, kind in WORKLOAD_LABELS:
        name = alert.labels.get(label, "").strip()
        if re.fullmatch(NAME, name or ""):
            return name, (kind, name)
    return None, None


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
    secret = os.environ.get("ALERTMANAGER_WEBHOOK_SECRET", "")
    if len(secret) < 16:
        raise HTTPException(503, detail={"code": "alertmanager_webhook_not_configured"})
    # Alertmanager itself can only send standard credentials: http_config.authorization.
    given = x_alertmanager_secret or (authorization or "").removeprefix("Bearer ")
    if not given or not hmac.compare_digest(given.encode(), secret.encode()):
        audit.record("alertmanager", "alertmanager.webhook_rejected", "", {"reason": "invalid_secret"})
        raise HTTPException(401, detail={"code": "alertmanager_webhook_unauthorized"})

    moment = datetime.now(timezone.utc)
    now = moment.isoformat()
    created_ids: list[str] = []
    deduped_ids: list[str] = []
    resolved_ids: list[str] = []
    ignored = 0
    service = IncidentService(store, audit, get_notifier())
    pods: dict[str, tuple[str, str]] = {}
    only = next(iter(registry.clusters)) if len(registry.clusters) == 1 else ""

    for alert in body.alerts:
        # Most Prometheus setups add no cluster label; it is only needed when several clusters are registered.
        cfg = registry.clusters.get(alert.labels.get("cluster", "").strip() or only)
        namespace = alert.labels.get("namespace", "").strip()
        name = scrub_text(alert.labels.get("alertname", "")).strip()[:200]
        reason = alert.labels.get("reason", "").strip() or name
        if cfg is None or not cfg.allows(namespace) or not reason:
            ignored += 1
            continue
        pod, workload = _alert_target(alert, cfg, namespace, pods)
        if workload is None:
            ignored += 1
            continue
        fingerprint = content_hash(workload_key(cfg.id, namespace, *workload))
        if alert.status == "resolved":
            known = store.find(fingerprint)
            if known and known.get("held_until"):
                def release(doc):
                    doc["held_until"] = None
                    return observe(doc, "not_observed", now)[0]
                store.mutate(known["id"], release)
                resolved_ids.append(known["id"])
            continue
        signal = reason if reason in POD_SIGNALS else ALERT
        summary = scrub_text(alert.annotations.get("summary") or alert.annotations.get("description", ""))[:500]
        evidence = {
            "pod": {"metadata": {"name": pod, "namespace": namespace}, "source": "alertmanager_webhook"},
            "events": [{"reason": scrub_text(reason)[:200], "message": summary}],
            "alert": {"name": name, "severity": scrub_text(alert.labels.get("severity", ""))[:40], "summary": summary,
                      "description": scrub_text(alert.annotations.get("description", ""))[:1000]},
            "logs": {},
            "logs_unavailable": [],
            "metrics": {"status": "unavailable", "reason": "alertmanager_source"},
            "gitops": [],
            "owner": {"status": "unavailable", "reason": "alertmanager_source", "gitops": []},
        }
        critical = alert.labels.get("severity", "").lower() in ("critical", "page")
        doc = new_incident(fingerprint=fingerprint, cluster_id=cfg.id, namespace=namespace, pod=pod, workload=workload, found=[signal],
                           evidence=evidence, at=now, severity="critical" if critical else None)
        doc["held_until"] = (moment + ALERT_HOLD).isoformat()
        row, change = service.save(doc, "alertmanager")
        (created_ids if change == "created" else deduped_ids).append(row["id"])

    if created_ids or resolved_ids or ignored:
        audit.record("alertmanager", "alertmanager.webhook_received", "",
                     {"created": len(created_ids), "deduplicated": len(deduped_ids), "resolved": len(resolved_ids), "ignored": ignored})
    return {"created": created_ids, "deduplicated": deduped_ids, "resolved": resolved_ids, "ignored": ignored}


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


@router.post("/integrations/chatops/decision")
async def chatops_decision(
    request: Request,
    x_chatops_signature: str | None = Header(default=None),
    x_chatops_timestamp: str | None = Header(default=None),
    approvals=Depends(get_approval_service),
    audit=Depends(get_audit_service),
):
    secret = os.environ.get("CHATOPS_SIGNING_SECRET", "")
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

    try:
        item = approvals.get(payload.approval_id)
        if item.action_hash != payload.expected_hash:
            raise ApprovalError("hash_mismatch", "Action hash mismatch", 409)
        if payload.decision == "approve":
            updated = approvals.approve(payload.approval_id, user=person.username, role=person.role)
        else:
            updated = approvals.reject(
                payload.approval_id, user=person.username, role=person.role, reason=scrub_text(payload.reason)
            )
    except ApprovalError as error:
        raise HTTPException(error.http_status, detail={"code": error.code}) from None

    audit.record(
        person.username,
        f"chatops.{payload.decision}",
        payload.approval_id,
        {"channel": payload.channel, "action_hash": updated.action_hash},
    )
    return {"id": updated.id, "status": updated.status, "action_hash": updated.action_hash}
