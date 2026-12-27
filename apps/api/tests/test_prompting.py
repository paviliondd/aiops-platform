"""Prompts carry each distinct log line, not every repeat, and stay checkable against the stored evidence."""
import json

import httpx
import pytest

from app.incidents import RCAGraphAgent, ground
from app.llm import AnthropicProvider, InMemoryUsageStore, LLMGateway, OpenAIProvider, parse_providers
from app.prompting import compact_evidence, compact_log

from .test_analysis import PLAN, gateway
from .test_experience import make


def noisy(n=60):
    return "\n".join([f"2026-12-01T00:00:{i:02d}Z GET /healthz 200 in {i}ms" for i in range(n)] + ["2026-12-01T00:01:00Z ERROR disk full on /data", "2026-12-01T00:01:01Z ERROR cannot write segment 9"])


def test_repeats_are_dropped_and_every_different_line_is_kept_exactly():
    text = noisy(); small = compact_log(text); lines = small.splitlines()
    assert len(small) < len(text) / 4 and "[57 more lines like the one above, different only in times, ids or counters, were left out]" in small
    assert "ERROR disk full on /data" in small and "ERROR cannot write segment 9" in small
    assert all(line in text for line in lines if not line.startswith("["))
    assert "00:00:00Z" in small and "00:00:59Z" in small  # when it started and when it ended


@pytest.mark.parametrize("text", ["", "one line", "a\nb\nc", "\n".join(["same"] * 4)])
def test_short_logs_are_not_touched(text): assert compact_log(text) == text


@pytest.mark.parametrize("odd", ["GET /healthz 500 in 3ms", "GET /healthz 200 in 3ms from 10.0.0.9", "worker stopped, exit code 137", "x" * 390 + " the end differs"])
def test_one_line_that_means_something_else_is_never_dropped(odd):
    lines = [f"GET /healthz 200 in {i}ms" for i in range(30)] + ["worker stopped, exit code 0"] * 9 + ["x" * 410] * 9
    small = compact_log("\n".join([*lines[:20], odd, *lines[20:]]))
    assert odd in small.splitlines() and small.count("left out") == 3


def test_the_stored_evidence_is_not_changed_and_quotes_still_verify():
    evidence = {"logs": {"web": noisy()}, "events": [], "metrics": None, "count": 0}; before = json.dumps(evidence)
    small = compact_evidence(evidence)
    assert json.dumps(evidence) == before and set(small) == set(evidence)
    def check(quote): return ground({"evidence": [{"source": "logs", "quote": quote}], "confidence": 0.9}, evidence)["evidence"][0]["verified"]
    assert all(check(line) for line in small["logs"]["web"].splitlines() if not line.startswith("["))
    assert not check("[57 more lines like the one above, different only in times, ids or counters, were left out]")  # our own note can never count as evidence


def test_the_analysis_prompt_uses_the_short_form():
    row, prompts = make(noisy()), []
    RCAGraphAgent(gateway(PLAN, prompts=prompts), "en").run(row, "op")
    sent = json.loads(prompts[0]["prompt"])
    assert "left out" in sent["data"]["logs"]["web"] and row["evidence"]["logs"]["web"] == noisy()


def configured(provider, effort=None):
    seen = []
    def answer(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"content": [{"type": "text", "text": "{}"}], "usage": {"input_tokens": 1, "output_tokens": 1}} if provider == "anthropic" else
                              {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    item = {"provider": provider, "model": "m", "api_key_env": "K", **({"effort": effort} if effort else {})}
    kind = AnthropicProvider if provider == "anthropic" else OpenAIProvider
    LLMGateway(parse_providers(json.dumps([item])), InMemoryUsageStore(), env={"K": "x"}, impls={provider: kind(transport=httpx.MockTransport(answer))}).complete(actor="a", prompt="p")
    return seen[0]


def test_effort_is_sent_only_when_configured():
    assert configured("anthropic", "low")["output_config"] == {"effort": "low"} and configured("openai", "low")["reasoning_effort"] == "low"
    assert "output_config" not in configured("anthropic") and "reasoning_effort" not in configured("openai")
    with pytest.raises(ValueError): parse_providers('[{"provider":"openai","model":"m","api_key_env":"K","effort":"extreme"}]')
