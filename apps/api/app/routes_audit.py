from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime

from .audit import AuditFilter, AuditService, _utc_iso
from .auth import User, require_everything
from .deps import get_audit_service

router = APIRouter(prefix="/api/audit")


def audit_filter(
    actor: str | None = Query(None, min_length=1, max_length=200),
    action: str | None = Query(None, min_length=1, max_length=150),
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> AuditFilter:
    if since is not None and until is not None and since >= until:
        raise HTTPException(422, detail={"code": "audit_date_range_invalid"})
    return AuditFilter(actor, action, _utc_iso(since) if since else None, _utc_iso(until) if until else None)


def page(audit, limit, before, filters):
    entries = audit.list(limit, before, filters)
    return {
        "items": [entry.to_dict() for entry in entries],
        "next_before": entries[-1].seq if len(entries) == limit else None,
    }


@router.get("")
def list_audit(
    response: Response,
    limit: int = Query(50, ge=1, le=200),
    before: int | None = Query(None, ge=1),
    filters: AuditFilter = Depends(audit_filter),
    _: User = Depends(require_everything("approver")),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return page(audit, limit, before, filters)


@router.get("/export")
def export_audit(
    before: int | None = Query(None, ge=1),
    filters: AuditFilter = Depends(audit_filter),
    user: User = Depends(require_everything("approver")),
    audit: AuditService = Depends(get_audit_service),
):
    result = page(audit, 200, before, filters)
    audit.record(user.username, "audit.exported", "", {
        "count": len(result["items"]), "filtered": filters != AuditFilter(),
    })
    return JSONResponse(
        {"version": 1, "sort": "seq_desc", **result},
        headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="aiops-audit.json"'},
    )


@router.get("/verify")
def verify_audit(
    _: User = Depends(require_everything("approver")),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    r = audit.verify()
    return {"ok": r.ok, "checked": r.checked, "head": r.head, "bad_seq": r.bad_seq, "reason": r.reason}
