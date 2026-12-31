"""Stacks: infrastructure that AIOps itself creates in AWS from the Terraform page.

planned -> approved by an administrator who did not ask for it -> exactly that plan is applied. The approval is bound to the hash of
the code and of the saved plan file, so neither can change afterwards. The work happens in a service of its own (provisioner.py);
this module holds the rules both sides share. Code and summary are readable, state and plan files are encrypted because Terraform
writes passwords into them.
"""
from __future__ import annotations

import base64
import json
import re
import zlib
from datetime import datetime, timedelta, timezone

from aiops_actions import content_hash

from . import connections
from .infra_check import CheckError, runnable
from .secretbox import box

KIND, BLOB = "stack", "stack-blob"
NAME = re.compile(r"[a-z][a-z0-9-]{1,22}[a-z0-9]")
WAITING, RUNNING = {"plan_waiting", "apply_waiting"}, {"planning", "applying"}
LEASE = timedelta(seconds=90)


class InfraError(Exception):
    def __init__(self, code, status=409, detail=""): self.code, self.status, self.detail = code, status, detail; super().__init__(code)


def now(): return datetime.now(timezone.utc)


def event(document, actor, what, **facts):
    return {**document, "updated_at": now().isoformat(), "history": [*document.get("history", []), {"at": now().isoformat(), "actor": actor, "what": what, **facts}][-60:]}


def put_blob(documents, stack, what, raw: bytes):
    owner = f"{stack}/{what}"
    documents.put(BLOB, owner, {"sealed": box().seal(base64.b64encode(zlib.compress(raw, 6)).decode(), BLOB + "/" + owner)})


def get_blob(documents, stack, what) -> bytes | None:
    owner = f"{stack}/{what}"
    found = documents.get(BLOB, owner)
    return zlib.decompress(base64.b64decode(box().open(found["sealed"], BLOB + "/" + owner))) if found else None


def resources_in(state: bytes) -> int:
    """How many things a Terraform state says exist. ValueError when it is not complete."""
    return sum(len(r.get("instances", [])) for r in json.loads(state).get("resources", []) if r.get("mode") == "managed")


def changed(documents, name, change):
    def apply(document):
        if document is None: raise InfraError("stack_not_found", 404)
        return change(document)
    return documents.update(KIND, name, apply)


def busy(document): return document["status"] in WAITING | RUNNING


def order_plan(documents, *, name, connection, environment, files, user, request=""):
    """Queue a plan for new or changed code. Nothing in AWS changes."""
    if not NAME.fullmatch(name): raise InfraError("stack_name_invalid", 422)
    if environment not in ("dev", "staging", "production"): raise InfraError("invalid_environment", 422)
    try: values, _ = connections.credentials(documents, connection, "aws_deploy")
    except connections.ConnectionProblem as error: raise InfraError(error.code, error.status) from None
    if not name.startswith(values["prefix"] + "-"): raise InfraError("name_needs_prefix", 422, values["prefix"] + "-")
    try: code = runnable(files)
    except CheckError as error: raise InfraError(error.code, 422, error.detail) from None
    code = settled(code, name, environment, values["region"])

    def change(document):
        if document and busy(document): raise InfraError("stack_busy")
        # A stack belongs to one account for life. Its state describes resources there and nowhere else.
        if document and (document["account_id"], document["region"]) != (values["account_id"], values["region"]) and document["resources"]: raise InfraError("stack_in_other_account")
        # The environment decides how many people approve. Calling production "dev" must not be a way around the second one.
        if document and document["resources"] and document["environment"] != environment: raise InfraError("stack_environment_fixed", detail=document["environment"])
        base = document or {"name": name, "created_by": user, "created_at": now().isoformat(), "resources": 0, "outputs": {}, "history": []}
        return event({**base, "environment": environment, "connection": connection, "account_id": values["account_id"], "region": values["region"], "files": code, "digest": content_hash(code), "request": request[:500],
                      "operation": "create", "status": "plan_waiting", "requested_by": user, "plan": None, "approval_id": None, "error": None, "progress": None}, user, "plan_asked")
    return documents.update(KIND, name, change)


def settled(code, name, environment, region):
    """Name, environment and region decide the approval and the limits of the role, so the form sets them, not the file."""
    values = json.loads(code.get("terraform.tfvars.json", "{}"))
    for key, value in (("name", name), ("environment", environment), ("region", region)):
        if f'variable "{key}"' in "\n".join(code.values()): values[key] = value
    return {**code, "terraform.tfvars.json": json.dumps(values, indent=2, sort_keys=True) + "\n"}


def order_removal(documents, name, user):
    def change(document):
        if busy(document): raise InfraError("stack_busy")
        if not document["resources"]: raise InfraError("nothing_to_remove")
        return event({**document, "operation": "destroy", "status": "plan_waiting", "requested_by": user, "plan": None, "approval_id": None, "error": None, "progress": None}, user, "removal_asked")
    return changed(documents, name, change)


def binding(document) -> dict:
    plan = document["plan"]
    return {"route": "infra_apply", "require_admin": True, "stack": document["name"], "operation": document["operation"], "connection": document["connection"], "account_id": document["account_id"], "region": document["region"],
            "files_sha256": document["digest"], "plan_sha256": plan["sha256"], "counts": plan["counts"], "changes": plan["changes"][:100]}


def ask_approval(documents, approvals, name, plan_sha256, user):
    document = documents.get(KIND, name)
    if document is None: raise InfraError("stack_not_found", 404)
    if document["status"] != "planned" or document["plan"]["sha256"] != plan_sha256: raise InfraError("plan_changed")
    if not any(document["plan"]["counts"].values()): raise InfraError("nothing_to_change")
    approval = approvals.create_bound(requested_by=user.username, role=user.role, environment=document["environment"], binding=binding(document))
    changed(documents, name, lambda d: event({**d, "approval_id": approval.id}, user.username, "approval_asked", approval_id=approval.id))
    return approval


def order_apply(documents, approvals, name, approval_id, expected_hash, user):
    """Uses the approval up, then queues. A second click, or a plan that changed since, gets nothing."""
    document = documents.get(KIND, name)
    if document is None: raise InfraError("stack_not_found", 404)
    approval = approvals.get(approval_id)
    if document["status"] != "planned" or approval.doc().get("binding") != binding(document): raise InfraError("plan_changed")
    approvals.consume_bound(approval_id, user=user.username, role=user.role, expected_hash=expected_hash)

    def change(d):
        if d["status"] != "planned" or d["plan"] != document["plan"] or d["digest"] != document["digest"]: raise InfraError("plan_changed")
        return event({**d, "status": "apply_waiting", "approval_id": approval_id, "applied_by": user.username}, user.username, "apply_ordered", approval_id=approval_id)
    return changed(documents, name, change)


def forget(documents, name, user):
    """Remove the record of a stack that owns nothing in AWS any more."""
    document = documents.get(KIND, name)
    if document is None: raise InfraError("stack_not_found", 404)
    if busy(document): raise InfraError("stack_busy")
    if document["resources"]: raise InfraError("stack_has_resources")
    for what in ("state", "plan"): documents.delete(BLOB, f"{name}/{what}")
    documents.delete(KIND, name)


def view(document, full=False) -> dict:
    keys = ("name", "environment", "connection", "account_id", "region", "status", "operation", "requested_by", "created_by", "created_at", "updated_at", "resources", "plan", "approval_id", "error", "progress", "outputs", "request", "digest")
    return {**{k: document.get(k) for k in keys}, **({"files": document["files"], "history": document["history"]} if full else {})}
