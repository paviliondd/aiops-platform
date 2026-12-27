"""install.sh on machines it does not know. Real installations run in .github/workflows/fresh-machine.yml."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS = "bash sh env uname mktemp rm cat grep sed awk cut tr sort head tail hostname id df seq printf dirname sleep date find cksum mkdir".split()


@pytest.fixture
def machine(tmp_path):
    """A PATH with only basic tools. Every other command is a stub that records its call."""
    bin_dir, log = tmp_path / "bin", tmp_path / "calls"; bin_dir.mkdir(); log.touch()
    for tool in TOOLS:
        if found := shutil.which(tool): (bin_dir / tool).symlink_to(found)

    def stub(name, body="exit 1"):
        (bin_dir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> {log}\n{body}\n'); (bin_dir / name).chmod(0o755)

    def run(*args):
        done = subprocess.run([bin_dir / "bash", ROOT / "install.sh", *args, "--lang", "en"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, start_new_session=True,
                              env={"PATH": str(bin_dir), "HOME": str(tmp_path), "TMPDIR": str(tmp_path)})
        return done.returncode, done.stdout + done.stderr, log.read_text()
    stub("curl"); run.stub = stub
    return run


@pytest.mark.skipif(os.path.exists("/etc/rancher/k3s/k3s.yaml") or os.path.exists("/etc/kubernetes/admin.conf"), reason="this machine runs Kubernetes")
@pytest.mark.parametrize("args", [("install", "--yes"), ("status",), ("install", "--dry-run", "--install-cluster")])
def test_kubernetes_is_not_added_without_being_asked_for(machine, args):
    code, text, calls = machine(*args)
    assert code == 1 and "ubernetes" in text and "curl" not in calls


def test_an_unreachable_cluster_never_gets_a_second_one_next_to_it(machine):
    machine.stub("kubectl", 'case "$*" in *get-contexts*) echo work;; *current-context*) echo work;; *) echo "connection refused" >&2; exit 1;; esac')
    code, text, calls = machine("install", "--yes", "--install-cluster")
    assert code == 1 and "Cannot reach the cluster" in text and "curl" not in calls


def test_the_kubectl_of_k3s_is_told_where_the_users_configuration_is(machine, tmp_path):
    (tmp_path / ".kube").mkdir(); (tmp_path / ".kube/config").write_text("contexts: [work]\n")
    machine.stub("kubectl", 'echo "config=$KUBECONFIG" >&2; case "$*" in *get-contexts*|*current-context*) [ -n "$KUBECONFIG" ] && echo work;; *) echo "config=$KUBECONFIG" >&2; exit 1;; esac')
    assert f"config={tmp_path}/.kube/config" in machine("status")[1]


def test_a_missing_curl_is_explained(machine, tmp_path):
    (tmp_path / "bin/curl").unlink()
    code, text, _ = machine("install", "--yes")
    assert code == 1 and "curl command is needed" in text


def test_downloads_are_pinned():
    text = (ROOT / "install.sh").read_text()
    assert re.search(r'K3S_VERSION="v1\.\d+\.\d+\+k3s\d+" ; K3S_SHA256="[0-9a-f]{64}"', text)
    assert text.index('= "$K3S_SHA256" ]') < text.index('sh "$TMP/k3s.sh"')


def test_the_policy_image_runs_on_arm64():
    # openpolicyagent/opa:1.0.0 exists for amd64 only; the -static tag exists for both.
    for path in ("deploy/helm/aiops/values.yaml", "docker-compose.yml"):
        assert re.findall(r"openpolicyagent/opa:(\S+)", (ROOT / path).read_text()) == ["1.0.0-static"], path
