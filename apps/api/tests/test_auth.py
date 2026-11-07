import time

import pytest
from fastapi.testclient import TestClient

from app import auth, main

from .helpers import good_key as _good_key
from .helpers import make_token as _make
from .helpers import other_key as _other_key

client = TestClient(main.app)


def make_token(roles, *, key=None, **overrides):
    return _make(roles, key=key, **overrides)


def call(method, path, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.request(method, path, headers=headers)


# ---------- 401: xac thuc that bai ----------

def test_no_token_is_401():
    assert call("GET", "/api/me").status_code == 401


def test_garbage_token_is_401():
    assert call("GET", "/api/me", "khong-phai-jwt").status_code == 401


def test_expired_token_is_401():
    t = make_token(["admin"], exp=int(time.time()) - 10)
    assert call("GET", "/api/me", t).status_code == 401


def test_wrong_issuer_is_401():
    t = make_token(["admin"], iss="http://evil.example/realms/x")
    assert call("GET", "/api/me", t).status_code == 401


def test_wrong_client_is_401():
    t = make_token(["admin"], azp="another-client")
    assert call("GET", "/api/me", t).status_code == 401


def test_token_signed_with_other_key_is_401(monkeypatch):
    # Khoa xac minh la khoa "dung", nhung token ky bang khoa khac -> phai bi tu choi
    t = make_token(["admin"], key=_other_key)
    assert call("GET", "/api/me", t).status_code == 401


# ---------- 200/403: phan quyen theo vai tro ----------

def test_me_works_for_any_authenticated_user_even_without_role():
    r = call("GET", "/api/me", make_token([]))
    assert r.status_code == 200
    assert r.json()["role"] is None


def test_user_without_known_role_cannot_read():
    assert call("GET", "/api/secure/read", make_token(["offline_access"])).status_code == 403


def test_viewer_can_read_but_not_write_or_admin():
    t = make_token(["viewer"])
    assert call("GET", "/api/secure/read", t).status_code == 200
    assert call("POST", "/api/secure/write", t).status_code == 403
    assert call("GET", "/api/secure/admin", t).status_code == 403


def test_operator_cannot_write():
    t = make_token(["operator"])
    assert call("GET", "/api/secure/read", t).status_code == 200
    assert call("POST", "/api/secure/write", t).status_code == 403


def test_approver_can_write_but_not_admin():
    t = make_token(["approver"])
    assert call("POST", "/api/secure/write", t).status_code == 200
    assert call("GET", "/api/secure/admin", t).status_code == 403


def test_admin_can_do_everything():
    t = make_token(["admin"])
    assert call("GET", "/api/secure/read", t).status_code == 200
    assert call("POST", "/api/secure/write", t).status_code == 200
    assert call("GET", "/api/secure/admin", t).status_code == 200


def test_highest_role_wins_when_multiple():
    t = make_token(["viewer", "approver"])
    assert call("GET", "/api/me", t).json()["role"] == "approver"
    assert call("POST", "/api/secure/write", t).status_code == 200


def test_require_role_rejects_unknown_role_name():
    with pytest.raises(ValueError):
        auth.require_role("superuser")
