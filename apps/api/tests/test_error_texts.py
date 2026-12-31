"""Every error code people can meet has a sentence in both languages, so no page shows a bare code."""
import inspect
import re
from pathlib import Path

from app import connections, infra, infra_check
from app.llm import REFUSALS

ROOT = Path(__file__).resolve().parents[3]


def test_every_error_code_has_a_sentence_in_both_languages():
    codes = {code for f in (ROOT / "apps/api/app").glob("*.py") for code in re.findall(r"""(?:ClusterError|ConnectionProblem|InfraError|LocalAuthError|SetupError|BoxError)\(\s*["']([a-z_]+[a-z])["']""", f.read_text())}
    assert len(codes) > 80
    codes |= {prefix + code for code in REFUSALS for prefix in ("", "llm_")}
    for language in ("vi", "en"):
        text = (ROOT / f"apps/web/lib/{language}.ts").read_text()
        assert sorted(c for c in codes if f'"error:{c}":' not in text) == []


def test_every_connection_and_every_state_of_a_stack_has_words_in_both_languages():
    kinds = connections.KINDS.values()
    keys = {f"{prefix}:{k.id}" for k in kinds for prefix in ("kind", "kind-help")} | {f"{prefix}:{k.group}" for k in kinds for prefix in ("group", "group-help")} | {f"field:{f.name}" for k in kinds for f in k.fields}
    keys |= {f"stack:{s}" for s in infra.WAITING | infra.RUNNING | {"planned", "unchanged", "applied", "removed", "failed"}} | {"route:infra_apply"}
    keys |= {f"error:{code}" for code in re.findall(r"""CheckError\(\s*["']([a-z_]+)["']""", inspect.getsource(infra_check))}
    assert len(keys) > 100
    for language in ("vi", "en"):
        text = (ROOT / f"apps/web/lib/{language}.ts").read_text()
        assert sorted(k for k in keys if f'"{k}":' not in text) == []
