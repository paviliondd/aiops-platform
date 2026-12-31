"""The real API on a throw-away database with made-up incidents, lessons and usage. Started by scripts/dev/preview.sh only."""
import base64
import glob
import json
import math
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

URL = os.environ["DATABASE_URL"]
if "@aiops-preview-db:" not in URL: sys.exit("refusing to run: this script erases its database")
open("/tmp/ca", "w").close()
open("/tmp/token", "w").write("h." + base64.urlsafe_b64encode(json.dumps({"exp": int(time.time()) + 86400}).encode()).decode().rstrip("=") + ".s")
cluster = {"id": "prod", "display_name": "Production", "environment": "production", "server": "https://127.0.0.1:1", "ca_file": "/tmp/ca", "token_file": "/tmp/token",
           "namespaces": ["shop", "payments"], "subjects": ["*"]}
os.environ.update(AUTH_MODE="local", LOCAL_AUTH_SECRET="preview" * 8, LOCAL_ADMIN_PASSWORD=os.environ["PW"], CORS_ORIGINS="http://localhost:3000", EXECUTION_BACKEND="inline", CONNECTIONS_KEY="preview-key-" * 4, K8S_CLUSTERS=json.dumps([cluster]))
sys.path[:0] = ["/w/apps/api", "/w/workers/sandbox-runner", *glob.glob("/w/packages/*")]

import psycopg  # noqa: E402
import uvicorn  # noqa: E402

with psycopg.connect(URL, autocommit=True) as c:
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    c.execute("CREATE EXTENSION IF NOT EXISTS vector")

from app import aws_watch, collector_status, connections, db, experience, foresight, inventory, main, resources, routes_clusters, traces  # noqa: E402
from app.analyzer import recognise  # noqa: E402
from app.approvals import ApprovalService, PostgresApprovalStore  # noqa: E402
from app.clusters import KubeReader  # noqa: E402
from app.config import settings  # noqa: E402
from app.audit import AuditService, InMemoryAuditStore  # noqa: E402
from app.documents import PostgresDocuments  # noqa: E402
from app.execution import PostgresExecutionStore  # noqa: E402
from app.incidents import PostgresIncidentStore, new_incident  # noqa: E402
from app.lifecycle import resolve  # noqa: E402
from app.policy import Decision  # noqa: E402
from app.telemetry import PostgresTelemetry  # noqa: E402

db.ensure_schema(URL)
documents, telemetry, store = PostgresDocuments(URL), PostgresTelemetry(URL), PostgresIncidentStore(URL)
now, MI = datetime.now(timezone.utc), 2**20
random.seed(4)


def incident(name, lines, at, namespace="shop", kind="Deployment", found="CrashLoopBackOff"):
    log = "\n".join(f"{(at + timedelta(seconds=i)).isoformat()} {line}" for i, line in enumerate(lines))
    evidence = {"logs": {name: log}, "events": [{"reason": "BackOff", "message": "Back-off restarting failed container"}], "pod": {"metadata": {"name": f"{name}-7d9f-x2x"}},
                "owner": {"status": "available", "workload": {"kind": kind, "name": name, "uid": "u"}, "gitops": []}}
    return store.record(new_incident(fingerprint=f"prod{namespace}{name}".ljust(64, "0"), cluster_id="prod", namespace=namespace, pod=f"{name}-7d9f-x2x", workload=(kind, name),
                                     found=[found], evidence=evidence, at=at.isoformat(), severity="critical"))[0]


def explained(name, lines, days, cause, fix, category, namespace="shop", **extra):
    at = now - timedelta(days=days)
    row = incident(name, lines, at, namespace)
    lesson = experience.remember(documents, row, experience.Confirmation(root_cause=cause, fix=fix, category=category, **extra), "minh", at)
    store.mutate(row["id"], lambda d: resolve(d, "minh", fix, at + timedelta(hours=1)))
    return lesson


