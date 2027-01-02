"""Alerts pushed by other systems, turned into incidents.

Every source is translated to the Alertmanager shape first, so grouping, severity and closing work the same way.
An alert that names a watched namespace and workload joins the incident of that workload. Anything else is kept under the
"external" scope with one service per source. All text is untrusted: it is scrubbed, shortened and never interpreted.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from aiops_actions import content_hash
from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .auth import User, require_role
from .clusters import ALERT_SOURCES, EXTERNAL, NAME, ClusterError, KubeReader
from .deps import get_audit_service, get_log_store
from .incident_history import observe
from .incidents import ALERT, POD_SIGNALS, IncidentService, new_incident
from .lifecycle import alert_over
from .logscan import MAX_LINE, add_line, severity
from .logsources import service_name
from .notifications import get_notifier
from .routes_clusters import get_incident_store, get_registry
from .runtime_env import ENV
from .workloads import workload_key, workload_of

router = APIRouter(prefix="/api/integrations", tags=["integrations"])
MAX_BODY = 2_000_000
MAX_ALERTS = 100
ALERT_HOLD = timedelta(hours=5)  # longer than Alertmanager's default 4 hour repeat interval
CRITICAL = ("critical", "page", "fatal", "p1", "sev1", "high")


class AlertItem(BaseModel):
    # Alertmanager adds fields between versions; unknown ones are dropped, not stored.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(min_length=1, max_length=64)
    annotations: dict[str, str] = Field(default_factory=dict, max_length=32)


class AlertmanagerPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    alerts: list[AlertItem] = Field(min_length=1, max_length=MAX_ALERTS)


class GenericAlert(BaseModel):
    """What a script sends: only the title is required."""
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=300)
    service: str = Field(default="", max_length=200)
    severity: str = Field(default="warning", max_length=40)
    status: Literal["firing", "resolved"] = "firing"
    message: str = Field(default="", max_length=4000)
    cluster: str = Field(default="", max_length=63)
    namespace: str = Field(default="", max_length=63)
    deployment: str = Field(default="", max_length=253)
    statefulset: str = Field(default="", max_length=253)
    daemonset: str = Field(default="", max_length=253)
    pod: str = Field(default="", max_length=253)


WORKLOAD_LABELS = (("deployment", "Deployment"), ("statefulset", "StatefulSet"), ("daemonset", "DaemonSet"), ("cronjob", "CronJob"),
                   ("job_name", "Job"), ("service", "Service"), ("persistentvolumeclaim", "PersistentVolumeClaim"))


def alert_target(alert, cfg, namespace, pods):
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


def receive(alerts, source, registry, store, audit, notifier, external=False) -> dict:
    """Open, refresh or release incidents. external: keep alerts that match no watched workload instead of ignoring them."""
    moment = datetime.now(timezone.utc)
    now, service = moment.isoformat(), IncidentService(store, audit, notifier)
    created, deduplicated, resolved, ignored = [], [], [], 0
    pods: dict[str, tuple[str, str]] = {}
    only = next(iter(registry.clusters)) if len(registry.clusters) == 1 else ""
    for alert in alerts:
        # Most Prometheus setups add no cluster label; it is only needed when several clusters are registered.
        cfg = registry.clusters.get(alert.labels.get("cluster", "").strip() or only)
        namespace = alert.labels.get("namespace", "").strip()
        name = scrub_text(alert.labels.get("alertname", "")).strip()[:200]
        reason = alert.labels.get("reason", "").strip() or name
        pod = workload = None
        if cfg is not None and cfg.allows(namespace) and reason:
            pod, workload = alert_target(alert, cfg, namespace, pods)
        cluster_id = cfg.id if workload else EXTERNAL
        if workload is None:
            if not external or not reason:
                ignored += 1
                continue
            pod = service_name(scrub_text(alert.labels.get("service", "") or alert.labels.get("job", "") or name))
            namespace, workload = source, ("Service", pod)
        fingerprint = content_hash(workload_key(cluster_id, namespace, *workload))
        # The severity may change between the start and the end of the same alert.
        key = content_hash({k: v for k, v in alert.labels.items() if k != "severity"})[:16]
        if alert.status == "resolved":
            known = store.find(fingerprint)
            if known and known.get("held_until"):
                def release(doc):
                    if not alert_over(doc, name, key): return doc  # another alert about the same workload is still firing
                    doc["held_until"] = None
                    return observe(doc, "not_observed", now)[0]
                if not store.mutate(known["id"], release).get("held_until"): resolved.append(known["id"])
            continue
        signal = reason if reason in POD_SIGNALS and cluster_id != EXTERNAL else ALERT
        summary = scrub_text(alert.annotations.get("summary") or alert.annotations.get("description", ""))[:500]
        origin = source + "_webhook"
        evidence = {
            "pod": {"metadata": {"name": pod, "namespace": namespace}, "source": origin},
            "events": [{"reason": scrub_text(reason)[:200], "message": summary}],
            "alert": {"name": name, "severity": scrub_text(alert.labels.get("severity", ""))[:40], "summary": summary,
                      "description": scrub_text(alert.annotations.get("description", ""))[:1000]},
            "logs": {},
            "logs_unavailable": [],
            "metrics": {"status": "unavailable", "reason": source + "_source"},
            "gitops": [],
            "owner": {"status": "unavailable", "reason": source + "_source", "gitops": []},
        }
        critical = alert.labels.get("severity", "").lower() in (CRITICAL if external else ("critical", "page"))
        doc = new_incident(fingerprint=fingerprint, cluster_id=cluster_id, namespace=namespace, pod=pod, workload=workload, found=[signal],
                           evidence=evidence, at=now, severity="critical" if critical else None)
        doc["held_until"] = (moment + ALERT_HOLD).isoformat()
        doc["alerts"] = [{"key": key, "name": name or reason[:200], "firing": True}]
        row, change = service.save(doc, source)
        (created if change == "created" else deduplicated).append(row["id"])
    if created or resolved or ignored:
        audit.record(source, source + ".webhook_received", "",
                     {"created": len(created), "deduplicated": len(deduplicated), "resolved": len(resolved), "ignored": ignored})
    return {"created": created, "deduplicated": deduplicated, "resolved": resolved, "ignored": ignored}


# --- translation of each source ---

def _item(name, status="firing", service="", severity="warning", summary="", description="", **labels):
    labels = {"alertname": str(name)[:300], "service": str(service)[:200], "severity": str(severity)[:40], **labels}
    return AlertItem(status=status, labels={k: v for k, v in labels.items() if v}, annotations={"summary": str(summary)[:2000], "description": str(description)[:2000]})


def from_sentry(body) -> list[AlertItem]:
    data = body.get("data") or {}
    if data.get("metric_alert"):
        alert = data["metric_alert"]
        projects = alert.get("projects") or [""]
        return [_item(data.get("description_title") or alert.get("title") or "Sentry metric alert", "resolved" if body.get("action") == "resolved" else "firing",
                      projects[0], "critical" if body.get("action") == "critical" else "warning", data.get("description_text") or "")]
    issue = data.get("issue") or data.get("event") or data.get("error")
    if not isinstance(issue, dict) or not issue.get("title"): return []
    project = issue.get("project")
    project = project.get("slug", "") if isinstance(project, dict) else str(project or "")
    status = "resolved" if body.get("action") in ("resolved", "archived", "ignored") else "firing"
    return [_item(issue["title"], status, project or "sentry", issue.get("level") or "warning", issue.get("culprit") or issue["title"], data.get("triggered_rule") or "")]


def from_cloudwatch(message) -> list[AlertItem]:
    state = {"ALARM": "firing", "OK": "resolved"}.get(message.get("NewStateValue"))
    if state is None or not message.get("AlarmName"): return []
    trigger = message.get("Trigger") or {}
    where = ", ".join(f"{d.get('name')}={d.get('value')}" for d in (trigger.get("Dimensions") or [])[:5] if isinstance(d, dict))
    # CloudWatch has no severity field. Teams usually write it in the alarm name or description.
    text = (message["AlarmName"] + " " + (message.get("AlarmDescription") or "")).lower()
    critical = re.search(r"\b(critical|p1|sev-?1)\b", re.sub(r"[_-]", " ", text)) is not None
    return [_item(message["AlarmName"], state, message["AlarmName"], "critical" if critical else "warning",
                  message.get("NewStateReason") or "", " ".join(filter(None, (message.get("AlarmDescription"), trigger.get("MetricName"), where))))]


def from_generic(body) -> list[AlertItem]:
    rows = body if isinstance(body, list) else body.get("alerts") if isinstance(body.get("alerts"), list) else [body]
    items = []
    for row in rows[:MAX_ALERTS]:
        a = GenericAlert.model_validate(row)
        items.append(_item(a.title, a.status, a.service, a.severity, a.message or a.title, "", cluster=a.cluster, namespace=a.namespace, deployment=a.deployment, statefulset=a.statefulset, daemonset=a.daemonset, pod=a.pod))
    return items


SNS_HOST = r"https://sns\.[a-z0-9-]+\.amazonaws\.com(\.cn)?/\?[A-Za-z0-9=&:%._~+/-]+"


def sns_message(body, audit, get=httpx.get) -> dict | None:
    """The alarm inside an SNS envelope. A subscription request is confirmed, because AWS sends nothing before that."""
    if body.get("Type") == "SubscriptionConfirmation":
        url = str(body.get("SubscribeURL", ""))
        # Only AWS itself may be called; the address comes from the request.
        if not re.fullmatch(SNS_HOST, url): raise HTTPException(422, detail={"code": "invalid_subscribe_url"})
        try: confirmed = get(url, timeout=10, follow_redirects=False).status_code == 200
        except httpx.HTTPError: confirmed = False
        audit.record("cloudwatch", "cloudwatch.subscription_" + ("confirmed" if confirmed else "failed"), scrub_text(str(body.get("TopicArn", "")))[:200], {})
        if not confirmed: raise HTTPException(502, detail={"code": "subscription_failed"})
        return None
    if body.get("Type") != "Notification": return body if "AlarmName" in body else None
    try: message = json.loads(body.get("Message", ""))
    except ValueError: return None  # a topic may also carry plain text
    return message if isinstance(message, dict) else None


def store_fluentbit(records, logs, now=None) -> dict:
    """Error lines from Fluent Bit's http output are grouped like pod logs."""
    now, groups, errors = now or datetime.now(timezone.utc), {}, 0
    for record in records[:5000]:
        if not isinstance(record, dict): continue
        text = str(record.get("log") or record.get("message") or record.get("MESSAGE") or "").strip()
        first = text.splitlines()[0][:MAX_LINE] if text else ""
        level = severity(first)
        if level is None: continue
        meta = record.get("kubernetes") if isinstance(record.get("kubernetes"), dict) else {}
        labels = meta.get("labels") if isinstance(meta.get("labels"), dict) else {}
        name = labels.get("app.kubernetes.io/name") or labels.get("app") or meta.get("container_name") or record.get("service") or record.get("tag") or "fluentbit"
        add_line(groups, EXTERNAL, "fluentbit", "Service/" + service_name(name), service_name(meta.get("container_name") or "log"), str(meta.get("pod_name") or "")[:253], now, level, first, text[:3000])
        errors += 1
    created = logs.save("intake/fluentbit", now, list(groups.values())) if groups else []
    return {"lines": len(records), "errors": errors, "new_patterns": len(created)}


