"""SLOs, early warnings and right-sizing."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from . import capacity, foresight, resources, slo
from .auth import User, require_role
from .clusters import namespaces_of, visible_scopes
from .deps import get_audit_service, get_documents, get_telemetry
from .inventory import snapshots
from .routes_clusters import checked, get_registry

router = APIRouter(prefix="/api", tags=["reliability"])


def visible(doc, scopes): return doc["namespace"] in scopes.get(doc["cluster_id"], ())


@router.get("/slos")
def list_slos(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents)):
    scopes = visible_scopes(registry, user)
    order = {"burning": 0, "exhausted": 1, "unknown": 2, "healthy": 3}
    items = [doc for _, doc in documents.list("slo") if visible(doc["spec"], scopes)]
    items.sort(key=lambda d: (order[(d.get("status") or {"state": "unknown"})["state"]], d["spec"]["namespace"], d["spec"]["name"]))
    return {"items": items, "prometheus": [c.id for c in registry.clusters.values() if c.prometheus_url and c.id in scopes],
            "rules": [{"long": a, "short": b, "burn": n, "severity": s} for a, b, n, s in slo.RULES]}


@router.get("/slos/proposals")
def slo_proposals(cluster_id: str, user: User = Depends(require_role("operator")), registry=Depends(get_registry), documents=Depends(get_documents)):
    cfg = checked(lambda: registry.get(cluster_id, user))
    names = list(namespaces_of(cfg))
    return slo.propose(cfg, names, snapshots(documents, {cluster_id: set(names)}), slo.load(documents))


@router.post("/slos")
def save_slo(body: slo.Slo, user: User = Depends(require_role("operator")), registry=Depends(get_registry), documents=Depends(get_documents), telemetry=Depends(get_telemetry),
             audit=Depends(get_audit_service)):
    cfg = checked(lambda: registry.get(body.cluster_id, user))
    if not cfg.allows(body.namespace): raise HTTPException(403, detail={"code": "namespace_forbidden"})
    old = documents.get("slo", body.id)
    if old is not None and not visible(old["spec"], visible_scopes(registry, user)): raise HTTPException(409, detail={"code": "slo_exists"})
    # A typing mistake would be measured as a complete outage and open an incident for something that does not exist.
    seen = next((s for s in snapshots(documents, {body.cluster_id: (body.namespace,)}) if s["namespace"] == body.namespace), None)
    if old is None and seen is not None and body.workload not in {x["name"] for x in (seen["services"] if body.kind == "Service" else [w for w in seen["workloads"] if w["kind"] == body.kind])}:
        raise HTTPException(422, detail={"code": "workload_not_in_namespace"})
    # A query that Prometheus rejects would otherwise show up later as "unknown" with no explanation.
    status = checked(lambda: slo.evaluate(body, cfg, telemetry))
    same = old is not None and (old["spec"]["source"], old["spec"]["query"], old["spec"]["target"]) == (body.source, body.query, body.target)
    doc = documents.put("slo", body.id, {"spec": body.model_dump(), "status": status, "history": old.get("history", []) if same else [], "updated_by": user.username})
    audit.record(user.username, "slo." + ("updated" if old else "created"), body.id, {"target": body.target, "source": body.source, "namespace": body.namespace})
    return doc


@router.post("/slos/{slo_id}/delete")
def delete_slo(slo_id: str, user: User = Depends(require_role("operator")), registry=Depends(get_registry), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    doc = documents.get("slo", slo_id)
    if doc is None or not visible(doc["spec"], visible_scopes(registry, user)): raise HTTPException(404, detail={"code": "slo_not_found"})
    documents.delete("slo", slo_id)
    audit.record(user.username, "slo.deleted", slo_id, {"namespace": doc["spec"]["namespace"]})
    return {"deleted": slo_id}


@router.get("/warnings")
def warnings(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents)):
    scopes = visible_scopes(registry, user)
    results = [doc for key, doc in documents.list(foresight.KIND) if key in scopes]
    items = [i for doc in results for i in doc["items"] if not i["namespace"] or visible(i, scopes)]
    items.sort(key=lambda i: (i["level"] != "high", i["deadline"] or "9999", i["target"]))
    return {"items": items, "clusters": [{k: doc[k] for k in ("cluster_id", "at", "version", "coverage", "unreachable_hosts")} for doc in results],
            "settings": foresight.load(documents).model_dump()}


@router.post("/warnings/settings")
def save_warnings(body: foresight.ForesightSettings, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    documents.put("settings", "foresight", body.model_dump())
    audit.record(user.username, "warnings.settings_changed", "", {"hosts": len(body.hosts), "certificate_days": body.certificate_days})
    return body


@router.get("/resources")
def cluster_resources(cluster_id: str = Query(max_length=63), user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents), telemetry=Depends(get_telemetry)):
    """Nodes, namespaces, volumes, quotas and jobs as last measured, and what needs attention."""
    checked(lambda: registry.get(cluster_id, user))
    now, doc = datetime.now(timezone.utc), documents.get(resources.KIND, cluster_id)
    if doc is None: raise HTTPException(404, detail={"code": "resources_not_measured"})
    return resources.view(doc, visible_scopes(registry, user), resources.trends(telemetry, cluster_id, now), now)


@router.get("/resources/history")
def resource_history(kind: Literal["node", "volume"], cluster_id: str = Query(max_length=63), name: str = Query(max_length=253), namespace: str = Query(default="", max_length=63), hours: int = Query(default=24, ge=1, le=336),
                     user: User = Depends(require_role("viewer")), registry=Depends(get_registry), telemetry=Depends(get_telemetry)):
    allowed = visible_scopes(registry, user).get(cluster_id)
    if allowed is None or (kind == "volume" and namespace not in allowed): raise HTTPException(404, detail={"code": "scope_not_found"})
    now, metrics = datetime.now(timezone.utc), {}
    for r in telemetry.resource_usage(cluster_id, now - timedelta(hours=hours), kind=kind, namespace=namespace if kind == "volume" else "", name=name):
        metrics.setdefault(r["metric"], []).append([r["bucket"].isoformat(), round(r["value_sum"] / r["samples"], 4), round(r["value_max"], 4), r["total"]])
    return {"from": (now - timedelta(hours=hours)).isoformat(), "until": now.isoformat(), "step_seconds": 300, "metrics": metrics}


@router.get("/capacity")
def rightsizing(user: User = Depends(require_role("viewer")), registry=Depends(get_registry), documents=Depends(get_documents), telemetry=Depends(get_telemetry)):
    scopes = visible_scopes(registry, user)
    prices = capacity.Prices.model_validate(documents.get("settings", "prices", {}))
    return capacity.report(telemetry, snapshots(documents, scopes), scopes, prices)


@router.post("/capacity/prices")
def save_prices(body: capacity.Prices, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    documents.put("settings", "prices", body.model_dump())
    audit.record(user.username, "capacity.prices_changed", "", body.model_dump())
    return body
