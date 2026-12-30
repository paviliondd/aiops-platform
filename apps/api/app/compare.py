"""Pods compared with their twins, and a new version compared with the one before it.

A fixed limit does not see a pod that uses three times what its twins use, or a release that needs twice the memory while still
staying under every limit. Both are plain statistics on figures AIOps already stores: nothing is trained, and every finding
carries the two numbers it was made from.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median

from .capacity import memory_text
from .telemetry import bucket_of, hour_of

STEP = timedelta(minutes=5)
WINDOW, SETTLE, LONGEST = timedelta(minutes=45), timedelta(minutes=10), timedelta(hours=6)
ENOUGH_TWINS, ENOUGH_STEPS = 3, 6
# A difference must be large in itself, not only in relation to a tiny number.
FLOOR = {"cpu": 0.1, "memory": 100 * 2**20}
TWIN_RATIO, RELEASE_RATIO = {"cpu": 3.0, "memory": 2.0}, {"cpu": 1.5, "memory": 1.3}
ERROR_RATIO, ERROR_FLOOR = 3.0, 20
# Load follows the clock and the week: a Monday compared with a Sunday alone always looks heavier.
EARLIER = (timedelta(days=1), timedelta(days=7))


def text(metric, value) -> str: return memory_text(value) if metric == "memory" else f"{value:.2f}"


def _value(row, metric): return row["cpu_sum"] / row["samples"] if metric == "cpu" else row["memory_max"]


def twins(rows, ready, now) -> list[dict]:
    """rows: pod_usage of one Deployment. ready: names of its pods that run now. A pod must differ in every recent step, so one busy moment is ignored."""
    since, by_pod = bucket_of(now - WINDOW), {}
    for r in rows:
        # The step that is still being filled says little.
        if r["pod"] in ready and since <= r["bucket"] < bucket_of(now): by_pod.setdefault(r["pod"], {})[r["bucket"]] = r
    by_pod = {pod: steps for pod, steps in by_pod.items() if len(steps) >= ENOUGH_STEPS}
    if len(by_pod) < ENOUGH_TWINS: return []
    found = []
    for metric in ("cpu", "memory"):
        for pod, steps in sorted(by_pod.items()):
            pairs = []
            for at, row in steps.items():
                others = [_value(s[at], metric) for p, s in by_pod.items() if p != pod and at in s]
                if len(others) >= ENOUGH_TWINS - 1: pairs.append((_value(row, metric), median(others)))
            if len(pairs) >= ENOUGH_STEPS and all(own >= TWIN_RATIO[metric] * usual and own - usual >= FLOOR[metric] for own, usual in pairs):
                own, usual = median(p[0] for p in pairs), median(p[1] for p in pairs)
                found.append({"pod": pod, "metric": metric, "own": text(metric, own), "usual": text(metric, usual), "twins": len(by_pod) - 1})
    return found


def _level(rows, metric):
    """What one pod uses on average, over all pods and steps."""
    values = [_value(r, metric) for r in rows]
    return sum(values) / len(values) if values else None


def _hourly(rows, hours, metric):
    """The hourly record of a workload: per container its busiest pod. Only comparable with itself, not with an average of pods."""
    by_container = {}
    for r in rows:
        if r["hour"] in hours: by_container.setdefault(r["container"], []).append(r["cpu_sum"] / r["samples"] if metric == "cpu" else r["memory_max"])
    return sum(sum(v) / len(v) for v in by_container.values())


def lighter_a_week_ago(hourly, start, end, metric) -> bool | None:
    """Pods are kept for two days, so a week ago is judged on the hourly record. None: it does not go back that far."""
    week, now = EARLIER[1], {r["hour"] for r in hourly if hour_of(start) < r["hour"] < end}
    then = {r["hour"] for r in hourly if hour_of(start) - week < r["hour"] < end - week}
    if not then and (now or not any(r["hour"] <= hour_of(start) - week for r in hourly)): return None
    both = {h for h in now if h - week in then}
    # The first full hour has not begun: wait for it.
    return bool(both) and _hourly(hourly, both, metric) >= RELEASE_RATIO[metric] * _hourly(hourly, {h - week for h in both}, metric)


def release(rows, changed_at, now, hourly=()) -> list[dict]:
    """The version since changed_at against the one before it. The same hours of the day and of the week before must be lower as well."""
    start = bucket_of(changed_at + SETTLE) + STEP
    end = min(bucket_of(now), start + LONGEST)
    length = end - start
    if length < ENOUGH_STEPS * STEP: return []
    def part(a, b): return [r for r in rows if a <= r["bucket"] < b]
    after, before = part(start, end), part(bucket_of(changed_at) - length, bucket_of(changed_at))
    day_before = part(start - EARLIER[0], end - EARLIER[0])
    if len({r["bucket"] for r in before}) < ENOUGH_STEPS or not after: return []
    found = []
    for metric in ("cpu", "memory"):
        new, old = _level(after, metric), max(v for v in (_level(before, metric), _level(day_before, metric)) if v is not None)
        if new >= RELEASE_RATIO[metric] * old and new - old >= FLOOR[metric] and lighter_a_week_ago(hourly, start, end, metric) is not False:
            found.append({"metric": metric, "before": text(metric, old), "after": text(metric, new), "percent": round(100 * (new / old - 1)) if old else None})
    return found


def errors(series, changed_at, now) -> dict | None:
    """series: (time, count) of the error lines of one workload. Rates per hour, so the two periods may differ in length.

    The busiest step of the new version is left out of the decision: one short burst says little about a version."""
    end, hours = now, (now - changed_at).total_seconds() / 3600
    if hours < 0.5: return None
    hours = min(hours, LONGEST.total_seconds() / 3600); end = changed_at + timedelta(hours=hours)
    steps = {}
    for at, n in series:
        if changed_at <= at < end: steps[at] = steps.get(at, 0) + n
    after = sum(steps.values()); lasting = after - max(steps.values(), default=0)
    before = max(sum(n for at, n in series if a <= at < a + timedelta(hours=hours)) for a in (changed_at - timedelta(hours=hours), *(changed_at - ago for ago in EARLIER)))
    if lasting < ERROR_FLOOR or lasting < ERROR_RATIO * max(before, 1): return None
    return {"before": round(before / hours, 1), "after": round(after / hours, 1)}


def counts(logs, cluster_id, namespace, workload, since) -> list[tuple]:
    rows, _ = logs.search({cluster_id: {namespace}}, cluster_id=cluster_id, namespace=namespace, workload=workload, since=since, limit=200)
    return [pair for series in logs.series([r["id"] for r in rows], since).values() for pair in series]


def newest_releases(changes, now) -> dict:
    """Workload -> its newest image or configuration change, if enough time has passed to judge it and it is still news."""
    found = {}
    for c in changes:
        if c["change"] in ("image", "config", "resources") and "/" in c["workload"] and not c["workload"].startswith("ConfigMap/"):
            key = c["namespace"], c["workload"]
            if key not in found or c["at"] > found[key]["at"]: found[key] = c
    return {k: c for k, c in found.items() if timedelta(minutes=45) <= now - c["at"] <= timedelta(hours=24)}


def scan(cluster_id, inventories, telemetry, logs=None, now=None) -> list[dict]:
    """Findings as {check, namespace, target, facts}."""
    now, found = now or datetime.now(timezone.utc), []
    scope = {cluster_id: {s["namespace"] for s in inventories}}
    fresh = newest_releases(telemetry.changes(scope, since=now - timedelta(hours=24), limit=1000), now) if inventories else {}
    for s in inventories:
        ns = s["namespace"]
        several = {w["kind"] + "/" + w["name"]: {p["name"] for p in w.get("pods") or [] if p["ready"]} for w in s["workloads"] if w["kind"] == "Deployment"}
        several = {name: pods for name, pods in several.items() if len(pods) >= ENOUGH_TWINS}
        released = {name: c for (namespace, name), c in fresh.items() if namespace == ns and name in {w["kind"] + "/" + w["name"] for w in s["workloads"]}}
        # Replicas of a database and pods of a DaemonSet do different work, so only Deployments are compared pod by pod.
        if several:
            recent = {}
            for r in telemetry.pod_usage(cluster_id, ns, now - WINDOW - STEP): recent.setdefault(r["workload"], []).append(r)
            for name, pods in sorted(several.items()):
                if name in released and now - released[name]["at"] < WINDOW + SETTLE: continue  # old and new pods ran side by side
                found += [{"check": "pod_differs", "namespace": ns, "target": f["pod"], "facts": {**f, "workload": name}} for f in twins(recent.get(name, []), pods, now)]
        for name, change in sorted(released.items()):
            rows = telemetry.pod_usage(cluster_id, ns, change["at"] - LONGEST - EARLIER[0], None, name)
            hourly = telemetry.usage({cluster_id: {ns}}, change["at"] - EARLIER[1] - timedelta(hours=1), name)
            hours = round((now - change["at"]).total_seconds() / 3600, 1)
            found += [{"check": "release_heavier", "namespace": ns, "target": name, "facts": {**f, "hours": hours}} for f in release(rows, change["at"], now, hourly)]
            if logs is not None:
                more = errors(counts(logs, cluster_id, ns, name, change["at"] - EARLIER[1]), change["at"], now)
                if more: found.append({"check": "release_errors", "namespace": ns, "target": name, "facts": {**more, "hours": hours}})
    return found
