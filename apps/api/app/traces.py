"""Failed requests around an incident, from Tempo or Jaeger.

A trace follows one request through every service it touched. The service at the bottom of the chain of errors is where the
request broke; the ones above only passed the error on. Asked when someone opens an incident or the AI analyses it, and nothing
is stored. Attributes of spans are not shown: they can hold tokens and personal data. The addresses are server configuration.
"""
from __future__ import annotations

import base64
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from aiops_scrubber import scrub_text
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .clusters import EXTERNAL, LABEL
from .incident_history import _time
from .logsources import ENV, check_url
from .runtime_env import ENV as ENV_VALUES

BEFORE, AFTER = timedelta(minutes=15), timedelta(minutes=15)
TRACES, READ, LIMIT = 20, 8, 5_000_000
NAME = re.compile(r"^[A-Za-z0-9._-]{1,253}$")


class TraceError(Exception):
    def __init__(self, code): self.code = code; super().__init__(code)


class TraceSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=LABEL)
    type: Literal["tempo", "jaeger"]
    url: str = Field(max_length=500)
    clusters: list[str] = Field(default_factory=list, max_length=50)  # empty: every watched cluster
    link: str = Field(default="", max_length=500)                     # page of one trace, with {id}
    username_env: str | None = Field(default=None, pattern=ENV)
    token_env: str | None = Field(default=None, pattern=ENV)
    tenant: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._|-]{1,150}$")

    @model_validator(mode="after")
    def complete(self):
        check_url(self.url)
        if self.link and ("{id}" not in self.link or not re.match(r"https?://[^\s\"'<>]+$", self.link)): raise ValueError("link needs an address with {id}")
        return self


def load_sources(raw) -> list[TraceSource]:
    found = [TraceSource.model_validate(item) for item in json.loads(raw)]
    if len({s.id for s in found}) != len(found): raise ValueError("duplicate trace source")
    return found


def source_for(sources, cluster_id): return next((s for s in sources if not s.clusters or cluster_id in s.clusters), None)


def _headers(source, env):
    secret, found = env.get(source.token_env or "", ""), {"X-Scope-OrgID": source.tenant} if source.tenant else {}
    if source.token_env and not secret: raise TraceError("trace_credential_missing")
    if source.username_env: found["Authorization"] = "Basic " + base64.b64encode(f"{env.get(source.username_env, '')}:{secret}".encode()).decode()
    elif secret: found["Authorization"] = "Bearer " + secret
    return found


def _get(client, path, **params) -> dict:
    try:
        with client.stream("GET", path, params=params) as r:
            if r.status_code in (401, 403): raise TraceError("trace_access_denied")
            if r.status_code != 200: raise TraceError("trace_request_failed")
            body = bytearray()
            for part in r.iter_bytes():
                body += part
                if len(body) > LIMIT: raise TraceError("trace_too_large")
        found = json.loads(body)
        if not isinstance(found, dict): raise ValueError()
        return found
    except httpx.HTTPError: raise TraceError("trace_unreachable") from None
    except ValueError: raise TraceError("trace_request_failed") from None


def _attributes(rows) -> dict: return {a.get("key"): next(iter((a.get("value") or {}).values()), None) for a in rows or []}


def _tempo_spans(document) -> list[dict]:
    spans = []
    for batch in document.get("batches") or document.get("resourceSpans") or (document.get("trace") or {}).get("resourceSpans") or []:
        service = _attributes((batch.get("resource") or {}).get("attributes")).get("service.name") or "?"
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for s in scope.get("spans") or []:
                status, start = s.get("status") or {}, int(s.get("startTimeUnixNano") or 0)
                spans.append({"id": s.get("spanId"), "parent": s.get("parentSpanId") or None, "service": str(service), "name": str(s.get("name", "")), "error": status.get("code") in (2, "STATUS_CODE_ERROR"),
                              "message": str(status.get("message") or ""), "start": start / 1e9, "ms": max(0, int(s.get("endTimeUnixNano") or start) - start) / 1e6})
    return spans


def _jaeger_spans(trace) -> list[dict]:
    services, spans = {k: p.get("serviceName", "?") for k, p in (trace.get("processes") or {}).items()}, []
    for s in trace.get("spans") or []:
        tags = {t.get("key"): t.get("value") for t in s.get("tags") or []}
        spans.append({"id": s.get("spanID"), "parent": next((r.get("spanID") for r in s.get("references") or [] if r.get("refType") == "CHILD_OF"), None), "service": services.get(s.get("processID"), "?"),
                      "name": str(s.get("operationName", "")), "error": tags.get("error") in (True, "true") or tags.get("otel.status_code") == "ERROR", "message": str(tags.get("otel.status_description") or ""),
                      "start": s.get("startTime", 0) / 1e6, "ms": s.get("duration", 0) / 1e3})
    return spans


