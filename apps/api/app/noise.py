"""Keeps repeats and planned work from paging people. Nothing is dropped: incidents are always stored, only messages are held.

Two independent tools:
- silences: a person mutes a scope for a period, for example during maintenance;
- alert fatigue: a warning that keeps coming back is held after a few messages. Critical incidents are never held by it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field

DAY = timedelta(hours=24)


class FatigueSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    group: bool = True                                 # incidents that follow from an open one do not send their own message
    enabled: bool = False                              # off: repeats are only counted, so people can judge them first
    max_per_day: int = Field(default=3, ge=1, le=50)   # messages about one warning in 24 hours before repeats are held


def utcnow():
    return datetime.now(timezone.utc)


def silence_matches(silence, row, now) -> bool:
    workload = row.get("workload") or {}
    name = workload if isinstance(workload, str) else workload.get("name", "")
    return (silence["from"] <= now.isoformat() < silence["until"] and silence["cluster_id"] == row["cluster_id"]
            and silence["namespace"] in ("", row["namespace"]) and silence["workload"] in ("", name))


class Suppressor:
    def __init__(self, documents, now=utcnow, origin_of=None):
        # origin_of(row) -> id of the open incident this one follows from, or None; see correlate.py
        self.documents, self.now, self.origin_of = documents, now, origin_of

    def settings(self):
        return FatigueSettings.model_validate(self.documents.get("settings", "fatigue", {}))

    def silenced(self, row) -> bool:
        now = self.now()
        return any(silence_matches(s, row, now) for _, s in self.documents.list("silence"))

    def part_of(self, row) -> str | None:
        """One message per problem: people already know about the incident that caused this one."""
        if self.origin_of is None or not self.settings().group: return None
        try: return self.origin_of(row)
        except Exception: return None  # grouping must never be the reason that nobody is told

    def check(self, row, event) -> str | None:
        """Why a message must wait, or None to send it. Read-only."""
        if event in ("report", "test"): return None
        if self.silenced(row): return "silenced"
        if event in ("detected", "reopened", "escalated") and self.part_of(row): return "part_of_incident"
        doc = self.documents.get("noise", row["fingerprint"]) if row.get("fingerprint") else None
        if doc is None: return None
        # Nobody was told it began, so nobody needs to hear that it ended.
        if event == "resolved": return "start_was_held" if doc.get("last_held") else None
        if event not in ("detected", "reopened") or row.get("severity") == "critical" or doc["decision"] == "send": return None
        if doc["decision"] == "hold": return "marked_as_noise"
        limits = self.settings()
        recent = [at for at in doc["sent"] if at >= (self.now() - DAY).isoformat()]
        return "repeated" if limits.enabled and len(recent) >= limits.max_per_day else None

    def note(self, row, held) -> None:
        """Count one real occurrence after it was stored."""
        now = self.now().isoformat()

        def change(doc):
            doc = doc or {"decision": None, "sent": [], "held": 0, "total": 0, "first_at": now, "decided_by": None}
            workload = row["workload"]
            doc.update(cluster_id=row["cluster_id"], namespace=row["namespace"], workload=workload["kind"] + "/" + workload["name"],
                       severity=row["severity"], signals=row["signals"], incident_id=row["id"], last_at=now, total=doc["total"] + 1, last_held=bool(held))
            if held: doc["held"] += 1
            else: doc["sent"] = [*doc["sent"], now][-50:]
            return doc
        self.documents.update("noise", row["fingerprint"], change)
