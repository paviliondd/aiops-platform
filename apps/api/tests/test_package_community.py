"""The Community package holds everything its own documentation and images are built from."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("package_community", ROOT / "scripts/package_community.py")
packager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packager)


def held(path):
    return any(path == p or path.startswith(p + "/") for p in packager.SOURCE_PATHS)


def test_every_page_of_the_menu_is_packaged():
    text = (ROOT / "mkdocs.yml").read_text()
    pages = packager.nav_pages(text)
    assert len(pages) == len(re.findall(r"\.md\b", text)) > 20
    assert {"docs/README.md", "docs/INSTALL.md", "docs/ARCHITECTURE.md"} <= set(pages)
    assert all((ROOT / page).is_file() for page in pages)


def test_docs_hold_the_published_pages_only():
    pages = packager.nav_pages((ROOT / "mkdocs.yml").read_text())
    assert {"docs/" + p.name for p in (ROOT / "docs").glob("*.md")} == set(pages)
    assert {p.name for p in (ROOT / "docs").iterdir() if p.is_dir()} == {"images", "assets"}
    assert not held("dev-notes/PROGRESS-LOG.md") and not any("dev-notes" in p.read_text() for p in (ROOT / "docs").glob("*.md"))
    assert packager.nav_pages("  - scripts/community_docs.py\n  - toc:\n") == []


def test_every_file_the_images_copy_is_packaged():
    missing = []
    for dockerfile, base in (("apps/api/Dockerfile", ""), ("apps/web/Dockerfile", "apps/web/")):
        for line in re.findall(r"^COPY (?!--from)(.+)$", (ROOT / dockerfile).read_text(), re.M):
            missing += [base + src for src in line.split()[:-1] if src != "." and not held(base + src)]
    assert not missing
