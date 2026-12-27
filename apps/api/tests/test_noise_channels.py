import json
from datetime import datetime, timedelta, timezone

import pytest

from app import digest
from app.notifications import message, render
from app.outbox import drain

from .fakes import NOW, api, auth, cluster, documents, notifier, problem, service, used
from .test_clusters import incident_store
from .test_notifications import ROW


def later(minutes=0): return datetime.now(timezone.utc) + timedelta(minutes=minutes)


def repeat(svc, store, times, severity="warning", name="web"):
    """Each occurrence is resolved first, so every one is a new message."""
    from app.lifecycle import resolve
    for _ in range(times):
        row, _ = svc.save(problem(name, severity), "test")
        store.mutate(row["id"], lambda d: resolve(d, "collector", "auto", later()))


def test_repeated_warnings_are_held_only_when_enabled_and_critical_never(incident_store, documents):
    n, sent = notifier(documents, outbox=False); svc = service(incident_store, n)
    repeat(svc, incident_store, 5); assert len(sent.calls) == 5
    documents.put("settings", "fatigue", {"enabled": True, "max_per_day": 5})
    repeat(svc, incident_store, 3); assert len(sent.calls) == 5
    repeat(svc, incident_store, 8, "critical", "api"); assert len(sent.calls) == 13
    row = {d["workload"]: d for _, d in documents.list("noise")}["Deployment/web"]
    assert (row["total"], row["held"]) == (8, 3)
    assert [(json.loads(e.details) if isinstance(e.details, str) else e.details)["reason"] for e in svc.audit.list(limit=100) if e.action == "notification.held"] == ["repeated"] * 3


def test_a_person_can_mark_an_alert_as_noise_or_always_send(incident_store, documents):
    n, sent = notifier(documents, outbox=False); svc = service(incident_store, n)
    repeat(svc, incident_store, 1); (key, _), = documents.list("noise")
    documents.update("noise", key, lambda d: {**d, "decision": "hold"}); repeat(svc, incident_store, 2); assert len(sent.calls) == 1
    documents.put("settings", "fatigue", {"enabled": True, "max_per_day": 1})
    documents.update("noise", key, lambda d: {**d, "decision": "send"}); repeat(svc, incident_store, 2); assert len(sent.calls) == 3


@pytest.mark.parametrize("scope,held", [({"namespace": "", "workload": ""}, True), ({"namespace": "shop", "workload": "web"}, True), ({"namespace": "shop", "workload": "api"}, False), ({"namespace": "other", "workload": ""}, False), ({"cluster_id": "prod"}, False)])
def test_silences_hold_messages_even_critical_ones_and_end_on_time(incident_store, documents, scope, held):
    n, sent = notifier(documents); svc = service(incident_store, n)
    silence = {"cluster_id": "local", "namespace": "shop", "workload": "", "from": later(-1).isoformat(), "until": later(5).isoformat(), **scope}
    documents.put("silence", "s", {**silence, "until": later(-0.5).isoformat()})
    svc.save(problem("early"), "test"); documents.put("silence", "s", silence); row, _ = svc.save(problem(), "test")
    drain(incident_store, n, svc.audit)
    assert len(sent.calls) == (1 if held else 2) and incident_store.get(row["id"])["status"] == "open"  # the incident itself is always kept


def test_recovery_is_announced_only_if_the_start_was(incident_store, documents):
    n, sent = notifier(documents, ("pagerduty",), {"PAGERDUTY_ROUTING_KEY": "k" * 32}, outbox=False); svc = service(incident_store, n)
    row, _ = svc.save(problem(severity="warning"), "test"); svc.announce(row, "resolved")
    assert [c[1]["event_action"] for c in sent.calls] == ["trigger", "resolve"] and sent.calls[0][1]["dedup_key"] == sent.calls[1][1]["dedup_key"]
    documents.update("noise", row["fingerprint"], lambda d: {**d, "last_held": True}); svc.announce(row, "resolved")
    assert len(sent.calls) == 2


