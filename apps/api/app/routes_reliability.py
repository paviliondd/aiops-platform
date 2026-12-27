"""SLOs, early warnings and right-sizing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from . import capacity, foresight, slo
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
            "settings": foresight.ForesightSettings.model_validate(documents.get("settings", "foresight", {})).model_dump()}


@router.post("/warnings/settings")
def save_warnings(body: foresight.ForesightSettings, user: User = Depends(require_role("admin")), documents=Depends(get_documents), audit=Depends(get_audit_service)):
    documents.put("settings", "foresight", body.model_dump())
    audit.record(user.username, "warnings.settings_changed", "", {"hosts": len(body.hosts), "certificate_days": body.certificate_days})
    return body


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
