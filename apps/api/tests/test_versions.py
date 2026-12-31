"""Every place that states the version must agree, or the installer would pull images that do not exist."""
import json
import re
from pathlib import Path

from app.version import VERSION

ROOT = Path(__file__).resolve().parents[3]


def test_every_file_states_the_same_version():
    chart = (ROOT / "deploy/helm/aiops/Chart.yaml").read_text()
    package, lock = (json.loads((ROOT / "apps/web" / name).read_text()) for name in ("package.json", "package-lock.json"))
    found = {"installer": re.search(r'^VERSION="([^"]+)"', (ROOT / "install.sh").read_text(), re.M)[1], "chart": re.search(r"^version: (\S+)", chart, re.M)[1],
             "app": re.search(r'^appVersion: "([^"]+)"', chart, re.M)[1], "web": package["version"], "lock": lock["version"], "lock root": lock["packages"][""]["version"],
             "manifest": json.loads((ROOT / ".release-please-manifest.json").read_text())["."]}
    assert found == dict.fromkeys(found, VERSION)
    assert re.fullmatch(r"\d+\.\d+\.\d+(-[a-z]+\.\d+)?", VERSION)


def test_the_release_tool_updates_every_version_line():
    config = json.loads((ROOT / "release-please-config.json").read_text())["packages"]["."]["extra-files"]
    # A plain .yaml path makes the tool rewrite the file and drop the marker comments, so appVersion would stay behind.
    assert not [f for f in config if isinstance(f, str) and f.endswith((".yaml", ".yml", ".json"))]
    marked = [f if isinstance(f, str) else f["path"] for f in config if isinstance(f, str) or f["type"] == "generic"]
    assert set(marked) == {"install.sh", "apps/api/app/version.py", "deploy/helm/aiops/Chart.yaml", "deploy/argocd/application.yaml"}
    for path in marked:
        lines = [line for line in (ROOT / path).read_text().splitlines() if "x-release-please-version" in line]
        assert lines and all(VERSION in line for line in lines), path
    assert {f["path"] for f in config if isinstance(f, dict) and f["type"] == "json"} == {"apps/web/package.json", "apps/web/package-lock.json"}
