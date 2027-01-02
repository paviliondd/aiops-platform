"""Names for the ids in the audit log, looked up when it is read.

Nothing here is stored: an entry keeps the id it was written with, so its hash stays valid. A thing that was deleted since, or that
the reader may not see, keeps its bare id.
"""
from __future__ import annotations

from . import experience
from .clusters import ClusterError, check_document, covers, visible_scopes

APPROVALS = ("approval.", "execution.", "gitops.", "chatops.", "iac.plan_", "iac.permission_", "iac.cloud_apply")
INCIDENTS = ("incident.", "notification.", "oncall.page", "runbook.suggestions_read", "noise.decided")
SHOWN = ("type", "namespace", "kind", "name", "replicas", "to_revision")  # enough for a sentence; a patch can be long


def _place(row): return {"cluster_id": row["cluster_id"], "namespace": row["namespace"]}


class Names:
    def __init__(self, user, registry, approvals, incidents, patterns, documents):
        self.user, self.registry, self.scopes = user, registry, visible_scopes(registry, user)
        self.approvals, self.incidents, self.patterns, self.documents = approvals, incidents, patterns, documents

    def approval(self, key):
        found = self.approvals.store.get(key)
        if found is None: return None
        doc = found.doc()
        check_document(self.registry, self.user, doc)
        binding = doc.get("binding") or {}
        return {"kind": "approval", "id": key, "route": binding.get("route"), "stack": binding.get("stack"), "requested_by": found.requested_by,
                "actions": [{k: a[k] for k in SHOWN if a.get(k) is not None} for a in (doc.get("actions") or [])[:5] if isinstance(a, dict)]}

    def incident(self, key):
        row = self.incidents.get(key)
        if row is None or not covers(self.scopes, row["cluster_id"], row["namespace"]): return None
        return {"kind": "incident", "id": key, "name": (row.get("workload") or {}).get("name") or row.get("pod"), **_place(row)}

    def pattern(self, key):
        row = self.patterns.get(key)
        if row is None or not covers(self.scopes, row["cluster_id"], row["namespace"]): return None
        return {"kind": "pattern", "id": key, "name": row["workload"].partition("/")[2] or row["workload"], "text": row["template"][:200], **_place(row)}

    def lesson(self, key):
        row = self.documents.get(experience.KIND, key)
        if row is None or not covers(self.scopes, row["cluster_id"], row["namespace"]): return None
        return {"kind": "lesson", "id": key, "name": row["workload"].partition("/")[2] or row["workload"], **_place(row)}

    def finder(self, action):
        for prefixes, find in ((APPROVALS, self.approval), (INCIDENTS, self.incident), (("error_pattern.",), self.pattern), (("lesson.",), self.lesson)):
            if action.startswith(prefixes): return find

    def of(self, entries) -> dict[str, dict]:
        """{target: what it is}. One lookup per thing, however often it appears."""
        found, seen = {}, set()
        for entry in entries:
            find = self.finder(entry.action) if entry.target else None
            if find is None or entry.target in seen: continue
            seen.add(entry.target)
            try: name = find(entry.target)
            except (ClusterError, KeyError, ValueError): name = None  # not theirs to see, or written by an older version
            if name: found[entry.target] = name
        return found
