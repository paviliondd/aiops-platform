"""Which change may have caused an incident, most likely first.

Time alone misleads: in a busy namespace something always changed a minute ago. A change counts for more when it touched the
failing workload, a ConfigMap it reads, or something it depends on. The score only sorts. What people see is one of three words,
and two changes that explain the incident equally well are both called possible: nobody is told a guess as a fact.
"""
from __future__ import annotations

from datetime import timedelta

from . import aws_watch, correlate
from .clusters import EXTERNAL
from .incident_history import _time

BEFORE, AFTER = timedelta(hours=2), timedelta(seconds=90)  # a change is recorded up to a minute after it happened
RELATION = {"same": 50, "origin": 45, "config": 45, "machine": 45, "dependency": 35, "nearby": 0}
CHANGE = {"image": 25, "config": 25, "resources": 20, "deleted": 20, "scaled": 10, "created": 5, "aws": 20}
NEARNESS = ((10, 25), (30, 15), (60, 8), (120, 3))
LIKELY, POSSIBLE, LEAD = 80, 50, 10
MEMORY = {"oom-killed"}


def when(row): return _time(row.get("opened_at") or row["first_seen"])


def _relation(row, change, places, origin) -> tuple[str, str | None]:
    if change["change"] == "aws": return "machine", None
    target, own = (change["namespace"], change["workload"]), correlate.name_of(row)
    if target == (row["namespace"], own): return "same", None
    if origin and target == (origin["namespace"], origin["workload"]): return "origin", origin["workload"].split("/")[1]
    key = (row["cluster_id"], row["namespace"], own)
    kind, _, name = change["workload"].partition("/")
    if kind == "ConfigMap": return ("config", name) if change["namespace"] == row["namespace"] and name in places.configs.get(key, ()) else ("nearby", None)
    for service in [*places.in_errors(row), *places.calls.get(key, [])]:
        if target in places.targets.get((row["cluster_id"], service), ()): return "dependency", service.split("/")[1]
    return "nearby", None


def _weight(row, change) -> int:
    details = change.get("details") or [{}]
    if change["change"] == "scaled":
        if details[0].get("after") == 0: return 25          # nothing is left to answer
        return 0 if change.get("automatic", False) is None else CHANGE["scaled"]  # perhaps the autoscaler: it could not be read
    if change["change"] == "resources" and correlate._finding(row).get("rule") in MEMORY: return 25
    return CHANGE.get(change["change"], 5)


def rank(row, changes, places, origin=None, limit=5) -> list[dict]:
    """changes: rows of the change feed. origin: {namespace, workload} of the incident this one follows from, if any."""
    opened, found = when(row), []
    for c in changes:
        lead = opened - c["at"]
        if not -AFTER <= lead <= BEFORE or c.get("automatic"): continue
        relation, via = _relation(row, c, places, origin)
        minutes = lead.total_seconds() / 60
        score = RELATION[relation] + _weight(row, c) + next(points for most, points in NEARNESS if max(0, minutes) <= most)
        found.append({**c, "at": c["at"].isoformat(), "minutes_before": round(minutes), "relation": relation, "via": via, "score": score})
    found.sort(key=lambda c: (-c["score"], abs(c["minutes_before"]), c["id"]))
    for c in found: c["confidence"] = "possible" if c["score"] >= POSSIBLE and c["relation"] != "nearby" else "weak"
    if found and found[0]["score"] >= LIKELY and (len(found) == 1 or found[0]["score"] - found[1]["score"] >= LEAD): found[0]["confidence"] = "likely"
    return found[:limit]


def of_incident(row, scopes, telemetry, snapshots, origin=None, documents=None) -> list[dict] | None:
    """The ranked changes of one incident, or None when nobody records changes for it. scopes: what the reader may see."""
    cloud = aws_watch.changes_under(row, documents, telemetry, when(row) - BEFORE, when(row) + AFTER) if documents is not None and aws_watch.SOURCE in scopes.get(EXTERNAL, ()) else []
    if row["cluster_id"] == EXTERNAL: return rank(row, cloud, correlate.Map([])) if row["namespace"] == aws_watch.SOURCE else None
    cluster, places, opened = row["cluster_id"], correlate.Map(snapshots), when(row)
    services = [*places.in_errors(row), *places.calls.get((cluster, row["namespace"], correlate.name_of(row)), [])]
    wanted = {row["namespace"], *(s.split("/")[0] for s in services), *([origin["namespace"]] if origin else [])} & set(scopes.get(cluster, ()))
    # Each namespace has its own limit, so a busy neighbour cannot push out the changes next to the incident.
    changes = [c for ns in sorted(wanted) for c in telemetry.changes({cluster: {ns}}, since=opened - BEFORE, until=opened + AFTER, limit=200)]
    return rank(row, changes + cloud, places, origin)


def for_model(found) -> list[dict]:
    """What the model is told: names, times and the kind of change. Values are left out."""
    return [{k: c[k] for k in ("workload", "namespace", "change", "minutes_before", "relation", "confidence")} for c in (found or []) if c["confidence"] != "weak"][:3]
