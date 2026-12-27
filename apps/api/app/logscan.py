"""Collect error lines from running workloads and group them into patterns.

Only lines that look like errors are kept, after scrubbing. Numbers, ids and addresses are replaced by
placeholders so that repeats of one problem become one pattern with a count instead of thousands of rows.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime, timedelta, timezone

from aiops_scrubber import scrub_text

from . import db
from .clusters import ClusterError
from .workloads import workload_of

TIMESTAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})) ?(.*)$")
FATAL = re.compile(r"\b(FATAL|CRITICAL|EMERG(?:ENCY)?|PANIC|panic:|OutOfMemoryError|segmentation fault|(?-i:NGHIÊM TRỌNG))\b|\"(?:level|severity)\"\s*:\s*\"(?:fatal|critical|panic)\"|\blevel=(?:fatal|panic|critical)\b", re.I)
ERROR = re.compile(r"\b(ERROR|ERR|SEVERE|(?-i:LỖI)|Exception|Traceback|Unhandled)\b|\w+(?:Error|Exception)\b:|\"(?:level|severity)\"\s*:\s*\"(?:error|err)\"|\blevel=(?:error|err)\b|\s5\d\d\s+\d+\s*(?:\"|$)")
# "0 errors", "error=null" and debug/info lines that merely mention the word are not failures.
BENIGN = re.compile(r"\b(?:0|no|without) errors?\b|\berrors?[\"']?\s*[=:]\s*(?:0|null|none|nil|false|\"\")(?:\W|$)|\"(?:level|severity)\"\s*:\s*\"(?:info|debug|trace)\"|\blevel=(?:info|debug|trace)\b", re.I)
CONTINUATION = re.compile(r"^(?:\s+|at |Caused by|\.\.\. \d+ more|File \"|[A-Za-z_.]+(?:Error|Exception)\b)")

MASKS = (
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<uuid>"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<time>"),
    (re.compile(r"\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\b"), "<time>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<ip>"),
    (re.compile(r"\b0x[0-9a-f]+\b|\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8,}\b", re.I), "<hex>"),
    (re.compile(r"(?<![A-Za-z])\d+(?:\.\d+)?"), "<n>"),
)
MAX_LINE = 1000
MAX_SAMPLE = 3000


def utcnow():
    return datetime.now(timezone.utc)


def parse_time(value: str):
    # Kubernetes sends nanoseconds; datetime keeps microseconds.
    value = re.sub(r"(\.\d{6})\d+", r"\1", value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def severity(line: str) -> str | None:
    if FATAL.search(line):
        return "fatal"
    if ERROR.search(line) and not BENIGN.search(line):
        return "error"
    return None


def template(line: str) -> str:
    text = line[:MAX_LINE]
    for pattern, mask in MASKS:
        text = pattern.sub(mask, text)
    return re.sub(r"\s+", " ", text).strip()[:400]


def pattern_id(cluster, namespace, workload, container, text):
    return hashlib.sha256(json.dumps([cluster, namespace, workload, container, text]).encode()).hexdigest()[:32]


def extract(raw: str, after: datetime | None = None):
    """Yield (time, severity, first line, sample) for each error, folding stack traces into one entry."""
    current = None
    for full in raw.splitlines():
        match = TIMESTAMP.match(full)
        if not match:
            continue
        at, line = parse_time(match.group(1)), match.group(2)
        if at is None or (after is not None and at <= after):
            continue
        if current and CONTINUATION.match(line) and at - current[0] <= timedelta(seconds=2) and len(current[3]) < 40:
            current[3].append(line[:MAX_LINE])
            # "Traceback" alone says nothing; the exception line at the end names the problem.
            if current[2].startswith("Traceback") and re.match(r"[A-Za-z_.]+(?:Error|Exception|Interrupt|Exit)\b", line):
                current[2] = line[:MAX_LINE]
            continue
        if current:
            yield current[0], current[1], current[2], "\n".join(current[3])[:MAX_SAMPLE]
            current = None
        level = severity(line)
        if level:
            current = [at, level, line[:MAX_LINE], [line[:MAX_LINE]]]
    if current:
        yield current[0], current[1], current[2], "\n".join(current[3])[:MAX_SAMPLE]


def newest(raw: str):
    times = [parse_time(m.group(1)) for m in map(TIMESTAMP.match, raw.splitlines()) if m]
    return max((t for t in times if t), default=None)


def bucket_of(at: datetime) -> datetime:
    return at.astimezone(timezone.utc).replace(minute=at.minute - at.minute % 5, second=0, microsecond=0)


def add_line(groups, cluster_id, namespace, workload, container, pod, at, level, line, sample):
    """Count one error line in its pattern. Text is scrubbed here, so nothing unscrubbed can reach a store."""
    text = template(scrub_text(line))
    pid = pattern_id(cluster_id, namespace, workload, container, text)
    entry = groups.setdefault(pid, {"id": pid, "cluster_id": cluster_id, "namespace": namespace, "workload": workload, "container": container,
                                    "severity": level, "template": text, "sample": "", "pod": pod, "total": 0,
                                    "first_seen": at, "last_seen": at, "buckets": {}})
    entry["total"] += 1
    entry["last_seen"], entry["sample"] = at, scrub_text(sample)
    if level == "fatal": entry["severity"] = "fatal"
    entry["buckets"][bucket_of(at)] = entry["buckets"].get(bucket_of(at), 0) + 1


class MemoryLogStore:
    def __init__(self):
        self.patterns, self.buckets, self.cursors, self.lock = {}, {}, {}, threading.RLock()

    def cursor(self, key):
        with self.lock:
            return self.cursors.get(key)

    def save(self, cursor_key, cursor_at, entries):
        """Store pattern counts and move the cursor together, so a crash never counts a line twice."""
        created = []
        with self.lock:
            for e in entries:
                row = self.patterns.get(e["id"])
                if row is None:
                    self.patterns[e["id"]] = {**{k: v for k, v in e.items() if k != "buckets"}, "muted": False, "analysis": None, "known": None}
                    created.append(e["id"])
                else:
                    row.update(total=row["total"] + e["total"], last_seen=max(row["last_seen"], e["last_seen"]), sample=e["sample"], pod=e["pod"])
                    if e["severity"] == "fatal": row["severity"] = "fatal"
                for at, count in e["buckets"].items():
                    self.buckets[e["id"], at] = self.buckets.get((e["id"], at), 0) + count
            if cursor_at is not None:
                self.cursors[cursor_key] = max(cursor_at, self.cursors.get(cursor_key, cursor_at))
        return created

    def get(self, key):
        with self.lock:
            row = self.patterns.get(key)
            return dict(row) if row else None

    def search(self, allowed, *, cluster_id=None, namespace=None, workload=None, severity=None, q="", since=None, muted=False, limit=50, offset=0):
        with self.lock:
            rows = [dict(r) for r in self.patterns.values()
                    if r["namespace"] in allowed.get(r["cluster_id"], ()) and (cluster_id is None or r["cluster_id"] == cluster_id)
                    and (namespace is None or r["namespace"] == namespace) and (workload is None or r["workload"] == workload)
                    and (severity is None or r["severity"] == severity) and (since is None or r["last_seen"] >= since)
                    and r["muted"] == muted and q.casefold() in (r["template"] + " " + r["workload"]).casefold()]
        rows.sort(key=lambda r: (r["last_seen"], r["id"]), reverse=True)
        return rows[offset:offset + limit], len(rows)

    def series(self, keys, since):
        with self.lock:
            out = {k: [] for k in keys}
            for (key, at), count in sorted(self.buckets.items(), key=lambda x: x[0][1]):
                if key in out and at >= since: out[key].append((at, count))
            return out

    def recent_counts(self, since):
        """(pattern row, count since) for patterns that are not muted."""
        with self.lock:
            totals = {}
            for (key, at), count in self.buckets.items():
                if at >= since: totals[key] = totals.get(key, 0) + count
            return [(dict(self.patterns[k]), n) for k, n in totals.items() if not self.patterns[k]["muted"]]

    def set_muted(self, key, value):
        with self.lock:
            if key not in self.patterns: return False
            self.patterns[key]["muted"] = value
            return True

    def set_known(self, key, value):
        with self.lock:
            if key in self.patterns: self.patterns[key]["known"] = value

    def set_analysis(self, key, analysis):
        with self.lock:
            if key in self.patterns: self.patterns[key]["analysis"] = analysis

    def prune(self, before):
        with self.lock:
            gone = [k for k, r in self.patterns.items() if r["last_seen"] < before]
            for k in gone: del self.patterns[k]
            self.buckets = {k: v for k, v in self.buckets.items() if k[0] in self.patterns and k[1] >= before}
            self.cursors = {k: v for k, v in self.cursors.items() if v >= before}
            return len(gone)


class PostgresLogStore:
    COLUMNS = "id, cluster_id, namespace, workload, container, severity, template, sample, pod, total, first_seen, last_seen, muted, analysis, known"

    def __init__(self, url):
        self.url = url

    def conn(self):
        db.ensure_schema(self.url)
        return db.connect(self.url)

    def cursor(self, key):
        with self.conn() as c:
            row = c.execute("SELECT at FROM log_cursors WHERE id=%s", (key,)).fetchone()
            return row["at"] if row else None

    def save(self, cursor_key, cursor_at, entries):
        created = []
        with self.conn() as c:
            for e in sorted(entries, key=lambda item: item["id"]):
                row = c.execute(
                    "INSERT INTO error_patterns (id, cluster_id, namespace, workload, container, severity, template, sample, pod, total, first_seen, last_seen) "
                    "VALUES (%(id)s,%(cluster_id)s,%(namespace)s,%(workload)s,%(container)s,%(severity)s,%(template)s,%(sample)s,%(pod)s,%(total)s,%(first_seen)s,%(last_seen)s) "
                    "ON CONFLICT (id) DO UPDATE SET total=error_patterns.total+EXCLUDED.total, last_seen=GREATEST(error_patterns.last_seen, EXCLUDED.last_seen), "
                    "sample=EXCLUDED.sample, pod=EXCLUDED.pod, severity=CASE WHEN EXCLUDED.severity='fatal' THEN 'fatal' ELSE error_patterns.severity END "
                    "RETURNING (xmax = 0) AS created", {k: v for k, v in e.items() if k != "buckets"}).fetchone()
                if row["created"]: created.append(e["id"])
                for at, count in sorted(e["buckets"].items()):
                    c.execute("INSERT INTO error_pattern_buckets (pattern_id, bucket, count) VALUES (%s,%s,%s) "
                              "ON CONFLICT (pattern_id, bucket) DO UPDATE SET count=error_pattern_buckets.count+EXCLUDED.count", (e["id"], at, count))
            if cursor_at is not None:
                c.execute("INSERT INTO log_cursors (id, at) VALUES (%s,%s) ON CONFLICT (id) DO UPDATE SET at=GREATEST(log_cursors.at, EXCLUDED.at)", (cursor_key, cursor_at))
        return created

    def get(self, key):
        with self.conn() as c:
            return c.execute(f"SELECT {self.COLUMNS} FROM error_patterns WHERE id=%s", (key,)).fetchone()

    def search(self, allowed, *, cluster_id=None, namespace=None, workload=None, severity=None, q="", since=None, muted=False, limit=50, offset=0):
        scopes, params = [], []
        for cid, namespaces in sorted(allowed.items()):
            scopes.append("(cluster_id=%s AND namespace=ANY(%s))"); params += [cid, list(namespaces)]
        where = ["(" + " OR ".join(scopes) + ")" if scopes else "FALSE", "muted=%s"]; params.append(muted)
        for column, value in (("cluster_id", cluster_id), ("namespace", namespace), ("workload", workload), ("severity", severity)):
            if value is not None: where.append(f"{column}=%s"); params.append(value)
        if since is not None: where.append("last_seen>=%s"); params.append(since)
        if q: where.append("position(lower(%s) in lower(template || ' ' || workload))>0"); params.append(q)
        condition = " AND ".join(where)
        with self.conn() as c:
            total = c.execute(f"SELECT count(*) AS n FROM error_patterns WHERE {condition}", params).fetchone()["n"]
            rows = c.execute(f"SELECT {self.COLUMNS} FROM error_patterns WHERE {condition} ORDER BY last_seen DESC, id DESC LIMIT %s OFFSET %s", [*params, limit, offset]).fetchall()
        return rows, total

    def series(self, keys, since):
        out = {k: [] for k in keys}
        with self.conn() as c:
            for r in c.execute("SELECT pattern_id, bucket, count FROM error_pattern_buckets WHERE pattern_id=ANY(%s) AND bucket>=%s ORDER BY bucket", (list(keys), since)).fetchall():
                out[r["pattern_id"]].append((r["bucket"], r["count"]))
        return out

    def recent_counts(self, since):
        columns = ", ".join("p." + name for name in self.COLUMNS.split(", "))
        with self.conn() as c:
            rows = c.execute(f"SELECT {columns}, sum(b.count)::bigint AS recent FROM error_patterns p JOIN error_pattern_buckets b ON b.pattern_id=p.id "
                             "WHERE b.bucket>=%s AND NOT p.muted GROUP BY p.id", (since,)).fetchall()
        return [({k: v for k, v in r.items() if k != "recent"}, r["recent"]) for r in rows]

    def set_muted(self, key, value):
        with self.conn() as c:
            return c.execute("UPDATE error_patterns SET muted=%s WHERE id=%s RETURNING id", (value, key)).fetchone() is not None

    def set_known(self, key, value):
        with self.conn() as c:
            c.execute("UPDATE error_patterns SET known=%s WHERE id=%s", (value, key))

    def set_analysis(self, key, analysis):
        with self.conn() as c:
            c.execute("UPDATE error_patterns SET analysis=%s::jsonb WHERE id=%s", (json.dumps(analysis), key))

    def prune(self, before):
        with self.conn() as c:
            gone = c.execute("DELETE FROM error_patterns WHERE last_seen<%s RETURNING id", (before,)).fetchall()
            c.execute("DELETE FROM error_pattern_buckets WHERE bucket<%s", (before,))
            c.execute("DELETE FROM log_cursors WHERE at<%s", (before,))
            return len(gone)


class LogScanner:
    MAX_CONTAINERS = 300  # per namespace and pass; the rest are reported as skipped

    def __init__(self, store, now=utcnow):
        self.store, self.now = store, now

    def scan(self, reader, namespace):
        stats = {"containers": 0, "errors": 0, "new_patterns": 0, "unreadable": 0, "skipped": 0}
        for pod in reader.pods(namespace):
            kind, name = workload_of(pod)
            for container in pod.get("status", {}).get("containerStatuses", []):
                if "running" not in container.get("state", {}) and "terminated" not in container.get("lastState", {}):
                    continue
                if stats["containers"] >= self.MAX_CONTAINERS:
                    stats["skipped"] += 1
                    continue
                stats["containers"] += 1
                try:
                    found, created = self._container(reader, namespace, pod, f"{kind}/{name}", container["name"])
                except ClusterError:
                    stats["unreadable"] += 1
                    continue
                stats["errors"] += found
                stats["new_patterns"] += created
        return stats

    def _container(self, reader, namespace, pod, workload, container):
        meta = pod["metadata"]
        key = f"{reader.cfg.id}/{meta['uid']}/{container}"
        cursor = self.store.cursor(key)
        since = cursor or self.now() - timedelta(minutes=10)
        raw = reader.logs_since(namespace, meta["name"], container, since)
        groups, count = {}, 0
        for item in extract(raw, cursor):
            add_line(groups, reader.cfg.id, namespace, workload, container, meta["name"], *item)
            count += 1
        created = self.store.save(key, newest(raw), list(groups.values()))
        return count, len(created)

    def spikes(self, threshold, window=timedelta(minutes=10)):
        """Workloads whose unmuted errors reached the threshold inside the window, with their top patterns."""
        workloads = {}
        for row, recent in self.store.recent_counts(bucket_of(self.now() - window)):
            workloads.setdefault((row["cluster_id"], row["namespace"], row["workload"]), []).append((recent, row))
        return {key: sorted(rows, key=lambda x: -x[0])[:5] for key, rows in workloads.items() if sum(n for n, _ in rows) >= threshold}


def pattern_view(row, series=None):
    view = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()}
    if series is not None:
        view["series"] = [{"at": at.isoformat(), "count": int(count)} for at, count in series]
    return view


