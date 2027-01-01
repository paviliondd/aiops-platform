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
    # Some releases exist for amd64 only without -static. Policies are tested with the version that is shipped.
    shipped = re.findall(r"openpolicyagent/opa:(\S+)", (ROOT / "deploy/helm/aiops/values.yaml").read_text())
    assert len(shipped) == 1 and shipped[0].endswith("-static")
    for path in ("docker-compose.yml", "Makefile", ".github/workflows/ci.yml", "scripts/run_community_browser_lab.py", "scripts/render_minikube.py"):
        assert re.findall(r"openpolicyagent/opa:([\w.-]+)", (ROOT / path).read_text()) == shipped, path


def test_shipped_images_carry_no_test_tools_or_package_managers():
    assert "pytest" not in (ROOT / "apps/api/requirements.txt").read_text()
    web = (ROOT / "apps/web/Dockerfile").read_text().split("\nFROM ")[-1]
    assert "rm -rf /usr/local/lib/node_modules" in web
    for path in ("apps/api/Dockerfile", "apps/web/Dockerfile"):
        assert all("@sha256:" in line for line in (ROOT / path).read_text().splitlines() if line.startswith("FROM ")), path


def functions(*names):
    text = (ROOT / "install.sh").read_text()
    return "\n".join(re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.M | re.S)[0] for name in names)


def shell(script, **env):
    return subprocess.run(["bash", "-euc", script], capture_output=True, text=True, timeout=30, env={"PATH": os.environ["PATH"], **env}).stdout.strip()


def test_first_passwords_are_strong_and_differ():
    made = shell(functions("strong_password") + "\nfor i in 1 2 3 4 5 6 7 8 9 10 11 12; do strong_password; echo; done").split("\n")
    assert len(set(made)) == 12
    for value in made:
        assert len(value) == 20 and value[0] != "-" and not set(value) & set("0OIl1 '\"\\$`")
        assert all(re.search(kind, value) for kind in ("[a-z]", "[A-Z]", "[0-9]", "[^A-Za-z0-9]"))


ACCESS = """tty() { return 1; }; say() { :; }; confirm() { return 1; }; find_helm() { :; }; h() { echo "$VALUES"; }; free_node_port() { echo 31000; }; last_node_port() { :; }; machine_ip() { echo 10.0.0.5; }; internet_ip() { echo 203.0.113.7; }
node_ips() { echo 10.0.0.5; }; kn() { case "$*" in *aiops-panel*) printf '%s' "$SERVICE" ;; *) return 1 ;; esac; }; private_ip() { case "$1" in 10.*) return 0 ;; esac; return 1; }
RELEASE=aiops; PANEL=x; PANEL_IPS=""; PANEL_ADDRESS=""; LOCAL_ONLY=${LOCAL_ONLY:-0}; LOAD_BALANCER=${LOAD_BALANCER:-0}; NODE_PORT=${NODE_PORT:-}; HOST=${HOST:-}; INSTALLED=${INSTALLED:-}
"""


@pytest.mark.parametrize("given, expected", [
    ({"DISTRO": "k3s"}, "NodePort 31000 203.0.113.7,10.0.0.5,"), ({"DISTRO": "eks"}, "none"), ({"DISTRO": "k3s", "LOCAL_ONLY": "1"}, "none"), ({"DISTRO": "eks", "LOAD_BALANCER": "1"}, "LoadBalancer"),
    ({"DISTRO": "k3s", "HOST": "aiops.example.com"}, "none"), ({"DISTRO": "k3s", "NODE_PORT": "30080"}, "NodePort 30080"),
    ({"DISTRO": "k3s", "INSTALLED": "1", "SERVICE": "NodePort 31555"}, "NodePort 31555"),  # an upgrade keeps the address
    ({"DISTRO": "k3s", "INSTALLED": "1", "VALUES": '{"panel":{"expose":"none"}}'}, ""),  # and keeps the choice not to open a port
])
def test_how_people_reach_the_interface(given, expected):
    out = shell(ACCESS + functions("choose_access") + '\nchoose_access || true; echo "$PANEL $NODE_PORT $PANEL_IPS"', **{"SERVICE": "", "VALUES": "{}", **given})
    assert out.startswith(expected) and (expected or not out)


@pytest.mark.parametrize("args", [("install", "--node-port", "8080"), ("install", "--node-port", "30080;id"), ("install", "--panel-address", "a b")])
def test_unusable_addresses_and_ports_are_refused(machine, args):
    machine.stub("kubectl")
    code, _, calls = machine(*args)
    assert code == 1 and "create" not in calls and "apply" not in calls


