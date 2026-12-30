"""Says so when AIOps itself goes quiet.

Alerts leave from the collector, so a dead collector is silent, and silence looks like health. The API therefore watches the
heartbeats and tells people through the same channels: one message when a part stops, one when it is back. What was said is kept
in storage, so a restart or a second API process repeats nothing.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from .collector_status import view
from .config import settings
from .incident_history import _time

log = logging.getLogger("aiops.selfwatch")
KIND, KEY = "status", "self-watch"
FIRST_LOOK = 300  # after a restart of everything the collector gets time to report before anybody is told

TEXT = {
    "vi": {"collector": "Bộ thu thập không báo về {ago}. Sự cố mới chưa được phát hiện và cảnh báo khác không được gửi.",
           "log-scanner": "Việc quét log đã ngừng {ago}. Lỗi mới trong log chưa được ghi nhận.",
           "auto-analyst": "Việc tự phân tích sự cố đã ngừng {ago}.",
           "backup": "Không có bản sao lưu mới {ago}. Chạy ./install.sh backup để xem lỗi.",
           "never": "từ khi cài", "hours": "trong {n} giờ qua", "minutes": "trong {n} phút qua",
           "stopped": "AIOps: có phần ngừng chạy", "back": "AIOps: đã chạy lại", "help": "Xem nguyên nhân: ./install.sh doctor",
           "names": {"collector": "Bộ thu thập", "log-scanner": "Quét log", "auto-analyst": "Tự phân tích sự cố", "backup": "Sao lưu"}},
    "en": {"collector": "The collector has not reported {ago}. New incidents are not detected and no other alert is sent.",
           "log-scanner": "Log scanning stopped {ago}. New errors in logs are not recorded.",
           "auto-analyst": "Automatic incident analysis stopped {ago}.",
           "backup": "There is no new backup {ago}. Run ./install.sh backup to see the error.",
           "never": "since the installation", "hours": "for the last {n} hours", "minutes": "for the last {n} minutes",
           "stopped": "AIOps: a part has stopped", "back": "AIOps: running again", "help": "Find the cause: ./install.sh doctor",
           "names": {"collector": "Collector", "log-scanner": "Log scanning", "auto-analyst": "Automatic analysis", "backup": "Backup"}},
}


def backup_state(beats, now=None, since=None) -> str:
    """off, up, down, or unknown: none has been made yet, which is only wrong once a night has passed since the installation."""
    if not settings.backup_max_age_hours: return "off"
    now, limit = now or datetime.now(timezone.utc), timedelta(hours=settings.backup_max_age_hours)
    last = next((r["at"] for r in beats if r["id"] == "backup"), None)
    if last is None: return "down" if since is not None and now - since > limit else "unknown"
    return "down" if now - last > limit else "up"


def stored_backup_state(beats, documents, now=None) -> str:
    return backup_state(beats, now, _time((documents.get(KIND, KEY) or {}).get("since")))


def quiet(beats, now, since) -> dict[str, float | None]:
    """Parts that should have reported and did not -> seconds since they last did, None if never."""
    rows, wanted = view(beats, now), ["collector"]
    # The other jobs live in the same process: when it is gone, one line says it.
    if rows.get("collector", {}).get("state") == "up":
        wanted += ["log-scanner"] * settings.log_scan_enabled + ["auto-analyst"] * settings.auto_analyze_enabled
    found = {name: rows[name]["age_seconds"] for name in wanted if rows.get(name, {}).get("state") == "down"}
    if backup_state(beats, now, since) == "down": found["backup"] = rows.get("backup", {}).get("age_seconds")
    return found


def message(stopped, back, language) -> str:
    words = TEXT[language]

    def ago(seconds):
        if seconds is None: return words["never"]
        return words["hours"].format(n=round(seconds / 3600)) if seconds >= 7200 else words["minutes"].format(n=max(1, round(seconds / 60)))
    lines = [words["stopped"], *(words[name].format(ago=ago(age)) for name, age in stopped.items()), words["help"]] if stopped else []
    if back: lines += [words["back"] + ": " + ", ".join(words["names"][name] for name in back)]
    return "\n".join(lines)


def check(status_store, documents, notifier, audit, now=None) -> dict:
    """One round. The stored list is changed in one step, so of two processes only one speaks."""
    now, beats, said = now or datetime.now(timezone.utc), status_store.all(), {}

    def change(doc):
        doc = doc or {"since": now.isoformat(), "told": []}
        found, told = quiet(beats, now, _time(doc["since"])), doc["told"]
        # While the collector is away nothing is known about the jobs inside it, so they are neither back nor newly gone.
        unsure = {"log-scanner", "auto-analyst"} if "collector" in found else set()
        said.update(before=told, stopped={k: v for k, v in found.items() if k not in told}, back=[k for k in told if k not in found and k not in unsure])
        return {**doc, "told": sorted({*found, *(k for k in told if k in unsure)})}
    documents.update(KIND, KEY, change)
    if not said["stopped"] and not said["back"]: return {"stopped": [], "back": [], "sent": []}
    sent = notifier.broadcast(message(said["stopped"], said["back"], settings.default_language)) if notifier is not None else []
    if sent and all(s["status"] != "sent" for s in sent):  # nobody heard it: say it again in the next round
        documents.update(KIND, KEY, lambda doc: {**doc, "told": said["before"]})
    else:
        for name in said["stopped"]: audit.record("self-watch", "platform.part_stopped", name, {"seconds": said["stopped"][name]})
        for name in said["back"]: audit.record("self-watch", "platform.part_back", name, {})
    return {"stopped": list(said["stopped"]), "back": said["back"], "sent": sent}


def start(parts, stop: threading.Event, first=FIRST_LOOK, interval=60) -> threading.Thread:
    """parts() returns (status store, documents, notifier, audit); asked for in the thread because storage may still be starting."""
    def loop():
        wait = first
        while not stop.wait(wait):
            wait = interval
            try: check(*parts())
            except Exception as error: log.warning("self_watch_failed type=%s", type(error).__name__)
    thread = threading.Thread(target=loop, name="self-watch", daemon=True)
    thread.start()
    return thread
