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
    for path in (f for f in config if isinstance(f, str)):
        lines = [line for line in (ROOT / path).read_text().splitlines() if "x-release-please-version" in line]
        assert lines and all(VERSION in line for line in lines), path
    assert {f["path"] for f in config if isinstance(f, dict)} == {"apps/web/package.json", "apps/web/package-lock.json"}
