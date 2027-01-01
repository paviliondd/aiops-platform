"""How people get an account and what they may reach: requests from the sign-in page, invitations and teams. AUTH_MODE=local only."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from aiops_scrubber import scrub_text
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import teams
from .auth import User, get_local_auth, require_role
from .config import settings
from .deps import get_audit_service, get_documents
from .local_auth import LocalAuthError, public_view
from .routes_clusters import get_registry
from .routes_local_auth import Role, checked, some_team

router = APIRouter(prefix="/api/auth", tags=["people"])
INVITES, MAX_INVITES = "invite", 200


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class Request(Strict):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)
    display_name: str = Field(default="", max_length=80, pattern=r"^[^\r\n<>]*$")
    note: str = Field(default="", max_length=300)


class Accept(Strict):
    role: Role
    teams: list[str] | None = Field(max_length=50)  # required: whoever accepts has to say how much this person sees


class Invite(Strict):
    role: Role
    teams: list[str] | None = Field(max_length=50)
    hours: int = Field(default=72, ge=1, le=720)
    note: str = Field(default="", max_length=100)


class Join(Strict):
    token: str = Field(min_length=20, max_length=100)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)
    display_name: str = Field(default="", max_length=80, pattern=r"^[^\r\n<>]*$")


class Check(Strict):
    token: str = Field(min_length=20, max_length=100)


class Registration(Strict):
    enabled: bool


class Limiter:
    """Few enough attempts that hashing passwords for strangers cannot keep the service busy."""

    def __init__(self, count, seconds): self.count, self.seconds, self.times, self.lock = count, seconds, deque(), threading.Lock()

    def check(self):
        with self.lock:
            now = time.monotonic()
            while self.times and now - self.times[0] > self.seconds: self.times.popleft()
            if len(self.times) >= self.count: raise HTTPException(429, detail={"code": "too_many_requests"})
            self.times.append(now)


strangers, visitors = Limiter(10, 60), Limiter(60, 60)


def registration_open(documents) -> bool: return settings.auth_mode == "local" and bool(documents.get("settings", "registration", {}).get("enabled"))


def digest(token): return hashlib.sha256(token.encode()).hexdigest()


def now(): return datetime.now(timezone.utc)


@router.post("/register", status_code=202)
def register(body: Request, auth=Depends(get_local_auth), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    """Public. The answer is the same whether or not the name is free, so nobody can list accounts this way."""
    if not registration_open(documents): raise HTTPException(403, detail={"code": "registration_closed"})
    strangers.check()
    name = body.username.lower()
    if checked(lambda: auth.request(name, body.password, body.display_name, scrub_text(body.note))): audit.record(name, "auth.account_requested", name, {})
    return {"status": "received"}


@router.post("/join", status_code=201)
def join(body: Join, auth=Depends(get_local_auth), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    """Public, but only with an invitation that an administrator made. It works once."""
    strangers.check()
    key, name = digest(body.token), body.username.lower()

    def take(invite):
        if invite is None or invite.get("used_by") or invite["until"] < now().isoformat(): raise LocalAuthError("invite_invalid", 404)
        return {**invite, "used_by": name}
    invite = checked(lambda: documents.update(INVITES, key, take))
    try: row = auth.create(name, body.password, invite["role"], teams=invite["teams"], display_name=body.display_name, must_change=False)
    except LocalAuthError as error:
        documents.update(INVITES, key, lambda d: {**d, "used_by": None})
        raise HTTPException(error.status, detail={"code": error.code}) from None
    audit.record(name, "auth.joined", name, {"role": row["role"], "teams": row["teams"], "invited_by": invite["created_by"]})
    return {"username": name}


@router.post("/join/check")
def check_invite(body: Check, _=Depends(get_local_auth), documents=Depends(get_documents)):
    """Public. Tells the holder of a link that it was used or is too old before they fill in the form."""
    visitors.check()
    invite = documents.get(INVITES, digest(body.token))
    if invite is None or invite.get("used_by") or invite["until"] < now().isoformat(): raise HTTPException(404, detail={"code": "invite_invalid"})
    return {"state": "open"}


@router.post("/registration")
def set_registration(body: Registration, user: User = Depends(require_role("admin")), _=Depends(get_local_auth), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    documents.put("settings", "registration", {"enabled": body.enabled})
    audit.record(user.username, "auth.registration_changed", "", {"enabled": body.enabled})
    return {"enabled": body.enabled}


@router.post("/users/{username}/accept")
def accept(username: str, body: Accept, user: User = Depends(require_role("admin")), auth=Depends(get_local_auth), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    some_team(documents, body.teams)
    row = checked(lambda: auth.accept(username, body.role, body.teams))
    audit.record(user.username, "auth.account_accepted", username, {"role": body.role, "teams": body.teams})
    return public_view(row)


@router.post("/users/{username}/reject")
def reject(username: str, user: User = Depends(require_role("admin")), auth=Depends(get_local_auth), audit=Depends(get_audit_service)):
    checked(lambda: auth.reject(username))
    audit.record(user.username, "auth.account_rejected", username, {})
    return {"username": username}


def invite_view(key, d): return {"id": key[:16], **{k: d[k] for k in ("role", "teams", "note", "until", "created_by", "used_by")}, "state": "used" if d["used_by"] else "expired" if d["until"] < now().isoformat() else "open"}


@router.get("/invites")
def invites(_: User = Depends(require_role("admin")), __=Depends(get_local_auth), documents=Depends(get_documents)):
    return {"items": [invite_view(key, d) for key, d in documents.list(INVITES)]}


@router.post("/invites", status_code=201)
def invite(body: Invite, user: User = Depends(require_role("admin")), _=Depends(get_local_auth), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    some_team(documents, body.teams)
    if len(documents.list(INVITES)) >= MAX_INVITES: raise HTTPException(409, detail={"code": "too_many_invites"})
    token = secrets.token_urlsafe(32)
    document = documents.put(INVITES, digest(token), {"role": body.role, "teams": body.teams, "note": body.note, "until": (now() + timedelta(hours=body.hours)).isoformat(), "created_by": user.username, "used_by": None})
    audit.record(user.username, "auth.invited", digest(token)[:16], {"role": body.role, "teams": body.teams, "hours": body.hours})
    # The part after "#" stays in the browser: no server, proxy or log on the way sees it. Shown once; only its hash is kept.
    return {**invite_view(digest(token), document), "path": (f"/{settings.panel_entry}" if settings.panel_entry else "") + "/join#" + token}


@router.post("/invites/{invite_id}/delete")
def revoke(invite_id: str, user: User = Depends(require_role("admin")), _=Depends(get_local_auth), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    key = next((key for key, _d in documents.list(INVITES) if key[:16] == invite_id), None)
    if key is None or not documents.delete(INVITES, key): raise HTTPException(404, detail={"code": "invite_invalid"})
    audit.record(user.username, "auth.invite_revoked", invite_id, {})
    return {"id": invite_id}


@router.get("/teams")
def list_teams(_: User = Depends(require_role("admin")), auth=Depends(get_local_auth), documents=Depends(get_documents), registry=Depends(get_registry)):
    from .clusters import namespaces_of
    people = auth.store.list()
    return {"items": [{**team.model_dump(), "members": [p["username"] for p in people if key in (p["teams"] or [])]} for key, team in sorted(teams.load(documents).items())],
            "clusters": [{"id": c.id, "display_name": c.display_name, "namespaces": list(namespaces_of(c))} for c in registry.clusters.values()]}


@router.post("/teams")
def save_team(body: teams.Team, user: User = Depends(require_role("admin")), _=Depends(get_local_auth), documents=Depends(get_documents), registry=Depends(get_registry), audit=Depends(get_audit_service)):
    for cluster, names in body.scopes.items():
        cfg = registry.clusters.get(cluster)
        if cfg is None or any(n != teams.ALL and not cfg.allows(n) for n in names): raise HTTPException(422, detail={"code": "scope_not_found"})
    documents.put(teams.KIND, body.id, body.model_dump())
    audit.record(user.username, "auth.team_saved", body.id, {"scopes": body.scopes})
    return body


@router.post("/teams/{team_id}/delete")
def delete_team(team_id: str, user: User = Depends(require_role("admin")), auth=Depends(get_local_auth), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    if any(team_id in (p["teams"] or []) for p in auth.store.list()) or any(team_id in (d["teams"] or []) and not d["used_by"] for _k, d in documents.list(INVITES)): raise HTTPException(409, detail={"code": "team_in_use"})
    if not documents.delete(teams.KIND, team_id): raise HTTPException(404, detail={"code": "team_not_found"})
    audit.record(user.username, "auth.team_deleted", team_id, {})
    return {"id": team_id}
