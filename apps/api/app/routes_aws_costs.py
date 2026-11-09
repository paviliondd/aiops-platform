from datetime import datetime, timezone
import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Response
import psycopg

from .auth import User, require_role
from .aws_costs import CostContractError, cost_request, normalize_costs, registry
from .aws_cost_store import CostSnapshotStore
from .aws_cost_transport import fetch_costs
from .config import settings
from .deps import get_audit_service

router = APIRouter(prefix="/api/cloud/aws")
MONTH = r"^[0-9]{4}-(0[1-9]|1[0-2])$"


def _scopes():
    try:
        return registry(settings.aws_billing_scopes)
    except CostContractError as error:
        raise HTTPException(503, detail={"code": str(error)}) from None


def _snapshot_request(scope_id, user, month, compare):
    scope = _scopes().get(scope_id)
    if scope is None or user.sub not in scope.subjects:
        raise HTTPException(404, detail={"code": "aws_scope_not_found"})
    if not settings.aws_cost_transport_enabled:
        raise HTTPException(503, detail={"code": "aws_transport_disabled"})
    try:
        request = cost_request(scope, month, compare, today=datetime.now(timezone.utc).date())
    except CostContractError as error:
        raise HTTPException(422, detail={"code": str(error)}) from None
    material = ["v1", scope.id, scope.reader_role_arn, request]
    key = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
    return scope, request, key


@router.get("/billing-scopes")
def billing_scopes(response: Response, user: User = Depends(require_role("viewer")),
                   audit=Depends(get_audit_service)):
    response.headers["Cache-Control"] = "private, no-store"
    enabled = settings.aws_cost_transport_enabled
    items = [
        {**scope.public(), "transport_status": "configured" if enabled else "not_enabled"}
        for scope in _scopes().values() if user.sub in scope.subjects
    ]
    audit.record(user.username, "aws.billing_scopes_read", "", {"visible_count": len(items)})
    return {"items": items, "transport_enabled": enabled}


@router.get("/billing-scopes/{scope_id}/snapshot")
def read_snapshot(scope_id: str, response: Response, month: str = Query(pattern=MONTH),
                  compare: str = Query(pattern=MONTH), user: User = Depends(require_role("viewer")),
                  audit=Depends(get_audit_service)):
    response.headers["Cache-Control"] = "private, no-store"
    _, _, key = _snapshot_request(scope_id, user, month, compare)
    audit.record(user.username, "aws.cost_snapshot_read", scope_id, {"month": month, "compare": compare})
    try:
        result = CostSnapshotStore(settings.database_url).get(key)
    except psycopg.Error:
        raise HTTPException(503, detail={"code": "aws_snapshot_store_unavailable"}) from None
    if result is None:
        raise HTTPException(404, detail={"code": "aws_snapshot_unavailable"})
    return result


@router.post("/billing-scopes/{scope_id}/snapshot")
def refresh_snapshot(scope_id: str, response: Response, month: str = Query(pattern=MONTH),
                     compare: str = Query(pattern=MONTH), user: User = Depends(require_role("admin")),
                     audit=Depends(get_audit_service)):
    response.headers["Cache-Control"] = "private, no-store"
    scope, request, key = _snapshot_request(scope_id, user, month, compare)
    store = CostSnapshotStore(settings.database_url)
    audit.record(user.username, "aws.cost_refresh_requested", scope_id, {"month": month, "compare": compare})
    try:
        cached = store.get(key)
        if cached is not None:
            return cached
        claim = store.reserve(key, settings.aws_cost_daily_limit)
        raw = fetch_costs(scope, request, settings.aws_cost_token_file)
        snapshot = store.save(claim, normalize_costs(scope, request, raw))
    except (CostContractError, psycopg.Error) as error:
        code = str(error) if isinstance(error, CostContractError) else "aws_snapshot_store_unavailable"
        audit.record(user.username, "aws.cost_refresh_failed", scope_id, {"code": code})
        status = {
            "aws_daily_quota_exhausted": 429,
            "aws_refresh_already_attempted": 429,
            "aws_identity_unavailable": 503,
            "aws_snapshot_store_unavailable": 503,
        }.get(code, 502)
        raise HTTPException(status, detail={"code": code}) from None
    audit.record(user.username, "aws.cost_refresh_completed", scope_id, {"month": month, "compare": compare})
    return snapshot
