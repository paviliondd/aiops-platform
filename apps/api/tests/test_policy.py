import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from app.policy import PolicyClient

POLICY_DIR = Path(__file__).resolve().parents[3] / "packages" / "policies"


def client_with(handler):
    return PolicyClient("http://opa.test", transport=httpx.MockTransport(handler))


def reply(json_body, status=200):
    return client_with(lambda req: httpx.Response(status, json=json_body))


INPUT = {"domain": "k8s", "environment": "dev", "action": {"type": "rollout_restart"}}


# ------------------------------------------------------------- fail closed
def test_allow_only_when_allow_true_and_no_reasons():
    d = reply({"result": {"allow": True, "reasons": []}}).evaluate(INPUT)
    assert d.allow and d.reasons == []


def test_deny_with_reasons_passthrough():
    d = reply({"result": {"allow": False, "reasons": ["protected_namespace"]}}).evaluate(INPUT)
    assert not d.allow and d.reasons == ["protected_namespace"]


def test_allow_true_but_reasons_present_is_denied():
    assert not reply({"result": {"allow": True, "reasons": ["x"]}}).evaluate(INPUT).allow


@pytest.mark.parametrize(
    "body",
    [
        {},  # OPA tra {} khi chua nap policy
        {"result": None},
        {"result": "allow"},
        {"result": {"allow": "true", "reasons": []}},  # khong phai bool that
        {"result": {"allow": 1, "reasons": []}},
        {"result": {"reasons": []}},
        {"result": {"allow": True}},  # thieu reasons
    ],
)
def test_malformed_or_missing_decision_is_denied(body):
    d = reply(body).evaluate(INPUT)
    assert not d.allow and d.reasons


def test_http_error_is_denied():
    d = reply({"result": {"allow": True, "reasons": []}}, status=500).evaluate(INPUT)
    assert not d.allow and d.reasons == ["policy_engine_unavailable"]


def test_connection_error_is_denied():
    def boom(req):
        raise httpx.ConnectError("opa down")

    d = client_with(boom).evaluate(INPUT)
    assert not d.allow and d.reasons == ["policy_engine_unavailable"]


def test_non_json_response_is_denied():
    d = client_with(lambda req: httpx.Response(200, text="<html>")).evaluate(INPUT)
    assert not d.allow


def test_sends_input_wrapped_for_opa():
    seen = {}

    def handler(req):
        seen["path"] = req.url.path
        seen["body"] = req.read()
        return httpx.Response(200, json={"result": {"allow": True, "reasons": []}})

    client_with(handler).evaluate(INPUT)
    assert seen["path"] == "/v1/data/aiops/authz/decision"
    assert b'"input"' in seen["body"]


# ------------------------------------------------------------- OPA that (neu co binary)
def _opa_bin():
    return os.environ.get("OPA_BIN") or shutil.which("opa")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def real_opa():
    opa = _opa_bin()
    if not opa or not POLICY_DIR.exists():
        pytest.skip("Khong co binary OPA (dat OPA_BIN=/duong/dan/opa) de chay test voi OPA that")
    port = _free_port()
    proc = subprocess.Popen(
        [opa, "run", "--server", f"--addr=127.0.0.1:{port}", str(POLICY_DIR / "aiops.rego")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(50):
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5).status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            pytest.fail("OPA khong khoi dong duoc")
        yield PolicyClient(f"http://127.0.0.1:{port}")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def k8s(env, **action):
    return {"domain": "k8s", "environment": env, "action": action}


def test_real_opa_allows_valid_restart(real_opa):
    d = real_opa.evaluate(k8s("staging", type="rollout_restart", kind="Deployment", namespace="shop", name="web"))
    assert d.allow


@pytest.mark.parametrize(
    "doc,reason",
    [
        (k8s("staging", type="rollout_restart", kind="Deployment", namespace="kube-system", name="coredns"), "protected_namespace"),
        (k8s("dev", type="rollout_restart", kind="Namespace", namespace="shop", name="x"), "forbidden_resource_kind"),
        (k8s("dev", type="patch_resource", kind="Secret", namespace="shop", name="s"), "forbidden_resource_kind"),
        (k8s("dev", type="read_secret", kind="Deployment", namespace="shop", name="web"), "secret_access_forbidden"),
        (k8s("production", type="scale", kind="Deployment", namespace="shop", name="web", replicas=0), "scale_to_zero_in_production"),
        (k8s("dev", type="exec", kind="Deployment", namespace="shop", name="web"), "action_not_allowed"),
        ({"domain": "terraform", "environment": "production", "action": {"type": "destroy"}}, "terraform_destroy_in_production"),
        ({"domain": "k8s", "action": {"type": "rollout_restart", "kind": "Deployment", "namespace": "shop"}}, "unknown_environment"),
    ],
)
def test_real_opa_denies_dangerous_actions(real_opa, doc, reason):
    d = real_opa.evaluate(doc)
    assert not d.allow and reason in d.reasons