REFUSED = ["ERROR could not connect to orders database: connection refused (attempt 7)", "ERROR too many connections for role orders_app", "FATAL giving up after 10 attempts"]
explained("orders", REFUSED, 12, "Database orders hết kết nối vì mỗi pod mở một pool 50 kết nối", "Giảm pool xuống 10 mỗi pod và tăng max_connections lên 300", "dependency")
returned = explained("checkout", REFUSED[:1], 8, "Service orders-db trỏ sai cổng sau khi đổi chart", "Sửa targetPort về 5432", "configuration")
documents.update(experience.KIND, returned["id"], lambda d: {**d, "came_back": 1})
explained("gateway", ["ERROR x509: certificate has expired for payments gateway"], 20, "Chứng chỉ TLS của cổng thanh toán hết hạn", "Gia hạn chứng chỉ và bật tự gia hạn", "network", "payments", shared=True)
current = store.get(incident("orders", REFUSED, now - timedelta(minutes=70))["id"])
recognise(store, AuditService(InMemoryAuditStore()), current, experience.already_explained(documents, current), now - timedelta(minutes=68))
searching = incident("search", ["ERROR index shard missing on disk"], now - timedelta(minutes=26))
incident("orders-db", ["LOG checkpoint starting: time", "ERROR out of memory", "DETAIL Failed on request of size 8192"], now - timedelta(minutes=72), kind="StatefulSet", found="OOMKilled")
incident("checkout", REFUSED[:1], now - timedelta(minutes=66))
catalog = incident("catalog", ["Error: Cannot find module '/app/server.js'"], now - timedelta(hours=2))


def place(names, calls):
    return {"cluster_id": "prod", "namespace": "shop", "at": now.isoformat(), "coverage": {}, "ingresses": [{"name": "shop", "hosts": ["shop.example.com"], "services": ["web"]}],
            "services": [{"name": n, "type": "ClusterIP", "ip": None, "ports": [80], "targets": [f"{names[n]}/{n}"]} for n in names],
            "workloads": [{"kind": kind, "name": n, "replicas": 2, "ready": 0 if n in ("orders-db", "orders", "checkout") else 2, "images": {n: f"shop/{n}:1.4.2"}, "resources": {}, "gitops": [], "chart": None, "revision": "7", "changed_by": None, "labels": {}, "calls": calls.get(n, []),
                           "pods": [{"name": f"{n}-7d9f-x2x", "phase": "Running", "ready": n not in ("orders-db", "orders", "checkout"), "restarts": 9 if n in ("orders-db", "orders", "checkout") else 0, "node": "gp-node-a"}]} for n, kind in names.items()]}


documents.put(inventory.KIND, "prod/shop", place({"web": "Deployment", "orders": "Deployment", "checkout": "Deployment", "search": "Deployment", "catalog": "Deployment", "orders-db": "StatefulSet"},
                                                 {"web": ["shop/orders", "shop/checkout", "shop/search"], "orders": ["shop/orders-db"], "checkout": ["shop/orders-db"]}))


def requested(row, action, before, at, undo=None, state=None, samples=(), **outcome):
    """A change as people see it: requested by one person, approved by another, then watched minute by minute."""
    service = ApprovalService(PostgresApprovalStore(URL), AuditService(InMemoryAuditStore()), policy=lambda _: Decision(True, []), clock=lambda: at)
    binding = {"cluster_id": "prod", "incident_id": row["id"], "snapshot": before, "target": {"uid": "u"}, "preview": None, **({"rollback": {"action": undo, "window_minutes": 10}} if undo else {})}
    a = service.create(requested_by="lan", role="operator", environment="staging", actions=[action], binding=binding)
    if not state: return
    service.approve(a.id, user="minh", role="approver")
    service.consume_bound(a.id, user="minh", role="approver", expected_hash=a.action_hash)
    PostgresExecutionStore(URL).claim(a.id, {"approval_id": a.id, "cluster_id": "prod", "state": state, "claimed_at": at.isoformat(), "snapshot": before,
        "watch": [{"at": (at + timedelta(minutes=i + 1)).isoformat(), "state": s, "reasons": ["not_ready"] if s == "progressing" else ["CrashLoopBackOff"] if s == "broken" else [], "metrics": "unavailable"} for i, s in enumerate(samples)], **outcome})


