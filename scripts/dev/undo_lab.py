#!/usr/bin/env python3
"""Tries the last stage for real on a THROW-AWAY cluster where changes are on (./install.sh fixes on).

Three workloads get an approved change at the same time: one that stays healthy, a memory limit that kills the
container, and a return to a broken revision. AIOps must leave the first alone and put the other two back by itself.
It creates two accounts and one namespace. The namespace is removed at the end; use a cluster you delete afterwards.

    scripts/dev/undo_lab.py --context kind-try
"""
import argparse
import base64
import json
import secrets
import subprocess
import sys
import time

SPACE = "aiops-undo-lab"
CALLS = """import json, sys, urllib.request, urllib.error
for line in sys.stdin:
    c = json.loads(line)
    r = urllib.request.Request("http://localhost:8000" + c["path"], json.dumps(c["body"]).encode() if c["body"] is not None else None, {"Content-Type": "application/json", **({"Authorization": "Bearer " + c["token"]} if c["token"] else {})})
    try: print(json.dumps([200, json.loads(urllib.request.urlopen(r, timeout=60).read())]))
    except urllib.error.HTTPError as e: print(json.dumps([e.code, json.loads(e.read() or b"null")]))
"""
# Fills 30 MiB, then serves: healthy with a 64 MiB limit, killed with a 16 MiB one.
SERVE = "dd if=/dev/zero of=/cache/fill bs=1M count=30 2>/dev/null && mkdir -p /www && echo ok > /www/index.html && exec httpd -f -p 8080 -h /www"


class Lab:
    def __init__(self, context, namespace): self.context, self.namespace = context, namespace

    def kubectl(self, *args, given=None):
        done = subprocess.run(["kubectl", "--context", self.context, *args], input=given, capture_output=True, text=True, timeout=180)
        if done.returncode: sys.exit(f"kubectl {args[0]} {args[1]}: {done.stderr.strip()[-400:]}")
        return done.stdout

    def call(self, path, body=None, token=None, expect=200):
        # The pod that may write is a separate one; the web server sends these two calls there in the same way.
        writes = body is not None and (path.endswith("/proposals") or path.startswith("/api/executions/"))
        out = json.loads(self.kubectl("-n", self.namespace, "exec", "-i", "deploy/aiops-executor" if writes else "deploy/aiops-api", "--", "python", "-c", CALLS, given=json.dumps({"path": path, "body": body, "token": token}) + "\n"))
        if expect and out[0] != expect: sys.exit(f"{path}: HTTP {out[0]} {json.dumps(out[1])[:300]}")
        return out[1]

    def account(self, admin, name, role):
        first, second = secrets.token_urlsafe(18) + "aA1!", secrets.token_urlsafe(18) + "aA1!"
        self.call("/api/auth/users", {"username": name, "password": first, "role": role}, admin)
        token = self.call("/api/auth/login", {"username": name, "password": first})["access_token"]
        return self.call("/api/auth/password", {"current_password": first, "new_password": second}, token)["access_token"]


