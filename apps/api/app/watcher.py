"""Background collector: detects incidents, gathers error logs, applies time-based rules and runs automatic analysis.

Run as a separate worker: python -m app.watcher. Holds no Kubernetes write credential. All state is in Postgres,
so a restart continues without duplicates.
"""
import signal
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import aws_watch, connections, correlate, digest, foresight, inventory, learning, logsources, oncall, resources, slo, traces
from .analyzer import analyze_incidents
from .clusters import CLUSTER_WIDE, EXTERNAL, ClusterError, KubeReader, namespace_directory, namespaces_of
from .config import settings
from .deps import get_audit_service, get_documents, get_llm_gateway, get_log_store, get_status_store, get_telemetry
from .incidents import LOG_SPIKE, NEW_ERROR, IncidentService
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


AT_ONCE = 6  # namespaces read at the same time per cluster


def side_by_side(work, items):
    """work(item) for several items at once, answers in order. One that hangs until its time limit holds up only itself."""
    items = list(items)
    if len(items) < 2: return [work(i) for i in items]
    with ThreadPoolExecutor(min(AT_ONCE, len(items)), thread_name_prefix="scan") as pool: return list(pool.map(work, items))


def scan_pods(service, registry, failures, reader_factory=KubeReader):
    status, active = {}, {}
    for row in service.store.active(): active.setdefault((row["cluster_id"], row["namespace"]), []).append(row)

    def cluster(cfg):
        names, reachable = namespace_directory.lookup(cfg)
        if reachable and names and cfg.discovers_namespaces:
            for (cluster_id, ns), rows in active.items():
                if cluster_id == cfg.id and ns not in names and ns != CLUSTER_WIDE: service.namespace_deleted(rows, datetime.now(timezone.utc).isoformat())

        def namespace(ns):
            try:
                service.collect(reader_factory(cfg), ns, "event-watcher", active.get((cfg.id, ns), ()))
                failures.ok((cfg.id, ns), cfg.id, {"namespace": ns})
                return 0
            except Exception as error:
                failures.failed((cfg.id, ns), cfg.id, {"namespace": ns, "code": error.code if isinstance(error, ClusterError) else type(error).__name__})
                return 1
        status[cfg.id] = {"namespaces": len(names), "failed": sum(side_by_side(namespace, names))}
    side_by_side(cluster, registry.clusters.values())
    return status


FINDING = {"new": "Error never seen before from this workload", "spike": "Known error far above its usual rate"}


def learned_incidents(service, documents, registry, found, reader_factory):
    for (cluster_id, ns, workload), findings in found.items():
        cfg = registry.clusters.get(cluster_id)
        if cluster_id != EXTERNAL and (cfg is None or not cfg.allows(ns)): continue
        spike = any(f["verdict"] == "spike" for f, _, _ in findings)
        note = [{**{k: v for k, v in f.items() if v is not None}, "meaning": FINDING[f["verdict"]], "template": row["template"]} for f, _, row in findings[:5]]
        service.log_spike(reader_factory(cfg) if cfg else None, ns, workload, sorted(((n, row) for _, n, row in findings), key=lambda x: -x[0])[:5],
                          signal=LOG_SPIKE if spike else NEW_ERROR, cluster_id=cluster_id, note=note)


def scan_logs(service, scanner, registry, threshold, reader_factory=KubeReader, documents=None):
    totals = {"containers": 0, "errors": 0, "new_patterns": 0, "unreadable": 0, "skipped": 0, "failed_namespaces": 0}

    def namespace(cfg, ns):
        try: return scanner.scan(reader_factory(cfg), ns)
        except Exception: return {"failed_namespaces": 1}
    for found in side_by_side(lambda cfg: side_by_side(lambda ns: namespace(cfg, ns), namespaces_of(cfg)), registry.clusters.values()):
        for stats in found:
            for key, value in stats.items(): totals[key] += value
    learned = None
    if documents is not None:
        result = learning.evaluate(scanner.store, documents)
        totals["mode"], totals["findings"] = result["mode"], result["findings"]
        learned_incidents(service, documents, registry, result["incidents"], reader_factory)
        if result["mode"] == "detect": learned = learning.load_settings(documents)
    for (cluster_id, ns, workload), patterns in scanner.spikes(threshold).items():
        cfg = registry.clusters.get(cluster_id)
        if cluster_id != EXTERNAL and (cfg is None or not cfg.allows(ns)): continue
        # Learned detection already judged known errors against their usual rate; the fixed threshold covers the rest.
        if learned is not None and all(learning.is_known(row, learned) for _, row in patterns): continue
        service.log_spike(reader_factory(cfg) if cfg else None, ns, workload, patterns, cluster_id=cluster_id)
    return totals


