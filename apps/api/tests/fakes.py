"""Shared fakes for the learned detection, inventory, reliability and response tests."""
import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import deps, main
from app.audit import AuditService, InMemoryAuditStore
from app.clusters import ClusterError, KubeReader, Registry
from app.documents import MemoryDocuments, PostgresDocuments
from app.incidents import IncidentService, new_incident
from app.notifications import Notifier, get_notifier
from app.routes_clusters import get_incident_store, get_registry
from app.telemetry import MemoryTelemetry, PostgresTelemetry

from .conftest import TEST_DB_URL
from .helpers import bearer, make_token
from .test_clusters import config

NOW = datetime(2026, 12, 1, 8, 0, 30, tzinfo=timezone.utc)


def registry_for(*cfgs):
    return SimpleNamespace(clusters={c.id: c for c in cfgs}, get=lambda key, user: Registry.get(SimpleNamespace(clusters={c.id: c for c in cfgs}), key, user))


def deployment(name="web", image="shop/web:1", replicas=2, ready=2, resources=None, by="helm", labels=None, revision="1"):
    template = {"metadata": {"labels": labels or {"app": name}}, "spec": {"containers": [{"name": name, "image": image, "resources": resources or {}}]}}
    return {"apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {"name": name, "namespace": "shop", "uid": name, "annotations": {"deployment.kubernetes.io/revision": revision},
                         "managedFields": [{"manager": by, "operation": "Update", "apiVersion": "apps/v1", "time": "2026-12-01T07:00:00Z", "fieldsType": "FieldsV1", "fieldsV1": {}}]},
            "spec": {"replicas": replicas, "selector": {"matchLabels": labels or {"app": name}}, "template": template},
            "status": {"replicas": replicas, "readyReplicas": ready}}


class Cluster:
    """A namespace that answers the reads the inventory needs. Missing optional APIs answer like a cluster without them."""

    def __init__(self, cfg):
        self.cfg, self.deployments, self.podlist, self.extra, self.configmaps, self.gitversion = cfg, [deployment()], [], {}, {}, "v1.35.2"

    def __call__(self, cfg): return self
    def namespace(self, ns):
        if not self.cfg.allows(ns): raise ClusterError("namespace_forbidden", 403)
    def workloads(self, ns, kind): return copy.deepcopy(self.deployments) if kind == "Deployment" else []
    def pods(self, ns): return copy.deepcopy(self.podlist)
    def optional(self, ns, what):
        if what not in self.extra: raise ClusterError("kubernetes_unavailable", 502)
        return copy.deepcopy(self.extra[what])
    def configmap_versions(self, ns): return dict(self.configmaps)
    def version(self): return self.gitversion
    def pod(self, ns, name): raise ClusterError("kubernetes_unavailable", 502)
    def events(self, ns, uid): return []
    def logs(self, *a): return "password=hunter2-secret last line"


@pytest.fixture
def cluster(tmp_path): return Cluster(config(tmp_path))


@pytest.fixture
def documents(backend): return MemoryDocuments() if backend == "memory" else PostgresDocuments(TEST_DB_URL)


@pytest.fixture
def telemetry(backend): return MemoryTelemetry() if backend == "memory" else PostgresTelemetry(TEST_DB_URL)


class Recorder:
    """Collects outgoing messages instead of sending them."""

    def __init__(self): self.calls = []
    def __call__(self, url, payload, headers=None): self.calls.append((url, payload, headers))


CONTACT_ENV = {"TELEGRAM_BOT_TOKEN": "1:abc", "TELEGRAM_CHAT_ID": "-100"}


def notifier(documents, channels=("telegram",), env=None, outbox=True, **extra):
    from app.noise import Suppressor
    record = Recorder()
    kinds = ("lark", "discord", "viber", "webhook", "pagerduty", "incidentio", "servicenow", "twilio")
    n = Notifier([{"type": c} for c in channels], True, {**CONTACT_ENV, **(env or {})}, post=record, outbox_enabled=outbox, providers={k: record for k in kinds},
                 contacts=lambda name: documents.get("contact", name), templates=lambda: documents.get("settings", "templates", {}),
                 suppressor=Suppressor(documents, extra.pop("now", lambda: datetime.now(timezone.utc))), **extra)
    return n, record


def problem(name="web", severity="critical", at=None, cluster_id="local", namespace="shop", signal="CrashLoopBackOff"):
    from aiops_actions import content_hash
    from app.workloads import workload_key
    return new_incident(fingerprint=content_hash(workload_key(cluster_id, namespace, "Deployment", name)), cluster_id=cluster_id, namespace=namespace, pod=name + "-1",
                        workload=("Deployment", name), found=[signal], evidence={"pod": {"metadata": {"name": name + "-1", "uid": name}}, "events": [], "logs": {}},
                        at=(at or datetime.now(timezone.utc)).isoformat(), severity=severity)


def service(store, notify=None): return IncidentService(store, AuditService(InMemoryAuditStore()), notify)


def api(cfg, store, notify=None):
    main.app.dependency_overrides[get_registry] = lambda: registry_for(cfg)
    main.app.dependency_overrides[get_incident_store] = lambda: store
    main.app.dependency_overrides[get_notifier] = lambda: notify or Notifier([])
    return TestClient(main.app)


def used(what): return main.app.dependency_overrides[getattr(deps, what)]()


def auth(role="viewer", name="tester"): return bearer(make_token([role], username=name))
