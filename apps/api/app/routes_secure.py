from fastapi import APIRouter, Depends

from .audit import AuditService
from .auth import User, current_user, require_role
from .clusters import sees_everywhere
from .deps import get_audit_service
from .routes_clusters import get_registry

router = APIRouter(prefix="/api")


@router.get("/me")
def me(user: User = Depends(current_user), registry=Depends(get_registry)) -> dict:
    """Thong tin nguoi dang nhap (bat ky ai da dang nhap)."""
    return {
        "username": user.username,
        "email": user.email,
        "roles": user.roles,
        "role": user.role,
        "scopes": user.scopes,
        "must_change": user.must_change,
        "everywhere": sees_everywhere(registry, user),
    }


@router.get("/secure/read")
def secure_read(user: User = Depends(require_role("viewer"))) -> dict:
    return {"ok": True, "action": "read", "by": user.username}


@router.post("/secure/write")
def secure_write(
    user: User = Depends(require_role("approver")),
    audit: AuditService = Depends(get_audit_service),
) -> dict:
    """Mau cho hanh dong GHI: chi approver/admin. Moi hanh dong ghi deu vao Audit Log (P8)."""
    audit.record(user.username, "secure.write", "demo", {"role": user.role})
    return {"ok": True, "action": "write", "by": user.username}


@router.get("/secure/admin")
def secure_admin(user: User = Depends(require_role("admin"))) -> dict:
    return {"ok": True, "action": "admin", "by": user.username}
