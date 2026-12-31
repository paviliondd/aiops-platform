"""Connections from the interface: they reach the parts that use them, and what was entered as a secret never comes back out."""
import json
import os
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import aws_watch, connections, deps, infra, logsources, main, prom, provisioner, traces
from app.config import settings
from app.connections import KINDS, ConnectionProblem, live, probe
from app.deps import get_audit_service
from app.llm import parse_providers
from app.notifications import get_notifier
from app.routes_clusters import get_registry
from app.runtime_env import ENV
from app.secretbox import Box, BoxError

from .fakes import auth, documents, registry_for  # noqa: F401
from .test_clusters import config

HOOK = "https://hooks.slack.com/services/T0AAAA/B0BBBB/abcdefghijklmnop1234"
LOKI = {"kind": "loki", "name": "main", "values": {"url": "http://loki.monitoring.svc:3100", "token": "loki-token-1"}}
ROLE = "arn:aws:iam::111122223333:role/aiops-reader"
AWS = {"account_id": "111122223333", "regions": "ap-southeast-1, us-east-1", "role_arn": ROLE, "access_key_id": "AKIAABCDEFGHIJKLMNOP", "secret_access_key": "x" * 40, "external_id": "aiops-12345678"}
EXAMPLES = {
    "slack": {"webhook_url": HOOK}, "telegram": {"bot_token": "123:abc", "chat_id": "-100"}, "teams": {"webhook_url": "https://abc.1.environment.api.powerplatform.com/powerautomate/automations/direct/workflows/abc/triggers/manual/paths/invoke?api-version=1&sig=abc"},
    "discord": {"webhook_url": "https://discord.com/api/webhooks/12345/abcdefghijklmnopqrstuv"}, "lark": {"webhook_url": "https://open.larksuite.com/open-apis/bot/v2/hook/abcd-1234-efgh"},
    "email": {"smtp_host": "smtp.example.com", "sender": "a@example.com", "recipient": "b@example.com", "username": "a", "password": "p4ss-word"}, "viber": {"auth_token": "viber-token", "receiver_id": "r"},
    "webhook": {"webhook_url": "https://example.com/hook", "signing_key": "k" * 20}, "pagerduty": {"routing_key": "a" * 32}, "incidentio": {"alert_url": "https://api.incident.io/v2/alert_events/http/ABCDEFGHIJ", "token": "incident-token-9"},
    "servicenow": {"instance_url": "https://company.service-now.com", "username": "u", "password": "pw-snow"}, "twilio": {"account_sid": "AC" + "0" * 32, "auth_token": "twilio-tok", "from_number": "+15551234567"},
    "prometheus": {"cluster_id": "local", "url": "https://prom.example.com/api/prom", "username": "42", "token": "prom-token"}, "loki": LOKI["values"], "elasticsearch": {"url": "https://es.example.com", "token": "es-token"},
    "graylog": {"url": "https://gl.example.com", "token": "gl-token"}, "splunk": {"url": "https://sp.example.com", "token": "sp-token"}, "tempo": {"url": "https://tempo.example.com", "token": "tp-token"}, "jaeger": {"url": "https://jaeger.example.com"},
    "anthropic": {"model": "claude-x", "api_key": "sk-ant-12345678"}, "openai": {"model": "gpt-x", "api_key": "sk-12345678", "effort": "low"}, "groq": {"model": "llama", "api_key": "gsk-12345678"}, "openai_compatible": {"model": "qwen", "base_url": "http://10.0.0.5:11434/v1"},
    "aws_watch": AWS, "aws_deploy": {**{k: v for k, v in AWS.items() if k != "regions"}, "region": "ap-southeast-1", "role_arn": "arn:aws:iam::111122223333:role/aiops-deployer"},
    "alertmanager": {"secret": "s" * 20}, "intake": {"secret": "i" * 20}, "sentry": {"secret": "e" * 20},
}


