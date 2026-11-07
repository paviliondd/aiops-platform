"""Kiem thu Sandbox Runner (muc 1.8): dung lenh an toan, chan cong cu la, khong ro ri bi mat, het gio thi kill."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from aiops_sandbox import ALLOWED_TOOLS, SANDBOX_NETWORK, SandboxSpec, build_docker_argv, run_sandbox
from aiops_sandbox.runner import MAX_OUTPUT_BYTES

HERE = Path(__file__).resolve().parents[1]


def argv_of(**kw):
    kw.setdefault("tool", "kubectl")
    return build_docker_argv(SandboxSpec(**kw), "sbx-test")


def has_pair(argv, flag, value):
    return any(argv[i] == flag and argv[i + 1] == value for i in range(len(argv) - 1))


# ------------------------------------------------------------- co che cach ly
def test_hardening_flags_are_always_present():
    a = argv_of()
    assert a[:3] == ["docker", "run", "--rm"]  # container tu huy
    assert "--read-only" in a
    assert has_pair(a, "--cap-drop", "ALL")
    assert has_pair(a, "--security-opt", "no-new-privileges")
    assert has_pair(a, "--network", "none")
    assert has_pair(a, "--user", "10001:10001")
    for flag in ("--pids-limit", "--memory", "--memory-swap", "--cpus"):
        assert flag in a
    tmp = next(v for i, v in enumerate(a) if a[i - 1] == "--tmpfs" and v.startswith("/tmp:"))
    assert "noexec" in tmp  # /tmp khong cho thuc thi


def test_never_runs_as_root_or_privileged():
    a = argv_of()
    assert "--privileged" not in a and "--pid" not in a and "--ipc" not in a
    assert not any(x.startswith("--cap-add") for x in a)
    assert not any("docker.sock" in x for x in a)
    uid = next(a[i + 1] for i, x in enumerate(a) if x == "--user")
    assert not uid.startswith("0")


def test_resource_limits_follow_spec():
    a = argv_of(cpus=2.0, memory_mb=512, pids=64)
    assert has_pair(a, "--cpus", "2.0") and has_pair(a, "--memory", "512m") and has_pair(a, "--pids-limit", "64")


@pytest.mark.parametrize("kw", [
    {"timeout_s": 0}, {"timeout_s": 3601}, {"cpus": 0}, {"cpus": 5}, {"memory_mb": 32},
    {"memory_mb": 99999}, {"pids": 1}, {"pids": 5000}, {"network": "host"}, {"network": "bridge"},
])
def test_out_of_range_limits_are_rejected(kw):
    with pytest.raises(ValueError):
        SandboxSpec(tool="kubectl", **kw)


# ------------------------------------------------------------- khong qua shell, chi cong cu trong allowlist
@pytest.mark.parametrize("tool", [
    "bash", "sh", "curl", "rm", "docker", "python", "/bin/sh", "kubectl; ls", "kubectl && id", "../kubectl", "", "KUBECTL",
])
def test_tools_outside_allowlist_are_rejected(tool):
    with pytest.raises(ValueError):
        SandboxSpec(tool=tool)


def test_allowlist_matches_documented_tools():
    assert ALLOWED_TOOLS == {"kubectl", "terraform", "aws", "az", "gcloud", "checkov", "infracost"}


def test_shell_metacharacters_stay_single_literal_args():
    evil = ["; rm -rf /", "$(whoami)", "`id`", "a && b", "x | y", "--token=abc\nrm -rf /", "$HOME", "'; drop table"]
    a = argv_of(tool="kubectl", args=tuple(evil))
    assert a[-len(evil):] == evil  # nguyen van, moi cai la mot phan tu argv rieng
    assert all(isinstance(x, str) for x in a)


def test_tool_is_selected_only_via_entrypoint_before_image_then_args():
    a = argv_of(tool="terraform", args=("plan", "-out=tfplan"))
    i = a.index("--entrypoint")
    assert a[i + 1] == "terraform" and a[i + 2] == "aiops-sandbox-runner:latest" and a[i + 3:] == ["plan", "-out=tfplan"]


def test_args_must_be_clean_strings():
    with pytest.raises(ValueError):
        SandboxSpec(tool="kubectl", args=("ok", "bad\x00arg"))
    with pytest.raises(ValueError):
        SandboxSpec(tool="kubectl", args=(1,))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        SandboxSpec(tool="kubectl", args=tuple("x" for _ in range(201)))


@pytest.mark.parametrize("image", ["", "UPPER/case", "img with space", "img;rm", "$(x)", "-evil", "a\nb"])
def test_bad_image_names_rejected(image):
    with pytest.raises(ValueError):
        SandboxSpec(tool="kubectl", image=image)


# ------------------------------------------------------------- mang
def test_default_network_is_none():
    assert has_pair(argv_of(), "--network", "none")
    assert not any("PROXY" in x.upper() for x in argv_of())


def test_egress_proxy_mode_uses_internal_network_and_proxy_env():
    a = argv_of(network="egress-proxy")
    assert has_pair(a, "--network", SANDBOX_NETWORK)
    assert "HTTPS_PROXY=http://egress-proxy:3128" in a
    assert not has_pair(a, "--network", "bridge") and not has_pair(a, "--network", "host")


def test_compose_defines_internal_sandbox_network_and_proxy_on_it():
    compose = (HERE.parents[1] / "docker-compose.yml").read_text(encoding="utf-8")
    assert f"name: {SANDBOX_NETWORK}" in compose and "internal: true" in compose
    assert "egress-proxy:" in compose and 'profiles: ["sandbox"]' in compose


def test_proxy_config_denies_by_default():
    conf = (HERE / "egress-proxy" / "squid.conf").read_text(encoding="utf-8")
    lines = [l.strip() for l in conf.splitlines() if l.strip() and not l.startswith("#")]
    assert lines.index("http_access allow allowed_domains") < lines.index("http_access deny all")
    assert lines[-1] != "http_access allow all" and lines.count("http_access deny all") == 1
    assert "http_access allow all" not in lines  # khop chinh xac, khong phai tien to


def test_allowlist_has_no_overlapping_entries():
    """squid bao loi khi 'a.b.com' va '.b.com' cung ton tai."""
    doms = [l.strip() for l in (HERE / "egress-proxy" / "allowed-domains.txt").read_text().splitlines()
            if l.strip() and not l.startswith("#")]
    wild = [d[1:] for d in doms if d.startswith(".")]
    for d in doms:
        base = d.lstrip(".")
        for w in wild:
            if base != w:
                assert not base.endswith("." + w), f"{d} chong lan voi .{w}"
    assert len(doms) == len(set(doms))


# ------------------------------------------------------------- bi mat (credentials)
def test_env_values_never_appear_in_argv_only_names():
    a = argv_of(env={"AWS_ACCESS_KEY_ID": "AKIAEXAMPLE", "AWS_SECRET_ACCESS_KEY": "s3cr3t-value"})
    joined = " ".join(a)
    assert "s3cr3t-value" not in joined and "AKIAEXAMPLE" not in joined
    assert has_pair(a, "-e", "AWS_ACCESS_KEY_ID") and has_pair(a, "-e", "AWS_SECRET_ACCESS_KEY")


@pytest.mark.parametrize("name", ["PATH", "HOME", "LD_PRELOAD", "LD_LIBRARY_PATH", "DOCKER_HOST", "lower", "1BAD", "A-B", "A B", ""])
def test_dangerous_or_malformed_env_names_rejected(name):
    with pytest.raises(ValueError):
        SandboxSpec(tool="kubectl", env={name: "x"})


def test_env_values_reach_docker_process_environment_not_argv():
    seen = {}

    def fake(argv, **kw):
        seen["argv"], seen["env"] = argv, kw["env"]
        return subprocess.CompletedProcess(argv, 0, b"ok", b"")

    run_sandbox(SandboxSpec(tool="aws", args=("sts", "get-caller-identity"), env={"AWS_SESSION_TOKEN": "tok-123"}), runner=fake)
    assert seen["env"]["AWS_SESSION_TOKEN"] == "tok-123"
    assert "tok-123" not in " ".join(seen["argv"])


def test_docker_process_gets_minimal_environment(monkeypatch):
    monkeypatch.setenv("SOME_APP_SECRET", "leak-me")
    seen = {}

    def fake(argv, **kw):
        seen["env"] = kw["env"]
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    run_sandbox(SandboxSpec(tool="kubectl"), runner=fake)
    assert "SOME_APP_SECRET" not in seen["env"]


# ------------------------------------------------------------- mount
def test_mounts_are_read_only_and_under_input():
    a = argv_of(mounts_ro=(("/srv/jobs/42", "/input/code"),))
    assert has_pair(a, "-v", "/srv/jobs/42:/input/code:ro")


@pytest.mark.parametrize("host,cont", [
    ("/var/run/docker.sock", "/input/x"), ("/", "/input/x"), ("/etc", "/input/x"), ("/proc", "/input/p"),
    ("relative/path", "/input/x"), ("/srv/a:b", "/input/x"), ("/srv/../etc", "/input/x"), ("/srv/ok", "/etc"),
    ("/srv/ok", "/input/../etc"), ("/srv/ok,rw", "/input/x"), ("/srv/ok", "/work"),
])
def test_dangerous_mounts_rejected(host, cont):
    with pytest.raises(ValueError):
        SandboxSpec(tool="kubectl", mounts_ro=((host, cont),))


# ------------------------------------------------------------- chay + dau ra
def test_result_fields_and_unique_container_names():
    names = []

    def fake(argv, **kw):
        names.append(argv[argv.index("--name") + 1])
        return subprocess.CompletedProcess(argv, 3, b"out", b"err")

    r1 = run_sandbox(SandboxSpec(tool="kubectl"), runner=fake)
    r2 = run_sandbox(SandboxSpec(tool="kubectl"), runner=fake)
    assert (r1.exit_code, r1.stdout, r1.stderr, r1.timed_out) == (3, "out", "err", False)
    assert r1.container == names[0] and names[0] != names[1] and names[0].startswith("aiops-sbx-")


def test_output_is_scrubbed_by_default_and_can_be_disabled():
    def fake(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, b"DB_PASSWORD=hunter2secret\n", b"api_key: abcd1234efgh5678")

    r = run_sandbox(SandboxSpec(tool="kubectl"), runner=fake)
    assert "hunter2secret" not in r.stdout and "abcd1234efgh5678" not in r.stderr and "REDACTED" in r.stdout
    raw = run_sandbox(SandboxSpec(tool="kubectl"), runner=fake, scrub_output=False)
    assert "hunter2secret" in raw.stdout


def test_huge_output_is_truncated():
    big = b"a" * (MAX_OUTPUT_BYTES + 5000)

    def fake(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, big, b"")

    r = run_sandbox(SandboxSpec(tool="kubectl"), runner=fake, scrub_output=False)
    assert len(r.stdout.encode()) < MAX_OUTPUT_BYTES + 100 and "cat bot" in r.stdout


def test_timeout_kills_the_container_and_reports_it():
    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["docker", "run"]:
            raise subprocess.TimeoutExpired(argv, kw["timeout"], output=b"partial", stderr=b"")
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    r = run_sandbox(SandboxSpec(tool="terraform", timeout_s=7), runner=fake, name="sbx-timeout")
    assert r.timed_out and r.exit_code == 124 and r.stdout == "partial"
    assert ["docker", "kill", "sbx-timeout"] in calls


# ------------------------------------------------------------- Dockerfile nhat quan voi allowlist
def test_dockerfile_installs_every_allowed_tool_and_runs_non_root():
    d = (HERE / "Dockerfile").read_text(encoding="utf-8")
    for marker in ("kubectl", "terraform", "awscli", "azure-cli", "google-cloud-cli", "checkov", "infracost"):
        assert marker in d, marker
    users = re.findall(r"^USER\s+(\S+)", d, re.M)
    assert users and users[-1] not in ("root", "0", "0:0")
    assert "docker.sock" not in d and "ENTRYPOINT" not in d and "sudo" not in d
    assert d.count("sha256sum -c") >= 3  # kubectl, terraform, infracost duoc xac minh checksum


def test_cli_dry_run_prints_command_without_running():
    out = subprocess.run(
        ["python", "-m", "aiops_sandbox", "--tool", "kubectl", "--dry-run", "--", "version", "--client"],
        capture_output=True, text=True, cwd=HERE, env={**os.environ, "PYTHONPATH": str(HERE)},
    )
    assert out.returncode == 0 and "--cap-drop ALL" in out.stdout and out.stdout.strip().endswith("version --client")


# ------------------------------------------------------------- tich hop that (chi khi co Docker + image)
@pytest.mark.skipif(
    os.environ.get("AIOPS_SANDBOX_INTEGRATION") != "1" or shutil.which("docker") is None,
    reason="Dat AIOPS_SANDBOX_INTEGRATION=1 va build image (make sandbox-image) de chay",
)
def test_integration_real_container_runs_tools_and_blocks_network():
    r = run_sandbox(SandboxSpec(tool="terraform", args=("version",)))
    assert r.exit_code == 0 and "Terraform" in r.stdout
    r = run_sandbox(SandboxSpec(tool="aws", args=("sts", "get-caller-identity"), timeout_s=60))
    assert r.exit_code != 0  # khong co mang/credentials -> phai that bai


def test_explicit_internal_proxy_is_used_without_changing_network_isolation():
    spec=SandboxSpec(tool='kubectl',network='egress-proxy',proxy_url='http://aiops-lab-proxy:3128')
    args=build_docker_argv(spec,'test-proxy')
    assert 'HTTPS_PROXY=http://aiops-lab-proxy:3128' in args
    assert args[args.index('--network')+1]=='aiops_sandbox_net'

@pytest.mark.parametrize('proxy',['http://user:password@proxy:3128','http://proxy:99999','https://proxy:443','http://proxy:3128/path'])
def test_proxy_origin_rejects_credentials_paths_and_invalid_ports(proxy):
    with pytest.raises(ValueError):SandboxSpec(tool='kubectl',proxy_url=proxy)