def scale(name, n): return {"type": "scale", "kind": "Deployment", "namespace": "shop", "name": name, "replicas": n}


def memory(name, size): return {"type": "patch_resource", "kind": "Deployment", "namespace": "shop", "name": name, "patch": {"spec": {"template": {"spec": {"containers": [{"name": name, "resources": {"limits": {"memory": size}}}]}}}}}


requested(searching, scale("search", 4), {"replicas": 2}, now - timedelta(minutes=5), scale("search", 2), "succeeded", ["progressing", "progressing", "healthy", "healthy"])
requested(catalog, {"type": "rollout_undo", "kind": "Deployment", "namespace": "shop", "name": "catalog", "to_revision": 6}, {"replicas": 2}, now - timedelta(minutes=95), None, "succeeded", ["progressing", *["healthy"] * 9],
          recovery={"verdict": "healthy", "at": now.isoformat(), "reasons": [], "basis": "workload"})
requested(current, memory("orders", "512Mi"), {"replicas": 2, "resources": [{"name": "orders", "resources": {"limits": {"memory": "256Mi"}}}]}, now - timedelta(minutes=40), memory("orders", "256Mi"), "succeeded", ["progressing", "broken", "broken", "broken"],
          recovery={"verdict": "degraded", "at": now.isoformat(), "reasons": ["CrashLoopBackOff"], "basis": "workload"}, rollback={"state": "succeeded", "automatic": True})
requested(current, scale("orders", 3), {"replicas": 2}, now - timedelta(minutes=1), scale("orders", 2))

PODS = [("orders-7d9f-x2x", "orders", .18, 190, 256), ("orders-7d9f-k8p", "orders", .12, 150, 256), ("search-5c4-aa1", "search", .32, 600, None), ("catalog-66b-qq2", "catalog", .05, 75, 256),
        ("a-very-long-worker-name-for-recommendations-6f7c9d8b5-zz9k2", "recommendations", .02, 40, 64)]
for step in range(48 * 12):
    if 40 <= step < 52: continue  # an hour without measurements must show as a gap
    rows = []
    for n, (pod, workload, cpu, memory, limit) in enumerate(PODS):
        if pod.endswith("k8p") and step < 10: continue  # this one stopped
        growth = max(0, 60 - step) * .9 if pod.endswith("x2x") else 0
        rows.append({"cluster_id": "prod", "namespace": "shop", "pod": pod, "workload": f"Deployment/{workload}", "cpu": cpu * (1 + .35 * math.sin(step / 9 + n) + .2 * random.random()),
                     "memory": (memory + growth + 6 * math.sin(step / 7)) * MI, "cpu_request": .1, "cpu_limit": .5 if limit else None, "memory_request": 128 * MI, "memory_limit": limit and limit * MI,
                     "rx": 40000 * cpu * (2 + math.sin(step / 5 + n)) * 5, "tx": 9000 * (2 + math.cos(step / 8 + n)), "storage": 12.5 * MI * (n + 1)})
    telemetry.add_pod_usage(now - timedelta(minutes=5 * step), rows)
GI = 2**30
SIZES = {"gp-node-a": (8, 32, 200, .46, .71, 86.5, True), "gp-node-b": (8, 32, 200, .31, .52, 44, True), "gpu-node-1": (16, 64, 500, .12, .28, 31, True), "ip-10-0-3-117.ap-southeast-1.compute.internal": (4, 16, 100, None, None, None, False)}