@pytest.fixture
def api(documents, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "local_auth_secret", "s" * 40)
    cfg = config(tmp_path)
    monkeypatch.setattr(settings, "k8s_clusters", json.dumps([json.loads(cfg.model_dump_json())]))
    main.app.dependency_overrides[deps.get_documents] = lambda: documents
    main.app.dependency_overrides[get_registry] = lambda: registry_for(cfg)
    monkeypatch.setattr(deps, "_documents", lambda: documents)
    get_notifier.cache_clear()
    yield TestClient(main.app)
    get_notifier.cache_clear()


def post(client, path="", body=None, role="admin"): return client.post("/api/connections" + path, headers=auth(role), json=body or {})


def test_there_is_an_example_of_every_kind(): assert set(EXAMPLES) == set(KINDS)


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_kind_can_be_added_and_never_shows_its_secrets(api, documents, kind):  # noqa: F811
    saved = post(api, body={"kind": kind, "name": "main", "values": EXAMPLES[kind]})
    assert saved.status_code == 201, saved.text
    secret_names = {f.name for f in KINDS[kind].fields if f.secret} & set(EXAMPLES[kind])
    shown = saved.text + api.get("/api/connections", headers=auth("admin")).text + json.dumps(documents.list(connections.KIND)) + "".join(e.details for e in main.app.dependency_overrides[get_audit_service]().store.iter_all())
    for name in secret_names: assert EXAMPLES[kind][name] not in shown
    assert saved.json()["secrets"] == sorted(secret_names) and not live.unreadable


def test_a_saved_connection_reaches_the_part_that_uses_it(api):
    for kind in ("slack", "loki", "tempo", "anthropic", "aws_watch", "prometheus"): assert post(api, body={"kind": kind, "name": "main", "values": EXAMPLES[kind]}).status_code == 201
    notifier = get_notifier()
    assert notifier.enabled and notifier.outbox_enabled and notifier.webhook_url("slack") == HOOK
    source = logsources.load_sources(settings.log_sources)[0]
    assert source.id == "main" and logsources._auth(source, ENV) == {"Authorization": "Bearer loki-token-1"}
    assert traces.load_sources(settings.trace_sources)[0].type == "tempo" and parse_providers(settings.llm_providers)[0].model == "claude-x"
    account = aws_watch.load_accounts(settings.aws_accounts)[0]
    assert ENV[account.access_key_env] == AWS["access_key_id"] and ENV[account.external_id_env] == AWS["external_id"] and account.regions == ["ap-southeast-1", "us-east-1"]
    cluster = get_registry().clusters["local"]
    assert cluster.prometheus_url == "https://prom.example.com/api/prom" and prom.headers(cluster)["Authorization"].startswith("Basic ")
    # A program started by this service inherits os.environ. Nothing that was entered may be there.
    assert not {v for v in os.environ.values()} & {HOOK, "loki-token-1", AWS["secret_access_key"], "sk-ant-12345678"}


def test_switching_off_and_deleting_take_the_connection_away_and_leave_the_installed_ones(api, monkeypatch):
    monkeypatch.setattr(settings, "log_sources", json.dumps([{"id": "old", "type": "loki", "url": "https://old.example.com"}]))
    assert post(api, body=LOKI).status_code == 201
    assert {s.id for s in logsources.load_sources(settings.log_sources)} == {"old", "main"}
    assert post(api, body={**LOKI, "name": "old"}).json()["detail"]["code"] == "connection_name_taken"
    assert post(api, "/loki:main/switch", {"enabled": False}).json()["enabled"] is False
    assert {s.id for s in logsources.load_sources(settings.log_sources)} == {"old"} and "loki-token-1" not in ENV.values()
    assert post(api, "/loki:main/delete").status_code == 200 and post(api, "/loki:main/delete").status_code == 404
    assert [d["name"] for d in api.get("/api/connections", headers=auth("admin")).json()["declared"] if d["group"] == "logs"] == ["old"]


def test_only_a_change_of_channels_changes_the_revision_of_waiting_messages(api):
    before = settings.notification_config_revision
    post(api, body=LOKI); assert settings.notification_config_revision == before
    post(api, body={"kind": "slack", "values": {"webhook_url": HOOK}}); assert settings.notification_config_revision != before


