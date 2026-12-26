"""Identify the workload behind a pod without extra API calls.

Pods come and go; the workload is what people own, so incidents and log patterns are grouped by it.
"""
import re


def workload_of(pod: dict) -> tuple[str, str]:
    meta = pod.get("metadata", {})
    owners = meta.get("ownerReferences") or []
    owner = next((o for o in owners if o.get("controller")), owners[0] if owners else None)
    if owner is None:
        return "Pod", meta.get("name", "unknown")
    kind, name = owner.get("kind", "Pod"), owner.get("name", "unknown")
    if kind == "ReplicaSet":
        template = (meta.get("labels") or {}).get("pod-template-hash")
        if template and name.endswith("-" + template):
            return "Deployment", name[: -len(template) - 1]
    if kind == "Job":
        scheduled = re.fullmatch(r"(.+)-\d{8,}", name)
        if scheduled:
            return "CronJob", scheduled.group(1)
    return kind, name


def workload_key(cluster_id: str, namespace: str, kind: str, name: str) -> dict:
    """Identity hashed into an incident fingerprint."""
    return {"v": 2, "cluster": cluster_id, "namespace": namespace, "kind": kind, "name": name}
