"""Every error code people can meet has a sentence in both languages, so no page shows a bare code."""
import re
from pathlib import Path

from app.llm import REFUSALS

ROOT = Path(__file__).resolve().parents[3]


def test_every_error_code_has_a_sentence_in_both_languages():
    codes = {code for f in (ROOT / "apps/api/app").glob("*.py") for code in re.findall(r"""ClusterError\(\s*["']([a-z_]+[a-z])["']""", f.read_text())}
    assert len(codes) > 80
    codes |= {prefix + code for code in REFUSALS for prefix in ("", "llm_")}
    for language in ("vi", "en"):
        text = (ROOT / f"apps/web/lib/{language}.ts").read_text()
        assert sorted(c for c in codes if f'"error:{c}":' not in text) == []