def workload(name, limit="64Mi", command=SERVE):
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": SPACE}, "spec": {"replicas": 1, "progressDeadlineSeconds": 60, "selector": {"matchLabels": {"app": name}},
            "strategy": {"type": "Recreate"}, "template": {"metadata": {"labels": {"app": name}}, "spec": {"terminationGracePeriodSeconds": 1, "volumes": [{"name": "cache", "emptyDir": {"medium": "Memory"}}],
            "containers": [{"name": "app", "image": "busybox:1.36", "command": ["sh", "-c", command], "volumeMounts": [{"name": "cache", "mountPath": "/cache"}], "readinessProbe": {"httpGet": {"path": "/", "port": 8080}, "periodSeconds": 3},
                            "resources": {"requests": {"cpu": "5m", "memory": "8Mi"}, "limits": {"memory": limit}}}]}}}}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context", required=True); p.add_argument("--namespace", default="aiops"); p.add_argument("--minutes", type=int, default=14)
    args = p.parse_args(); lab = Lab(args.context, args.namespace)
    password = base64.b64decode(lab.kubectl("-n", args.namespace, "get", "secret", "aiops-secrets", "-o", "jsonpath={.data.LOCAL_ADMIN_PASSWORD}")).decode()
    admin = lab.call("/api/auth/login", {"username": "admin", "password": password})["access_token"]
    asker, second = (lab.account(admin, f"lab-{role}-{secrets.token_hex(3)}", role) for role in ("operator", "admin"))
    try:
        lab.kubectl("create", "namespace", SPACE)
        # "returns" starts broken, then gets a good second revision: going back to revision 1 must fail and be undone.
        lab.kubectl("apply", "-f", "-", given=json.dumps(workload("returns", command="echo 'ERROR no licence'; sleep 2; exit 1")))
        time.sleep(4)
        for name in ("steady", "squeezed", "returns"): lab.kubectl("apply", "-f", "-", given=json.dumps(workload(name)))
        for name in ("steady", "squeezed", "returns"): lab.kubectl("-n", SPACE, "rollout", "status", f"deploy/{name}", "--timeout=120s")
        cluster = lab.call("/api/clusters", token=admin)["items"][0]["id"]
        for _ in range(30):
            if any(SPACE in c["namespaces"] for c in lab.call("/api/clusters", token=admin)["items"]): break
            time.sleep(5)
        base, changes = {"kind": "Deployment", "namespace": SPACE}, {}
        for name, action in {
            "steady": {"type": "scale", "replicas": 2}, "returns": {"type": "rollout_undo", "to_revision": 1},
            "squeezed": {"type": "patch_resource", "patch": {"spec": {"template": {"spec": {"containers": [{"name": "app", "resources": {"limits": {"memory": "16Mi"}}}]}}}}}}.items():
            asked = lab.call(f"/api/clusters/{cluster}/proposals", {"action": {**action, **base, "name": name}, "auto_rollback": True}, asker, expect=None)
            if "id" not in asked: sys.exit(f"{name}: the request was refused: {asked}")
            refused = lab.call(f"/api/approvals/{asked['id']}/approve", {}, asker, expect=None)
            assert "status" not in refused, "the requester approved their own request"
            for approver in (second, admin)[:asked["required_approvals"]]: lab.call(f"/api/approvals/{asked['id']}/approve", {}, approver)
            changes[name] = asked
        for name, asked in changes.items():
            ran = lab.call(f"/api/executions/{asked['id']}", {"expected_hash": asked["action_hash"]}, second, expect=None)
            print(f"{name}: {asked['actions'][0]['type']} sent, {ran.get('state') or ran}", flush=True)
        end, rows = time.time() + args.minutes * 60, {}
        while time.time() < end:
            time.sleep(20)
            rows = {name: lab.call(f"/api/executions/{asked['id']}", token=second) for name, asked in changes.items()}
            if all(r.get("recovery") and (r["recovery"]["verdict"] != "degraded" or (r.get("rollback") or {}).get("state") not in (None, "claimed")) for r in rows.values()): break
        good = True
        for name, row in rows.items():
            live = json.loads(lab.kubectl("-n", SPACE, "get", "deploy", name, "-o", "json"))
            seen = {"verdict": (row.get("recovery") or {}).get("verdict"), "undo": (row.get("rollback") or {}).get("state"), "reason": (row.get("rollback") or {}).get("reason"), "watched": [s["state"] for s in row.get("watch") or []],
                    "replicas": live["spec"]["replicas"], "limit": live["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"]["memory"], "ready": live["status"].get("readyReplicas", 0)}
            fine = seen["verdict"] == "healthy" and seen["undo"] is None and seen["replicas"] == 2 if name == "steady" else seen["verdict"] == "degraded" and seen["undo"] == "succeeded" and seen["limit"] == "64Mi" and "httpd" in json.dumps(live["spec"]["template"])
            good &= fine; print("ok  " if fine else "FAIL", name, json.dumps(seen), flush=True)
        for name in ("squeezed", "returns"): lab.kubectl("-n", SPACE, "rollout", "status", f"deploy/{name}", "--timeout=120s")
        print("everything that was undone runs again")
        return 0 if good else 1
    finally: lab.kubectl("delete", "namespace", SPACE, "--ignore-not-found", "--wait=false")


if __name__ == "__main__": sys.exit(main())
