"""Operations routes: platform health, AI quality measurement, RBAC manifests, reliability checks and drills.

Everything here reports something that was measured. When a component cannot be checked the answer is "unknown".
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from . import foresight, oncall, posture, rca_cases, selfwatch
from .approvals import ApprovalService
from .audit import AuditService
from .auth import User, get_local_auth, require_role
from .clusters import seen_by, visible_scopes
from .collector_status import view as heartbeat_view, worker_state
from .config import settings
from .deps import get_approval_service, get_audit_service, get_documents, get_llm_gateway, get_log_store, get_status_store
from .iac_catalog import SLUG, catalog
from .incident_history import IncidentQuery
from .incidents import POD_SIGNALS, signals
from .inventory import snapshots
from .knowledge import diagnose
from .llm import LLMGateway
from .logscan import pattern_view
from .routes_clusters import checked, get_incident_store, get_registry, reader_for
from .routes_iac_cloud import _inspect_candidate
from .routes_execution import get_execution_service
from .routes_story import board, changes_of
from .services import ORDER, heatmap

router = APIRouter(tags=["ops"])


class ClusterManifestRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    cluster: str = Field(pattern=f"^{SLUG}$", max_length=48)
    namespace: str = Field(pattern=f"^{SLUG}$", max_length=48)
    # The collector never needs to write. Write access belongs to a separate executor account.
    mode: Literal["read", "execute"] = "read"
    service_account: str = Field(default="aiops-collector", pattern=f"^{SLUG}$", max_length=48)


@router.post("/api/ops/clusters/manifest")
def generate_cluster_rbac_manifest(
    body: ClusterManifestRequest,
    user: User = Depends(require_role("operator")),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    """Checklist 6.1: Per-cluster least-privilege ServiceAccount, Role, and RoleBinding."""
    role_rules = [
        {
            "apiGroups": [""],
            "resources": ["pods", "pods/log", "events"],
            "verbs": ["get", "list", "watch"],
        },
        {
            "apiGroups": ["apps"],
            "resources": ["deployments", "replicasets", "statefulsets", "daemonsets"],
            "verbs": ["get", "patch"] if body.mode == "execute" else ["get", "list", "watch"],
        },
        # Optional reads for the service map, usage and certificate expiry. A cluster without one of these APIs still works.
        *({"apiGroups": [group], "resources": [resource], "verbs": ["list"]} for group, resource in (
            ("", "services"), ("", "persistentvolumeclaims"), ("", "resourcequotas"), ("batch", "jobs"), ("batch", "cronjobs"), ("networking.k8s.io", "ingresses"), ("autoscaling", "horizontalpodautoscalers"),
            ("metrics.k8s.io", "pods"), ("cert-manager.io", "certificates"))),
    ]
    forbidden_resources = ["secrets", "namespaces", "persistentvolumes", "clusterroles", "clusterrolebindings"]
    manifests = [
        {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {
                "name": body.service_account,
                "namespace": body.namespace,
                "labels": {"app.kubernetes.io/part-of": "aiops-platform", "aiops.io/cluster": body.cluster},
            },
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "Role",
            "metadata": {
                "name": f"{body.service_account}-least-privilege",
                "namespace": body.namespace,
            },
            "rules": role_rules,
        },
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": {
                "name": f"{body.service_account}-binding",
                "namespace": body.namespace,
            },
            "subjects": [
                {
                    "kind": "ServiceAccount",
                    "name": body.service_account,
                    "namespace": body.namespace,
                }
            ],
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "Role",
                "name": f"{body.service_account}-least-privilege",
            },
        },
    ]
    audit.record(
        user.username,
        "ops.cluster_manifest_generated",
        f"{body.cluster}/{body.namespace}",
        {"service_account": body.service_account, "forbidden_resources": forbidden_resources},
    )
    return {
        "cluster": body.cluster,
        "namespace": body.namespace,
        "service_account": body.service_account,
        "forbidden_resources": forbidden_resources,
        "manifests": manifests,
    }


@router.get("/api/ops/reject-feedback")
def list_reject_feedback(
    _: User = Depends(require_role("viewer")),
    approvals: ApprovalService = Depends(get_approval_service),
) -> dict:
    """Checklist 6.3: Scrubbed rejection feedback loop for prompt & template refinement."""
    rows = approvals.list(limit=200)
    rejected = []
    for row in rows:
        if row.status == "rejected":
            rejected.append(
                {
                    "id": row.id,
                    "environment": row.environment,
                    "requested_by": row.requested_by,
                    "decided_by": row.decided_by,
                    "reason": scrub_text(str(row.decided_reason or "")),
                    "created_at": row.created_at.isoformat(),
                }
            )
    return {"count": len(rejected), "items": rejected}


class EvaluationRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    # The LLM pass calls the provider once per case and spends the daily budget, so it must be asked for.
    include_llm: bool = False
    language: Literal["vi", "en"] = "en"


@router.post("/api/ops/ai-eval")
def run_ai_evaluation_suite(
    body: EvaluationRequest | None = None,
    user: User = Depends(require_role("operator")),
    approvals: ApprovalService = Depends(get_approval_service),
    audit: AuditService = Depends(get_audit_service),
    gateway: LLMGateway = Depends(get_llm_gateway),
) -> dict:
    """Measure diagnosis quality on labelled cases and re-check every IaC template."""
    body = body or EvaluationRequest()
    template_results = []
    for (provider, slug), tpl in sorted(catalog().items()):
        findings = _inspect_candidate(tpl, dict(tpl.manifest.parameters), "")
        template_results.append({"provider": provider, "slug": slug, "valid": not findings, "findings": findings})
    valid = sum(item["valid"] for item in template_results)
    rules = rca_cases.evaluate_rules()
    llm = rca_cases.evaluate_llm(gateway, user.username, body.language) if body.include_llm else None
    summary = {
        "evaluated_at": rca_cases.measured_at(),
        "passed": valid == len(template_results) and rules["top3_accuracy"] == 1.0,
        "rules": rules,
        "llm": llm,
        "note": "Synthetic labelled cases kept in the repository. Use this to catch regressions, not as field accuracy.",
        "iac_pass_rate": round(valid / len(template_results), 3) if template_results else None,
        "templates_evaluated": len(template_results),
        "reject_feedback_samples": approvals.counts().get("rejected", 0),
        "results": template_results,
    }
    audit.record(user.username, "ops.ai_eval_completed", "ai-eval-suite",
                 {"rules_top1": rules["top1_accuracy"], "llm_accuracy": llm and llm["category_accuracy"], "templates": len(template_results)})
    return summary


def _opa_state() -> str:
    try:
        return "up" if httpx.get(f"{settings.opa_url}/health", timeout=2).status_code == 200 else "down"
    except httpx.HTTPError:
        return "down"


@router.get("/api/ops/telemetry")
def get_platform_telemetry(
    _: User = Depends(require_role("viewer")),
    incidents=Depends(get_incident_store),
    approvals: ApprovalService = Depends(get_approval_service),
    gateway: LLMGateway = Depends(get_llm_gateway),
    registry=Depends(get_registry),
    status_store=Depends(get_status_store),
) -> dict:
    """Worker heartbeats and dependency checks."""
    beats = status_store.all()
    workers = heartbeat_view(beats)
    components = {name: worker_state(beats, name) for name in ("collector", "log-scanner", "auto-analyst")}
    if settings.execution_backend == "inline":
        components["executor"] = worker_state(beats, "executor")
    components["policy"] = _opa_state()
    return {
        "components": components,
        "workers": workers,
        "clusters_registered": len(registry.clusters),
        "incidents_active": sum(incidents.active_counts().values()),
        "approvals_pending": approvals.counts().get("pending", 0),
        "llm_available": gateway.available(),
        "alerts": {f"{name.replace('-', '_')}_alert_firing": None if state == "unknown" else state == "down" for name, state in components.items()},
    }


@router.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics(
    incidents=Depends(get_incident_store),
    approvals: ApprovalService = Depends(get_approval_service),
    status_store=Depends(get_status_store),
) -> str:
    """Prometheus scrape endpoint. Aggregate counts only: no names, no namespaces."""
    active = incidents.active_counts()
    lines = ["# HELP aiops_incidents_active Incidents that are not resolved", "# TYPE aiops_incidents_active gauge"]
    lines += [f'aiops_incidents_active{{severity="{s}",status="{t}"}} {active.get((s, t), 0)}'
              for s in ("critical", "warning") for t in ("open", "acknowledged")]
    lines += ["# HELP aiops_approvals_pending Approval requests waiting for a decision", "# TYPE aiops_approvals_pending gauge",
              f"aiops_approvals_pending {approvals.counts().get('pending', 0)}",
              "# HELP aiops_worker_heartbeat_age_seconds Seconds since a background worker last finished a cycle",
              "# TYPE aiops_worker_heartbeat_age_seconds gauge"]
    # A worker that never reported has no series, so absent() can alert on it.
    lines += [f'aiops_worker_heartbeat_age_seconds{{worker="{name}"}} {row["age_seconds"]}' for name, row in heartbeat_view(status_store.all()).items()]
    return "\n".join(lines) + "\n"


@router.get("/api/clusters/{cluster_id}/posture")
def cluster_posture(cluster_id: str, namespace: str, user: User = Depends(require_role("viewer")), registry=Depends(get_registry),
                    audit: AuditService = Depends(get_audit_service)) -> dict:
    """Missing limits, probes, pinned images and risky privileges for every workload in a namespace."""
    reader = reader_for(cluster_id, user, registry)
    audit.record(user.username, "cluster.posture_read", cluster_id, {"namespace": namespace})
    return checked(lambda: (reader.namespace(namespace), posture.scan(reader, namespace))[1])


def waiting_accounts(request: Request, user: User = Depends(require_role("viewer"))) -> int | None:
    """People who asked for an account. Only an administrator can let them in."""
    if settings.auth_mode != "local" or user.role != "admin": return None
    return sum(u["status"] == "pending" for u in request.app.dependency_overrides.get(get_local_auth, get_local_auth)().store.list())


@router.get("/api/overview")
def overview(user: User = Depends(require_role("viewer")), accounts_waiting=Depends(waiting_accounts), registry=Depends(get_registry), incidents=Depends(get_incident_store),
             approvals: ApprovalService = Depends(get_approval_service), logs=Depends(get_log_store), status_store=Depends(get_status_store),
             gateway: LLMGateway = Depends(get_llm_gateway), documents=Depends(get_documents), service=Depends(get_execution_service)) -> dict:
    """One call for the home page: what needs attention now."""
    scopes = visible_scopes(registry, user)
    active = incidents.search(scopes, IncidentQuery(status="active", limit=100))
    stored = snapshots(documents, scopes)
    problems = board(active["items"], stored, changes_of(active["items"], service))
    followers = {key for key, link in problems["related"].items() if link["origin"]}
    rows = sorted((r for r in active["items"] if r["id"] not in followers), key=lambda r: (r["severity"] != "critical", r["status"] != "open", r["first_seen"]))
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    patterns, pattern_total = logs.search(scopes, since=since, limit=5)
    beats, now = status_store.all(), datetime.now(timezone.utc)
    states = [s["state"] for s in heatmap(stored, active["items"], logs, documents, scopes, now)]
    at_risk = [{"id": key, "name": d["spec"]["name"], "state": d["status"]["state"], "budget_used": d["status"]["budget_used"]} for key, d in documents.list("slo")
               if d["spec"]["namespace"] in scopes.get(d["spec"]["cluster_id"], ()) and (d.get("status") or {}).get("state") in ("burning", "exhausted")]
    levels = [i["level"] for key, d in documents.list(foresight.KIND) if key in scopes
              for i in d["items"] if not i["namespace"] or i["namespace"] in scopes[key]]
    return {
        "services": {state: states.count(state) for state in ORDER},
        "oncall": sorted({oncall.on_duty(s, now)["username"] for s in oncall.load_schedules(documents).values()}),
        "slos_at_risk": at_risk[:10], "warnings": {"high": levels.count("high"), "medium": levels.count("medium")},
        "clusters": [c.public() for c in seen_by(registry, user)],
        "incidents": {"active": active["total"], "critical": sum(r["severity"] == "critical" for r in rows), "unacknowledged": sum(r["status"] == "open" for r in rows),
                      "problems": problems["problems"], "stages": {**problems["counts"], "done": incidents.resolved_count(scopes, since)},
                      "items": [{k: r[k] for k in ("id", "cluster_id", "namespace", "pod", "workload", "signals", "severity", "status", "assignee",
                                                   "first_seen", "last_seen", "occurrences", "analysis_status")}
                                | {"title": ((r.get("diagnosis") or {}).get("findings") or [{}])[0].get("title"), "observation": r["observation"]["state"],
                                   "stage": problems["stages"][r["id"]], "opened_at": r.get("opened_at"), "affected": (problems["related"].get(r["id"]) or {"affected": []})["affected"]}
                                for r in rows[:8]]},
        "approvals_pending": approvals.counts().get("pending", 0) if user.role in ("approver", "admin") and user.scopes is None else None,
        "accounts_waiting": accounts_waiting,
        "error_logs": {"patterns_24h": pattern_total, "items": [pattern_view(p) | {"analysis": None} for p in patterns]},
        "workers": {name: worker_state(beats, name) for name in ("collector", "log-scanner", "auto-analyst")} | {"backup": selfwatch.stored_backup_state(beats, documents, now)},
        "llm_configured": bool(gateway.providers), "llm_available": gateway.available(), "llm_refusal": gateway.refusal(),
    }


@router.get("/api/ops/tenants/{tenant_id}/scope")
def get_tenant_isolation_scope(
    tenant_id: str,
    _: User = Depends(require_role("viewer")),
) -> dict:
    """Report the current single-tenant deployment capability."""
    if not re.fullmatch(f"^{SLUG}$", tenant_id):
        raise HTTPException(status_code=422, detail={"code": "invalid_tenant_id"})
    return {
        "tenant_id": tenant_id,
        "isolated": False,
        "deployment_mode": "single_tenant",
    }


class ChaosSimulateRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    cluster: str = Field(default="staging-chaos", pattern=f"^{SLUG}$", max_length=48)
    namespace: str = Field(default="chaos-lab", pattern=f"^{SLUG}$", max_length=48)
    signals: list[str] = Field(default_factory=lambda: sorted(POD_SIGNALS), min_length=1, max_length=6)


def _synthetic_pod(reason: str) -> tuple[dict, list[dict]]:
    pod = {"metadata": {"name": "drill-" + reason.lower(), "namespace": "drill", "uid": "drill"}, "spec": {"containers": [{"name": "app"}]}, "status": {}}
    if reason in ("Evicted",):
        pod["status"] = {"phase": "Failed", "reason": reason}
    elif reason == "OOMKilled":
        pod["status"]["containerStatuses"] = [{"name": "app", "state": {"running": {}}, "lastState": {"terminated": {"reason": reason, "exitCode": 137}}}]
    elif reason != "FailedScheduling":
        pod["status"]["containerStatuses"] = [{"name": "app", "state": {"waiting": {"reason": reason}}}]
    return pod, [{"reason": reason, "message": "0/1 nodes are available: 1 Insufficient memory."}] if reason == "FailedScheduling" else []


@router.post("/api/ops/chaos/simulate")
def simulate_chaos_suite(
    body: ChaosSimulateRequest,
    user: User = Depends(require_role("operator")),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    """Dry drill: run detection and rule diagnosis on synthetic pods in memory. Touches no cluster and stores no incident."""
    invalid = [s for s in body.signals if s not in POD_SIGNALS]
    if invalid:
        raise HTTPException(status_code=422, detail={"code": "unsupported_chaos_signal", "invalid": invalid})
    results = []
    for reason in body.signals:
        pod, events = _synthetic_pod(reason)
        found = signals(pod, events)
        findings = diagnose({"namespace": "drill", "pod": pod["metadata"]["name"], "signals": found, "evidence": {"pod": pod, "events": events}})["findings"]
        results.append({"signal": reason, "detected": reason in found, "diagnosed": bool(findings), "finding": findings[0]["rule"] if findings else None})
    audit.record(user.username, "ops.chaos_simulation_completed", f"{body.cluster}/{body.namespace}", {"signals_tested": len(results)})
    return {
        "cluster": body.cluster,
        "namespace": body.namespace,
        "execution_mode": "in_memory",
        "signals_tested": len(results),
        "all_passed": all(r["detected"] and r["diagnosed"] for r in results),
        # Recovery time needs a real workload. scripts/demo-incident.sh runs one end to end.
        "mttr_seconds": None,
        "results": results,
    }
