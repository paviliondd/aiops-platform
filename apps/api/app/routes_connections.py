"""Connections from the interface. Administrators only. Credentials go in and never come out."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import connections
from .auth import User, require_role
from .config import settings
from .deps import get_audit_service, get_documents
from .routes_clusters import get_registry

router = APIRouter(prefix="/api/connections", tags=["connections"])


class Values(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str = Field(max_length=40)
    name: str = Field(default="", max_length=60)
    values: dict[str, str] = Field(max_length=20)
    enabled: bool = True


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


def checked(work):
    try: return work()
    except connections.ConnectionProblem as error: raise HTTPException(error.status, detail={"code": error.code, **({"field": error.field} if error.field else {})}) from None


@router.get("")
def listing(_: User = Depends(require_role("admin")), documents=Depends(get_documents), registry=Depends(get_registry)):
    saved = [connections.view(key, d) for key, d in documents.list(connections.KIND) if d["kind"] in connections.KINDS]
    return {"items": sorted(saved, key=lambda c: (c["group"], c["key"])), "declared": connections.declared(), "kinds": [k.public() for k in connections.KINDS.values()],
            "clusters": [{"id": c.id, "display_name": c.display_name} for c in registry.clusters.values()], "ready": len(settings.connections_key or settings.local_auth_secret) >= 32}


@router.post("", status_code=201)
def save(body: Values, user: User = Depends(require_role("admin")), documents=Depends(get_documents), registry=Depends(get_registry), audit=Depends(get_audit_service)):
    key = checked(lambda: connections.save(documents, body.kind, body.name.strip(), body.values, body.enabled, user.username, set(registry.clusters)))
    document = documents.get(connections.KIND, key)
    # Names of what was set, never a value: an address can already say too much.
    audit.record(user.username, "connection.saved", key, {"kind": body.kind, "enabled": body.enabled, "fields": sorted(document["values"]), "secrets": document["secrets"]})
    return connections.view(key, document)


@router.post("/{key}/test")
def test(key: str, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    result = checked(lambda: connections.test(documents, key))
    audit.record(user.username, "connection.tested", key, {"result": result["code"]})
    return result


@router.post("/{key}/switch")
def switch(key: str, body: Switch, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    checked(lambda: connections.switch(documents, key, body.enabled, user.username))
    audit.record(user.username, "connection.enabled" if body.enabled else "connection.disabled", key, {})
    return connections.view(key, documents.get(connections.KIND, key))


@router.post("/{key}/delete")
def delete(key: str, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    checked(lambda: connections.remove(documents, key))
    audit.record(user.username, "connection.deleted", key, {})
    return {"key": key}
