from fastapi import APIRouter, Depends, HTTPException

from .auth import User, require_role
from .aws_costs import CostContractError, registry
from .config import settings
from .deps import get_audit_service

router = APIRouter(prefix="/api/cloud/aws")


@router.get("/billing-scopes")
def billing_scopes(user: User = Depends(require_role("viewer")), audit=Depends(get_audit_service)):
    try:
        scopes = registry(settings.aws_billing_scopes)
    except CostContractError as error:
        raise HTTPException(503, detail={"code": str(error)}) from None
    # Cloud cost data requires an explicit subject grant even for app admins.
    items = [scope.public() for scope in scopes.values() if user.sub in scope.subjects]
    audit.record(user.username, "aws.billing_scopes_read", "", {"visible_count": len(items)})
    return {"items": items, "transport_enabled": False}
