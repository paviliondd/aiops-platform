"""A short report of what happened in a period, sent to the team's channels on a schedule or on request."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from aiops_scrubber import scrub_text
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .clusters import CLUSTER_WIDE
from .incident_history import _time, history_view
from .lifecycle import durations

SETTINGS = ("settings", "report")


class ReportSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    hour: int = Field(default=9, ge=0, le=23)
    timezone: str = Field(default="Asia/Ho_Chi_Minh", max_length=64)
    days: Literal[1, 7] = 1
    language: Literal["vi", "en"] = "vi"

    @field_validator("timezone")
    @classmethod
    def zone(cls, value):
        try: ZoneInfo(value)
        except Exception: raise ValueError("unknown time zone") from None
        return value


def _where(r):
    name = r["workload"]["name"]
    return f"{r['workload']['kind']} {name}" if r["namespace"] == CLUSTER_WIDE else f"{r['namespace']}/{name}"  # a node belongs to no namespace


def summarize(rows, slos, warnings, days, language, now, zone=timezone.utc) -> str:
    vi, since = language == "vi", (now - timedelta(days=days)).isoformat()
    views = [history_view(r) for r in rows]
    recent = [r for r in views if (r.get("opened_at") or r["first_seen"]) >= since]
    active = [r for r in views if r["status"] != "resolved"]
    solved = sorted(d for d in (durations(r)["time_to_resolve_seconds"] for r in recent) if d is not None)
    top = Counter(f"{_where(r)}" for r in recent).most_common(5)
    period = ("24 giờ qua" if days == 1 else "7 ngày qua") if vi else ("last 24 hours" if days == 1 else "last 7 days")
    lines = [f"AIOps – {'báo cáo' if vi else 'report'} {period}",
             (f"Sự cố mới: {len(recent)}, nghiêm trọng: {sum(r['severity'] == 'critical' for r in recent)}" if vi
              else f"New incidents: {len(recent)}, critical: {sum(r['severity'] == 'critical' for r in recent)}"),
             (f"Đang mở: {len(active)}, chưa ai nhận: {sum(r['status'] == 'open' for r in active)}" if vi
              else f"Open: {len(active)}, not acknowledged: {sum(r['status'] == 'open' for r in active)}")]
    if solved: lines.append(("Thời gian xử lý trung vị: {} phút" if vi else "Median time to resolve: {} min").format(round(solved[len(solved) // 2] / 60)))
    if top: lines += ["", "Gặp sự cố nhiều nhất:" if vi else "Most incidents:", *(f"- {name}: {n}" for name, n in top)]
    oldest = sorted((r for r in active if r["severity"] == "critical"), key=lambda r: r["first_seen"])[:5]
    if oldest:
        lines += ["", "Nghiêm trọng và còn mở:" if vi else "Critical and still open:"]
        lines += [f"- {_where(r)} ({_time(r['first_seen']).astimezone(zone):%d/%m %H:%M})" for r in oldest]
    risky = [s for s in slos if (s.get("status") or {}).get("state") in ("burning", "exhausted")]
    if risky:
        lines += ["", "SLO cần chú ý:" if vi else "SLOs at risk:"]
        lines += [f"- {s['spec']['name']}: " + (f"đã dùng {s['status']['budget_used']}% error budget" if vi else f"{s['status']['budget_used']}% of the error budget used") for s in risky[:5]]
    urgent = [w for w in warnings if w["level"] == "high"]
    if urgent: lines += ["", ("Cảnh báo sớm mức cao: " if vi else "High early warnings: ") + ", ".join(w["target"] for w in urgent[:5])]
    return scrub_text("\n".join(lines))[:3000]


def build(store, documents, days, language, now, scopes=None) -> str:
    def seen(row): return scopes is None or row["namespace"] in scopes.get(row["cluster_id"], ())
    rows = [r for r in {r["id"]: r for r in [*store.list(), *store.active()]}.values() if seen(r)]
    slos = [d for _, d in documents.list("slo") if seen(d["spec"])]
    warnings = [w for _, d in documents.list("warnings") for w in d["items"] if scopes is None or w["cluster_id"] in scopes and (not w["namespace"] or w["namespace"] in scopes[w["cluster_id"]])]
    zone = ZoneInfo(ReportSettings.model_validate(documents.get(*SETTINGS, {})).timezone)
    return summarize(rows, slos, warnings, days, language, now, zone)


def run_scheduled(store, documents, notifier, audit, now=None) -> bool:
    """Send once per day at the chosen hour. The date is claimed first, so a crash skips a report instead of repeating it."""
    now = now or datetime.now(timezone.utc)
    settings = ReportSettings.model_validate(documents.get(*SETTINGS, {}))
    local = now.astimezone(ZoneInfo(settings.timezone))
    if not settings.enabled or not notifier.enabled or local.hour < settings.hour or (settings.days == 7 and local.weekday() != 0): return False
    today, claimed = local.date().isoformat(), []

    def claim(doc):
        if doc.get("last") != today: claimed.append(True)
        return {"last": today}
    documents.update("state", "report", claim, {})
    if not claimed: return False
    for result in notifier.broadcast(build(store, documents, settings.days, settings.language, now)):
        audit.record("report", "report." + result["status"], "", {"channel": result["channel"]})
    return True
