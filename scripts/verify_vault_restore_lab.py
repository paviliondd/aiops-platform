#!/usr/bin/env python3
"""Exercise Raft backup and restore in two disposable, networkless Vault containers."""

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

IMAGE = "hashicorp/vault:1.17"
CONFIG = """
disable_mlock = true
api_addr = "http://127.0.0.1:8200"
cluster_addr = "https://127.0.0.1:8201"
storage "raft" {
  path = "/vault/data"
  node_id = "restore-drill"
}
listener "tcp" {
  address = "127.0.0.1:8200"
  tls_disable = true
}
"""


def docker(*args, input_text=None, allowed=(0,)):
    result = subprocess.run(
        ["docker", *args], input=input_text, text=True, capture_output=True, timeout=120,
    )
    if result.returncode not in allowed:
        # Vault command output can contain credentials.
        raise RuntimeError(f"Docker {args[0]} failed with exit code {result.returncode}")
    return result.stdout


def vault(node, *args, token=None, allowed=(0,)):
    if token is None:
        return docker("exec", node, "vault", *args, allowed=allowed)
    return docker(
        "exec", "-i", node, "sh", "-ec",
        'IFS= read -r VAULT_TOKEN; export VAULT_TOKEN; exec vault "$@"',
        "vault-command", *args, input_text=token + "\n", allowed=allowed,
    )


def wait_status(node, predicate):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            status = json.loads(vault(node, "status", "-format=json", allowed=(0, 2)))
            if predicate(status):
                return
        except (RuntimeError, ValueError):
            pass
        time.sleep(0.5)
    raise RuntimeError("Vault did not reach the expected seal state")


def unseal(node, key):
    docker("exec", "-i", node, "sh", "-ec",
           'IFS= read -r key; exec vault operator unseal "$key"',
           input_text=key + "\n")
    wait_status(node, lambda status: status["sealed"] is False)


def initialize(node):
    keys = json.loads(vault(node, "operator", "init", "-key-shares=1",
                            "-key-threshold=1", "-format=json"))
    key, token = keys["unseal_keys_b64"][0], keys["root_token"]
    unseal(node, key)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            vault(node, "token", "lookup", "-format=json", token=token)
            return key, token
        except RuntimeError:
            time.sleep(0.5)
    raise RuntimeError("Vault did not finish its post-unseal setup")


def main():
    names = []
    with tempfile.TemporaryDirectory(prefix="aiops-vault-drill-") as directory:
        root = Path(directory)
        config = root / "vault.hcl"
        config.write_text(CONFIG, encoding="utf-8")
        config.chmod(0o600)

        def start(label):
            name = f"aiops-vault-{label}-{uuid4().hex[:12]}"
            docker(
                "run", "-d", "--name", name, "--network", "none", "--read-only",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--user", "0:0", "--tmpfs", "/vault/data:rw,nosuid,nodev,size=128m",
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=32m",
                "--mount", f"type=bind,source={root},target=/snapshots",
                "-e", "VAULT_ADDR=http://127.0.0.1:8200", "--entrypoint", "vault",
                IMAGE, "server", "-config=/snapshots/vault.hcl",
            )
            names.append(name)
            wait_status(name, lambda status: status["initialized"] is False)
            return name

        try:
            source = start("source")
            source_key, source_token = initialize(source)
            vault(source, "secrets", "enable", "-path=dr", "kv-v2", token=source_token)
            marker = uuid4().hex
            vault(source, "kv", "put", "-mount=dr", "example", f"marker={marker}", token=source_token)
            vault(source, "operator", "raft", "snapshot", "save", "/snapshots/drill.snap", token=source_token)
            (root / "drill.snap").chmod(0o600)

            restored = start("target")
            _, target_token = initialize(restored)
            vault(restored, "operator", "raft", "snapshot", "restore", "-force",
                  "/snapshots/drill.snap", token=target_token)
            wait_status(restored, lambda status: status["sealed"] is True)
            unseal(restored, source_key)
            recovered = vault(restored, "kv", "get", "-mount=dr", "-field=marker", "example", token=source_token)
            if recovered.strip() != marker:
                raise RuntimeError("Restored marker did not match")
            print("Vault Raft restore verified against a new, isolated node")
        finally:
            for name in reversed(names):
                docker("rm", "-f", "-v", name)


if __name__ == "__main__":
    os.umask(0o077)
    main()
