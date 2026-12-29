"""Everything a cluster can run out of: nodes, disks, volumes, network, quotas and jobs.

The figures come from each node's kubelet, which measures all of it already, so neither metrics-server nor Prometheus
is needed. A figure that nobody measured is None and is shown as unknown, never as zero.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from .clusters import CLUSTER_WIDE, ClusterError
from .inventory import quantity
from .workloads import workload_of

KIND = "resources"
HOLD = timedelta(minutes=5)
PRESSURES = ("MemoryPressure", "DiskPressure", "PIDPressure", "NetworkUnavailable")
VIRTUAL = re.compile(r"^(lo|veth|cali|cni|flannel|docker|br-|virbr|lxc|cilium|tunl|kube|nodelocaldns|weave|vxlan)")
LIMITS = {"disk": (80, 88), "inodes": (80, 90), "memory": (90, 96), "cpu": (90, 101), "pids": (80, 90), "pods": (90, 101)}  # percent: worth knowing, urgent. The kubelet starts evicting pods at 90% disk


def percent(used, total):
    return round(100 * used / total, 1) if used is not None and total else None


def age(stamp, now) -> float:
    return (now - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds() if stamp else 0.0


class Rates:
    """Bytes per second from counters that only grow. A restart sets them back; that step has no rate."""

    def __init__(self): self.seen = {}

    def per_second(self, key, stats) -> dict:
        at, rx, tx = network_counters(stats)
        old, empty = self.seen.get(key), {"rx": None, "tx": None}
        if at is None: return empty
        if old is not None and old[0] == at: return old[3]
        seconds = (at - old[0]).total_seconds() if old else 0
        rate = {"rx": (rx - old[1]) / seconds, "tx": (tx - old[2]) / seconds} if seconds > 0 and rx >= old[1] and tx >= old[2] else empty
        self.seen[key] = (at, rx, tx, rate)
        return rate

    def forget(self, before):
        self.seen = {k: v for k, v in self.seen.items() if v[0] >= before}


def network_counters(stats):
    net = (stats or {}).get("network") or {}
    if not net.get("time"): return None, 0, 0
    at = datetime.fromisoformat(net["time"].replace("Z", "+00:00"))
    if "rxBytes" in net and "txBytes" in net: return at, net["rxBytes"], net["txBytes"]
    real = [i for i in net.get("interfaces") or [] if not VIRTUAL.match(i.get("name", ""))]
    return (at, sum(i.get("rxBytes", 0) for i in real), sum(i.get("txBytes", 0) for i in real)) if real else (None, 0, 0)


def pod_request(pod) -> dict:
    """What the scheduler reserves for a pod: its containers together, or one starting container if that needs more."""
    spec, total = pod.get("spec", {}), {}
    def of(c): return {k: quantity(v) or 0.0 for k, v in ((c.get("resources") or {}).get("requests") or {}).items()}
    for c in [*spec.get("containers", []), *(c for c in spec.get("initContainers") or [] if c.get("restartPolicy") == "Always")]:
        for k, v in of(c).items(): total[k] = total.get(k, 0.0) + v
    for c in spec.get("initContainers") or []:
        for k, v in of(c).items(): total[k] = max(total.get(k, 0.0), v)
    for k, v in (spec.get("overhead") or {}).items(): total[k] = total.get(k, 0.0) + (quantity(v) or 0.0)
    return total


def is_gpu(name): return bool(re.search(r"(^|/)(gpu|mig-|xe|i915)", name)) and "/" in name


def filesystem(fs) -> dict:
    """Used means not available: another program filling the same disk counts too."""
    if not fs or not fs.get("capacityBytes") or fs.get("availableBytes") is None: return {"used": None, "total": None, "percent": None, "inodes_percent": None}
    used = fs["capacityBytes"] - fs["availableBytes"]
    inodes = percent(fs["inodes"] - fs["inodesFree"], fs["inodes"]) if fs.get("inodes") and fs.get("inodesFree") is not None else None
    return {"used": used, "total": fs["capacityBytes"], "percent": percent(used, fs["capacityBytes"]), "inodes_percent": inodes}


def pressure_stall(part):
    """Share of the last minute in which work waited for this resource. Kubernetes 1.34 or newer."""
    value = (((part or {}).get("psi") or {}).get("some") or {}).get("avg60")
    return round(float(value), 1) if value is not None else None


def node_row(node, stats, fallback, reserved, rate) -> dict:
    meta, spec, status = node["metadata"], node.get("spec", {}), node.get("status", {})
    labels, info = meta.get("labels") or {}, status.get("nodeInfo") or {}
    conditions = {c["type"]: c["status"] for c in status.get("conditions") or []}
    allocatable = {k: quantity(v) for k, v in (status.get("allocatable") or {}).items()}
    capacity = {k: quantity(v) for k, v in (status.get("capacity") or {}).items()}
    s = stats or {}
    cpu, memory = (s.get("cpu") or {}).get("usageNanoCores"), (s.get("memory") or {}).get("workingSetBytes")
    cpu = cpu / 1e9 if cpu is not None else (fallback or {}).get("cpu")
    memory = memory if memory is not None else (fallback or {}).get("memory")
    disk, images = filesystem(s.get("fs")), filesystem((s.get("runtime") or {}).get("imageFs"))
    pids, running = s.get("rlimit") or {}, (reserved or {}).get("pods")
    gpus = [{"name": k, "total": v, "allocatable": allocatable.get(k), "used": (reserved or {}).get(k, 0.0) if reserved is not None else None} for k, v in sorted(capacity.items()) if v and is_gpu(k)]
    swap = (s.get("swap") or {}).get("swapUsageBytes")
    machine = re.search(r"^aws:///.*/(i-[0-9a-f]+)$", str(spec.get("providerID", "")))
    return {"name": meta["name"], "instance": machine[1] if machine else None, "ready": conditions.get("Ready") == "True", "since": next((c.get("lastTransitionTime") for c in status.get("conditions") or [] if c["type"] == "Ready"), None),
            "pressures": [p for p in PRESSURES if conditions.get(p) == "True"], "cordoned": bool(spec.get("unschedulable")),
            "roles": sorted(k.split("/", 1)[1] for k in labels if k.startswith("node-role.kubernetes.io/") and k.split("/", 1)[1]),
            "zone": labels.get("topology.kubernetes.io/zone"), "machine": labels.get("node.kubernetes.io/instance-type"), "created_at": meta.get("creationTimestamp"),
            "version": info.get("kubeletVersion"), "os": info.get("osImage"), "kernel": info.get("kernelVersion"), "architecture": info.get("architecture"), "runtime": info.get("containerRuntimeVersion"),
            "source": "kubelet" if stats else "metrics-server" if fallback else None,
            "cpu": {"used": cpu, "total": capacity.get("cpu"), "allocatable": allocatable.get("cpu"), "requested": (reserved or {}).get("cpu", 0.0) if reserved is not None else None, "percent": percent(cpu, capacity.get("cpu")), "waiting": pressure_stall(s.get("cpu"))},
            "memory": {"used": memory, "total": capacity.get("memory"), "allocatable": allocatable.get("memory"), "requested": (reserved or {}).get("memory", 0.0) if reserved is not None else None, "percent": percent(memory, capacity.get("memory")), "waiting": pressure_stall(s.get("memory")), "swap": swap},
            "disk": {**disk, "waiting": pressure_stall(s.get("io"))}, "image_disk": images if images["total"] and images["total"] != disk["total"] else None,
            "network": rate, "pids": {"used": pids.get("curproc"), "total": pids.get("maxpid"), "percent": percent(pids.get("curproc"), pids.get("maxpid"))},
            "pods": {"used": running, "total": allocatable.get("pods"), "percent": percent(running, allocatable.get("pods"))}, "gpus": gpus}


def pod_stats(summary) -> dict:
    """(namespace, pod) to what its containers use now, from one kubelet."""
    found = {}
    for p in summary.get("pods") or []:
        ref, containers = p.get("podRef") or {}, {}
        for c in p.get("containers") or []:
            cpu, memory = (c.get("cpu") or {}).get("usageNanoCores"), (c.get("memory") or {}).get("workingSetBytes")
            if cpu is not None and memory is not None: containers[c["name"]] = (cpu / 1e9, float(memory))
        found[ref.get("namespace"), ref.get("name")] = {"containers": containers, "storage": (p.get("ephemeral-storage") or {}).get("usedBytes"), "raw": p,
                                                        "volumes": {v["pvcRef"]["name"]: v for v in p.get("volume") or [] if v.get("pvcRef")}}
    return found


def volume_rows(namespace, claims, pods, stats) -> list[dict]:
    users: dict[str, list] = {}
    for pod in pods:
        if pod.get("status", {}).get("phase") in ("Succeeded", "Failed"): continue
        for v in pod.get("spec", {}).get("volumes") or []:
            if v.get("persistentVolumeClaim"): users.setdefault(v["persistentVolumeClaim"].get("claimName"), []).append(pod)
    rows = []
    for c in claims:
        name, spec, status = c["metadata"]["name"], c.get("spec", {}), c.get("status", {})
        by = users.get(name, [])
        # A volume shared by many pods is measured once per pod; any of them will do.
        measured = next((s["volumes"][name] for p in by if (s := stats.get((namespace, p["metadata"]["name"]))) and name in s["volumes"]), None)
        fs = filesystem(measured)
        rows.append({"namespace": namespace, "name": name, "phase": status.get("phase", "Unknown"), "class": spec.get("storageClassName"), "modes": spec.get("accessModes") or [],
                     "size": quantity((status.get("capacity") or {}).get("storage") or ((spec.get("resources") or {}).get("requests") or {}).get("storage")),
                     "used": fs["used"], "total": fs["total"], "percent": fs["percent"], "inodes_percent": fs["inodes_percent"], "created_at": c["metadata"].get("creationTimestamp"),
                     "used_by": sorted({"/".join(workload_of(p)) for p in by})})
    return rows


def quota_rows(namespace, quotas) -> list[dict]:
    rows = []
    for q in quotas:
        status = q.get("status") or {}
        for resource, hard in sorted((status.get("hard") or {}).items()):
            total, used = quantity(hard), quantity((status.get("used") or {}).get(resource, "0"))
            rows.append({"namespace": namespace, "name": q["metadata"]["name"], "resource": resource, "used": used, "total": total, "percent": percent(used, total)})
    return rows


def job_rows(namespace, jobs, cronjobs) -> list[dict]:
    rows, by_owner = [], {}
    for j in jobs:
        owner = next((o["name"] for o in j["metadata"].get("ownerReferences") or [] if o.get("kind") == "CronJob"), None)
        failed = next((c for c in (j.get("status") or {}).get("conditions") or [] if c.get("type") == "Failed" and c.get("status") == "True"), None)
        row = {"namespace": namespace, "kind": "Job", "name": j["metadata"]["name"], "schedule": None, "suspended": bool(j.get("spec", {}).get("suspend")), "active": (j.get("status") or {}).get("active", 0),
               "last_run": (j.get("status") or {}).get("startTime"), "last_success": (j.get("status") or {}).get("completionTime"), "failed": failed is not None, "reason": (failed or {}).get("reason")}
        if owner: by_owner.setdefault(owner, []).append(row)
        else: rows.append(row)
    for c in cronjobs:
        runs, status = sorted(by_owner.get(c["metadata"]["name"], []), key=lambda r: r["last_run"] or ""), c.get("status") or {}
        done = [r for r in runs if not r["active"]]
        rows.append({"namespace": namespace, "kind": "CronJob", "name": c["metadata"]["name"], "schedule": c.get("spec", {}).get("schedule"), "suspended": bool(c.get("spec", {}).get("suspend")), "active": len(status.get("active") or []),
                     "last_run": status.get("lastScheduleTime"), "last_success": status.get("lastSuccessfulTime"), "failed": bool(done and done[-1]["failed"]), "reason": done[-1]["reason"] if done else None})
    return rows


def namespace_row(namespace, pods, stats, volumes, rates) -> dict:
    row = {"name": namespace, "pods": 0, "pending": 0, "failed": 0, "restarts": 0, "cpu": None, "memory": None, "cpu_requested": 0.0, "memory_requested": 0.0, "rx": None, "tx": None, "storage": None,
           "volumes": len(volumes), "volume_size": sum(v["size"] or 0 for v in volumes)}
    def add(key, value):
        if value is not None: row[key] = (row[key] or 0.0) + value
    for pod in pods:
        phase, statuses = pod.get("status", {}).get("phase"), pod.get("status", {}).get("containerStatuses") or []
        if phase == "Succeeded": continue
        if phase == "Failed": row["failed"] += 1; continue
        row["pods"] += 1; row["pending"] += phase == "Pending"; row["restarts"] += sum(c.get("restartCount", 0) for c in statuses)
        wanted = pod_request(pod)
        row["cpu_requested"] += wanted.get("cpu", 0.0); row["memory_requested"] += wanted.get("memory", 0.0)
        found = stats.get((namespace, pod["metadata"]["name"]))
        if found:
            if found["containers"]: add("cpu", sum(c for c, _ in found["containers"].values())); add("memory", sum(m for _, m in found["containers"].values()))
            add("storage", found["storage"])
        for key, value in (rates.get(pod["metadata"]["name"]) or {}).items(): add(key, value)
    return row


def collect(reader, namespaces, rates: Rates, now=None) -> tuple[dict, dict]:
    """One reading of the whole cluster, and what each visible pod uses. Every part may fail on its own."""
    now, coverage = now or datetime.now(timezone.utc), {}

    def attempt(what, read, default):
        try: found = read()
        except ClusterError as error: coverage.setdefault(what, "not_installed" if error.missing else error.code); return default
        coverage.setdefault(what, "available"); return found
    nodes = attempt("nodes", reader.nodes, [])
    everything = attempt("requests", reader.all_pods, None) if nodes else None
    reserved, by_namespace, stats, summaries = {}, {}, {}, {}
    for pod in everything or []:
        if pod.get("metadata", {}).get("namespace") in namespaces: by_namespace.setdefault(pod["metadata"]["namespace"], []).append(pod)
        on = pod.get("spec", {}).get("nodeName")
        if not on or pod.get("status", {}).get("phase") in ("Succeeded", "Failed"): continue
        total = reserved.setdefault(on, {"pods": 0}); total["pods"] += 1
        for k, v in pod_request(pod).items(): total[k] = total.get(k, 0.0) + v
    failed = None
    for node in nodes:
        try: summaries[node["metadata"]["name"]] = reader.node_stats(node)
        except ClusterError as error: failed = error.code
    if nodes: coverage["stats"] = "available" if len(summaries) == len(nodes) else "partial" if summaries else failed
    if failed and summaries: coverage["stats_reason"] = failed
    fallback = {}
    if len(summaries) < len(nodes):
        for m in attempt("metrics_server", reader.node_metrics, []):
            fallback[m["metadata"]["name"]] = {"cpu": quantity(m.get("usage", {}).get("cpu")), "memory": quantity(m.get("usage", {}).get("memory"))}
    rows = []
    for node in nodes:
        name = node["metadata"]["name"]; summary = summaries.get(name)
        if summary: stats.update(pod_stats(summary))
        rows.append(node_row(node, (summary or {}).get("node"), fallback.get(name), None if everything is None else reserved.get(name, {"pods": 0}), rates.per_second((reader.cfg.id, name), (summary or {}).get("node"))))
    volumes, quotas, jobs, spaces, usage = [], [], [], [], {}
    for ns in namespaces:
        pods = by_namespace.get(ns, []) if everything is not None else attempt("pods", lambda: reader.pods(ns), [])
        speed = {}
        for pod in pods:
            name = pod["metadata"]["name"]; found = stats.get((ns, name))
            if not found: continue
            speed[name] = rates.per_second((reader.cfg.id, ns, name), found["raw"])
            usage[ns, name] = {"containers": found["containers"], "storage": found["storage"], **speed[name]}
        mine = volume_rows(ns, attempt("volumes", lambda: reader.optional(ns, "volumes"), []), pods, stats)
        volumes += mine
        quotas += quota_rows(ns, attempt("quotas", lambda: reader.optional(ns, "quotas"), []))
        jobs += job_rows(ns, attempt("jobs", lambda: reader.optional(ns, "jobs"), []), attempt("jobs", lambda: reader.optional(ns, "cronjobs"), []))
        spaces.append(namespace_row(ns, pods, stats, mine, speed))
    rates.forget(now - timedelta(minutes=30))
    return {"cluster_id": reader.cfg.id, "at": now.isoformat(), "coverage": coverage, "nodes": rows, "namespaces": spaces, "volumes": volumes, "quotas": quotas, "jobs": jobs}, usage


def samples(doc) -> list[dict]:
    """What is worth drawing over time."""
    rows = []
    def add(kind, namespace, name, metric, value, total=None):
        if value is not None: rows.append({"cluster_id": doc["cluster_id"], "kind": kind, "namespace": namespace, "name": name, "metric": metric, "value": float(value), "total": total})
    for n in doc["nodes"]:
        for metric in ("cpu", "memory", "disk", "pids"): add("node", "", n["name"], metric, n[metric]["used"], n[metric]["total"])
        for metric in ("rx", "tx"): add("node", "", n["name"], metric, n["network"][metric])
    for v in doc["volumes"]: add("volume", v["namespace"], v["name"], "disk", v["used"], v["total"])
    return rows


def days_until_full(rows) -> float | None:
    """A straight line through the readings of a disk. None while it is too early to tell or nothing is growing."""
    points = [(r["bucket"].timestamp() / 86400, r["value_sum"] / r["samples"]) for r in rows]
    if len(points) < 12 or points[-1][0] - points[0][0] < 0.125 or not rows[-1]["total"]: return None
    x0, y0 = sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)
    slope = sum((x - x0) * (y - y0) for x, y in points) / sum((x - x0) ** 2 for x, _ in points)
    # Less than one percent a day is noise from logs being rotated.
    if slope * 100 < rows[-1]["total"]: return None
    return round(max(0.0, rows[-1]["total"] - points[-1][1]) / slope, 1)


def trends(telemetry, cluster_id, now) -> dict:
    """(kind, namespace, name) to the days left until that disk is full."""
    groups: dict = {}
    for r in telemetry.resource_usage(cluster_id, now - timedelta(hours=48), metric="disk"): groups.setdefault((r["kind"], r["namespace"], r["name"]), []).append(r)
    return {key: days for key, rows in groups.items() if (days := days_until_full(rows)) is not None}


def finding(check, level, namespace, target, **facts):
    return {"check": check, "level": level, "namespace": namespace, "target": target, "facts": facts}


def summary(doc) -> dict:
    """The cluster as one machine, and whether it could lose its largest node."""
    nodes = [n for n in doc["nodes"] if n["ready"]]
    def total(part, key):
        values = [n[part][key] for n in nodes]
        return sum(values) if values and None not in values else None
    out = {"nodes": len(doc["nodes"]), "ready": len(nodes), "pods": total("pods", "used"), "pods_total": total("pods", "total")}
    for part in ("cpu", "memory", "disk"):
        out[part] = {"used": total(part, "used"), "total": total(part, "total")}
        if part != "disk": out[part] |= {"requested": total(part, "requested"), "allocatable": total(part, "allocatable")}
    out["rx"], out["tx"] = total("network", "rx"), total("network", "tx")
    workers = [n for n in nodes if not n["cordoned"]]
    out["survives_node_loss"] = None
    if len(workers) > 1 and None not in (out["cpu"]["requested"], out["memory"]["requested"]):
        out["survives_node_loss"] = all(sum(n[p]["allocatable"] or 0 for n in workers) - max(n[p]["allocatable"] or 0 for n in workers) >= out[p]["requested"] for p in ("cpu", "memory"))
    return out


def judge(doc, full_in=None, now=None) -> list[dict]:
    """What needs attention, most urgent first."""
    now, full_in, items = now or datetime.now(timezone.utc), full_in or {}, []
    for n in doc["nodes"]:
        name = n["name"]
        if not n["ready"]: items.append(finding("node_down", "high", "", name)); continue
        for p in n["pressures"]: items.append(finding("node_pressure", "high", "", name, condition=p))
        for part in ("disk", "memory", "cpu", "pids", "pods"):
            value, days, (warn, urgent) = n[part]["percent"], full_in.get(("node", "", name)) if part == "disk" else None, LIMITS[part]
            if (value or 0) < warn and (days is None or days > 4 or (value or 0) < 50): continue
            items.append(finding("node_" + part, "high" if value >= urgent or (days is not None and days <= 1) else "medium", "", name, used_percent=value, **({"days_left": days} if days is not None and days <= 30 else {})))
        inodes = max((f["inodes_percent"] or 0 for f in (n["disk"], n["image_disk"]) if f), default=0)
        if inodes >= LIMITS["inodes"][0]: items.append(finding("node_inodes", "high" if inodes >= LIMITS["inodes"][1] else "medium", "", name, used_percent=inodes))
        image = n["image_disk"]
        if image and (image["percent"] or 0) >= LIMITS["disk"][0]: items.append(finding("node_image_disk", "high" if image["percent"] >= LIMITS["disk"][1] else "medium", "", name, used_percent=image["percent"]))
    total = summary(doc)
    for part in ("cpu", "memory"):
        reserved = percent(total[part]["requested"], total[part]["allocatable"])
        if reserved is not None and reserved >= 90: items.append(finding("cluster_full", "medium", "", part, used_percent=reserved))
    if total["survives_node_loss"] is False: items.append(finding("node_loss", "medium", "", max((n for n in doc["nodes"] if n["ready"]), key=lambda n: n["memory"]["allocatable"] or 0)["name"]))
    for v in doc["volumes"]:
        days, used = full_in.get(("volume", v["namespace"], v["name"])), max(v["percent"] or 0, v["inodes_percent"] or 0)
        if v["phase"] == "Lost" or (v["phase"] == "Pending" and v["used_by"] and age(v["created_at"], now) > 600): items.append(finding("volume_unbound", "high", v["namespace"], v["name"], phase=v["phase"]))
        elif used >= 80 or (days is not None and days <= 4 and used >= 50):
            items.append(finding("volume", "high" if used >= 90 or (days is not None and days <= 1) else "medium", v["namespace"], v["name"], used_percent=used, **({"days_left": days} if days is not None and days <= 30 else {})))
    for q in doc["quotas"]:
        if (q["percent"] or 0) >= 90: items.append(finding("quota", "high" if q["percent"] >= 100 else "medium", q["namespace"], q["name"], resource=q["resource"], used_percent=q["percent"]))
    for j in doc["jobs"]:
        if j["failed"] and not j["suspended"]: items.append(finding("job_failed", "medium", j["namespace"], j["kind"] + "/" + j["name"], reason=j["reason"] or ""))
    return sorted(items, key=lambda i: (i["level"] != "high", i["check"], i["namespace"], i["target"]))


def incidents(cluster_id, items) -> list[dict]:
    """The findings that stop something from working, one for each thing, ready for foresight.open_incidents."""
    chosen: dict = {}
    for i in items:
        if i["level"] != "high" or i["check"] in ("quota",): continue
        node = i["check"].startswith("node_")
        chosen.setdefault((node, i["namespace"], i["target"]), {**i, "cluster_id": cluster_id, "namespace": CLUSTER_WIDE if node else i["namespace"], "deadline": None})
    return list(chosen.values())


def view(doc, scopes, full_in, now) -> dict:
    """Only what this person may see. Nodes belong to everyone who may see the cluster; the rest goes by namespace."""
    allowed = scopes[doc["cluster_id"]]
    out = {**doc, **{part: [r for r in doc[part] if r["namespace"] in allowed] for part in ("volumes", "quotas", "jobs")}, "namespaces": [r for r in doc["namespaces"] if r["name"] in allowed]}
    for n in out["nodes"]: n["days_left"] = full_in.get(("node", "", n["name"]))
    for v in out["volumes"]: v["days_left"] = full_in.get(("volume", v["namespace"], v["name"]))
    return {**out, "summary": summary(doc), "findings": judge(out, full_in, now), "stale": now - datetime.fromisoformat(doc["at"]) > timedelta(minutes=5)}
