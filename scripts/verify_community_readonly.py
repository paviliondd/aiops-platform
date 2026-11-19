"""Verify read-only Community collection on the dedicated kind lab and disposable PostgreSQL."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from render_cluster_onboarding import render

ROOT = Path(__file__).resolve().parents[1]
CLUSTER = "aiops-community-readonly"
NAMESPACE = "community-lab"
SUBJECT = "community-lab-viewer"
WORKLOAD = "crash-demo"


def command(*args, input_text=None, check=True):
    result = subprocess.run(args, input=input_text, capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} failed with exit code {result.returncode}")
    return result


def wait_until(check, *, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(1)
    raise RuntimeError("Timed out waiting for the lab prerequisite")


def verify_lab(kubeconfig: Path, runtime: Path):
    def kube(*args, **kwargs):
        return command("kubectl", "--kubeconfig", str(kubeconfig), "--context", f"kind-{CLUSTER}", *args, **kwargs)

    config = json.loads(kube("config", "view", "--minify", "--flatten", "--raw", "-o", "json").stdout)
    cluster = config["clusters"][0]["cluster"]
    node = json.loads(kube("get", "node", f"{CLUSTER}-control-plane", "-o", "json").stdout)
    if config["clusters"][0]["name"] != f"kind-{CLUSTER}" or node["metadata"]["name"] != f"{CLUSTER}-control-plane":
        raise RuntimeError("Expected the dedicated Community kind cluster")
    server_version = node["status"]["nodeInfo"]["kubeletVersion"]
    rbac, entry = render("kind-lab", NAMESPACE, cluster["server"], "dev", [SUBJECT])
    namespace = {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NAMESPACE}}
    labels = {"app": WORKLOAD}
    container = {
        "name": "crash", "image": "busybox:1.37",
        "command": ["sh", "-c", "echo 'community demo failure'; exit 1"],
        "resources": {"requests": {"cpu": "10m", "memory": "8Mi"}, "limits": {"cpu": "100m", "memory": "32Mi"}},
    }
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": WORKLOAD, "namespace": NAMESPACE},
        "spec": {"replicas": 1, "selector": {"matchLabels": labels}, "template": {
            "metadata": {"labels": labels},
            "spec": {"automountServiceAccountToken": False, "containers": [container]},
        }},
    }
    for manifest in (namespace, rbac, deployment):
        kube("apply", "-f", "-", input_text=json.dumps(manifest))

    reader = f"system:serviceaccount:{NAMESPACE}:aiops-reader"
    for verb, resource, namespace_name, expectation in (
        ("get", "pods", NAMESPACE, "yes"),
        ("get", "pods/log", NAMESPACE, "yes"),
        ("get", "secrets", NAMESPACE, "no"),
        ("patch", "deployments", NAMESPACE, "no"),
        ("list", "pods", "default", "no"),
    ):
        result = kube("auth", "can-i", verb, resource, "-n", namespace_name, "--as", reader, check=False)
        if result.stdout.strip() != expectation:
            raise RuntimeError(f"Unexpected Kubernetes RBAC result for {verb} {resource}")

    ca = runtime / "ca.crt"
    ca.write_bytes(base64.b64decode(cluster["certificate-authority-data"]))
    token = runtime / "reader-token"
    token.touch(mode=0o600)
    token.write_text(kube("-n", NAMESPACE, "create", "token", "aiops-reader", "--duration=10m").stdout)
    entry.update(ca_file=str(ca), token_file=str(token))
    return entry, server_version


def verify_api(entry, database_url):
    os.environ.update(
        DATABASE_URL=database_url, K8S_CLUSTERS=json.dumps([entry]),
        NOTIFICATIONS_ENABLED="false", NOTIFICATION_OUTBOX_ENABLED="false",
        PYTHONPATH=os.pathsep.join(str(ROOT / path) for path in (
            "apps/api", "packages/actions-schema", "packages/scrubber", "workers/sandbox-runner",
        )),
    )
    sys.path[:0] = os.environ["PYTHONPATH"].split(os.pathsep)

    from fastapi.testclient import TestClient
    from app.auth import User, current_user
    from app.deps import get_audit_service
    from app.main import app

    user = User(SUBJECT, SUBJECT, None, ["viewer"], "viewer")
    app.dependency_overrides[current_user] = lambda: user
    with subprocess.Popen([sys.executable, "-m", "app.watcher"], stdout=subprocess.DEVNULL) as collector:
        try:
            with TestClient(app) as api:
                cluster = entry["id"]
                inventory_url = f"/api/clusters/{cluster}/workloads"
                scope = {"cluster_id": cluster, "namespace": NAMESPACE}

                def expect(path, *, status=200, params=None):
                    response = api.get(path, params=params)
                    if response.status_code != status:
                        raise RuntimeError(f"{path} returned {response.status_code}, expected {status}")
                    return response.json()

                def incident_with_repeat():
                    if collector.poll() is not None:
                        raise RuntimeError("Collector exited before detecting the incident")
                    page = expect("/api/incidents", params=scope)
                    return next((row for row in page["items"]
                                 if "CrashLoopBackOff" in row["signals"] and row["occurrences"] >= 2), None)

                incident = wait_until(incident_with_repeat)
                detail = expect(f"/api/incidents/{incident['id']}")
                inventory = expect(inventory_url, params={"namespace": NAMESPACE})
                investigation = expect(f"/api/clusters/{cluster}/investigate", params={
                    "namespace": NAMESPACE, "kind": "Deployment", "name": WORKLOAD,
                })
                workload = investigation["workload"]
                assert any(item["uid"] == workload["uid"] for item in inventory["items"])
                assert any(item["name"] == detail["pod"] for item in investigation["graph"]["nodes"])
                assert detail["evidence"]["owner"]["workload"]["name"] == WORKLOAD
                assert "community demo failure" in str(detail["evidence"]["logs"])
                assert detail["observation"]["state"] == "observed"
                assert expect("/api/incidents", params=scope)["total"] == 1
                assert expect("/api/incidents", params={**scope, "namespace": "default"})["total"] == 0
                expect(inventory_url, status=403, params={"namespace": "default"})
                user = User("unlisted", "unlisted", None, ["viewer"], "viewer")
                assert expect("/api/clusters")["items"] == []
                expect(f"/api/incidents/{incident['id']}", status=403)
                assert get_audit_service().verify().ok
                return incident["id"]
        finally:
            collector.terminate()


@contextmanager
def disposable_database():
    container = command(
        "docker", "run", "--rm", "-d", "-e", "POSTGRES_USER=aiops",
        "-e", "POSTGRES_PASSWORD=aiops_dev_only", "-e", "POSTGRES_DB=aiops_test",
        "-p", "127.0.0.1::5432", "pgvector/pgvector:pg16",
    ).stdout.strip()
    try:
        wait_until(lambda: command(
            "docker", "exec", container, "pg_isready", "-h", "127.0.0.1",
            "-U", "aiops", "-d", "aiops_test", check=False,
        ).returncode == 0)
        address = command("docker", "port", container, "5432/tcp").stdout.strip()
        yield container, f"postgresql://aiops:aiops_dev_only@{address}/aiops_test"
    finally:
        command("docker", "stop", container)


def verify_restore(source, source_url, incident_id, runtime):
    from app.audit import AuditService, PostgresAuditStore
    from app.incidents import PostgresIncidentStore

    original_incident = PostgresIncidentStore(source_url).get(incident_id)
    original_audit = AuditService(PostgresAuditStore(source_url)).verify()
    assert original_incident is not None and original_audit.ok and original_audit.checked > 0

    archive = runtime / "backup.dump"
    with archive.open("xb") as output:
        subprocess.run(
            ["docker", "exec", source, "pg_dump", "-U", "aiops", "-d", "aiops_test", "-Fc"],
            stdout=output, check=True,
        )
    with disposable_database() as (target, target_url):
        with archive.open("rb") as data:
            subprocess.run(
                ["docker", "exec", "-i", target, "pg_restore", "-U", "aiops", "-d", "aiops_test",
                 "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges"],
                stdin=data, check=True,
            )
        restored_audit = AuditService(PostgresAuditStore(target_url)).verify()
        assert restored_audit == original_audit
        assert PostgresIncidentStore(target_url).get(incident_id) == original_incident
    print(f"PASS backup and restore: incident preserved, audit chain verified ({original_audit.checked} records)")


def main():
    kubeconfig = ROOT / ".local" / "community-readonly-kubeconfig"
    with tempfile.TemporaryDirectory(prefix="aiops-community-") as directory:
        runtime = Path(directory)
        entry, version = verify_lab(kubeconfig, runtime)
        with disposable_database() as (database, database_url):
            incident_id = verify_api(entry, database_url)
            print(f"PASS {version}: RBAC, collector, deduplication, incident evidence, workload ownership, scope and audit")
            verify_restore(database, database_url, incident_id, runtime)


if __name__ == "__main__":
    main()
