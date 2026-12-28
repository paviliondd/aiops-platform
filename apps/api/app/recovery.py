"""Watch a change for ten minutes and undo it when the workload does not become healthy.

The undo step is not a decision of this module. It is part of what the reviewers approved: the exact inverse change is
stored inside the approved, hashed request, runs at most once, only inside the window, and only while the workload is
still exactly as this change left it. If anyone changed it since, nothing is touched and a person decides.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aiops_actions import content_hash, parse_action

from .approvals import EXECUTED, _policy_input
from .clusters import ClusterError, gitops_owner
from .incident_history import _time, event
from .revisions import resolve_revision
from .watchdog import prometheus_values
from .workloads import workload_of

WINDOW = timedelta(minutes=10)
EVERY = timedelta(seconds=60)
SETTLE = timedelta(minutes=3)   # a rollout needs a moment before a failure means anything
CONFIRM = 3                     # one bad or good minute decides nothing
BROKEN = {"CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "InvalidImageName", "CreateContainerConfigError", "CreateContainerError", "RunContainerError"}


def inverse(action: dict, snapshot: dict) -> dict | None:
    """The change that restores the values from before. None when there is no exact inverse."""
    if action["type"] == "scale":
        return {**action, "replicas": snapshot["replicas"]} if snapshot.get("replicas") else None
    if action["type"] == "patch_resource":
        before = {c["name"]: c["resources"] for c in snapshot["resources"]}
        containers = []
        for container in action["patch"]["spec"]["template"]["spec"]["containers"]:
            resources = {}
            for category, values in container["resources"].items():
                resources[category] = {name: before.get(container["name"], {}).get(category, {}).get(name) for name in values}
                # Removing a value that did not exist cannot be expressed, and an approximation is not an inverse.
                if None in resources[category].values(): return None
            containers.append({"name": container["name"], "resources": resources})
        return {**action, "patch": {"spec": {"template": {"spec": {"containers": containers}}}}}
    if action["type"] == "rollout_undo" and snapshot.get("revision"):
        return {**action, "to_revision": snapshot["revision"]}
    return None  # a restart changes nothing that could be restored


def plan_rollback(action: dict, current: dict, snapshot: dict) -> dict | None:
    """What goes into the approval, so reviewers see and sign the undo step together with the change."""
    revision = (current["metadata"].get("annotations") or {}).get("deployment.kubernetes.io/revision", "")
    undo = inverse(action, {**snapshot, "revision": int(revision) if str(revision).isdigit() else None})
    if undo is None: return None
    template = {"template_hash": content_hash(current["spec"]["template"])} if undo["type"] == "rollout_undo" else {}
    return {"action": undo, "window_minutes": int(WINDOW.total_seconds() // 60), **template}


def look(workload, pods, metrics, cfg, since) -> dict:
    """One look at the workload. broken: evidence of failure. progressing: not ready yet, which may still turn out fine."""
    spec, status, meta = workload["spec"], workload.get("status", {}), workload["metadata"]
    since = since.replace(microsecond=0) - timedelta(seconds=1)  # Kubernetes stores whole seconds
    created = [p for p in pods if (_time(p["metadata"].get("creationTimestamp")) or since) > since]
    reasons = set()
    for pod in created or pods:
        found = pod.get("status", {})
        for c in (found.get("containerStatuses") or []) + (found.get("initContainerStatuses") or []):
            waiting = ((c.get("state") or {}).get("waiting") or {}).get("reason")
            if waiting in BROKEN: reasons.add(waiting)
            stopped = (c.get("lastState") or {}).get("terminated") or {}
            if (_time(stopped.get("finishedAt")) or since) > since and stopped.get("exitCode") != 0: reasons.add("restarted")
    if any(c.get("type") == "Progressing" and c.get("status") == "False" for c in status.get("conditions") or []): reasons.add("rollout_stuck")
    if metrics["status"] == "available":
        if metrics["error_rate"] > cfg.max_error_rate: reasons.add("error_rate")
        if metrics["latency_seconds"] > cfg.max_latency_seconds: reasons.add("latency")
    if reasons: return {"state": "broken", "reasons": sorted(reasons)}
    daemon = workload.get("kind") == "DaemonSet"
    wanted = status.get("desiredNumberScheduled", 0) if daemon else spec.get("replicas", 1)
    ready = [status.get(k, 0) for k in (("numberAvailable", "numberReady", "updatedNumberScheduled") if daemon else ("availableReplicas", "readyReplicas", "updatedReplicas"))]
    if status.get("observedGeneration", 0) < meta.get("generation", 0): return {"state": "progressing", "reasons": ["rollout"]}
    if any(n < wanted for n in ready): return {"state": "progressing", "reasons": ["not_ready"]}
    if not daemon and status.get("replicas", 0) != wanted: return {"state": "progressing", "reasons": ["rollout"]}
    return {"state": "healthy", "reasons": []}


def decide(samples, elapsed) -> str | None:
    """None while it is too early to say."""
    last = [s["state"] for s in samples[-CONFIRM:]]
    if len(last) == CONFIRM and elapsed >= SETTLE and set(last) == {"broken"}: return "degraded"
    if elapsed < WINDOW: return None
    if len(last) == CONFIRM and set(last) == {"healthy"}: return "healthy"
    return "unknown" if not last or "unreadable" in last else "degraded"


def _incident(service, binding):
    store = getattr(service, "incidents", None)
    return store.get(binding["incident_id"]) if store is not None and binding.get("incident_id") else None


def tell_incident(service, binding, kind, now, **details):
    """Put the outcome on the timeline of the incident, where people look for it."""
    if _incident(service, binding) is None: return

    def change(doc):
        event(doc, kind, now.isoformat(), **details)
        return doc
    service.incidents.mutate(binding["incident_id"], change)


def _cluster(service, binding):
    cfg = service.registry.get(binding["cluster_id"])
    if content_hash(cfg.model_dump(mode="json")) != binding["registry_hash"]: raise ClusterError("watchdog_configuration_changed", 409)
    return cfg


def sample(service, approval, now, since) -> dict:
    binding, action = approval.doc()["binding"], approval.doc()["actions"][0]
    cfg = _cluster(service, binding)
    reader = service.reader_factory(cfg)
    workload = reader.workload(action["namespace"], action["kind"], action["name"])
    if workload["metadata"]["uid"] != binding["target"]["uid"]: raise ClusterError("watchdog_target_replaced", 409)
    pods = [p for p in reader.pods(action["namespace"]) if workload_of(p) == (action["kind"], action["name"]) and not p["metadata"].get("deletionTimestamp")]
    metrics = prometheus_values(cfg, action["namespace"], action["name"])
    seen = look(workload, pods, metrics, cfg, since)
    row = _incident(service, binding)
    if seen["state"] == "healthy" and row and row["observation"]["state"] == "observed" and (_time(row["observation"]["checked_at"]) or since) > since:
        seen = {"state": "progressing", "reasons": ["incident_still_seen"]}
    return {"at": now.isoformat(), **seen, "metrics": metrics["status"]}


def watch(service, key, now=None) -> dict:
    """Take one look when it is due and conclude when there is enough to go on. Safe to call as often as you like."""
    now = now or datetime.now(timezone.utc)
    row = service.store.get(key)
    if row.get("recovery") or row.get("state") != "succeeded": return row
    approval, samples, since = service.approvals.get(key), row.get("watch") or [], _time(row["claimed_at"])
    if samples and now - _time(samples[-1]["at"]) < EVERY - timedelta(seconds=5): return row
    try:
        found = sample(service, approval, now, since)
    except ClusterError as error:
        found = {"at": now.isoformat(), "state": "unreadable", "reasons": [error.code], "metrics": "unavailable"}
    row = service.store.get(key)  # a rollback approval may have been attached while the cluster was being read
    row["watch"] = [*(row.get("watch") or []), found][-20:]
    verdict = "unknown" if found["reasons"] and found["reasons"][0].startswith("watchdog_") else decide(row["watch"], now - since)
    if verdict:
        row["recovery"] = {"verdict": verdict, "at": now.isoformat(), "reasons": found["reasons"],
                           # Without metrics nobody measured errors or latency, and the page says so.
                           "basis": "metrics" if found["metrics"] == "available" else "workload"}
    service.store.save(key, row)
    if verdict:
        service.audit.record("watchdog", "execution.recovery_" + verdict, key, {"basis": row["recovery"]["basis"], "reasons": found["reasons"]})
        tell_incident(service, approval.doc()["binding"], "recovery_" + verdict, now)
    return row


def undo(service, key, now=None) -> dict:
    """Run the inverse change that was approved together with this one."""
    now = now or datetime.now(timezone.utc)
    approval, row = service.approvals.get(key), service.store.get(key)
    doc = approval.doc()
    binding, plan = doc["binding"], doc["binding"].get("rollback")
    if not plan or not service.store.claim_rollback(key, {"automatic": True, "state": "claimed", "at": now.isoformat()}): return row

    def finish(state, reason=None):
        latest = service.store.get(key)
        latest["rollback"] = {"automatic": True, "state": state, "at": now.isoformat(), **({"reason": reason} if reason else {})}
        service.store.save(key, latest)
        service.audit.record("watchdog", "execution.auto_rollback_" + state, key, {"reason": reason} if reason else {})
        tell_incident(service, binding, "rolled_back" if state == "succeeded" else "rollback_failed", now)
        return latest
    wrote = False
    try:
        if approval.status != EXECUTED or content_hash(doc) != approval.action_hash: raise ClusterError("rollback_payload_changed", 409)
        if (row.get("recovery") or {}).get("verdict") != "degraded" or now > _time(row["claimed_at"]) + WINDOW + timedelta(minutes=5): raise ClusterError("rollback_window_closed", 409)
        action, by, cfg = plan["action"], row.get("executed_by") or {}, _cluster(service, binding)
        parsed = parse_action(action)
        # The policy may have changed since the approval, so it is asked again like for any other write.
        if not service.approvals.policy(_policy_input(approval.environment, by.get("username", "watchdog"), by.get("role"), action)).allow: raise ClusterError("policy_denied", 403)
        reader = service.reader_factory(cfg)
        current = reader.workload(parsed.namespace, parsed.kind, parsed.name)
        if gitops_owner(current): raise ClusterError("gitops_requires_pr", 409)
        if not row.get("after") or {"uid": current["metadata"]["uid"], "spec_hash": content_hash(current["spec"])} != row["after"]: raise ClusterError("target_changed", 409)
        extra = {}
        if parsed.type == "rollout_undo":
            _, template = resolve_revision(reader, parsed, current)
            if content_hash(template) != plan["template_hash"]: raise ClusterError("revision_changed", 409)
            extra = {"rollback_template": template}
        sandbox = service.sandbox_factory(cfg)
        preview = sandbox.preview(action, current, **extra)
        service.audit.record("watchdog", "execution.auto_rollback_started", key, {"action": action})
        wrote = True
        result = sandbox.mutate(action, current, **({"preview": preview, **extra} if extra else {}))
        return finish("unknown" if result["timed_out"] else "succeeded" if result["exit_code"] == 0 else "failed")
    except Exception as error:
        return finish("unknown" if wrote else "refused", getattr(error, "code", "unexpected_error"))
