"""LLM Gateway (muc 1.9): mot cong duy nhat de goi LLM.

- Nhieu nha cung cap theo thu tu uu tien, tu dong fallback khi loi (P9: TEN MODEL CHI NAM TRONG CAU HINH).
- Che bi mat / PII trong prompt TRUOC khi gui, che tiep trong cau tra loi (P7).
- Ngan sach USD theo ngay (UTC) + gioi han do dai dau vao / token dau ra; vuot ngan sach thi TU CHOI.
- Ghi nhat ky su dung (token, chi phi, trang thai). KHONG luu noi dung prompt hay cau tra loi.

Ngan sach duoc tuan tu hoa bang khoa chia se (memory/Postgres).
Chi phi tinh theo don gia cau hinh; gia 0 khong theo doi duoc chi phi.
Request loi chua ro billing giu chi phi du phong; khong phai hard cap cua nha cung cap.
"""

from __future__ import annotations

import json
import math
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Protocol
from urllib.parse import urlsplit

import httpx
from aiops_scrubber import scrub, scrub_text

from . import db
from .runtime_env import ENV

SUPPORTED_PROVIDERS = ("anthropic", "openai", "groq", "openai_compatible")
EFFORTS = ("low", "medium", "high")


class LLMError(Exception):
    def __init__(self, code: str, message: str, http_status: int, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.http_status, self.extra = code, message, http_status, extra or {}


class ProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = True, billed: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.billed = billed  # False when the provider turned the request away before doing any work


# The account needs a person: asking again will not help until someone acts.
REFUSALS = ("provider_no_credit", "provider_key_rejected", "provider_model_missing")
NO_CREDIT = {"insufficient_quota", "credit_balance_exhausted", "billing_hard_limit_reached", "billing_not_active", "billing_error"}
REFUSAL_PAUSE = timedelta(minutes=15)


# ---------------------------------------------------------------------------
# Cau hinh
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderConfig:
    provider: str
    model: str
    api_key_env: str
    input_usd_per_mtok: float = 0.0
    output_usd_per_mtok: float = 0.0
    effort: str | None = None    # how much a reasoning model may think; unset keeps the provider's default
    base_url: str | None = None  # openai_compatible only, for example an in-cluster Ollama or vLLM


def _base_url(value: Any, i: int) -> str:
    """Self-hosted endpoints come from admin configuration only, never from a request."""
    try:
        url = urlsplit(value)
        valid = url.scheme in ("http", "https") and url.hostname and not (url.username or url.password or url.query or url.fragment)
    except (TypeError, ValueError, AttributeError):
        valid = False
    if not valid:
        raise ValueError(f"LLM_PROVIDERS[{i}].base_url phai la URL http(s) khong kem thong tin dang nhap")
    return value.rstrip("/")


def parse_providers(raw: str) -> list[ProviderConfig]:
    """Doc LLM_PROVIDERS (JSON). Sai dinh dang -> ValueError (de status hien thi loi cau hinh)."""
    try:
        data = json.loads(raw or "[]")
    except json.JSONDecodeError as e:
        raise ValueError(f"LLM_PROVIDERS khong phai JSON hop le: {e.msg}") from e
    if not isinstance(data, list):
        raise ValueError("LLM_PROVIDERS phai la mang JSON")
    out: list[ProviderConfig] = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"LLM_PROVIDERS[{i}] phai la object")
        provider, model, env = item.get("provider"), item.get("model"), item.get("api_key_env")
        if provider not in SUPPORTED_PROVIDERS:
            raise ValueError(f"LLM_PROVIDERS[{i}].provider phai thuoc {SUPPORTED_PROVIDERS}")
        if not isinstance(model, str) or not model.strip():
            raise ValueError(f"LLM_PROVIDERS[{i}].model bat buoc (ten model nam trong cau hinh)")
        base = None
        if provider == "openai_compatible":
            base = _base_url(item.get("base_url"), i)
            env = env or ""  # local model servers often have no key
        elif item.get("base_url") is not None:
            raise ValueError(f"LLM_PROVIDERS[{i}].base_url chi dung cho openai_compatible")
        if not isinstance(env, str) or (not env.strip() and base is None):
            raise ValueError(f"LLM_PROVIDERS[{i}].api_key_env bat buoc (ten bien moi truong chua API key)")
        try:
            pin = float(item.get("input_usd_per_mtok", 0) or 0)
            pout = float(item.get("output_usd_per_mtok", 0) or 0)
        except (TypeError, ValueError) as e:
            raise ValueError(f"LLM_PROVIDERS[{i}]: don gia phai la so") from e
        if not math.isfinite(pin) or not math.isfinite(pout) or pin < 0 or pout < 0:
            raise ValueError(f"LLM_PROVIDERS[{i}]: don gia khong duoc am")
        effort = item.get("effort")
        if effort is not None and effort not in EFFORTS:
            raise ValueError(f"LLM_PROVIDERS[{i}].effort phai thuoc {EFFORTS}")
        out.append(ProviderConfig(provider, model.strip(), env.strip(), pin, pout, effort, base))
    return out