def test_a_secret_stays_when_left_out_but_not_when_the_address_moves(api, documents):  # noqa: F811
    post(api, body=LOKI)
    kept = post(api, body={**LOKI, "values": {"url": LOKI["values"]["url"], "query": '{app="x"}'}})
    assert kept.status_code == 201 and connections.credentials(documents, "loki:main", "loki")[1] == {"token": "loki-token-1"}
    moved = post(api, body={**LOKI, "values": {"url": "https://attacker.example.com"}})
    assert moved.status_code == 422 and moved.json()["detail"] == {"code": "connection_secret_again", "field": "token"}


@pytest.mark.parametrize("kind,change,code,field", [
    ("loki", {"url": "http://169.254.169.254/latest"}, "connection_address_refused", "url"), ("loki", {"url": "https://localhost:3100"}, "connection_address_refused", "url"),
    ("openai_compatible", {"base_url": "http://127.0.0.1:8000"}, "connection_address_refused", "base_url"), ("loki", {"url": "http://loki.example.com"}, "connection_refused", "url"),
    ("slack", {"webhook_url": "https://evil.example.com/x"}, "connection_field_invalid", "webhook_url"), ("slack", {"webhook_url": ""}, "connection_field_required", "webhook_url"),
    ("prometheus", {"cluster_id": "other"}, "connection_field_invalid", "cluster_id"), ("loki", {"shell": "x"}, "connection_field_unknown", "shell"), ("loki", {"token": "", "username": "u"}, "connection_field_required", "token"),
    ("aws_watch", {"role_arn": "arn:aws:iam::111122223333:user/aiops"}, "connection_role_is_user", "role_arn"), ("aws_deploy", {"role_arn": "arn:aws:iam::111122223333:root"}, "connection_role_is_user", "role_arn"),
    ("aws_watch", {"role_arn": "aiops-reader"}, "connection_field_invalid", "role_arn"), ("aws_watch", {"role_arn": "arn:aws:iam::999999999999:role/x"}, "connection_refused", None)])
def test_wrong_values_are_refused_with_the_field(api, documents, kind, change, code, field):  # noqa: F811
    answer = post(api, body={"kind": kind, "name": "main", "values": {**EXAMPLES[kind], **change}})
    assert answer.status_code == 422 and answer.json()["detail"]["code"] == code and answer.json()["detail"].get("field") == field
    assert not documents.list(connections.KIND)


def test_the_form_of_the_web_console_knows_the_same_aws_settings():
    text = (Path(__file__).resolve().parents[2] / "web/tests/connections.test.cjs").read_text(encoding="utf-8")
    for kind in ("aws_watch", "aws_deploy"):
        listed = json.loads(re.search(rf'"{kind}": (\[[^\]]*\])', text)[1])
        assert listed == [f.name for f in connections.KINDS[kind].fields]


@pytest.mark.parametrize("role", ["viewer", "operator", "approver"])
def test_only_administrators_may_look_or_change(api, role):
    assert api.get("/api/connections", headers=auth(role)).status_code == 403 and post(api, body=LOKI, role=role).status_code == 403
    post(api, body=LOKI)
    for path in ("/loki:main/test", "/loki:main/delete"): assert post(api, path, role=role).status_code == 403
    assert post(api, "/loki:main/switch", {"enabled": False}, role=role).status_code == 403


def test_another_process_sees_the_change_and_a_lost_key_stops_only_that_connection(api, documents, monkeypatch):  # noqa: F811
    post(api, body=LOKI); post(api, body={"kind": "slack", "values": {"webhook_url": HOOK}})
    live.reset(); assert "main" not in settings.log_sources
    other = connections.Live()
    assert other.refresh(documents) and "main" in settings.log_sources and not other.refresh(documents)
    other.reset(); monkeypatch.setattr(settings, "local_auth_secret", "n" * 40)
    other.refresh(documents); assert other.unreadable == {"loki:main", "slack"} and json.loads(settings.log_sources) == []
    other.reset()


