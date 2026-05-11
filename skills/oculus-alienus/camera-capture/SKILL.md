---
name: camera-capture
description: Capture a frame from the operator's camera and return a structured JSON observation via Qwen2.5-VL (local Ollama). Used by probe Δ-7 to perceive the environment.
version: 0.1.0
author: Oculus Alienus
license: MIT
platforms: [macos]
metadata:
  hermes:
    tags: [vision, camera, ollama, oculus-alienus]
    related_skills: [ethnography-writer, narrator]
prerequisites:
  commands: [python3]
  services: [ollama]
  models: [qwen25vl-lean]
---

# camera-capture

Capture a single frame from the default camera, send it to the local `qwen25vl-lean` model via Ollama, and receive a structured observation as JSON.

## Prerequisites

- macOS with camera permission granted to the terminal running Hermes Agent
- Ollama running at `http://localhost:11434`
- `qwen25vl-lean` model built (see `~/Documents/GitHub/oculus-alienus/Modelfile.qwen25vl-lean`)
- Project venv at `~/Documents/GitHub/oculus-alienus/.venv` with `opencv-python` and `requests`

## When to Use

- The probe (persona Δ-7) needs to describe what it sees right now
- A scheduled observation tick in the TUI loop
- The operator asks the probe "what do you see?" or equivalent in-character question

## When NOT to Use

- When describing a previously captured frame → read `~/Documents/GitHub/oculus-alienus/captures/*.jpg` directly
- When the operator's question is about speech or sound → use the `ambient-audio` skill instead
- When the operator breaks character and asks an out-of-story question → respond as the agent, not via the probe

## How to Call

```bash
~/Documents/GitHub/oculus-alienus/.venv/bin/python \
  ~/Documents/GitHub/oculus-alienus/src/observe.py
```

Optional flags:

```
--save PATH       Write the captured JPEG to PATH (default: captures/<timestamp>.jpg)
--model NAME      Override the Ollama model (default: qwen25vl-lean)
--timeout SEC     HTTP timeout (default: 90)
--verbose         Print progress to stderr; JSON still goes to stdout
```

**Output contract:** the script prints a single JSON object to stdout. All progress/warnings go to stderr. Exit code 0 on success, non-zero on failure.

## Output Schema

```json
{
  "timestamp": "2026-04-18T01:46:11Z",
  "capture_path": "captures/2026-04-18T01-46-11.jpg",
  "subjects": [
    {"id": 1, "description": "large rectangular surface, upward-facing, cluttered"}
  ],
  "location_hypothesis": "enclosed chamber, artificial illumination",
  "novelty_score": 0.62,
  "latency_ms": 3814
}
```

## Rules

1. The probe never sees the raw JSON — a downstream narrator skill rewrites observations in the probe's voice.
2. If `subjects` is empty, do not invent. Report honestly (scene too dark, lens obstructed, etc.).
3. Novelty scores are a self-report from the VL model; treat as low-confidence.
4. Do not call this skill more than once every 5 seconds. Frame-flooding produces noise and drains memory.
