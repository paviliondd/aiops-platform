"""Namespace-scoped polling collector; restart-safe dedup is stored in Postgres.

Run as a separate worker: python -m app.watcher. No Kubernetes mutation authority.
"""
import json
import signal
import threading
from .clusters import KubeReader
from .routes_clusters import get_registry,get_incident_store
from .incidents import IncidentService
from .deps import get_audit_service

def main():
    stop=threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    audit=get_audit_service();service=IncidentService(get_incident_store(),audit)
    while not stop.is_set():
        for cfg in get_registry().clusters.values():
            for ns in cfg.namespaces:
                try: service.collect(KubeReader(cfg),ns,'event-watcher')
                except Exception:
                    audit.record('event-watcher','collector.failed',cfg.id,{'namespace':ns})
        stop.wait(15)

if __name__=='__main__': main()