def test_the_box_is_bound_to_its_record_and_needs_a_real_key():
    sealed = Box("a" * 32).seal({"token": "abc"}, "connection/a")
    assert Box("a" * 32).open(sealed, "connection/a") == {"token": "abc"} and "abc" not in sealed
    for key, owner, text in (("a" * 32, "connection/b", sealed), ("b" * 32, "connection/a", sealed), ("a" * 32, "connection/a", sealed[:-6] + "AAAAAA"), ("a" * 32, "connection/a", "v1.x")):
        with pytest.raises(BoxError, match="connection_unreadable"): Box(key).open(text, owner)
    with pytest.raises(BoxError, match="connections_key_missing"): Box("short")


def test_without_a_key_nothing_is_stored(api, documents, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "local_auth_secret", "")
    assert post(api, body=LOKI).json()["detail"]["code"] == "connections_key_missing" and not documents.list(connections.KIND)


def answers(status, body=None): return httpx.MockTransport(lambda request: httpx.Response(status, json=body or {}))


@pytest.mark.parametrize("kind,status,body,code", [
    ("prometheus", 200, {"data": {"resultType": "vector", "result": [{"metric": {}, "value": [0, "1"]}]}}, "available"), ("prometheus", 401, None, "prometheus_denied"), ("prometheus", 500, None, "prometheus_unavailable"),
    ("loki", 200, {"data": {"result": []}}, "available"), ("loki", 403, None, "connection_denied"), ("loki", 200, {}, "connection_bad_answer"), ("jaeger", 200, {"data": []}, "available"),
    ("openai", 200, {}, "available"), ("openai", 401, None, "provider_key_rejected"), ("groq", 200, {"data": [{"id": "other"}]}, "provider_model_missing"), ("openai_compatible", 200, {"data": [{"id": "qwen"}]}, "available")])
def test_the_test_button_tells_what_is_wrong(kind, status, body, code):
    public = {k: v for k, v in EXAMPLES[kind].items() if not next(f for f in KINDS[kind].fields if f.name == k).secret}
    assert probe(KINDS[kind], "main", public, {k: v for k, v in EXAMPLES[kind].items() if k not in public}, transport=answers(status, body)) == code


def test_a_test_of_aws_uses_only_the_key_of_that_connection():
    from .test_aws_watch import Cloud, denied
    seen = []
    def connect(service, region, credentials): seen.append((service, region, credentials)); return Cloud()(service, region, credentials)
    public, secret = {k: AWS[k] for k in ("account_id", "regions", "role_arn")}, {k: AWS[k] for k in ("access_key_id", "secret_access_key", "external_id")}
    assert probe(KINDS["aws_watch"], "main", public, secret, connect=connect) == "available"
    assert seen == [("sts", "ap-southeast-1", {"AccessKeyId": AWS["access_key_id"], "SecretAccessKey": AWS["secret_access_key"], "SessionToken": None})]
    for code, said in (("AccessDenied", "aws_role_refused"), ("InvalidClientTokenId", "aws_key_refused"), ("SignatureDoesNotMatch", "aws_key_refused"), ("Throttling", "aws_throttled"), ("Other", "aws_request_failed")):
        assert probe(KINDS["aws_watch"], "main", public, secret, connect=Cloud(assume_role=denied(code))) == said
        with pytest.raises(infra.InfraError, match=said): provisioner.session({**public, "region": "ap-southeast-1"}, secret, connect=Cloud(assume_role=denied(code)))


def test_a_removed_connection_is_not_brought_back_by_a_test(documents, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "local_auth_secret", "s" * 40)
    connections.save(documents, "jaeger", "main", EXAMPLES["jaeger"], True, "admin")
    monkeypatch.setattr(connections, "probe", lambda *a, **k: documents.delete(connections.KIND, "jaeger:main") and "available")
    with pytest.raises(ConnectionProblem): connections.test(documents, "jaeger:main")
    assert documents.get(connections.KIND, "jaeger:main") is None
