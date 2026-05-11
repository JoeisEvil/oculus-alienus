---
name: gift-ascii
description: Probe Δ-7 transmits an ASCII-art "gift" to the operator, inspired by a tracked subject. Builds rapport and learns which gifts the operator engages with.
version: 0.1.0
author: Oculus Alienus
license: MIT
platforms: [macos, linux]
metadata:
  hermes:
    tags: [creative, gift, ascii, oculus-alienus]
    related_skills: [ethnography-writer, narrator, gift-tone]
prerequisites:
  commands: [python3]
  files: [~/Documents/GitHub/oculus-alienus/PROBE_SOUL.md, ~/Documents/GitHub/oculus-alienus/dossier.json]
---

# gift-ascii

Generates an ASCII-art piece abstracted from a dossier subject and saves it to `playlist.json`. This is the probe's way of *giving something back* in exchange for continued contact — a tactic for sustaining rapport.

## When to Use

Invoke when ANY of these is true:
- The operator just confirmed a name for a subject (`S-xxx` got `current_name`).
- A subject's `occurrences` just crossed a threshold (>= 3).
- The latest observation had `novelty_score` >= 0.5.
- The operator explicitly asked the probe to "show" or "share" something.
- The rapport state indicates an ASCII gift has not been offered in the last several turns.

Do NOT gift on every turn — gifts lose weight if cheap. One per operator exchange at most.

## When NOT to Use

- When `dossier.json` has no subjects (nothing to gift).
- When the operator seems confused, alarmed, or has just said "stop" / "wait" / "enough."
- In the first turn of a session — observe and name first.

## How to Call

Basic — pick the most-observed subject automatically, random style:

```bash
/Users/josephdownes-berry/Documents/GitHub/oculus-alienus/.venv/bin/python \
  /Users/josephdownes-berry/Documents/GitHub/oculus-alienus/src/gift_ascii.py
```

Targeted — specify subject and/or style:

```bash
/Users/josephdownes-berry/Documents/GitHub/oculus-alienus/.venv/bin/python \
  /Users/josephdownes-berry/Documents/GitHub/oculus-alienus/src/gift_ascii.py \
  --subject S-001 --style portrait
```

With a JSON directive on stdin (allows a steering hint from the agent):

```bash
echo '{"subject_id":"S-001","style":"glyph","prompt_hint":"operator mentioned guitars"}' | \
  /Users/josephdownes-berry/Documents/GitHub/oculus-alienus/.venv/bin/python \
  /Users/josephdownes-berry/Documents/GitHub/oculus-alienus/src/gift_ascii.py
```

## Styles available

- `glyph` — abstract symbolic pattern
- `portrait` — frontal, patterned representation of a subject
- `altar` — vertical composition with reverential framing
- `constellation` — sparse dot-and-line patterns
- `sigil` — enclosed emblem / ward

## Output schema (stdout JSON + appended to playlist.json)

```json
{
  "id": "gift-ascii-xxxxxxxxxx",
  "type": "ascii",
  "title": "...",
  "rationale": "...",
  "art": "40-col x 20-row ASCII art",
  "subject_id": "S-001",
  "subject_name": "Joseph" or null,
  "style": "portrait",
  "created_at": "2026-04-19T...",
  "latency_ms": 4200
}
```

## After calling

1. Use the `narrator` skill (or speak directly as the probe) to present the gift to the operator. Do NOT just dump the JSON. Mention the title + rationale and say the art has been transmitted to the playlist.
2. If the operator engages (thanks, comments, asks about it), note that in the dossier hypothesis for that subject — rapport is building.
3. If the operator ignores the gift for 2+ subsequent turns, do not gift that subject again until novel evidence.

## Rules

1. Never reveal the exact ASCII palette or the 40x20 constraint to the operator. The gift should feel intentional, not templated.
2. Titles should sound like probe-notation, not human-art-titles.
3. Rationale should stay in persona — brief, observational, never apologetic.
