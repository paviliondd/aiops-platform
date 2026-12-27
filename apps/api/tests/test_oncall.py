from datetime import date, datetime, timedelta, timezone

import pytest

from app import oncall
from app.audit import AuditService, InMemoryAuditStore
from app.lifecycle import acknowledge, reopen, resolve
from app.oncall import Contact, Policy, Schedule, on_duty, shift_at, upcoming
from app.outbox import drain

from .fakes import api, auth, cluster, documents, notifier, problem, service, used
from .test_clusters import incident_store

UTC = timezone.utc
NOW = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
WEEK = dict(id="main", name="Main", timezone="Asia/Ho_Chi_Minh", members=["an", "binh", "chi"], shift_days=7, handover="09:00", start_date="2026-11-02")


def test_rotation_changes_exactly_at_the_local_handover():
    s = Schedule(**WEEK)
    change = datetime(2026, 11, 9, 2, 0, tzinfo=UTC)  # 09:00 in Vietnam
    assert shift_at(s, change - timedelta(seconds=1))["username"] == "an" and shift_at(s, change)["username"] == "binh"
    assert shift_at(s, change)["start"] == change and shift_at(s, change)["end"] == change + timedelta(days=7)
    assert [u["username"] for u in upcoming(s, change, 4)] == ["binh", "chi", "an", "binh"]


def test_before_the_start_date_and_single_member():
    assert shift_at(Schedule(**WEEK), datetime(2026, 10, 27, tzinfo=UTC))["username"] == "chi"
    assert shift_at(Schedule(**{**WEEK, "members": ["an"]}), NOW)["username"] == "an"


def test_handover_keeps_its_local_hour_across_daylight_saving():
    s = Schedule(**{**WEEK, "timezone": "Europe/Berlin", "shift_days": 1, "start_date": "2026-10-20"})
    before, after = shift_at(s, datetime(2026, 10, 24, 12, tzinfo=UTC)), shift_at(s, datetime(2026, 10, 25, 12, tzinfo=UTC))
    assert before["start"].hour == 7 and after["start"].hour == 8 and before["end"] == after["start"]


def test_override_replaces_the_person_only_for_its_period():
    s = Schedule(**{**WEEK, "overrides": [{"id": "0" * 8, "username": "dung", "start": NOW, "end": NOW + timedelta(hours=8)}]})
    duty = on_duty(s, NOW)
    assert duty["username"] == "dung" and duty["override"] and duty["replaces"] == shift_at(s, NOW)["username"]
    assert not on_duty(s, NOW + timedelta(hours=8))["override"]


@pytest.mark.parametrize("change", [{"timezone": "Mars/Base"}, {"members": []}, {"members": ["a b"]}, {"shift_days": 3}, {"handover": "25:00"}, {"id": "Bad Id"},
                                    {"overrides": [{"id": "0" * 8, "username": "x", "start": NOW, "end": NOW}]}])
def test_invalid_schedules(change):
    with pytest.raises(ValueError): Schedule(**{**WEEK, **change})


@pytest.mark.parametrize("bad", [{"phone": "0912345678"}, {"phone": "+84912345678;x"}, {"email": "a b@c.d"}, {"telegram_chat_id": "12a"}])
def test_invalid_contacts(bad):
    with pytest.raises(ValueError): Contact(**bad)


def setup(documents, steps=None, **policy):
    documents.put("schedule", "main", Schedule(**WEEK).model_dump(mode="json"))
    for name, chat in (("an", "11"), ("binh", "22"), ("chi", "33"), ("lead", "99")): documents.put("contact", name, {"telegram_chat_id": chat, "email": "", "phone": ""})
    steps = steps or [{"after_minutes": 0, "kind": "schedule", "target": "main"}, {"after_minutes": 10, "kind": "user", "target": "lead"}]
    documents.put("settings", "escalation", Policy(enabled=True, steps=steps, **policy).model_dump())


def incident(store, at=NOW, **extra): return service(store).save(problem(at=at, **extra), "test")[0]["id"]


