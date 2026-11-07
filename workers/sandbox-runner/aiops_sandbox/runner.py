"""Dung va chay lenh `docker run` an toan cho Sandbox (muc 1.8, nguyen tac P3/P5/P7).

Thiet ke:
  - KHONG BAO GIO qua shell: moi thu la list argv. Cong cu chon bang `--entrypoint` (phai nam trong ALLOWED_TOOLS),
    tham so dua nguyen van sau ten image.
  - Container tam thoi (`--rm`), root filesystem chi doc, bo moi capability, khong the leo quyen,
    gioi han CPU/RAM/PID/thoi gian, chay bang user khong phai root.
  - Mang: mac dinh `none` (khong ra ngoai). Che do `egress-proxy`: chi noi vao mang noi bo, ra ngoai qua proxy
    chi cho phep ten mien trong allowlist (xem egress-proxy/).
  - Bi mat (credentials): chi truyen TEN bien vao `-e NAME`, gia tri di qua moi truong cua tien trinh docker,
    nen khong lo ra argv / `ps` / log.
  - Dau ra duoc che bi mat (aiops_scrubber) truoc khi tra ve.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Literal, Mapping

try:  # P7: che bi mat trong dau ra. Thieu package -> fail closed khi scrub_output=True
    from aiops_scrubber import scrub_text as _scrub_text
except ImportError:  # pragma: no cover
    _scrub_text = None

ALLOWED_TOOLS = frozenset({"kubectl", "terraform", "aws", "az", "gcloud", "checkov", "infracost"})
DEFAULT_IMAGE = "aiops-sandbox-runner:latest"
SANDBOX_NETWORK = "aiops_sandbox_net"  # mang `internal: true` trong docker-compose.yml
EGRESS_PROXY_URL = "http://egress-proxy:3128"
RUN_UID = "10001:10001"
MAX_OUTPUT_BYTES = 1_000_000

_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_ENV_DENY = {"PATH", "HOME", "DOCKER_HOST", "LD_PRELOAD", "LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONSTARTUP"}
_MOUNT_DENY_PREFIXES = ("/var/run", "/run", "/proc", "/sys", "/dev", "/etc", "/root", "/boot")
_IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/\-]*(:[A-Za-z0-9._\-]+)?(@sha256:[0-9a-f]{64})?$")


@dataclass(frozen=True)
class SandboxSpec:
    tool: str
    args: tuple[str, ...] = ()
    image: str = DEFAULT_IMAGE
    timeout_s: int = 300
    cpus: float = 1.0
    memory_mb: int = 1024
    pids: int = 256
    network: Literal["none", "egress-proxy"] = "none"
    proxy_url: str = EGRESS_PROXY_URL
    env: Mapping[str, str] = field(default_factory=dict)
    # (duong dan tren host, duong dan trong container duoi /input) - luon chi doc
    mounts_ro: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.tool not in ALLOWED_TOOLS:
            raise ValueError(f"Cong cu khong duoc phep: {self.tool!r} (cho phep: {sorted(ALLOWED_TOOLS)})")
        if len(self.args) > 200 or any((not isinstance(a, str)) or "\x00" in a for a in self.args):
            raise ValueError("args khong hop le (phai la chuoi, khong chua NUL, toi da 200)")
        if not _IMAGE.match(self.image):
            raise ValueError(f"Ten image khong hop le: {self.image!r}")
        if not 1 <= self.timeout_s <= 3600:
            raise ValueError("timeout_s phai trong 1..3600")
        if not 0 < self.cpus <= 4:
            raise ValueError("cpus phai trong (0, 4]")
        if not 64 <= self.memory_mb <= 8192:
            raise ValueError("memory_mb phai trong 64..8192")
        if not 16 <= self.pids <= 1024:
            raise ValueError("pids phai trong 16..1024")
        if self.network not in ("none", "egress-proxy"):
            raise ValueError("network phai la 'none' hoac 'egress-proxy'")
        if not re.fullmatch(r"http://[a-z0-9][a-z0-9.-]*:[0-9]{1,5}", self.proxy_url) or not 1 <= int(self.proxy_url.rsplit(":",1)[1]) <= 65535:
            raise ValueError("proxy_url must be an internal HTTP service origin")
        for k, v in self.env.items():
            if not _ENV_NAME.match(k) or k in _ENV_DENY or k.startswith(("LD_", "DOCKER_")):
                raise ValueError(f"Ten bien moi truong khong duoc phep: {k!r}")
            if not isinstance(v, str) or "\x00" in v:
                raise ValueError(f"Gia tri bien {k} khong hop le")
        for host, cont in self.mounts_ro:
            if not host.startswith("/") or any(c in host for c in ":,\x00") or ".." in host.split("/"):
                raise ValueError(f"Duong dan host khong hop le: {host!r}")
            if host == "/" or host.startswith(_MOUNT_DENY_PREFIXES) or "docker.sock" in host:
                raise ValueError(f"Khong duoc mount duong dan nhay cam: {host!r}")
            if not cont.startswith("/input") or any(c in cont for c in ":,\x00") or ".." in cont.split("/"):
                raise ValueError(f"Duong dan trong container phai nam duoi /input: {cont!r}")


def build_docker_argv(spec: SandboxSpec, container_name: str) -> list[str]:
    """Tra ve argv (list) cua lenh `docker run`. Khong co shell nao tham gia."""
    argv = [
        "docker", "run", "--rm",
        "--name", container_name,
        "--label", "aiops.sandbox=1",
        "--network", "none" if spec.network == "none" else SANDBOX_NETWORK,
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=256m",
        # terraform can chay file thuc thi (provider plugin) trong /work nen cho phep exec o day, nhung chi o tmpfs
        "--tmpfs", f"/work:rw,exec,nosuid,nodev,size=1g,uid={RUN_UID.split(':')[0]},gid={RUN_UID.split(':')[1]}",
        "--user", RUN_UID,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", str(spec.pids),
        "--memory", f"{spec.memory_mb}m",
        "--memory-swap", f"{spec.memory_mb}m",
        "--cpus", str(spec.cpus),
        "--ulimit", "nofile=1024:1024",
        "--workdir", "/work",
    ]
    for name in sorted(spec.env):
        argv += ["-e", name]  # chi TEN; gia tri di qua moi truong cua tien trinh docker
    if spec.network == "egress-proxy":
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            argv += ["-e", f"{name}={spec.proxy_url}"]
        argv += ["-e", "NO_PROXY=localhost,127.0.0.1", "-e", "no_proxy=localhost,127.0.0.1"]
    for host, cont in spec.mounts_ro:
        argv += ["-v", f"{host}:{cont}:ro"]
    argv += ["--entrypoint", spec.tool, spec.image, *spec.args]
    return argv


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_s: float
    container: str


def _cap(text: str | bytes | None) -> str:
    if text is None:
        return ""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    raw = text.encode("utf-8")
    if len(raw) > MAX_OUTPUT_BYTES:
        return raw[:MAX_OUTPUT_BYTES].decode("utf-8", "replace") + "\n...[cat bot dau ra]"
    return text


def _docker_env(spec: SandboxSpec) -> dict[str, str]:
    base = {k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CONTEXT") if k in os.environ}
    return {**base, **spec.env}


def run_sandbox(
    spec: SandboxSpec,
    *,
    scrub_output: bool = True,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    name: str | None = None,
) -> SandboxResult:
    """Chay mot lenh trong container tam thoi. Het han thi `docker kill` roi bao timed_out."""
    if scrub_output and _scrub_text is None:
        raise RuntimeError("Thieu aiops_scrubber: khong the che bi mat trong dau ra (fail closed)")
    cname = name or f"aiops-sbx-{uuid.uuid4().hex[:12]}"
    argv = build_docker_argv(spec, cname)
    started = time.monotonic()
    timed_out = False
    try:
        p = runner(argv, capture_output=True, env=_docker_env(spec), timeout=spec.timeout_s, check=False)
        code, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        timed_out, code, out, err = True, 124, e.stdout, e.stderr
        try:  # dung container (con chay vi chi tien trinh docker CLI bi dung)
            runner(["docker", "kill", cname], capture_output=True, timeout=15, check=False)
        except Exception:
            pass
    out_s, err_s = _cap(out), _cap(err)
    if scrub_output:
        out_s, err_s = _scrub_text(out_s), _scrub_text(err_s)
    return SandboxResult(code, out_s, err_s, timed_out, round(time.monotonic() - started, 3), cname)
