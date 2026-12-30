"""Run a disposable localhost AIOps browser lab with real OIDC and Kubernetes data."""
import argparse
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from urllib.request import urlopen

from verify_community_readonly import ROOT, command, disposable_database, verify_lab, wait_until

WEB = "http://localhost:3016"
API = "http://localhost:8016"
SSO = "http://localhost:8086"
ISSUER = f"{SSO}/realms/aiops"
VIEWER_SUB = "c3c862f7-6cb3-4e6a-a9cc-bd642116799a"


@contextmanager
def container(*args):
    identifier = command("docker", "run", "--rm", "-d", *args).stdout.strip()
    try:
        yield identifier
    finally:
        command("docker", "stop", identifier)


def address(identifier, internal_port):
    return command("docker", "port", identifier, f"{internal_port}/tcp").stdout.strip()


def check_url(url):
    try:
        with urlopen(url, timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def demo_realm(destination):
    source = ROOT / "deploy/keycloak/realm-aiops.json"
    realm = json.loads(source.read_text())
    for user in realm["users"]:
        if user["username"] == "viewer1":
            user["id"] = VIEWER_SUB
    for client in realm["clients"]:
        if client["clientId"] == "aiops-web":
            client["redirectUris"] = [f"{WEB}/callback"]
            client["webOrigins"] = [WEB]
            client["attributes"]["post.logout.redirect.uris"] = f"{WEB}/"
    destination.write_text(json.dumps(realm))


@contextmanager
def child(args, env, cwd, *, quiet=False):
    output = subprocess.DEVNULL if quiet else None
    with subprocess.Popen(args, cwd=cwd, env=env, start_new_session=True, stdout=output) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-image", help="Locally built production Web image (Docker Desktop)")
    args = parser.parse_args()
    if args.web_image and args.web_image.startswith("-"):
        parser.error("Pass a Docker image name or ID")
    scratch = ROOT / ".local"
    scratch.mkdir(exist_ok=True)
    if not args.web_image and not (ROOT / "apps/web/node_modules/.bin/next").exists():
        raise RuntimeError("Install the web dependencies with npm ci in apps/web")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    with tempfile.TemporaryDirectory(prefix="browser-lab-", dir=scratch) as directory, ExitStack() as stack:
        runtime = Path(directory)
        entry, _ = verify_lab(scratch / "community-readonly-kubeconfig", runtime)
        entry["subjects"] = [VIEWER_SUB]
        realm = runtime / "realm-aiops.json"
        demo_realm(realm)
        stack.enter_context(container(
            "-p", "127.0.0.1:8086:8080",
            "-e", f"KC_HOSTNAME={SSO}", "-e", "KC_HTTP_ENABLED=true",
            "-v", f"{realm}:/opt/keycloak/data/import/realm-aiops.json:ro",
            "quay.io/keycloak/keycloak:26.0", "start-dev", "--import-realm",
        ))
        _, database_url = stack.enter_context(disposable_database())
        redis = stack.enter_context(container("-p", "127.0.0.1::6379", "redis:7-alpine"))
        opa = stack.enter_context(container(
            "-p", "127.0.0.1::8181", "-v", f"{ROOT}/packages/policies:/policies:ro",
            "openpolicyagent/opa:1.23.3-static", "run", "--server", "--addr=0.0.0.0:8181",
            "--ignore=*_test.rego", "/policies",
        ))
        backend = {
            **os.environ,
            "DATABASE_URL": database_url,
            "REDIS_URL": f"redis://{address(redis, 6379)}/0",
            "OPA_URL": f"http://{address(opa, 8181)}",
            "K8S_CLUSTERS": json.dumps([entry]),
            "OIDC_ISSUER": ISSUER,
            "OIDC_JWKS_URL": f"{ISSUER}/protocol/openid-connect/certs",
            "CORS_ORIGINS": WEB,
            "LLM_PROVIDERS": "[]",
            "AWS_COST_TRANSPORT_ENABLED": "false",
            "AWS_BILLING_SCOPES": "[]",
            "NOTIFICATIONS_ENABLED": "false",
            "NOTIFICATION_OUTBOX_ENABLED": "false",
            "PYTHONPATH": os.pathsep.join(str(ROOT / path) for path in (
                "apps/api", "packages/actions-schema", "packages/scrubber", "workers/sandbox-runner",
            )),
        }
        frontend = {
            **os.environ,
            "API_INTERNAL_URL": API,
            "AIOPS_PUBLIC_API_URL": API,
            "AIOPS_PUBLIC_KEYCLOAK_URL": SSO,
            "AIOPS_PUBLIC_KEYCLOAK_REALM": "aiops",
            "AIOPS_PUBLIC_KEYCLOAK_CLIENT_ID": "aiops-web",
            "NEXT_TELEMETRY_DISABLED": "1",
        }
        stack.enter_context(child([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8016"], backend, ROOT))
        stack.enter_context(child([sys.executable, "-m", "app.watcher"], backend, ROOT))
        if args.web_image:
            browser_config = [arg for key, value in frontend.items()
                              if key in ("AIOPS_PUBLIC_API_URL", "AIOPS_PUBLIC_KEYCLOAK_URL",
                                         "AIOPS_PUBLIC_KEYCLOAK_REALM", "AIOPS_PUBLIC_KEYCLOAK_CLIENT_ID")
                              for arg in ("-e", f"{key}={value}")]
            stack.enter_context(container(
                "-p", "127.0.0.1:3016:3000",
                "-e", "API_INTERNAL_URL=http://host.docker.internal:8016",
                *browser_config, args.web_image,
            ))
            web = None
        else:
            web_source = ROOT / "apps/web"
            web_workspace = runtime / "web"
            shutil.copytree(web_source, web_workspace, ignore=shutil.ignore_patterns("node_modules", ".next*", ".env*", "*.tsbuildinfo"))
            (web_workspace / "node_modules").symlink_to(web_source / "node_modules", target_is_directory=True)
            web = stack.enter_context(child(
                ["./node_modules/.bin/next", "dev", "-H", "127.0.0.1", "-p", "3016"], frontend, web_workspace, quiet=True,
            ))

        def ready():
            if web is not None and web.poll() is not None:
                raise RuntimeError("Web server exited before readiness")
            return check_url(f"{API}/ready") and check_url(f"{ISSUER}/.well-known/openid-configuration") and check_url(WEB)

        wait_until(ready)
        print(f"READY: {WEB}. Sign in with the viewer in the demo realm. Ctrl-C stops the lab.", flush=True)
        stop.wait(480)


if __name__ == "__main__":
    main()
