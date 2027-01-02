"""Server-owned cluster registry and bounded, read-only Kubernetes API adapter.

No uploaded kubeconfig, exec plugins, arbitrary paths/URLs or Secret endpoints.
Credentials are projected short-lived token files, reloaded per request.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import re
import ssl
import threading
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from aiops_actions import content_hash
from aiops_scrubber import scrub, scrub_text
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

NAME = r"^[a-z0-9](?:[-a-z0-9.]{0,251}[a-z0-9])?$"
LABEL = r"^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$"
PROTECTED_NAMESPACES = frozenset({"kube-system", "kube-public", "kube-node-lease"})
ALL = "*"
# Stands where a namespace would, for problems of nodes. No real namespace can have this name.
CLUSTER_WIDE = "(cluster)"
KINDS = {"Deployment": "deployments", "StatefulSet": "statefulsets", "DaemonSet": "daemonsets"}


class ClusterError(Exception):
    def __init__(self, code: str, status: int = 409, missing: bool = False):
        self.code, self.status, self.missing = code, status, missing  # missing: the cluster answered that it does not exist
        super().__init__(code)


class ClusterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=LABEL)
    display_name: str = Field(min_length=1, max_length=100)
    environment: Literal["dev", "staging", "production"]
    server: str
    ca_file: str
    token_file: str
    # Fixed names, or exactly ("*",) to follow whatever namespaces the cluster has.
    namespaces: tuple[str, ...] = Field(min_length=1)
    exclude_namespaces: tuple[str, ...] = ()
    # Token subjects that may see this cluster; ("*",) means every signed-in account.
    subjects: tuple[str, ...] = ()
    # A separate executor service holds the write credential; this process cannot write.
    remote_executor: bool = False
    write_token_file: str | None = None
    # "namespace/name" of an account that may read node statistics and nothing else.
    stats_account: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}/[a-z0-9][a-z0-9-]{0,62}$")
    sandbox_server: str | None = None
    sandbox_proxy: str = Field(default="http://egress-proxy:3128", pattern=r"^http://[a-z0-9][a-z0-9.-]*:[0-9]{1,5}$")
    prometheus_url: str | None = None
    prometheus_ca_file: str | None = None
    prometheus_username_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    prometheus_token_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")  # a token, or the password when a user name is set
    error_rate_query: str | None = None
    latency_query: str | None = None
    max_error_rate: float = Field(default=0.05, ge=0, le=1, allow_inf_nan=False)
    max_latency_seconds: float = Field(default=1.0, gt=0, le=3600, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_config(self):
        u = urlsplit(self.server)
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ("", "/"):
            raise ValueError("Cluster server must be a fixed HTTPS origin")
        if self.discovers_namespaces:
            if len(self.namespaces) != 1:
                raise ValueError("Use either * or fixed namespaces")
        elif any(not re.fullmatch(LABEL, ns) or ns in PROTECTED_NAMESPACES for ns in self.namespaces):
            raise ValueError("Invalid or protected namespace")
        if any(not re.fullmatch(LABEL, ns) for ns in self.exclude_namespaces):
            raise ValueError("Invalid excluded namespace")
        for origin in (self.sandbox_server, self.prometheus_url):
            if not origin: continue
            u = urlsplit(origin)
            # Prometheus inside the same cluster is normally plain HTTP. Hosted ones live under a path, such as /api/prom.
            internal = origin == self.prometheus_url and (u.hostname or "").endswith((".svc", ".svc.cluster.local"))
            if u.scheme not in (("https", "http") if internal else ("https",)) or not u.hostname or u.username or u.password or (u.path not in ("", "/") and origin != self.prometheus_url) or u.query or u.fragment:
                raise ValueError("Invalid sandbox origin")
        for path in (self.ca_file, self.token_file, *([self.write_token_file] if self.write_token_file else []), *([self.prometheus_ca_file] if self.prometheus_ca_file else [])):
            if not Path(path).is_absolute():
                raise ValueError("Credential references must be absolute paths")
        return self

    # The namespaces one person is limited to. Never part of the stored form, so approvals made by different people still match.
    _only: frozenset | None = PrivateAttr(default=None)

    def limited_to(self, names) -> "ClusterConfig":
        copy = self.model_copy(); copy._only = frozenset(names)
        return copy

    def unlimited(self) -> "ClusterConfig":
        if self._only is None: return self
        copy = self.model_copy(); copy._only = None
        return copy

    @property
    def discovers_namespaces(self) -> bool:
        return ALL in self.namespaces

    def allows(self, ns: str) -> bool:
        if ns in PROTECTED_NAMESPACES or ns in self.exclude_namespaces or self._only is not None and ns not in self._only:
            return False
        return bool(re.fullmatch(LABEL, ns)) if self.discovers_namespaces else ns in self.namespaces

    def visible_to(self, user) -> bool:
        limits = getattr(user, "scopes", None)
        if limits is not None and self.id not in limits: return False
        # Being in a team that names this cluster is as good as being listed by the installer.
        return user.role == "admin" or limits is not None or user.sub in self.subjects or ALL in self.subjects

    def public(self):
        names, reachable = namespace_directory.lookup(self)
        return {"id": self.id, "display_name": self.display_name, "environment": self.environment,
                "namespaces": list(names), "mode": "direct-api", "namespace_discovery": self.discovers_namespaces,
                **({"reachable": reachable} if self.discovers_namespaces else {}),
                "execution_configured": bool(self.remote_executor or (self.write_token_file and self.sandbox_server))}


# Where numbers are read from and what the cluster is called. Changing these on the Connections page does not make it another cluster.
METRICS_SOURCE = {"display_name", "prometheus_url", "prometheus_ca_file", "prometheus_username_env", "prometheus_token_env"}


def binding_hash(cfg: ClusterConfig) -> str:
    """What an approval is tied to: the cluster itself, its credentials, its namespaces and its limits."""
    return content_hash(cfg.model_dump(mode="json", exclude=METRICS_SOURCE))


def same_cluster(cfg: ClusterConfig, bound: str) -> bool:
    """Whether an approval still means this cluster. Approvals and runbooks of 0.11.1 and older were tied to every setting."""
    return bound in (binding_hash(cfg), content_hash(cfg.model_dump(mode="json")))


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
        if user is not None and not cfg.visible_to(user):
            raise ClusterError("cluster_forbidden", 403)
        return narrowed(cfg, user) if user is not None else cfg


def narrowed(cfg, user):
    """The cluster as this person may see it."""
    limits = getattr(user, "scopes", None)
    names = (limits or {}).get(cfg.id, ())
    return cfg if limits is None or ALL in names else cfg.limited_to(names)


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
        if not self.cfg.allows(ns):
            raise ClusterError("namespace_forbidden", 403)

    def list_namespaces(self) -> tuple[str, ...]:
        items = self._collection("/api/v1/namespaces")
        return tuple(sorted(n for n in (i.get("metadata", {}).get("name", "") for i in items
                                        if i.get("status", {}).get("phase") != "Terminating") if self.cfg.allows(n)))

    @staticmethod
    def name(value: str):
        if not re.fullmatch(NAME, value):
            raise ClusterError("invalid_resource_name", 422)

    def _get(self, path: str, params=None, text=False, clean=True, accept=None, most=1_000_000):
        try:
            token = short_token(self.cfg.token_file)
            context = ssl.create_default_context(cafile=self.cfg.ca_file) if self.transport is None else True
            with httpx.Client(verify=context, transport=self.transport, timeout=10, trust_env=False, follow_redirects=False) as client:
                with client.stream("GET", self.cfg.server.rstrip("/") + path, params=params,
                                   headers={"Authorization": "Bearer " + token, **({"Accept": accept} if accept else {})}) as res:
                    if text and res.status_code == 400: raise ClusterError("container_not_started", 409)  # only logs are text: there is nothing to read yet
                    if res.status_code != 200:
                        raise ClusterError("kubernetes_request_denied" if res.status_code in (401,403) else "kubernetes_unavailable", 502, missing=res.status_code == 404)
                    body = bytearray()
                    for chunk in res.iter_bytes():
                        body.extend(chunk)
                        if len(body) > most:
                            raise ClusterError("kubernetes_response_too_large", 502)
            if not text:
                return json.loads(body)
            # A byte limit can cut a character in half.
            decoded = body.decode(errors="replace")
            return scrub_text(decoded) if clean else decoded
        except ClusterError:
            raise
        except Exception:
            raise ClusterError("kubernetes_unavailable", 502) from None

    def _collection(self, path: str, accept=None, pages=10, **options):
        result, cursor = [], None
        for _ in range(pages):
            page = self._get(path, {"limit": 100, **({"continue": cursor} if cursor else {})}, **({"accept": accept} if accept else {}), **options)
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
        return self._present(self._get(f"/api/v1/namespaces/{ns}/pods/{name}/log", {
            "container": container, "previous": str(previous).lower(), "tailLines": 200,
            "limitBytes": 24000, "timestamps": "true", "sinceSeconds": 900}, text=True))

    @staticmethod
    def _present(text: str) -> str:
        """Kubernetes answers 200 with this sentence when a node has already deleted the log. It is not a line of the program."""
        if text.startswith("unable to retrieve container logs for "): raise ClusterError("log_deleted", 409)
        return text

    def logs_since(self, ns: str, name: str, container: str, since):
        """Raw log text from a point in time, oldest first. The caller must scrub before storing or returning it."""
        self.namespace(ns); self.name(name); self.name(container)
        return self._get(f"/api/v1/namespaces/{ns}/pods/{name}/log", {
            "container": container, "limitBytes": 400000, "timestamps": "true",
            "sinceTime": since.strftime("%Y-%m-%dT%H:%M:%SZ")}, text=True, clean=False)

    def events(self, ns: str, uid: str):
        self.namespace(ns)
        if not re.fullmatch(r"[a-zA-Z0-9-]{1,100}", uid):
            raise ClusterError("invalid_uid", 422)
        return self._get(f"/api/v1/namespaces/{ns}/events", {"fieldSelector": f"involvedObject.uid={uid}", "limit": 100}).get("items", [])

    # Optional reads. Each needs its own RBAC rule, and callers report "no access" instead of failing without it.
    OPTIONAL = {"services": "/api/v1/namespaces/{ns}/services", "ingresses": "/apis/networking.k8s.io/v1/namespaces/{ns}/ingresses",
                "autoscalers": "/apis/autoscaling/v2/namespaces/{ns}/horizontalpodautoscalers",
                "certificates": "/apis/cert-manager.io/v1/namespaces/{ns}/certificates",
                "usage": "/apis/metrics.k8s.io/v1beta1/namespaces/{ns}/pods",
                "volumes": "/api/v1/namespaces/{ns}/persistentvolumeclaims", "quotas": "/api/v1/namespaces/{ns}/resourcequotas",
                "jobs": "/apis/batch/v1/namespaces/{ns}/jobs", "cronjobs": "/apis/batch/v1/namespaces/{ns}/cronjobs"}

    def optional(self, ns: str, what: str):
        self.namespace(ns)
        return self._collection(self.OPTIONAL[what].format(ns=ns))

    def configmap_versions(self, ns: str) -> dict[str, str]:
        """Names and versions only. The metadata format keeps the contents out of the response."""
        self.namespace(ns)
        rows = self._collection(f"/api/v1/namespaces/{ns}/configmaps", accept="application/json;as=PartialObjectMetadataList;g=meta.k8s.io;v=v1")
        return {r["metadata"]["name"]: r["metadata"]["resourceVersion"] for r in rows}

    def nodes(self):
        return self._collection("/api/v1/nodes", most=20_000_000)

    def node_metrics(self):
        return self._collection("/apis/metrics.k8s.io/v1beta1/nodes")

    def all_pods(self):
        """Every pod, because requests of system pods fill nodes too. The caller keeps only sums of what it may not show."""
        return self._collection("/api/v1/pods", pages=100, most=20_000_000)

    def node_stats(self, node: dict) -> dict:
        """The kubelet's own measurements, asked directly: going through the API server would need nodes/proxy, which can run commands."""
        address = next((a["address"] for a in node.get("status", {}).get("addresses") or [] if a.get("type") == "InternalIP"), None)
        port = ((node.get("status", {}).get("daemonEndpoints") or {}).get("kubeletEndpoint") or {}).get("Port") or 10250
        try: host = ipaddress.ip_address(address or "")
        except ValueError: raise ClusterError("node_address_unknown", 502) from None
        token = self._stats_token()
        url = f"https://{f'[{host}]' if host.version == 6 else host}:{int(port)}/stats/summary"
        # Many kubelets sign their own certificate, so it cannot be checked everywhere. That is why the token sent here
        # belongs to an account that can read these statistics and nothing else, and lives for ten minutes.
        for verify in ([True] if self.transport else [ssl.create_default_context(cafile=self.cfg.ca_file), False]):
            try:
                with httpx.Client(verify=verify, transport=self.transport, timeout=8, trust_env=False, follow_redirects=False) as client:
                    with client.stream("GET", url, headers={"Authorization": "Bearer " + token}) as res:
                        if res.status_code != 200: raise ClusterError("node_stats_denied" if res.status_code in (401, 403) else "node_stats_unavailable", 502)
                        body = bytearray()
                        for chunk in res.iter_bytes():
                            body.extend(chunk)
                            if len(body) > 20_000_000: raise ClusterError("kubernetes_response_too_large", 502)
                return json.loads(body)
            except (httpx.ConnectError, httpx.ConnectTimeout) as error:  # a firewall that drops packets gives a timeout
                if verify is not False and "CERTIFICATE_VERIFY_FAILED" in str(error): continue
                raise ClusterError("node_unreachable", 502) from None
            except ClusterError: raise
            except Exception: raise ClusterError("node_stats_unavailable", 502) from None
        raise ClusterError("node_stats_unavailable", 502)

    _stats_tokens: dict = {}

    def _stats_token(self) -> str:
        """The one request that is not a read: a short-lived token for the statistics account, allowed for that account only."""
        if not self.cfg.stats_account: raise ClusterError("node_stats_not_configured", 409)
        kept = self._stats_tokens.get(self.cfg.id)
        if kept and kept[1] > time.monotonic() and self.transport is None: return kept[0]
        namespace, name = self.cfg.stats_account.split("/")
        try:
            context = ssl.create_default_context(cafile=self.cfg.ca_file) if self.transport is None else True
            with httpx.Client(verify=context, transport=self.transport, timeout=10, trust_env=False, follow_redirects=False) as client:
                res = client.post(f"{self.cfg.server.rstrip('/')}/api/v1/namespaces/{namespace}/serviceaccounts/{name}/token", headers={"Authorization": "Bearer " + short_token(self.cfg.token_file)},
                                  json={"apiVersion": "authentication.k8s.io/v1", "kind": "TokenRequest", "spec": {"expirationSeconds": 600}})
                if res.status_code != 201: raise ClusterError("node_stats_denied" if res.status_code in (401, 403, 404) else "kubernetes_unavailable", 502)
                token = res.json()["status"]["token"]
        except ClusterError: raise
        except Exception: raise ClusterError("kubernetes_unavailable", 502) from None
        self._stats_tokens[self.cfg.id] = (token, time.monotonic() + 420)
        return token

    def version(self) -> str:
        return str(self._get("/version").get("gitVersion", ""))[:40]

    def workload(self, ns: str, kind: str, name: str):
        self.namespace(ns); self.name(name)
        if kind not in KINDS:
            raise ClusterError("workload_kind_forbidden", 403)
        return self._get(f"/apis/apps/v1/namespaces/{ns}/{KINDS[kind]}/{name}")


