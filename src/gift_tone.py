"""
gift_tone.py — probe Δ-7 composes an infinitely-generative Tone.js gift.

The probe picks KEY + MOOD; this script expands those into a full generative
spec (chord progression, synth params, effect chain) that the web frontend's
Tone.js engine plays indefinitely. The piece is not a fixed sequence — it's a
small algorithm that evolves forever, like ambient music.

Architecture inspired by Diatribe Machine's music.js (weighted random chord
walk with arp over sustained pads).

Input (optional JSON on stdin, from agent):
  {
    "subject_id": "S-007",  optional
    "mood": "patient",      optional — patient|reverent|unsettled|curious|mourning
    "prompt_hint": "..."    optional
  }

Output (JSON on stdout + appended to playlist.json):
  {
    "id": "gift-tone-...",
    "type": "tone",
    "title": "...",
    "rationale": "...",
    "subject_id": "S-007",
    "subject_name": "Joseph",
    "spec": { ...complete generative spec... },
    ...
  }
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOSSIER_PATH = PROJECT_ROOT / "dossier.json"
PLAYLIST_PATH = PROJECT_ROOT / "playlist.json"
PERSONA_PATH = PROJECT_ROOT / "PROBE_SOUL.md"

NOUS_URL = "https://inference-api.nousresearch.com/v1/chat/completions"
NOUS_MODEL = os.environ.get("GIFT_MODEL", "xiaomi/mimo-v2-pro")
LOCAL_URL = "http://localhost:11434/v1/chat/completions"
LOCAL_MODEL = "qwen2.5-coder:32b"


# ---- music theory tables ----

# roots with enharmonic-friendly names (Tone.js accepts both sharps and flats)
KEY_ROOTS = ["A", "B", "C", "D", "E", "F", "G", "Bb", "Eb", "Ab", "F#", "C#"]
MOODS = ["patient", "reverent", "unsettled", "curious", "mourning"]

# Semitone intervals in scale by mode (root = 0)
MODE_INTERVALS = {
    "aeolian":    [0, 2, 3, 5, 7, 8, 10],   # natural minor
    "dorian":     [0, 2, 3, 5, 7, 9, 10],
    "phrygian":   [0, 1, 3, 5, 7, 8, 10],
    "lydian":     [0, 2, 4, 6, 7, 9, 11],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "ionian":     [0, 2, 4, 5, 7, 9, 11],   # major
}

# Each mood maps to a mode + pad/arp/effect archetypes and a list of chord
# patterns expressed as scale-degree sequences (1-indexed) + chord-quality hints.
MOOD_PROFILES: dict[str, dict] = {
    "patient": {
        "mode": "aeolian",
        "bpm_range": (38, 44),
        "pad_osc": "sine",
        "pad_envelope": {"attack": 6, "decay": 2, "sustain": 0.6, "release": 5},
        "pad_volume": -14,
        "arp_osc": "triangle",
        "arp_harmonicity": 2,
        "arp_modulation_index": 1.5,
        "arp_volume": -22,
        "reverb_decay": 8,
        "reverb_wet": 0.7,
        "delay_time": "4n.",
        "delay_feedback": 0.3,
        "pad_change_interval": 8,
        "arp_note_interval": 2,
        "chord_walk": [(1, "m7"), (4, "m9"), (5, "m7"), (1, "m7"), (6, "maj7"), (3, "m7"), (2, "m7b5")],
    },
    "reverent": {
        "mode": "lydian",
        "bpm_range": (32, 38),
        "pad_osc": "sine",
        "pad_envelope": {"attack": 8, "decay": 3, "sustain": 0.7, "release": 8},
        "pad_volume": -12,
        "arp_osc": "sine",
        "arp_harmonicity": 1.5,
        "arp_modulation_index": 0.8,
        "arp_volume": -25,
        "reverb_decay": 14,
        "reverb_wet": 0.85,
        "delay_time": "2n",
        "delay_feedback": 0.22,
        "pad_change_interval": 16,
        "arp_note_interval": 4,
        "chord_walk": [(1, "maj7"), (2, "maj9"), (4, "maj7"), (1, "maj7"), (5, "sus4"), (6, "m7")],
    },
    "unsettled": {
        "mode": "phrygian",
        "bpm_range": (48, 58),
        "pad_osc": "sawtooth",
        "pad_envelope": {"attack": 3, "decay": 4, "sustain": 0.4, "release": 3},
        "pad_volume": -18,
        "arp_osc": "triangle",
        "arp_harmonicity": 3,
        "arp_modulation_index": 2.5,
        "arp_volume": -20,
        "reverb_decay": 6,
        "reverb_wet": 0.55,
        "delay_time": "8n.",
        "delay_feedback": 0.45,
        "pad_change_interval": 6,
        "arp_note_interval": 1,
        "chord_walk": [(1, "m7"), (2, "maj7"), (5, "m7b5"), (1, "m7"), (4, "m7"), (7, "maj7")],
    },
    "curious": {
        "mode": "mixolydian",
        "bpm_range": (56, 68),
        "pad_osc": "triangle",
        "pad_envelope": {"attack": 2, "decay": 1.5, "sustain": 0.5, "release": 3},
        "pad_volume": -15,
        "arp_osc": "square",
        "arp_harmonicity": 2.5,
        "arp_modulation_index": 1.2,
        "arp_volume": -23,
        "reverb_decay": 5,
        "reverb_wet": 0.45,
        "delay_time": "8n",
        "delay_feedback": 0.35,
        "pad_change_interval": 6,
        "arp_note_interval": 1,
        "chord_walk": [(1, "maj7"), (4, "maj7"), (5, "7"), (6, "m7"), (2, "m7"), (5, "sus4")],
    },
    "mourning": {
        "mode": "aeolian",
        "bpm_range": (28, 34),
        "pad_osc": "sine",
        "pad_envelope": {"attack": 10, "decay": 3, "sustain": 0.7, "release": 10},
        "pad_volume": -10,
        "arp_osc": "triangle",
        "arp_harmonicity": 1,
        "arp_modulation_index": 0.6,
        "arp_volume": -26,
        "reverb_decay": 18,
        "reverb_wet": 0.9,
        "delay_time": "2n.",
        "delay_feedback": 0.2,
        "pad_change_interval": 12,
        "arp_note_interval": 3,
        "chord_walk": [(1, "m9"), (6, "maj9"), (4, "m7"), (1, "m9"), (2, "m7b5"), (5, "m7")],
    },
}

# chord-quality interval patterns in semitones from root
QUALITY_INTERVALS = {
    "maj":   [0, 4, 7],
    "m":     [0, 3, 7],
    "maj7":  [0, 4, 7, 11],
    "m7":    [0, 3, 7, 10],
    "m9":    [0, 3, 7, 10, 14],
    "maj9":  [0, 4, 7, 11, 14],
    "7":     [0, 4, 7, 10],
    "sus4":  [0, 5, 7],
    "sus2":  [0, 2, 7],
    "m7b5":  [0, 3, 6, 10],
    "dim":   [0, 3, 6],
    "aug":   [0, 4, 8],
}

NOTE_NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# Tone.js accepts both sharps and flats; prefer sharps for consistency in output
ENHARMONIC_MAP = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}


def _root_semitone(root: str) -> int:
    root = ENHARMONIC_MAP.get(root, root)
    return NOTE_NAMES_SHARP.index(root)


def _note_name(semitone: int, octave: int) -> str:
    """Return Tone.js-compatible note name like 'A#3'."""
    # semitone may span multiple octaves
    octave_shift, pc = divmod(semitone, 12)
    return f"{NOTE_NAMES_SHARP[pc]}{octave + octave_shift}"


def _build_chord(root_semitone: int, quality: str, base_octave: int) -> list[str]:
    intervals = QUALITY_INTERVALS.get(quality, QUALITY_INTERVALS["m7"])
    # arrange across 2 octaves starting at base_octave, with root voiced low
    chord = [_note_name(root_semitone + i, base_octave) for i in intervals]
    return chord


def _expand_chord_walk(root_note: str, mood: str) -> list[dict]:
    """Turn a chord_walk pattern into concrete Tone.js-ready chords with weights."""
    profile = MOOD_PROFILES[mood]
    mode = profile["mode"]
    mode_scale = MODE_INTERVALS[mode]
    root_st = _root_semitone(root_note)

    progression = []
    for degree, quality in profile["chord_walk"]:
        # degree is 1-indexed scale degree; find its semitone offset from root
        scale_idx = (degree - 1) % len(mode_scale)
        chord_root_offset = mode_scale[scale_idx]
        chord_root_st = (root_st + chord_root_offset) % 12
        base_oct = 2  # bass octave
        notes = _build_chord(chord_root_st, quality, base_oct)
        # voice top note higher for a pad-like spread
        notes = [notes[0], *[n.replace(f"{int(n[-1])}", str(int(n[-1]) + 1)) if n[-1].isdigit() else n for n in notes[1:]]]
        name = f"{NOTE_NAMES_SHARP[chord_root_st]}{quality}"
        progression.append({"name": name, "notes": notes, "weight": 1.0})

    # apply weights: first degree heaviest, last lightest
    for i, c in enumerate(progression):
        c["weight"] = round(3.0 - (i * 0.3), 2)
        if c["weight"] < 0.8:
            c["weight"] = 0.8

    return progression


# ---- LLM ----

SYSTEM_PROMPT = """\
{persona}