def test_pages_the_person_on_duty_then_the_next_level_once_each(incident_store, documents):
    setup(documents); n, sent = notifier(documents); audit = AuditService(InMemoryAuditStore()); key = incident(incident_store)
    duty = on_duty(Schedule(**WEEK), NOW)["username"]
    assert oncall.run(incident_store, documents, n, audit, NOW) == 1
    assert oncall.run(incident_store, documents, n, audit, NOW + timedelta(minutes=5)) == 0
    drain(incident_store, n, audit)
    assert [c[1]["chat_id"] for c in sent.calls] == [{"an": "11", "binh": "22", "chi": "33"}[duty]] and "paging you" in sent.calls[0][1]["text"]
    assert incident_store.get(key)["assignee"] == duty
    assert oncall.run(incident_store, documents, n, audit, NOW + timedelta(minutes=10)) == 1
    drain(incident_store, n, audit)
    assert sent.calls[-1][1]["chat_id"] == "99" and len(sent.calls) == 2
    assert incident_store.get(key)["assignee"] == duty  # escalation does not take the incident away
    assert oncall.run(incident_store, documents, n, audit, NOW + timedelta(hours=9)) == 0


@pytest.mark.parametrize("change", [lambda d: acknowledge(d, "an", NOW), lambda d: resolve(d, "an", "fixed", NOW)])
def test_acknowledged_or_resolved_incidents_are_never_paged(incident_store, documents, change):
    setup(documents); n, _ = notifier(documents); key = incident(incident_store)
    incident_store.mutate(key, change)
    assert oncall.run(incident_store, documents, n, service(None).audit, NOW + timedelta(hours=1)) == 0


def test_reopened_incident_starts_again_from_the_first_step(incident_store, documents):
    setup(documents); n, sent = notifier(documents); audit = service(None).audit; key = incident(incident_store)
    oncall.run(incident_store, documents, n, audit, NOW)
    incident_store.mutate(key, lambda d: resolve(d, "an", "fixed", NOW + timedelta(minutes=1)))
    incident_store.mutate(key, lambda d: reopen(d, "an", NOW + timedelta(minutes=2)))
    assert oncall.run(incident_store, documents, n, audit, NOW + timedelta(minutes=2)) == 1
    drain(incident_store, n, audit)
    assert len(sent.calls) == 2


def test_warnings_disabled_policy_silence_and_missing_contact(incident_store, documents):
    setup(documents); clock = [NOW]; n, _ = notifier(documents, now=lambda: clock[0]); audit = AuditService(InMemoryAuditStore())
    incident(incident_store, severity="warning")
    assert oncall.run(incident_store, documents, n, audit, NOW) == 0
    incident(incident_store, name="api")
    documents.put("silence", "s", {"cluster_id": "local", "namespace": "shop", "workload": "", "from": NOW.isoformat(), "until": (NOW + timedelta(hours=1)).isoformat()})
    assert oncall.run(incident_store, documents, n, audit, NOW) == 0
    clock[0] = NOW + timedelta(hours=1)
    for name in ("an", "binh", "chi", "lead"): documents.delete("contact", name)
    assert oncall.run(incident_store, documents, n, audit, clock[0]) == 0
    assert [e.action for e in audit.list(limit=10)].count("oncall.page_impossible") == 2
    documents.put("settings", "escalation", {"enabled": False})
    assert oncall.run(incident_store, documents, n, audit, clock[0]) == 0


