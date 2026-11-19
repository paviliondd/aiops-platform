from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from urllib.parse import parse_qs

from fastapi.testclient import TestClient
import httpx
import pytest

from app import routes_aws_costs
from app.aws_costs import CostContractError
from app.aws_cost_store import CostSnapshotStore
from app.aws_cost_transport import COST_URL, STS_URL, fetch_costs
from app.config import settings
from app.main import app

from .conftest import TEST_DB_URL
from .helpers import bearer, make_token
from .test_aws_costs import ROW, setup_case


def sts_response(remaining=890, account="222222222222"):
    expiry = (datetime.now(timezone.utc) + timedelta(seconds=remaining)).isoformat()
    return f"""<AssumeRoleWithWebIdentityResponse xmlns="https://sts.amazonaws.com/doc/2011-06-15/">
      <AssumeRoleWithWebIdentityResult><AssumedRoleUser>
      <Arn>arn:aws:sts::{account}:assumed-role/aiops-cost-reader/aiops-finops</Arn>
      </AssumedRoleUser><Credentials><AccessKeyId>fixture-access</AccessKeyId>
      <SecretAccessKey>fixture-secret</SecretAccessKey><SessionToken>fixture-session</SessionToken>
      <Expiration>{expiry}</Expiration></Credentials></AssumeRoleWithWebIdentityResult>
      </AssumeRoleWithWebIdentityResponse>"""


def test_transport_uses_fixed_endpoints_and_signed_temporary_session(tmp_path):
    scope, request, expected = setup_case()
    token_file = tmp_path / "oidc"
    token_file.write_text("fixture.identity.jwt")
    calls = []

    def respond(req):
        calls.append(str(req.url))
        if str(req.url) == STS_URL:
            form = parse_qs(req.content.decode())
            assert form["RoleArn"] == [scope.reader_role_arn]
            assert form["DurationSeconds"] == ["900"]
            assert json.loads(form["Policy"][0]) == scope.read_policy()
            return httpx.Response(200, text=sts_response())
        assert str(req.url) == COST_URL
        assert json.loads(req.content) == request
        assert req.headers["x-amz-security-token"] == "fixture-session"
        assert "fixture-access/" in req.headers["authorization"]
        assert req.headers["x-amz-target"] == "AWSInsightsIndexService.GetCostAndUsage"
        return httpx.Response(200, json=expected)

    result = fetch_costs(scope, request, str(token_file), transport=httpx.MockTransport(respond))
    assert result == expected
    assert calls == [STS_URL, COST_URL]


@pytest.mark.parametrize("response,code", [
    (lambda: httpx.Response(200, text=sts_response(remaining=1800)), "aws_invalid_role_session"),
    (lambda: httpx.Response(200, text=sts_response(remaining=-5)), "aws_invalid_role_session"),
    (lambda: httpx.Response(200, text=sts_response(account="999999999999")), "aws_invalid_role_session"),
    (lambda: httpx.Response(307, headers={"location": "https://example.invalid/"}), "aws_provider_unavailable"),
    (lambda: httpx.Response(200, content=b"x" * 32769), "aws_response_limit"),
])
def test_bad_session_or_redirect_never_reaches_cost_explorer(tmp_path, response, code):
    scope, request, _ = setup_case()
    path = tmp_path / "oidc"
    path.write_text("fixture.identity.jwt")
    calls = []

    def respond(req):
        calls.append(str(req.url))
        return response()

    with pytest.raises(CostContractError, match=code):
        fetch_costs(scope, request, str(path), transport=httpx.MockTransport(respond))
    assert calls == [STS_URL]


def test_bad_identity_never_opens_transport(tmp_path):
    scope, request, _ = setup_case()
    token = tmp_path / "oidc"
    token.write_text("not-a-jwt")
    with pytest.raises(CostContractError, match="aws_identity_unavailable"):
        fetch_costs(scope, request, str(token),
                    transport=httpx.MockTransport(lambda _: pytest.fail("unexpected network call")))


