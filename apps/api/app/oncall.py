"""Who is on duty, and who gets paged when nobody acknowledges an incident.

A schedule is a list of people who take turns. Shifts are computed from the calendar in the schedule's own time zone,
so a hand-over at 09:00 stays at 09:00 across daylight saving changes. An override replaces the person for a period.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .incident_history import _time, event
from .notifications import ONCALL_PLATFORMS, PERSONAL
from .outbox import entry

USERNAME = r"^[A-Za-z0-9._@-]{1,64}$"
SLUG = r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$"
ACTOR = "on-call"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Override(Strict):
    id: str = Field(pattern=r"^[a-f0-9-]{8,64}$")
    username: str = Field(pattern=USERNAME)
    start: datetime
    end: datetime

    @model_validator(mode="after")
    def order(self):
        if self.start.tzinfo is None or self.end.tzinfo is None or not self.start < self.end <= self.start + timedelta(days=60):
            raise ValueError("invalid period")
        return self


class Schedule(Strict):
    id: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=80)
    timezone: str = Field(default="Asia/Ho_Chi_Minh", max_length=64)
    members: list[str] = Field(min_length=1, max_length=30)
    shift_days: Literal[1, 7, 14] = 7
    handover: str = Field(default="09:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    start_date: date
    overrides: list[Override] = Field(default_factory=list, max_length=100)

    @field_validator("timezone")
    @classmethod
    def zone(cls, value):
        try: ZoneInfo(value)
        except Exception: raise ValueError("unknown time zone") from None
        return value

    @field_validator("members")
    @classmethod
    def people(cls, value):
        import re
        if any(not re.fullmatch(USERNAME, name) for name in value): raise ValueError("invalid username")
        return value


class Step(Strict):
    after_minutes: int = Field(ge=0, le=1440)
    kind: Literal["schedule", "user", "platform"]
    target: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def known_platform(self):
        if self.kind == "platform" and self.target not in ONCALL_PLATFORMS: raise ValueError("unknown platform")
        return self


class Policy(Strict):
    enabled: bool = False
    severities: list[Literal["critical", "warning"]] = Field(default_factory=lambda: ["critical"], min_length=1, max_length=2)
    steps: list[Step] = Field(default_factory=list, max_length=10)
    assign: bool = True  # put the first person paged on the incident, so everyone sees who has it


class Contact(Strict):
    telegram_chat_id: str = Field(default="", pattern=r"^(-?[0-9]{1,20})?$")
    email: str = Field(default="", max_length=254, pattern=r"^([^\s@<>]+@[^\s@<>]+\.[^\s@<>]+)?$")
    phone: str = Field(default="", pattern=r"^(\+[1-9][0-9]{7,14})?$")


def shift_at(schedule: Schedule, at: datetime) -> dict:
    """The rotation's person at a moment, ignoring overrides, with the exact shift limits."""
    zone, clock = ZoneInfo(schedule.timezone), time.fromisoformat(schedule.handover)
    local = at.astimezone(zone)
    day = local.date() if local.timetz().replace(tzinfo=None) >= clock else local.date() - timedelta(days=1)
    index = (day - schedule.start_date).days // schedule.shift_days
    first = schedule.start_date + timedelta(days=index * schedule.shift_days)

    def edge(d): return datetime.combine(d, clock, zone).astimezone(timezone.utc)
    return {"username": schedule.members[index % len(schedule.members)], "start": edge(first), "end": edge(first + timedelta(days=schedule.shift_days))}


def on_duty(schedule: Schedule, at: datetime) -> dict:
    shift = shift_at(schedule, at)
    for o in reversed(schedule.overrides):  # the latest override wins
        if o.start <= at < o.end:
            return {"username": o.username, "start": o.start, "end": o.end, "override": True, "replaces": shift["username"]}
    return {**shift, "override": False}


def upcoming(schedule: Schedule, at: datetime, count=6) -> list[dict]:
    result, cursor = [], at
    while len(result) < count:
        shift = shift_at(schedule, cursor)
        result.append(shift); cursor = shift["end"]
    return result


def load_schedules(documents) -> dict[str, Schedule]:
    return {key: Schedule.model_validate(doc) for key, doc in documents.list("schedule")}


def load_policy(documents) -> Policy:
    return Policy.model_validate(documents.get("settings", "escalation", {}))


def on_duty_now(documents, now) -> list[dict]:
    return [{"schedule": s.id, "name": s.name, **on_duty(s, now)} for s in sorted(load_schedules(documents).values(), key=lambda s: s.name)]


def recipients(step: Step, schedules, documents, now) -> tuple[str | None, list[str]]:
    """(username, delivery kinds). A person without contact details yields no delivery, which is audited."""
    if step.kind == "platform": return None, [step.target]
    if step.kind == "schedule":
        schedule = schedules.get(step.target)
        if schedule is None: return None, []
        username = on_duty(schedule, now)["username"]
    else:
        username = step.target
    contact = documents.get("contact", username) or {}
    fields = {"telegram": "telegram_chat_id", "email": "email", "phone": "phone"}
    return username, [f"page:{kind}:{username}" for kind in PERSONAL if contact.get(fields[kind])]


def due_steps(row, policy: Policy, now) -> list[int]:
    if not policy.enabled or row["status"] != "open" or row["severity"] not in policy.severities: return []
    opened = _time(row.get("opened_at") or row["first_seen"])
    if opened is None: return []
    state = row.get("escalation") or {}
    fired = state.get("fired", []) if state.get("opened_at") == opened.isoformat() else []
    return [i for i, step in enumerate(policy.steps) if i not in fired and now - opened >= timedelta(minutes=step.after_minutes)]


def run(store, documents, notifier, audit, now) -> int:
    """Page every step that is due. An acknowledged or resolved incident is never paged again."""
    policy = load_policy(documents)
    if not policy.enabled or not policy.steps or not notifier.enabled or not notifier.outbox_enabled: return 0
    schedules, paged = None, 0
    for row in store.active():
        if not due_steps(row, policy, now): continue
        if notifier.suppressor is not None and notifier.suppressor.silenced(row): continue
        if notifier.suppressor is not None and notifier.suppressor.part_of(row): continue
        schedules = schedules if schedules is not None else load_schedules(documents)
        plan = {i: recipients(step, schedules, documents, now) for i, step in enumerate(policy.steps)}
        claimed = []

        def claim(doc):
            # Checked again under the row lock, so two collectors cannot page twice.
            claimed[:] = due_steps(doc, policy, now)
            if not claimed: return doc
            opened = _time(doc.get("opened_at") or doc["first_seen"]).isoformat()
            fired = (doc.get("escalation") or {}).get("fired", []) if (doc.get("escalation") or {}).get("opened_at") == opened else []
            doc["escalation"] = {"opened_at": opened, "fired": sorted({*fired, *claimed})}
            for i in claimed:
                username, kinds = plan[i]
                if kinds: event(doc, "paged", now.isoformat(), assignee=username or policy.steps[i].target)
                if username and kinds and policy.assign and not doc.get("assignee"): doc["assignee"] = username
            return doc
        updated = store.mutate(row["id"], claim)
        for i in claimed:
            username, kinds = plan[i]
            step = policy.steps[i]
            details = {"step": i + 1, "kind": step.kind, "target": step.target, "username": username}
            if not kinds:
                audit.record(ACTOR, "oncall.page_impossible", row["id"], {**details, "reason": "no_contact"})
                continue
            store.enqueue([entry(updated, kind, notifier.revision, "paged", str(i)) for kind in kinds])
            audit.record(ACTOR, "oncall.paged", row["id"], details)
            paged += 1
    return paged