CHANNELS = {
    "lark": ({"LARK_WEBHOOK_URL": "https://open.larksuite.com/open-apis/bot/v2/hook/abcdef-123456"}, {"LARK_WEBHOOK_URL": "https://evil.example/open-apis/bot/v2/hook/abcdef-123456"}),
    "discord": ({"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/123456/" + "a" * 30}, {"DISCORD_WEBHOOK_URL": "https://discord.com.evil.example/api/webhooks/123456/" + "a" * 30}),
    "viber": ({"VIBER_AUTH_TOKEN": "t", "VIBER_RECEIVER_ID": "r"}, {"VIBER_AUTH_TOKEN": ""}),
    "webhook": ({"ALERT_WEBHOOK_URL": "https://hooks.example.com/aiops"}, {"ALERT_WEBHOOK_URL": "http://hooks.example.com/aiops"}),
    "pagerduty": ({"PAGERDUTY_ROUTING_KEY": "k" * 32}, {"PAGERDUTY_ROUTING_KEY": "short"}),
    "incidentio": ({"INCIDENTIO_ALERT_URL": "https://api.incident.io/v2/alert_events/http/ABCDEFGHIJKL", "INCIDENTIO_ALERT_TOKEN": "t"}, {"INCIDENTIO_ALERT_URL": "https://evil.example/v2/alert_events/http/ABCDEFGHIJKL"}),
    "servicenow": ({"SERVICENOW_URL": "https://acme.service-now.com", "SERVICENOW_USERNAME": "u", "SERVICENOW_PASSWORD": "p"}, {"SERVICENOW_URL": "https://acme.service-now.com.evil.example"}),
}


@pytest.mark.parametrize("kind", CHANNELS)
def test_channel_sends_to_its_own_provider_only_and_leaks_no_evidence(documents, kind):
    good, bad = CHANNELS[kind]
    n, sent = notifier(documents, (kind,), good, outbox=False)
    assert n.send(ROW) == [{"channel": kind, "status": "sent"}] and n.status()["channels"][0]["configured"]
    assert "NEVER_SEND" not in str(sent.calls) and "OOMKilled" in str(sent.calls)
    n, sent = notifier(documents, (kind,), {**good, **bad}, outbox=False)
    assert n.send(ROW) == [{"channel": kind, "status": "failed"}] and sent.calls == []


def test_generic_webhook_is_signed(documents):
    import hashlib, hmac
    n, sent = notifier(documents, ("webhook",), {**CHANNELS["webhook"][0], "ALERT_WEBHOOK_SECRET": "s3"}, outbox=False); n.send(ROW)
    _, body, headers = sent.calls[0]
    assert headers["X-AIOps-Signature"] == "sha256=" + hmac.new(b"s3", body, hashlib.sha256).hexdigest() and json.loads(body)["incident"]["id"] == "incident"


def test_phone_text_cannot_be_injected(documents):
    env = {"TWILIO_ACCOUNT_SID": "AC" + "0" * 32, "TWILIO_AUTH_TOKEN": "t", "TWILIO_FROM_NUMBER": "+15005550006"}
    documents.put("contact", "an", {"phone": "+84912345678"}); n, sent = notifier(documents, ("twilio",), env)
    assert n.send({**ROW, "workload": "Deployment/<Dial>+1900</Dial>"}, only="page:phone:an") == [{"channel": "page:phone:an", "status": "sent"}]
    assert b"%3CDial" not in sent.calls[0][1] and n.shared() == []


def test_personal_page_without_contact_fails_quietly(documents):
    n, sent = notifier(documents)
    for kind in ("telegram", "email", "phone", "pigeon"): assert n.send(ROW, only=f"page:{kind}:nobody")[0]["status"] == "failed"
    assert sent.calls == []


def test_templates_only_fill_known_fields(documents):
    row = {**ROW, "workload": "Deployment/web"}
    assert render("{severity} {workload} {evidence} {__class__} {0}", row) == "critical Deployment/web {evidence} {__class__} {0}"
    documents.put("settings", "templates", {"telegram": "!! {workload}"}); n, sent = notifier(documents, outbox=False); n.send(row)
    assert sent.calls[0][1]["text"] == "!! Deployment/web" and message(row) != sent.calls[0][1]["text"]


def test_channel_api(cluster, incident_store):
    docs = used("get_documents"); n, sent = notifier(docs); client = api(cluster.cfg, incident_store, n)
    assert client.get("/api/channels", headers=auth("approver")).status_code == 403
    body = client.get("/api/channels", headers=auth("admin")).json(); items = {i["type"]: i for i in body["items"]}
    assert items["telegram"]["enabled"] and items["telegram"]["needs"] == [] and items["pagerduty"]["needs"] == ["PAGERDUTY_ROUTING_KEY"]
    assert "1:abc" not in json.dumps(body)
    save = lambda text: client.post("/api/channels/telegram/template", json={"text": text}, headers=auth("admin"))
    assert save("{password}").json()["detail"] == {"code": "unknown_template_field", "fields": ["password"]}
    assert save("Hi {workload}").status_code == 200
    assert client.post("/api/channels/telegram/test", headers=auth("admin")).json()["status"] == "sent" and sent.calls[0][1]["text"].startswith("Hi")
    assert client.post("/api/channels/slack/test", headers=auth("admin")).status_code == 404
    assert client.post("/api/channels/telegram/preview", json={"text": "{namespace}"}, headers=auth("admin")).json()["text"] == "shop"
    save(""); assert docs.get("settings", "templates") == {}


