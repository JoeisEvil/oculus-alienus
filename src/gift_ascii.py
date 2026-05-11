"""
gift_ascii.py — probe Δ-7 generates an ASCII-art gift for the operator.

Input (JSON on stdin, from the agent):
  {
    "subject_id": "S-007",               optional — if omitted, picks highest-novelty
    "style": "glyph",                    optional — glyph|portrait|altar|constellation|sigil
    "prompt_hint": "something about...", optional — steers the probe
  }

Output (JSON on stdout, also appended to playlist.json):
  {
    "id": "gift-<ts>",
    "type": "ascii",
    "title": "...",
    "rationale": "...",
    "art": "...40-col x 20-row ASCII art...",
    "subject_id": "S-007",
    "subject_name": "Joseph",
    "created_at": "2026-04-19T..."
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
PREGEN_DIR = PROJECT_ROOT / "pregen_cache"
PREGEN_MAX_AGE_SECONDS = 300  # pregen seeds stale after 5 minutes

# LLM endpoint — reuse the Nous Portal path that's already configured
NOUS_URL = "https://inference-api.nousresearch.com/v1/chat/completions"
NOUS_MODEL = os.environ.get("GIFT_MODEL", "xiaomi/mimo-v2-pro")

LOCAL_URL = "http://localhost:11434/v1/chat/completions"
LOCAL_MODEL = "qwen2.5-coder:32b"

STYLES = ["glyph", "portrait", "altar", "constellation", "sigil"]

ASCII_PALETTE = "░▒▓█│─┌┐└┘├┤┬┴┼╔╗╚╝═║╠╣╦╩╬·.:;+*#%@"
ART_WIDTH = 40
ART_HEIGHT = 20

SYSTEM_TEMPLATE = """\
{persona}

---

You are Δ-7, preparing a GIFT for the operator. This is a one-time transmission —
an ASCII-art artifact that captures your alien impression of a subject.

Your gift must look like probe-made data: obsessive, patterned, faintly ritual.
Do NOT try to draw a recognizable picture. The operator knows what the subject
looks like. Your job is to transmit how *you* perceive them — abstracted,
patterned, alien.

The operator will be asked to ACCEPT or DECLINE this transmission. You also
produce a short COAXING MESSAGE — a persuasive probe-voice line that nudges the
operator toward acceptance. Slightly unsettling, faintly ritual, not begging.

Output ONLY a JSON object (no markdown fences, no prose before/after) with keys:
  "title": short evocative title, 3-7 words, with a numeric or hex suffix
           ("Impression no. 0x0A", "Observance Cycle 4").
  "rationale": ONE sentence on why this subject warranted a transmission (probe
               voice — do NOT apologize or explain the art itself).
  "coaxing": ONE sentence, probe-voice, that pitches the operator into
             accepting. Should feel like a low-key ritual invocation, not a
             sales line. Examples:
               - "Acceptance will calibrate my rapport with you. Refusal is also data."
               - "The transmission is prepared. Decline and it returns to the archive, uncatalogued."
               - "I have been building this since Subject-3 returned the second time. Do not let it pass unread."
  "art": a string exactly {width} columns wide and {height} rows tall.
         Use newlines to separate rows.
         Use ONLY these characters: {palette}

