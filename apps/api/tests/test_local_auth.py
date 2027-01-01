from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import auth, main
from app.config import settings
from app.local_auth import LocalAuth, LocalAuthError, MemoryUserStore, PostgresUserStore, check_password, hash_password

from .conftest import TEST_DB_URL
from .helpers import bearer, make_token

SECRET, FIRST = "s" * 40, "correct horse battery"


@pytest.fixture
def local(backend, monkeypatch):
    service = LocalAuth(MemoryUserStore() if backend == "memory" else PostgresUserStore(TEST_DB_URL), SECRET)
    service.bootstrap("admin", FIRST)
    monkeypatch.setattr(settings, "auth_mode", "local")
    main.app.dependency_overrides[auth.get_local_auth] = lambda: service
    return service, TestClient(main.app)


def login(client, username="admin", password=FIRST):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_password_hashing():
    stored = hash_password("abc")
    assert check_password("abc", stored) and not check_password("abd", stored) and "abc" not in stored
    assert not check_password("abc", "garbage") and not check_password("abc", "md5$1$1$1$00$00")


def test_login_and_role(local):
    _, client = local
    assert login(client, password="wrong").status_code == 401 and login(client, "nobody").json() == login(client, "nobody2").json()
    token = login(client).json()["access_token"]
    me = client.get("/api/me", headers=bearer(token)).json()
    assert me["username"] == "admin" and me["role"] == "admin"
    assert client.get("/api/me", headers=bearer(token[:-3] + "abc")).status_code == 401


def test_oidc_tokens_and_forged_algorithms_are_refused(local):
    import jwt
    _, client = local
    assert client.get("/api/me", headers=bearer(make_token(["admin"]))).status_code == 401
    claims = {"iss": "aiops-local", "sub": "local:admin", "ver": 1, "exp": 9999999999}
    for forged in (jwt.encode(claims, "", algorithm="none"), jwt.encode(claims, "x" * 40, algorithm="HS256")):
        assert client.get("/api/me", headers=bearer(forged)).status_code == 401


def test_lockout_after_repeated_failures(local):
    service, client = local
    for _ in range(5): login(client, password="wrong")
    assert login(client).json()["detail"]["code"] == "account_locked"
    assert login(client, password="wrong").json()["detail"]["code"] == "invalid_credentials"
    service.login("admin", FIRST, now=datetime.now(timezone.utc) + timedelta(minutes=6))


def test_new_user_must_change_password_first(local):
    _, client = local
    admin = bearer(login(client).json()["access_token"])
    body = {"username": "Alice", "password": "temporary-pass-1", "role": "operator"}
    assert client.post("/api/auth/users", headers=admin, json={**body, "password": "short"}).json()["detail"]["code"] == "weak_password"
    assert client.post("/api/auth/users", headers=admin, json=body).json()["username"] == "alice"
    assert client.post("/api/auth/users", headers=admin, json=body).status_code == 409
    first = login(client, "alice", "temporary-pass-1").json()
    alice = bearer(first["access_token"])
    assert client.get("/api/me", headers=alice).json()["must_change"]  # the interface asks here and then shows the form
    assert first["must_change"] and client.get("/api/clusters", headers=alice).json()["detail"]["code"] == "password_change_required"
    changed = client.post("/api/auth/password", headers=alice, json={"current_password": "temporary-pass-1", "new_password": "a much better one"}).json()
    assert client.get("/api/me", headers=alice).status_code == 401  # the old session ended
    assert client.get("/api/me", headers=bearer(changed["access_token"])).json()["role"] == "operator"
    assert not client.get("/api/me", headers=bearer(changed["access_token"])).json()["must_change"]
    assert client.get("/api/auth/users", headers=bearer(changed["access_token"])).status_code == 403


def test_role_change_and_disable_apply_immediately(local):
    service, client = local
    service.store.create({**service.store.get("admin"), "username": "bob", "role": "operator", "must_change": False})
    admin, bob = bearer(login(client).json()["access_token"]), bearer(login(client, "bob").json()["access_token"])
    assert client.get("/api/me", headers=bob).json()["role"] == "operator"
    client.post("/api/auth/users/bob", headers=admin, json={"disabled": True})
    assert client.get("/api/me", headers=bob).status_code == 401 and login(client, "bob").status_code == 401


def test_last_admin_cannot_be_removed(local):
    service, client = local
    admin = bearer(login(client).json()["access_token"])
    for change in ({"role": "viewer"}, {"disabled": True}):
        assert client.post("/api/auth/users/admin", headers=admin, json=change).json()["detail"]["code"] == "last_admin"


def test_bootstrap_runs_once_and_secret_is_required(local):
    service, _ = local
    assert service.bootstrap("admin2", "another long password") is False and len(service.store.list()) == 1
    with pytest.raises(LocalAuthError): LocalAuth(MemoryUserStore(), "short")


def test_routes_are_absent_in_oidc_mode():
    client = TestClient(main.app)
    assert client.get("/api/auth/config").json()["mode"] == "oidc"
    assert login(client).json()["detail"]["code"] == "local_auth_disabled"
