"""Sign-in and account management for AUTH_MODE=local. In oidc mode only /api/auth/config answers."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .auth import User, current_user, get_local_auth, require_role
from .config import settings
from .deps import get_audit_service
from .local_auth import LocalAuthError, public_view

router = APIRouter(prefix="/api/auth", tags=["auth"])
Role = Literal["viewer", "operator", "approver", "admin"]


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Login(Strict):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class ChangePassword(Strict):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class NewUser(Strict):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)
    role: Role


class UpdateUser(Strict):
    role: Role | None = None
    disabled: bool | None = None
    password: str | None = Field(default=None, min_length=1, max_length=200)


def checked(fn):
    try:
        return fn()
    except LocalAuthError as error:
        raise HTTPException(error.status, detail={"code": error.code}) from None


@router.get("/config")
def config():
    """Public: tells the sign-in page which form to show. No secrets."""
    return {"mode": settings.auth_mode, "default_language": settings.default_language}


@router.post("/login")
def login(body: Login, auth=Depends(get_local_auth), audit=Depends(get_audit_service)):
    username = body.username.strip().lower()
    try:
        token, row = auth.login(username, body.password)
    except LocalAuthError as error:
        # Record known accounts only, so guessing names cannot fill the audit log with arbitrary text.
        if auth.store.get(username):
            audit.record(username, "auth.login_failed", "", {"reason": error.code})
        raise HTTPException(error.status, detail={"code": error.code}) from None
    audit.record(row["username"], "auth.login", "", {})
    return {"access_token": token, "expires_in": auth.session_minutes * 60, "must_change": row["must_change"]}


@router.post("/password")
def change_password(body: ChangePassword, user: User = Depends(current_user), auth=Depends(get_local_auth), audit=Depends(get_audit_service)):
    row = checked(lambda: auth.change_password(user.username, body.current_password, body.new_password))
    audit.record(user.username, "auth.password_changed", user.username, {})
    return {"access_token": auth.issue(row), "expires_in": auth.session_minutes * 60, "must_change": False}


@router.get("/users")
def users(_: User = Depends(require_role("admin")), auth=Depends(get_local_auth)):
    return {"items": [public_view(r) for r in auth.store.list()]}


@router.post("/users", status_code=201)
def create_user(body: NewUser, user: User = Depends(require_role("admin")), auth=Depends(get_local_auth), audit=Depends(get_audit_service)):
    row = checked(lambda: auth.create(body.username.strip().lower(), body.password, body.role))
    audit.record(user.username, "auth.user_created", row["username"], {"role": row["role"]})
    return public_view(row)


@router.post("/users/{username}")
def update_user(username: str, body: UpdateUser, user: User = Depends(require_role("admin")), auth=Depends(get_local_auth), audit=Depends(get_audit_service)):
    row = checked(lambda: auth.update(username, role=body.role, disabled=body.disabled, password=body.password))
    audit.record(user.username, "auth.user_updated", username,
                 {"role": body.role, "disabled": body.disabled, "password_reset": body.password is not None})
    return public_view(row)
