"""Every service on one screen, how requests reach it, and what changed around a problem."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .clusters import EXTERNAL
from .inventory import STALE
from .learning import KIND as DETECTION, is_known, load_settings
from .logscan import bucket_of

RECENT = timedelta(minutes=30)
ORDER = {"degraded": 0, "critical": 1, "warning": 2, "unknown": 3, "normal": 4}


def key_of(row): return row["cluster_id"], row["namespace"], row["workload"]


def heatmap(inventories, active, logs, documents, scopes, now=None) -> list[dict]:
    """State per service. An open incident outranks everything; without fresh data the answer is unknown, never normal."""
    now = now or datetime.now(timezone.utc)
    settings = load_settings(documents)
    incidents, errors, unusual = {}, {}, {}
    for r in active:
        incidents.setdefault((r["cluster_id"], r["namespace"], r["workload"]["kind"] + "/" + r["workload"]["name"]), []).append(r)
    for row, count in logs.recent_counts(bucket_of(now - RECENT)):
        if row["namespace"] in scopes.get(row["cluster_id"], ()):
            e = errors.setdefault(key_of(row), {"lines": 0, "patterns": 0, "learning": 0, "fatal": 0})
            e["lines"] += int(count); e["patterns"] += 1; e["learning"] += not is_known(row, settings); e["fatal"] += row["severity"] == "fatal"
    for _, d in documents.list(DETECTION):
        if d["last_at"] >= (now - RECENT).isoformat(): unusual.setdefault(key_of(d), []).append(d["verdict"])
    rows = {}
    for s in inventories:
        fresh = now - datetime.fromisoformat(s["at"]) <= STALE
        for w in s["workloads"]:
            rows[s["cluster_id"], s["namespace"], w["kind"] + "/" + w["name"]] = {**w, "fresh": fresh}
    for key in {*incidents, *errors}: rows.setdefault(key, None)
    result = []
    for key, w in rows.items():
        cluster_id, namespace, name = key
        e, found = errors.get(key, {"lines": 0, "patterns": 0, "learning": 0, "fatal": 0}), incidents.get(key, [])
        verdicts = unusual.get(key, [])
        short = w is not None and w["replicas"] and w["ready"] is not None and w["ready"] < w["replicas"]
        reasons = [reason for reason, true in (("incident", found), ("fatal_logs", e["fatal"]), ("no_ready_pods", short and not w["ready"]), ("pods_missing", short and w["ready"]),
                                               ("new_error", "new" in verdicts), ("spike", "spike" in verdicts)) if true]
        state = "degraded" if found else "critical" if {"fatal_logs", "no_ready_pods"} & set(reasons) else "warning" if reasons \
            else "normal" if (w and w["fresh"]) or cluster_id == EXTERNAL else "unknown"
        kind, _, short_name = name.partition("/")
        pods = (w or {}).get("pods", [])
        result.append({"cluster_id": cluster_id, "namespace": namespace, "kind": kind, "name": short_name, "state": state, "reasons": reasons,
                       "incidents": [{"id": r["id"], "severity": r["severity"], "status": r["status"], "since": r.get("opened_at") or r["first_seen"]} for r in found][:5],
                       "errors": e, "replicas": (w or {}).get("replicas"), "ready": (w or {}).get("ready"), "restarts": sum(p["restarts"] for p in pods),
                       "images": sorted(set((w or {}).get("images", {}).values())), "chart": (w or {}).get("chart"), "gitops": (w or {}).get("gitops", []), "tracked": w is not None})
    return sorted(result, key=lambda r: (ORDER[r["state"]], r["namespace"], r["name"]))


def topology(snapshot, states) -> dict:
    """Ingress -> Service -> workload for one namespace. Pods stay inside their workload."""
    state = {(r["kind"], r["name"]): r for r in states if r["cluster_id"] == snapshot["cluster_id"] and r["namespace"] == snapshot["namespace"]}
    nodes, edges = [], []
    services = {s["name"] for s in snapshot["services"]}
    for i in snapshot["ingresses"]:
        nodes.append({"id": "Ingress/" + i["name"], "kind": "Ingress", "name": i["name"], "hosts": i["hosts"], "column": 0})
        for name in i["services"]:
            edges.append({"from": "Ingress/" + i["name"], "to": "Service/" + name, "broken": name not in services})
            if name not in services: nodes.append({"id": "Service/" + name, "kind": "Service", "name": name, "column": 1, "missing": True})
    for s in snapshot["services"]:
        nodes.append({"id": "Service/" + s["name"], "kind": "Service", "name": s["name"], "type": s["type"], "ports": s["ports"], "column": 1, "missing": False})
        edges += [{"from": "Service/" + s["name"], "to": target, "broken": False} for target in s["targets"]]
    for w in snapshot["workloads"]:
        name = w["kind"] + "/" + w["name"]
        nodes.append({"id": name, "kind": w["kind"], "name": w["name"], "column": 2, "replicas": w["replicas"], "ready": w["ready"],
                      "state": (state.get((w["kind"], w["name"])) or {}).get("state", "unknown"), "pods": w.get("pods", [])[:50]})
    unique = {n["id"]: n for n in nodes}
    return {"cluster_id": snapshot["cluster_id"], "namespace": snapshot["namespace"], "at": snapshot["at"], "coverage": snapshot["coverage"],
            "nodes": list(unique.values()), "edges": edges}


def change_view(row) -> dict:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()}


def suspects(changes, opened) -> list[dict]:
    """Changes shortly before a problem, closest first. Timing is a lead, not proof.

    A change is recorded up to a minute after it happened, so one recorded just after the problem may still be the cause."""
    near = [c for c in changes if timedelta(seconds=-90) <= opened - c["at"] <= timedelta(hours=2) and not c.get("automatic")]
    return [{**change_view(c), "minutes_before": round((opened - c["at"]).total_seconds() / 60)} for c in sorted(near, key=lambda c: abs(opened - c["at"]))[:5]]
