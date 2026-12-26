"""Execute approved typed actions with bounded Kubernetes PATCH requests instead of a kubectl container.

For clusters without Docker access. Runs only in the separate executor service, which alone holds the write
credential (short-lived, projected). There is no command, shell or arbitrary path: each action type maps to one
PATCH on one named workload, with uid and resourceVersion preconditions and a server-side dry run first.
"""
from __future__ import annotations

import copy
import json
import ssl
from datetime import datetime, timezone

import httpx
from aiops_actions import content_hash, parse_action

from .clusters import KINDS, ClusterError, KubeReader, short_token
from .execution import restart_patch, restart_spec, undo_patch
from .explorer import containers

MERGE = "application/merge-patch+json"
STRATEGIC = "application/strategic-merge-patch+json"
JSON_PATCH = "application/json-patch+json"


class DirectKube:
    def __init__(self, cfg, transport=None):
        self.cfg, self.transport = cfg, transport

    def _patch(self, parsed, body, content_type, dry_run: bool) -> dict:
        if not self.cfg.write_token_file:
            raise ClusterError("execution_not_configured", 503)
        if parsed.kind not in KINDS or not self.cfg.allows(parsed.namespace):
            raise ClusterError("namespace_forbidden", 403)
        KubeReader.name(parsed.name)
        token = short_token(self.cfg.write_token_file)
        url = f"{self.cfg.server.rstrip('/')}/apis/apps/v1/namespaces/{parsed.namespace}/{KINDS[parsed.kind]}/{parsed.name}"
        params = {"fieldManager": "aiops-executor", "fieldValidation": "Strict", **({"dryRun": "All"} if dry_run else {})}
        context = ssl.create_default_context(cafile=self.cfg.ca_file) if self.transport is None else True
        try:
            with httpx.Client(verify=context, transport=self.transport, timeout=30, trust_env=False, follow_redirects=False) as client:
                response = client.patch(url, params=params, content=json.dumps(body),
                                        headers={"Authorization": "Bearer " + token, "Content-Type": content_type, "Accept": "application/json"})
        except httpx.ConnectError:
            # Nothing was sent, so this is a definite failure.
            return {"exit_code": 1, "stdout": "", "stderr": "Kubernetes API unreachable", "timed_out": False}
        except httpx.HTTPError:
            # The request may have been applied. The caller records it as unknown and never repeats it.
            return {"exit_code": 1, "stdout": "", "stderr": "Response lost", "timed_out": True}
        if response.status_code == 200:
            return {"exit_code": 0, "stdout": "Patch accepted", "stderr": "", "timed_out": False}
        reason = {401: "credential rejected", 403: "not permitted by RBAC or admission", 404: "workload not found",
                  409: "workload changed since approval", 422: "rejected by validation"}.get(response.status_code, "request failed")
        return {"exit_code": 1, "stdout": "", "stderr": f"HTTP {response.status_code}: {reason}", "timed_out": response.status_code >= 500}

    @staticmethod
    def _request(parsed, current, restart_at=None, template=None):
        """Return (body, content type, resulting spec) for one typed action."""
        meta = {"uid": current["metadata"]["uid"], "resourceVersion": current["metadata"]["resourceVersion"]}
        spec = copy.deepcopy(current["spec"])
        if parsed.type == "rollout_undo":
            spec["template"] = copy.deepcopy(template)
            return undo_patch(parsed, current, template), JSON_PATCH, spec
        if parsed.type == "rollout_restart":
            return restart_patch(parsed, current, restart_at), STRATEGIC, restart_spec(current, restart_at)
        if parsed.type == "scale":
            spec["replicas"] = parsed.replicas
            return {"metadata": meta, "spec": {"replicas": parsed.replicas}}, MERGE, spec
        if parsed.type == "patch_resource":
            updates = [c.model_dump(mode="json", exclude_none=True) for c in parsed.patch.spec.template.spec.containers]
            known = {c["name"]: c for c in spec["template"]["spec"]["containers"]}
            for update in updates:
                if update["name"] not in known:
                    raise ClusterError("container_not_found", 422)
                resources = known[update["name"]].setdefault("resources", {})
                for key, value in update["resources"].items():
                    resources.setdefault(key, {}).update(value)
            return {"metadata": meta, "spec": {"template": {"spec": {"containers": updates}}}}, STRATEGIC, spec
        raise ClusterError("preview_action_not_supported", 422)

    def preview(self, action, current, rollback_template=None):
        parsed = parse_action(action)
        restart_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ") if parsed.type == "rollout_restart" else None
        body, content_type, proposed = self._request(parsed, current, restart_at, rollback_template)
        validation = self._patch(parsed, body, content_type, dry_run=True)
        if validation["timed_out"] or validation["exit_code"] != 0:
            raise ClusterError("server_dry_run_failed", 409)
        summary = {"change": parsed.model_dump(mode="json", exclude_none=True), "before_spec_hash": content_hash(current["spec"]),
                   "after_spec_hash": content_hash(proposed), "containers_before": containers(current),
                   "containers_after": containers({**current, "spec": proposed}), "replicas_before": current["spec"].get("replicas"),
                   "replicas_after": proposed.get("replicas"),
                   "omitted": "Raw server diff withheld: env, commands, volumes, arbitrary metadata; review exact hashes"}
        return {"dry_run": {**validation, "stdout": "Server dry-run accepted"},
                "diff": {"exit_code": 0 if proposed == current["spec"] else 1, "stdout": json.dumps(summary), "stderr": "", "timed_out": False},
                "proposed_spec_hash": content_hash(proposed), **({"restart_at": restart_at} if restart_at else {})}

    def mutate(self, action, current, preview=None, rollback_template=None):
        parsed = parse_action(action)
        restart_at = (preview or {}).get("restart_at")
        body, content_type, proposed = self._request(parsed, current, restart_at, rollback_template)
        if preview is not None and content_hash(proposed) != preview.get("proposed_spec_hash"):
            raise ClusterError("preview_changed", 409)
        return self._patch(parsed, body, content_type, dry_run=False)