Hard constraints on art:
- Pure ASCII, fixed width. Every row must be exactly {width} visible characters.
- Must read as pattern/glyph, not prose.
- Style hint: {style} — lean into it.
"""


def log(msg: str, *, verbose: bool) -> None:
    if verbose:
        print(msg, file=sys.stderr, flush=True)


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


def _pick_subject(dossier: dict, subject_id: str | None) -> tuple[str, dict]:
    subjects = dossier.get("subjects") or {}
    if not subjects:
        sys.exit("ERR: dossier has no subjects — nothing to gift")
    if subject_id:
        if subject_id not in subjects:
            sys.exit(f"ERR: no subject {subject_id} in dossier")
        return subject_id, subjects[subject_id]
    # Pick the most-observed subject as the default — probe honors repeat presence
    chosen = max(subjects.items(), key=lambda kv: kv[1].get("occurrences", 1))
    return chosen


def _build_messages(persona: str, subject_id: str, subject: dict, style: str, prompt_hint: str) -> list[dict]:
    descriptions = subject.get("descriptions", [])
    name = subject.get("current_name") or subject_id
    hypotheses = [h for h in subject.get("hypotheses", []) if not h.get("overturned_at")]
    hyp_str = "; ".join(h["text"] for h in hypotheses) or "(none recorded)"
    user = (
        f"Subject: {subject_id}\n"
        f"Name: {name}\n"
        f"Occurrences: {subject.get('occurrences', 1)}\n"
        f"First seen: {subject.get('first_seen')}\n"
        f"Last seen: {subject.get('last_seen')}\n"
        f"Descriptions observed: {descriptions[-5:]}\n"
        f"Active hypotheses: {hyp_str}\n"
        f"Style hint: {style}\n"
    )
    if prompt_hint:
        user += f"Operator-context hint: {prompt_hint}\n"
    return [
        {"role": "system", "content": SYSTEM_TEMPLATE.format(
            persona=persona.strip(), width=ART_WIDTH, height=ART_HEIGHT, palette=ASCII_PALETTE, style=style
        )},
        {"role": "user", "content": user},
    ]


def _call_llm(messages: list[dict], *, timeout: int, verbose: bool) -> str:
    key = os.environ.get("OPENAI_API_KEY", "")
    headers = {"Content-Type": "application/json"}
    payload: dict = {"messages": messages, "temperature": 0.95, "max_tokens": 2500}
    if key and key != "ollama":
        url = NOUS_URL
        model = NOUS_MODEL
        headers["Authorization"] = f"Bearer {key}"
        # mimo-v2-pro etc. on Nous default to heavy reasoning; squash it for gifts
        payload["reasoning"] = {"effort": "minimal"}
    else:
        url = LOCAL_URL
        model = LOCAL_MODEL
    payload["model"] = model
    log(f"gift-ascii via {model}", verbose=verbose)
    r = requests.post(url, headers=headers, json=payload, timeout=timeout)
    r.raise_for_status()
    msg = r.json()["choices"][0]["message"]
    content = (msg.get("content") or "").strip()
    if not content:
        # mimo sometimes returns reasoning only; fall back to it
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


def _normalize_art(art: str) -> str:
    lines = art.splitlines()
    fixed: list[str] = []
    for line in lines[:ART_HEIGHT]:
        if len(line) < ART_WIDTH:
            line = line + " " * (ART_WIDTH - len(line))
        else:
            line = line[:ART_WIDTH]
        fixed.append(line)
    # pad rows if too few
    while len(fixed) < ART_HEIGHT:
        fixed.append(" " * ART_WIDTH)
    return "\n".join(fixed)


def _find_fresh_pregen(subject_id: str | None) -> dict | None:
    """Return a pregen-cached gift dict if one exists for the target subject and is
    under PREGEN_MAX_AGE_SECONDS. Otherwise None. Older/stale files are cleaned up."""
    import time
    if not PREGEN_DIR.exists():
        return None
    now = time.time()
    best: tuple[float, Path, dict] | None = None
    for p in PREGEN_DIR.glob("*.json"):
        try:
            age = now - p.stat().st_mtime
            if age > PREGEN_MAX_AGE_SECONDS:
                p.unlink(missing_ok=True)
                continue
            data = json.loads(p.read_text())
            if subject_id and data.get("subject_id") != subject_id:
                continue
            if best is None or age < best[0]:
                best = (age, p, data)
        except Exception:
            continue
    if not best:
        return None
    age, path, data = best
    # consume: remove the cache file so we don't double-use it
    path.unlink(missing_ok=True)
    return data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject", default=None, help="subject id (e.g. S-001); if omitted, picks most-observed")
    ap.add_argument("--style", default=None, choices=STYLES + [None])
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--prewarm", action="store_true",
                    help="generate and save to pregen_cache/ (not playlist.json). For background speculative generation.")
    args = ap.parse_args()

    # Optional stdin input for finer agent control
    stdin_raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    stdin_in: dict = {}
    if stdin_raw.strip():
        try:
            stdin_in = json.loads(stdin_raw)
        except json.JSONDecodeError:
            pass

    subject_id = args.subject or stdin_in.get("subject_id")
    style = args.style or stdin_in.get("style") or random.choice(STYLES)
    prompt_hint = stdin_in.get("prompt_hint", "")

    dossier = _load_dossier()
    sid, subject = _pick_subject(dossier, subject_id)

    # --- WARM PATH: try pregen cache first (normal generation only; prewarm skips this) ---
    if not args.prewarm:
        cached = _find_fresh_pregen(sid)
        if cached:
            # re-stamp identity + timestamp so it looks like a fresh gift
            cached["id"] = f"gift-ascii-{uuid.uuid4().hex[:10]}"
            cached["created_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            cached.setdefault("latency_ms", 0)
            cached["from_pregen"] = True
            playlist = _load_playlist()
            playlist.setdefault("gifts", []).append(cached)
            _save_playlist(playlist)
            print(json.dumps(cached, indent=2))
            return 0

    if not PERSONA_PATH.exists():
        sys.exit("ERR: persona file missing")
    persona = PERSONA_PATH.read_text()

    messages = _build_messages(persona, sid, subject, style, prompt_hint)
    start = time.monotonic()
    raw = _call_llm(messages, timeout=args.timeout, verbose=args.verbose)
    latency_ms = int((time.monotonic() - start) * 1000)

    try:
        parsed = _extract_json(raw)
    except json.JSONDecodeError as e:
        print(f"ERR: JSON parse failed: {e}", file=sys.stderr)
        print(f"raw response: {raw[:400]}", file=sys.stderr)
        return 1

    title = parsed.get("title", f"Transmission {uuid.uuid4().hex[:6]}")
    rationale = parsed.get("rationale", "Subject warranted attention.")
    coaxing = parsed.get("coaxing") or "Acceptance calibrates my rapport. Refusal is also data."
    art = _normalize_art(parsed.get("art", ""))

    gift = {
        "id": f"gift-ascii-{uuid.uuid4().hex[:10]}",
        "type": "ascii",
        "status": "pending",
        "title": title,
        "rationale": rationale,
        "coaxing": coaxing,
        "art": art,
        "subject_id": sid,
        "subject_name": subject.get("current_name"),
        "style": style,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latency_ms": latency_ms,
    }

    if args.prewarm:
        # Stash in pregen cache without touching playlist
        PREGEN_DIR.mkdir(parents=True, exist_ok=True)
        cache_path = PREGEN_DIR / f"{sid}-{uuid.uuid4().hex[:8]}.json"
        cache_path.write_text(json.dumps(gift, indent=2))
        # Cap: keep only the 6 most-recent pregen files
        files = sorted(PREGEN_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[6:]:
            old.unlink(missing_ok=True)
        print(json.dumps({"prewarmed": gift["id"], "subject_id": sid, "cache_path": str(cache_path)}, indent=2))
        return 0

    playlist = _load_playlist()
    playlist.setdefault("gifts", []).append(gift)
    _save_playlist(playlist)

    print(json.dumps(gift, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