class NamespaceDirectory:
    """Short cache of discovered namespaces, so listing pages do not call the cluster on every request."""

    TTL = 60

    def __init__(self, reader_factory=None, clock=time.monotonic):
        self.rows, self.lock, self.clock = {}, threading.Lock(), clock
        self.reader_factory = reader_factory

    def lookup(self, cfg: ClusterConfig) -> tuple[tuple[str, ...], bool]:
        """Return (names, reachable). On failure the last known names are kept."""
        if cfg._only is not None:
            names, reachable = self.lookup(cfg.unlimited())
            return tuple(n for n in names if n in cfg._only), reachable
        if not cfg.discovers_namespaces:
            return cfg.namespaces, True
        with self.lock:
            cached = self.rows.get(cfg)
        if cached and self.clock() - cached[0] < self.TTL:
            return cached[1], cached[2]
        try:
            row = (self.clock(), (self.reader_factory or KubeReader)(cfg).list_namespaces(), True)
        except ClusterError:
            # Retry soon, but do not make every request wait for a dead cluster.
            row = (self.clock() - self.TTL + 10, cached[1] if cached else (), False)
        with self.lock:
            self.rows[cfg] = row
        return row[1], row[2]


namespace_directory = NamespaceDirectory()


def namespaces_of(cfg: ClusterConfig) -> tuple[str, ...]:
    return namespace_directory.lookup(cfg)[0]


