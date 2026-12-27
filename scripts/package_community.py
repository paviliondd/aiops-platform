"""Build a versioned Community source candidate from a Git commit."""
import argparse
import hashlib
import json
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
SOURCE_PATHS = (
    ".dockerignore", ".env.example", "COMMUNITY-START.md", "Makefile", "docker-compose.yml",
    "mkdocs.yml", "docs-requirements.txt",
    "apps/api/Dockerfile", "apps/api/requirements.txt", "apps/api/app",
    "apps/web/.dockerignore", "apps/web/Dockerfile", "apps/web/app",
    "apps/web/lib", "apps/web/next-env.d.ts", "apps/web/next.config.mjs",
    "apps/web/tests", "apps/web/package.json", "apps/web/package-lock.json", "apps/web/tsconfig.json",
    "packages/actions-schema/aiops_actions", "packages/actions-schema/actions.schema.json",
    "packages/scrubber/aiops_scrubber", "packages/policies",
    "deploy/community-demo.env", "deploy/compose.community-demo.yml", "deploy/compose.community-images.yml",
    "deploy/keycloak/realm-aiops.json", "deploy/helm/aiops-community", "deploy/helm/aiops", "deploy/addons",
    "install.sh", "scripts/demo-incident.sh",
    "scripts/community_docs.py", "scripts/render_cluster_onboarding.py",
    "scripts/verify_community_readonly.py", "scripts/run_community_browser_lab.py",
    "docs/README.md", "docs/INDEX.md", "docs/QUICKSTART.md",
    "docs/INSTALL.md", "docs/INSTALL-EN.md", "docs/AI-ANALYSIS.md", "docs/IAC-GENERATOR.md", "docs/OPERATIONS-RUNBOOK.md",
    "docs/SERVICES-AND-LEARNING.md", "docs/RELIABILITY.md", "docs/ON-CALL.md", "docs/ALERT-SOURCES.md", "docs/LOG-SOURCES.md",
    "docs/RELEASING.md", "docs/VERSUS-COMPARISON.md", "CHANGELOG.md",
    "docs/COMMUNITY-COMPATIBILITY.md", "docs/COMMUNITY-INVESTIGATION.md",
    "docs/COMMUNITY-OPERATIONS.md", "docs/COMMUNITY-HELM.md",
    "docs/CONNECT-NEW-K8S-CLUSTER.md",
    "docs/CONNECT-AWS-FINOPS.md", "templates",
    "workers/sandbox-runner/Dockerfile", "workers/sandbox-runner/aiops_sandbox",
    "workers/sandbox-runner/egress-proxy",
)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def package(ref: str, version: str, output: Path) -> Path:
    if not re.fullmatch(r"v?\d+\.\d+\.\d+(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?", version):
        raise ValueError("Use a version such as v0.1.0-rc.1")
    commit = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    tracked = set(git("ls-tree", "-r", "--name-only", "-z", commit).decode().split("\0"))
    paths = list(SOURCE_PATHS)
    if "LICENSE" in tracked:
        paths.append("LICENSE")
    selected = {
        name for name in tracked
        if any(name == path or name.startswith(path + "/") for path in paths)
    }
    missing = [path for path in paths if not any(name == path or name.startswith(path + "/") for name in selected)]
    if missing:
        raise ValueError("Commit is missing required source: " + ", ".join(missing))

    for name in sorted(selected):
        parts = PurePosixPath(name).parts
        if name != ".env.example" and any(part == ".env" or part.startswith(".env.") for part in parts):
            raise ValueError(f"Unexpected environment file in release: {name}")
        if PurePosixPath(name).suffix in {".key", ".pem", ".tfplan", ".tfstate", ".tfvars"}:
            raise ValueError(f"Unexpected credentials or runtime data path in release: {name}")

    prefix = f"aiops-community-{version}"
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"{prefix}.tar.gz"
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        draft = Path(tmp) / archive.name
        with draft.open("wb") as file:
            subprocess.run(
                ["git", "-C", str(ROOT), "archive", "--format=tar.gz", f"--prefix={prefix}/", commit, "--", *paths],
                check=True, stdout=file,
            )
        with tarfile.open(draft, "r:gz") as tar:
            for member in tar:
                if not (member.isfile() or member.isdir()):
                    raise ValueError(f"Unsupported archive entry: {member.name}")
        with draft.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        metadata = {
            "commit": commit, "version": version, "archive": archive.name,
            "sha256": digest, "license_included": "LICENSE" in selected,
        }
        checksum = Path(tmp) / "checksum"
        checksum.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
        manifest = Path(tmp) / "manifest"
        manifest.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        draft.replace(archive)
        checksum.replace(archive.with_suffix(".gz.sha256"))
        manifest.replace(archive.with_suffix(".gz.json"))
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="Git tag or commit")
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, default=ROOT / ".local" / "community-releases")
    args = parser.parse_args()
    try:
        print(package(args.ref, args.version, args.output))
    except (ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
