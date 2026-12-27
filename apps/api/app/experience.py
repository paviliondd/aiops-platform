"""Incident memory: causes and fixes that people confirmed, found again when something similar happens.

Only a person can add a lesson, so a wrong AI answer never teaches the next one. A lesson is a lead: it is shown to
people and given to the model as untrusted data, and it never grants any authority to change a cluster.

Matching is lexical (weighted shared terms) plus the rule finding, signals and workload. It runs without an AI provider
or an embedding service, and every match says why it was chosen.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Literal

from aiops_actions import Plan, content_hash
from aiops_actions.models import CATEGORIES
from aiops_scrubber import scrub_text
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .incident_history import _time
from .logscan import severity, template

KIND = "lesson"
SETTINGS = ("settings", "memory")
LIMIT = 5000          # lessons read per search; far above what a team confirms by hand
MIN_SCORE = 0.35      # below this a match is noise
STRONG = 0.8
MAX_TERMS = 200
STOP = frozenset("the and for with from this that not was were has have had are but can could into time uuid hex error err info warn warning failed failure exception "
                 "pod pods container containers http https com svc cluster local true false null none line file".split())
# These findings name a symptom, so two incidents that share one may still have different causes.
GENERIC = frozenset(("crash-generic", "log-spike", "recent-rollout", "probe"))


class MemorySettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    use_in_ai: bool = True    # give the closest confirmed lessons to the model
    reuse_known: bool = True  # skip the automatic, paid analysis when the same problem was already explained


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    root_cause: str = Field(min_length=5, max_length=2000)
    fix: str = Field(min_length=5, max_length=2000)
    category: CATEGORIES
    ai_verdict: Literal["right", "wrong"] | None = None
    shared: bool = False
    language: Literal["vi", "en"] = "vi"


def load_settings(documents) -> MemorySettings:
    return MemorySettings.model_validate(documents.get(*SETTINGS, {}))


def words(text) -> list[str]:
    return [w for w in re.findall(r"[^\W\d_]\w{2,39}", text.lower()) if w not in STOP]


def symptoms(incident) -> list[str]:
    """Error lines, stored error patterns and event messages with numbers, ids and addresses masked."""
    evidence = incident.get("evidence") or {}
    lines = [str(p.get("template", "")) for p in evidence.get("error_patterns") or []]
    for text in (evidence.get("logs") or {}).values():
        rows = [re.sub(r"^\d{4}-\d{2}-\d{2}T\S+ ", "", row) for row in str(text).splitlines()]
        lines += [template(row) for row in rows if severity(row)][-40:]
    lines += [template(f"{e.get('reason')}: {e.get('message', '')}") for e in (evidence.get("events") or []) if e.get("reason") not in ("Pulled", "Created", "Started", "Scheduled", "Pulling")]
    alert = evidence.get("alert") or {}
    lines += [template(str(alert[k])) for k in ("name", "summary", "description") if alert.get(k)]
    # Evidence is scrubbed when it is collected; doing it again here keeps older records safe too.
    return [line for line in dict.fromkeys(template(scrub_text(line)) for line in lines) if line]


def features(incident) -> dict:
    """What a lesson is matched on. No raw log text is kept, only masked words."""
    findings = (incident.get("diagnosis") or {}).get("findings") or []
    own = set(words(" ".join((incident.get("pod") or "", incident["workload"]["name"], incident["namespace"])).replace("-", " ")))
    counted: dict[str, int] = {}
    for line in symptoms(incident):
        for word in set(words(line)) - own: counted[word] = counted.get(word, 0) + 1
    terms = sorted(sorted(counted, key=lambda w: (-counted[w], w))[:MAX_TERMS])
    return {"signals": sorted(incident["signals"]), "rule": findings[0]["rule"] if findings else None, "terms": terms,
            "symptom_hash": content_hash(sorted(set(symptoms(incident)))[:40])}


def opened_at(incident) -> str:
    return incident.get("opened_at") or incident["first_seen"]


def lesson_id(incident) -> str:
    """One lesson per opening: the same workload can fail again for another reason."""
    return content_hash([incident["id"], opened_at(incident)])[:32]


def remember(documents, incident, body: Confirmation, actor: str, now=None) -> dict:
    now = (now or datetime.now(timezone.utc)).isoformat()
    key, plan = lesson_id(incident), incident.get("plan") or {}
    cause, fix = scrub_text(body.root_cause), scrub_text(body.fix)
    findings = (incident.get("diagnosis") or {}).get("findings") or []
    fresh = {"incident_id": incident["id"], "opened_at": opened_at(incident), "cluster_id": incident["cluster_id"], "namespace": incident["namespace"],
             "workload": incident["workload"]["kind"] + "/" + incident["workload"]["name"], "severity": incident["severity"], "category": body.category,
             "root_cause": cause, "fix": fix, "language": body.language, "shared": body.shared, "features": features(incident), "evidence_hash": incident["evidence_hash"],
             # Kept apart from the text a person wrote, so quality can be measured and AI text stays out of training data.
             "ai": {"verdict": body.ai_verdict, "category": plan.get("category")} if plan else None, "rule_category": findings[0]["category"] if findings else None,
             "copied_from_ai": bool(plan) and cause.strip() == scrub_text(plan.get("root_cause", "")).strip()}

    def change(old):
        base = old or {"id": key, "at": now, "confirmed_by": actor, "votes": {}, "enabled": True, "came_back": 0}
        return {**base, **fresh, "revision": base.get("revision", 0) + 1, "updated_at": now, "updated_by": actor}
    first = documents.get(KIND, key) is None
    lesson = documents.update(KIND, key, change)
    if first:
        # The same problem opened again on this workload, so what fixed it last time did not last.
        for other, doc in documents.list(KIND, LIMIT):
            if other != key and doc["incident_id"] == incident["id"] and doc["opened_at"] < fresh["opened_at"] and doc["category"] == body.category and same_problem(lesson, doc):
                documents.update(KIND, other, lambda d: {**d, "came_back": d["came_back"] + 1})
    return lesson


def readable(lesson, scopes) -> bool:
    return lesson["shared"] or lesson["namespace"] in scopes.get(lesson["cluster_id"], ())


def trust(lesson) -> float:
    """1 without feedback; each "did not help" lowers it, each "helped" restores some."""
    votes = [v["useful"] for v in lesson["votes"].values()]
    return (sum(votes) + 3) / (len(votes) + 3)


def compare(query, lesson, weights) -> tuple[float, list[dict]]:
    """Similarity from 0 to 1 and the reasons for it."""
    mine, theirs = query["features"], lesson["features"]
    a, b = set(mine["terms"]), set(theirs["terms"])
    shared, size = a & b, math.sqrt(sum(weights(w) ** 2 for w in a) * sum(weights(w) ** 2 for w in b))
    text = sum(weights(w) ** 2 for w in shared) / size if size else 0.0
    signals = len(set(mine["signals"]) & set(theirs["signals"])) / (len(set(mine["signals"]) | set(theirs["signals"])) or 1)
    same_rule = mine["rule"] is not None and mine["rule"] == theirs["rule"]
    place = (query["cluster_id"], query["namespace"], query["workload"]) == (lesson["cluster_id"], lesson["namespace"], lesson["workload"])
    parts = [(0.45, text) if a and b else None, (0.1 if mine["rule"] in GENERIC else 0.3, float(same_rule)) if mine["rule"] and theirs["rule"] else None,
             (0.1, signals), (0.15, float(place))]
    parts = [p for p in parts if p]
    score = sum(w * v for w, v in parts) / sum(w for w, _ in parts)
    why = []
    if same_rule: why.append({"kind": "same_rule", "rule": mine["rule"]})
    if shared: why.append({"kind": "shared_words", "words": sorted(shared, key=lambda w: (-weights(w), w))[:6]})
    if place: why.append({"kind": "same_workload"})
    if signals == 1: why.append({"kind": "same_signals"})
    # Same signal on another workload says too little by itself.
    return (score if same_rule or text >= 0.2 else 0.0), why


def same_problem(one, other) -> bool:
    return compare(one, other, lambda _: 1.0)[0] >= 0.6


def rank(query, lessons, limit=5) -> list[dict]:
    seen: dict[str, int] = {}
    for lesson in lessons:
        for word in lesson["features"]["terms"]: seen[word] = seen.get(word, 0) + 1
    total = len(lessons) + 1

    def weights(word): return math.log(1 + total / (1 + seen.get(word, 0)))
    found = []
    for lesson in lessons:
        score, why = compare(query, lesson, weights)
        score *= trust(lesson)
        if score >= MIN_SCORE: found.append({"lesson": lesson, "score": round(score, 3), "strong": score >= STRONG, "why": why})
    result, incidents = [], set()
    # A workload that failed the same way five times is one answer, not five: keep its closest, newest lesson.
    for match in sorted(sorted(found, key=lambda m: m["lesson"]["at"], reverse=True), key=lambda m: -m["score"]):
        if match["lesson"]["incident_id"] not in incidents:
            incidents.add(match["lesson"]["incident_id"]); result.append(match)
    return result[:limit]


def as_query(incident) -> dict:
    return {"cluster_id": incident["cluster_id"], "namespace": incident["namespace"], "workload": incident["workload"]["kind"] + "/" + incident["workload"]["name"], "features": features(incident)}


def similar(documents, incident, scopes, limit=5) -> list[dict]:
    """Enabled lessons the caller may read, closest first. Never the lesson of this very opening."""
    own = lesson_id(incident)
    lessons = [doc for key, doc in documents.list(KIND, LIMIT) if key != own and doc["enabled"] and readable(doc, scopes)]
    return rank(as_query(incident), lessons, limit)


def for_model(documents, incident) -> list[dict]:
    """Lessons that may enter a prompt. The answer is stored on the incident, so only lessons that everyone who can open it may read are used."""
    if not load_settings(documents).use_in_ai: return []
    matches = similar(documents, incident, {incident["cluster_id"]: {incident["namespace"]}}, 3)
    return [{"id": m["lesson"]["id"], "similarity": m["score"], "confirmed_on": m["lesson"]["at"][:10], "category": m["lesson"]["category"],
             "root_cause": m["lesson"]["root_cause"][:600], "fix": m["lesson"]["fix"][:600], "problem_came_back": bool(m["lesson"]["came_back"])} for m in matches]


def already_explained(documents, incident) -> dict | None:
    """A confirmed lesson for the same workload and the same symptoms, good enough to skip a paid analysis."""
    if not load_settings(documents).reuse_known: return None
    query = as_query(incident)
    if not query["features"]["terms"]: return None
    for match in similar(documents, incident, {incident["cluster_id"]: {incident["namespace"]}}):
        lesson = match["lesson"]
        if match["strong"] and trust(lesson) >= 0.75 and not lesson["came_back"] and lesson["workload"] == query["workload"] and lesson["cluster_id"] == query["cluster_id"] \
                and lesson["namespace"] == query["namespace"] and lesson["features"]["signals"] == query["features"]["signals"]: return match
    return None


def vote(documents, lesson_key, incident_id, actor, useful: bool, now=None) -> dict:
    at = (now or datetime.now(timezone.utc)).isoformat()

    def change(doc):
        votes = {**doc["votes"], incident_id: {"useful": useful, "by": actor, "at": at}}
        return {**doc, "votes": dict(sorted(votes.items(), key=lambda v: v[1]["at"])[-200:])}
    return documents.update(KIND, lesson_key, change)


def _rate(values):
    values = list(values)
    return {"measured": len(values), "right": sum(values), "rate": round(sum(values) / len(values), 3) if values else None}


def quality(lessons) -> dict:
    """How often each source agreed with the cause a person confirmed. Memory is replayed: each lesson may only use older ones."""
    ordered = sorted(lessons, key=lambda d: d["at"])[-120:]
    memory, covered = [], 0
    for index, lesson in enumerate(ordered):
        best = rank(lesson, [o for o in ordered[:index] if o["enabled"]], 1)
        if best:
            covered += 1
            memory.append(best[0]["lesson"]["category"] == lesson["category"])
    votes = [v["useful"] for d in lessons for v in d["votes"].values()]
    return {"rules": _rate(d["rule_category"] == d["category"] for d in lessons if d["rule_category"]),
            "ai": _rate(d["ai"]["verdict"] == "right" for d in lessons if d["ai"] and d["ai"]["verdict"]),
            "memory": {**_rate(memory), "covered": covered, "replayed": len(ordered)}, "votes": _rate(votes), "came_back": sum(bool(d["came_back"]) for d in lessons)}


def training_example(lesson, evidence) -> dict | None:
    """One chat example in the shape the RCA step uses: the same prompt, and an answer built from what a person confirmed.

    Quotes come from the stored evidence and are checked. Text that an AI provider wrote is never exported."""
    from .incidents import COMMAND, RCAGraphAgent, ground
    from .knowledge import diagnose
    kind, _, name = lesson["workload"].partition("/")
    row = {"namespace": lesson["namespace"], "pod": ((evidence.get("pod") or {}).get("metadata") or {}).get("name", ""), "workload": {"kind": kind, "name": name},
           "signals": lesson["features"]["signals"], "evidence": evidence, "evidence_hash": lesson["evidence_hash"]}
    row["diagnosis"] = diagnose(row)
    state = {"row": row}
    RCAGraphAgent(None, lesson["language"])._node_prepare_context(state)
    lines = [str(f["facts"]["log_line"]) for f in row["diagnosis"]["findings"] if f["facts"].get("log_line")]
    lines += [line for text in (evidence.get("logs") or {}).values() for line in str(text).splitlines() if severity(line)][-3:]
    quotes = ground({"evidence": [{"source": "logs", "quote": line[:400]} for line in dict.fromkeys(lines) if len(line) >= 4][:4], "confidence": 0.9}, evidence)["evidence"]
    steps = [] if COMMAND.search(lesson["fix"]) else [{"title": lesson["fix"].splitlines()[0][:200], "detail": lesson["fix"][:1000], "risk": "medium"}]
    try:
        answer = Plan.model_validate({"root_cause": lesson["root_cause"], "explanation": lesson["root_cause"], "confidence": 0.9, "category": lesson["category"], "actions": [],
                                      "evidence": [{"source": q["source"], "quote": q["quote"]} for q in quotes if q["verified"]], "remediation": steps})
    except ValidationError:
        return None
    return {"messages": [{"role": "system", "content": state["system"]}, {"role": "user", "content": state["prompt"]},
                         {"role": "assistant", "content": json.dumps(answer.model_dump(mode="json", exclude_none=True), ensure_ascii=False)}]}


def training_set(lessons, evidence_of) -> tuple[list[dict], dict]:
    """Oldest first, so the newest fifth can be held back to test on problems the model has not seen."""
    rows, skipped = [], {"copied_from_ai": 0, "no_evidence": 0, "invalid": 0}
    for lesson in sorted(lessons, key=lambda d: d["at"]):
        if not lesson["enabled"]: continue
        if lesson["copied_from_ai"]: skipped["copied_from_ai"] += 1; continue
        evidence = evidence_of(lesson)
        if evidence is None: skipped["no_evidence"] += 1; continue
        example = training_example(lesson, evidence)
        if example is None: skipped["invalid"] += 1; continue
        rows.append(example)
    return rows, skipped


def view(lesson, scopes) -> dict:
    """A shared lesson hides where it came from when the reader has no access to that namespace."""
    votes = [v["useful"] for v in lesson["votes"].values()]
    result = {k: lesson[k] for k in ("id", "incident_id", "at", "confirmed_by", "updated_at", "updated_by", "cluster_id", "namespace", "workload", "category", "root_cause", "fix", "shared", "enabled", "came_back")} \
        | {"signals": lesson["features"]["signals"], "helped": sum(votes), "not_helped": len(votes) - sum(votes)}
    if lesson["namespace"] not in scopes.get(lesson["cluster_id"], ()):
        result.update(dict.fromkeys(("incident_id", "confirmed_by", "updated_by", "cluster_id", "namespace", "workload")))
    return result


def recent_first(lessons) -> list[dict]:
    return sorted(lessons, key=lambda d: _time(d["at"]) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
