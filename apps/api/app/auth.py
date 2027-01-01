"""Xac thuc OIDC (JWT tu Keycloak) va phan quyen theo vai tro.

Nguyen tac: mac dinh TU CHOI. Token sai chu ky / het han / sai issuer / sai client -> 401.
Dang nhap dung nhung thieu vai tro -> 403 (va duoc ghi vao Audit Log).
"""

from dataclasses import dataclass

import jwt
from functools import lru_cache

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError

from .audit import AuditService
from .config import settings
from .deps import get_audit_service, get_documents
from . import teams
from .local_auth import LocalAuth, LocalAuthError, PostgresUserStore

# Thu tu tang dan: vai tro cao hon bao gom quyen cua vai tro thap hon.
ROLE_RANK: dict[str, int] = {"viewer": 1, "operator": 2, "approver": 3, "admin": 4}

_bearer = HTTPBearer(auto_error=False)
_jwks_client: PyJWKClient | None = None


@dataclass(frozen=True)
class User:
    sub: str
    username: str
    email: str | None
    roles: list[str]
    role: str | None  # vai tro cao nhat trong cac vai tro hop le
    # None: every cluster the installer opened to this person. Otherwise cluster id to namespaces, ("*",) for all of them.
    scopes: dict[str, list[str]] | None = None
    must_change: bool = False  # holds a temporary password and may only set a new one


def get_signing_key(token: str):
    """Lay khoa cong khai de kiem chu ky token (tach rieng de test thay the duoc)."""
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = PyJWKClient(settings.oidc_jwks_url, cache_keys=True)
    return _jwks_client.get_signing_key_from_jwt(token).key


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def highest_role(roles: list[str]) -> str | None:
    known = [r for r in roles if r in ROLE_RANK]
    return max(known, key=lambda r: ROLE_RANK[r]) if known else None


@lru_cache(maxsize=1)
def _local_auth() -> LocalAuth:
    return LocalAuth(PostgresUserStore(settings.database_url), settings.local_auth_secret, settings.local_session_minutes)


def get_local_auth() -> LocalAuth:
    if settings.auth_mode != "local":
        raise HTTPException(status_code=404, detail={"code": "local_auth_disabled"})
    try:
        return _local_auth()
    except LocalAuthError as error:
        raise HTTPException(status_code=error.status, detail={"code": error.code}) from None


# A person holding a temporary password may only see who they are and set a new one.
_BEFORE_PASSWORD_CHANGE = {"/api/me", "/api/auth/password"}


def _local_user(token: str, path: str, auth: LocalAuth, documents) -> "User":
    try:
        row = auth.verify(token)
    except LocalAuthError:
        raise _unauthorized("Token khong hop le hoac da het han") from None
    if row["must_change"] and path not in _BEFORE_PASSWORD_CHANGE:
        raise HTTPException(status_code=403, detail={"code": "password_change_required"})
    return account_user(row, documents)


def account_user(row, documents) -> "User":
    limits = None if row["role"] == "admin" or row["teams"] is None else teams.scopes_of(documents(), row["teams"])
    return User(sub="local:" + row["username"], username=row["username"], email=None, roles=[row["role"]], role=row["role"], scopes=limits, must_change=bool(row["must_change"]))


def current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _unauthorized("Thieu token")

    token = creds.credentials
    if settings.auth_mode == "local":
        provider = request.app.dependency_overrides.get(get_local_auth, get_local_auth)
        return _local_user(token, request.url.path, provider(), request.app.dependency_overrides.get(get_documents, get_documents))
    try:
        key = get_signing_key(token)
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "iss", "sub"], "verify_aud": False},
        )
    except PyJWKClientConnectionError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Khong ket noi duoc may chu dang nhap (JWKS)",
        )
    except jwt.PyJWTError:
        # Gop moi loi token (chu ky, het han, issuer...) thanh 401, khong lo chi tiet
        raise _unauthorized("Token khong hop le hoac da het han")

    # Token phai duoc cap cho dung client cua he thong nay
    if claims.get("azp") != settings.oidc_client_id:
        raise _unauthorized("Token khong danh cho ung dung nay")

    roles = list(claims.get("realm_access", {}).get("roles", []))
    return User(
        sub=claims["sub"],
        username=claims.get("preferred_username", claims["sub"]),
        email=claims.get("email"),
        roles=roles,
        role=highest_role(roles),
    )


def require_role(minimum: str):
    """Dependency: yeu cau vai tro >= minimum (viewer < operator < approver < admin)."""
    if minimum not in ROLE_RANK:
        raise ValueError(f"Vai tro khong hop le: {minimum}")

    def checker(
        request: Request,
        user: User = Depends(current_user),
        audit: AuditService = Depends(get_audit_service),
    ) -> User:
        rank = ROLE_RANK.get(user.role or "", 0)
        if rank < ROLE_RANK[minimum]:
            # Ghi nhan no luc truy cap trai quyen; loi ghi log khong duoc doi 403 thanh 500
            try:
                audit.record(
                    user.username, "authz.denied", f"{request.method} {request.url.path}",
                    {"required_role": minimum, "actual_role": user.role},
                )
            except Exception:
                pass
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Can vai tro toi thieu: {minimum}",
            )
        return user

    return checker


def require_everything(minimum: str):
    """For pages that show the whole installation at once, such as the audit log. People limited to teams do not see them."""
    role = require_role(minimum)

    def checker(user: User = Depends(role)) -> User:
        if user.scopes is not None: raise HTTPException(status_code=403, detail={"code": "needs_every_namespace"})
        return user

    return checker
