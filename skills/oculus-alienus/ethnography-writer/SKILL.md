---
name: ethnography-writer
description: Persistent dossier of everything the probe has observed. Merges new observations into existing subjects (description-similarity match), tracks naming, hypotheses, and revision history across sessions.
version: 0.1.0
author: Oculus Alienus
license: MIT
platforms: [macos, linux]
metadata:
  hermes:
    tags: [memory, state, oculus-alienus]
    related_skills: [camera-capture, narrator, hypothesis-revisor]
prerequisites:
  commands: [python3]
---

# ethnography-writer

The probe's long-term memory. A JSON dossier at `~/Documents/GitHub/oculus-alienus/dossier.json` keyed by stable subject IDs (`S-001`, `S-002`, ...), survives session resets, and is the single source of truth for "what the probe knows."

## When to Use

- **Every** time `camera-capture` returns an observation → pipe it into `ethnography.py add` before narrating
- When the operator confirms a name for a subject → `ethnography.py name`
- When the probe forms a new hypothesis → `ethnography.py hypothesis`
- When the operator contradicts a hypothesis → `ethnography.py overturn`
- Before narrating, to provide the narrator with current dossier state → `ethnography.py show`

## When NOT to Use

- For short-term conversation memory (Hermes Agent's built-in memory handles that)
- For storing secrets, credentials, or non-narrative data

## How to Call

All commands run the CLI at `~/Documents/GitHub/oculus-alienus/src/ethnography.py`. Use the project venv.

### Merge an observation

```bash
echo '<observation-json>' | \
  ~/Documents/GitHub/oculus-alienus/.venv/bin/python \
  ~/Documents/GitHub/oculus-alienus/src/ethnography.py add
```

Output (to stdout): JSON object with the list of matched/new subjects, e.g.
```json
{"matched": ["S-001"], "new": ["S-007"]}
```

### Show dossier

```bash
.../ethnography.py show                    # full dump
.../ethnography.py show --subject S-001    # single subject
.../ethnography.py show --compact          # one-line-per-subject summary
```

### Name a subject

```bash
.../ethnography.py name S-001 "Joseph"
```

Records the name + timestamp. Previous name (if any) goes to `name_history`.

### Record a hypothesis

```bash
.../ethnography.py hypothesis S-001 "possible local deity" --confidence low
```

### Overturn a hypothesis

```bash
.../ethnography.py overturn S-001 0   # index into current hypotheses
```

## Dossier schema

```json
{
  "subjects": {
    "S-001": {
      "id": "S-001",
      "first_seen": "2026-04-18T18:27:33Z",
      "last_seen": "2026-04-18T18:30:12Z",
      "occurrences": 3,
      "descriptions": ["man with tousled hair", "..."],
      "current_name": null,
      "name_history": [],
      "hypotheses": [
        {"text": "ambulatory", "confidence": "moderate",
         "set_at": "2026-04-18T18:27:33Z", "overturned_at": null}
      ]
    }
  },
  "meta": {
    "created_at": "...",
    "last_updated": "...",
    "total_observations": 42
  }
}
```

## Rules

1. Never hand-edit `dossier.json`. Always go through the CLI so timestamps stay consistent.
2. Subject IDs are permanent. Once assigned, they never change, even if the subject is renamed.
3. A description-similarity match above 0.55 merges into the existing subject. Below, creates a new one.
4. The narrator reads the dossier each cycle — keep it clean.
