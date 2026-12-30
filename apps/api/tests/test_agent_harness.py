"""The instructions that every agent session loads stay short, and never point at something that is gone."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILLS = sorted((ROOT / ".claude/skills").glob("*/SKILL.md"))


def test_always_loaded_text_stays_small():
    # Sent with every request of every session, so each extra line is paid for hundreds of times.
    assert len((ROOT / "AGENTS.md").read_text()) <= 6000
    assert not (ROOT / "CLAUDE.md").exists()  # Claude Code would then stop reading AGENTS.md
    assert SKILLS and all(len(re.search(r"^description: (.+)$", s.read_text(), re.M)[1]) <= 220 for s in SKILLS)


def test_instructions_only_name_files_that_exist():
    missing = []
    for doc in [ROOT / "AGENTS.md", ROOT / "dev-notes/HANDOVER-AI.md", ROOT / "dev-notes/WEAKNESSES.md", *SKILLS]:
        for path in re.findall(r"`((?:apps|packages|workers|scripts|docs|dev-notes|deploy|\.claude|\.github)/[\w./-]+)`", doc.read_text()):
            if not (ROOT / path).exists(): missing.append(f"{doc.name}: {path}")
    assert not missing


def test_limits_keep_the_context_bounded():
    settings = json.loads((ROOT / ".claude/settings.json").read_text())
    assert 4000 <= settings["bashOutputMaxChars"] <= 15000 and 100000 <= settings["autoCompactWindow"] <= 250000
    assert set(settings) <= {"$schema", "bashOutputMaxChars", "autoCompactWindow"}  # shared settings never widen permissions
