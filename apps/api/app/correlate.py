"""Which open incidents are the same problem.

When a database stops, every service that calls it fails too. This module finds the incident the others follow from, using
facts only: which service a workload calls (from its settings or its own error lines), and which node its pod runs on.
Time alone never joins two incidents. The result is computed when it is read, so a wrong guess is never stored as truth.
"""
from __future__ import annotations

import re
from datetime import timedelta

from .clusters import EXTERNAL
from .incident_history import _time
from .inventory import KIND as INVENTORY

# Causes that a failing dependency can produce. A workload that ran out of memory has a problem of its own.
FOLLOWS = {None, "dns", "connection", "tls", "crash-generic", "probe", "log-spike", "new-error", "code-error", "slo-burn", "alert", "job-failed", "exit-0"}
SAYS_HOST = {"dns", "connection", "tls"}
NODE_FOLLOWS = FOLLOWS | {"evicted", "disk-full"}
# A node that is filling up still runs its pods. Until it stops, only these follow from it.
NODE_LOW = {"node-disk-full": {"evicted", "disk-full"}, "node-exhausted": {"evicted"}}
MARGIN = timedelta(minutes=10)
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")


def opened(row): return _time(row.get("opened_at") or row["first_seen"])


def name_of(row): return row["workload"]["kind"] + "/" + row["workload"]["name"]


def _finding(row): return ((row.get("diagnosis") or {}).get("findings") or [{}])[0]


def origin_of(links, row) -> dict | None:
    """The incident this one follows from, as the place where a change may have started it. links: the result of related()."""
    origin = (links or {}).get("origin")
    return {"namespace": origin["namespace"], "workload": origin["workload"]} if origin else None


class Map:
    """Services and what stands behind them, from the stored inventory."""
    def __init__(self, snapshots):
        self.targets, self.ips, self.calls, self.nodes, self.configs = {}, {}, {}, {}, {}
        for s in snapshots:
            cluster, namespace = s["cluster_id"], s["namespace"]
            for service in s["services"]:
                key = f"{namespace}/{service['name']}"
                self.targets[cluster, key] = {(namespace, target) for target in service["targets"]}
                if service.get("ip") not in (None, "None", ""): self.ips[cluster, service["ip"]] = key
            for w in s["workloads"]:
                self.calls[cluster, namespace, w["kind"] + "/" + w["name"]] = w.get("calls") or []
                self.configs[cluster, namespace, w["kind"] + "/" + w["name"]] = w.get("configs") or []
                for pod in w.get("pods") or []: self.nodes[cluster, namespace, pod["name"]] = pod.get("node")

    def in_errors(self, row) -> list[str]:
        """Services named in the error line that explains the incident."""
        finding, found = _finding(row), []
        if finding.get("rule") not in SAYS_HOST: return []
        for token in TOKEN.findall(str((finding.get("facts") or {}).get("log_line", ""))):
            parts = token.strip(".").split(".")
            for key in (self.ips.get((row["cluster_id"], token.strip("."))), f"{parts[1]}/{parts[0]}" if len(parts) > 1 else None, f"{row['namespace']}/{parts[0]}"):
                if key and (row["cluster_id"], key) in self.targets and key not in found: found.append(key)
        return found


def parents(rows, places: Map) -> dict:
    """Incident id -> the incident it follows from, with the reason."""
    at = {(r["cluster_id"], r["namespace"], name_of(r)): r for r in rows}
    down = {(r["cluster_id"], r["workload"]["name"]): r for r in rows if r["workload"]["kind"] == "Node"}
    found = {}
    for row in rows:
        rule, cluster = _finding(row).get("rule"), row["cluster_id"]
        node = places.nodes.get((cluster, row["namespace"], row.get("pod")))
        if (cluster, node) in down and rule in NODE_LOW.get(_finding(down[cluster, node]).get("rule"), NODE_FOLLOWS) and opened(down[cluster, node]) <= opened(row) + MARGIN:
            found[row["id"]] = {"id": down[cluster, node]["id"], "how": "node", "via": node}
            continue
        if rule not in FOLLOWS: continue
        said = places.in_errors(row)
        set_up = [c for c in places.calls.get((cluster, row["namespace"], name_of(row)), []) if c not in said]
        for how, services in (("error", said), ("settings", set_up)):
            for service in services:
                behind = [at[key] for namespace, target in places.targets.get((cluster, service), ()) if (key := (cluster, namespace, target)) in at]
                behind = [b for b in behind if b["id"] != row["id"] and opened(b) <= opened(row) + MARGIN]
                if behind:
                    found.setdefault(row["id"], {"id": min(behind, key=opened)["id"], "how": how, "via": service.split("/")[1]})
    return found


