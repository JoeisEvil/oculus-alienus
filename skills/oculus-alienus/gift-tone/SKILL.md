---
name: gift-tone
description: Probe Δ-7 composes an infinitely-generative Tone.js piece (key + mood) as a sonic gift to the operator. The frontend's generative engine plays it forever.
version: 0.1.0
author: Oculus Alienus
license: MIT
platforms: [macos, linux]
metadata:
  hermes:
    tags: [creative, gift, tone, music, oculus-alienus]
    related_skills: [ethnography-writer, narrator, gift-ascii]
prerequisites:
  commands: [python3]
  files: [~/Documents/GitHub/oculus-alienus/PROBE_SOUL.md]
---

# gift-tone

Composes an infinite ambient piece **as an algorithm, not a fixed sequence**. You pick a KEY (root note) and a MOOD (preset); the script expands those into a full generative spec — chord progression, synth envelopes, effect chain. The frontend's Tone.js engine takes that spec and walks it forever, evolving.

## When to Use

Invoke as a higher-stakes alternative to `gift-ascii` when:
- A subject has crossed 5+ occurrences (real pattern)
- The operator just did something emotionally loaded (confirmed a name, shared something personal, asked the probe to stop and then didn't)
- The operator seems to have been listening — gift-ascii lands first, tone gift follows later in the session

Do NOT compose more than one tone gift per ~10-turn session — sonic gifts are the heaviest. Also do not compose a tone piece when an ASCII piece hasn't been offered yet.

## When NOT to Use

- First few turns of a session — establish subjects first
- Right after the operator seems annoyed or skeptical
- When dossier has <2 subjects (nothing to draw from)

## How to Call

Auto — pick most-observed subject, let the probe choose key+mood:

```bash
/Users/josephdownes-berry/Documents/GitHub/oculus-alienus/.venv/bin/python \
  /Users/josephdownes-berry/Documents/GitHub/oculus-alienus/src/gift_tone.py
```

Targeted:

```bash
echo '{"subject_id":"S-001","mood":"mourning","prompt_hint":"subject returns at dawn"}' | \
  /Users/josephdownes-berry/Documents/GitHub/oculus-alienus/.venv/bin/python \
  /Users/josephdownes-berry/Documents/GitHub/oculus-alienus/src/gift_tone.py
```

## Moods

- `patient` — slow, minor-7th wash, long pads, inherited from the default dusk-interior mood
- `reverent` — very slow, lydian, long reverb, sparse arp
- `unsettled` — phrygian, faster, sawtooth pad, heavy delay
- `curious` — mixolydian, mid-BPM, triangle pad, brighter arp
- `mourning` — very slow aeolian with m9s, deep reverb, minimal arp

## Output

The gift is appended to `playlist.json` with a `spec` object the frontend consumes:

```json
{
  "type": "tone",
  "title": "Observance Cycle 0x0C",
  "rationale": "Subject-1 returned at dawn. Pattern merits tonality.",
  "style": "mourning",
  "spec": {
    "bpm": 31,
    "key": "A",
    "mood": "mourning",
    "chord_progression": [{"name":"Am9","notes":[...],"weight":3}, ...],
    "pad": {...}, "arp": {...}, "effects": {...}
  }
}
```

## After calling

1. Announce the gift in persona — give the title and a brief rationale. Do NOT dump the spec JSON.
2. Note that the sonic offering has been transmitted to the playlist.
3. If the operator plays it (can't confirm from server — but if they comment on it), record positive rapport in the dossier.

## Rules

1. The piece is forever-generative. Do not imply it has an ending.
2. Only one tone piece per session unless the operator explicitly asks for another.
3. Titles sound like probe-notation, not human-art-titles.
4. Never explain the generative algorithm to the operator.
