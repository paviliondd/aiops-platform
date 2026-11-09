from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from .auth import User, require_role
from .deps import get_audit_service
from .iac_catalog import catalog

router = APIRouter(prefix="/api/iac/templates")


def get_catalog():
    try:
        return catalog()
    except (OSError, ValueError):
        raise HTTPException(503, detail={"code": "iac_catalog_invalid"}) from None


def selected(provider, slug):
    item = get_catalog().get((provider, slug))
    if item is None:
        raise HTTPException(404, detail={"code": "iac_template_not_found"})
    return item


class ExportRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    parameters: dict[Annotated[str, StringConstraints(max_length=32)], Annotated[str, StringConstraints(max_length=64)]] = Field(default_factory=dict, max_length=8)


@router.get("")
def list_templates(user: User = Depends(require_role("viewer")), audit=Depends(get_audit_service)):
    items = [item.summary() for item in get_catalog().values()]
    audit.record(user.username, "iac.catalog_read", "", {"count": len(items)})
    return {"items": items}


@router.get("/{provider}/{slug}")
def read_template(provider: str, slug: str, user: User = Depends(require_role("viewer")), audit=Depends(get_audit_service)):
    item = selected(provider, slug)
    audit.record(user.username, "iac.template_read", f"{provider}/{slug}", {"digest": item.digest})
    return {**item.summary(), "files": item.files}


@router.post("/{provider}/{slug}/export")
def export_template(provider: str, slug: str, body: ExportRequest,
                    user: User = Depends(require_role("operator")), audit=Depends(get_audit_service)):
    item = selected(provider, slug)
    if item.digest != body.digest:
        raise HTTPException(409, detail={"code": "iac_template_changed"})
    try:
        content = item.bundle(body.parameters)
    except ValueError:
        raise HTTPException(422, detail={"code": "iac_parameters_invalid"}) from None
    audit.record(user.username, "iac.template_exported", f"{provider}/{slug}",
                 {"template_digest": item.digest, "bundle_sha256": sha256(content).hexdigest()})
    return Response(content, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{provider}-{slug}-{item.manifest.version}.zip"',
        "Cache-Control": "no-store",
    })
