import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import intake, logsources
from app.clusters import EXTERNAL
from app.logsources import LogSource, fetch, load_sources, scan

from .fakes import NOW, api, auth, cluster, service, used
from .test_clusters import incident_store
from .test_logscan import log_store

TOKEN = "t" * 24
BEARER = {"Authorization": "Bearer " + TOKEN}
ADMIN = {EXTERNAL: {"grafana", "sentry", "cloudwatch", "fluentbit", "webhook"}}


@pytest.fixture
def client(cluster, incident_store, monkeypatch):
    monkeypatch.setenv("ALERT_INTAKE_TOKEN", TOKEN)
    return api(cluster.cfg, incident_store)


def post(client, source, body, headers=BEARER): return client.post(f"/api/integrations/webhook/{source}", content=body if isinstance(body, (str, bytes)) else json.dumps(body), headers=headers)


GENERIC = {"title": "Backup failed", "service": "nightly-backup", "severity": "critical", "message": "exit 1 password=hunter2-secret"}


def test_credentials(client, monkeypatch):
    refused = post(client, "webhook", GENERIC, {})
    assert refused.status_code == 401 and refused.headers["www-authenticate"].startswith("Basic")
    assert post(client, "webhook", GENERIC, {"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post(f"/api/integrations/webhook/webhook?token={TOKEN}", json=GENERIC).status_code == 401  # never in the address
    basic = {"Authorization": "Basic " + base64.b64encode(("sns:" + TOKEN).encode()).decode()}
    assert post(client, "webhook", GENERIC, basic).status_code == 200 and post(client, "webhook", GENERIC, {"X-AIOps-Token": TOKEN}).status_code == 200
    assert post(client, "unknown", GENERIC).status_code == 404
    monkeypatch.setenv("ALERT_INTAKE_TOKEN", "short"); assert post(client, "webhook", GENERIC, {"Authorization": "Bearer short"}).status_code == 503


def test_external_alert_is_grouped_scrubbed_and_closed(client, incident_store):
    first = post(client, "webhook", GENERIC).json(); again = post(client, "webhook", GENERIC).json()
    assert len(first["created"]) == 1 and again["deduplicated"] == first["created"]
    row = incident_store.get(first["created"][0])
    assert (row["cluster_id"], row["namespace"], row["workload"], row["severity"]) == (EXTERNAL, "webhook", {"kind": "Service", "name": "nightly-backup"}, "critical")
    assert "hunter2" not in json.dumps(row)
    assert row["diagnosis"]["findings"][0]["title"] == {"vi": "Backup failed", "en": "Backup failed"}  # the sender's own words
    assert post(client, "webhook", {**GENERIC, "status": "resolved"}).json()["resolved"] == first["created"]
    assert incident_store.get(row["id"])["observation"]["state"] == "not_observed"


def test_alert_that_names_a_watched_workload_joins_it(client, incident_store):
    made = post(client, "webhook", {**GENERIC, "namespace": "shop", "deployment": "web"}).json()["created"]
    row = incident_store.get(made[0])
    assert (row["cluster_id"], row["namespace"], row["workload"]) == ("local", "shop", {"kind": "Deployment", "name": "web"})
    made = post(client, "webhook", {**GENERIC, "namespace": "shop", "statefulset": "db"}).json()["created"]
    assert incident_store.get(made[0])["workload"] == {"kind": "StatefulSet", "name": "db"}
    outside = post(client, "webhook", {**GENERIC, "namespace": "kube-system", "deployment": "web"}).json()["created"]
    assert incident_store.get(outside[0])["cluster_id"] == EXTERNAL


def test_external_incidents_are_visible_only_to_people_who_see_everything(client, incident_store):
    key = post(client, "webhook", GENERIC).json()["created"][0]
    assert client.get(f"/api/incidents/{key}", headers=auth()).status_code == 200
    assert client.get(f"/api/incidents/{key}", headers=auth(name="outsider")).status_code == 404
    assert client.get("/api/incidents", headers=auth(name="outsider")).json()["total"] == 0
    assert client.get("/api/incidents?cluster_id=external", headers=auth()).json()["total"] == 1
    assert client.post(f"/api/incidents/{key}/lifecycle", json={"action": "resolve", "text": "done"}, headers=auth("operator")).status_code == 200
    assert client.get("/api/services", headers=auth()).status_code == 200


def test_silent_external_incident_closes_after_its_hold(client, incident_store):
    key = post(client, "webhook", GENERIC).json()["created"][0]; svc = service(incident_store); now = datetime.now(timezone.utc)
    svc.tick(now + timedelta(hours=1), auto_resolve_minutes=10); assert incident_store.get(key)["status"] == "open"
    svc.tick(now + timedelta(hours=6), auto_resolve_minutes=10); svc.tick(now + timedelta(hours=7), auto_resolve_minutes=10)
    assert incident_store.get(key)["status"] == "resolved"


def close(client, key): assert client.post(f"/api/incidents/{key}/lifecycle", json={"action": "resolve", "text": "done"}, headers=auth("operator")).status_code == 200


def test_another_alert_after_the_end_opens_an_incident_of_its_own(client, incident_store):
    old = post(client, "webhook", GENERIC).json()["created"][0]; close(client, old)
    assert post(client, "webhook", GENERIC).json() == {"created": [], "deduplicated": [old], "resolved": [], "ignored": 0}  # the same alert, still firing
    assert incident_store.get(old)["status"] == "resolved"
    new = post(client, "webhook", {**GENERIC, "title": "Disk full"}).json()["created"][0]
    row, done = incident_store.get(new), incident_store.get(old)
    assert new != old and row["previous_incident"] == old and row["status"] == "open" and row["evidence"]["alert"]["name"] == "Disk full" and [e["kind"] for e in row["timeline"]] == ["detected"]
    assert done["status"] == "resolved" and done["superseded_by"] == new and done["evidence"]["alert"]["name"] == "Backup failed" and done["fingerprint"] != row["fingerprint"]
    # The end of the old alert says nothing about the new one, and the finished incident cannot take the workload back.
    assert post(client, "webhook", {**GENERIC, "status": "resolved"}).json()["resolved"] == []
    assert incident_store.get(new)["observation"]["state"] == "observed"
    answer = client.post(f"/api/incidents/{old}/lifecycle", json={"action": "reopen"}, headers=auth("operator"))
    assert answer.status_code == 409 and answer.json()["detail"]["code"] == "incident_superseded"
    assert client.get("/api/incidents", headers=auth()).json()["total"] == 2


def test_the_same_alert_firing_again_reopens_its_incident(client, incident_store):
    key = post(client, "webhook", GENERIC).json()["created"][0]; close(client, key)
    post(client, "webhook", {**GENERIC, "status": "resolved"})
    assert post(client, "webhook", GENERIC).json()["deduplicated"] == [key]
    row = incident_store.get(key)
    assert row["status"] == "open" and row["reopened_count"] == 1 and row["previous_incident"] is None


def test_an_incident_lasts_until_its_last_alert_is_over(client, incident_store):
    key = post(client, "webhook", GENERIC).json()["created"][0]
    second = {**GENERIC, "title": "Disk full"}
    assert post(client, "webhook", second).json()["deduplicated"] == [key] and post(client, "webhook", second).json()["deduplicated"] == [key]
    row = incident_store.get(key)
    assert [a["name"] for a in row["alerts"]] == ["Backup failed", "Disk full"] and [e.get("name") for e in row["timeline"]] == [None, "Disk full"]
    assert post(client, "webhook", {**GENERIC, "status": "resolved"}).json()["resolved"] == [] and incident_store.get(key)["observation"]["state"] == "observed"
    # Another severity and fewer details at the end still name the same alert.
    assert post(client, "webhook", {"title": "Disk full", "service": "nightly-backup", "severity": "ok", "status": "resolved"}).json()["resolved"] == [key]
    assert incident_store.get(key)["observation"]["state"] == "not_observed" and incident_store.get(key)["held_until"] is None


def test_incidents_of_older_versions_know_the_alert_they_came_from(client, incident_store):
    key = post(client, "webhook", GENERIC).json()["created"][0]
    incident_store.mutate(key, lambda d: {k: v for k, v in d.items() if k not in ("alerts", "previous_incident", "superseded_by")})
    close(client, key)
    new = post(client, "webhook", {**GENERIC, "title": "Disk full"}).json()["created"]
    assert new and incident_store.get(new[0])["previous_incident"] == key


def test_grafana(client, incident_store):
    body = {"receiver": "x", "status": "firing", "orgId": 1, "alerts": [{"status": "firing", "labels": {"alertname": "HighLatency", "service": "checkout", "severity": "high"}, "annotations": {"summary": "p99 3s"}, "fingerprint": "f"}]}
    row = incident_store.get(post(client, "grafana", body).json()["created"][0])
    assert row["workload"]["name"] == "checkout" and row["severity"] == "critical" and row["evidence"]["alert"]["summary"] == "p99 3s"


def test_sentry_signature(client, incident_store, monkeypatch):
    secret = "s" * 32; monkeypatch.setenv("SENTRY_WEBHOOK_SECRET", secret)
    body = json.dumps({"action": "created", "data": {"issue": {"title": "TypeError: x is undefined", "culprit": "cart.js", "level": "fatal", "project": {"slug": "storefront"}}}})
    good = {"Sentry-Hook-Signature": hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()}
    made = post(client, "sentry", body, good).json()["created"]
    assert incident_store.get(made[0])["workload"]["name"] == "storefront" and incident_store.get(made[0])["severity"] == "critical"
    assert post(client, "sentry", body + " ", good).status_code == 401
    assert post(client, "webhook", GENERIC, good).status_code == 401  # a Sentry signature is no key for other sources
    assert post(client, "sentry", json.dumps({"action": "created", "installation": {}})).json()["created"] == []


def test_cloudwatch_through_sns(client, incident_store, monkeypatch):
    alarm = {"AlarmName": "prod-critical-5xx", "NewStateValue": "ALARM", "NewStateReason": "Threshold crossed", "Trigger": {"MetricName": "HTTPCode_ELB_5XX_Count", "Dimensions": [{"name": "LoadBalancer", "value": "app/web"}]}}
    envelope = lambda message: {"Type": "Notification", "Message": json.dumps(message)}
    made = post(client, "cloudwatch", envelope(alarm)).json()["created"]
    row = incident_store.get(made[0]); assert row["workload"]["name"] == "prod-critical-5xx" and row["severity"] == "critical"
    assert post(client, "cloudwatch", envelope({**alarm, "NewStateValue": "OK"})).json()["resolved"] == made
    assert post(client, "cloudwatch", {"Type": "Notification", "Message": "plain text"}).json()["created"] == []


def test_sns_subscription_calls_only_aws():
    calls = []; audit = service(None).audit
    get = lambda url, **kw: calls.append(url) or httpx.Response(200)
    good = "https://sns.ap-southeast-1.amazonaws.com/?Action=ConfirmSubscription&TopicArn=arn:aws:sns:ap-southeast-1:1:t&Token=abc"
    assert intake.sns_message({"Type": "SubscriptionConfirmation", "SubscribeURL": good}, audit, get) is None and calls == [good]
    for bad in ("https://evil.example/?x=1", "https://sns.a.amazonaws.com.evil.example/?x=1", "http://sns.us-east-1.amazonaws.com/?x=1", "https://sns.us-east-1.amazonaws.com@evil.example/?x=1", ""):
        with pytest.raises(intake.HTTPException): intake.sns_message({"Type": "SubscriptionConfirmation", "SubscribeURL": bad}, audit, get)
    assert len(calls) == 1


def test_fluentbit_lines_become_error_patterns(client):
    lines = [{"log": f"ERROR order {i} failed token=abcdef1234567890abcdef", "kubernetes": {"labels": {"app": "orders"}, "container_name": "app", "pod_name": "orders-1"}} for i in range(3)] + [{"log": "INFO fine"}]
    assert post(client, "fluentbit", lines).json() == {"lines": 4, "errors": 3, "new_patterns": 1}
    assert post(client, "fluentbit", "\n".join(json.dumps(l) for l in lines)).json()["new_patterns"] == 0
    row, = used("get_log_store").search(ADMIN)[0]
    assert row["total"] == 6 and row["workload"] == "Service/orders" and "abcdef1234567890" not in row["sample"]


@pytest.mark.parametrize("source,body", [("webhook", "not json"), ("webhook", {}), ("webhook", {"title": ""}), ("webhook", [1]), ("grafana", {"alerts": []}), ("grafana", []), ("cloudwatch", [1]), ("sentry", {"data": 3}), ("webhook", b"\xff\xfe")])
def test_bad_payloads_are_refused_not_crashing(client, source, body): assert post(client, source, body).status_code in (200, 422)


def test_payload_size_and_count_are_bounded(client):
    assert post(client, "webhook", " " * (intake.MAX_BODY + 1)).status_code == 413
    assert len(post(client, "webhook", [{"title": f"a{i}", "service": f"s{i}"} for i in range(150)]).json()["created"]) == 100


# --- log systems ---

def source(kind, **extra):
    base = {"id": "prod-logs", "type": kind, "url": "https://logs.example.com", "token_env": "LOG_TOKEN"}
    return LogSource(**{**base, **({"url": "", "token_env": None, "log_group": "/aws/lambda/pay", "region": "eu-west-1"} if kind == "cloudwatch" else {}), **extra})


AT = NOW - timedelta(minutes=2)
STAMP = AT.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
ANSWERS = {
    "loki": ("/loki/api/v1/query_range", {"data": {"result": [{"stream": {"app": "pay"}, "values": [[str(int(AT.timestamp() * 1e9)), "ERROR card refused"], [str(int(AT.timestamp() * 1e9) + 5), "INFO ok"]]}]}}),
    "elasticsearch": ("/*/_search", {"hits": {"hits": [{"_source": {"@timestamp": STAMP, "message": "ERROR card refused", "service": {"name": "pay"}}}]}}),
    "graylog": ("/api/search/universal/absolute", {"messages": [{"message": {"timestamp": STAMP, "message": "ERROR card refused", "source": "pay"}}]}),
    "splunk": ("/services/search/v2/jobs/export", None),
}


@pytest.mark.parametrize("kind", ANSWERS)
def test_each_system_is_read_and_grouped(log_store, kind):
    path, answer = ANSWERS[kind]; seen = []
    def handle(request):
        seen.append(request)
        if answer is None: return httpx.Response(200, text=json.dumps({"result": {"_time": STAMP, "_raw": "ERROR card refused", "source": "pay"}}) + "\n")
        return httpx.Response(200, json=answer)
    result = scan(source(kind), log_store, NOW, {"LOG_TOKEN": "secret-token"}, httpx.MockTransport(handle))
    assert result["errors"] == 1 and seen[0].url.path == path and seen[0].headers["authorization"]
    row, = log_store.search({EXTERNAL: {"prod-logs"}})[0]
    assert (row["workload"], row["namespace"], row["last_seen"]) == ("Service/pay", "prod-logs", AT)
    assert log_store.cursor("source/prod-logs") == NOW - timedelta(seconds=30)


def test_cloudwatch_uses_the_pod_identity(log_store):
    class Client:
        def filter_log_events(self, **kw): self.kw = kw; return {"events": [{"timestamp": int(AT.timestamp() * 1000), "message": "ERROR timeout"}]}
    aws = Client()
    assert scan(source("cloudwatch"), log_store, NOW, {}, None, aws)["errors"] == 1
    assert aws.kw["logGroupName"] == "/aws/lambda/pay" and log_store.search({EXTERNAL: {"prod-logs"}})[0][0]["workload"] == "Service/pay"


def test_failure_keeps_the_cursor_and_a_full_page_continues(log_store, monkeypatch):
    with pytest.raises(httpx.HTTPStatusError): scan(source("graylog"), log_store, NOW, {"LOG_TOKEN": "x"}, httpx.MockTransport(lambda r: httpx.Response(503)))
    assert log_store.cursor("source/prod-logs") is None
    monkeypatch.setattr(logsources, "LIMIT", 1)
    scan(source("graylog"), log_store, NOW, {"LOG_TOKEN": "x"}, httpx.MockTransport(lambda r: httpx.Response(200, json=ANSWERS["graylog"][1])))
    assert log_store.cursor("source/prod-logs") == AT


def test_missing_credential_stops_before_the_network():
    with pytest.raises(ValueError): fetch(source("loki"), AT, NOW, {}, httpx.MockTransport(lambda r: pytest.fail("called")))


@pytest.mark.parametrize("bad", [{"url": "http://logs.example.com"}, {"url": "https://user:pw@logs.example.com"}, {"url": "https://logs.example.com/?x=1"}, {"id": "grafana"}, {"index": "a/b"}, {"token_env": "lower"}, {"token": "inline"}])
def test_unsafe_sources(bad):
    with pytest.raises(ValueError): source("elasticsearch", **bad)


def test_source_list():
    ok = {"id": "a", "type": "loki", "url": "http://loki.monitoring.svc:3100"}
    assert load_sources(json.dumps([ok]))[0].id == "a"
    with pytest.raises(ValueError): load_sources(json.dumps([ok, ok]))
