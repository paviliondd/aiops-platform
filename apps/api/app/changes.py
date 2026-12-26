"""Recent rollouts of a workload, read from retained ReplicaSets. A lead for diagnosis, not proof of cause."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .clusters import ClusterError

WINDOW = timedelta(hours=24)
REVISION = "deployment.kubernetes.io/revision"


def _images(rs):
    return {c.get("name"): c.get("image") for c in rs.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])}


def rollouts(sets, now=None):
    """Newest first. sets must all belong to one Deployment."""
    now = now or datetime.now(timezone.utc)
    ordered = []
    for rs in sets:
        meta = rs.get("metadata", {})
        try:
            created = datetime.fromisoformat(meta["creationTimestamp"].replace("Z", "+00:00"))
            revision = int((meta.get("annotations") or {})[REVISION])
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        ordered.append((revision, created, rs))
    ordered.sort(key=lambda item: item[0], reverse=True)
    result = []
    for index, (revision, created, rs) in enumerate(ordered):
        if now - created > WINDOW:
            continue
        previous = ordered[index + 1] if index + 1 < len(ordered) else None
        before = _images(previous[2]) if previous else {}
        result.append({"revision": revision, "previous_revision": previous[0] if previous else None,
                       "at": created.isoformat(), "minutes_ago": round((now - created).total_seconds() / 60),
                       "image_changes": [{"container": name, "before": before.get(name), "after": image}
                                         for name, image in _images(rs).items() if previous and before.get(name) != image]})
    return result[:5]


def recent_changes(reader, namespace, owner):
    workload = owner.get("workload") or {}
    if workload.get("kind") != "Deployment":
        return []
    try:
        sets = [rs for rs in reader.replicasets(namespace)
                if any(ref.get("controller") is True and ref.get("uid") == workload["uid"]
                       for ref in rs.get("metadata", {}).get("ownerReferences", []))]
    except ClusterError:
        return []
    return rollouts(sets)
