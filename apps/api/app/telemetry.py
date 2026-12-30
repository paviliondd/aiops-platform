"""Time-stamped records the collector writes: workload changes, container usage per hour and SLI samples."""
from __future__ import annotations

import copy
import json
import threading
from datetime import datetime, timezone

from . import db
from .logscan import bucket_of


SIZES = ("cpu_request", "cpu_limit", "memory_request", "memory_limit")
RESOURCE = ("cluster_id", "kind", "namespace", "name", "metric")


def hour_of(at: datetime) -> datetime:
    return at.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


class MemoryTelemetry:
    def __init__(self):
        self.changes_, self.usage_, self.sli_, self.pods_, self.resources_, self.lock = {}, {}, {}, {}, {}, threading.Lock()

    def add_changes(self, items):
        with self.lock:
            for item in items: self.changes_.setdefault(item["id"], copy.deepcopy(item))

    def changes(self, allowed, *, cluster_id=None, namespace=None, workload=None, since=None, until=None, limit=200):
        with self.lock:
            rows = [r for r in self.changes_.values() if r["namespace"] in allowed.get(r["cluster_id"], ())
                    and cluster_id in (None, r["cluster_id"]) and namespace in (None, r["namespace"]) and workload in (None, r["workload"])
                    and (since is None or r["at"] >= since) and (until is None or r["at"] <= until)]
        return copy.deepcopy(sorted(rows, key=lambda r: (r["at"], r["id"]), reverse=True)[:limit])

    def add_usage(self, at, rows):
        with self.lock:
            for r in rows:
                key = (r["cluster_id"], r["namespace"], r["workload"], r["container"], hour_of(at))
                now = self.usage_.setdefault(key, {"samples": 0, "cpu_sum": 0.0, "cpu_max": 0.0, "memory_max": 0.0})
                now["samples"] += 1; now["cpu_sum"] += r["cpu"]
                now["cpu_max"], now["memory_max"] = max(now["cpu_max"], r["cpu"]), max(now["memory_max"], r["memory"])

    def usage(self, allowed, since, workload=None):
        with self.lock:
            return [{"cluster_id": k[0], "namespace": k[1], "workload": k[2], "container": k[3], "hour": k[4], **v}
                    for k, v in sorted(self.usage_.items()) if k[1] in allowed.get(k[0], ()) and k[4] >= since and workload in (None, k[2])]

    def add_pod_usage(self, at, rows):
        with self.lock:
            for r in rows:
                now = self.pods_.setdefault((r["cluster_id"], r["namespace"], bucket_of(at), r["pod"]), {"samples": 0, "cpu_sum": 0.0, "cpu_max": 0.0, "memory_max": 0.0,
                                                                                                                       "network_samples": 0, "rx_sum": None, "tx_sum": None, "storage_max": None})
                now["samples"] += 1; now["cpu_sum"] += r["cpu"]
                now["cpu_max"], now["memory_max"] = max(now["cpu_max"], r["cpu"]), max(now["memory_max"], r["memory"])
                now.update({k: r[k] for k in ("workload", *SIZES)})
                if r.get("rx") is not None and r.get("tx") is not None:
                    now["network_samples"] += 1; now["rx_sum"], now["tx_sum"] = (now["rx_sum"] or 0.0) + r["rx"], (now["tx_sum"] or 0.0) + r["tx"]
                if r.get("storage") is not None: now["storage_max"] = max(now["storage_max"] or 0.0, r["storage"])

    def pod_usage(self, cluster_id, namespace, since, until=None, workload=None, pod=None):
        with self.lock:
            return [{"cluster_id": k[0], "namespace": k[1], "bucket": k[2], "pod": k[3], **v} for k, v in sorted(self.pods_.items())
                    if k[:2] == (cluster_id, namespace) and k[2] >= since and (until is None or k[2] <= until) and workload in (None, v["workload"]) and pod in (None, k[3])]

    def prune_pod_usage(self, before):
        with self.lock:
            self.pods_ = {k: v for k, v in self.pods_.items() if k[2] >= before}
            self.resources_ = {k: v for k, v in self.resources_.items() if k[5] >= before}

    def add_resource_usage(self, at, rows):
        with self.lock:
            for r in rows:
                now = self.resources_.setdefault((*(r[k] for k in RESOURCE), bucket_of(at)), {"samples": 0, "value_sum": 0.0, "value_max": 0.0, "total": None})
                now["samples"] += 1; now["value_sum"] += r["value"]; now["value_max"] = max(now["value_max"], r["value"]); now["total"] = r["total"]

    def resource_usage(self, cluster_id, since, *, kind=None, namespace=None, name=None, metric=None):
        with self.lock:
            return [{**dict(zip(RESOURCE, k)), "bucket": k[5], **v} for k, v in sorted(self.resources_.items(), key=lambda i: (i[0][5], i[0][:5]))
                    if k[0] == cluster_id and k[5] >= since and all(wanted in (None, k[i]) for i, wanted in enumerate((kind, namespace, name, metric), 1))]

    def add_sli(self, slo_id, bucket, good, total):
        with self.lock:
            now = self.sli_.setdefault((slo_id, bucket), [0.0, 0.0]); now[0] += good; now[1] += total

    def sli(self, slo_id, since):
        with self.lock:
            return [(k[1], v[0], v[1]) for k, v in sorted(self.sli_.items()) if k[0] == slo_id and k[1] >= since]

    def prune(self, before):
        with self.lock:
            self.changes_ = {k: v for k, v in self.changes_.items() if v["at"] >= before}
            self.usage_ = {k: v for k, v in self.usage_.items() if k[4] >= before}
            self.sli_ = {k: v for k, v in self.sli_.items() if k[1] >= before}