def scan_inventory(registry, documents, telemetry, failures, reader_factory=KubeReader, now=None, rates=None, service=None):
    """Measure the cluster, snapshot workloads, record what changed, sample usage and count readiness for SLOs."""
    now = now or datetime.now(timezone.utc)
    totals = {"namespaces": 0, "workloads": 0, "changes": 0, "usage_rows": 0, "failed": 0}
    for cfg in registry.clusters.values():
        usage = {}
        try:
            measured, usage = resources.collect(reader_factory(cfg), namespaces_of(cfg), rates if rates is not None else resources.Rates(), now)
            documents.put(resources.KIND, cfg.id, measured); telemetry.add_resource_usage(now, resources.samples(measured))
            # A dead node or a full disk cannot wait for the slower early-warning round.
            if service is not None and foresight.load(documents).open_incidents: foresight.open_incidents({"items": resources.incidents(cfg.id, resources.judge(measured, now=now))}, service, now, resources.HOLD)
            failures.ok(("resources", cfg.id), cfg.id, {"job": "resources"})
        except Exception as error:
            failures.failed(("resources", cfg.id), cfg.id, {"job": "resources", "code": getattr(error, "code", type(error).__name__)})
        by_namespace = {}
        for (ns, pod), found in usage.items(): by_namespace.setdefault(ns, {})[pod] = found

        def namespace(ns, cfg=cfg, by_namespace=by_namespace):
            reader, usage_rows = reader_factory(cfg), 0
            try:
                found = inventory.refresh(reader, ns, documents, telemetry, now, settings.watch_configmaps)
                failures.ok(("inventory", cfg.id, ns), cfg.id, {"namespace": ns, "job": "inventory"})
            except Exception as error:
                failures.failed(("inventory", cfg.id, ns), cfg.id, {"namespace": ns, "job": "inventory", "code": getattr(error, "code", type(error).__name__)})
                return {"failed": 1}
            try:
                rows, pods = inventory.usage_rows(reader, ns, by_namespace.get(ns))
                telemetry.add_usage(now, rows); telemetry.add_pod_usage(now, pods); usage_rows = len(rows)
            except ClusterError: pass  # neither the nodes nor metrics-server answered; the pages say that nothing was measured
            return {"namespaces": 1, "workloads": found["workloads"], "changes": found["changes"], "usage_rows": usage_rows}
        for part in side_by_side(namespace, namespaces_of(cfg)):
            for key, value in part.items(): totals[key] += value
    fresh = [s for s in inventory.snapshots(documents, {c.id: set(namespaces_of(c)) for c in registry.clusters.values()}) if s["at"] == now.isoformat()]
    if service is not None and foresight.load(documents).open_incidents: foresight.open_incidents({"items": foresight.blocked_items(fresh)}, service, now, resources.HOLD)
    slo.record_readiness(slo.load(documents), fresh, telemetry, now)
    return totals


def scan_warnings(service, registry, documents, telemetry, reader_factory=KubeReader, now=None, logs=None):
    now = now or datetime.now(timezone.utc)
    config, totals = foresight.load(documents), {"items": 0, "high": 0, "incidents": 0}
    for cfg in registry.clusters.values():
        found = inventory.snapshots(documents, {cfg.id: set(namespaces_of(cfg))})
        result = foresight.scan(reader_factory(cfg), found, telemetry, config, now, measured=documents.get(resources.KIND, cfg.id), logs=logs)
        documents.put(foresight.KIND, cfg.id, result)
        totals["items"] += len(result["items"]); totals["high"] += sum(i["level"] == "high" for i in result["items"])
        if config.open_incidents: totals["incidents"] += foresight.open_incidents(result, service, now)
    return totals


def scan_sources(sources, logs, failures):
    """One unreachable log system must not stop the others."""
    totals = {"sources": len(sources), "lines": 0, "errors": 0, "new_patterns": 0, "failed": []}
    for source in sources:
        try:
            for key, value in logsources.scan(source, logs).items(): totals[key] += value
            failures.ok(("source", source.id), source.id, {"job": "log-source"})
        except Exception as error:
            totals["failed"].append(source.id)
            status = getattr(getattr(error, "response", None), "status_code", None)
            failures.failed(("source", source.id), source.id, {"job": "log-source", "type": type(error).__name__, **({"status": status} if status else {})})
    return totals


def prune(documents, telemetry, now=None, incidents=None):
    now = now or datetime.now(timezone.utc)
    if incidents is not None and settings.incident_retention_days:
        # A lesson points at the incident it was learned from, so that one stays.
        taught = {lesson["incident_id"] for _, lesson in documents.list("lesson", 100000) if lesson.get("incident_id")}
        incidents.prune(now - timedelta(days=settings.incident_retention_days), taught)
    telemetry.prune(now - timedelta(days=settings.telemetry_retention_days))
    telemetry.prune_pod_usage(now - timedelta(hours=settings.pod_usage_hours))
    for kind, days in ((learning.KIND, 7), ("silence", 31), ("noise", 90), ("chat", 180), ("invite", 60), (inventory.KIND, 7)):
        documents.prune(kind, now - timedelta(days=days))