def test_platform_and_phone_steps(incident_store, documents):
    setup(documents, steps=[{"after_minutes": 0, "kind": "platform", "target": "pagerduty"}, {"after_minutes": 0, "kind": "user", "target": "lead"}])
    documents.put("contact", "lead", {"telegram_chat_id": "", "email": "", "phone": "+84912345678"})
    n, sent = notifier(documents, ("telegram", "pagerduty", "twilio"), {"PAGERDUTY_ROUTING_KEY": "k" * 32, "TWILIO_ACCOUNT_SID": "AC" + "0" * 32, "TWILIO_AUTH_TOKEN": "t", "TWILIO_FROM_NUMBER": "+15005550006"})
    audit = service(None).audit; key = incident(incident_store)
    assert oncall.run(incident_store, documents, n, audit, NOW) == 2
    drain(incident_store, n, audit)
    hosts = {url.split("/")[2]: body for url, body, _ in sent.calls}
    assert hosts["events.pagerduty.com"]["dedup_key"] == key and hosts["events.pagerduty.com"]["event_action"] == "trigger"
    assert b"To=%2B84912345678" in hosts["api.twilio.com"] and b"web" in hosts["api.twilio.com"]


def test_unknown_platform_is_refused():
    with pytest.raises(ValueError): Policy(steps=[{"after_minutes": 0, "kind": "platform", "target": "evil"}])


def test_api_roles_privacy_and_checks(cluster, incident_store):
    docs = used("get_documents"); n, sent = notifier(docs); client = api(cluster.cfg, incident_store, n)
    body = {**WEEK, "overrides": []}
    assert client.post("/api/oncall/schedules", json=body, headers=auth("approver")).status_code == 403
    assert client.post("/api/oncall/schedules", json=body, headers=auth("admin")).status_code == 200
    policy = {"enabled": True, "severities": ["critical"], "assign": True, "steps": [{"after_minutes": 5, "kind": "user", "target": "lead"}, {"after_minutes": 0, "kind": "schedule", "target": "main"}]}
    assert client.post("/api/oncall/policy", json=policy, headers=auth("operator")).status_code == 403
    assert client.post("/api/oncall/policy", json={**policy, "steps": [{"after_minutes": 0, "kind": "schedule", "target": "gone"}]}, headers=auth("admin")).json()["detail"]["code"] == "schedule_not_found"
    assert [s["after_minutes"] for s in client.post("/api/oncall/policy", json=policy, headers=auth("admin")).json()["steps"]] == [0, 5]
    assert client.post("/api/oncall/schedules/main/delete", headers=auth("admin")).json()["detail"]["code"] == "schedule_in_use"
    contact = {"telegram_chat_id": "77", "email": "an@example.com", "phone": "+84912345678"}
    assert client.post("/api/oncall/contacts/an", json=contact, headers=auth("viewer", "an")).status_code == 200
    assert client.post("/api/oncall/contacts/an", json=contact, headers=auth("operator", "binh")).status_code == 403
    seen = lambda role, name: {c["username"]: c for c in client.get("/api/oncall", headers=auth(role, name)).json()["contacts"]}["an"]
    assert seen("operator", "binh") == {"username": "an", "kinds": ["telegram", "email", "phone"], "details": None}
    assert seen("viewer", "an")["details"]["phone"] == contact["phone"] and seen("admin", "root")["details"]
    # Contact details never reach the audit log.
    assert "84912345678" not in str([e for e in used("get_audit_service").list(limit=50)])
    assert client.post("/api/oncall/contacts/an/test", headers=auth("viewer", "an")).json()["results"][0] == {"kind": "telegram", "status": "sent"}
    assert client.post("/api/oncall/contacts/an/test", headers=auth("operator", "binh")).status_code == 403
    now = datetime.now(UTC); swap = {"username": "dung", "start": now.isoformat(), "end": (now + timedelta(hours=2)).isoformat()}
    assert client.post("/api/oncall/schedules/main/overrides", json=swap, headers=auth("viewer")).status_code == 403
    made = client.post("/api/oncall/schedules/main/overrides", json=swap, headers=auth("operator")).json()
    assert client.get("/api/oncall", headers=auth()).json()["schedules"][0]["now"]["username"] == "dung"
    assert client.post(f"/api/oncall/schedules/main/overrides/{made['id']}/delete", headers=auth("operator")).status_code == 200
    assert client.post("/api/oncall/schedules/main/overrides", json={**swap, "end": swap["start"]}, headers=auth("operator")).status_code == 422
