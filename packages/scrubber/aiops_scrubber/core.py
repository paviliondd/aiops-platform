"""Bo loc bi mat / PII (nguyen tac P7).

Ap dung cho: log, event, manifest, tin nhan chat, dau vao/dau ra cua LLM, chi tiet Audit Log.
Hai lop: (1) regex theo mau da biet, (2) phat hien theo entropy cho chuoi ngau nhien la.

Gioi han da biet (xem docs): entropy chi bat chuoi >= 24 ky tu co du hoa + thuong + so;
chuoi ngau nhien chi gom chu thuong + so, hoac chuoi hex thuan, chi bi bat khi di kem ten khoa
nhay cam (password=..., token: ...). Day la lop phong thu, khong thay the viec khong dua bi mat vao log.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

REDACTED = "***REDACTED***"

# Ten khoa duoc coi la nhay cam: phai KET THUC bang mot trong cac tu nay.
_SENSITIVE_WORDS = (
    r"password|passwd|pwd|passphrase|secret|token|api[_\-]?key|apikey|access[_\-]?key|"
    r"secret[_\-]?key|private[_\-]?key|client[_\-]?secret|credentials?|connection[_\-]?string|"
    r"auth[_\-]?key|signing[_\-]?key|encryption[_\-]?key"
)

# Gia tri la "khong phai bi mat" (placeholder, tham chieu, rong...) -> giu nguyen
_PLACEHOLDER = re.compile(
    r"^(?:null|none|nil|true|false|undefined|<[^>]*>|\$\{[^}]*\}|\$\([^)]*\)|\{\{.*\}\}|"
    r"secretkeyref|valuefrom|\*+)$",
    re.IGNORECASE,
)


def _is_placeholder(value: str) -> bool:
    v = value.strip()
    return v == "" or "REDACTED" in v or bool(_PLACEHOLDER.match(v))


@dataclass
class ScrubResult:
    text: str
    findings: dict[str, int] = field(default_factory=dict)

    @property
    def redacted(self) -> bool:
        return bool(self.findings)


def _shannon(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in (s.count(ch) for ch in set(s)))


# ---------------------------------------------------------------- quy tac regex
# Moi quy tac: (ten, regex, ham thay the). Ham nhan match va tra chuoi thay the.
Rule = tuple[str, "re.Pattern[str]", Callable[["re.Match[str]"], str]]


def _full(_: "re.Match[str]") -> str:
    return REDACTED


def _keep_prefix(group: int = 1) -> Callable[["re.Match[str]"], str]:
    def fn(m: "re.Match[str]") -> str:
        return m.group(group) + REDACTED

    return fn


def _kv_unquoted(m: "re.Match[str]") -> str:
    # group1 = ten khoa + dau phan cach ; group2 = gia tri
    return m.group(0) if _is_placeholder(m.group(2)) else m.group(1) + REDACTED


def _kv_quoted(m: "re.Match[str]") -> str:
    # group1 = ten khoa + dau phan cach + dau nhay mo ; group2 = gia tri ; group3 = dau nhay dong
    return m.group(0) if _is_placeholder(m.group(2)) else m.group(1) + REDACTED + m.group(3)


def _env_pair(m: "re.Match[str]") -> str:
    # Cap name/value cua bien moi truong trong manifest K8s
    return m.group(0) if _is_placeholder(m.group(3)) else m.group(1) + m.group(2) + REDACTED + m.group(4)


def _conn_string(m: "re.Match[str]") -> str:
    return m.group(0) if _is_placeholder(m.group(3)) else f"{m.group(1)}{m.group(2)}:{REDACTED}@"


_RULES: list[Rule] = [
    # --- khoa rieng tu (nhieu dong)
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----",
            re.DOTALL,
        ),
        _full,
    ),
    (  # khoa bi cat cut (khong co dong END)
        "private_key",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[A-Za-z0-9+/=\s]{16,}"),
        _full,
    ),
    # --- chuoi ket noi: scheme://user:password@host  -> giu user va host, che mat khau
    (
        "connection_string",
        re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.\-]*://)([^\s:/@'\"]*):([^\s@/'\"]+)@"),
        _conn_string,
    ),
    (  # token dat o vi tri user: https://ghp_xxx@github.com
        "url_token",
        re.compile(r"(://)[A-Za-z0-9_\-]{24,}(@)"),
        lambda m: f"{m.group(1)}{REDACTED}{m.group(2)}",
    ),
    # --- token co dinh dang rieng
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*"), _full),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA)[0-9A-Z]{16}\b"), _full),
    (
        "github_token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
        _full,
    ),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), _full),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), _full),
    ("llm_api_key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}"), _full),
    ("stripe_key", re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}\b"), _full),
    # --- Azure
    (
        "azure_key",
        re.compile(r"(?i)\b((?:AccountKey|SharedAccessKey|SharedAccessSignature)=)[^;\s'\"]+"),
        _keep_prefix(1),
    ),
    ("sas_signature", re.compile(r"([?&]sig=)[A-Za-z0-9%+/=]{10,}"), _keep_prefix(1)),
    # --- header Authorization / Bearer
    (
        "authorization_header",
        re.compile(
            r"(?i)(authorization[\"']?[ \t]*[:=][ \t]*[\"']?(?:bearer|basic|token|digest)?[ \t]*)"
            r"([A-Za-z0-9._~+/=\-]{8,})"
        ),
        lambda m: m.group(0) if _is_placeholder(m.group(2)) else m.group(1) + REDACTED,
    ),
    (
        "bearer_token",
        re.compile(r"(?i)\b(bearer[ \t]+)([A-Za-z0-9._~+/=\-]{16,})"),
        lambda m: m.group(0) if _is_placeholder(m.group(2)) else m.group(1) + REDACTED,
    ),
    # --- bien moi truong trong manifest K8s (YAML 2 dong va JSON)
    (
        "env_pair_yaml",
        re.compile(
            r"(?im)(-?[ \t]*name:[ \t]*[\"']?[\w.\-]*(?:" + _SENSITIVE_WORDS + r")[\"']?[ \t]*\r?\n[ \t]*value:[ \t]*)"
            r"([\"']?)([^\n\"']+)(\2)(?=[ \t]*(?:\r?\n|$))"
        ),
        _env_pair,
    ),
    (
        "env_pair_json",
        re.compile(
            r"(?i)(\"name\"[ \t]*:[ \t]*\"[^\"]*(?:" + _SENSITIVE_WORDS + r")\"[ \t]*,[ \t]*\"value\"[ \t]*:[ \t]*\")"
            r"([^\"]*)(\")"
        ),
        lambda m: m.group(0) if _is_placeholder(m.group(2)) else m.group(1) + REDACTED + m.group(3),
    ),
    # --- khoa=gia tri (gia tri co dau nhay, co the chua khoang trang)
    (
        "secret_kv_quoted",
        re.compile(
            r"(?i)(\b[\w.\-]*(?:" + _SENSITIVE_WORDS + r")[\"']?[ \t]*[:=][ \t]*([\"']))([^\"'\n]*)(\2)"
        ),
        lambda m: m.group(0) if _is_placeholder(m.group(3)) else m.group(1) + REDACTED + m.group(4),
    ),
    # --- khoa=gia tri (khong dau nhay)
    (
        "secret_kv",
        re.compile(
            r"(?i)(\b[\w.\-]*(?:" + _SENSITIVE_WORDS + r")[\"']?[ \t]*[:=][ \t]*)"
            r"(\$\{[^}\s]*\}|\$\([^)\s]*\)|\{\{[^}]*\}\}|[^\s\"',;&}\])]+)"
        ),
        _kv_unquoted,
    ),
    # --- PII: email
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b"), _full),
]

# --------------------------------------------------------------- lop entropy
_CANDIDATE = re.compile(r"[A-Za-z0-9_+=\-]{24,}")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX = re.compile(r"^[0-9a-fA-F]+$")


def _looks_random_secret(tok: str) -> bool:
    if _UUID.match(tok) or _HEX.match(tok):
        return False  # uuid, git sha, image digest: khong coi la bi mat
    if "REDACTED" in tok:
        return False
    has_upper = any(c.isupper() for c in tok)
    has_lower = any(c.islower() for c in tok)
    has_digit = any(c.isdigit() for c in tok)
    if not (has_upper and has_lower and has_digit):
        return False
    return _shannon(tok) >= 3.8


def _entropy_pass(text: str, findings: dict[str, int]) -> str:
    def repl(m: "re.Match[str]") -> str:
        tok = m.group(0)
        if _looks_random_secret(tok):
            findings["high_entropy"] = findings.get("high_entropy", 0) + 1
            return REDACTED
        return tok

    return _CANDIDATE.sub(repl, text)


# ---------------------------------------------------------------- API cong khai
def scrub(text: str, *, pii: bool = True, entropy: bool = True) -> ScrubResult:
    """Che bi mat trong mot chuoi. Tra ve van ban da che va thong ke theo loai."""
    if not text:
        return ScrubResult(text or "")
    findings: dict[str, int] = {}
    out = text
    for name, pattern, fn in _RULES:
        if name == "email" and not pii:
            continue

        def counted(m: "re.Match[str]", _fn=fn, _name=name) -> str:
            res = _fn(m)
            if res != m.group(0):
                findings[_name] = findings.get(_name, 0) + 1
            return res

        out = pattern.sub(counted, out)
    if entropy:
        out = _entropy_pass(out, findings)
    return ScrubResult(out, findings)


def scrub_text(text: str, **kw: Any) -> str:
    return scrub(text, **kw).text


_SENSITIVE_KEY = re.compile(r"(?i)(?:" + _SENSITIVE_WORDS + r")$")


def scrub_obj(obj: Any, **kw: Any) -> Any:
    """Che de quy trong dict/list/chuoi (vi du manifest da parse, chi tiet Audit Log, goi tin chat).

    - Gia tri chuoi duoc quet bang `scrub`.
    - Khoa nhay cam (password, token...) -> gia tri bi che hoan toan.
    - Secret cua K8s (kind: Secret): moi gia tri trong data/stringData bi che.
    """
    if isinstance(obj, str):
        return scrub(obj, **kw).text
    if isinstance(obj, list):
        return [scrub_obj(i, **kw) for i in obj]
    if isinstance(obj, tuple):
        return tuple(scrub_obj(i, **kw) for i in obj)
    if isinstance(obj, dict):
        is_k8s_secret = str(obj.get("kind", "")).lower() == "secret"
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            if is_k8s_secret and k in ("data", "stringData") and isinstance(v, dict):
                out[k] = {kk: REDACTED for kk in v}
            elif isinstance(k, str) and _SENSITIVE_KEY.search(k) and isinstance(v, (str, int, float)):
                out[k] = v if (isinstance(v, str) and _is_placeholder(v)) else REDACTED
            else:
                out[k] = scrub_obj(v, **kw)
        return out
    return obj
