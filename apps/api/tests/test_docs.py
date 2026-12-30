"""The documentation only names routes, options, settings and menu entries that exist."""
import re
from pathlib import Path

import yaml

from app.main import app

ROOT = Path(__file__).resolve().parents[3]
PAGES = {p.name: p.read_text() for p in [*(ROOT / "docs").glob("*.md"), ROOT / "README.md"]}


def unknown(pattern, exists, pages=PAGES):
    found = {(name, m) for name, text in pages.items() for m in re.findall(pattern, text)}
    assert found
    return sorted(f for f in found if not exists(f[1]))


def test_api_routes_exist():
    shape = lambda path: re.sub(r"\{[^}]+\}", "{}", path)
    routes = {(m.upper(), shape(p)) for p, methods in app.openapi()["paths"].items() for m in methods}
    paths = {p for _, p in routes}
    rows = re.findall(r"^\| (`(?:GET|POST) .+?) \|", PAGES["API.md"], re.M)
    wanted = []
    for row in rows:
        method, base = "GET", ""
        for part in re.findall(r"`([^`]+)`", row):
            if " " in part: method, part = part.split(" ")
            wanted.append((method, shape(part if part.startswith("/api") or not base else base + part)))
            if not base and "{" in part: base = part.rsplit("/", 1)[0]  # the short ones after it are its neighbours
    missing = [w for w in wanted if w not in routes]
    assert len(wanted) > 30 and not missing
    fits = lambda p: any(re.match(q.replace("{}", "[^/]+") + "(/|$)", p) or q.startswith(p + "/") for q in paths)
    assert not unknown(r"(?<!apps)(/api/[a-z][\w/-]*[a-z])", fits)


def test_installer_commands_and_options_exist():
    script = (ROOT / "install.sh").read_text()
    assert not unknown(r"install\.sh ([a-z]+)", lambda c: re.search(rf"(?m)^cmd_{c}\(\)|[ |(]{c}[|)]", script))
    tables = {"CONFIGURATION.md": re.search(r"### Tùy chọn(.+?)\n## ", PAGES["CONFIGURATION.md"], re.S)[1]}
    assert not unknown(r"(--[a-z][a-z-]+)", lambda o: o in script, tables)
    lines = {n: "\n".join(re.findall(r"install\.sh [^`\n]*", t)) for n, t in PAGES.items()}
    assert not unknown(r"(--[a-z][a-z-]+)", lambda o: o in script, lines)


def test_chart_values_and_their_defaults_are_right():
    values = yaml.safe_load((ROOT / "deploy/helm/aiops/values.yaml").read_text())
    def get(key):
        node = values
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node: return KeyError
            node = node[part]
        return node
    text = re.search(r"## Values của chart(.+?)\n## ", PAGES["CONFIGURATION.md"], re.S)[1]
    rows = re.findall(r"^\| `([\w.]+)` \| (.+?) \|", text, re.M)
    assert len(rows) > 35 and not [k for k, _ in rows if get(k) is KeyError]
    wrong = {k: (d, get(k)) for k, d in rows if d.startswith("`") and yaml.safe_load(d.strip("`")) != get(k)}
    assert not wrong


def test_secret_keys_are_read_somewhere():
    code = "\n".join(p.read_text() for d in ("apps/api/app", "deploy/helm/aiops/templates") for p in (ROOT / d).rglob("*") if p.suffix in {".py", ".yaml"})
    names = {"CONFIGURATION.md": PAGES["CONFIGURATION.md"].split("## Khóa trong Secret")[1]}
    missing = unknown(r"`([A-Z][A-Z_]{4,})`", lambda n: n in code or n.lower() in code or n in (ROOT / "install.sh").read_text(), names)
    assert not missing


def test_menu_names_match_the_interface():
    vi = (ROOT / "apps/web/lib/vi.ts").read_text()
    assert not unknown(r"\*\*(?:Phát hiện|Phân tích|Xử lý|Cải thiện|Cài đặt) → ([^*→]+)\*\*", lambda n: f'"{n}"' in vi)
