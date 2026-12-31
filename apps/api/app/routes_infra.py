"""Stacks of the Terraform page: plan, approval, apply, remove. Every step is bound to the plan people saw."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import connections, infra
from .approvals import ApprovalError
from .auth import User, require_everything
from .collector_status import worker_state
from .deps import get_approval_service, get_audit_service, get_documents, get_status_store

router = APIRouter(prefix="/api/infra", tags=["infrastructure"])
HASH = r"^[a-f0-9]{64}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Order(Strict):
    name: str = Field(max_length=24)
    connection: str = Field(max_length=80)
    environment: Literal["dev", "staging", "production"]
    files: dict[str, str] = Field(min_length=1, max_length=80)
    request: str = Field(default="", max_length=4000)


class Seen(Strict):
    plan_sha256: str = Field(pattern=HASH)


class Run(Strict):
    approval_id: str = Field(min_length=1, max_length=100)
    expected_hash: str = Field(pattern=HASH)


def checked(work):
    try: return work()
    except infra.InfraError as error: raise HTTPException(error.status, detail={"code": error.code, **({"detail": error.detail} if error.detail else {})}) from None
    except ApprovalError as error: raise HTTPException(error.http_status, detail={"code": error.code}) from None


def working(status):
    if worker_state(status.all(), "provisioner") != "up": raise HTTPException(409, detail={"code": "provisioner_not_running"})


@router.get("")
def stacks(_: User = Depends(require_everything("operator")), documents=Depends(get_documents), status=Depends(get_status_store)):
    targets = [{"key": key, "name": d["name"], **{k: d["values"][k] for k in ("account_id", "region", "prefix")}} for key, d in documents.list(connections.KIND) if d["kind"] == "aws_deploy" and d["enabled"]]
    return {"runner": worker_state(status.all(), "provisioner"), "targets": sorted(targets, key=lambda t: t["name"]), "items": [infra.view(d) for _k, d in documents.list(infra.KIND)]}


@router.get("/{name}")
def stack(name: str, _: User = Depends(require_everything("operator")), documents=Depends(get_documents)):
    document = documents.get(infra.KIND, name)
    if document is None: raise HTTPException(404, detail={"code": "stack_not_found"})
    return infra.view(document, full=True)


@router.post("", status_code=202)
def plan(body: Order, user: User = Depends(require_everything("operator")), documents=Depends(get_documents), status=Depends(get_status_store), audit=Depends(get_audit_service)):
    working(status)
    document = checked(lambda: infra.order_plan(documents, name=body.name, connection=body.connection, environment=body.environment, files=body.files, user=user.username, request=body.request))
    audit.record(user.username, "infra.plan_asked", body.name, {"connection": body.connection, "environment": body.environment, "files_sha256": document["digest"]})
    return infra.view(document)


@router.post("/{name}/remove", status_code=202)
def remove(name: str, user: User = Depends(require_everything("operator")), documents=Depends(get_documents), status=Depends(get_status_store), audit=Depends(get_audit_service)):
    """Plans the removal of everything in the stack. Like any other plan it changes nothing until it is approved."""
    working(status)
    document = checked(lambda: infra.order_removal(documents, name, user.username))
    audit.record(user.username, "infra.removal_asked", name, {})
    return infra.view(document)


@router.post("/{name}/approval", status_code=201)
def approval(name: str, body: Seen, user: User = Depends(require_everything("operator")), documents=Depends(get_documents), approvals=Depends(get_approval_service)):
    found = checked(lambda: infra.ask_approval(documents, approvals, name, body.plan_sha256, user))
    return {"approval_id": found.id, "action_hash": found.action_hash, "required_approvals": found.required_approvals, "expires_at": found.expires_at.isoformat()}


@router.post("/{name}/apply", status_code=202)
def apply(name: str, body: Run, user: User = Depends(require_everything("admin")), documents=Depends(get_documents), approvals=Depends(get_approval_service), status=Depends(get_status_store), audit=Depends(get_audit_service)):
    working(status)
    document = checked(lambda: infra.order_apply(documents, approvals, name, body.approval_id, body.expected_hash, user))
    audit.record(user.username, "infra.apply_ordered", name, {"approval_id": body.approval_id, "operation": document["operation"], "plan_sha256": document["plan"]["sha256"]})
    return infra.view(document)


@router.post("/{name}/forget")
def forget(name: str, user: User = Depends(require_everything("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    checked(lambda: infra.forget(documents, name, user.username))
    audit.record(user.username, "infra.forgotten", name, {})
    return {"name": name}
