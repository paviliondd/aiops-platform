"""Built-in accounts for installs without an external identity provider (AUTH_MODE=local).

Passwords are stored as scrypt hashes. Sessions are short signed tokens; every request re-reads the account,
so disabling a user, changing a role or resetting a password takes effect immediately.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

import jwt
from psycopg.types.json import Jsonb

from . import db

ISSUER = "aiops-local"
ROLES = ("viewer", "operator", "approver", "admin")
USERNAME = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?")
MIN_PASSWORD = 12
MAX_FAILURES = 5
MAX_PENDING = 50
LOCK = timedelta(minutes=5)
N, R, P = 2**14, 8, 1
KEEP = object()  # an update that says nothing about teams leaves them alone


class LocalAuthError(Exception):
    def __init__(self, code: str, status: int):
        self.code, self.status = code, status
        super().__init__(code)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=32)
    return f"scrypt${N}${R}${P}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        name, n, r, p, salt, digest = stored.split("$")
        if name != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except ValueError:
        return False


_DUMMY = hash_password(secrets.token_hex(16))


def validate_password(password: str, username: str) -> None:
    if not MIN_PASSWORD <= len(password) <= 200 or len(set(password)) < 5 or username.casefold() in password.casefold():
        raise LocalAuthError("weak_password", 422)


FIELDS = ("username", "password_hash", "role", "disabled", "must_change", "token_version", "failed_attempts", "locked_until", "created_at", "status", "display_name", "note", "teams", "last_login_at")


class MemoryUserStore:
    def __init__(self):
        self.rows, self.lock = {}, threading.RLock()

    def get(self, username):
        with self.lock:
            return copy.copy(self.rows.get(username))

    def list(self):
        with self.lock:
            return [copy.copy(r) for _, r in sorted(self.rows.items())]

    def create(self, row):
        with self.lock:
            if row["username"] in self.rows:
                return False
            self.rows[row["username"]] = copy.copy(row)
            return True

    def discard(self, username):
        with self.lock:
            if (self.rows.get(username) or {}).get("status") != "pending": return False
            del self.rows[username]
            return True

    def mutate(self, username, change):
        with self.lock:
            row = self.rows.get(username)
            if row is None:
                raise LocalAuthError("user_not_found", 404)
            others = [r for r in self.rows.values() if r["username"] != username]
            row.update(change(copy.copy(row), others))
            return copy.copy(row)


class PostgresUserStore:
    def __init__(self, url):
        self.url = url

    def conn(self):
        db.ensure_schema(self.url)
        return db.connect(self.url)

    def get(self, username):
        with self.conn() as c:
            return c.execute("SELECT * FROM local_users WHERE username=%s", (username,)).fetchone()

    def list(self):
        with self.conn() as c:
            return c.execute("SELECT * FROM local_users ORDER BY username").fetchall()

    def create(self, row):
        with self.conn() as c:
            return c.execute("INSERT INTO local_users (username, password_hash, role, must_change, status, display_name, note, teams) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
                             "ON CONFLICT DO NOTHING RETURNING username",
                             (row["username"], row["password_hash"], row["role"], row["must_change"], row["status"], row["display_name"], row["note"],
                              None if row["teams"] is None else Jsonb(row["teams"]))).fetchone() is not None

    def discard(self, username):
        """Only a request that nobody accepted. An account that was ever used stays, because the audit log names it."""
        with self.conn() as c:
            return c.execute("DELETE FROM local_users WHERE username=%s AND status='pending' RETURNING username", (username,)).fetchone() is not None

    def mutate(self, username, change):
        with self.conn() as c:
            # Lock every row so two admins cannot remove each other at the same time.
            rows = {r["username"]: r for r in c.execute("SELECT * FROM local_users ORDER BY username FOR UPDATE").fetchall()}
            if username not in rows:
                raise LocalAuthError("user_not_found", 404)
            row = rows.pop(username)
            row = {**row, **change(copy.copy(row), list(rows.values()))}
            c.execute("UPDATE local_users SET password_hash=%(password_hash)s, role=%(role)s, disabled=%(disabled)s, must_change=%(must_change)s, "
                      "token_version=%(token_version)s, failed_attempts=%(failed_attempts)s, locked_until=%(locked_until)s, status=%(status)s, display_name=%(display_name)s, "
                      "teams=%(teams_json)s, last_login_at=%(last_login_at)s WHERE username=%(username)s", {**row, "teams_json": None if row["teams"] is None else Jsonb(row["teams"])})
            return row


def new_row(username, password, role, must_change, *, status="active", display_name="", note="", teams=None):
    return {"username": username, "password_hash": hash_password(password), "role": role, "disabled": False, "must_change": must_change,
            "token_version": 1, "failed_attempts": 0, "locked_until": None, "created_at": datetime.now(timezone.utc),
            "status": status, "display_name": display_name, "note": note, "teams": teams, "last_login_at": None}


def public_view(row):
    return {"username": row["username"], "role": row["role"], "disabled": row["disabled"], "must_change": row["must_change"],
            "locked": bool(row["locked_until"] and row["locked_until"] > datetime.now(timezone.utc)), "created_at": row["created_at"].isoformat(),
            "status": row["status"], "display_name": row["display_name"], "note": row["note"], "teams": row["teams"], "last_login_at": row["last_login_at"] and row["last_login_at"].isoformat()}


class LocalAuth:
    def __init__(self, store, secret: str, session_minutes: int = 480):
        if len(secret) < 32:
            raise LocalAuthError("local_auth_not_configured", 503)
        self.store, self.secret, self.session_minutes = store, secret, session_minutes

    def bootstrap(self, username: str, password: str) -> bool:
        """Create the first admin once. Later changes to the bootstrap password have no effect."""
        if not password or self.store.list():
            return False
        self._names(username, "admin")
        return self.store.create(new_row(username, password, "admin", False))

    @staticmethod
    def _names(username, role):
        if not USERNAME.fullmatch(username):
            raise LocalAuthError("invalid_username", 422)
        if role not in ROLES:
            raise LocalAuthError("invalid_role", 422)

    def login(self, username: str, password: str, now=None) -> tuple[str, dict]:
        now = now or datetime.now(timezone.utc)
        row = self.store.get(username)
        valid = check_password(password, row["password_hash"] if row else _DUMMY)
        if row is None or row["disabled"]:
            raise LocalAuthError("invalid_credentials", 401)
        if row["locked_until"] and row["locked_until"] > now:
            # Only someone who knows the password learns that the account exists and is locked.
            raise LocalAuthError("account_locked", 429) if valid else LocalAuthError("invalid_credentials", 401)
        if not valid:
            def failed(current, _):
                count = current["failed_attempts"] + 1
                return {"failed_attempts": 0 if count >= MAX_FAILURES else count, "locked_until": now + LOCK if count >= MAX_FAILURES else None}
            self.store.mutate(username, failed)
            raise LocalAuthError("invalid_credentials", 401)
        # Said only to someone who knows the password, so a stranger cannot learn which names are waiting.
        if row["status"] != "active": raise LocalAuthError("account_pending", 403)
        row = self.store.mutate(username, lambda *_: {"failed_attempts": 0, "locked_until": None, "last_login_at": now})
        return self.issue(row), row

    def issue(self, row) -> str:
        now = int(time.time())
        return jwt.encode({"iss": ISSUER, "sub": "local:" + row["username"], "ver": row["token_version"], "iat": now,
                           "exp": now + self.session_minutes * 60}, self.secret, algorithm="HS256")

    def verify(self, token: str) -> dict:
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"], issuer=ISSUER, options={"require": ["exp", "iss", "sub"]})
        except jwt.PyJWTError:
            raise LocalAuthError("invalid_token", 401) from None
        row = self.store.get(claims["sub"].removeprefix("local:"))
        if row is None or row["disabled"] or row["status"] != "active" or row["token_version"] != claims.get("ver"):
            raise LocalAuthError("invalid_token", 401)
        return row

    def change_password(self, username, current, new):
        row = self.store.get(username)
        if row is None or not check_password(current, row["password_hash"]):
            raise LocalAuthError("invalid_credentials", 401)
        if hmac.compare_digest(current.encode(), new.encode()):
            raise LocalAuthError("password_unchanged", 422)
        validate_password(new, username)
        hashed = hash_password(new)
        return self.store.mutate(username, lambda r, _: {"password_hash": hashed, "must_change": False, "token_version": r["token_version"] + 1})

    def request(self, username, password, display_name="", note=""):
        """Someone asks for an account. It can do nothing until an administrator accepts it. False when the name is taken."""
        self._names(username, "viewer")
        validate_password(password, username)
        if sum(r["status"] == "pending" for r in self.store.list()) >= MAX_PENDING: raise LocalAuthError("too_many_requests", 429)
        return self.store.create(new_row(username, password, "viewer", False, status="pending", display_name=display_name, note=note, teams=[]))

    def accept(self, username, role, teams):
        self._names(username, role)

        def change(row, _):
            if row["status"] != "pending": raise LocalAuthError("request_not_found", 404)
            return {"status": "active", "role": role, "teams": teams, "token_version": row["token_version"] + 1}
        return self.store.mutate(username, change)

    def reject(self, username):
        if not self.store.discard(username): raise LocalAuthError("request_not_found", 404)

    def create(self, username, password, role, *, teams=None, display_name="", must_change=True):
        self._names(username, role)
        validate_password(password, username)
        row = new_row(username, password, role, must_change, teams=teams, display_name=display_name)
        if not self.store.create(row):
            raise LocalAuthError("user_exists", 409)
        return row

    def update(self, username, *, role=None, disabled=None, password=None, must_change=True, teams=KEEP):
        if role is not None:
            self._names(username, role)
        if password is not None:
            validate_password(password, username)
            hashed = hash_password(password)

        def change(row, others):
            if row["status"] != "active": raise LocalAuthError("account_pending", 409)
            out = {"token_version": row["token_version"] + 1}
            if teams is not KEEP: out["teams"] = teams
            if role is not None: out["role"] = role
            if disabled is not None: out["disabled"] = disabled
            if password is not None: out.update(password_hash=hashed, must_change=must_change, failed_attempts=0, locked_until=None)
            keeps_admin = out.get("role", row["role"]) == "admin" and not out.get("disabled", row["disabled"])
            if not keeps_admin and not any(r["role"] == "admin" and not r["disabled"] and r["status"] == "active" for r in others):
                raise LocalAuthError("last_admin", 409)
            return out
        return self.store.mutate(username, change)


def main() -> None:
    """Recovery for someone who can already exec into the API pod: python -m app.local_auth reset NAME"""
    import argparse
    import sys

    from .audit import AuditService, PostgresAuditStore
    from .config import settings

    parser = argparse.ArgumentParser(prog="python -m app.local_auth")
    parser.add_argument("command", choices=["reset"])
    parser.add_argument("username")
    parser.add_argument("--stdin", action="store_true", help="read the new password from standard input; it stays valid until changed")
    args = parser.parse_args()
    auth = LocalAuth(PostgresUserStore(settings.database_url), settings.local_auth_secret)
    password = sys.stdin.read().strip() if args.stdin else secrets.token_urlsafe(18)
    try:
        auth.update(args.username, password=password, disabled=False, must_change=not args.stdin)
    except LocalAuthError as error:
        parser.exit(1, f"{error.code}\n")
    AuditService(PostgresAuditStore(settings.database_url)).record("local-recovery", "auth.password_reset", args.username, {"via": "pod_exec"})
    if not args.stdin: print(f"Temporary password for {args.username} (shown once, change it at sign in): {password}")


if __name__ == "__main__":
    main()
