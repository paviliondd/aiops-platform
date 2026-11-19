"""Namespace-scoped polling collector; restart-safe dedup is stored in Postgres.

Run as a separate worker: python -m app.watcher. No Kubernetes mutation authority.
"""
import json
import signal
import threading
from .clusters import KubeReader
from .config import settings
from .notifications import get_notifier
from .routes_clusters import get_registry,get_incident_store
from .incidents import IncidentService
from .deps import get_audit_service
from .outbox import drain

def main():
    stop=threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    audit=get_audit_service();service=IncidentService(get_incident_store(),audit,get_notifier())
    while not stop.is_set():
        for cfg in get_registry().clusters.values():
            for ns in cfg.namespaces:
                try: service.collect(KubeReader(cfg),ns,'event-watcher')
                except Exception:
                    audit.record('event-watcher','collector.failed',cfg.id,{'namespace':ns})
        try:drain(service.store,service.notifier,audit)
        except Exception:audit.record('notification-worker','notification.worker_failed','',{})
        stop.wait(settings.watcher_poll_seconds)

if __name__=='__main__': main()
