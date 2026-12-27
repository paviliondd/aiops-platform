"""Smaller prompts from the same evidence. Stored evidence never changes; only the copy sent to a model does."""
from __future__ import annotations

import json
import re

from .logscan import template

KEEP_FIRST, KEEP_LAST = 2, 1
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\S+ ")
# A different status code or host is a different fact, even when the rest of the line is the same.
FACTS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|(?<![\w.:-])[1-5]\d\d(?![\w.:-])|\b(?:exit|code|status)\w*\W{1,3}\d+", re.I)
LONG = 400  # template() cuts here, so longer lines only count as repeats when they are identical


def _kind(line: str):
    line = STAMP.sub("", line)
    return line if len(line) > LONG else (template(line), *FACTS.findall(line))


def compact_log(text: str) -> str:
    """Drop repeats of a line that differs only in times, ids or counters.

    The first two and the last one stay exactly as they were, so a model can still quote them and see when it started and ended.
    """
    lines = text.splitlines()
    kinds = [_kind(line) for line in lines]
    places: dict[object, list[int]] = {}
    for i, kind in enumerate(kinds): places.setdefault(kind, []).append(i)
    dropped: set[int] = set()
    notes: dict[int, int] = {}
    for kind, at in places.items():
        middle = at[KEEP_FIRST:-KEEP_LAST]
        if len(middle) > 1:
            dropped.update(middle); notes[at[KEEP_FIRST - 1]] = len(middle)
    kept = []
    for i, line in enumerate(lines):
        if i in dropped: continue
        kept.append(line)
        if i in notes: kept.append(f"[{notes[i]} more lines like the one above, different only in times, ids or counters, were left out]")
    return "\n".join(kept)


def compact_evidence(evidence: dict) -> dict:
    """Evidence without repeated log lines. Empty fields stay: "no events" is information too."""
    result = dict(evidence)
    if isinstance(result.get("logs"), dict):
        result["logs"] = {name: compact_log(text) if isinstance(text, str) else text for name, text in result["logs"].items()}
    return result


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
