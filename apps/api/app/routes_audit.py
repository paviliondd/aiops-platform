from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime

from .audit import AuditFilter, AuditService, _utc_iso
from .audit_names import Names
from .auth import User, get_local_auth, require_everything
from .config import settings
from .deps import get_approval_service, get_audit_service, get_documents, get_log_store
from .routes_clusters import get_incident_store, get_registry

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


def people(usernames) -> dict[str, str]:
    """Display names of local accounts. With an identity provider there are none to add."""
    if settings.auth_mode != "local": return {}
    try: rows = get_local_auth().store.list()
    except HTTPException: return {}  # the log must open even when its names cannot be read
    return {row["username"]: row["display_name"] for row in rows if row["username"] in usernames and row["display_name"]}


def listed(entries, limit):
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
    user: User = Depends(require_everything("approver")),
    audit: AuditService = Depends(get_audit_service),
    registry=Depends(get_registry),
    approvals=Depends(get_approval_service),
    incidents=Depends(get_incident_store),
    patterns=Depends(get_log_store),
    documents=Depends(get_documents),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    entries = audit.list(limit, before, filters)
    names = Names(user, registry, approvals, incidents, patterns, documents).of(entries)
    return {**listed(entries, limit), "names": names, "people": people({name for entry in entries for name in (entry.actor, entry.target)})}


@router.get("/export")
def export_audit(
    before: int | None = Query(None, ge=1),
    filters: AuditFilter = Depends(audit_filter),
    user: User = Depends(require_everything("approver")),
    audit: AuditService = Depends(get_audit_service),
):
    result = listed(audit.list(200, before, filters), 200)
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