@pytest.mark.parametrize("given, expected", [({"RELEASED": "0"}, "install.sh install"), ({"RELEASED": "1", "BUILDS": "0"}, "install.sh install --build"), ({"RELEASED": "1", "BUILDS": "1"}, "git pull")])
def test_a_release_without_a_panel_says_so_and_what_to_do(given, expected):
    stubs = 'warn() { echo "$2"; }; say() { echo "$2"; }; published() { return $RELEASED; }; loadable() { return $BUILDS; }; builder() { :; }; REPO=r; VERSION=0.7.0\n'
    out = shell(stubs + functions("no_panel") + "\nno_panel 0.6.0", **{"BUILDS": "1", **given})
    assert "(0.6.0)" in out and expected in out.split("\n")[1]


@pytest.mark.parametrize("given", [{"IMG_API": "docker.io/library/aiops-api:new"}, {"IMG_API": ""}])
def test_the_second_deployment_of_an_upgrade_keeps_the_new_chart(given, tmp_path):
    """The first one upgrades; the second only stores the address. The version found at the start is outdated by then."""
    (tmp_path / "address.json").write_text('{"publicUrl":"https://203.0.113.7:31000"}')
    stubs = f'REPO=o/r; SOURCE=/src; TMP={tmp_path}; INSTALLED=ns/ghcr.io/o/r/aiops-api:0.6.0; git() {{ :; }}; tar() {{ mkdir -p $TMP/chart/deploy/helm/aiops; touch $TMP/chart/deploy/helm/aiops/Chart.yaml; }}; curl() {{ :; }}\n'
    out = shell(stubs + functions("choose_chart") + f'\nchoose_chart {tmp_path}/address.json; echo "$CHART"', **given)
    assert out == ("/src" if given["IMG_API"] else f"{tmp_path}/chart") + "/deploy/helm/aiops"


@pytest.mark.parametrize("args", [("password", "--reset"), ("backup",), ("restore",), ("ai",), ("notify",), ("webhook",), ("open",)])
def test_a_dry_run_is_refused_where_it_would_change_something(machine, args):
    """Seen in real use: password --reset --dry-run really changed the password."""
    machine.stub("kubectl", "exit 0")
    code, text, calls = machine(*args, "--dry-run", "--yes")
    assert code == 1 and "has no --dry-run" in text and "kubectl" not in calls


UNINSTALL = """installed() { :; }; find_helm() { :; }; say() { echo "$2"; }; ok() { echo "$2"; }; warn() { :; }; confirm() { return 0; }; remove_bridge() { :; }; h() { echo "helm $*"; }; kn() { echo "kubectl $*" >> "$LOG"; case "$*" in *nodePort*) echo 31555 ;; *-provisioner*) return 1 ;; esac; }
NS=aiops; RELEASE=aiops; YES=1; BRIDGE=/nonexistent
"""


@pytest.mark.parametrize("dry, data", [("1", "0"), ("1", "1"), ("0", "0")])
def test_a_dry_run_of_uninstall_only_lists(dry, data, tmp_path):
    (tmp_path / "log").touch()
    done = subprocess.run(["bash", "-euc", UNINSTALL + functions("cmd_uninstall") + "\ncmd_uninstall"], capture_output=True, text=True, timeout=30, env={"PATH": os.environ["PATH"], "DRY": dry, "DELETE_DATA": data, "LOG": str(tmp_path / "log")})
    changes = [c for c in (tmp_path / "log").read_text().splitlines() if not c.startswith("kubectl get")]
    assert done.returncode == 0, done.stderr
    if dry == "1": assert changes == [] and "helm" not in done.stdout and "nothing was changed" in done.stdout
    else: assert any("annotate secret aiops-panel aiops.io/node-port=31555" in c for c in changes) and "fixes on" in done.stdout


@pytest.mark.parametrize("saved, used, expected", [("31555", "30001 30002", "31555"), ("31555", "31555", ""), ("", "", ""), ("80;id", "", "")])
def test_an_installation_that_comes_back_keeps_its_port(saved, used, expected):
    assert shell('kn() { echo "$SAVED"; }; k() { echo "$USED"; }\n' + functions("last_node_port") + "\nlast_node_port", SAVED=saved, USED=used) == expected


@pytest.mark.parametrize("answers, asked, expected", [("404 404 200", 3, "yes"), ("404 404 404 404 200", 4, "no"), ("000 200", 1, "no"), ("200", 1, "yes")])
def test_one_wrong_answer_of_the_registry_is_not_believed(answers, asked, expected, tmp_path):
    """ghcr.io now and then answers 404 for an image that exists."""
    stub = f'sleep() {{ :; }}; curl() {{ case "$*" in *token*scope*) echo \'{{"token":"t"}}\' ;; *) echo x >> {tmp_path}/n; set -- $ANSWERS; shift $(($(wc -l < {tmp_path}/n) - 1)); printf %s "$1" ;; esac; }}\n'
    assert shell(stub + functions("published") + "\nif published o/r 1; then echo yes; else echo no; fi", ANSWERS=answers) == expected
    assert len((tmp_path / "n").read_text().split()) == asked
