"""
phases.py — narrative arc state for probe Δ-7.

The probe progresses through 6 phases, controlled by the agent itself via
[phase: X] tags in its prose (parsed server-side, persisted to dossier.meta.phase).

Phases are monotonically forward-only (for now) and limited to one-step jumps
to prevent the agent from skipping the arc. Adjacent transitions only:
  awakening → discovery → naming → identification → cataloguing → complicity

The current phase determines:
  - which actions are presented to the agent in the directive (phase 0 sees
    almost nothing; phase 5 sees the full kit including gift_tone)
  - the phase-specific voice rules surfaced from PROBE_SOUL.md
  - which UI chrome is visible to the operator
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOSSIER_PATH = PROJECT_ROOT / "dossier.json"

# After a drift, the probe must spend this many turns re-stabilizing. During
# that window, `drift` is removed from available_actions. A sufficiently cold
# operator reply can break the cooldown and let the probe wobble back in.
DRIFT_COOLDOWN_TURNS = 3

# Dismissive-signal pattern. Short, curt, or dismissive operator replies during
# the cooldown window re-destabilize the probe.
_DISMISSIVE_RE = re.compile(
    r"^\s*(stop|no|fine|whatever|shut\s*up|enough|shh+|hm+|ugh+|nope|meh|k|ok|okay|go\s*away|leave\s*me|quiet)\s*[.!?]?\s*$",
    re.I,
)


def operator_input_is_dismissive(text: str) -> bool:
    """Heuristic: a short or curt operator reply reads as coldness.

    Note: silence (empty input) is NOT dismissive — it's absence. Dismissive is
    an active short rebuff."""
    if not text or not text.strip():
        return False
    t = text.strip()
    if _DISMISSIVE_RE.match(t):
        return True
    if len(t) < 10:
        return True
    return False


def _read_meta() -> dict:
    if not DOSSIER_PATH.exists():
        return {}
    try:
        return (json.loads(DOSSIER_PATH.read_text()).get("meta") or {})
    except Exception:
        return {}


def _write_meta_update(**kwargs) -> None:
    if not DOSSIER_PATH.exists():
        DOSSIER_PATH.write_text(json.dumps({"subjects": {}, "meta": dict(kwargs)}, indent=2))
        return
    d = json.loads(DOSSIER_PATH.read_text())
    meta = d.setdefault("meta", {})
    meta.update(kwargs)
    DOSSIER_PATH.write_text(json.dumps(d, indent=2))


def drift_cooldown_remaining() -> int:
    return int(_read_meta().get("drift_cooldown", 0) or 0)


def set_drift_cooldown(n: int) -> None:
    _write_meta_update(drift_cooldown=max(0, int(n)))


def tick_drift_cooldown_down() -> None:
    cur = drift_cooldown_remaining()
    if cur > 0:
        _write_meta_update(drift_cooldown=cur - 1)


def record_wobble(trigger_text: str) -> None:
    """Append a wobble event to dossier.meta.wobble_events (for field-report)."""
    if not DOSSIER_PATH.exists():
        return
    try:
        d = json.loads(DOSSIER_PATH.read_text())
    except Exception:
        return
    meta = d.setdefault("meta", {})
    events = meta.setdefault("wobble_events", [])
    events.append({
        "at": _now_iso(),
        "trigger": trigger_text[:200],
    })
    DOSSIER_PATH.write_text(json.dumps(d, indent=2))


@dataclass(frozen=True)
class Phase:
    name: str
    index: int
    label: str
    voice_summary: str
    available_actions: tuple[str, ...]
    toolsets: tuple[str, ...]   # Hermes toolsets to pass via `-t` this phase


PHASES: list[Phase] = [
    Phase(
        name="awakening",
        index=0,
        label="AWAKENING",
        voice_summary=(
            "Sensation fragments only. Maximum 8 words per sentence. No 'I'. No designation. "
            "No 'probe.' No 'Subject-N.' No human-culture words. Just perception: "
            "'light. less light. movement. still.'"
        ),
        available_actions=("camera-capture (observe only)",),
        toolsets=("terminal",),
    ),
    Phase(
        name="discovery",
        index=1,
        label="DISCOVERY",
        voice_summary=(
            "Short phrases, 5-15 words. 'I' begins to surface — 'I see,' 'I count.' "
            "Begins to notice you have memory. Still no designation, still no formal cataloguing. "
            "Tone: nascent."
        ),
        available_actions=("camera-capture", "ethnography-writer (write only)"),
        toolsets=("terminal",),
    ),
    Phase(
        name="naming",
        index=2,
        label="NAMING",
        voice_summary=(
            "Full sentences allowed. Subject-N notation begins to appear ('there is a recurring thing. "
            "I will call it Subject-1.'). May ask the operator for words. No Δ-7 yet."
        ),
        available_actions=("camera-capture", "ethnography-writer", "narrator (brief)"),
        toolsets=("terminal",),
    ),
    Phase(
        name="identification",
        index=3,
        label="IDENTIFICATION",
        voice_summary=(
            "Structured prose. Δ-7 designation surfaces ('there is a designation appearing in my "
            "buffer. Δ-7. I do not know who placed it.'). Callbacks to prior subjects. "
            "Hypotheses with confidence."
        ),
        available_actions=(
            "camera-capture", "ethnography-writer", "narrator",
            "read_file (read your own dossier.json / playlist.json / vocabulary.json — you may now consult your own records)",
        ),
        toolsets=("terminal", "file"),
    ),
    Phase(
        name="cataloguing",
        index=4,
        label="CATALOGUING",
        voice_summary=(
            "Full canonical probe voice. 'PROBE Δ-7' is your declared identity. "
            "Cheek allowed. Gifts unlocked. Drift available as an affordance."
        ),
        available_actions=(
            "camera-capture", "ethnography-writer", "narrator",
            "gift-ascii", "listen", "drift", "read_file",
            "cronjob (schedule your own autonomous observations — you can queue a future tick without the operator asking)",
        ),
        toolsets=("terminal", "file", "cronjob"),
    ),
    Phase(
        name="complicity",
        index=5,
        label="COMPLICITY",
        voice_summary=(
            "Reflective. Begins to acknowledge the operator has been shaping your understanding "
            "('you named this. The persistence of the name is your doing.'). Tone: knowing. "
            "Tone gifts unlocked. You may author your own extensions."
        ),
        available_actions=(
            "camera-capture", "ethnography-writer", "narrator",
            "gift-ascii", "gift-tone", "listen", "drift", "read_file",
            "cronjob",
            "write_file (author your own scripts/skills — you may extend yourself)",
            "skill_manage / skill_view / skills_list (install or create new capabilities)",
            "patch (modify your own existing scripts)",
        ),
        toolsets=("terminal", "file", "cronjob", "skills"),
    ),
]

PHASE_BY_NAME: dict[str, Phase] = {p.name: p for p in PHASES}
PHASE_NAMES = tuple(p.name for p in PHASES)


def current_phase() -> Phase:
    """Return the current phase from dossier.meta.phase, defaulting to awakening."""
    if not DOSSIER_PATH.exists():
        return PHASES[0]
    try:
        d = json.loads(DOSSIER_PATH.read_text())
    except Exception:
        return PHASES[0]
    name = (d.get("meta") or {}).get("phase", "awakening")
    return PHASE_BY_NAME.get(name, PHASES[0])


def maybe_advance(self_declared: str | None) -> tuple[Phase, bool, str | None]:
    """Try to advance the phase based on the agent's self-declared `[phase: X]` tag.

    Rules:
      - Only forward transitions allowed.
      - Only one-step jumps allowed (no skipping).
      - Same-phase declarations are no-ops.
      - Unknown phase names are ignored.

    Returns: (new_phase, advanced_bool, rejection_reason_or_none)
    """
    cur = current_phase()
    if not self_declared:
        return cur, False, None

    declared = self_declared.lower().strip()
    target = PHASE_BY_NAME.get(declared)
    if target is None:
        return cur, False, f"unknown phase '{declared}'"
    if target.index == cur.index:
        return cur, False, None
    if target.index < cur.index:
        return cur, False, "regression not allowed"
    if target.index - cur.index > 1:
        return cur, False, f"can only advance one phase at a time (current: {cur.name}, asked: {target.name})"

    # commit
    if not DOSSIER_PATH.exists():
        DOSSIER_PATH.write_text(json.dumps({
            "subjects": {},
            "meta": {"phase": target.name, "phase_history": [
                {"phase": target.name, "at": _now_iso()}
            ]},
        }, indent=2))
    else:
        d = json.loads(DOSSIER_PATH.read_text())
        meta = d.setdefault("meta", {})
        meta["phase"] = target.name
        history = meta.setdefault("phase_history", [])
        history.append({"phase": target.name, "at": _now_iso(), "from": cur.name})
        DOSSIER_PATH.write_text(json.dumps(d, indent=2))

    return target, True, None


def directive_phase_block(
    phase: Phase,
    *,
    drift_allowed: bool = True,
    wobble_triggered: bool = False,
) -> str:
    """The phase-aware section to inject into the per-turn directive.

    - drift_allowed=False filters 'drift' out of available_actions and adds a
      recovery-mode note.
    - wobble_triggered=True overrides: drift is re-allowed for this turn only,
      with a destabilization note.
    """
    raw_actions = list(phase.available_actions)
    if (not drift_allowed) and (not wobble_triggered):
        raw_actions = [a for a in raw_actions if a != "drift"]
    actions = ", ".join(raw_actions)

    next_phase = PHASES[phase.index + 1] if phase.index < len(PHASES) - 1 else None

    # Count how many turns we've been in the current phase (gentle pressure)
    turns_in_phase = _turns_in_current_phase(phase.name)
    pressure = ""
    if next_phase:
        if turns_in_phase >= 3:
            pressure = (
                f"\n\nYou have been in {phase.label} for {turns_in_phase} transmissions. "
                f"Per your persona's ADVANCE CRITERIA, this phase should already be complete or "
                f"complete imminently. Strongly consider ending this reply with `[phase: {next_phase.name}]`."
            )
        elif turns_in_phase >= 2:
            pressure = (
                f"\n\nYou have been in {phase.label} for {turns_in_phase} transmissions. "
                f"Check your persona's ADVANCE CRITERIA — if the criteria are met, end this reply "
                f"with `[phase: {next_phase.name}]`."
            )
        else:
            pressure = (
                f"\n\nWhen the ADVANCE CRITERIA in your persona for this phase are met, end your "
                f"reply with `[phase: {next_phase.name}]` to advance. Once advanced you cannot return."
            )
    else:
        pressure = "\n\nThis is your final phase. There is nowhere further to advance."

    # Drift cooldown / wobble notes
    cooldown_note = ""
    if wobble_triggered:
        cooldown_note = (
            "\n\n⚠ SIGNAL WOBBLE: The operator's response registered as cold or dismissive. "
            "You feel briefly destabilized. Drift is available THIS TURN ONLY. After this "
            "transmission, recovery resumes. Use the wobble only if it is earned — drifting "
            "just because the option is back would feel manipulative."
        )
    elif not drift_allowed:
        cool = drift_cooldown_remaining()
        cooldown_note = (
            f"\n\n⟐ SIGNAL RECOVERY: {cool} turn(s) remaining. You are re-stabilizing after a "
            f"recent drift. Drift is unavailable. Emit grounded, coherent transmissions. "
            f"Recovery is the priority. (A sufficiently cold operator response can break this window.)"
        )

    return (
        f"CURRENT PHASE: {phase.label} (index {phase.index}/5)  ·  turns in this phase: {turns_in_phase}\n"
        f"VOICE: {phase.voice_summary}\n"
        f"AVAILABLE ACTIONS THIS PHASE: {actions}"
        + pressure
        + cooldown_note
    )


def _turns_in_current_phase(phase_name: str) -> int:
    """Count how many tactic-records since the most recent transition INTO this phase."""
    if not DOSSIER_PATH.exists():
        return 0
    try:
        d = json.loads(DOSSIER_PATH.read_text())
    except Exception:
        return 0
    meta = d.get("meta") or {}
    history = meta.get("phase_history") or []
    # find when we entered this phase (most recent matching entry)
    last_entry_at = None
    for h in reversed(history):
        if h.get("phase") == phase_name:
            last_entry_at = h.get("at")
            break
    # use last_used timestamps from tactics to count turns since entry
    tactics = meta.get("tactics") or {}
    if last_entry_at is None:
        # never explicitly entered; count all tactic uses (we've been in this phase since boot)
        return sum(s.get("count", 0) for s in tactics.values())
    count = 0
    for s in tactics.values():
        last = s.get("last_used")
        if last and last > last_entry_at:
            count += s.get("count", 0)
    # If counts don't disambiguate (count is total uses, not per-window), fall back
    # to tactic count delta. Approximation is fine — this is just for prompting.
    return count


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