def test_noise_api(cluster, incident_store):
    docs = used("get_documents"); n, _ = notifier(docs); client = api(cluster.cfg, incident_store, n); svc = service(incident_store, n)
    repeat(svc, incident_store, 2)
    item, = client.get("/api/noise", headers=auth()).json()["items"]
    assert item["total"] == 2 and client.get("/api/noise", headers=auth(name="outsider")).json()["items"] == []
    decide = lambda role, name="tester": client.post(f"/api/noise/items/{item['id']}", json={"decision": "hold"}, headers=auth(role, name)).status_code
    assert (decide("viewer"), decide("operator", "outsider"), decide("operator")) == (403, 404, 200)
    body = {"cluster_id": "local", "namespace": "shop", "workload": "", "reason": "upgrade", "start": later().isoformat(), "end": later(60).isoformat()}
    post = lambda role, name="tester", **change: client.post("/api/silences", json={**body, **change}, headers=auth(role, name)).status_code
    assert (post("viewer"), post("operator", "outsider"), post("operator", namespace="other"), post("operator", namespace="")) == (403, 404, 404, 403)
    assert post("operator", end=later(60 * 24 * 40).isoformat()) == 422 and post("operator") == 200 and post("approver", namespace="") == 200
    listed = client.get("/api/noise", headers=auth()).json()["silences"]
    assert len(listed) == 2 and client.post(f"/api/silences/{listed[0]['id']}/end", headers=auth("operator")).status_code == 200
    assert client.post("/api/noise/settings", json={"enabled": True, "max_per_day": 2}, headers=auth("operator")).status_code == 403


def test_digest_text_and_schedule(incident_store, documents):
    n, sent = notifier(documents); svc = service(incident_store); svc.save(problem(at=NOW - timedelta(hours=2)), "t"); svc.save(problem("old", at=NOW - timedelta(days=3)), "t")
    text = digest.build(incident_store, documents, 1, "en", NOW)
    assert "New incidents: 1, critical: 1" in text and "Open: 2, not acknowledged: 2" in text and "shop/web" in text
    assert "New incidents: 0" in digest.build(incident_store, documents, 1, "en", NOW, {"other": {"x"}})
    run = lambda at: digest.run_scheduled(incident_store, documents, n, svc.audit, at)
    assert not run(NOW)  # off by default
    documents.put("settings", "report", {"enabled": True, "hour": 16, "timezone": "Asia/Ho_Chi_Minh", "days": 1, "language": "vi"})
    assert not run(NOW - timedelta(hours=1)) and run(NOW + timedelta(hours=1)) and not run(NOW + timedelta(hours=2)) and run(NOW + timedelta(days=1, hours=1))
    assert len(sent.calls) == 2 and "báo cáo" in sent.calls[0][1]["text"]
    documents.put("settings", "report", {"enabled": True, "hour": 9, "days": 7}); assert not run(NOW + timedelta(days=2))  # weekly reports go out on Monday


def test_report_api(cluster, incident_store):
    docs = used("get_documents"); n, sent = notifier(docs, ("telegram", "pagerduty"), {"PAGERDUTY_ROUTING_KEY": "k" * 32}); client = api(cluster.cfg, incident_store, n)
    service(incident_store).save(problem(at=later()), "t")
    assert "New incidents: 1" in client.get("/api/reports/preview?language=en", headers=auth()).json()["text"]
    assert "New incidents: 0" in client.get("/api/reports/preview?language=en", headers=auth(name="outsider")).json()["text"]
    assert client.post("/api/reports/send", json={}, headers=auth("operator")).status_code == 403
    assert client.post("/api/reports/send", json={}, headers=auth("admin")).json()["results"] == [{"channel": "telegram", "status": "sent"}] and len(sent.calls) == 1
    assert client.post("/api/reports/schedule", json={"enabled": True, "timezone": "No/Where"}, headers=auth("admin")).status_code == 422