# --- the endpoint ---

def token_given(request) -> str:
    """Sources differ in what they can send: a bearer token, Basic credentials or a custom header. Never the address."""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try: return base64.b64decode(header[6:], validate=True).decode().partition(":")[2]
        except ValueError: return ""
    return request.headers.get("x-aiops-token") or (header[7:] if header.lower().startswith("bearer ") else "")


def authenticate(source, request, raw):
    if source == "sentry" and request.headers.get("sentry-hook-signature"):
        secret = ENV.get("SENTRY_WEBHOOK_SECRET", "")
        expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        given = request.headers["sentry-hook-signature"]
    else:
        secret = expected = ENV.get("ALERT_INTAKE_TOKEN", "")
        given = token_given(request)
    if len(secret) < 16: raise HTTPException(503, detail={"code": "webhook_not_configured"})
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


def documents_in(raw):
    """One JSON document, or one per line as Fluent Bit's json_lines format sends."""
    text = raw.decode("utf-8")
    try: return json.loads(text)
    except ValueError: return [json.loads(line) for line in text.splitlines() if line.strip()]


@router.get("/webhook")
def sources(_: User = Depends(require_role("admin"))):
    ready, sentry = len(ENV.get("ALERT_INTAKE_TOKEN", "")) >= 16, len(ENV.get("SENTRY_WEBHOOK_SECRET", "")) >= 16
    return {"items": [{"source": s, "path": f"/api/integrations/webhook/{s}", "configured": ready or (s == "sentry" and sentry)} for s in ALERT_SOURCES]}