def machine(name, cpu, memory, disk, c, m, d, ready):
    def part(used, total, asked): return {"used": used and used * total, "total": total, "percent": used and round(used * 100, 1), "allocatable": total * .95, "requested": total * asked, "waiting": used and round(used * 9, 1)}
    return {"name": name, "ready": ready, "since": (now - timedelta(minutes=3)).isoformat(), "pressures": [], "cordoned": name.endswith("b"), "roles": ["control-plane"] if name.endswith("-a") else [], "zone": "ap-southeast-1a", "machine": "m6i.2xlarge", "created_at": None,
            "version": "v1.37.0", "os": "Ubuntu 24.04.1 LTS", "kernel": "6.8.0-1021-aws", "architecture": "amd64", "runtime": "containerd://2.3.4", "source": "kubelet" if ready else None, "cpu": part(c, cpu, .6), "memory": {**part(m, memory * GI, .7), "swap": 0},
            "disk": {"used": d and d / 100 * disk * GI, "total": disk * GI if d else None, "percent": d, "inodes_percent": d and 17.3, "waiting": .4}, "image_disk": None, "network": {"rx": 2.4e6 if ready else None, "tx": 9.1e5 if ready else None},
            "pids": {"used": 1467, "total": 78885, "percent": 1.9}, "pods": {"used": 41, "total": 110, "percent": 37.3}, "gpus": [{"name": "nvidia.com/gpu", "total": 2, "allocatable": 2, "used": 1}] if name.startswith("gpu") else []}


def volume(name, namespace, size, percent, by, phase="Bound", kind="gp3"):
    return {"namespace": namespace, "name": name, "phase": phase, "class": kind, "modes": ["ReadWriteOnce"], "size": size * GI, "used": percent and percent / 100 * size * GI, "total": size * GI if percent else None, "percent": percent, "inodes_percent": percent and 3.1, "created_at": (now - timedelta(days=9)).isoformat(), "used_by": by}


def space(name, pods, cpu, memory, **extra):
    return {"name": name, "pods": pods, "pending": 0, "failed": 0, "restarts": 0, "cpu": cpu, "memory": memory * GI, "cpu_requested": cpu * 2.2, "memory_requested": memory * 1.4 * GI, "rx": 81000.0, "tx": 32000.0, "storage": 220 * MI, "volumes": 2, "volume_size": 150 * GI, **extra}


def job(name, kind="CronJob", failed=False, reason=None, schedule="30 2 * * *"):
    return {"namespace": "payments", "kind": kind, "name": name, "schedule": schedule, "suspended": False, "active": 0, "last_run": (now - timedelta(hours=7)).isoformat(), "last_success": (now - timedelta(hours=31 if failed else 7)).isoformat(), "failed": failed, "reason": reason}


measured = {"cluster_id": "prod", "at": now.isoformat(), "coverage": {"nodes": "available", "stats": "partial", "volumes": "available"}, "nodes": [machine(k, *v) for k, v in SIZES.items()],
            "namespaces": [space("shop", 12, 1.4, 5.2, pending=1, restarts=37), space("payments", 5, .3, 1.8, failed=1)],
            "volumes": [volume("orders-db-data-0", "shop", 100, 83.4, ["StatefulSet/orders-db"]), volume("ledger-data-0", "payments", 50, 22, ["StatefulSet/ledger"]), volume("old-export", "shop", 20, None, []), volume("reports", "payments", 20, None, ["Deployment/reports"], "Pending")],
            "quotas": [{"namespace": "shop", "name": "team-shop", "resource": r, "used": u, "total": t, "percent": round(u / t * 100, 1)} for r, u, t in (("requests.cpu", 7.4, 8.0), ("requests.memory", 11 * GI, 24 * GI), ("pods", 12, 60))],
            "jobs": [job("ledger-close", failed=True, reason="BackoffLimitExceeded"), job("nightly-backup")]}
documents.put(resources.KIND, "prod", measured)
for step in range(48 * 12):
    if 40 <= step < 52: continue
    rows = resources.samples(measured)
    for r in rows:
        if r["metric"] == "disk": r["value"] -= r["total"] * step / 288 * (.025 if r["name"] in ("gp-node-a", "orders-db-data-0") else .001)
        else: r["value"] *= 1 + .25 * math.sin(step / 11 + len(r["name"])) + .08 * random.random()
    telemetry.add_resource_usage(now - timedelta(minutes=5 * step), rows)