class PostgresTelemetry:
    def __init__(self, url):
        self.url = url

    def conn(self):
        db.ensure_schema(self.url)
        return db.connect(self.url)

    @staticmethod
    def scope(allowed):
        parts, params = [], []
        for cid, namespaces in sorted(allowed.items()):
            parts.append("(cluster_id=%s AND namespace=ANY(%s))"); params += [cid, list(namespaces)]
        return "(" + " OR ".join(parts) + ")" if parts else "FALSE", params

    def add_changes(self, items):
        with self.conn() as c:
            for item in items:
                extra = {k: v for k, v in item.items() if k not in ("id", "cluster_id", "namespace", "workload", "at")}
                c.execute("INSERT INTO cluster_changes (id, cluster_id, namespace, workload, at, document) VALUES (%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",
                          (item["id"], item["cluster_id"], item["namespace"], item["workload"], item["at"], json.dumps(extra)))

    def changes(self, allowed, *, cluster_id=None, namespace=None, workload=None, since=None, until=None, limit=200):
        condition, params = self.scope(allowed)
        for clause, value in (("cluster_id=%s", cluster_id), ("namespace=%s", namespace), ("workload=%s", workload), ("at>=%s", since), ("at<=%s", until)):
            if value is not None: condition += " AND " + clause; params.append(value)
        with self.conn() as c:
            rows = c.execute(f"SELECT * FROM cluster_changes WHERE {condition} ORDER BY at DESC, id DESC LIMIT %s", [*params, limit]).fetchall()
        return [{**r.pop("document"), **r} for r in rows]

    def add_usage(self, at, rows):
        with self.conn() as c:
            for r in sorted(rows, key=lambda r: (r["cluster_id"], r["namespace"], r["workload"], r["container"])):
                c.execute("INSERT INTO usage_samples AS u (cluster_id, namespace, workload, container, hour, samples, cpu_sum, cpu_max, memory_max) "
                          "VALUES (%s,%s,%s,%s,%s,1,%s,%s,%s) ON CONFLICT (cluster_id, namespace, workload, container, hour) DO UPDATE SET samples=u.samples+1, "
                          "cpu_sum=u.cpu_sum+EXCLUDED.cpu_sum, cpu_max=GREATEST(u.cpu_max, EXCLUDED.cpu_max), memory_max=GREATEST(u.memory_max, EXCLUDED.memory_max)",
                          (r["cluster_id"], r["namespace"], r["workload"], r["container"], hour_of(at), r["cpu"], r["cpu"], r["memory"]))

    def usage(self, allowed, since, workload=None):
        condition, params = self.scope(allowed)
        if workload is not None: condition += " AND workload=%s"; params = [*params, workload]
        with self.conn() as c:
            return c.execute(f"SELECT * FROM usage_samples WHERE {condition} AND hour>=%s ORDER BY cluster_id, namespace, workload, container, hour", [*params, since]).fetchall()

    def add_pod_usage(self, at, rows):
        if not rows: return
        columns = ("cluster_id", "namespace", "bucket", "pod", "workload", "samples", "cpu_sum", "cpu_max", "memory_max", "network_samples", "rx_sum", "tx_sum", "storage_max", *SIZES)
        def network(r): return (1, r["rx"], r["tx"]) if r.get("rx") is not None and r.get("tx") is not None else (0, None, None)
        values = [(r["cluster_id"], r["namespace"], bucket_of(at), r["pod"], r["workload"], 1, r["cpu"], r["cpu"], r["memory"], *network(r), r.get("storage"), *(r[k] for k in SIZES))
                  for r in sorted(rows, key=lambda r: (r["cluster_id"], r["namespace"], r["pod"]))]
        with self.conn() as c, c.cursor() as cursor:
            cursor.executemany(f"INSERT INTO pod_usage AS u ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))}) ON CONFLICT (cluster_id, namespace, bucket, pod) DO UPDATE SET "
                               "samples=u.samples+1, cpu_sum=u.cpu_sum+EXCLUDED.cpu_sum, cpu_max=GREATEST(u.cpu_max, EXCLUDED.cpu_max), memory_max=GREATEST(u.memory_max, EXCLUDED.memory_max), "
                               "network_samples=u.network_samples+EXCLUDED.network_samples, rx_sum=CASE WHEN EXCLUDED.rx_sum IS NULL THEN u.rx_sum ELSE COALESCE(u.rx_sum, 0)+EXCLUDED.rx_sum END, "
                               "tx_sum=CASE WHEN EXCLUDED.tx_sum IS NULL THEN u.tx_sum ELSE COALESCE(u.tx_sum, 0)+EXCLUDED.tx_sum END, storage_max=GREATEST(u.storage_max, EXCLUDED.storage_max), "
                               "workload=EXCLUDED.workload, " + ", ".join(f"{k}=EXCLUDED.{k}" for k in SIZES), values)

    def pod_usage(self, cluster_id, namespace, since, until=None, workload=None, pod=None):
        condition, params = "cluster_id=%s AND namespace=%s AND bucket>=%s", [cluster_id, namespace, since]
        for clause, value in (("bucket<=%s", until), ("workload=%s", workload), ("pod=%s", pod)):
            if value is not None: condition += " AND " + clause; params.append(value)
        with self.conn() as c:
            return c.execute(f"SELECT * FROM pod_usage WHERE {condition} ORDER BY bucket, pod", params).fetchall()

    def prune_pod_usage(self, before):
        with self.conn() as c:
            for table in ("pod_usage", "resource_usage"): c.execute(f"DELETE FROM {table} WHERE bucket<%s", (before,))

    def add_resource_usage(self, at, rows):
        if not rows: return
        values = [(*(r[k] for k in RESOURCE), bucket_of(at), 1, r["value"], r["value"], r["total"]) for r in sorted(rows, key=lambda r: tuple(r[k] for k in RESOURCE))]
        with self.conn() as c, c.cursor() as cursor:
            cursor.executemany(f"INSERT INTO resource_usage AS u ({', '.join(RESOURCE)}, bucket, samples, value_sum, value_max, total) VALUES ({', '.join(['%s'] * 10)}) "
                               f"ON CONFLICT ({', '.join(RESOURCE)}, bucket) DO UPDATE SET samples=u.samples+1, value_sum=u.value_sum+EXCLUDED.value_sum, "
                               "value_max=GREATEST(u.value_max, EXCLUDED.value_max), total=EXCLUDED.total", values)

    def resource_usage(self, cluster_id, since, *, kind=None, namespace=None, name=None, metric=None):
        condition, params = "cluster_id=%s AND bucket>=%s", [cluster_id, since]
        for clause, value in (("kind=%s", kind), ("namespace=%s", namespace), ("name=%s", name), ("metric=%s", metric)):
            if value is not None: condition += " AND " + clause; params.append(value)
        with self.conn() as c:
            return c.execute(f"SELECT * FROM resource_usage WHERE {condition} ORDER BY bucket, kind, namespace, name, metric", params).fetchall()

    def add_sli(self, slo_id, bucket, good, total):
        with self.conn() as c:
            c.execute("INSERT INTO sli_samples AS s (slo_id, bucket, good, total) VALUES (%s,%s,%s,%s) ON CONFLICT (slo_id, bucket) "
                      "DO UPDATE SET good=s.good+EXCLUDED.good, total=s.total+EXCLUDED.total", (slo_id, bucket, good, total))

    def sli(self, slo_id, since):
        with self.conn() as c:
            return [(r["bucket"], r["good"], r["total"]) for r in
                    c.execute("SELECT bucket, good, total FROM sli_samples WHERE slo_id=%s AND bucket>=%s ORDER BY bucket", (slo_id, since)).fetchall()]

    def prune(self, before):
        with self.conn() as c:
            for table, column in (("cluster_changes", "at"), ("usage_samples", "hour"), ("sli_samples", "bucket")):
                c.execute(f"DELETE FROM {table} WHERE {column}<%s", (before,))
