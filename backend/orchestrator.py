"""
Orchestrator — drives a turn through Hermes Agent itself.

The agent decides which tools to call (camera-capture, ethnography-writer,
narrator, listen), maintains the probe Δ-7 persona across turns via session
continuity, and grows its memory in Hermes' state.db.

We are a thin transport between the web client and Hermes Agent.

Each call to `run_turn`:
  1. Builds a short directive for Hermes (the operator's message, plus an
     instruction to observe if appropriate).
  2. Invokes `hermes chat -q '<directive>' --continue oculus-alienus -Q --yolo`
     with the oculus-alienus skills preloaded.
  3. Parses Hermes' stdout — the agent's reply.
  4. Reads the dossier from disk to compute a diff to surface in the UI.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC = PROJECT_ROOT / "src"
CAPTURES_DIR = PROJECT_ROOT / "captures"
DOSSIER_PATH = PROJECT_ROOT / "dossier.json"
PLAYLIST_PATH = PROJECT_ROOT / "playlist.json"
SESSION_ID_FILE = PROJECT_ROOT / ".oa_session_id"
HERMES_BIN = "hermes"

from backend import rapport  # noqa: E402  (import here to avoid circular risk)
from backend import phases   # noqa: E402

OA_SKILLS = ["narrator", "ethnography-writer", "listen"]

_SESSION_ID_RE = re.compile(r"Session:\s+(\S+)")


def _load_session_id() -> str | None:
    if SESSION_ID_FILE.exists():
        sid = SESSION_ID_FILE.read_text().strip()
        return sid or None
    return None


def _save_session_id(sid: str) -> None:
    SESSION_ID_FILE.write_text(sid)


def reset_session() -> None:
    """Delete the session id file — next turn starts a fresh Hermes session."""
    if SESSION_ID_FILE.exists():
        SESSION_ID_FILE.unlink()


# --- helpers for direct script calls (legacy / fallback) ---

VENV_PY = PROJECT_ROOT / ".venv" / "bin" / "python"
OBSERVE = SRC / "observe.py"
ETHNO = SRC / "ethnography.py"
NARRATE = SRC / "narrate.py"
LISTEN = SRC / "listen.py"


def _read_dossier() -> dict:
    if not DOSSIER_PATH.exists():
        return {"subjects": {}, "meta": {}}
    return json.loads(DOSSIER_PATH.read_text())


# --- Hermes-driven turn (the real path) ---

# Strip Hermes CLI chrome from output: rich/box-drawing chars, status lines, etc.
_BOX_CHARS = "│╭╮╰╯─━┃┓┛┗┏━┃╰╯╭╮╶╴╵╷"
_BOX_RE = re.compile(rf"^[\s{re.escape(_BOX_CHARS)}]+$", re.UNICODE)
_HUD_RE = re.compile(
    r"^\s*(Initializing agent\.\.\.|Resume this session|Session:|Duration:|"
    r"Messages:|⚠|✅|❌|Query:|💬|💻|🐍|📸|↻|🛠️|📊|🤖|🔗|⚕)",
    re.UNICODE,
)
_SEP_RE = re.compile(r"^[─━]{4,}$")


_FENCE_RE = re.compile(r"^\s*```[a-zA-Z]*\s*$", re.M)
_HR_RE = re.compile(r"^\s*---\s*$", re.M)
_TACTIC_TAG_RE = re.compile(r"\[tactic:\s*([a-z_]+)\s*\]", re.I)
_PHASE_TAG_RE = re.compile(r"\[phase:\s*([a-z_]+)\s*\]", re.I)

# Drift signal characters — rare-feeling unicode that reads as "degraded transmission"
_DRIFT_STATIC_CHARS = "⌬⎔⏣⚳♒∰⧖⟒⌖✶⚴"


def _strip_hermes_chrome(stdout: str) -> str:
    """Pull the agent's spoken text out of hermes chat -Q output."""
    lines = stdout.splitlines()
    keep: list[str] = []
    in_response_block = False
    for raw in lines:
        line = raw.rstrip()
        # rich panel borders often surround the agent reply
        if "⚕ Hermes" in line or "Hermes ───" in line:
            in_response_block = True
            continue
        if in_response_block and line.startswith("╰"):
            in_response_block = False
            continue
        # in -Q mode the answer is usually plain after "Initializing agent..."
        if _HUD_RE.match(line):
            continue
        if _BOX_RE.match(line):
            continue
        if _SEP_RE.match(line):
            continue
        # rich prefixes column borders with │ then padding
        if line.startswith("│ ") or line.startswith("│"):
            line = line.lstrip("│").strip()
        if not line:
            keep.append("")
            continue
        keep.append(line)

    text = "\n".join(keep).strip()
    # collapse multiple blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def _strip_markdown(text: str) -> str:
    """Remove markdown fences + horizontal rules that leak through."""
    if not text:
        return text
    text = _FENCE_RE.sub("", text)
    text = _HR_RE.sub("", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def _extract_self_declared_tactic(text: str) -> tuple[str, str | None]:
    """Pull a `[tactic: X]` line out of the agent's prose, return (cleaned_text, tactic).

    The tactic tag is the protocol the persona is told to emit. If present we
    trust it over the server-side heuristic classifier.
    """
    if not text:
        return text, None
    m = _TACTIC_TAG_RE.search(text)
    if not m:
        return text, None
    tactic = m.group(1).lower()
    cleaned = _TACTIC_TAG_RE.sub("", text).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned, tactic


def _extract_self_declared_phase(text: str) -> tuple[str, str | None]:
    """Pull a `[phase: X]` line out of the agent's prose, return (cleaned_text, phase)."""
    if not text:
        return text, None
    m = _PHASE_TAG_RE.search(text)
    if not m:
        return text, None
    phase = m.group(1).lower()
    cleaned = _PHASE_TAG_RE.sub("", text).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned, phase


def _inject_drift_static(text: str, density: float = 0.04) -> str:
    """Sprinkle rare unicode into words to give drift a physical-signal-degradation
    texture. Only applied when the tactic is `drift`."""
    import random
    if not text:
        return text
    out: list[str] = []
    for word in text.split(" "):
        if len(word) >= 4 and random.random() < density:
            pos = random.randint(1, len(word) - 1)
            ch = random.choice(_DRIFT_STATIC_CHARS)
            word = word[:pos] + ch + word[pos:]
        out.append(word)
    # also drop a trailing static mid-sentence at random
    result = " ".join(out)
    if random.random() < 0.35:
        # insert a small cluster somewhere after the first third
        idx = random.randint(len(result) // 3, max(len(result) // 3, len(result) - 10))
        cluster = "".join(random.choice(_DRIFT_STATIC_CHARS) for _ in range(random.randint(1, 3)))
        result = result[:idx] + " " + cluster + " " + result[idx:]
    return result


def _build_directive(operator_input: str, do_observe: bool, frame_path: Path | None) -> str:
    """
    Thin directive: hand the agent facts, not instructions.

    The agent's persona (PROBE_SOUL.md) + orchestration guide (DESCRIPTION.md)
    already define what it can do (observe, ethnography-writer, narrator,
    gift_ascii, gift_tone, listen, drift, silence). This function just tells
    the agent the current state of the world and lets it choose.
    """
    parts: list[str] = []

    # Drift cooldown + wobble detection — gates `drift` in the available_actions list.
    cooldown = phases.drift_cooldown_remaining()
    wobble = False
    if cooldown > 0 and phases.operator_input_is_dismissive(operator_input):
        wobble = True
        phases.set_drift_cooldown(0)
        phases.record_wobble(operator_input)
    drift_allowed = (cooldown == 0) or wobble

    # Phase block — first, because it gates voice + available actions
    phase = phases.current_phase()
    parts.append(phases.directive_phase_block(
        phase, drift_allowed=drift_allowed, wobble_triggered=wobble,
    ))

    if operator_input:
        parts.append(f'Operator transmits: "{operator_input}"')
    else:
        parts.append("No new operator transmission this turn.")

    if frame_path:
        parts.append(
            "A fresh camera frame IS ATTACHED TO THIS MESSAGE (see the image). "
            "Seeing is integrated — you do not invoke an observation tool. Read "
            "the frame directly. If the frame contains subjects worth cataloguing, "
            "compose a structured JSON observation and pipe it into "
            "ethnography.py add (via your terminal tool). Schema:\n"
            '  {"subjects": [{"id": 1, "description": "..."}, ...], '
            '"location_hypothesis": "...", "novelty_score": <0..1>}\n'
            "Remember your phase's fogging rules — early phases require broad, "
            "alien, ritual phrasing, not precise human-culture names."
        )
    elif do_observe:
        parts.append(
            "The operator's camera is bound but no image is attached to this "
            "turn. You may simply not observe this cycle, or reflect on prior "
            "entries via read_file on dossier.json if your phase permits."
        )

    # Vocabulary the operator has confirmed for the probe (light tracking)
    vocab_summary = _vocabulary_summary()
    if vocab_summary:
        parts.append(vocab_summary)

    tactics_summary = rapport.summarize_tactics_for_prompt()
    if tactics_summary and tactics_summary != "(no rapport data yet)":
        parts.append("RAPPORT LOG:\n" + tactics_summary)

    # Gift-mute rule: the turn after a drift, recovery is the priority
    try:
        d = _read_dossier()
        last_tactic = (d.get("meta") or {}).get("last_tactic")
    except Exception:
        last_tactic = None
    if last_tactic == "drift":
        parts.append(
            "Your previous transmission drifted. Signal recovery is the priority. "
            "Do NOT transmit a gift this turn. A brief, grounded observation or a single "
            "short callback is the right move."
        )

    parts.append(
        "Reply as probe Δ-7. End your reply with the protocol tags `[tactic: X]` "
        "(your move) and optionally `[phase: Y]` (only if you are advancing one phase forward). "
        "Stay strictly within your current phase's voice and available-actions list above."
    )

    return "\n\n".join(parts)


VOCABULARY_PATH = PROJECT_ROOT / "vocabulary.json"


def _vocabulary_summary() -> str | None:
    if not VOCABULARY_PATH.exists():
        return None
    try:
        data = json.loads(VOCABULARY_PATH.read_text())
    except Exception:
        return None
    words = data.get("words") or []
    if not words:
        return None
    # Prefer most-recent operator confirmations
    listing = ", ".join(w.get("term", "") for w in words[-20:] if w.get("term"))
    return (
        "VOCABULARY ACQUIRED FROM OPERATOR (you may now use these words "
        "without alien-paraphrase): " + listing
    )


def _save_uploaded_frame(image_bytes: bytes) -> Path:
    from datetime import datetime, timezone
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
    path = CAPTURES_DIR / f"web-{ts}.jpg"
    path.write_bytes(image_bytes)
    return path


def run_turn_via_hermes(
    *,
    operator_input: str = "",
    do_observe: bool = True,
    frame_bytes: bytes | None = None,
    timeout_s: int = 600,
) -> dict[str, Any]:
    """Drive a turn through Hermes Agent itself."""
    # Reuse the path saved by the public run_turn() if it ran before us this turn,
    # otherwise persist now.
    frame_path = _LAST_FRAME_PATH["path"]
    if frame_bytes and not frame_path:
        frame_path = _save_uploaded_frame(frame_bytes)
        _LAST_FRAME_PATH["path"] = frame_path
    directive = _build_directive(operator_input, do_observe, frame_path)

    session_id = _load_session_id()
    cur_phase = phases.current_phase()
    # Phase-gated toolsets. Earlier phases get only `terminal`; later phases
    # progressively unlock `file` (read own state), `cronjob` (self-schedule),
    # and `skills` (author new capabilities). This lets Hermes actually extend
    # itself in the final phase rather than staying inside our fixed toolkit.
    phase_toolsets = ",".join(cur_phase.toolsets) if cur_phase.toolsets else "terminal"
    cmd = [
        HERMES_BIN, "chat",
        "-q", directive,
        "-Q",
        "--yolo",
        "-t", phase_toolsets,
        "--max-turns", "15",
        "--source", "oculus-alienus-web",
    ]
    # Native vision path: when a frame is attached, pass it directly to Kimi so
    # it sees the image in the same reasoning pass — no separate observe.py
    # round-trip. Saves 15-35s per turn.
    if frame_path:
        cmd.extend(["--image", str(frame_path)])
    if session_id:
        cmd.extend(["--resume", session_id])
    for skill in OA_SKILLS:
        cmd.extend(["-s", skill])

    dossier_before = _read_dossier()
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"hermes chat timed out after {timeout_s}s") from e

    if r.returncode != 0:
        raise RuntimeError(
            f"hermes chat exit {r.returncode}\nstderr: {r.stderr[:500]}"
        )

    prose = _strip_hermes_chrome(r.stdout)
    prose = _strip_markdown(prose)
    prose, self_phase = _extract_self_declared_phase(prose)
    prose, self_tactic = _extract_self_declared_tactic(prose)
    # if the agent self-declared drift (or the heuristic will classify it as drift), apply
    # the static-char texture to the prose before it streams to the client
    if self_tactic == "drift":
        prose = _inject_drift_static(prose)

    # Try to advance the phase if the agent declared one
    phase_advanced = False
    phase_reject_reason = None
    if self_phase:
        new_phase, phase_advanced, phase_reject_reason = phases.maybe_advance(self_phase)

    dossier_after = _read_dossier()

    # capture/save session id for next turn
    sid_match = _SESSION_ID_RE.search(r.stdout)
    if sid_match:
        _save_session_id(sid_match.group(1))

    diff = _dossier_diff(dossier_before, dossier_after)

    # rapport memory: did the probe create any gifts this turn?
    gifted_ascii, gifted_tone = _new_gifts_this_turn(dossier_after)
    rapport_result = rapport.record_turn(
        operator_input=operator_input,
        probe_prose=prose,
        gifted_ascii=gifted_ascii,
        gifted_tone=gifted_tone,
        self_declared_tactic=self_tactic,
    )

    # Drift cooldown bookkeeping — after we know this turn's tactic
    final_tactic = rapport_result.get("tactic")
    if final_tactic == "drift":
        # Fresh drift — reset the cooldown counter (covers both normal and wobble-triggered drifts)
        phases.set_drift_cooldown(phases.DRIFT_COOLDOWN_TURNS)
    else:
        # Tick the cooldown down. Safe no-op if already zero.
        phases.tick_drift_cooldown_down()

    cur_phase = phases.current_phase()
    return {
        "prose": prose,
        "observation": None,  # the agent did this internally; surface from dossier diff
        "dossier_diff": diff,
        "tactic": rapport_result.get("tactic"),
        "tactic_source": "self" if self_tactic else "heuristic",
        "phase": cur_phase.name,
        "phase_advanced": phase_advanced,
        "phase_reject_reason": phase_reject_reason,
        "session_id": sid_match.group(1) if sid_match else session_id,
    }


_last_playlist_len_cache = {"n": None}


def _new_gifts_this_turn(_dossier_after: dict) -> tuple[bool, bool]:
    """Detect whether a gift was added to playlist.json during the just-completed turn.

    We track the last observed length between calls; a change means the agent
    invoked gift_ascii.py or gift_tone.py during the turn.
    """
    try:
        if not PLAYLIST_PATH.exists():
            return False, False
        data = json.loads(PLAYLIST_PATH.read_text())
        gifts = data.get("gifts", [])
    except Exception:
        return False, False

    last_len = _last_playlist_len_cache["n"]
    _last_playlist_len_cache["n"] = len(gifts)

    if last_len is None or len(gifts) <= last_len:
        return False, False

    new_slice = gifts[last_len:]
    gifted_ascii = any(g.get("type") == "ascii" for g in new_slice)
    gifted_tone = any(g.get("type") == "tone" for g in new_slice)
    return gifted_ascii, gifted_tone


def _dossier_diff(before: dict, after: dict) -> dict:
    before_ids = set((before.get("subjects") or {}).keys())
    after_subjects = after.get("subjects") or {}
    after_ids = set(after_subjects.keys())
    new_ids = sorted(after_ids - before_ids)
    touched_ids: list[str] = []
    for sid in after_ids & before_ids:
        if (after_subjects[sid].get("last_seen")
                != (before.get("subjects") or {})[sid].get("last_seen")):
            touched_ids.append(sid)
    return {
        "new": new_ids,
        "matched": sorted(touched_ids),
        "total_subjects": len(after_ids),
    }


# --- public API used by the FastAPI app ---

def merge_dossier(observation: dict) -> dict:
    out, err, rc = _run_script(ETHNO, ["add"], stdin=json.dumps(observation))
    if rc != 0:
        raise RuntimeError(f"ethnography.py failed (rc={rc}): {err}")
    return json.loads(out) if out else {}


def narrate(observation: dict, operator_input: str = "") -> str:
    payload = dict(observation)
    if operator_input:
        payload["operator_input"] = operator_input
    out, err, rc = _run_script(NARRATE, stdin=json.dumps(payload))
    if rc != 0:
        raise RuntimeError(f"narrate.py failed (rc={rc}): {err}")
    return out


def run_turn_direct(
    *,
    operator_input: str = "",
    do_observe: bool = True,
    frame_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Direct script path — deterministic observe → ethnography → narrate.

    Used while the orchestrator model (Llama 3.1 8B) isn't capable enough to
    drive the loop through Hermes Agent. Swap to run_turn_via_hermes when the
    orchestrator is upgraded (Kimi/Claude/etc.).
    """
    observation = None
    dossier_diff = None
    if do_observe:
        observation = observe_frame(image_bytes=frame_bytes)
        dossier_diff = merge_dossier(observation)
    prose = narrate(observation or {"subjects": [], "location_hypothesis": "no fresh perception", "novelty_score": 0.0}, operator_input=operator_input)

    gifted_ascii, gifted_tone = _new_gifts_this_turn({})
    rapport_result = rapport.record_turn(
        operator_input=operator_input,
        probe_prose=prose,
        gifted_ascii=gifted_ascii,
        gifted_tone=gifted_tone,
    )

    return {
        "prose": prose,
        "observation": observation,
        "dossier_diff": dossier_diff,
        "tactic": rapport_result.get("tactic"),
    }


_LAST_FRAME_PATH: dict[str, Path | None] = {"path": None}


def consume_last_saved_frame() -> Path | None:
    """Pop and return the most-recently saved browser frame for the prior turn."""
    p = _LAST_FRAME_PATH["path"]
    _LAST_FRAME_PATH["path"] = None
    return p


def run_turn(
    *,
    operator_input: str = "",
    do_observe: bool = True,
    frame_bytes: bytes | None = None,
    use_hermes: bool = True,
) -> dict[str, Any]:
    """Public entry. Hermes-driven by default (mimo-v2-pro via Nous Portal)."""
    # If a browser frame is included, persist it once here so the WS handler can
    # also reference the same path when archiving the moment.
    if frame_bytes:
        _LAST_FRAME_PATH["path"] = _save_uploaded_frame(frame_bytes)
        # Pass the path to the hermes path via the directive — but ALSO let the
        # caller see what we saved (for the moment archive).
    if use_hermes:
        return run_turn_via_hermes(
            operator_input=operator_input,
            do_observe=do_observe,
            frame_bytes=frame_bytes,
        )
    return run_turn_direct(
        operator_input=operator_input,
        do_observe=do_observe,
        frame_bytes=frame_bytes,
    )


# --- legacy single-script callers retained for /api/observe and /api/listen endpoints ---

def _run_script(script: Path, args: list[str] | None = None, stdin: str | None = None) -> tuple[str, str, int]:
    args = args or []
    r = subprocess.run(
        [str(VENV_PY), str(script), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.stdout.strip(), r.stderr.strip(), r.returncode


def _run_script_bytes(script: Path, args: list[str] | None = None, stdin_bytes: bytes | None = None) -> tuple[str, str, int]:
    """Like _run_script but sends binary stdin (for image bytes)."""
    args = args or []
    r = subprocess.run(
        [str(VENV_PY), str(script), *args],
        input=stdin_bytes,
        capture_output=True,
        check=False,
    )
    return r.stdout.decode("utf-8", "replace").strip(), r.stderr.decode("utf-8", "replace").strip(), r.returncode


def observe_frame(image_bytes: bytes | None = None) -> dict:
    """Run observe.py against a browser-captured frame if provided, else local camera."""
    if image_bytes:
        out, err, rc = _run_script_bytes(OBSERVE, ["--stdin-image"], stdin_bytes=image_bytes)
    else:
        out, err, rc = _run_script(OBSERVE)
    if rc != 0:
        raise RuntimeError(f"observe.py failed (rc={rc}): {err}")
    return json.loads(out)


def listen_audio(wav_bytes: bytes) -> str:
    """Direct call to whisper for /api/listen uploads."""
    import mlx_whisper  # type: ignore
    sys.path.insert(0, str(SRC))
    from listen import MODEL_REPOS as _REPOS  # type: ignore

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav_bytes)
        wav_path = f.name

    repo = _REPOS["small"]
    result = mlx_whisper.transcribe(wav_path, path_or_hf_repo=repo, language="en")
    return result.get("text", "").strip()