def summary(key, spans) -> dict | None:
    """One failed request: where it entered and where it broke."""
    if not spans: return None
    known, failed = {s["id"]: s for s in spans}, [s for s in spans if s["error"]]
    if not failed: return None
    root = next((s for s in spans if s["parent"] not in known), spans[0])
    passed_on = {s["parent"] for s in failed}
    # Among errors that no called service explains, the earliest one came first.
    broke = min((s for s in failed if s["id"] not in passed_on), key=lambda s: s["start"], default=failed[0])
    path, at, seen = [], broke, set()
    while at is not None and at["id"] not in seen:
        seen.add(at["id"])
        if not path or path[-1] != at["service"]: path.append(at["service"])
        at = known.get(at["parent"])
    def text(value, most=200): return scrub_text(value)[:most]
    return {"id": key, "at": datetime.fromtimestamp(root["start"], timezone.utc).isoformat(), "entry": text(root["name"]), "entry_service": text(root["service"]), "duration_ms": round(root["ms"], 1),
            "broke_in": text(broke["service"]), "operation": text(broke["name"]), "message": text(broke["message"], 300), "path": [text(p) for p in reversed(path)][:12], "spans": len(spans)}


def _find(source, names, since, until, client) -> list[dict]:
    found = {}
    if source.type == "tempo":
        either = " || ".join(f'resource.{field} = "{n}"' for n in names for field in ("service.name", "k8s.deployment.name"))
        rows = _get(client, "/api/search", q=f"{{ ({either}) && status = error }}", start=int(since.timestamp()), end=int(until.timestamp()) + 1, limit=TRACES).get("traces") or []
        for row in rows[:READ]:
            key = str(row.get("traceID", ""))
            if re.fullmatch(r"[0-9a-fA-F]{8,32}", key): found[key] = _tempo_spans(_get(client, f"/api/traces/{key}"))
        return [f for key, spans in found.items() if (f := summary(key, spans))]
    for name in names:
        for trace in _get(client, "/api/traces", service=name, tags='{"error":"true"}', start=int(since.timestamp() * 1e6), end=int(until.timestamp() * 1e6), limit=TRACES).get("data") or []:
            found[str(trace.get("traceID", ""))] = _jaeger_spans(trace)
        if found: break
    return [f for key, spans in found.items() if (f := summary(key, spans))]


def names_of(row, snapshots) -> list[str]:
    """What the workload may be called in traces: its own name, or a Service in front of it."""
    target, found = f"{row['workload']['kind']}/{row['workload']['name']}", [row["workload"]["name"]]
    for s in snapshots:
        if (s["cluster_id"], s["namespace"]) == (row["cluster_id"], row["namespace"]): found += [x["name"] for x in s["services"] if target in x["targets"]]
    return [n for n in dict.fromkeys(found) if NAME.match(n)][:4]


def around(row, sources, snapshots, now=None, env=None, transport=None) -> dict:
    """{state, items, broke_in}. state: ready, not_configured or the code of what went wrong."""
    now, source = now or datetime.now(timezone.utc), source_for(sources, row["cluster_id"])
    if source is None or row["cluster_id"] == EXTERNAL or row["workload"]["kind"] == "Node": return {"state": "not_configured", "items": [], "broke_in": []}
    opened = _time(row.get("opened_at") or row["first_seen"])
    try:
        with httpx.Client(base_url=source.url.rstrip("/"), timeout=8, trust_env=False, follow_redirects=False, transport=transport, headers=_headers(source, ENV_VALUES if env is None else env)) as client:
            items = _find(source, names_of(row, snapshots), opened - BEFORE, min(now, opened + AFTER), client)
    except TraceError as error: return {"state": error.code, "items": [], "broke_in": []}
    items.sort(key=lambda i: i["at"], reverse=True)
    counted = Counter((i["broke_in"], i["operation"]) for i in items)
    return {"state": "ready", "source": source.id, "items": [{**i, "link": source.link.replace("{id}", i["id"]) if source.link else None} for i in items[:10]], "read": len(items),
            "broke_in": [{"service": service, "operation": operation, "count": n} for (service, operation), n in counted.most_common(3)]}


def for_model(found) -> list[dict]: return [{k: i[k] for k in ("broke_in", "operation", "message", "path")} for i in found["items"][:3]]


def reachable(source, env=None, transport=None) -> str:
    """'available' or why not. Used by the coverage page's hourly check."""
    try:
        with httpx.Client(base_url=source.url.rstrip("/"), timeout=5, trust_env=False, follow_redirects=False, transport=transport, headers=_headers(source, ENV_VALUES if env is None else env)) as client:
            if source.type == "tempo": _get(client, "/api/search", limit=1)
            else: _get(client, "/api/services")
        return "available"
    except TraceError as error: return error.code