# ---------------------------------------------------------------------------
# Nha cung cap (goi HTTP truc tiep, khong dung SDK)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    truncated: bool = False  # the answer stopped at the output token limit


class Provider(Protocol):
    def complete(self, model: str, system: str, prompt: str, max_tokens: int, api_key: str, effort: str | None = None) -> Completion: ...


def _check_status(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    # Khong dua than phan hoi vao thong bao loi (co the lap lai noi dung prompt)
    try:
        error = resp.json()["error"]
        named, told = {str(error.get("code")), str(error.get("type"))}, str(error.get("message"))
    except (AttributeError, KeyError, TypeError, ValueError):
        named, told = set(), ""
    # Only these fixed words leave this function, never text from the answer.
    if resp.status_code < 500 and (resp.status_code == 402 or named & NO_CREDIT or "credit balance is too low" in told):
        raise ProviderError("provider_no_credit", retryable=False, billed=False)
    if resp.status_code in (401, 403):
        raise ProviderError("provider_key_rejected", retryable=False, billed=False)
    if resp.status_code == 404:
        raise ProviderError("provider_model_missing", retryable=False, billed=False)
    if resp.status_code == 429:
        raise ProviderError("HTTP 429", billed=False)
    retryable = resp.status_code in (408, 409, 425) or resp.status_code >= 500
    raise ProviderError(f"HTTP {resp.status_code}", retryable=retryable)


class AnthropicProvider:
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, timeout: float = 180.0, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(timeout=timeout, transport=transport, trust_env=False, follow_redirects=False)

    def complete(self, model: str, system: str, prompt: str, max_tokens: int, api_key: str, effort: str | None = None) -> Completion:
        body: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]}
        if system:
            body["system"] = system
        if effort:
            body["output_config"] = {"effort": effort}
        try:
            resp = self._client.post(
                self.URL,
                headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json=body,
            )
        except httpx.HTTPError as e:
            raise ProviderError(f"network: {type(e).__name__}") from e
        _check_status(resp)
        try:
            data = resp.json()
            text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
            return Completion(text, int(data["usage"]["input_tokens"]), int(data["usage"]["output_tokens"]),
                              data.get("stop_reason") == "max_tokens")
        except (KeyError, TypeError, ValueError) as e:
            raise ProviderError("bad_response", retryable=False) from e


