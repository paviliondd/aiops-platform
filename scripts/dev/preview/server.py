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
os.environ.update(AUTH_MODE="local", LOCAL_AUTH_SECRET="preview" * 8, LOCAL_ADMIN_PASSWORD=os.environ["PW"], CORS_ORIGINS="http://localhost:3000", EXECUTION_BACKEND="inline", K8S_CLUSTERS=json.dumps([cluster]))
sys.path[:0] = ["/w/apps/api", "/w/workers/sandbox-runner", *glob.glob("/w/packages/*")]

import psycopg  # noqa: E402
import uvicorn  # noqa: E402

with psycopg.connect(URL, autocommit=True) as c:
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    c.execute("CREATE EXTENSION IF NOT EXISTS vector")

from app import db, experience, main  # noqa: E402
from app.analyzer import recognise  # noqa: E402
from app.audit import AuditService, InMemoryAuditStore  # noqa: E402
from app.documents import PostgresDocuments  # noqa: E402
from app.incidents import PostgresIncidentStore, new_incident  # noqa: E402
from app.lifecycle import resolve  # noqa: E402
from app.telemetry import PostgresTelemetry  # noqa: E402

db.ensure_schema(URL)
documents, telemetry, store = PostgresDocuments(URL), PostgresTelemetry(URL), PostgresIncidentStore(URL)
now, MI = datetime.now(timezone.utc), 2**20
random.seed(4)


def incident(name, lines, at, namespace="shop"):
    log = "\n".join(f"{(at + timedelta(seconds=i)).isoformat()} {line}" for i, line in enumerate(lines))
    evidence = {"logs": {name: log}, "events": [{"reason": "BackOff", "message": "Back-off restarting failed container"}], "pod": {"metadata": {"name": f"{name}-7d9f-x2x"}},
                "owner": {"status": "available", "workload": {"kind": "Deployment", "name": name, "uid": "u"}, "gitops": []}}
    return store.record(new_incident(fingerprint=f"prod{namespace}{name}".ljust(64, "0"), cluster_id="prod", namespace=namespace, pod=f"{name}-7d9f-x2x", workload=("Deployment", name),
                                     found=["CrashLoopBackOff"], evidence=evidence, at=at.isoformat(), severity="critical"))[0]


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
incident("search", ["ERROR index shard missing on disk"], now - timedelta(hours=3))

PODS = [("orders-7d9f-x2x", "orders", .18, 190, 256), ("orders-7d9f-k8p", "orders", .12, 150, 256), ("search-5c4-aa1", "search", .32, 600, None), ("catalog-66b-qq2", "catalog", .05, 75, 256),
        ("a-very-long-worker-name-for-recommendations-6f7c9d8b5-zz9k2", "recommendations", .02, 40, 64)]
for step in range(48 * 12):
    if 40 <= step < 52: continue  # an hour without measurements must show as a gap
    rows = []
    for n, (pod, workload, cpu, memory, limit) in enumerate(PODS):
        if pod.endswith("k8p") and step < 10: continue  # this one stopped
        growth = max(0, 60 - step) * .9 if pod.endswith("x2x") else 0
        rows.append({"cluster_id": "prod", "namespace": "shop", "pod": pod, "workload": f"Deployment/{workload}", "cpu": cpu * (1 + .35 * math.sin(step / 9 + n) + .2 * random.random()),
                     "memory": (memory + growth + 6 * math.sin(step / 7)) * MI, "cpu_request": .1, "cpu_limit": .5 if limit else None, "memory_request": 128 * MI, "memory_limit": limit and limit * MI})
    telemetry.add_pod_usage(now - timedelta(minutes=5 * step), rows)
print("incident", current["id"], flush=True)
uvicorn.run(main.app, host="0.0.0.0", port=8000, log_level="warning")