class SampleCluster(KubeReader):
    """The live pages read from here, because the preview has no cluster."""
    BAD = ("orders", "checkout")

    def workloads(self, ns, kind):
        if ns != "shop" or kind != "Deployment": return []
        return [{"metadata": {"name": n, "namespace": ns, "uid": n, "generation": 4, "creationTimestamp": (now - timedelta(days=40)).isoformat()},
                 "spec": {"replicas": 2, "selector": {"matchLabels": {"app": n}}, "template": {"spec": {"containers": [{"name": n, "image": f"shop/{n}:1.4.2", "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}, "limits": {"memory": "256Mi"}}}]}}},
                 "status": {"observedGeneration": 4, "replicas": 2, "updatedReplicas": 2, "readyReplicas": 0 if n in self.BAD else 2, "availableReplicas": 0 if n in self.BAD else 2}} for n in ("web", "orders", "checkout", "search", "catalog")]

    def workload(self, ns, kind, name): return next(w for w in self.workloads(ns, kind) if w["metadata"]["name"] == name)

    def replicasets(self, ns):
        return [{"metadata": {"name": f"{w['metadata']['name']}-7d9f", "uid": f"{w['metadata']['name']}-rs", "annotations": {"deployment.kubernetes.io/revision": "4"}, "creationTimestamp": (now - timedelta(days=2)).isoformat(),
                              "ownerReferences": [{"kind": "Deployment", "uid": w["metadata"]["uid"], "name": w["metadata"]["name"], "controller": True}]}, "spec": {**w["spec"]}, "status": w["status"]} for w in self.workloads(ns, "Deployment")]

    def pods(self, ns):
        return [{"metadata": {"name": f"{n}-7d9f-{s}", "uid": f"{n}-{s}", "ownerReferences": [{"kind": "ReplicaSet", "uid": f"{n}-rs", "name": f"{n}-7d9f", "controller": True}]}, "spec": {"containers": [{"name": n, "image": f"shop/{n}:1.4.2"}]},
                 "status": {"phase": "Running", "containerStatuses": [{"name": n, "ready": n not in self.BAD, "restartCount": 9 if n in self.BAD else 0, "state": {"waiting": {"reason": "CrashLoopBackOff"}} if n in self.BAD else {"running": {}}}]}}
                for n in ("web", "orders", "checkout", "search", "catalog") for s in ("x2x", "k8m")] if ns == "shop" else []

    def logs(self, ns, name, container, previous=False): return "\n".join(REFUSED if container in self.BAD else ["INFO listening on :8080", "INFO GET /healthz 200"])


routes_clusters.KubeReader = SampleCluster

# What cannot be read, an AWS account next to the cluster, warnings from comparisons, and the way of failed requests.
snap = documents.get(inventory.KIND, "prod/shop")
documents.put(inventory.KIND, "prod/shop", {**snap, "coverage": {"services": "available", "ingresses": "available", "autoscalers": "kubernetes_request_denied", "configmaps": "available"}})
documents.put(resources.KIND, "prod", {**measured, "coverage": {"nodes": "available", "stats": "partial", "stats_reason": "node_unreachable", "volumes": "available", "quotas": "available", "jobs": "kubernetes_request_denied"}})
ACCOUNT = {"id": "production", "account_id": "111122223333", "regions": ["ap-southeast-1", "us-east-1"], "role_arn": "arn:aws:iam::111122223333:role/aiops-reader"}
settings.aws_accounts, settings.trace_sources = json.dumps([ACCOUNT]), json.dumps([{"id": "tempo", "type": "tempo", "url": "http://tempo.monitoring.svc:3200"}])
documents.put("status", "traces", {"at": now.isoformat(), "states": {"tempo": "available"}})


def aws(kind, key, state, name=None, **facts): return {"type": kind, "id": key, "region": "ap-southeast-1", "name": name or key, "state": state, "links": [], "facts": facts}


def trouble(rule, level, r, **facts): return {"id": rule, "rule": rule, "level": level, "type": r["type"], "resource": r["id"], "name": r["name"], "region": r["region"], "breaks": level == "high", "facts": facts}


THINGS = [aws("ec2", "i-0a1b2c3d4e5f60718", "running", "worker-1", size="m7g.large", public=True), aws("eks", "shop", "active"), aws("load_balancer", "shop-web", "active", public=True), aws("rds", "orders", "storage-full", size="db.r7g.large", engine="postgres 16.4"),
          aws("target_group", "shop-web-8080", "unhealthy"), aws("volume", "vol-0f9e8d7c6b5a43210", "available", size_gb=200)]
documents.put(aws_watch.KIND, "production", {"id": "production", "account_id": "111122223333", "at": now.isoformat(), "read_at": now.isoformat(), "error": None, "truncated": False, "resources": THINGS,
    "coverage": {f"{r}/{p}": "aws_access_denied" if p == "changes" and r == "us-east-1" else "available" for r in ACCOUNT["regions"] for p in aws_watch.PARTS},
    "findings": [trouble("database_down", "high", THINGS[3], state="storage-full"), trouble("targets_all_down", "high", THINGS[4], unhealthy=2), trouble("open_to_internet", "high", THINGS[0], ports="22 (SSH)"),
                 {**trouble("database_no_backup", "medium", THINGS[3]), "stale_since": (now - timedelta(hours=3)).isoformat()}, trouble("volume_unused", "low", THINGS[5], size_gb=200)]})
telemetry.add_changes([{"id": f"aws{i}", "cluster_id": "aws:production", "namespace": "ap-southeast-1", "workload": w, "change": "aws", "at": now - timedelta(minutes=m), "by": "deploy-bot", "touched": [w.split("/")[1]],
                        "details": [{"field": "event", "container": None, "before": None, "after": e}]} for i, (w, m, e) in enumerate((("ec2/i-0a1b2c3d4e5f60718", 74, "ModifyInstanceAttribute"), ("rds/orders", 300, "ModifyDBInstance")))])
telemetry.add_changes([{"id": f"lead{i}", "cluster_id": "prod", "namespace": "shop", "workload": w, "change": c, "at": now - timedelta(minutes=m), "by": "minh", "details": [{"field": f, "container": n, "before": b, "after": a}]} for i, (w, c, m, f, n, b, a) in enumerate((
    ("StatefulSet/orders-db", "resources", 77, "limits.memory", "orders-db", "512Mi", "256Mi"), ("Deployment/web", "image", 80, "image", "web", "shop/web:1.4.1", "shop/web:1.4.2")))])
documents.put(foresight.KIND, "prod", {"cluster_id": "prod", "at": now.isoformat(), "version": "v1.37.0", "unreachable_hosts": [], "coverage": {"volumes": "available", "deprecated_api": "prometheus_not_configured", "certificates": "not_installed"}, "items": [
    foresight._item("pod_differs", "medium", ("prod", "shop"), "search-5c4-aa1", None, pod="search-5c4-aa1", metric="memory", own="1.4Gi", usual="420Mi", twins=3),
    foresight._item("release_heavier", "medium", ("prod", "shop"), "Deployment/catalog", None, metric="cpu", before="0.21", after="0.48", hours=3.2),
    foresight._item("release_errors", "medium", ("prod", "shop"), "Deployment/checkout", None, before=1.2, after=64.0, hours=1.1)]})


def failed_request(n, *path, operation="INSERT orders", message="connection refused"):
    return {"id": f"{n:032x}", "at": (now - timedelta(minutes=70 - n)).isoformat(), "entry": "POST /checkout", "entry_service": path[0], "duration_ms": 312.0, "broke_in": path[-1], "operation": operation, "message": message,
            "path": list(path), "spans": 14, "link": "https://grafana.example.com/explore"}


FAILED = [failed_request(i, "web", "checkout", "orders", "orders-db") for i in range(3)]
traces.around = lambda row, *_: {"state": "ready", "source": "tempo", "items": FAILED, "read": 3, "broke_in": [{"service": "orders-db", "operation": "INSERT orders", "count": 3}]} if row["workload"]["name"] == "orders" else {"state": "ready", "items": [], "broke_in": []}

# Connections, people and a stack, saved the way the interface saves them. Every credential is made up.
from app.auth import get_local_auth  # noqa: E402
fake = "0123456789abcdefghij"
for kind, name, given, code in (
        ("slack", "", {"webhook_url": "https://hooks.slack.com/services/T0000/B0000/" + fake}, "available"),
        ("prometheus", "", {"cluster_id": "prod", "url": "http://prometheus-server.monitoring.svc"}, "available"),
        ("loki", "main", {"url": "http://loki.monitoring.svc:3100"}, "connection_unreachable"),
        ("openai", "", {"model": "gpt-5-mini", "api_key": "sk-" + fake}, "available"),
        ("aws_deploy", "main", {"account_id": "111122223333", "region": "ap-southeast-1", "role_arn": "arn:aws:iam::111122223333:role/aiops-deployer", "prefix": "tf", "access_key_id": "AKIAIOSFODNN7EXAMPLE", "secret_access_key": fake * 2}, "available")):
    connections.save(documents, kind, name, given, True, "admin", ("prod",))
    key = connections.key_of(connections.KINDS[kind], given.get("cluster_id") or name)
    documents.update(connections.KIND, key, lambda d, code=code: {**d, "test": {"at": (now - timedelta(minutes=4)).isoformat(), "code": code}})
for team, label, places in (("cua-hang", "Cửa hàng", ["shop"]), ("thanh-toan", "Thanh toán", ["payments"])): documents.put("team", team, {"id": team, "name": label, "description": "", "scopes": {"prod": places}})
people, password = get_local_auth(), "Preview-" + os.environ["PW"]
people.bootstrap("admin", os.environ["PW"])
for username, label, role, teams in (("minh", "Minh Trần", "admin", None), ("lan", "Lan Phạm", "operator", ["cua-hang"]), ("quan", "Quân Lê", "approver", ["cua-hang", "thanh-toan"])): people.create(username, password, role, teams=teams, display_name=label)
people.request("hoa", password, "Hoa Nguyễn", "Nhóm thanh toán, cần xem log của payments.")
documents.put("settings", "registration", {"enabled": True})
collector_status.PostgresStatusStore(URL).beat("provisioner", {"every_seconds": 10**6, "terraform": "1.14.9"})
plan = {"sha256": "a" * 64, "at": now.isoformat(), "counts": {"create": 4, "update": 1, "replace": 0, "delete": 0}, "changes": [{"address": a, "type": a.split(".")[0], "action": v} for a, v in
        (("aws_sqs_queue.main", "create"), ("aws_sqs_queue.dead", "create"), ("aws_cloudwatch_metric_alarm.oldest", "create"), ("aws_iam_policy.sender", "create"), ("aws_s3_bucket.archive", "update"))]}
stack = {"environment": "staging", "connection": "aws_deploy:main", "account_id": "111122223333", "region": "ap-southeast-1", "operation": "create", "requested_by": "admin", "created_by": "admin", "created_at": now.isoformat(), "updated_at": now.isoformat(),
         "resources": 0, "approval_id": None, "error": None, "progress": None, "outputs": {}, "request": "", "digest": "b" * 64, "files": {}, "history": []}
documents.put("stack", "tf-orders", {**stack, "name": "tf-orders", "status": "planned", "plan": plan, "resources": 1})
documents.put("stack", "tf-images", {**stack, "name": "tf-images", "status": "applied", "plan": plan, "resources": 6, "outputs": {"bucket": "tf-images-111122223333"}})
print("incident", current["id"], flush=True)
uvicorn.run(main.app, host="0.0.0.0", port=8000, log_level="warning")
