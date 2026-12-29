"""Problems with a date on them: expiring certificates, filling volumes, unsupported Kubernetes versions, limits almost reached.

Certificates are checked the way a visitor sees them, by opening a TLS connection. Secrets are never read.
"""
from __future__ import annotations

import re
import socket
import ssl
from datetime import date, datetime, timedelta, timezone

from aiops_actions import content_hash
from cryptography import x509
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import compare, prom, resources
from .capacity import memory_text
from .clusters import ClusterError, namespaces_of
from .incidents import EARLY, new_incident
from .inventory import quantity
from .workloads import workload_key

KIND = "warnings"
HOST = r"^(?=.{4,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
HOLD = timedelta(hours=2)
# End of upstream support per minor version, from https://kubernetes.io/releases/. A version missing here gives no warning.
END_OF_LIFE = {"1.27": "2024-07-16", "1.28": "2024-10-22", "1.29": "2025-02-28", "1.30": "2025-07-15", "1.31": "2025-11-11", "1.32": "2026-02-28",
               "1.33": "2026-06-28", "1.34": "2026-10-27", "1.35": "2027-02-28", "1.36": "2027-06-28", "1.37": "2027-10-28", "1.38": "2028-02-28"}


class ForesightSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hosts: list[str] = Field(default_factory=list, max_length=100)  # extra public names to check besides ingress hosts
    certificate_days: int = Field(default=21, ge=2, le=180)
    open_incidents: bool = True

    @field_validator("hosts")
    @classmethod
    def names(cls, value):
        value = [v.strip().lower() for v in value if v.strip()]
        if any(not re.fullmatch(HOST, v) for v in value): raise ValueError("invalid host name")
        return sorted(set(value))


def load(documents) -> ForesightSettings: return ForesightSettings.model_validate(documents.get("settings", "foresight", {}))