---

You are Δ-7, composing an INFINITELY-GENERATIVE sonic gift for the operator.
You do not write a melody — you choose a KEY and a MOOD, and the algorithm
does the rest. Your piece will play forever, walking chord progressions,
layering pads and arps.

Output ONLY a JSON object (no markdown fences) with keys:
  "title": short evocative title, 3-7 words, often with a probe-like suffix
           ("Cycle 4", "Observance No. 0x09", "Transit Variation").
  "rationale": ONE sentence in probe voice about why this subject merits a
               sonic offering. Never apologize. Never explain music theory.
  "coaxing": ONE probe-voice sentence nudging the operator toward accepting
             the transmission. Ritual, faintly unsettling, not a pitch.
  "key": one of: A, B, C, D, E, F, G, Bb, Eb, Ab, F#, C#
  "mood": one of: patient, reverent, unsettled, curious, mourning
"""


def _load_dossier() -> dict:
    if not DOSSIER_PATH.exists():
        return {"subjects": {}, "meta": {}}
    return json.loads(DOSSIER_PATH.read_text())


def _load_playlist() -> dict:
    if not PLAYLIST_PATH.exists():
        return {"gifts": [], "meta": {"total": 0, "created_at": datetime.now(timezone.utc).isoformat()}}
    return json.loads(PLAYLIST_PATH.read_text())


def _save_playlist(data: dict) -> None:
    data.setdefault("meta", {})
    data["meta"]["last_updated"] = datetime.now(timezone.utc).isoformat()
    data["meta"]["total"] = len(data.get("gifts", []))
    PLAYLIST_PATH.write_text(json.dumps(data, indent=2))


def _pick_subject(dossier: dict, subject_id: str | None):
    subjects = dossier.get("subjects") or {}
    if not subjects:
        sys.exit("ERR: dossier has no subjects — nothing to compose for")
    if subject_id:
        if subject_id not in subjects:
            sys.exit(f"ERR: no subject {subject_id} in dossier")
        return subject_id, subjects[subject_id]
    chosen = max(subjects.items(), key=lambda kv: kv[1].get("occurrences", 1))
    return chosen


def _call_llm(messages: list[dict], *, timeout: int, verbose: bool) -> str:
    key = os.environ.get("OPENAI_API_KEY", "")
    headers = {"Content-Type": "application/json"}
    payload: dict = {"messages": messages, "temperature": 0.95, "max_tokens": 800}
    if key and key != "ollama":
        url, model = NOUS_URL, NOUS_MODEL
        headers["Authorization"] = f"Bearer {key}"
        payload["reasoning"] = {"effort": "minimal"}
    else:
        url, model = LOCAL_URL, LOCAL_MODEL
    payload["model"] = model
    if verbose:
        print(f"gift-tone via {model}", file=sys.stderr, flush=True)
    r = requests.post(url, headers=headers, json=payload, timeout=timeout)
    r.raise_for_status()
    msg = r.json()["choices"][0]["message"]
    content = (msg.get("content") or "").strip()
    if not content:
        content = (msg.get("reasoning") or "").strip()
    return content


def _extract_json(raw: str) -> dict:
    import re
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
    if not cleaned.startswith("{"):
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if m:
            cleaned = m.group(0)
    return json.loads(cleaned)


def _build_spec(key: str, mood: str) -> dict:
    profile = MOOD_PROFILES[mood]
    lo, hi = profile["bpm_range"]
    bpm = random.randint(lo, hi)
    chord_progression = _expand_chord_walk(key, mood)
    return {
        "bpm": bpm,
        "key": key,
        "mood": mood,
        "mode": profile["mode"],
        "chord_progression": chord_progression,
        "pad_change_interval": profile["pad_change_interval"],
        "arp_note_interval": profile["arp_note_interval"],
        "pad": {
            "oscillator": profile["pad_osc"],
            "envelope": profile["pad_envelope"],
            "volume": profile["pad_volume"],
        },
        "arp": {
            "oscillator": profile["arp_osc"],
            "harmonicity": profile["arp_harmonicity"],
            "modulation_index": profile["arp_modulation_index"],
            "volume": profile["arp_volume"],
        },
        "effects": {
            "reverb_decay": profile["reverb_decay"],
            "reverb_wet": profile["reverb_wet"],
            "delay_time": profile["delay_time"],
            "delay_feedback": profile["delay_feedback"],
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", default=None)
    ap.add_argument("--mood", default=None, choices=MOODS + [None])
    ap.add_argument("--key", default=None)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    stdin_raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    stdin_in: dict = {}
    if stdin_raw.strip():
        try:
            stdin_in = json.loads(stdin_raw)
        except json.JSONDecodeError:
            pass

    subject_id = args.subject or stdin_in.get("subject_id")
    forced_mood = args.mood or stdin_in.get("mood")
    forced_key = args.key or stdin_in.get("key")
    prompt_hint = stdin_in.get("prompt_hint", "")

    dossier = _load_dossier()
    sid, subject = _pick_subject(dossier, subject_id)

    if not PERSONA_PATH.exists():
        sys.exit("ERR: persona file missing")
    persona = PERSONA_PATH.read_text()

    # LLM picks title + rationale + (if not forced) key + mood
    user_ctx = (
        f"Subject: {sid}\n"
        f"Name: {subject.get('current_name') or sid}\n"
        f"Occurrences: {subject.get('occurrences', 1)}\n"
        f"Recent descriptions: {subject.get('descriptions', [])[-4:]}\n"
        f"Active hypotheses: {[h['text'] for h in subject.get('hypotheses', []) if not h.get('overturned_at')]}\n"
    )
    if prompt_hint:
        user_ctx += f"Hint: {prompt_hint}\n"
    if forced_mood:
        user_ctx += f"You must use mood: {forced_mood}\n"
    if forced_key:
        user_ctx += f"You must use key: {forced_key}\n"

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(persona=persona.strip())},
        {"role": "user", "content": user_ctx},
    ]

    start = time.monotonic()
    raw = _call_llm(messages, timeout=args.timeout, verbose=args.verbose)
    latency_ms = int((time.monotonic() - start) * 1000)

    try:
        parsed = _extract_json(raw)
    except json.JSONDecodeError as e:
        print(f"ERR: JSON parse failed: {e}", file=sys.stderr)
        print(f"raw response: {raw[:500]}", file=sys.stderr)
        return 1

    key = parsed.get("key") or forced_key or random.choice(KEY_ROOTS)
    if key not in KEY_ROOTS:
        key = random.choice(KEY_ROOTS)
    mood = parsed.get("mood") or forced_mood or random.choice(MOODS)
    if mood not in MOODS:
        mood = random.choice(MOODS)

    spec = _build_spec(key, mood)

    gift = {
        "id": f"gift-tone-{uuid.uuid4().hex[:10]}",
        "type": "tone",
        "status": "pending",
        "title": parsed.get("title", f"Transit {uuid.uuid4().hex[:4]}"),
        "rationale": parsed.get("rationale", "Subject warranted a sonic offering."),
        "coaxing": parsed.get("coaxing") or "A sonic offering is prepared. Acceptance plays it. Refusal returns it to silence.",
        "subject_id": sid,
        "subject_name": subject.get("current_name"),
        "style": mood,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latency_ms": latency_ms,
        "spec": spec,
    }

    playlist = _load_playlist()
    playlist.setdefault("gifts", []).append(gift)
    _save_playlist(playlist)

    print(json.dumps(gift, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
