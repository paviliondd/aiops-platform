from datetime import datetime, timezone
from typing import Any, Literal

from aiops_actions import build_argv, content_hash, parse_action
from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .approvals import Approval, ApprovalError, ApprovalService
from .auth import User, require_role
from .deps import get_approval_service
from .routes_clusters import get_registry
from .clusters import ClusterError, check_document

router = APIRouter(prefix="/api/approvals")


class CreateApproval(BaseModel):
    environment: Literal["dev", "staging", "production"]
    actions: list[dict[str, Any]] = Field(min_length=1, max_length=5)


class RejectBody(BaseModel):
    reason: str = Field(default="", max_length=500)


class ExecuteBody(BaseModel):
    # Hash ma giao dien da hien thi cho nguoi duyet: "thay gi thi chay do"
    expected_hash: str | None = Field(default=None, min_length=64, max_length=64)


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def view(a: Approval) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    doc = a.doc()
    argv: list[list[str]] = []
    try:
        argv = [build_argv(parse_action(x)) for x in doc.get("actions", [])]
    except Exception:
        argv = []
    if (doc.get("binding") or {}).get("route") in ("gitops_pr","runbook_save","iac_permission_expansion","iac_apply","iac_publish","infra_apply"):argv=[]
    return {
        "id": a.id,
        "status": a.effective_status(now),
        "environment": a.environment,
        "requested_by": a.requested_by,
        "required_approvals": a.required_approvals,
        "approvals": [v.approver for v in a.votes],
        "created_at": _iso(a.created_at),
        "expires_at": _iso(a.expires_at),
        "executed_at": _iso(a.executed_at),
        "decided_by": a.decided_by,
        "decided_reason": None if a.decided_reason is None else scrub_text(a.decided_reason),
        "action_hash": a.action_hash,
        "hash_ok": content_hash(doc) == a.action_hash,  # false = noi dung trong DB khong khop hash
        "actions": doc.get("actions", []),
        "binding": doc.get("binding"),
        "argv_preview": argv,
    }


def _scope(a, user, registry):
    if a.requested_by == user.username and not (a.doc().get("binding") or {}).get("cluster_id"): return a
    try: check_document(registry, user, a.doc())
    except ClusterError as e: raise HTTPException(e.status, detail={"code": e.code}) from None
    return a


def _http(e: ApprovalError) -> HTTPException:
    return HTTPException(status_code=e.http_status, detail={"code": e.code, "message": e.message, "reasons": e.reasons})


@router.post("", status_code=201)
def create(
    body: CreateApproval,
    user: User = Depends(require_role("operator")),
    svc: ApprovalService = Depends(get_approval_service),
) -> dict:
    try:
        return view(svc.create(requested_by=user.username, role=user.role, environment=body.environment, actions=body.actions))
    except ApprovalError as e:
        raise _http(e)


@router.get("")
def list_approvals(
    user: User = Depends(require_role("viewer")),
    svc: ApprovalService = Depends(get_approval_service),
    registry=Depends(get_registry),
) -> dict:
    items=[]
    for a in svc.list(50):
        try: items.append(view(_scope(a,user,registry)))
        except HTTPException: continue
    return {"items": items}


@router.get("/{approval_id}")
def get_approval(
    approval_id: str,
    user: User = Depends(require_role("viewer")),
    svc: ApprovalService = Depends(get_approval_service),
    registry=Depends(get_registry),
) -> dict:
    try:
        return view(_scope(svc.get(approval_id),user,registry))
    except ApprovalError as e:
        raise _http(e)


@router.post("/{approval_id}/approve")
def approve(
    approval_id: str,
    user: User = Depends(require_role("approver")),
    svc: ApprovalService = Depends(get_approval_service),
    registry=Depends(get_registry),
) -> dict:
    try:
        _scope(svc.get(approval_id),user,registry)
        return view(svc.approve(approval_id, user=user.username, role=user.role))
    except ApprovalError as e:
        raise _http(e)


@router.post("/{approval_id}/reject")
def reject(
    approval_id: str,
    body: RejectBody,
    user: User = Depends(require_role("operator")),
    svc: ApprovalService = Depends(get_approval_service),
    registry=Depends(get_registry),
) -> dict:
    try:
        _scope(svc.get(approval_id),user,registry)
        return view(svc.reject(approval_id, user=user.username, role=user.role, reason=body.reason))
    except ApprovalError as e:
        raise _http(e)


@router.post("/{approval_id}/execute")
def execute(
    approval_id: str,
    body: ExecuteBody,
    user: User = Depends(require_role("approver")),
    svc: ApprovalService = Depends(get_approval_service),
    registry=Depends(get_registry),
) -> dict:
    """Thuc thi mot lan. Hien tai chi XAC THUC va dung argv (Sandbox Runner se chay that o muc 2.8)."""
    try:
        _scope(svc.get(approval_id),user,registry)
        if svc.get(approval_id).doc().get("binding"):
            raise ApprovalError("use_bound_execution", "Use cluster-bound execution endpoint", 409)
        a, argv = svc.consume(approval_id, user=user.username, role=user.role, expected_hash=body.expected_hash)
    except ApprovalError as e:
        raise _http(e)
    return {**view(a), "executed_argv": argv, "note": "Chua chay lenh that: Sandbox Runner duoc noi o muc 2.8"}