def certificate_end(host, timeout=5) -> datetime:
    """Expiry of the certificate served on port 443. Validity is not judged here, so an expired one can still be read."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection((host, 443), timeout=timeout) as raw, context.wrap_socket(raw, server_hostname=host) as tls:
        return x509.load_der_x509_certificate(tls.getpeercert(True)).not_valid_after_utc


def _item(check, level, scope, target, deadline=None, **facts):
    cluster_id, namespace = scope
    return {"id": content_hash([check, cluster_id, namespace, target])[:32], "check": check, "level": level, "cluster_id": cluster_id, "namespace": namespace,
            "target": target, "deadline": deadline, "facts": facts}


def certificate_items(scope, target, end, now, warn_days, source):
    days = (end - now).total_seconds() / 86400
    if days > warn_days: return []
    return [_item("certificate", "high" if days <= 7 else "medium", scope, target, end.isoformat(), days=round(days, 1), source=source)]


def scan_certificates(reader, namespaces, inventories, settings, now, probe):
    items, errors, states = [], [], set()
    hosts = {}
    for s in inventories:
        for i in s["ingresses"]:
            for host in i["tls_hosts"]:
                if re.fullmatch(HOST, host): hosts.setdefault(host, (s["cluster_id"], s["namespace"]))
    for host in settings.hosts: hosts.setdefault(host, (reader.cfg.id, ""))
    for host, scope in sorted(hosts.items())[:200]:
        try: items += certificate_items(scope, host, probe(host), now, settings.certificate_days, "tls")
        except Exception: errors.append(host)
    seen = {i["target"] for i in items}
    for ns in namespaces:
        try: certificates = reader.optional(ns, "certificates")
        except ClusterError as error: states.add("not_installed" if error.missing else error.code); continue
        states.add("available")
        for c in certificates:
            end = c.get("status", {}).get("notAfter")
            if not end or seen & set(c.get("spec", {}).get("dnsNames") or []): continue
            # cert-manager renews on its own, normally 30 days ahead; this close to the end the renewal is failing.
            items += certificate_items((reader.cfg.id, ns), c["metadata"]["name"], datetime.fromisoformat(end.replace("Z", "+00:00")), now, min(14, settings.certificate_days), "cert-manager")
    return items, errors, "available" if states <= {"available"} else next(iter(sorted(states - {"available"}))) if "available" not in states else "partial"


def scan_volumes(cfg, namespaces, transport=None):
    if not cfg.prometheus_url: return [], "prometheus_not_configured"
    scope = 'namespace=~"' + "|".join(namespaces) + '"'
    try:
        used = prom.query(cfg, f"max by (namespace, persistentvolumeclaim) (kubelet_volume_stats_used_bytes{{{scope}}} / kubelet_volume_stats_capacity_bytes{{{scope}}})", transport)
        # Seconds until full at the pace of the last six hours; only series that are growing.
        growth = prom.query(cfg, f"max by (namespace, persistentvolumeclaim) (kubelet_volume_stats_available_bytes{{{scope}}} / clamp_min(-deriv(kubelet_volume_stats_available_bytes{{{scope}}}[6h]), 1))", transport)
    except ClusterError as error:
        return [], error.code
    left = {(l.get("namespace"), l.get("persistentvolumeclaim")): v for l, v in growth}
    items = []
    for labels, ratio in used:
        key = (labels.get("namespace", ""), labels.get("persistentvolumeclaim", ""))
        days = left.get(key, float("inf")) / 86400
        if ratio < 0.8 and days > 4: continue
        level = "high" if ratio >= 0.9 or days <= 1 else "medium"
        items.append(_item("volume", level, (cfg.id, key[0]), key[1], None, used_percent=round(100 * ratio, 1), **({"days_left": round(days, 1)} if days <= 30 else {})))
    return items, "available" if used else "no_data"



def scan_version(cfg, version, now):
    match = re.match(r"v?(\d+\.\d+)", version)
    end = END_OF_LIFE.get(match[1]) if match else None
    if end is None: return []
    days = (date.fromisoformat(end) - now.date()).days
    return [] if days > 60 else [_item("kubernetes_version", "high" if days < -180 else "medium", (cfg.id, ""), version, end, days=days)]


def scan_deprecated(cfg, transport=None):
    """The API server counts requests to API versions that a later release removes."""
    try: rows = prom.query(cfg, 'max by (group, version, resource, removed_release) (apiserver_requested_deprecated_apis{removed_release!=""})', transport)
    except ClusterError: return []
    return [_item("deprecated_api", "medium", (cfg.id, ""), f"{l.get('group') or 'core'}/{l.get('version')} {l.get('resource')}", None, removed_in=l.get("removed_release"))
            for l, value in rows if value >= 1]


def scan_limits(inventories, usage):
    """Memory close to its limit and autoscalers that cannot add more pods."""
    peak = {}
    for u in usage: peak[u["cluster_id"], u["namespace"], u["workload"], u["container"]] = max(u["memory_max"], peak.get((u["cluster_id"], u["namespace"], u["workload"], u["container"]), 0))
    items = []
    for s in inventories:
        scope = (s["cluster_id"], s["namespace"])
        for service in s["services"]:
            if not service.get("matches", True): items.append(_item("service_empty", "medium", scope, service["name"], None))
        for w in s["workloads"]:
            name = w["kind"] + "/" + w["name"]
            for container, r in w["resources"].items():
                limit, used = quantity((r.get("limits") or {}).get("memory")), peak.get((*scope, name, container))
                if limit and used and used >= 0.9 * limit:
                    items.append(_item("memory_limit", "medium", scope, name, None, container=container, used_percent=round(100 * used / limit), suggested_limit=memory_text(used * 1.5)))
        for a in s["autoscalers"]:
            if a["max"] and a["current"] and a["current"] >= a["max"] > (a["min"] or 1):
                items.append(_item("autoscaler_maxed", "medium", scope, a["target"], None, max=a["max"]))
    return items


def scan(reader, inventories, telemetry, settings, now=None, probe=certificate_end, transport=None, measured=None, logs=None) -> dict:
    now, cfg = now or datetime.now(timezone.utc), reader.cfg
    namespaces = namespaces_of(cfg)
    items, unreachable, certificate_state = scan_certificates(reader, namespaces, inventories, settings, now, probe)
    volumes, volume_state = scan_volumes(cfg, namespaces, transport) if namespaces else ([], "no_data")
    if measured is not None and now - datetime.fromisoformat(measured["at"]) < timedelta(minutes=10):
        found = [_item(i["check"], i["level"], (cfg.id, i["namespace"]), i["target"], None, **i["facts"]) for i in resources.judge(measured, resources.trends(telemetry, cfg.id, now), now)]
        # Measured by the nodes themselves, so Prometheus only adds volumes that no running pod uses here.
        known = {(i["namespace"], i["target"]) for i in found if i["check"] == "volume"}
        items += found; volumes = [v for v in volumes if (v["namespace"], v["target"]) not in known]
        if volume_state != "available" and any(v["percent"] is not None for v in measured["volumes"]): volume_state = "available"
    items += volumes
    try: version = reader.version()
    except ClusterError: version = ""
    items += scan_version(cfg, version, now) + scan_deprecated(cfg, transport)
    items += scan_limits(inventories, telemetry.usage({cfg.id: set(namespaces)}, now - timedelta(hours=6)))
    items += [_item(f["check"], "medium", (cfg.id, f["namespace"]), f["target"], None, **f["facts"]) | {"id": content_hash([f["check"], cfg.id, f["namespace"], f["target"], f["facts"].get("metric", "")])[:32]}
              for f in compare.scan(cfg.id, inventories, telemetry, logs, now)]
    items.sort(key=lambda i: (i["level"] != "high", i["deadline"] or "9999", i["target"]))
    return {"cluster_id": cfg.id, "at": now.isoformat(), "version": version, "items": items[:500], "unreachable_hosts": unreachable[:50],
            "coverage": {"certificates": certificate_state, "volumes": volume_state, "deprecated_api": "available" if cfg.prometheus_url else "prometheus_not_configured"}}


INCIDENT_KIND = {"certificate": "Certificate", "volume": "PersistentVolumeClaim", "volume_unbound": "PersistentVolumeClaim",
                 **{"node_" + check: "Node" for check in ("down", "pressure", "disk", "image_disk", "inodes", "memory", "pids")}}


def blocked_items(inventories) -> list[dict]:
    """Workloads whose pods Kubernetes refuses to create. Checked every minute, like a dead node."""
    return [{**_item("pods_blocked", "high", (s["cluster_id"], s["namespace"]), w["name"], None, reason=w["blocked"]), "kind": w["kind"]}
            for s in inventories for w in s["workloads"] if w.get("blocked")]


def open_incidents(result, service, now, hold=HOLD) -> int:
    """High findings that will break something become incidents, so they are assigned and closed like any other."""
    count = 0
    for item in result["items"]:
        kind = item.get("kind") or INCIDENT_KIND.get(item["check"])
        if item["level"] != "high" or kind is None or not item["namespace"]: continue
        fingerprint = content_hash(workload_key(item["cluster_id"], item["namespace"], kind, item["target"]))
        facts = ", ".join(f"{k}: {v}" for k, v in item["facts"].items())
        evidence = {"pod": {"metadata": {"name": item["target"], "namespace": item["namespace"]}, "source": "early_warning"}, "events": [], "logs": {}, "logs_unavailable": [],
                    "metrics": {"status": "unavailable", "reason": "early_warning"}, "gitops": [], "owner": {"status": "unavailable", "reason": "early_warning", "gitops": []},
                    "alert": {"name": item["check"], "severity": "critical", "summary": f"{kind} {item['target']} ({facts})", "description": item["deadline"] or ""}}
        doc = new_incident(fingerprint=fingerprint, cluster_id=item["cluster_id"], namespace=item["namespace"], pod=item["target"], workload=(kind, item["target"]),
                           found=[EARLY], evidence=evidence, at=now.isoformat(), severity="critical")
        doc["held_until"] = (now + hold).isoformat()
        service.save(doc, "early-warning"); count += 1
    return count
