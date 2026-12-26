"""Background collector: detects incidents, gathers error logs, applies time-based rules and runs automatic analysis.

Run as a separate worker: python -m app.watcher. Holds no Kubernetes write credential. All state is in Postgres,
so a restart continues without duplicates.
"""
import signal
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .analyzer import analyze_incidents
from .clusters import ClusterError, KubeReader, namespaces_of
from .config import settings
from .deps import get_audit_service, get_llm_gateway, get_log_store, get_status_store
from .incidents import IncidentService
from .logscan import LogScanner
from .notifications import get_notifier
from .outbox import drain
from .routes_clusters import get_incident_store, get_registry

ALIVE = Path(tempfile.gettempdir()) / "aiops-collector-alive"


class FailureLog:
    """Audit a failure when it starts and when it ends, not on every poll in between."""

    def __init__(self, audit):
        self.audit, self.failing = audit, {}

    def failed(self, key, target, details):
        if self.failing.get(key) != details:
            self.failing[key] = details
            self.audit.record("event-watcher", "collector.failed", target, details)

    def ok(self, key, target, details):
        if self.failing.pop(key, None) is not None:
            self.audit.record("event-watcher", "collector.recovered", target, details)


def scan_pods(service, registry, failures, reader_factory=KubeReader):
    status = {}
    for cfg in registry.clusters.values():
        names, errors = namespaces_of(cfg), 0
        for ns in names:
            try:
                service.collect(reader_factory(cfg), ns, "event-watcher")
                failures.ok((cfg.id, ns), cfg.id, {"namespace": ns})
            except Exception as error:
                errors += 1
                failures.failed((cfg.id, ns), cfg.id, {"namespace": ns, "code": error.code if isinstance(error, ClusterError) else type(error).__name__})
        status[cfg.id] = {"namespaces": len(names), "failed": errors}
    return status


def scan_logs(service, scanner, registry, threshold, reader_factory=KubeReader):
    totals = {"containers": 0, "errors": 0, "new_patterns": 0, "unreadable": 0, "skipped": 0, "failed_namespaces": 0}
    for cfg in registry.clusters.values():
        for ns in namespaces_of(cfg):
            try:
                for key, value in scanner.scan(reader_factory(cfg), ns).items():
                    totals[key] += value
            except Exception:
                totals["failed_namespaces"] += 1
    for (cluster_id, ns, workload), patterns in scanner.spikes(threshold).items():
        cfg = registry.clusters.get(cluster_id)
        if cfg is not None and cfg.allows(ns):
            service.log_spike(reader_factory(cfg), ns, workload, patterns)
    return totals


def every(stop, seconds, name, work, audit, status):
    """Run work repeatedly in its own thread. One failing job never stops the others."""
    def loop():
        failing = False
        while not stop.is_set():
            started = time.monotonic()
            try:
                document = work() or {}
                status.beat(name, {**document, "duration_ms": round((time.monotonic() - started) * 1000)})
                failing = False
            except Exception as error:
                if not failing:
                    failing = True
                    try:
                        audit.record("event-watcher", "worker.failed", name, {"type": type(error).__name__})
                    except Exception:
                        pass
            if name == "collector":
                # Kubernetes restarts the pod if this file stops changing. A failed cycle still proves the loop runs.
                ALIVE.touch()
            stop.wait(seconds)
    thread = threading.Thread(target=loop, name=name)
    thread.start()
    return thread


def main():
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    audit, status, logs = get_audit_service(), get_status_store(), get_log_store()
    service = IncidentService(get_incident_store(), audit, get_notifier())
    failures, scanner = FailureLog(audit), LogScanner(logs)
    last_prune = [0.0]

    def pods():
        clusters = scan_pods(service, get_registry(), failures)
        service.tick(auto_resolve_minutes=settings.auto_resolve_minutes, escalate_minutes=settings.escalate_minutes)
        drain(service.store, service.notifier, audit)
        return {"clusters": clusters}

    def errors():
        totals = scan_logs(service, scanner, get_registry(), settings.log_spike_threshold)
        if time.monotonic() - last_prune[0] > 3600 or not last_prune[0]:
            totals["pruned"] = logs.prune(datetime.now(timezone.utc) - timedelta(days=settings.log_retention_days))
            last_prune[0] = time.monotonic()
        return totals

    def analysis():
        done = analyze_incidents(service.store, audit, get_llm_gateway(), language=settings.default_language,
                                 max_attempts=settings.auto_analyze_max_attempts)
        return {"analyzed": len(done), "llm_available": get_llm_gateway().available()}

    jobs = [every(stop, settings.watcher_poll_seconds, "collector", pods, audit, status)]
    if settings.log_scan_enabled:
        jobs.append(every(stop, settings.log_scan_seconds, "log-scanner", errors, audit, status))
    if settings.auto_analyze_enabled:
        jobs.append(every(stop, 20, "auto-analyst", analysis, audit, status))
    for job in jobs:
        job.join()


if __name__ == "__main__":
    main()