class OpenAIProvider:
    URL = "https://api.openai.com/v1/chat/completions"
    LIMIT_FIELD = "max_completion_tokens"

    def __init__(self, timeout: float = 180.0, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(timeout=timeout, transport=transport, trust_env=False, follow_redirects=False)

    def complete(self, model: str, system: str, prompt: str, max_tokens: int, api_key: str, effort: str | None = None) -> Completion:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        try:
            resp = self._client.post(
                self.URL,
                headers={"content-type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {})},
                json={"model": model, "messages": messages, self.LIMIT_FIELD: max_tokens, **({"reasoning_effort": effort} if effort else {})},
            )
        except httpx.HTTPError as e:
            raise ProviderError(f"network: {type(e).__name__}") from e
        _check_status(resp)
        try:
            data = resp.json()
            text = data["choices"][0]["message"]["content"] or ""
            return Completion(text, int(data["usage"]["prompt_tokens"]), int(data["usage"]["completion_tokens"]),
                              data["choices"][0].get("finish_reason") == "length")
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ProviderError("bad_response", retryable=False) from e


class GroqProvider(OpenAIProvider):
    """Fixed-origin compatible transport; model/plan/prices remain admin configuration."""
    URL = "https://api.groq.com/openai/v1/chat/completions"


class OpenAICompatibleProvider(OpenAIProvider):
    """Self-hosted server that speaks the chat completions format. Data stays where that server runs."""
    LIMIT_FIELD = "max_tokens"

    def __init__(self, base_url: str, **options: Any) -> None:
        super().__init__(**options)
        self.URL = base_url + "/chat/completions"


# ---------------------------------------------------------------------------
# Nhat ky su dung
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UsageRecord:
    at: datetime
    actor: str
    purpose: str
    provider: str
    model: str
    status: str  # ok | error
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "at": self.at.astimezone(timezone.utc).isoformat(), "actor": self.actor, "purpose": self.purpose,
            "provider": self.provider, "model": self.model, "status": self.status,
            "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 6), "error": self.error,
        }


class UsageStore(Protocol):
    def add(self, rec: UsageRecord) -> None: ...
    def spent_since(self, since: datetime) -> float: ...
    def recent(self, limit: int) -> list[UsageRecord]: ...


class InMemoryUsageStore:
    def __init__(self) -> None:
        self._rows: list[UsageRecord] = []
        self._lock = threading.Lock()
        self._budget_mutex = threading.RLock()

    @contextmanager
    def budget_lock(self):
        with self._budget_mutex:
            yield

    def add(self, rec: UsageRecord) -> None:
        with self._lock:
            self._rows.append(rec)

    def spent_since(self, since: datetime) -> float:
        with self._lock:
            return sum(r.cost_usd for r in self._rows if r.at >= since)

    def recent(self, limit: int) -> list[UsageRecord]:
        with self._lock:
            return list(reversed(self._rows))[:limit]


class PostgresUsageStore:
    def __init__(self, url: str) -> None:
        self._url = url

    @contextmanager
    def budget_lock(self):
        # Session-level advisory lock spans separately committed usage records.
        # It serializes billing decisions across all API/worker processes.
        # Connection close releases the lock even after errors.
        with db.dedicated(self._url) as connection:
            connection.autocommit = True
            connection.execute("SELECT pg_advisory_lock(727019)")
            try:
                yield
            finally:
                connection.execute("SELECT pg_advisory_unlock(727019)")

    def _conn(self):
        db.ensure_schema(self._url)
        return db.connect(self._url)

    def add(self, rec: UsageRecord) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO llm_usage (at, actor, purpose, provider, model, status, input_tokens, output_tokens, cost_usd, error)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (rec.at, rec.actor, rec.purpose, rec.provider, rec.model, rec.status,
                 rec.input_tokens, rec.output_tokens, rec.cost_usd, rec.error),
            )

    def spent_since(self, since: datetime) -> float:
        with self._conn() as c:
            row = c.execute(
                "SELECT COALESCE(SUM(cost_usd), 0) AS s FROM llm_usage WHERE at >= %s", (since,)
            ).fetchone()
        return float(row["s"])

    def recent(self, limit: int) -> list[UsageRecord]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM llm_usage ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
        return [
            UsageRecord(r["at"], r["actor"], r["purpose"], r["provider"], r["model"], r["status"],
                        r["input_tokens"], r["output_tokens"], float(r["cost_usd"]), r["error"])
            for r in rows
        ]


# ---------------------------------------------------------------------------
# Gateway
# ---------------------------------------------------------------------------

def _start_of_utc_day(now: datetime) -> datetime:
    return now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass
class LLMGateway:
    providers: list[ProviderConfig]
    usage: UsageStore
    budget_usd: float = 5.0
    max_input_chars: int = 60000
    max_output_tokens: int = 2000
    config_error: str | None = None
    impls: dict[str, Provider] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=lambda: ENV)

    def __post_init__(self) -> None:
        self.impls.setdefault("anthropic", AnthropicProvider())
        self.impls.setdefault("openai", OpenAIProvider())
        self.impls.setdefault("groq", GroqProvider())

    def _impl(self, p: ProviderConfig) -> Provider:
        if p.base_url is None:
            return self.impls[p.provider]
        return self.impls.setdefault(f"{p.provider}:{p.base_url}", OpenAICompatibleProvider(p.base_url))

    def _usable(self, p: ProviderConfig) -> bool:
        return bool(p.base_url and not p.api_key_env) or bool(self.env.get(p.api_key_env))

    def available(self) -> bool:
        """At least one provider could be called now. Does not contact it."""
        return any(self._usable(p) for p in self.providers) and \
            self.usage.spent_since(_start_of_utc_day(datetime.now(timezone.utc))) < self.budget_usd and \
            self.refusal(REFUSAL_PAUSE) is None

    def refusal(self, within: timedelta = timedelta(days=1)) -> str | None:
        """Why the last request was turned away, when only a person can fix it. A later answer clears it."""
        last = next(iter(self.usage.recent(1)), None) if self.providers else None
        fresh = last is not None and last.error in REFUSALS and last.at > datetime.now(timezone.utc) - within
        return last.error if fresh else None

    @classmethod
    def from_settings(cls, settings: Any, usage: UsageStore) -> "LLMGateway":
        try:
            providers, err = parse_providers(settings.llm_providers), None
        except ValueError as e:
            providers, err = [], str(e)
        return cls(
            providers=providers, usage=usage, budget_usd=settings.llm_daily_budget_usd,
            max_input_chars=settings.llm_max_input_chars, max_output_tokens=settings.llm_max_output_tokens,
            config_error=err,
        )

    # -- thong tin -------------------------------------------------------
    def status(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        spent = self.usage.spent_since(_start_of_utc_day(now))
        return {
            "configured": bool(self.providers),
            "config_error": self.config_error,
            "refusal": self.refusal(),
            "providers": [
                {"provider": p.provider, "model": p.model, "has_key": self._usable(p),
                 "input_usd_per_mtok": p.input_usd_per_mtok, "output_usd_per_mtok": p.output_usd_per_mtok}
                for p in self.providers
            ],
            "cost_tracking": bool(self.providers) and all(p.input_usd_per_mtok > 0 and p.output_usd_per_mtok > 0 for p in self.providers),
            "daily_budget_usd": self.budget_usd,
            "spent_today_usd": round(spent, 6),
            "remaining_usd": round(max(self.budget_usd - spent, 0.0), 6),
            "max_input_chars": self.max_input_chars,
            "max_output_tokens": self.max_output_tokens,
        }

    @staticmethod
    def _cost(p: ProviderConfig, in_tok: int, out_tok: int) -> float:
        return in_tok / 1e6 * p.input_usd_per_mtok + out_tok / 1e6 * p.output_usd_per_mtok

    # -- goi LLM ---------------------------------------------------------
    def complete(self, **kwargs) -> dict[str, Any]:
        with self.usage.budget_lock():
            return self._complete(**kwargs)

    def _complete(
        self,
        *,
        actor: str,
        prompt: str,
        system: str = "",
        purpose: str = "",
        max_output_tokens: int | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        if not self.providers:
            raise LLMError("not_configured", self.config_error or "LLM Gateway chua duoc cau hinh (LLM_PROVIDERS)", 503)
        if len(prompt) + len(system) > self.max_input_chars:
            raise LLMError("input_too_long", f"Dau vao vuot {self.max_input_chars} ky tu", 413)

        # P7: che bi mat / PII truoc khi roi khoi he thong
        s_in, p_in = scrub(system), scrub(prompt)
        clean_system, clean_prompt = s_in.text, p_in.text
        redactions: dict[str, int] = {}
        for f in (s_in.findings, p_in.findings):
            for k, v in f.items():
                redactions[k] = redactions.get(k, 0) + v

        max_tokens = max(1, min(max_output_tokens or self.max_output_tokens, self.max_output_tokens))
        est_in_tokens = len(clean_prompt.encode("utf-8")) + len(clean_system.encode("utf-8")) + 16  # UTF-8 byte upper bound plus chat framing
        spent = self.usage.spent_since(_start_of_utc_day(now))
        attempts: list[dict[str, str]] = []
        budget_skips = 0

        for idx, p in enumerate(self.providers):
            worst_case = self._cost(p, est_in_tokens, max_tokens)
            if spent >= self.budget_usd or spent + worst_case > self.budget_usd:
                budget_skips += 1
                attempts.append({"provider": p.provider, "model": p.model, "error": "budget"})
                continue
            key = self.env.get(p.api_key_env) or ""
            if not self._usable(p):
                attempts.append({"provider": p.provider, "model": p.model, "error": "missing_api_key"})
                continue
            try:
                comp = self._impl(p).complete(p.model, clean_system, clean_prompt, max_tokens, key, **({"effort": p.effort} if p.effort else {}))
            except ProviderError as e:
                reserved = worst_case if e.billed else 0.0
                self.usage.add(UsageRecord(now, actor, purpose, p.provider, p.model, "error", cost_usd=reserved, error=str(e)[:200]))
                spent += reserved
                attempts.append({"provider": p.provider, "model": p.model, "error": str(e)[:200]})
                continue

            cost = self._cost(p, comp.input_tokens, comp.output_tokens)
            self.usage.add(UsageRecord(now, actor, purpose, p.provider, p.model, "ok",
                                       comp.input_tokens, comp.output_tokens, cost))
            return {
                "text": scrub_text(comp.text),
                "provider": p.provider, "model": p.model,
                "input_tokens": comp.input_tokens, "output_tokens": comp.output_tokens,
                "cost_usd": round(cost, 6),
                "fallback_used": idx > 0,
                "truncated": comp.truncated,
                "redactions": redactions,
            }

        if budget_skips == len(self.providers):
            raise LLMError("budget_exceeded", f"Vuot ngan sach ngay ({self.budget_usd} USD)", 429,
                           {"spent_today_usd": round(spent, 6)})
        reasons = {a["error"] for a in attempts} - {"budget", "missing_api_key"}
        if len(reasons) == 1 and reasons <= set(REFUSALS):
            raise LLMError(reasons.pop(), "The AI provider turned the request away", 502, {"attempts": attempts})
        raise LLMError("all_providers_failed", "Moi nha cung cap deu that bai", 502, {"attempts": attempts})