class FixtureStore:
    """In-memory substitute for routing and authorization tests."""
    snapshot = None
    attempts = 0

    def get(self, key):
        return self.snapshot

    def reserve(self, key, daily_limit):
        if self.attempts >= daily_limit:
            raise CostContractError("aws_daily_quota_exhausted")
        self.attempts += 1
        return "fixture-claim"

    def save(self, claim, snapshot):
        self.snapshot = snapshot
        return snapshot


@pytest.fixture
def api_store(backend, monkeypatch):
    store = FixtureStore() if backend == "memory" else CostSnapshotStore(TEST_DB_URL)
    monkeypatch.setattr(routes_aws_costs, "CostSnapshotStore", lambda _: store)
    monkeypatch.setattr(settings, "aws_cost_transport_enabled", True)
    monkeypatch.setattr(settings, "aws_billing_scopes", json.dumps([ROW]))
    monkeypatch.setattr(settings, "aws_cost_daily_limit", 1)
    return store


URL = "/api/cloud/aws/billing-scopes/shop-cost/snapshot?month=2026-10&compare=2026-09"


def test_snapshot_routes_cache_and_scope_permissions(api_store, monkeypatch):
    _, _, fixture = setup_case()
    calls = []

    def fetch(*args):
        calls.append(args)
        return fixture

    monkeypatch.setattr(routes_aws_costs, "fetch_costs", fetch)
    viewer = bearer(make_token(["viewer"]))
    admin = bearer(make_token(["admin"]))
    client = TestClient(app)
    assert client.get(URL, headers=viewer).status_code == 404
    assert client.post(URL, headers=viewer).status_code == 403
    assert calls == []
    result = client.post(URL, headers=admin)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "private, no-store"
    assert result.json()["periods"][0]["total"] == "0.20"
    assert client.post(URL, headers=admin).status_code == 200
    assert client.get(URL, headers=viewer).status_code == 200
    assert len(calls) == 1
    monkeypatch.setattr(settings, "aws_billing_scopes", json.dumps([{**ROW, "subjects": ["revoked"]}]))
    assert client.get(URL, headers=admin).status_code == 404
    assert client.post(URL, headers=admin).status_code == 404


def test_disabled_transport_and_failure_consume_no_extra_calls(api_store, monkeypatch):
    attempts = []

    def fail(*args):
        attempts.append(1)
        raise CostContractError("aws_provider_unavailable")

    monkeypatch.setattr(routes_aws_costs, "fetch_costs", fail)
    client = TestClient(app)
    admin = bearer(make_token(["admin"]))
    monkeypatch.setattr(settings, "aws_cost_transport_enabled", False)
    assert client.post(URL, headers=admin).status_code == 503
    assert not attempts
    monkeypatch.setattr(settings, "aws_cost_transport_enabled", True)
    assert client.post(URL, headers=admin).status_code == 502
    assert client.post(URL, headers=admin).status_code == 429
    assert attempts == [1]
    assert client.get(URL, headers=admin).status_code == 404


def test_postgres_reservation_is_atomic_across_connections(pg_only):
    store = CostSnapshotStore(TEST_DB_URL)

    def reserve(index):
        try:
            return store.reserve(f"request-{index}", 2)
        except CostContractError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(8)))
    assert len([claim for claim in results if claim]) == 2


def test_same_scope_attempt_cannot_be_reserved_twice(pg_only):
    key = "same-request"
    first = CostSnapshotStore(TEST_DB_URL)
    claim = first.reserve(key, 10)
    second = CostSnapshotStore(TEST_DB_URL)
    with pytest.raises(CostContractError, match="aws_refresh_already_attempted"):
        second.reserve(key, 10)
    first.save(claim, {"scope_id": "shop-cost", "periods": []})
    assert second.get(key)["scope_id"] == "shop-cost"
    with pytest.raises(CostContractError, match="aws_snapshot_store_unavailable"):
        second.save(claim, {"scope_id": "different-scope"})
