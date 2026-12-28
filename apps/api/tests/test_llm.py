"""Kiem thu LLM Gateway (muc 1.9): doi model bang cau hinh, fallback, ngan sach, che bi mat, nhat ky."""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import deps, main
from app.llm import (
    AnthropicProvider, InMemoryUsageStore, LLMError, LLMGateway, OpenAIProvider, ProviderConfig,
    UsageRecord, parse_providers,
)

from .helpers import bearer, make_token

NOW = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)
ENV = {"A_KEY": "key-anthropic-123", "O_KEY": "key-openai-456"}

ANTHROPIC_OK = {"content": [{"type": "text", "text": "xin chao"}], "usage": {"input_tokens": 100, "output_tokens": 50}}
OPENAI_OK = {"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


def cfg(provider="anthropic", model="model-a", env="A_KEY", pin=3.0, pout=15.0):
    return ProviderConfig(provider, model, env, pin, pout)


class Net:
    """Mang gia lap: ghi lai moi request, tra loi theo host."""

    def __init__(self, anthropic=(200, ANTHROPIC_OK), openai=(200, OPENAI_OK)):
        self.replies = {"api.anthropic.com": anthropic, "api.openai.com": openai}
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        status, body = self.replies[request.url.host]
        return httpx.Response(status, json=body)

    def bodies(self, host):
        return [json.loads(r.content) for r in self.calls if r.url.host == host]

    def hosts(self):
        return [r.url.host for r in self.calls]


def make_gw(providers, net=None, usage=None, **kw):
    net = net or Net()
    t = httpx.MockTransport(net)
    gw = LLMGateway(
        providers=providers, usage=usage or InMemoryUsageStore(),
        impls={"anthropic": AnthropicProvider(transport=t), "openai": OpenAIProvider(transport=t)},
        env=ENV, **kw,
    )
    return gw, net


def run(gw, prompt="hello", **kw):
    return gw.complete(actor="op1", prompt=prompt, now=NOW, **kw)


# ------------------------------------------------------------- cau hinh
def test_parse_providers_valid():
    p = parse_providers('[{"provider":"openai","model":"m1","api_key_env":"X","input_usd_per_mtok":1,"output_usd_per_mtok":2}]')
    assert p == [ProviderConfig("openai", "m1", "X", 1.0, 2.0)]


@pytest.mark.parametrize("raw", [
    "not json", '{"a":1}', '[1]', '[{"provider":"unknown","model":"m","api_key_env":"X"}]',
    '[{"provider":"openai","api_key_env":"X"}]', '[{"provider":"openai","model":"m"}]',
    '[{"provider":"openai","model":"m","api_key_env":"X","input_usd_per_mtok":-1}]',
    '[{"provider":"openai","model":"m","api_key_env":"X","input_usd_per_mtok":"abc"}]',
])
def test_parse_providers_rejects_bad_config(raw):
    with pytest.raises(ValueError):
        parse_providers(raw)


def test_from_settings_with_bad_config_is_disabled_not_crashing():
    class S:
        llm_providers = "garbage"
        llm_daily_budget_usd = 5.0
        llm_max_input_chars = 1000
        llm_max_output_tokens = 100

    gw = LLMGateway.from_settings(S, InMemoryUsageStore())
    st = gw.status()
    assert st["configured"] is False and "JSON" in st["config_error"]
    with pytest.raises(LLMError) as e:
        run(gw)
    assert e.value.code == "not_configured" and e.value.http_status == 503


def test_model_names_are_not_hardcoded_in_source():
    """P9: ten model chi nam trong cau hinh."""
    root = Path(__file__).resolve().parents[1] / "app"
    for name in ("llm.py", "routes_llm.py", "deps.py", "config.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert not re.search(r"claude-|gpt-|sonnet|opus|haiku|\bo[134]-", src, re.I), name


def test_changing_config_changes_model_sent():
    gw1, net1 = make_gw([cfg(model="model-one")])
    gw2, net2 = make_gw([cfg(model="model-two")])
    run(gw1)
    run(gw2)
    assert net1.bodies("api.anthropic.com")[0]["model"] == "model-one"
    assert net2.bodies("api.anthropic.com")[0]["model"] == "model-two"


# ------------------------------------------------------------- hinh dang request
def test_anthropic_request_shape_and_result():
    gw, net = make_gw([cfg()])
    r = run(gw, "hello", system="ban la tro ly")
    req = net.calls[0]
    assert req.headers["x-api-key"] == ENV["A_KEY"] and req.headers["anthropic-version"]
    body = net.bodies("api.anthropic.com")[0]
    assert body["system"] == "ban la tro ly" and body["messages"] == [{"role": "user", "content": "hello"}]
    assert r["text"] == "xin chao" and r["provider"] == "anthropic" and r["fallback_used"] is False
    assert r["cost_usd"] == pytest.approx(100 / 1e6 * 3.0 + 50 / 1e6 * 15.0)


def test_openai_request_shape():
    gw, net = make_gw([cfg("openai", "m-o", "O_KEY", 1.0, 2.0)])
    r = run(gw, "hello", system="sys")
    req = net.calls[0]
    assert req.headers["authorization"] == f"Bearer {ENV['O_KEY']}"
    body = net.bodies("api.openai.com")[0]
    assert body["messages"][0] == {"role": "system", "content": "sys"} and body["model"] == "m-o"
    assert r["text"] == "hi" and r["input_tokens"] == 10


def test_max_output_tokens_is_clamped_to_gateway_limit():
    gw, net = make_gw([cfg()], max_output_tokens=300)
    run(gw, max_output_tokens=999999)
    assert net.bodies("api.anthropic.com")[0]["max_tokens"] == 300


def test_input_too_long_is_rejected_without_calling_provider():
    gw, net = make_gw([cfg()], max_input_chars=50)
    with pytest.raises(LLMError) as e:
        run(gw, "x" * 60)
    assert e.value.code == "input_too_long" and e.value.http_status == 413 and net.calls == []


# ------------------------------------------------------------- fallback
def test_fallback_when_primary_unavailable_and_usage_logged():
    net = Net(anthropic=(503, {"error": "overloaded"}))
    usage = InMemoryUsageStore()
    gw, _ = make_gw([cfg(), cfg("openai", "m-o", "O_KEY", 1.0, 2.0)], net, usage)
    r = run(gw)
    assert r["provider"] == "openai" and r["fallback_used"] is True
    rows = usage.recent(10)
    assert [(x.provider, x.status) for x in rows] == [("openai", "ok"), ("anthropic", "error")]
    assert rows[1].error == "HTTP 503"


def test_fallback_also_on_auth_error():
    net = Net(anthropic=(401, {"error": "bad key"}))
    gw, _ = make_gw([cfg(), cfg("openai", "m-o", "O_KEY")], net)
    assert run(gw)["provider"] == "openai"


def test_all_providers_failed_does_not_leak_keys_or_bodies():
    net = Net(anthropic=(500, {"echo": "secret-prompt-text"}), openai=(429, {"echo": "secret-prompt-text"}))
    gw, _ = make_gw([cfg(), cfg("openai", "m-o", "O_KEY")], net)
    with pytest.raises(LLMError) as e:
        run(gw)
    assert e.value.code == "all_providers_failed" and e.value.http_status == 502
    dump = json.dumps(e.value.extra) + e.value.message
    assert ENV["A_KEY"] not in dump and ENV["O_KEY"] not in dump and "secret-prompt-text" not in dump


def test_missing_api_key_skips_provider():
    gw, net = make_gw([cfg(env="NOPE"), cfg("openai", "m-o", "O_KEY")])
    assert run(gw)["provider"] == "openai"
    assert net.hosts() == ["api.openai.com"]


def test_bad_provider_response_is_an_error_not_a_crash():
    net = Net(anthropic=(200, {"unexpected": True}))
    gw, _ = make_gw([cfg()], net)
    with pytest.raises(LLMError) as e:
        run(gw)
    assert e.value.code == "all_providers_failed"


# ------------------------------------------------------------- ngan sach
def test_budget_already_spent_blocks_without_calling_provider():
    usage = InMemoryUsageStore()
    usage.add(UsageRecord(NOW - timedelta(hours=1), "x", "", "anthropic", "m", "ok", cost_usd=5.0))
    gw, net = make_gw([cfg()], usage=usage, budget_usd=5.0)
    with pytest.raises(LLMError) as e:
        run(gw)
    assert e.value.code == "budget_exceeded" and e.value.http_status == 429 and net.calls == []


def test_yesterdays_spend_does_not_count_today():
    usage = InMemoryUsageStore()
    usage.add(UsageRecord(NOW - timedelta(days=1), "x", "", "anthropic", "m", "ok", cost_usd=99.0))
    gw, _ = make_gw([cfg()], usage=usage, budget_usd=5.0)
    assert run(gw)["text"] == "xin chao"


def test_worst_case_cost_over_budget_skips_expensive_provider_and_uses_cheaper_fallback():
    cheap = cfg("openai", "m-o", "O_KEY", 0.1, 0.1)
    gw, net = make_gw([cfg(pout=15.0), cheap], budget_usd=0.01)
    r = run(gw)
    assert r["provider"] == "openai" and r["fallback_used"] is True
    assert "api.anthropic.com" not in net.hosts()


def test_budget_exceeded_when_every_provider_is_too_expensive():
    gw, net = make_gw([cfg()], budget_usd=0.001)
    with pytest.raises(LLMError) as e:
        run(gw)
    assert e.value.code == "budget_exceeded" and net.calls == []


def test_cumulative_spend_is_recorded_and_enforced():
    gw, _ = make_gw([cfg(pin=1000.0, pout=1000.0)], budget_usd=0.2, max_output_tokens=100)
    run(gw)  # worst case ~0.102 <= 0.2 nen duoc phep; chi phi that = (100+50)/1e6*1000 = 0.15
    assert gw.status(NOW)["spent_today_usd"] == pytest.approx(0.15)
    with pytest.raises(LLMError) as e:
        run(gw)  # da chi 0.15 + worst case ~0.102 > 0.2 -> tu choi
    assert e.value.code == "budget_exceeded"


# ------------------------------------------------------------- che bi mat
def test_secrets_and_pii_are_scrubbed_before_sending_and_in_output():
    net = Net(anthropic=(200, {"content": [{"type": "text", "text": "dung api_key: abcd1234efgh5678 nhe"}],
                               "usage": {"input_tokens": 1, "output_tokens": 1}}))
    gw, _ = make_gw([cfg()], net)
    r = run(gw, "ket noi voi password=hunter2secret, lien he bob@example.com", system="token: 9f8e7d6c5b4a3210")
    sent = json.dumps(net.bodies("api.anthropic.com")[0])
    for leaked in ("hunter2secret", "bob@example.com", "9f8e7d6c5b4a3210"):
        assert leaked not in sent
    assert r["redactions"]
    assert "abcd1234efgh5678" not in r["text"]


def test_status_reports_key_presence_without_revealing_keys():
    gw, _ = make_gw([cfg(), cfg("openai", "m-o", "NOPE")])
    st = gw.status(NOW)
    assert [p["has_key"] for p in st["providers"]] == [True, False]
    assert ENV["A_KEY"] not in json.dumps(st)
    assert st["cost_tracking"] is True


def test_status_warns_when_prices_missing():
    gw, _ = make_gw([cfg(pin=0, pout=0)])
    assert gw.status(NOW)["cost_tracking"] is False


# ------------------------------------------------------------- kho su dung (memory + Postgres)
def test_usage_store_sums_only_ok_rows_since_cutoff_and_lists_newest_first(usage_store):
    t0 = datetime(2026, 10, 30, 0, 0, tzinfo=timezone.utc)
    usage_store.add(UsageRecord(t0 - timedelta(hours=1), "a", "p", "anthropic", "m", "ok", 1, 1, 9.0))
    usage_store.add(UsageRecord(t0 + timedelta(hours=1), "a", "p", "anthropic", "m", "ok", 10, 5, 0.25))
    usage_store.add(UsageRecord(t0 + timedelta(hours=2), "a", "p", "openai", "m", "error", error="HTTP 500"))
    usage_store.add(UsageRecord(t0 + timedelta(hours=3), "b", "p", "openai", "m", "ok", 3, 2, 0.5))
    assert usage_store.spent_since(t0) == pytest.approx(0.75)
    rows = usage_store.recent(10)
    assert [r.actor for r in rows][0] == "b" and len(rows) == 4
    assert rows[1].status == "error" and rows[1].error == "HTTP 500"


# ------------------------------------------------------------- qua HTTP
@pytest.fixture
def api(_isolate_app):
    gw, net = make_gw([cfg()])
    main.app.dependency_overrides[deps.get_llm_gateway] = lambda: gw
    c = TestClient(main.app)
    c.gw, c.net, c.audit = gw, net, _isolate_app
    return c


def H(role):
    return bearer(make_token([role], username=f"{role}1"))


def test_api_requires_operator_to_complete(api):
    assert api.post("/api/llm/complete", json={"prompt": "hi"}).status_code == 401
    assert api.post("/api/llm/complete", json={"prompt": "hi"}, headers=H("viewer")).status_code == 403
    assert api.net.calls == []


def test_api_complete_ok_and_audit_log_has_metadata_but_not_prompt(api):
    marker = "NOI-DUNG-RIENG-TU-12345"
    r = api.post("/api/llm/complete", json={"prompt": marker, "purpose": "demo"}, headers=H("operator"))
    assert r.status_code == 200 and r.json()["text"] == "xin chao"
    dump = json.dumps([e.to_dict() for e in api.audit.list(50)])
    assert "llm.complete" in dump and marker not in dump


def test_api_not_configured_returns_503_and_audits_failure(api):
    api.gw.providers = []
    r = api.post("/api/llm/complete", json={"prompt": "hi"}, headers=H("operator"))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "not_configured"
    assert "llm.failed" in json.dumps([e.to_dict() for e in api.audit.list(50)])


def test_api_budget_exceeded_returns_429(api):
    api.gw.budget_usd = 0.0
    r = api.post("/api/llm/complete", json={"prompt": "hi"}, headers=H("operator"))
    assert r.status_code == 429 and r.json()["detail"]["code"] == "budget_exceeded"


def test_api_status_for_viewer_and_usage_for_approver_only(api):
    assert api.get("/api/llm/status", headers=H("viewer")).json()["configured"] is True
    assert api.get("/api/llm/usage", headers=H("operator")).status_code == 403
    api.post("/api/llm/complete", json={"prompt": "hi"}, headers=H("operator"))
    items = api.get("/api/llm/usage", headers=H("approver")).json()["items"]
    assert items and items[0]["status"] == "ok" and "prompt" not in json.dumps(items)

# Shared billing guard must work across gateway instances and storage backends.
def test_concurrent_gateway_budget_is_serialized(usage_store):
    from concurrent.futures import ThreadPoolExecutor
    from app.llm import Completion
    class Counted:
        calls = 0
        def complete(self, *args):
            self.calls += 1
            return Completion('ok',10,100)
    provider=Counted()
    gateways=[LLMGateway(providers=[cfg(pin=100,pout=100)],usage=usage_store,budget_usd=0.02,max_output_tokens=100,
                         impls={'anthropic':provider},env=ENV) for _ in range(4)]
    def attempt(gateway):
        try:
            run(gateway)
            return True
        except LLMError as e:
            assert e.code=='budget_exceeded'
            return False
    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(attempt,gateways))==1
    assert provider.calls==1

@pytest.mark.parametrize('price',['NaN','Infinity','-Infinity'])
def test_nonfinite_provider_prices_denied(price):
    with pytest.raises(ValueError):
        parse_providers(json.dumps([{'provider':'openai','model':'configured-model','api_key_env':'X','input_usd_per_mtok':price}]))


def test_ambiguous_failed_call_reserves_cost(usage_store):
    from app.llm import ProviderError
    class Failed:
        def complete(self,*args): raise ProviderError('network failure')
    gw=LLMGateway(providers=[cfg(pin=100,pout=100)],usage=usage_store,budget_usd=0.02,max_output_tokens=100,impls={'anthropic':Failed()},env=ENV)
    with pytest.raises(LLMError): run(gw)
    assert usage_store.spent_since(NOW.replace(hour=0))>0
    with pytest.raises(LLMError) as err: run(gw)
    assert err.value.code=='budget_exceeded'


@pytest.mark.parametrize("status,body,code", [
    (429, {"error": {"code": "insufficient_quota", "message": "secret-prompt-text"}}, "provider_no_credit"),
    (429, {"error": {"code": "credit_balance_exhausted", "type": "x"}}, "provider_no_credit"),
    (400, {"error": {"type": "invalid_request_error", "message": "Your credit balance is too low to access the API"}}, "provider_no_credit"),
    (401, {"error": {"code": "invalid_api_key"}}, "provider_key_rejected"),
    (404, {"error": {"code": "model_not_found"}}, "provider_model_missing"),
    (429, {"error": {"code": "rate_limit_exceeded"}}, "all_providers_failed"),
    (400, {"error": "odd"}, "all_providers_failed"),
])
def test_a_refused_request_says_why(status, body, code):
    gw, _ = make_gw([cfg("openai", "m-o", "O_KEY")], Net(openai=(status, body)))
    with pytest.raises(LLMError) as e:
        run(gw)
    assert e.value.code == code and "secret-prompt-text" not in json.dumps(e.value.extra)


def test_refusal_costs_nothing_pauses_and_clears_after_an_answer(usage_store):
    now = datetime.now(timezone.utc)
    net = Net(openai=(429, {"error": {"code": "insufficient_quota"}}))
    gw, _ = make_gw([cfg("openai", "m-o", "O_KEY", 100.0, 100.0)], net, usage_store)
    assert gw.available() and gw.refusal() is None
    with pytest.raises(LLMError):
        gw.complete(actor="a", prompt="x", now=now - timedelta(minutes=20))
    assert usage_store.spent_since(now - timedelta(days=2)) == 0
    assert gw.available() and gw.status()["refusal"] == "provider_no_credit"  # tried again after the pause, still shown
    with pytest.raises(LLMError):
        gw.complete(actor="a", prompt="x", now=now - timedelta(minutes=1))
    assert not gw.available()
    net.replies["api.openai.com"] = (200, OPENAI_OK)
    gw.complete(actor="a", prompt="x", now=now)
    assert gw.available() and gw.refusal() is None
