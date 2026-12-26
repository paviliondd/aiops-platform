"""Follow-up for inline execution: verify recovery after 180 seconds and run an attached, approved rollback.

Runs as a background thread inside the executor service. State lives in the executions table, so a restart
resumes where it stopped.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from .auth import User
from .clusters import ClusterError
from .watchdog import approved_rollback, verify_execution

VERIFY_AFTER = timedelta(seconds=180)
log = logging.getLogger("aiops.executor")


def verify_due(service, now=None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    done = []
    for row in service.store.unverified(now - VERIFY_AFTER):
        key = row["approval_id"]
        try:
            result = verify_execution(service, key)
        except ClusterError as error:
            row["recovery"] = {"verdict": "unknown", "reason": error.code}
            service.store.save(key, row)
            service.audit.record("watchdog", "execution.recovery_unknown", key, {"reason": error.code})
            result = row
        done.append(key)
        attached = result.get("attached_rollback")
        if result["recovery"]["verdict"] == "degraded" and attached:
            try:
                outcome = approved_rollback(service, key, attached["approval_id"], User(**attached["actor"]), attached["expected_hash"])
                state = outcome["state"]
            except Exception as error:
                state = getattr(error, "code", "unknown")
            forward = service.store.get(key)
            forward["rollback"] = {"approval_id": attached["approval_id"], "state": state}
            service.store.save(key, forward)
    return done


def start(service_factory, status_store, stop: threading.Event, interval=15) -> threading.Thread:
    def loop():
        while not stop.wait(interval):
            try:
                verified = verify_due(service_factory())
                status_store.beat("executor", {"verified": len(verified)})
            except Exception as error:
                log.warning("executor_loop_failed type=%s", type(error).__name__)
    thread = threading.Thread(target=loop, name="executor-verify", daemon=True)
    thread.start()
    return thread
