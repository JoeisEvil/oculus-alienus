"""
rapport.py — rapport-tactic memory layer.

Tracks which moves the probe makes and how the operator responds, so the agent
can prefer tactics that elicit engagement and abandon tactics that don't.

Writes into `dossier.json` under `meta.tactics`:

  meta.tactics = {
    "ask_question": {
      "count": 12,                       # times probe used this tactic
      "total_operator_reply_chars": 1024,
      "avg_operator_reply": 85.3,
      "last_used": "2026-04-19T..."
    },
    ...
  }
  meta.last_tactic = "ask_question"      # set by classify → used by next turn's operator-reply scoring
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOSSIER_PATH = PROJECT_ROOT / "dossier.json"

# ---- classification ----

# Ordered — first matching rule wins. Most specific first.
TACTIC_RULES: list[tuple[str, callable]] = [
    ("drift",              lambda p: _has_drift_markers(p)),
    ("correction",         lambda p: bool(re.search(r"\b(prior assessment|previous hypothesis|revis\w+|overturn\w+|supersed\w+)\b", p, re.I))),
    ("hypothesis_share",   lambda p: bool(re.search(r"\b(hypothesis|likely|suggest(s)?|possibly|inferen\w+)\b", p, re.I))),
    ("callback",           lambda p: bool(re.search(r"\b(has returned|pattern holds|seen before|recurr\w+|again,?)\b", p, re.I))),
    ("flattery",           lambda p: bool(re.search(r"\b(remarkable|notable|admir\w+|impressive|elegant|compliment)\b", p, re.I))),
    ("ask_question",       lambda p: "?" in p),
    ("silence",            lambda p: len(p.strip()) < 30),
    ("observation_only",   lambda p: True),  # fallback
]

DRIFT_PATTERNS = [
    re.compile(r"\.{3,}.*\.{3,}", re.S),
    re.compile(r"[a-z]-\s*$", re.M),
    re.compile(r"—\s*$", re.M),
    re.compile(r"\b\d{1,3}\.\d{2,}\s*[NSEW]?\b"),
]


def _has_drift_markers(prose: str) -> bool:
    """Classifier-side drift detection (server mirror of the client heuristic).
    We only count drift if the prose really looks fragmented — stricter than the UI."""
    hits = sum(1 for pat in DRIFT_PATTERNS if pat.search(prose))
    # extra: multiple suspicious ALL CAPS words
    caps = re.findall(r"\b[A-Z]{4,}\b", prose)
    suspicious = [w for w in caps if w not in {"SUBJECT", "PROBE", "OPERATOR", "DELTA", "CYCLE", "ERROR", "LOG", "JSON", "OBSERVATION", "TRANSMISSION"}]
    if len(suspicious) >= 1:
        hits += 1
    return hits >= 2


def classify(prose: str, *, gifted_ascii: bool = False, gifted_tone: bool = False) -> str:
    """Pick the single best tactic label for a probe transmission.

    Gift signals override text rules so we don't lose them to "ask_question" or similar.
    """
    if gifted_tone:
        return "gift_tone"
    if gifted_ascii:
        return "gift_ascii"
    for name, rule in TACTIC_RULES:
        if rule(prose or ""):
            return name
    return "observation_only"


# ---- dossier meta updates ----

def _load() -> dict:
    if not DOSSIER_PATH.exists():
        return {"subjects": {}, "meta": {}}
    return json.loads(DOSSIER_PATH.read_text())


def _save(d: dict) -> None:
    d.setdefault("meta", {})
    d["meta"]["last_updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    DOSSIER_PATH.write_text(json.dumps(d, indent=2))


def record_turn(
    *,
    operator_input: str,
    probe_prose: str,
    gifted_ascii: bool = False,
    gifted_tone: bool = False,
    self_declared_tactic: str | None = None,
) -> dict[str, Any]:
    """
    Called after a full turn completes.

    1. Credit the operator's reply-length to whichever tactic the probe used LAST turn
       (meta.last_tactic).
    2. Determine THIS turn's tactic: prefer self_declared_tactic (agent emitted
       `[tactic: X]`) over the heuristic classifier. Persist as meta.last_tactic.
    """
    d = _load()
    meta = d.setdefault("meta", {})
    tactics = meta.setdefault("tactics", {})
    last_tactic = meta.get("last_tactic")

    op_chars = len(operator_input or "")
    # only credit if the operator actually said something AND we have a prior tactic to credit
    if last_tactic and op_chars > 0:
        t = tactics.setdefault(last_tactic, {
            "count": 0,
            "total_operator_reply_chars": 0,
            "avg_operator_reply": 0.0,
            "last_used": None,
        })
        replies = t.get("reply_count", 0) + 1
        total = t.get("total_operator_reply_chars", 0) + op_chars
        t["reply_count"] = replies
        t["total_operator_reply_chars"] = total
        t["avg_operator_reply"] = round(total / replies, 1)

    # trust the agent's self-declared tactic over the heuristic classifier
    if self_declared_tactic:
        tactic = self_declared_tactic
    else:
        tactic = classify(probe_prose, gifted_ascii=gifted_ascii, gifted_tone=gifted_tone)

    t = tactics.setdefault(tactic, {
        "count": 0,
        "total_operator_reply_chars": 0,
        "avg_operator_reply": 0.0,
        "reply_count": 0,
        "last_used": None,
    })
    t["count"] = t.get("count", 0) + 1
    t["last_used"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta["last_tactic"] = tactic

    _save(d)
    return {
        "tactic": tactic,
        "source": "self" if self_declared_tactic else "heuristic",
        "credited_prior_to": last_tactic if op_chars > 0 else None,
    }


def compute_rapport_score() -> tuple[int, str]:
    """Aggregate tactic performance into a single 0-100 score + a plain-language hint.

    Heuristic:
      - Warmth per tactic = avg_operator_reply_chars, capped at 200 → normalized to 0..100.
      - Overall score = mean warmth across tactics that have at least 1 reply.
      - If meta.last_tactic is 'drift' or 'silence', apply a 10-point penalty.
      - No data yet → neutral 50.
    """
    d = _load()
    meta = d.get("meta", {}) or {}
    tactics = meta.get("tactics") or {}
    warmth_values = []
    for name, s in tactics.items():
        if (s.get("reply_count") or 0) == 0:
            continue
        avg = s.get("avg_operator_reply", 0) or 0
        warmth_values.append(min(100, avg / 2.0))
    if not warmth_values:
        score = 50
    else:
        score = int(round(sum(warmth_values) / len(warmth_values)))
    last = meta.get("last_tactic")
    if last in ("drift", "silence"):
        score = max(0, score - 10)
    score = max(0, min(100, score))

    if score >= 85:
        hint = "rapport engaged — operator is highly responsive; gifting and hypotheses welcome"
    elif score >= 65:
        hint = "rapport warm — operator replies generously; stronger moves (gifts, specific hypotheses) are viable"
    elif score >= 45:
        hint = "rapport neutral — no strong signal either way; lean on observation and questions"
    elif score >= 25:
        hint = "rapport tentative — operator is terse or intermittent; avoid over-asking"
    else:
        hint = "rapport cold — operator disengaged; consider drift, silence, or a single precise callback"
    return score, hint


def summarize_tactics_for_prompt() -> str:
    """Return a compact human-readable summary to inject into narrator/orchestrator prompts."""
    d = _load()
    tactics = d.get("meta", {}).get("tactics", {})
    score, hint = compute_rapport_score()
    lines = [f"score: {score}/100 — {hint}"]
    if not tactics:
        return "\n".join(lines + ["(no per-tactic data yet)"])
    sortable = [(name, s) for name, s in tactics.items() if s.get("count", 0) > 0]
    sortable.sort(key=lambda kv: -kv[1].get("count", 0))
    for name, s in sortable:
        count = s.get("count", 0)
        avg = s.get("avg_operator_reply", 0) or 0
        rc = s.get("reply_count", 0)
        lines.append(f"  {name}: used {count}x, {rc} operator replies, avg reply {avg:.0f} chars")
    return "\n".join(lines)
