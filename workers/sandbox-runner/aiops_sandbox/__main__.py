"""CLI thu nghiem: python -m aiops_sandbox --tool kubectl -- version --client"""

import argparse
import sys

from .runner import DEFAULT_IMAGE, SandboxSpec, build_docker_argv, run_sandbox


def main() -> int:
    ap = argparse.ArgumentParser(prog="aiops_sandbox", description="Chay 1 cong cu trong Sandbox tam thoi")
    ap.add_argument("--tool", required=True)
    ap.add_argument("--image", default=DEFAULT_IMAGE)
    ap.add_argument("--network", choices=["none", "egress-proxy"], default="none")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--dry-run", action="store_true", help="Chi in lenh docker, khong chay")
    ap.add_argument("args", nargs=argparse.REMAINDER, help="Tham so cho cong cu (dat sau --)")
    ns = ap.parse_args()
    args = tuple(a for a in ns.args if a != "--")[:200]
    spec = SandboxSpec(tool=ns.tool, args=args, image=ns.image, network=ns.network, timeout_s=ns.timeout)
    if ns.dry_run:
        print(" ".join(build_docker_argv(spec, "aiops-sbx-dryrun")))
        return 0
    r = run_sandbox(spec)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.timed_out:
        print(f"[het gio sau {spec.timeout_s}s]", file=sys.stderr)
    return r.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
