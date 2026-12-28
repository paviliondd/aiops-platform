"""Follow-up for inline execution: watch each change for ten minutes (recovery.py) and run its approved rollback.

Runs as a background thread inside the executor service. State lives in the executions table, so a restart
resumes where it stopped.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from .auth import User
from .recovery import EVERY, undo, watch
from .watchdog import approved_rollback

log = logging.getLogger("aiops.executor")


def verify_due(service, now=None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    done = []
    for row in service.store.unverified(now - EVERY):
        key = row["approval_id"]
        try: result = watch(service, key, now)
        except Exception as error:  # one unreadable record must not stop the watch over the others
            log.warning("watch_failed execution=%s type=%s", key, type(error).__name__)
            continue
        if not result.get("recovery"): continue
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
        elif result["recovery"]["verdict"] == "degraded":
            undo(service, key, now)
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