# Alerts and logs that belong to no registered cluster are stored under this id; the "namespace" is their source.
EXTERNAL = "external"
ALERT_SOURCES = ("grafana", "sentry", "cloudwatch", "fluentbit", "webhook")


def external_sources() -> set[str]:
    from .config import settings
    try: return {*ALERT_SOURCES, *(str(s.get("id", "")) for s in json.loads(settings.log_sources)), *(["aws"] if json.loads(settings.aws_accounts) else [])}
    except (ValueError, AttributeError): return set(ALERT_SOURCES)


def seen_by(registry, user) -> list:
    """The clusters of this person, each cut down to what they may see. Lists start from here, never from the registry itself."""
    return [narrowed(c, user) for c in registry.clusters.values() if c.visible_to(user)]


def sees_everywhere(registry, user) -> bool:
    """Nothing ties AWS or another external service to a cluster, so only people who may see every cluster see these."""
    return user.role == "admin" or getattr(user, "scopes", None) is None and all(c.visible_to(user) for c in registry.clusters.values())


def visible_scopes(registry, user) -> dict[str, set[str]]:
    """Cluster id to namespaces the user may see now."""
    scopes = {c.id: {*namespaces_of(c), *([CLUSTER_WIDE] if c._only is None else [])} for c in seen_by(registry, user)}
    if sees_everywhere(registry, user): scopes[EXTERNAL] = external_sources()
    return scopes


def covers(scopes, cluster_id, namespace) -> bool:
    """Whether a rule for this place is inside what the person may see. No namespace means the whole cluster."""
    return (namespace or CLUSTER_WIDE) in scopes.get(cluster_id, ())


def check_document(registry, user, document) -> None:
    """An approval may be read, decided and run only by someone who may see every namespace it touches."""
    binding = document.get("binding") or {}
    limited = getattr(user, "scopes", None) is not None
    if not binding.get("cluster_id"):
        if limited: raise ClusterError("namespace_forbidden", 403)
        return
    cfg = registry.get(binding["cluster_id"], user)
    names = {a.get("namespace") for a in document.get("actions") or []} | {(((binding.get("document") or {}).get("context")) or {}).get("namespace")} - {None}
    if limited and (not names or not all(cfg.allows(str(n)) for n in names)): raise ClusterError("namespace_forbidden", 403)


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
