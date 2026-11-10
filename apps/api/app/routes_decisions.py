"""Read-only Decisions & Analyses overview correlating incidents, RCA, approvals, and executions."""

from fastapi import APIRouter, Depends, Query, Response

from .auth import User, require_role
from .deps import get_approval_service, get_audit_service
from .incident_history import IncidentQuery
from .routes_approvals import view as approval_view
from .routes_clusters import get_incident_store, get_registry
from .routes_execution import get_execution_service

router = APIRouter(prefix="/api/decisions")


def _allowed_scopes(user: User, registry) -> dict[str, set[str]]:
    return {
        c.id: set(c.namespaces)
        for c in registry.clusters.values()
        if user.role == "admin" or user.sub in c.subjects
    }


def _approval_in_scope(doc: dict, scopes: dict[str, set[str]], is_admin: bool) -> tuple[bool, str | None, str | None]:
    binding = doc.get("binding") or {}
    actions = doc.get("actions") or []
    first_ns = actions[0].get("namespace") if actions and isinstance(actions[0], dict) else None
    cluster_id = binding.get("cluster_id")
    if cluster_id:
        allowed_ns = scopes.get(cluster_id)
        if allowed_ns is None:
            return False, None, None
        if first_ns and first_ns not in allowed_ns:
            return False, None, None
        return True, cluster_id, first_ns
    if is_admin:
        return True, None, first_ns
    return False, None, None


@router.get("")
def decisions_overview(
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(require_role("viewer")),
    registry=Depends(get_registry),
    incident_store=Depends(get_incident_store),
    approval_service=Depends(get_approval_service),
    execution_service=Depends(get_execution_service),
    audit=Depends(get_audit_service),
) -> dict:
    scopes = _allowed_scopes(user, registry)
    incident_page = incident_store.search(scopes, IncidentQuery(limit=limit, offset=0))
    incidents_out = []
    rca_completed = 0
    rca_failed = 0
    for item in incident_page["items"]:
        full = incident_store.get(item["id"]) or item
        plan = full.get("plan") or {}
        status = item.get("analysis_status", "not_started")
        if status == "complete":
            rca_completed += 1
        elif status == "failed":
            rca_failed += 1
        incidents_out.append(
            {
                "id": item["id"],
                "cluster_id": item["cluster_id"],
                "namespace": item["namespace"],
                "pod": item["pod"],
                "severity": item["severity"],
                "signals": item.get("signals", []),
                "analysis_status": status,
                "observation_state": (item.get("observation") or {}).get("state", "unknown"),
                "root_cause": plan.get("root_cause"),
                "confidence": plan.get("confidence"),
                "proposed_actions_count": len(plan.get("actions") or []),
                "last_seen": item.get("last_seen"),
            }
        )

    decisions_out = []
    counts = {
        "pending": 0,
        "approved": 0,
        "executed": 0,
        "rejected": 0,
        "expired": 0,
        "healthy": 0,
        "degraded": 0,
    }
    for approval in approval_service.list(limit):
        doc = approval.doc()
        ok, cluster_id, namespace = _approval_in_scope(doc, scopes, user.role == "admin")
        if not ok:
            continue
        rendered = approval_view(approval)
        eff_status = rendered["status"]
        if eff_status in counts:
            counts[eff_status] += 1
        binding = doc.get("binding") or {}
        exec_row = execution_service.store.get(approval.id) if cluster_id else None
        watchdog = (exec_row or {}).get("watchdog") or {}
        verdict = watchdog.get("verdict")
        if verdict == "healthy":
            counts["healthy"] += 1
        elif verdict in ("degraded", "rollback_required"):
            counts["degraded"] += 1
        actions = rendered.get("actions") or []
        first_action = actions[0] if actions else {}
        action_summary = (
            f"{first_action.get('type', 'action')} · {first_action.get('kind', '')}/{first_action.get('name', '')}".strip(" ·/")
        )
        decisions_out.append(
            {
                "approval_id": approval.id,
                "incident_id": binding.get("incident_id"),
                "cluster_id": cluster_id,
                "namespace": namespace,
                "route": binding.get("route") or "hotfix",
                "environment": rendered["environment"],
                "status": eff_status,
                "requested_by": rendered["requested_by"],
                "approvals": rendered["approvals"],
                "required_approvals": rendered["required_approvals"],
                "created_at": rendered["created_at"],
                "executed_at": rendered["executed_at"],
                "action_summary": action_summary,
                "execution_state": (exec_row or {}).get("state", "not_claimed"),
                "watchdog_verdict": verdict,
            }
        )

    audit.record(
        user.username,
        "decisions.overview_read",
        "",
        {"incidents": len(incidents_out), "decisions": len(decisions_out)},
    )
    response.headers["Cache-Control"] = "private, no-store"
    return {
        "summary": {
            "incidents_total": incident_page["total"],
            "rca_completed": rca_completed,
            "rca_failed": rca_failed,
            "approvals_pending": counts["pending"],
            "approvals_approved": counts["approved"],
            "approvals_executed": counts["executed"],
            "approvals_rejected": counts["rejected"],
            "executions_healthy": counts["healthy"],
            "executions_degraded": counts["degraded"],
        },
        "incidents": incidents_out,
        "decisions": decisions_out,
    }
