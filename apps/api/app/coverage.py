"""What AIOps can and cannot read, in one place.

Every collector already notes per source whether it could be read. This module gathers those notes from storage, so opening the
page asks nothing of the clusters. A source nobody read is reported as unread, never as fine, and old answers do not count.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import aws_watch, foresight, inventory, resources, selfwatch, traces
from .clusters import CLUSTER_WIDE as ALL_NAMESPACES
from .clusters import EXTERNAL
from .config import settings
from .incident_history import _time

FRESH = {"inventory": timedelta(minutes=5), "resources": timedelta(minutes=5), "warnings": timedelta(minutes=30)}
# Answers that mean "you did not turn this on" rather than "this is broken".
OPTIONAL = {"prometheus_not_configured", "not_installed", "not_enabled", "not_configured", "no_data"}
NODES = "aiops-nodes"


def _rule(group, *names, verbs=("list",)): return {"apiGroups": [group], "resources": list(names), "verbs": list(verbs)}


# The smallest permission that closes each gap. Kept next to the readers' names, and equal to what the Helm chart grants.
RULES = {"workloads": _rule("apps", "deployments", "statefulsets", "daemonsets", "replicasets", verbs=("get", "list")), "pods": _rule("", "pods", "pods/log", "events", verbs=("get", "list")),
         "requests": _rule("", "pods"), "services": _rule("", "services"), "ingresses": _rule("networking.k8s.io", "ingresses"), "autoscalers": _rule("autoscaling", "horizontalpodautoscalers"),
         "configmaps": _rule("", "configmaps"), "volumes": _rule("", "persistentvolumeclaims"), "quotas": _rule("", "resourcequotas"), "jobs": _rule("batch", "jobs", "cronjobs"),
         "certificates": _rule("cert-manager.io", "certificates"), "nodes": _rule("", "nodes"), "stats": _rule("", "nodes/stats", verbs=("get",)), "metrics_server": _rule("metrics.k8s.io", "nodes", "pods")}
CLUSTER_WIDE = {"nodes", "stats", "metrics_server", "requests"}


def _state(code) -> str:
    return "read" if code == "available" else "partial" if code == "partial" else "off" if code in OPTIONAL else "gap"


def _item(what, code, cluster=None, *, namespaces=(), total=None, at=None, reason=None, **facts):
    state = _state(code)
    needs = RULES.get(what) if (reason or code) == "kubernetes_request_denied" else None
    return {"id": f"{cluster or 'platform'}/{what}", "what": what, "cluster_id": cluster, "state": state, "reason": None if state == "read" else reason or code,
            "namespaces": sorted(namespaces)[:50], "namespace_count": len(namespaces), "namespace_total": total, "at": at,
            "rule": {**needs, "scope": "cluster" if what in CLUSTER_WIDE else "namespace"} if needs else None, "facts": facts}


def _fresh(document, kind, now): return document is not None and now - (_time(document.get("at")) or now - timedelta(days=1)) <= FRESH[kind]


def _across(what, cluster, answers: dict, at):
    """One line for a source that is read per namespace."""
    failed = {ns: code for ns, code in answers.items() if code != "available"}
    if not failed: return _item(what, "available", cluster, total=len(answers), at=at)
    code = max(sorted(set(failed.values())), key=lambda c: (_state(c) == "gap", list(failed.values()).count(c)))
    if len(failed) == len(answers) or _state(code) == "off": return _item(what, code, cluster, namespaces=failed, total=len(answers), at=at)
    return _item(what, "partial", cluster, namespaces=failed, total=len(answers), at=at, reason=code)


def of_cluster(cluster, namespaces, documents, now, prometheus=False) -> list[dict]:
    snapshots = {ns: documents.get(inventory.KIND, f"{cluster}/{ns}") for ns in sorted(namespaces)}
    read = {ns: s for ns, s in snapshots.items() if _fresh(s, "inventory", now)}
    at = min((s["at"] for s in read.values()), default=None)
    items = [_across("workloads", cluster, {ns: "available" if ns in read else "stale" if s else "not_read" for ns, s in snapshots.items()}, at)] if snapshots else [
        _item("workloads", "no_namespaces", cluster, total=0)]
    for what in ("services", "ingresses", "autoscalers"):
        if read: items.append(_across(what, cluster, {ns: s["coverage"].get(what, "not_read") for ns, s in read.items()}, at))
    if read: items.append(_across("configmaps", cluster, {ns: s["coverage"].get("configmaps", "not_enabled") for ns, s in read.items()}, at))
    measured = documents.get(resources.KIND, cluster)
    known, whole = (measured or {}).get("coverage", {}), _fresh(measured, "resources", now)
    for what in ("nodes", "stats", "requests", "volumes", "quotas", "jobs"):
        code = "stale" if measured and not whole else known.get(what) or ("not_read" if not measured or what not in ("stats", "requests") else None)
        if code: items.append(_item(what, code, cluster, at=(measured or {}).get("at"), reason=known.get("stats_reason") if code == "partial" else None))
    if whole and "metrics_server" in known: items.append(_item("metrics_server", known["metrics_server"], cluster, at=measured["at"]))
    warned = documents.get(foresight.KIND, cluster)
    seen = (warned or {}).get("coverage", {}) if _fresh(warned, "warnings", now) else {}
    items.append(_item("certificates", seen.get("certificates", "not_read"), cluster, at=(warned or {}).get("at")))
    items.append(_item("prometheus", "available" if prometheus else "prometheus_not_configured", cluster, at=(warned or {}).get("at")))
    return items


def of_logs(heartbeats) -> list[dict]:
    rows = {r["id"]: r for r in heartbeats}
    items, scan, sources = [], rows.get("log-scanner"), rows.get("log-sources")
    if scan is None: items.append(_item("logs", "not_read"))
    else:
        d = scan["document"]
        if d.get("failed_namespaces") or d.get("unreadable"): items.append(_item("logs", "partial", at=scan["at"].isoformat(), reason="logs_unreadable", containers=d.get("containers", 0), unreadable=d.get("unreadable", 0), failed_namespaces=d.get("failed_namespaces", 0)))
        else: items.append(_item("logs", "available", at=scan["at"].isoformat(), containers=d.get("containers", 0)))
    if sources is None: items.append(_item("log_sources", "not_configured"))
    else:
        failed = sources["document"].get("failed") or []
        items.append(_item("log_sources", "available" if not failed else "partial" if len(failed) < sources["document"].get("sources", 0) else "source_unreachable", at=sources["at"].isoformat(),
                           reason="source_unreachable" if failed else None, names=", ".join(map(str, failed))[:300]))
    return items


def of_traces(sources, document) -> list[dict]:
    if not sources: return [_item("traces", "not_configured")]
    states = (document or {}).get("states", {})
    codes = {s.id: states.get(s.id, "not_read") for s in sources}
    failed = {k: c for k, c in codes.items() if c != "available"}
    code = "available" if not failed else "partial" if len(failed) < len(codes) else next(iter(failed.values()))
    return [_item("traces", code, at=(document or {}).get("at"), reason=next(iter(failed.values()), None), names=", ".join(failed)[:300])]


def of_aws(accounts, documents) -> list[dict]:
    if not accounts: return [_item("aws", "not_configured")]
    items = []
    for a in accounts:
        found = documents.get(aws_watch.KIND, a.id)
        codes = (found or {}).get("coverage") or {"-/aws": "not_read"}
        failed = {k: c for k, c in codes.items() if c != "available"}
        code = "available" if not failed else "partial" if len(failed) < len(codes) else next(iter(failed.values()))
        items.append({**_item("aws", code, at=(found or {}).get("at"), reason=next(iter(failed.values()), None), account=a.id, parts=", ".join(sorted(failed))[:600]), "id": f"platform/aws/{a.id}"})
    return items


def of_backup(heartbeats, documents, now) -> list[dict]:
    state, last = selfwatch.stored_backup_state(heartbeats, documents, now), next((r for r in heartbeats if r["id"] == "backup"), None)
    if state == "unknown": return []  # the first night has not come yet
    code = {"off": "not_configured", "up": "available"}.get(state) or ("no_new_backup" if last else "no_backup_yet")
    return [_item("backup", code, at=last["at"].isoformat() if last else None)]


def items_for(scopes, registry, documents, heartbeats, now) -> list[dict]:
    """Everything one person may see. scopes comes from visible_scopes."""
    items = []
    for cluster, namespaces in scopes.items():
        if cluster != EXTERNAL: items += of_cluster(cluster, namespaces - {ALL_NAMESPACES}, documents, now, bool(registry.clusters[cluster].prometheus_url))
    # These belong to no cluster, so only people who may see every cluster see them.
    if EXTERNAL in scopes:
        items += of_traces(traces.load_sources(settings.trace_sources), documents.get("status", "traces")) + of_aws(aws_watch.load_accounts(settings.aws_accounts), documents)
        if heartbeats is not None: items += of_logs(heartbeats) + of_backup(heartbeats, documents, now)
    return items


ORDER = {"gap": 0, "partial": 1, "off": 2, "read": 3}


def report(items, now=None) -> dict:
    items = sorted(items, key=lambda i: (ORDER[i["state"]], i["cluster_id"] or "", i["id"]))
    return {"at": (now or datetime.now(timezone.utc)).isoformat(), "items": items, "counts": {s: sum(i["state"] == s for i in items) for s in ORDER}}
