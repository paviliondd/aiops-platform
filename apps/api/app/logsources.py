"""Error lines from log systems outside the watched clusters: Loki, Elasticsearch/OpenSearch, Graylog, Splunk, CloudWatch Logs.

The addresses and queries are server configuration, never user input. Lines go through the same scrubbing, grouping and
learning as pod logs. Each source keeps its own cursor, so a restart neither loses nor repeats lines.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .clusters import ALERT_SOURCES, EXTERNAL, LABEL
from .logscan import MAX_LINE, add_line, severity
from .runtime_env import ENV as ENV_VALUES

LIMIT = 1000
ENV = r"^[A-Z][A-Z0-9_]{1,63}$"


def check_url(url) -> None:
    u = urlsplit(url)
    internal = (u.hostname or "").endswith((".svc", ".svc.cluster.local"))
    if u.scheme not in (("https", "http") if internal else ("https",)) or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError("url must be HTTPS, or HTTP inside the cluster")


class LogSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=LABEL)
    type: Literal["loki", "elasticsearch", "graylog", "splunk", "cloudwatch"]
    url: str = Field(default="", max_length=500)
    query: str = Field(default="", max_length=2000)
    index: str = Field(default="*", pattern=r"^[A-Za-z0-9_.*,-]{1,200}$")       # Elasticsearch index pattern
    log_group: str = Field(default="", pattern=r"^[A-Za-z0-9_./#-]{0,512}$")       # CloudWatch
    region: str = Field(default="", pattern=r"^([a-z]{2}(-[a-z]+)+-\d)?$")
    service_field: str = Field(default="", pattern=r"^[A-Za-z0-9_.@-]{0,100}$")
    message_field: str = Field(default="message", pattern=r"^[A-Za-z0-9_.@-]{1,100}$")
    time_field: str = Field(default="@timestamp", pattern=r"^[A-Za-z0-9_.@-]{1,100}$")
    username_env: str | None = Field(default=None, pattern=ENV)
    token_env: str | None = Field(default=None, pattern=ENV)                       # token, or the password when username_env is set
    tenant: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._|-]{1,150}$")  # Loki X-Scope-OrgID

    @model_validator(mode="after")
    def complete(self):
        if self.id in ALERT_SOURCES: raise ValueError("reserved id")
        if self.type == "cloudwatch":
            if not self.log_group or not self.region: raise ValueError("cloudwatch needs log_group and region")
            return self
        check_url(self.url)
        return self


def load_sources(raw) -> list[LogSource]:
    sources = [LogSource.model_validate(item) for item in json.loads(raw)]
    if len({s.id for s in sources}) != len(sources): raise ValueError("duplicate log source")
    return sources


def dig(document, path):
    """Read 'kubernetes.labels.app' from nested or flat (dotted-key) documents."""
    if path in document: return document[path]
    for part in path.split("."):
        if not isinstance(document, dict): return None
        document = document.get(part)
    return document


def service_name(value) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "")).strip("-.")[:100]
    return text or "unknown"


def _time(value) -> datetime:
    if isinstance(value, (int, float)): return datetime.fromtimestamp(value / 1000, timezone.utc)
    at = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", str(value).replace("Z", "+00:00")))
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _auth(source, env):
    secret = env.get(source.token_env or "", "")
    if source.token_env and not secret: raise ValueError("missing credential")
    if source.type == "graylog" and not source.username_env: pair = f"{secret}:token"  # Graylog access tokens use Basic auth
    elif source.username_env: pair = f"{env.get(source.username_env, '')}:{secret}"
    else: return {"Authorization": ("ApiKey " if source.type == "elasticsearch" else "Bearer ") + secret} if secret else {}
    return {"Authorization": "Basic " + base64.b64encode(pair.encode()).decode()}


def fetch(source, since, until, env=None, transport=None, aws=None):
    """(time, service, line) rows, oldest first, at most LIMIT."""
    env = ENV_VALUES if env is None else env
    if source.type == "cloudwatch":
        if aws is None:
            import botocore.session
            # The pod's own identity (IRSA or Pod Identity); no access key is configured here.
            aws = botocore.session.get_session().create_client("logs", region_name=source.region)
        found = aws.filter_log_events(logGroupName=source.log_group, startTime=int(since.timestamp() * 1000) + 1, endTime=int(until.timestamp() * 1000),
                                      limit=LIMIT, **({"filterPattern": source.query} if source.query else {}))
        name = source.log_group.rstrip("/").rsplit("/", 1)[-1]
        return [(_time(e["timestamp"]), name, e["message"]) for e in found.get("events", [])]
    base, headers = source.url.rstrip("/"), _auth(source, env)
    if source.tenant: headers["X-Scope-OrgID"] = source.tenant
    with httpx.Client(timeout=20, trust_env=False, follow_redirects=False, transport=transport, headers=headers) as client:
        if source.type == "loki":
            r = client.get(base + "/loki/api/v1/query_range", params={"query": source.query or '{job=~".+"} |~ "(?i)(error|fatal|panic|exception)"', "limit": LIMIT, "direction": "forward",
                                                                    "start": int(since.timestamp() * 1e9) + 1, "end": int(until.timestamp() * 1e9)})
            r.raise_for_status()
            rows = []
            for stream in r.json()["data"]["result"]:
                labels = stream["stream"]
                name = labels.get(source.service_field) if source.service_field else next((labels[k] for k in ("service_name", "app", "service", "container", "job") if labels.get(k)), "")
                rows += [(datetime.fromtimestamp(int(at) / 1e9, timezone.utc), name, line) for at, line, *_ in stream["values"]]
            return sorted(rows, key=lambda r: r[0])
        if source.type == "elasticsearch":
            r = client.post(f"{base}/{quote(source.index, safe='*,')}/_search", json={"size": LIMIT, "sort": [{source.time_field: "asc"}], "query": {"bool": {"filter": [
                {"range": {source.time_field: {"gt": since.isoformat(), "lte": until.isoformat()}}}, {"query_string": {"query": source.query or "error OR fatal OR exception"}}]}}})
            r.raise_for_status()
            docs = [h["_source"] for h in r.json()["hits"]["hits"]]
            return [(_time(dig(d, source.time_field)), dig(d, source.service_field or "service.name"), str(dig(d, source.message_field) or "")) for d in docs]
        if source.type == "graylog":
            r = client.get(base + "/api/search/universal/absolute", headers={"Accept": "application/json", "X-Requested-By": "aiops"},
                           params={"query": source.query or "error OR fatal OR exception", "limit": LIMIT, "sort": "timestamp:asc",
                                   "from": since.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", "to": until.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"})
            r.raise_for_status()
            docs = [m["message"] for m in r.json().get("messages", [])]
            return [(_time(d["timestamp"]), dig(d, source.service_field or "source"), str(dig(d, source.message_field) or "")) for d in docs]
        query = source.query or "search index=* (error OR fatal OR exception)"
        r = client.post(base + "/services/search/v2/jobs/export", data={"search": query if query.lstrip().startswith(("search", "|")) else "search " + query, "output_mode": "json",
                                                                       "earliest_time": f"{since.timestamp():.3f}", "latest_time": f"{until.timestamp():.3f}", "count": LIMIT})
        r.raise_for_status()
        docs = [json.loads(line).get("result") for line in r.text.splitlines() if line.strip()]
        return sorted(((_time(d["_time"]), dig(d, source.service_field or "source"), d.get("_raw", "")) for d in docs[:LIMIT] if d), key=lambda r: r[0])


def scan(source, store, now=None, env=None, transport=None, aws=None) -> dict:
    now = now or datetime.now(timezone.utc)
    key = f"source/{source.id}"
    # Log systems index with a delay; reading up to half a minute ago avoids skipping late lines.
    since, until = store.cursor(key) or now - timedelta(minutes=10), now - timedelta(seconds=30)
    if until <= since: return {"lines": 0, "errors": 0, "new_patterns": 0}
    rows = fetch(source, since, until, env, transport, aws)
    groups, errors = {}, 0
    for at, name, line in rows:
        if at <= since: continue
        first = line.strip().splitlines()[0][:MAX_LINE] if line.strip() else ""
        level = severity(first)
        if level is None: continue
        add_line(groups, EXTERNAL, source.id, "Service/" + service_name(name), source.type, "", at, level, first, line[:3000])
        errors += 1
    # A full page means there is more to read, so continue from its last line on the next pass.
    created = store.save(key, rows[-1][0] if len(rows) >= LIMIT else until, list(groups.values()))
    return {"lines": len(rows), "errors": errors, "new_patterns": len(created)}