@router.post("/webhook/{source}")
async def webhook(source: str, request: Request, audit=Depends(get_audit_service), registry=Depends(get_registry), store=Depends(get_incident_store),
                  logs=Depends(get_log_store), notifier=Depends(get_notifier)):
    if source not in ALERT_SOURCES: raise HTTPException(404, detail={"code": "source_not_found"})
    raw = await request.body()
    if len(raw) > MAX_BODY: raise HTTPException(413, detail={"code": "request_too_large"})
    if not authenticate(source, request, raw):
        audit.record(source, source + ".webhook_rejected", "", {"reason": "invalid_credentials"})
        # AWS SNS sends its credentials only after this challenge.
        raise HTTPException(401, detail={"code": "webhook_unauthorized"}, headers={"WWW-Authenticate": 'Basic realm="aiops"'})
    from starlette.concurrency import run_in_threadpool

    def handle():
        try:
            body = documents_in(raw)
            if source == "fluentbit": return store_fluentbit(body if isinstance(body, list) else [body], logs)
            if source == "webhook": alerts = from_generic(body)
            elif not isinstance(body, dict): raise ValueError("object expected")
            elif source == "grafana": alerts = AlertmanagerPayload.model_validate(body).alerts
            elif source == "sentry": alerts = from_sentry(body)
            else:
                message = sns_message(body, audit)
                alerts = from_cloudwatch(message) if message else []
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(422, detail={"code": "payload_invalid"}) from None
        return receive(alerts, source, registry, store, audit, notifier, external=True)
    return await run_in_threadpool(handle)
