"""AIOps says when AIOps itself has stopped: once, in words, and again when it is back."""
from datetime import datetime, timedelta, timezone

import pytest

from app import coverage, selfwatch
from app.audit import AuditService, InMemoryAuditStore
from app.collector_status import MemoryStatusStore, PostgresStatusStore
from app.config import settings

from .conftest import TEST_DB_URL
from .fakes import documents  # noqa: F401

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


class Phone:
    def __init__(self, status="sent"): self.heard, self.status = [], status
    def broadcast(self, text): self.heard.append(text); return [{"channel": "telegram", "status": self.status}]


@pytest.fixture
def status(backend): return MemoryStatusStore() if backend == "memory" else PostgresStatusStore(TEST_DB_URL)


@pytest.fixture
def look(status, documents):  # noqa: F811
    audit, phone = AuditService(InMemoryAuditStore()), Phone()
    def go(minutes, speaker=None): return selfwatch.check(status, documents, speaker or phone, audit, NOW + timedelta(minutes=minutes))
    go.phone, go.audit = phone, audit
    return go


def alive(status, minutes, *names):
    for name in names or ("collector", "log-scanner", "auto-analyst"): status.beat(name, {"every_seconds": 30}, NOW + timedelta(minutes=minutes))


def test_a_dead_collector_is_reported_once_and_its_return_once(status, look):
    alive(status, 0); look(0); look(2)
    assert look.phone.heard == []
    for minute in (6, 7, 8): look(minute)
    assert len(look.phone.heard) == 1 and "Bộ thu thập không báo về trong 6 phút" in look.phone.heard[0]
    # The other jobs live in the same process, so they are not listed one by one.
    assert "quét log" not in look.phone.heard[0]
    alive(status, 9); look(9); look(10)
    assert len(look.phone.heard) == 2 and "đã chạy lại: Bộ thu thập" in look.phone.heard[1]
    assert [e.action for e in reversed(look.audit.list())] == ["platform.part_stopped", "platform.part_back"]


def test_one_stopped_job_is_named_and_stays_told_while_the_collector_restarts(status, look):
    alive(status, 0); look(0); alive(status, 6, "collector", "auto-analyst"); look(6)
    assert len(look.phone.heard) == 1 and "quét log" in look.phone.heard[0] and "Bộ thu thập" not in look.phone.heard[0]
    look(12); assert "Bộ thu thập không báo về" in look.phone.heard[1]
    alive(status, 13, "collector", "auto-analyst"); look(13)
    assert "Quét log" not in look.phone.heard[2] and len(look.phone.heard) == 3  # still stopped: not announced as back, nor again
    alive(status, 14); look(14)
    assert "Quét log" in look.phone.heard[3]


def test_nothing_is_said_about_what_never_ran_or_is_switched_off(status, look, monkeypatch):
    look(0); look(600); assert look.phone.heard == []
    monkeypatch.setattr(settings, "log_scan_enabled", False)
    alive(status, 0, "log-scanner"); alive(status, 600, "collector", "auto-analyst"); look(601)
    assert look.phone.heard == []


def test_a_message_nobody_received_is_tried_again(status, look):
    alive(status, 0); look(0)
    broken = Phone("failed"); look(6, broken); look(7, broken)
    assert len(broken.heard) == 2 and look.audit.list() == []
    look(8); look(9)
    assert len(look.phone.heard) == 1


def test_missing_backups_are_reported_also_when_none_was_ever_made(status, look, documents, monkeypatch):  # noqa: F811
    hour = 60
    def page(h): return {i["what"]: (i["state"], i["reason"]) for i in coverage.of_backup(status.all(), documents, NOW + timedelta(hours=h))}
    assert page(0) == {"backup": ("off", "not_configured")}
    monkeypatch.setattr(settings, "backup_max_age_hours", 30)
    look(0); assert page(1) == {}  # the first night has not come yet
    alive(status, 31 * hour); look(31 * hour)
    assert len(look.phone.heard) == 1 and "bản sao lưu mới từ khi cài" in look.phone.heard[0] and page(31) == {"backup": ("gap", "no_backup_yet")}
    status.beat("backup", {"every_seconds": 36000, "bytes": 1}, NOW + timedelta(hours=32)); alive(status, 32 * hour); look(32 * hour)
    assert "đã chạy lại: Sao lưu" in look.phone.heard[1] and page(33)["backup"][0] == "read"
    alive(status, 63 * hour); look(63 * hour)
    assert "trong 31 giờ qua" in look.phone.heard[2] and page(63) == {"backup": ("gap", "no_new_backup")}


def test_both_languages_have_the_same_messages():
    assert TEXTS(selfwatch.TEXT["vi"]) == TEXTS(selfwatch.TEXT["en"])
    text = selfwatch.message({"collector": 7300, "backup": None}, ["log-scanner"], "en")
    assert "for the last 2 hours" in text and "since the installation" in text and "running again: Log scanning" in text


def TEXTS(words): return {k: sorted(v) if isinstance(v, dict) else "{" in v for k, v in words.items()}
