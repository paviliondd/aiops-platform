from fastapi import APIRouter, Depends, Query

from .audit import AuditService
from .auth import User, require_role
from .deps import get_audit_service

router = APIRouter(prefix="/api/audit")

# Chi co doc va kiem tra. KHONG co endpoint sua/xoa Audit Log (DoD muc 1.3).


@router.get("")
def list_audit(
    limit: int = Query(50, ge=1, le=200),
    before: int | None = Query(None, ge=1, description="Chi lay ban ghi co seq nho hon gia tri nay"),
    _: User = Depends(require_role("approver")),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    entries = audit.list(limit, before)
    return {
        "items": [e.to_dict() for e in entries],
        "next_before": entries[-1].seq if len(entries) == limit else None,
    }


@router.get("/verify")
def verify_audit(
    _: User = Depends(require_role("approver")),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    r = audit.verify()
    return {"ok": r.ok, "checked": r.checked, "head": r.head, "bad_seq": r.bad_seq, "reason": r.reason}
