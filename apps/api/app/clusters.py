"""Server-owned cluster registry and bounded, read-only Kubernetes API adapter.

No uploaded kubeconfig, exec plugins, arbitrary paths/URLs or Secret endpoints.
Credentials are projected short-lived token files, reloaded per request.
"""
from __future__ import annotations

import base64
import json
import re
import ssl
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from aiops_scrubber import scrub, scrub_text
from pydantic import BaseModel, ConfigDict, Field, model_validator

NAME = r"^[a-z0-9](?:[-a-z0-9.]{0,251}[a-z0-9])?$"
LABEL = r"^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$"
KINDS = {"Deployment": "deployments", "StatefulSet": "statefulsets", "DaemonSet": "daemonsets"}


class ClusterError(Exception):
    def __init__(self, code: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(code)


class ClusterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=LABEL)
    display_name: str = Field(min_length=1, max_length=100)
    environment: Literal["dev", "staging", "production"]
    server: str
    ca_file: str
    token_file: str
    namespaces: tuple[str, ...] = Field(min_length=1)
    subjects: tuple[str, ...] = ()
    write_token_file: str | None = None
    sandbox_server: str | None = None
    sandbox_proxy: str = Field(default="http://egress-proxy:3128", pattern=r"^http://[a-z0-9][a-z0-9.-]*:[0-9]{1,5}$")
    prometheus_url: str | None = None
    prometheus_ca_file: str | None = None
    error_rate_query: str | None = None
    latency_query: str | None = None
    max_error_rate: float = Field(default=0.05, ge=0, le=1, allow_inf_nan=False)
    max_latency_seconds: float = Field(default=1.0, gt=0, le=3600, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_config(self):
        u = urlsplit(self.server)
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ("", "/"):
            raise ValueError("Cluster server must be a fixed HTTPS origin")
        for ns in self.namespaces:
            if not re.fullmatch(LABEL, ns) or ns in {"kube-system", "kube-public", "kube-node-lease"}:
                raise ValueError("Invalid or protected namespace")
        for origin in (self.sandbox_server, self.prometheus_url):
            if not origin: continue
            u = urlsplit(origin)
            if u.scheme != "https" or not u.hostname or u.username or u.password or u.path not in ("", "/") or u.query or u.fragment:
                raise ValueError("Invalid sandbox origin")
        for path in (self.ca_file, self.token_file, *([self.write_token_file] if self.write_token_file else []), *([self.prometheus_ca_file] if self.prometheus_ca_file else [])):
            if not Path(path).is_absolute():
                raise ValueError("Credential references must be absolute paths")
        return self

    def public(self):
        return {"id": self.id, "display_name": self.display_name, "environment": self.environment,
                "namespaces": list(self.namespaces), "mode": "direct-api",
                "execution_configured": bool(self.write_token_file and self.sandbox_server)}


class Registry:
    def __init__(self, raw: str = "[]"):
        try:
            items = json.loads(raw)
            if not isinstance(items, list): raise ValueError("registry must be a list")
            # JSON decoding through model_validate_json keeps strict tuple parsing.
            configs = [ClusterConfig.model_validate_json(json.dumps(x)) for x in items]
            self.clusters = {x.id: x for x in configs}
            if len(self.clusters) != len(configs):
                raise ValueError("duplicate cluster")
        except Exception:
            raise ClusterError("invalid_cluster_registry", 503) from None

    def get(self, cluster_id: str, user=None) -> ClusterConfig:
        cfg = self.clusters.get(cluster_id)
        if cfg is None:
            raise ClusterError("cluster_not_found", 404)
        if user is not None and user.role != "admin" and user.sub not in cfg.subjects:
            raise ClusterError("cluster_forbidden", 403)
        return cfg


def short_token(path: str) -> str:
    try:
        token = Path(path).read_text().strip()
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "==="))
        remaining = float(claims["exp"]) - time.time()
        if not 5 < remaining <= 3600:
            raise ValueError()
        return token
    except Exception:
        raise ClusterError("short_lived_credential_required", 503) from None


