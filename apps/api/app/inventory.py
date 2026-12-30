"""A snapshot of each namespace every minute: workloads, how traffic reaches them, and what changed since the last one.

Nothing here writes to Kubernetes. Specs are reduced to the fields shown on screen; environment values never leave
this module, and only a hash of the whole template is kept to notice that something in it changed.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

from aiops_actions import content_hash
from aiops_scrubber import scrub_text

from .clusters import KINDS, ClusterError, gitops_owner
from .workloads import workload_of

KIND = "inventory"
REVISION = "deployment.kubernetes.io/revision"
STALE = timedelta(minutes=5)
MANAGERS = (("argocd", "Argo CD"), ("kustomize-controller", "Flux"), ("helm-controller", "Flux"), ("helm", "Helm"), ("terraform", "Terraform"),
            ("kubectl", "kubectl"), ("kube-controller-manager", "Kubernetes"), ("aiops", "AIOps"))


def quantity(value, cpu=False) -> float | None:
    """'250m' -> 0.25, '64Mi' -> 67108864. None when absent or unreadable."""
    match = re.fullmatch(r"([0-9.]+(?:[eE][-+]?\d+)?)(n|u|m|k|M|G|T|P|Ki|Mi|Gi|Ti|Pi)?", str(value)) if value is not None else None
    if match is None: return None
    scale = {None: 1, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "P": 1e15,
             "Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "Pi": 2**50}[match[2]]
    return float(match[1]) * scale


def changed_by(meta) -> str | None:
    """The tool that wrote the spec last. Status updates by controllers are ignored."""
    entries = [e for e in meta.get("managedFields") or [] if e.get("subresource") != "status" and e.get("time") and e.get("manager")]
    if not entries: return None
    manager = max(entries, key=lambda e: e["time"])["manager"]
    return next((label for prefix, label in MANAGERS if manager.startswith(prefix)), re.sub(r"[^A-Za-z0-9 ._-]", "", manager)[:40])


def blocked(status) -> str | None:
    """Why Kubernetes refuses to create the pods. There is no pod then, so nothing else would show it."""
    refused = next((c for c in status.get("conditions") or [] if c.get("type") == "ReplicaFailure" and c.get("status") == "True"), None)
    return scrub_text(str(refused.get("message") or refused.get("reason") or "unknown"))[:300] if refused else None


HOSTS = re.compile(r"(?://(?![^/\s]*@)|@)([a-z0-9][a-z0-9.-]*)|(?<![\w.-])([a-z][a-z0-9.-]*):\d{2,5}\b")
HOST_SETTING = re.compile(r"HOST|URL|URI|ADDR|SERVER|ENDPOINT|BROKER|UPSTREAM", re.IGNORECASE)


def called_hosts(template) -> list[str]:
    """Host names that a workload is configured to call. Only the names are returned; the values they stand in may hold passwords."""
    found = set()
    for c in template.get("spec", {}).get("containers", []):
        for name, value in [*((e.get("name", ""), e["value"]) for e in c.get("env") or [] if isinstance(e.get("value"), str)),
                            *(("", str(a)) for a in [*(c.get("command") or []), *(c.get("args") or [])])]:
            found |= {a or b for a, b in HOSTS.findall(value[:4000])}
            if HOST_SETTING.search(name) and re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", value): found.add(value)
    return sorted(found)[:200]


def service_called(host, namespace, services) -> str | None:
    """'orders-db' or 'orders-db.shop.svc.cluster.local' as namespace/service. Other hosts are not services of this cluster."""
    parts = host.rstrip(".").split(".")
    if len(parts) == 1 or parts[1:] == [namespace]: return f"{namespace}/{parts[0]}" if parts[0] in services else None
    return f"{parts[1]}/{parts[0]}" if len(parts) >= 3 and parts[2] == "svc" else None


def config_names(template) -> list[str]:
    """ConfigMaps the pods read, so that a change of one can be tied to the workloads it reaches. Names only."""
    spec = template.get("spec", {})
    found = {(v.get("configMap") or {}).get("name") for v in spec.get("volumes") or []}
    found |= {(s.get("configMap") or {}).get("name") for v in spec.get("volumes") or [] for s in (v.get("projected") or {}).get("sources") or []}
    for c in [*(spec.get("containers") or []), *(spec.get("initContainers") or [])]:
        found |= {(e.get("configMapRef") or {}).get("name") for e in c.get("envFrom") or []}
        found |= {((e.get("valueFrom") or {}).get("configMapKeyRef") or {}).get("name") for e in c.get("env") or []}
    return sorted(found - {None})[:50]


def workload_row(kind, obj) -> dict:
    meta, spec, status = obj.get("metadata", {}), obj.get("spec", {}), obj.get("status", {})
    template = spec.get("template", {})
    containers = template.get("spec", {}).get("containers", [])
    daemon = kind == "DaemonSet"
    return {"kind": kind, "name": meta["name"], "replicas": status.get("desiredNumberScheduled", 0) if daemon else spec.get("replicas", 1),
            "ready": status.get("numberReady", 0) if daemon else status.get("readyReplicas", 0),
            "images": {c["name"]: c.get("image", "") for c in containers},
            "resources": {c["name"]: {k: dict((c.get("resources") or {}).get(k) or {}) for k in ("requests", "limits")} for c in containers},
            "template_hash": content_hash(template), "revision": (meta.get("annotations") or {}).get(REVISION),
            "changed_by": changed_by(meta), "gitops": gitops_owner(obj), "chart": str((meta.get("labels") or {}).get("helm.sh/chart", ""))[:100] or None,
            "blocked": blocked(status), "labels": template.get("metadata", {}).get("labels") or {}, "hosts": called_hosts(template), "configs": config_names(template),
            "api_versions": sorted({e["apiVersion"] for e in meta.get("managedFields") or [] if e.get("apiVersion")})}


def pod_row(pod) -> dict:
    statuses = pod.get("status", {}).get("containerStatuses") or []
    return {"name": pod["metadata"]["name"], "phase": pod.get("status", {}).get("phase", "Unknown"), "node": pod.get("spec", {}).get("nodeName"),
            "ready": bool(statuses) and all(c.get("ready") for c in statuses), "restarts": sum(c.get("restartCount", 0) for c in statuses)}


def snapshot(reader, namespace, now=None, configmaps=False) -> dict:
    now = now or datetime.now(timezone.utc)
    rows, coverage = {}, {}
    for kind in KINDS:
        for obj in reader.workloads(namespace, kind):
            rows[kind, obj["metadata"]["name"]] = workload_row(kind, obj)
    pod_labels = []
    for pod in reader.pods(namespace):
        key = workload_of(pod); pod_labels.append(pod["metadata"].get("labels") or {})
        if key not in rows:
            if pod.get("status", {}).get("phase") == "Succeeded": continue
            rows[key] = {"kind": key[0], "name": key[1], "replicas": None, "ready": None, "images": {}, "resources": {}, "gitops": [], "chart": None,
                         "template_hash": None, "revision": None, "changed_by": None, "labels": pod["metadata"].get("labels") or {}, "api_versions": []}
        rows[key].setdefault("pods", []).append(pod_row(pod))

    def optional(what, read):
        try:
            found = read()
            coverage[what] = "available"
            return found
        except ClusterError as error:
            coverage[what] = "not_installed" if error.missing else error.code
            return []
    workloads = sorted(rows.values(), key=lambda w: (w["kind"], w["name"]))
    services = []
    for s in optional("services", lambda: reader.optional(namespace, "services")):
        selector = s.get("spec", {}).get("selector") or {}
        services.append({"name": s["metadata"]["name"], "type": s.get("spec", {}).get("type", "ClusterIP"),
                         "ip": s.get("spec", {}).get("clusterIP"), "ports": [p.get("port") for p in s.get("spec", {}).get("ports") or []][:20],
                         # Labels may be added to a running pod, for example to mark the leader, so the pods count too.
                         "matches": not selector or any(selector.items() <= labels.items() for labels in [*pod_labels, *(w["labels"] for w in workloads)]),
                         "targets": [w["kind"] + "/" + w["name"] for w in workloads if selector and selector.items() <= w["labels"].items()]})
    ingresses = []
    for i in optional("ingresses", lambda: reader.optional(namespace, "ingresses")):
        spec = i.get("spec", {})
        backends = [spec.get("defaultBackend") or {}, *(p.get("backend") or {} for r in spec.get("rules") or [] for p in (r.get("http") or {}).get("paths") or [])]
        ingresses.append({"name": i["metadata"]["name"], "hosts": sorted({r["host"] for r in spec.get("rules") or [] if r.get("host")})[:50],
                          "tls_hosts": sorted({h for t in spec.get("tls") or [] for h in t.get("hosts") or []})[:50],
                          "services": sorted({b["service"]["name"] for b in backends if b.get("service", {}).get("name")})})
    autoscalers = [{"name": h["metadata"]["name"], "target": f"{h['spec']['scaleTargetRef'].get('kind')}/{h['spec']['scaleTargetRef'].get('name')}",
                    "min": h["spec"].get("minReplicas", 1), "max": h["spec"].get("maxReplicas"), "current": h.get("status", {}).get("currentReplicas")}
                   for h in optional("autoscalers", lambda: reader.optional(namespace, "autoscalers"))]
    result = {"cluster_id": reader.cfg.id, "namespace": namespace, "at": now.isoformat(), "coverage": coverage, "services": services,
              "ingresses": ingresses, "autoscalers": autoscalers}
    if configmaps:
        versions = optional("configmaps", lambda: reader.configmap_versions(namespace))
        if coverage["configmaps"] == "available": result["configmaps"] = versions
    names = {s["name"] for s in services}
    for w in workloads:
        w.pop("labels")
        w["calls"] = sorted({found for host in w.pop("hosts", []) if (found := service_called(host, namespace, names))})
    return {**result, "workloads": workloads}


def differences(old, new, now) -> list[dict]:
    """Changes between two snapshots of one namespace. The first snapshot is a starting point, not a change."""
    if old is None: return []
    before = {(w["kind"], w["name"]): w for w in old["workloads"]}
    after = {(w["kind"], w["name"]): w for w in new["workloads"]}
    autoscaled = {a["target"] for a in new["autoscalers"]}
    # Autoscalers that cannot be read may still have done it. None says so; leaving it out would blame a person.
    readable = new.get("coverage", {}).get("autoscalers", "available") == "available"
    found = []

    def add(key, what, **details):
        found.append({"workload": key[0] + "/" + key[1], "change": what, "by": (after.get(key) or before.get(key) or {}).get("changed_by"), **details})
    for key, w in after.items():
        if w["template_hash"] is None: continue  # bare pods and jobs come and go
        o = before.get(key)
        if o is None:
            add(key, "created", details=[{"field": "image", "container": c, "before": None, "after": image} for c, image in w["images"].items()])
            continue
        images = [{"field": "image", "container": c, "before": o["images"].get(c), "after": image} for c, image in w["images"].items() if o["images"].get(c) != image]
        resources = [{"field": "resources", "container": c, "before": o["resources"].get(c), "after": r} for c, r in w["resources"].items() if o["resources"].get(c) != r]
        if images: add(key, "image", details=images + resources)
        elif resources: add(key, "resources", details=resources)
        elif o["template_hash"] != w["template_hash"]: add(key, "config", details=[])
        if o["replicas"] != w["replicas"] and w["kind"] != "DaemonSet":
            add(key, "scaled", details=[{"field": "replicas", "container": None, "before": o["replicas"], "after": w["replicas"]}],
                **({"automatic": True} if "/".join(key) in autoscaled else {} if readable else {"automatic": None}))
    for key, o in before.items():
        if key not in after and o["template_hash"] is not None: add(key, "deleted", details=[])
    if "configmaps" in old and "configmaps" in new:
        # Leader election and controllers rewrite some ConfigMaps every few seconds; those are not releases.
        for name in sorted(set(old["configmaps"]) | set(new["configmaps"])):
            if old["configmaps"].get(name) != new["configmaps"].get(name) and not re.search(r"(leader|lock|lease|kube-root-ca)", name):
                found.append({"workload": "ConfigMap/" + name, "change": "config", "by": None, "details": []})
    result = []
    for index, item in enumerate(found):
        key = f"{new['cluster_id']}/{new['namespace']}/{index}/{new['at']}"
        result.append({"id": hashlib.sha256(key.encode()).hexdigest()[:32], "cluster_id": new["cluster_id"], "namespace": new["namespace"], "at": now, **item})
    return result


def refresh(reader, namespace, documents, telemetry, now=None, configmaps=False) -> dict:
    now = now or datetime.now(timezone.utc)
    key = f"{reader.cfg.id}/{namespace}"
    old, new = documents.get(KIND, key), snapshot(reader, namespace, now, configmaps)
    seen = {(w["kind"], w["name"]): w.get("first_seen") for w in (old or {}).get("workloads", [])}
    for w in new["workloads"]:
        # Unknown on the very first scan: those workloads were there before anyone was looking.
        w["first_seen"] = seen.get((w["kind"], w["name"]), None if old is None else now.isoformat())
    if old and new["coverage"].get("autoscalers") != "available": new["autoscalers"] = old["autoscalers"]  # the last known ones
    changes = differences(old, new, now)
    if changes: telemetry.add_changes(changes)
    documents.put(KIND, key, new)
    return {"workloads": len(new["workloads"]), "changes": len(changes)}


def pod_sizes(pod) -> dict:
    """What all containers of a pod may use together. One container without a value leaves the pod without that limit."""
    sizes = {}
    for resource in ("cpu", "memory"):
        for kind in ("request", "limit"):
            values = [quantity(((c.get("resources") or {}).get(kind + "s") or {}).get(resource)) for c in pod.get("spec", {}).get("containers", [])]
            sizes[f"{resource}_{kind}"] = sum(values) if values and None not in values else None
    return sizes


def from_metrics_server(reader, namespace) -> dict:
    found = {}
    for pod in reader.optional(namespace, "usage"):
        sizes = {c["name"]: (quantity(c.get("usage", {}).get("cpu")), quantity(c.get("usage", {}).get("memory"))) for c in pod.get("containers", [])}
        found[pod.get("metadata", {}).get("name")] = {"containers": {k: v for k, v in sizes.items() if None not in v}}
    return found


def usage_rows(reader, namespace, measured=None) -> tuple[list[dict], list[dict]]:
    """Current CPU cores and memory bytes, per container (the busiest pod stands for the workload) and per pod.

    measured: pod name to what its node reported. Without it, metrics-server is asked."""
    pods = {p["metadata"]["name"]: p for p in reader.pods(namespace)}
    peak, by_pod = {}, []
    for name, found in (measured or from_metrics_server(reader, namespace)).items():
        if name not in pods: continue
        workload, whole = "/".join(workload_of(pods[name])), [0.0, 0.0]
        for container, (cpu, memory) in found["containers"].items():
            row = peak.setdefault((workload, container), {"cluster_id": reader.cfg.id, "namespace": namespace, "workload": workload, "container": container, "cpu": 0.0, "memory": 0.0})
            row["cpu"], row["memory"] = max(row["cpu"], cpu), max(row["memory"], memory)
            whole = [whole[0] + cpu, whole[1] + memory]
        if whole[1]: by_pod.append({"cluster_id": reader.cfg.id, "namespace": namespace, "pod": name, "workload": workload, "cpu": whole[0], "memory": whole[1], **pod_sizes(pods[name]),
                                      **{k: found.get(k) for k in ("rx", "tx", "storage")}})
    return list(peak.values()), by_pod


def snapshots(documents, scopes) -> list[dict]:
    return [s for _, s in documents.list(KIND, 5000) if s["namespace"] in scopes.get(s["cluster_id"], ())]
