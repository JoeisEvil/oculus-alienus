---
name: narrator
description: Transform structured observation JSON into probe Δ-7 voice prose. Uses Kimi K2.6 via Moonshot API when MOONSHOT_API_KEY is set, otherwise falls back to local Qwen2.5-Coder 32B via Ollama.
version: 0.1.0
author: Oculus Alienus
license: MIT
platforms: [macos, linux]
metadata:
  hermes:
    tags: [narrative, kimi, moonshot, oculus-alienus]
    related_skills: [camera-capture, ethnography-writer]
prerequisites:
  commands: [python3]
  files: [~/Documents/GitHub/oculus-alienus/PROBE_SOUL.md]
---

# narrator

Rewrites clinical observation JSON (from the `camera-capture` skill) as a short passage in probe Δ-7's voice, per `PROBE_SOUL.md`. This is the skill that does the actual *storytelling*.

## When to Use

- Immediately after `camera-capture` returns an observation
- When surfacing a memory entry to the operator in-story
- When the probe needs to respond to an operator question about a recent observation

## When NOT to Use

- For agent-internal reasoning (persona should only appear in operator-facing output)
- For error reporting (show real errors to the operator, not in-character excuses)
- When narrating audio events → use the `ambient-audio` narrator path (separate skill, D6)

## How to Call

Pipe observation JSON to stdin:

```bash
echo '<observation-json>' | \
  ~/Documents/GitHub/oculus-alienus/.venv/bin/python \
  ~/Documents/GitHub/oculus-alienus/src/narrate.py
```

Or pass a JSON file:

```bash
~/Documents/GitHub/oculus-alienus/.venv/bin/python \
  ~/Documents/GitHub/oculus-alienus/src/narrate.py \
  --observation-file captures/latest.json
```

### Optional flags

```
--persona PATH    Path to persona file (default: PROBE_SOUL.md in project root)
--model NAME      Override the model name
--provider NAME   Force 'local' or 'kimi' (default: auto based on MOONSHOT_API_KEY)
--verbose         Log to stderr
```

### Provider selection

- If `MOONSHOT_API_KEY` env var is set → uses Kimi at `https://api.moonshot.ai/v1` with model `kimi-latest` (override via `KIMI_MODEL`)
- Otherwise → uses local Ollama at `http://localhost:11434/v1` with `qwen2.5-coder:32b`

### Output

Plain-text probe voice passage on stdout. No JSON, no markdown — just the probe speaking.

## Rules

1. The narrator must stay in persona. Never breaks character.
2. Subjects from the observation JSON are referenced by their numeric ID ("Subject-1") unless the ethnography has a confirmed name.
3. One leading question per output, max. Sometimes zero.
4. Output 2-5 sentences. Longer drifts away from the CRT-terminal cadence.
5. If observation has no subjects (dark frame, obstructed), acknowledge honestly in probe voice — do not invent subjects.
