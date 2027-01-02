"""Connections an administrator adds in the interface: chat channels, metrics, logs, traces, AI and AWS.

The rest of the service keeps reading its settings and looking credentials up by name. This module lays what was entered over both,
in every process, and asks the parts that cache a client to build a new one. What was declared at install stays as it is.

A credential goes in and never comes out: it is encrypted before it is stored, no route returns it, and it is kept out of
os.environ so that programs started by this service cannot inherit it. When the address of a connection changes, its credentials
have to be entered again, so nobody can point a stored key at a machine of their own.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import aws_setup, aws_watch, logsources, prom, reach, traces
from .clusters import LABEL, ClusterError
from .config import settings
from .llm import EFFORTS, parse_providers
from .notifications import EMAIL, PHONE, WEBHOOKS, Notifier
from .runtime_env import ENV
from .secretbox import BoxError, box

log = logging.getLogger("aiops.connections")
KIND, STATE, REFRESH_SECONDS, LIMIT = "connection", "connection-state", 10, 60
SETTINGS = ("notification_channels", "notifications_enabled", "notification_outbox_enabled", "notification_config_revision", "log_sources", "trace_sources", "aws_accounts", "llm_providers", "k8s_clusters")
ACCESS_KEY, REGION = r"(AKIA|ASIA)[A-Z0-9]{12,128}", r"[a-z]{2}(-[a-z]+)+-\d"


class ConnectionProblem(Exception):
    def __init__(self, code, status=422, field=None): self.code, self.status, self.field = code, status, field; super().__init__(code)


@dataclass(frozen=True)
class Field:
    name: str
    secret: bool = False
    required: bool = True
    pattern: str = r"[^\r\n\t]{1,500}"
    type: str = "text"            # text, url, number, choice, cluster, region
    options: tuple = ()
    default: str = ""
    example: str = ""
    env: str = ""                 # fixed name, for kinds that exist once
    destination: bool = False     # decides who receives the credentials

    def public(self): return {k: getattr(self, k) for k in ("name", "secret", "required", "type", "options", "default", "example")}


@dataclass(frozen=True)
class Kind:
    id: str
    group: str                    # notify, metrics, logs, traces, ai, cloud, receive
    fields: tuple
    many: bool = False
    testable: bool = True
    guide: str = ""               # which setup helper the page offers

    def public(self): return {"id": self.id, "group": self.group, "many": self.many, "testable": self.testable, "guide": self.guide, "fields": [f.public() for f in self.fields]}


def _url(example, **more): return Field("url", type="url", pattern=r"https?://[^\s\"'<>]{3,490}", example=example, destination=True, **more)


def _hook(kind, example):
    env, pattern = WEBHOOKS[kind]
    return Field("webhook_url", secret=True, pattern=pattern.pattern, example=example, env=env)


LOGIN = (Field("username", required=False), Field("token", secret=True, required=False, pattern=r"[^\r\n]{1,4000}"))
TENANT = Field("tenant", required=False, pattern=r"[A-Za-z0-9._|-]{1,150}")
AI = (Field("model", pattern=r"[A-Za-z0-9._:/@-]{1,120}"), Field("api_key", secret=True, pattern=r"[\x21-\x7e]{8,500}"),
      Field("input_usd_per_mtok", required=False, type="number", pattern=r"\d{1,4}(\.\d{1,4})?"), Field("output_usd_per_mtok", required=False, type="number", pattern=r"\d{1,4}(\.\d{1,4})?"),
      Field("effort", required=False, type="choice", options=EFFORTS))
AWS_KEY = (Field("access_key_id", secret=True, pattern=ACCESS_KEY, example="AKIA…"), Field("secret_access_key", secret=True, pattern=r"[A-Za-z0-9/+=]{16,128}"))
ROLE = r"arn:aws(-cn|-us-gov)?:iam::\d{12}:role/[A-Za-z0-9/_+=,.@-]{1,128}"
USER = r"arn:aws(-cn|-us-gov)?:(iam::\d{12}:(user/.+|root)|sts::.+)"  # a signed-in identity, which is easily taken for the role

KINDS = {k.id: k for k in (
    Kind("slack", "notify", (_hook("slack", "https://hooks.slack.com/services/…"),)),
    Kind("telegram", "notify", (Field("bot_token", secret=True, pattern=r"[0-9]+:[A-Za-z0-9_-]+", example="123456:ABC…", env="TELEGRAM_BOT_TOKEN"), Field("chat_id", pattern=r"-?[0-9]{1,20}", example="-1001234567890", env="TELEGRAM_CHAT_ID"))),
    Kind("teams", "notify", (_hook("teams", "https://….environment.api.powerplatform.com/…"),)),
    Kind("discord", "notify", (_hook("discord", "https://discord.com/api/webhooks/…"),)),
    Kind("lark", "notify", (_hook("lark", "https://open.larksuite.com/open-apis/bot/v2/hook/…"),)),
    Kind("email", "notify", (Field("smtp_host", pattern=r"[A-Za-z0-9.-]{3,253}", example="smtp.example.com", env="SMTP_HOST", destination=True), Field("smtp_port", type="number", required=False, pattern=r"\d{2,5}", default="465", env="SMTP_PORT", destination=True),
                             Field("sender", pattern=EMAIL.pattern.strip("^$"), example="aiops@example.com", env="SMTP_FROM"), Field("recipient", pattern=EMAIL.pattern.strip("^$"), example="team@example.com", env="ALERT_EMAIL_TO"),
                             Field("username", env="SMTP_USERNAME"), Field("password", secret=True, env="SMTP_PASSWORD"))),
    Kind("viber", "notify", (Field("auth_token", secret=True, env="VIBER_AUTH_TOKEN"), Field("receiver_id", env="VIBER_RECEIVER_ID"))),
    Kind("webhook", "notify", (_hook("webhook", "https://example.com/alerts"), Field("signing_key", secret=True, required=False, pattern=r"[\x21-\x7e]{16,200}", env="ALERT_WEBHOOK_SECRET"))),
    Kind("pagerduty", "notify", (Field("routing_key", secret=True, pattern=r"[A-Za-z0-9]{32}", env="PAGERDUTY_ROUTING_KEY"),), testable=False),
    Kind("incidentio", "notify", (Field("alert_url", pattern=r"https://api\.incident\.io/v2/alert_events/http/[A-Za-z0-9]{10,64}", example="https://api.incident.io/v2/alert_events/http/…", env="INCIDENTIO_ALERT_URL"), Field("token", secret=True, env="INCIDENTIO_ALERT_TOKEN")), testable=False),
    Kind("servicenow", "notify", (Field("instance_url", pattern=r"https://[a-z0-9-]{1,63}\.service-now\.com/?", example="https://company.service-now.com", env="SERVICENOW_URL", destination=True), Field("username", env="SERVICENOW_USERNAME"), Field("password", secret=True, env="SERVICENOW_PASSWORD")), testable=False),
    Kind("twilio", "notify", (Field("account_sid", pattern=r"AC[0-9a-f]{32}", example="AC…", env="TWILIO_ACCOUNT_SID"), Field("auth_token", secret=True, env="TWILIO_AUTH_TOKEN"), Field("from_number", pattern=PHONE.pattern, example="+15551234567", env="TWILIO_FROM_NUMBER")), testable=False),
    Kind("prometheus", "metrics", (Field("cluster_id", type="cluster", pattern=LABEL), _url("http://prometheus-server.monitoring.svc"), *LOGIN), many=True),
    Kind("loki", "logs", (_url("http://loki.monitoring.svc:3100"), Field("query", required=False, example='{namespace="shop"} |= "error"'), TENANT, *LOGIN), many=True),
    Kind("elasticsearch", "logs", (_url("https://elastic.example.com:9200"), Field("index", required=False, pattern=r"[A-Za-z0-9_.*,-]{1,200}", default="*"), Field("query", required=False, example="level:error"), *LOGIN), many=True),
    Kind("graylog", "logs", (_url("https://graylog.example.com"), Field("query", required=False, example="level:<4"), *LOGIN), many=True),
    Kind("splunk", "logs", (_url("https://splunk.example.com:8089"), Field("query", required=False, example="index=main error"), *LOGIN), many=True),
    Kind("tempo", "traces", (_url("http://tempo.monitoring.svc:3200"), TENANT, *LOGIN), many=True),
    Kind("jaeger", "traces", (_url("http://jaeger-query.monitoring.svc:16686"), *LOGIN), many=True),
    Kind("anthropic", "ai", AI), Kind("openai", "ai", AI), Kind("groq", "ai", AI),
    Kind("openai_compatible", "ai", (Field("base_url", type="url", pattern=r"https?://[^\s\"'<>]{3,490}", example="http://ollama.ai.svc:11434/v1", destination=True), AI[0], Field("api_key", secret=True, required=False, pattern=r"[\x21-\x7e]{1,500}"), *AI[2:])),
    Kind("aws_watch", "cloud", (Field("account_id", pattern=r"\d{12}", example="111122223333"), Field("regions", pattern=rf"{REGION}( *, *{REGION}){{0,9}}", example="ap-southeast-1"), Field("role_arn", pattern=ROLE, example="arn:aws:iam::111122223333:role/aiops-reader", destination=True), *AWS_KEY,
                                Field("external_id", secret=True, required=False, pattern=r"[A-Za-z0-9+=,.@:/_-]{8,128}")), many=True, guide="read"),
    Kind("aws_deploy", "cloud", (Field("account_id", pattern=r"\d{12}", example="111122223333"), Field("region", pattern=REGION, example="ap-southeast-1"), Field("role_arn", pattern=ROLE, example="arn:aws:iam::111122223333:role/aiops-deployer", destination=True), Field("prefix", pattern=r"[a-z][a-z0-9-]{0,14}[a-z0-9]", default="tf"),
                                 *AWS_KEY, Field("external_id", secret=True, required=False, pattern=r"[A-Za-z0-9+=,.@:/_-]{8,128}")), many=True, guide="deploy"),
    Kind("alertmanager", "receive", (Field("secret", secret=True, pattern=r"[\x21-\x7e]{16,200}", env="ALERTMANAGER_WEBHOOK_SECRET"),), testable=False),
    Kind("intake", "receive", (Field("secret", secret=True, pattern=r"[\x21-\x7e]{16,200}", env="ALERT_INTAKE_TOKEN"),), testable=False),
    Kind("sentry", "receive", (Field("secret", secret=True, pattern=r"[\x21-\x7e]{16,200}", env="SENTRY_WEBHOOK_SECRET"),), testable=False),
)}


def _safe_address(value, name):
    """Never an address that only answers inside this machine or hands out the identity of the node."""
    host = urlsplit(value).hostname or ""
    try: address = ipaddress.ip_address(host)
    except ValueError: address = None
    if host == "localhost" or host.endswith(".localhost") or host == "metadata.google.internal" or address is not None and (address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast):
        raise ConnectionProblem("connection_address_refused", field=name)


def check_values(kind: Kind, given: dict, old: dict) -> tuple[dict, dict]:
    """(public values, secrets). A secret that is left out keeps the stored one, unless the destination changes."""
    unknown = set(given) - {f.name for f in kind.fields}
    if unknown: raise ConnectionProblem("connection_field_unknown", field=sorted(unknown)[0][:60])
    public, secrets = {}, {}
    for f in kind.fields:
        value = str(given.get(f.name) or "").strip()
        if not value and not f.secret: value = f.default
        if f.name == "role_arn" and re.fullmatch(USER, value): raise ConnectionProblem("connection_role_is_user", field=f.name)
        if value and not re.fullmatch(f.pattern, value): raise ConnectionProblem("connection_field_invalid", field=f.name)
        if value and f.type == "url": _safe_address(value, f.name)
        if value and f.name == "webhook_url": _safe_address(value, f.name)
        if f.secret:
            if value: secrets[f.name] = value
        elif value: public[f.name] = value
    moved = any(f.destination and old["values"].get(f.name) != public.get(f.name) for f in kind.fields) if old else False
    kept = {} if moved or not old else {k: v for k, v in old["secrets"].items() if k not in secrets}
    if moved and set(old["secrets"]) - set(secrets): raise ConnectionProblem("connection_secret_again", field=sorted(set(old["secrets"]) - set(secrets))[0])
    secrets = {**kept, **secrets}
    for f in kind.fields:
        if f.required and not (secrets if f.secret else public).get(f.name): raise ConnectionProblem("connection_field_required", field=f.name)
    if public.get("username") and kind.group in ("metrics", "logs", "traces") and "token" not in secrets: raise ConnectionProblem("connection_field_required", field="token")
    return public, secrets


@dataclass
class Overlay:
    lists: dict = field(default_factory=lambda: {"notification_channels": [], "log_sources": [], "trace_sources": [], "aws_accounts": [], "llm_providers": []})
    prometheus: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)


def add(overlay: Overlay, kind: Kind, key: str, values: dict, secrets: dict) -> None:
    """One connection in the form the rest of the service already reads. Raises ValueError when that part would refuse it."""
    everything, slug = {**values, **secrets}, key.upper().replace("-", "_")

    def named(name):  # the secret under a name of its own; None when it was not given
        if name not in everything: return None
        env = f"CONN_{kind.id.upper()}_{slug}_{name.upper()}"[-64:]
        env = env if env[0].isalpha() else "C" + env[1:]
        overlay.env[env] = everything[name]
        return env
    if kind.group in ("notify", "receive"):
        overlay.env.update({f.env: everything[f.name] for f in kind.fields if f.name in everything})
        if kind.group == "notify": overlay.lists["notification_channels"].append({"type": kind.id})
    elif kind.id == "prometheus":
        overlay.prometheus[values["cluster_id"]] = {"prometheus_url": values["url"], "prometheus_ca_file": None, "prometheus_username_env": named("username"), "prometheus_token_env": named("token")}
    elif kind.group == "logs":
        item = {"id": key, "type": kind.id, "url": values["url"], **{k: values[k] for k in ("query", "index", "tenant") if k in values}, "username_env": named("username"), "token_env": named("token")}
        logsources.LogSource.model_validate(item); overlay.lists["log_sources"].append(item)
    elif kind.group == "traces":
        item = {"id": key, "type": kind.id, "url": values["url"], **({"tenant": values["tenant"]} if "tenant" in values else {}), "username_env": named("username"), "token_env": named("token")}
        traces.TraceSource.model_validate(item); overlay.lists["trace_sources"].append(item)
    elif kind.group == "ai":
        item = {"provider": kind.id, "model": values["model"], "api_key_env": named("api_key") or "", **{k: float(values[k]) for k in ("input_usd_per_mtok", "output_usd_per_mtok") if k in values},
                **{k: values[k] for k in ("effort", "base_url") if k in values}}
        parse_providers(json.dumps([item])); overlay.lists["llm_providers"].append(item)
    elif kind.id == "aws_watch":
        item = {"id": key, "account_id": values["account_id"], "regions": [r.strip() for r in values["regions"].split(",")], "role_arn": values["role_arn"], "external_id_env": named("external_id"),
                "access_key_env": named("access_key_id"), "secret_key_env": named("secret_access_key")}
        aws_watch.load_accounts(json.dumps([item])); overlay.lists["aws_accounts"].append(item)
    elif kind.id == "aws_deploy":
        if values["role_arn"].split(":")[4] != values["account_id"]: raise ValueError("the role belongs to another account")
        aws_setup.Setup(purpose="deploy", account_id=values["account_id"], region=values["region"], prefix=values["prefix"])  # read by the Terraform runner only


def _items(raw) -> list:
    """A setting that cannot be read is reported by the part that owns it; it must not stop the others here."""
    try: found = json.loads(raw)
    except ValueError: return []
    return [i for i in found if isinstance(i, dict)] if isinstance(found, list) else []


def key_of(kind, name): return f"{kind.id}:{name}" if kind.many else kind.id


def opened(key, document) -> dict: return box().open(document["sealed"], KIND + "/" + key)


class Live:
    """What this process runs with. One per process; the API, the executor and the collector each refresh their own."""

    def __init__(self): self.lock, self.base, self.revision, self.unreadable, self.listeners = threading.RLock(), None, None, set(), []

    def reset(self):
        """Back to what was declared at install."""
        with self.lock:
            if self.base is not None:
                for name, value in self.base.items(): setattr(settings, name, value)
                self.base = None; ENV.overlay = {}; self._forget()
            self.revision, self.unreadable = None, set()

    def installed(self, name): return self.base[name] if self.base else getattr(settings, name)

    @staticmethod
    def _forget():
        """Drop every client that was built from the old settings. Requests under way keep theirs."""
        from . import deps, notifications, routes_clusters, routes_execution, routes_gitops, routes_runbooks
        for cached in (notifications.get_notifier, deps._llm_gateway, routes_clusters.get_registry, routes_execution.get_execution_service, routes_gitops.get_gitops_service, routes_runbooks.get_runbook_service): cached.cache_clear()

    def apply(self, documents):
        with self.lock:
            if self.base is None: self.base = {name: getattr(settings, name) for name in SETTINGS}
            overlay, unreadable, base = Overlay(), set(), self.base
            for key, document in sorted(documents.list(KIND)):
                kind = KINDS.get(document["kind"])
                if kind is None or not document["enabled"]: continue
                part = Overlay()
                try: add(part, kind, document["name"], document["values"], opened(key, document))
                except (BoxError, ValueError, KeyError) as error:
                    unreadable.add(key); log.warning("connection_skipped key=%s type=%s", key, type(error).__name__); continue
                for name, items in part.lists.items(): overlay.lists[name] += items
                overlay.prometheus.update(part.prometheus); overlay.env.update(part.env)
            merged = {}
            for name, items in overlay.lists.items():
                same = "type" if name == "notification_channels" else "id"
                taken = {i.get(same) for i in items}
                declared = [i for i in _items(base[name]) if name == "llm_providers" or i.get(same) not in taken]
                if items: merged[name] = json.dumps((items + declared) if name == "llm_providers" else (declared + items))
            chat = overlay.lists["notification_channels"]
            clusters = [{**c, **overlay.prometheus[c["id"]]} if c.get("id") in overlay.prometheus else c for c in _items(base["k8s_clusters"])]
            stamp = documents.get(STATE, "notify", {}).get("revision", 0)
            merged = {**{name: base[name] for name in SETTINGS}, **merged, **({"k8s_clusters": json.dumps(clusters)} if overlay.prometheus else {}), "notifications_enabled": base["notifications_enabled"] or bool(chat), "notification_outbox_enabled": base["notification_outbox_enabled"] or bool(chat),
                       "notification_config_revision": f"{base['notification_config_revision'][:40]}-c{stamp}" if stamp else base["notification_config_revision"]}
            ENV.overlay = overlay.env
            for name, value in merged.items(): setattr(settings, name, value)
            self.unreadable = unreadable
            self._forget()
        for listener in list(self.listeners): listener()

    def refresh(self, documents) -> bool:
        """Apply when something was saved since the last look. Cheap: one small read."""
        revision = documents.get(STATE, "all", {}).get("revision", 0)
        if revision == self.revision or (self.revision is None and not revision): self.revision = revision; return False
        self.apply(documents); self.revision = revision
        return True

    def watch(self, documents, stop):
        """Keep this process current in a thread of its own. A database that does not answer changes nothing."""
        def loop():
            while True:
                try: self.refresh(documents())
                except Exception as error: log.warning("connections_refresh_failed type=%s", type(error).__name__)
                if stop.wait(REFRESH_SECONDS): return
        thread = threading.Thread(target=loop, daemon=True, name="connections"); thread.start()
        return thread


live = Live()


def _changed(documents, kind):
    documents.update(STATE, "all", lambda d: {"revision": d["revision"] + 1}, {"revision": 0})
    # Messages that wait for a channel are tied to its settings. Only a change of channels may cancel them.
    if kind.group == "notify": documents.update(STATE, "notify", lambda d: {"revision": d["revision"] + 1}, {"revision": 0})
    live.refresh(documents)


def view(key, document) -> dict:
    kind = KINDS[document["kind"]]
    return {"key": key, **{k: document[k] for k in ("kind", "name", "enabled", "values", "updated_by", "updated_at")}, "group": kind.group, "secrets": document["secrets"], "test": document.get("test"), "readable": key not in live.unreadable}


def declared() -> list[dict]:
    """What the installer or Helm set. Shown so nobody adds it twice; changed there, not here."""
    out = [{"kind": c["type"], "name": c["type"], "group": "notify"} for c in _items(live.installed("notification_channels"))]
    out += [{"kind": s["type"], "name": s["id"], "group": "logs"} for s in _items(live.installed("log_sources"))] + [{"kind": s["type"], "name": s["id"], "group": "traces"} for s in _items(live.installed("trace_sources"))]
    out += [{"kind": "aws_watch", "name": a["id"], "group": "cloud"} for a in _items(live.installed("aws_accounts"))] + [{"kind": p["provider"], "name": p["model"], "group": "ai"} for p in _items(live.installed("llm_providers"))]
    return out + [{"kind": "prometheus", "name": c["id"], "group": "metrics"} for c in _items(live.installed("k8s_clusters")) if c.get("prometheus_url")]


def save(documents, kind_id, name, given, enabled, username, clusters=()):
    kind = KINDS.get(kind_id)
    if kind is None: raise ConnectionProblem("connection_kind_unknown", 404)
    if kind.id == "prometheus": name = str(given.get("cluster_id") or "")
    name = name if kind.many else kind.id
    if kind.many and not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?", name or "") : raise ConnectionProblem("connection_field_invalid", field="name")
    if kind.id == "prometheus" and name not in clusters: raise ConnectionProblem("connection_field_invalid", field="cluster_id")
    key = key_of(kind, name)
    if kind.many and kind.id != "prometheus" and any(d["group"] == kind.group and d["name"] == name for d in declared()): raise ConnectionProblem("connection_name_taken", 409, "name")
    if kind.group in ("logs", "traces") and any(k != key and d["name"] == name and KINDS[d["kind"]].group == kind.group for k, d in documents.list(KIND) if d["kind"] in KINDS): raise ConnectionProblem("connection_name_taken", 409, "name")
    stored = documents.get(KIND, key)
    if stored is None and len(documents.list(KIND)) >= LIMIT: raise ConnectionProblem("connection_limit", 409)
    old = None
    if stored:
        try: old = {"values": stored["values"], "secrets": opened(key, stored)}
        except BoxError: old = None  # the key of this install changed; everything has to be entered again
    values, secrets = check_values(kind, given, old)
    try: add(Overlay(), kind, name, values, secrets)
    except ValueError: raise ConnectionProblem("connection_refused", field="url" if any(f.name == "url" for f in kind.fields) else None) from None
    if kind.group == "notify" and not Notifier([], env={f.env: {**values, **secrets}.get(f.name, "") for f in kind.fields if f.env}).configured(kind.id): raise ConnectionProblem("connection_refused")
    try: sealed = box().seal(secrets, KIND + "/" + key)
    except BoxError as error: raise ConnectionProblem(error.code, 409) from None
    documents.put(KIND, key, {"kind": kind.id, "name": name, "enabled": enabled, "values": values, "secrets": sorted(secrets), "sealed": sealed, "updated_by": username, "updated_at": datetime.now(timezone.utc).isoformat(), "test": None})
    _changed(documents, kind)
    return key


def switch(documents, key, enabled, username):
    def change(document):
        if document is None: raise ConnectionProblem("connection_not_found", 404)
        return {**document, "enabled": enabled, "updated_by": username, "updated_at": datetime.now(timezone.utc).isoformat()}
    _changed(documents, KINDS[documents.update(KIND, key, change)["kind"]])


def remove(documents, key):
    document = documents.get(KIND, key)
    # Without it nobody could remove what was created.
    if any(s["connection"] == key and s["resources"] for _k, s in documents.list("stack")): raise ConnectionProblem("connection_in_use", 409)
    if document is None or not documents.delete(KIND, key): raise ConnectionProblem("connection_not_found", 404)
    if document["kind"] in KINDS: _changed(documents, KINDS[document["kind"]])


def credentials(documents, key, kind_id) -> tuple[dict, dict]:
    """(values, secrets) of one enabled connection, for the one part that needs them."""
    document = documents.get(KIND, key)
    if document is None or document["kind"] != kind_id or not document["enabled"]: raise ConnectionProblem("connection_not_found", 404)
    try: return document["values"], opened(key, document)
    except BoxError as error: raise ConnectionProblem(error.code, 409) from None


SAMPLE = {"id": "sample", "event": "test", "cluster_id": "production", "namespace": "shop", "pod": "checkout-7d9f", "severity": "critical", "signals": ["CrashLoopBackOff"], "workload": "Deployment/checkout"}


def models(kind_id, values, secrets, transport=None) -> str:
    """Asks the provider which models this key may use. Costs nothing and sends no text."""
    import httpx
    base = {"anthropic": "https://api.anthropic.com/v1", "openai": "https://api.openai.com/v1", "groq": "https://api.groq.com/openai/v1"}.get(kind_id) or values["base_url"].rstrip("/")
    key = secrets.get("api_key", "")
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"} if kind_id == "anthropic" else {"Authorization": "Bearer " + key} if key else {}
    try:
        with httpx.Client(timeout=10, trust_env=False, follow_redirects=False, transport=transport, headers=headers) as client:
            answer = client.get(base + "/models/" + values["model"]) if kind_id in ("anthropic", "openai") else client.get(base + "/models")
            if answer.status_code in (401, 403): return "provider_key_rejected"
            if answer.status_code == 404: return "provider_model_missing"
            if answer.status_code != 200: return "connection_bad_answer"
            if kind_id not in ("anthropic", "openai") and values["model"] not in {m.get("id") for m in answer.json().get("data", [])}: return "provider_model_missing"
            return "available"
    except (httpx.HTTPError, ValueError, AttributeError): return "connection_unreachable"


def probe(kind, name, values, secrets, *, transport=None, connect=None, notifier=None) -> str:
    """'available' or a stable code. Never the text of an answer."""
    if not kind.testable: return "not_testable"
    overlay = Overlay(); add(overlay, kind, name, values, secrets)
    if kind.group == "notify":
        sender = (notifier or Notifier)([{"type": kind.id}], True, overlay.env)
        return "available" if sender.attempt(kind.id, SAMPLE)["status"] == "sent" else "connection_not_delivered"
    if kind.id == "prometheus":
        cfg = SimpleNamespace(**overlay.prometheus[values["cluster_id"]])
        try: return "available" if prom.query(cfg, "vector(1)", transport, env=overlay.env) else "connection_bad_answer"
        except ClusterError as error: return error.code
    if kind.group == "logs":
        import httpx
        now = datetime.now(timezone.utc)
        try: logsources.fetch(logsources.LogSource.model_validate(overlay.lists["log_sources"][0]), now - timedelta(minutes=5), now, overlay.env, transport); return "available"
        except httpx.HTTPStatusError as error: return "connection_denied" if error.response.status_code in (401, 403) else "connection_bad_answer"
        except httpx.HTTPError: return "connection_unreachable"
        except Exception: return "connection_bad_answer"
    if kind.group == "traces": return traces.reachable(traces.TraceSource.model_validate(overlay.lists["trace_sources"][0]), overlay.env, transport)
    if kind.group == "ai": return models(kind.id, values, secrets, transport)
    account = aws_watch.AwsAccount.model_validate(overlay.lists["aws_accounts"][0]) if kind.id == "aws_watch" else aws_watch.AwsAccount(
        id=name, account_id=values["account_id"], regions=[values["region"]], role_arn=values["role_arn"], access_key_env="K", secret_key_env="S", external_id_env="E" if "external_id" in secrets else None)
    env = overlay.env if kind.id == "aws_watch" else {"K": secrets["access_key_id"], "S": secrets["secret_access_key"], "E": secrets.get("external_id", "")}
    try: aws_watch.Reader(account, env=env, connect=connect).open(); return "available"
    except aws_watch.AwsError as error: return error.code


UNANSWERED = ("connection_unreachable", "prometheus_unavailable", "trace_unreachable", "connection_not_delivered")


def destination(values) -> tuple[str, int] | None:
    """Host and port of an address the administrator typed. Hosted services have none here: theirs is fixed or secret."""
    if values.get("smtp_host"): return values["smtp_host"], int(values.get("smtp_port") or 465)
    try: url = urlsplit(values.get("url") or values.get("base_url") or ""); port = url.port
    except ValueError: return None
    return (url.hostname, port or (443 if url.scheme == "https" else 80)) if url.hostname else None


def why(documents, code, values, explain=reach.explain) -> dict:
    """The result of a failed test, with what can be found out about the address."""
    place = destination(values) if code in UNANSWERED else None
    found = explain(*place, documents) if place else None
    return {"code": found[0], "facts": found[1]} if found else {"code": code}


def test(documents, key, explain=reach.explain, **fakes) -> dict:
    document = documents.get(KIND, key)
    if document is None or document["kind"] not in KINDS: raise ConnectionProblem("connection_not_found", 404)
    try: code = probe(KINDS[document["kind"]], document["name"], document["values"], opened(key, document), **fakes)
    except BoxError as error: code = error.code
    result = {"at": datetime.now(timezone.utc).isoformat(), **why(documents, code, document["values"], explain)}

    def note(current):
        if current is None: raise ConnectionProblem("connection_not_found", 404)  # removed while the test was running
        return {**current, "test": result}
    documents.update(KIND, key, note)
    return result