def every(stop, seconds, name, work, audit, status, idle=None):
    """Run work repeatedly in its own thread. One failing job never stops the others.

    With idle, work may return None when it has nothing to watch yet: it reports nothing and looks again after that many seconds."""
    def loop():
        failing = False
        while not stop.is_set():
            started = time.monotonic()
            try:
                document = work()
                if document is None and idle:
                    failing = False
                    stop.wait(min(idle, seconds)); continue
                document = document or {}
                status.beat(name, {**document, "every_seconds": seconds, "duration_ms": round((time.monotonic() - started) * 1000)})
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
    documents, telemetry = get_documents(), get_telemetry()
    service = IncidentService(get_incident_store(), audit)
    service.callers = correlate.callers(documents)

    def use_current_channels():
        notifier = get_notifier()
        if notifier.suppressor is not None: notifier.suppressor.origin_of = correlate.origin_finder(service.store, documents)
        service.notifier = notifier
    # What administrators add on the Connections page applies here within seconds, without a restart.
    connections.live.listeners.append(use_current_channels)
    try: connections.live.refresh(documents)
    except Exception as error: print(f"connections_unavailable type={type(error).__name__}", flush=True)
    use_current_channels()
    connections.live.watch(get_documents, stop)
    # Each job owns its failure log: they run in different threads.
    failures, scanner = FailureLog(audit), LogScanner(logs)
    inventory_failures, source_failures, rates = FailureLog(audit), FailureLog(audit), resources.Rates()
    last_prune = [0.0]

    def pods():
        clusters = scan_pods(service, get_registry(), failures)
        service.tick(auto_resolve_minutes=settings.auto_resolve_minutes, escalate_minutes=settings.escalate_minutes)
        paged = oncall.run(service.store, documents, service.notifier, audit, datetime.now(timezone.utc))
        drain(service.store, service.notifier, audit)
        return {"clusters": clusters, "paged": paged}

    def errors():
        totals = scan_logs(service, scanner, get_registry(), settings.log_spike_threshold, documents=documents)
        if time.monotonic() - last_prune[0] > 3600 or not last_prune[0]:
            totals["pruned"] = logs.prune(datetime.now(timezone.utc) - timedelta(days=settings.log_retention_days))
            prune(documents, telemetry, incidents=service.store)
            last_prune[0] = time.monotonic()
        return totals

    def analysis():
        done = analyze_incidents(service.store, audit, get_llm_gateway(), language=settings.default_language,
                                 max_attempts=settings.auto_analyze_max_attempts, documents=documents, telemetry=telemetry, trace_sources=traces.load_sources(settings.trace_sources))
        return {"analyzed": len(done), "llm_available": get_llm_gateway().available()}

    def reliability():
        sent = digest.run_scheduled(service.store, documents, service.notifier, audit)
        return {**slo.run(documents, get_registry(), telemetry, service), "report_sent": sent}

    def trace_check():
        tracing = traces.load_sources(settings.trace_sources)
        if not tracing: return None
        states = {s.id: traces.reachable(s) for s in tracing}
        documents.put("status", "traces", {"at": datetime.now(timezone.utc).isoformat(), "states": states})
        return {"sources": len(states), "failed": [k for k, v in states.items() if v != "available"]}

    def cloud():
        accounts = aws_watch.load_accounts(settings.aws_accounts)
        if not accounts: return None
        return aws_watch.scan(accounts, documents, telemetry, service, token_file=settings.aws_token_file, incidents=settings.aws_open_incidents)

    def outside_logs():
        sources = logsources.load_sources(settings.log_sources)
        return scan_sources(sources, logs, source_failures) if sources else None

    jobs = [every(stop, settings.watcher_poll_seconds, "collector", pods, audit, status),
            every(stop, settings.inventory_seconds, "inventory", lambda: scan_inventory(get_registry(), documents, telemetry, inventory_failures, rates=rates, service=service), audit, status),
            every(stop, 60, "reliability", reliability, audit, status),
            every(stop, settings.warning_scan_seconds, "early-warning", lambda: scan_warnings(service, get_registry(), documents, telemetry, logs=logs), audit, status),
            every(stop, 300, "traces", trace_check, audit, status, idle=30),
            every(stop, settings.aws_scan_seconds, "aws-watch", cloud, audit, status, idle=30),
            every(stop, settings.log_scan_seconds, "log-sources", outside_logs, audit, status, idle=30)]
    if settings.log_scan_enabled:
        jobs.append(every(stop, settings.log_scan_seconds, "log-scanner", errors, audit, status))
    if settings.auto_analyze_enabled:
        jobs.append(every(stop, 20, "auto-analyst", analysis, audit, status))
    for job in jobs:
        job.join()


if __name__ == "__main__":
    main()