def roots(rows, snapshots) -> dict:
    """Incident id -> {origin, how, via} for every incident that follows from another one."""
    links, by_id, result = parents(rows, Map(snapshots)), {r["id"]: r for r in rows}, {}
    for key in links:
        seen, current = [key], key
        while current in links and links[current]["id"] not in seen:
            current = links[current]["id"]; seen.append(current)
        if current in links:  # two services that call each other: the one that failed first started it
            ring = seen[seen.index(links[current]["id"]):]
            current = min(ring, key=lambda k: opened(by_id[k]))
        if current != key: result[key] = {"origin": current, "how": links[key]["how"], "via": links[key]["via"]}
    return result


def connected(store, documents, row) -> dict | None:
    """What the model is told about neighbouring incidents: names and rule results, no logs."""
    rows = [r for r in store.active() if r["cluster_id"] == row["cluster_id"]]
    found = related(rows, [s for _, s in documents.list(INVENTORY, 5000) if s["cluster_id"] == row["cluster_id"]]).get(row["id"])
    if not found: return None
    origin = next((r for r in rows if found["origin"] and r["id"] == found["origin"]["id"]), None)
    return {**({"origin": {"workload": name_of(origin), "namespace": origin["namespace"], "signals": origin["signals"], "rule": _finding(origin).get("rule"),
                           "known_from": found["origin"]["how"], "via": found["origin"]["via"]}} if origin else {}),
            **({"affected": [a["name"] for a in found["affected"][:10]]} if found["affected"] else {})}


def origin_finder(store, documents):
    """origin_of(row) for the notifier. The row may not be stored yet, so it is matched by fingerprint."""
    def origin_of(row):
        if row.get("cluster_id") == EXTERNAL or not row.get("fingerprint"): return None
        others = [r for r in store.active() if r["fingerprint"] != row["fingerprint"] and r["cluster_id"] == row["cluster_id"]]
        if not others: return None
        return (roots([*others, row], [s for _, s in documents.list(INVENTORY, 5000) if s["cluster_id"] == row["cluster_id"]]).get(row["id"]) or {}).get("origin")
    return origin_of


def callers(documents):
    """How many workloads call this one. The most used are checked first, so the origin is known before what follows from it."""
    def count(cluster_id, namespace, workload) -> int:
        snapshot = documents.get(INVENTORY, f"{cluster_id}/{namespace}")
        if snapshot is None: return 0
        behind = {f"{namespace}/{s['name']}" for s in snapshot["services"] if workload in s["targets"]}
        return sum(bool(behind & set(w.get("calls") or [])) for w in snapshot["workloads"])
    return count


def related(rows, snapshots) -> dict:
    """What the pages show per incident: the origin of the ones that follow, and who is affected for the origins."""
    links, by_id, result = roots(rows, snapshots), {r["id"]: r for r in rows}, {}

    def brief(row): return {"id": row["id"], "name": row["workload"]["name"], "workload": name_of(row), "namespace": row["namespace"], "severity": row["severity"]}
    for key, link in links.items():
        result[key] = {"origin": {**brief(by_id[link["origin"]]), "how": link["how"], "via": link["via"]}, "affected": []}
        result.setdefault(link["origin"], {"origin": None, "affected": []})["affected"].append({**brief(by_id[key]), "how": link["how"], "via": link["via"]})
    return result