class KubeReader:
    def __init__(self, cfg: ClusterConfig, transport=None):
        self.cfg, self.transport = cfg, transport

    def namespace(self, ns: str):
        if ns not in self.cfg.namespaces:
            raise ClusterError("namespace_forbidden", 403)

    @staticmethod
    def name(value: str):
        if not re.fullmatch(NAME, value):
            raise ClusterError("invalid_resource_name", 422)

    def _get(self, path: str, params=None, text=False):
        try:
            token = short_token(self.cfg.token_file)
            context = ssl.create_default_context(cafile=self.cfg.ca_file) if self.transport is None else True
            with httpx.Client(verify=context, transport=self.transport, timeout=10, trust_env=False, follow_redirects=False) as client:
                with client.stream("GET", self.cfg.server.rstrip("/") + path, params=params,
                                   headers={"Authorization": "Bearer " + token}) as res:
                    if res.status_code != 200:
                        raise ClusterError("kubernetes_request_denied" if res.status_code in (401,403) else "kubernetes_unavailable", 502)
                    body = bytearray()
                    for chunk in res.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 1_000_000:
                            raise ClusterError("kubernetes_response_too_large", 502)
            return scrub_text(body.decode()) if text else json.loads(body)
        except ClusterError:
            raise
        except Exception:
            raise ClusterError("kubernetes_unavailable", 502) from None

    def _collection(self, path: str):
        result, cursor = [], None
        for _ in range(10):
            page = self._get(path, {"limit": 100, **({"continue": cursor} if cursor else {})})
            items = page.get("items", [])
            if not isinstance(items, list) or len(items) > 100:
                raise ClusterError("invalid_collection_page", 502)
            result.extend(items)
            cursor = page.get("metadata", {}).get("continue")
            if not cursor:
                return result
        raise ClusterError("collection_too_large", 413)

    def pods(self, ns: str):
        self.namespace(ns)
        return self._collection(f"/api/v1/namespaces/{ns}/pods")

    def workloads(self, ns: str, kind: str):
        self.namespace(ns)
        if kind not in KINDS:
            raise ClusterError("workload_kind_forbidden", 403)
        return self._collection(f"/apis/apps/v1/namespaces/{ns}/{KINDS[kind]}")

    def replicasets(self, ns: str):
        self.namespace(ns)
        return self._collection(f"/apis/apps/v1/namespaces/{ns}/replicasets")

    def pod(self, ns: str, name: str):
        self.namespace(ns); self.name(name)
        return self._get(f"/api/v1/namespaces/{ns}/pods/{name}")

    def logs(self, ns: str, name: str, container: str, previous=False):
        self.namespace(ns); self.name(name); self.name(container)
        return self._get(f"/api/v1/namespaces/{ns}/pods/{name}/log", {
            "container": container, "previous": str(previous).lower(), "tailLines": 200,
            "limitBytes": 24000, "timestamps": "true", "sinceSeconds": 900}, text=True)

    def events(self, ns: str, uid: str):
        self.namespace(ns)
        if not re.fullmatch(r"[a-zA-Z0-9-]{1,100}", uid):
            raise ClusterError("invalid_uid", 422)
        return self._get(f"/api/v1/namespaces/{ns}/events", {"fieldSelector": f"involvedObject.uid={uid}", "limit": 100}).get("items", [])

    def workload(self, ns: str, kind: str, name: str):
        self.namespace(ns); self.name(name)
        if kind not in KINDS:
            raise ClusterError("workload_kind_forbidden", 403)
        return self._get(f"/apis/apps/v1/namespaces/{ns}/{KINDS[kind]}/{name}")


def safe_manifest(obj: dict) -> dict:
    """Deliberate projection: drop env values, arbitrary annotations and managedFields."""
    meta, spec = obj.get("metadata", {}), obj.get("spec", {})
    return {"kind": obj.get("kind"), "metadata": {k: meta.get(k) for k in ("name", "namespace", "uid", "resourceVersion", "generation")},
            "spec": {"containers": [{"name": c.get("name"), "image": c.get("image"), "resources": c.get("resources", {})}
                                     for c in spec.get("containers", [])]},
            "status": json.loads(scrub(json.dumps(obj.get("status", {}))).text)}


def gitops_owner(obj: dict) -> list[str]:
    meta = obj.get("metadata", {})
    labels, annotations = meta.get("labels", {}), meta.get("annotations", {})
    template = obj.get("spec", {}).get("template", {}).get("metadata", {})
    labels = {**labels, **template.get("labels", {})}
    annotations = {**annotations, **template.get("annotations", {})}
    found = []
    if "argocd.argoproj.io/instance" in labels or "argocd.argoproj.io/tracking-id" in annotations:
        found.append("ArgoCD")
    if any(k.startswith(("kustomize.toolkit.fluxcd.io/", "helm.toolkit.fluxcd.io/")) for k in (*labels, *annotations)):
        found.append("Flux")
    return found
