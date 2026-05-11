---
name: listen
description: Record the operator's voice from the default microphone and transcribe it via mlx-whisper (Apple Silicon native). Returns the transcript as plain text.
version: 0.1.0
author: Oculus Alienus
license: MIT
platforms: [macos]
metadata:
  hermes:
    tags: [audio, whisper, oculus-alienus]
    related_skills: [narrator, ethnography-writer]
prerequisites:
  commands: [python3]
  packages: [mlx-whisper, sounddevice]
  permissions: [microphone]
---

# listen

Captures ~N seconds of audio from the operator's default mic, runs mlx-whisper transcription on device, and prints the transcript on stdout. Use when the probe is expecting a verbal response from the operator.

## Prerequisites

- macOS with microphone permission granted to the terminal running Hermes Agent
- Project venv at `~/Documents/GitHub/oculus-alienus/.venv` with `mlx-whisper` and `sounddevice`
- First run will download the Whisper model weights (~150MB for `small`) from HuggingFace

## When to Use

- Immediately after the probe asks the operator a question
- When the operator initiates a verbal confirmation/denial of a hypothesis
- When the TUI receives a "listen" command or push-to-talk trigger

## When NOT to Use

- For ambient soundscape description → use the `ambient-audio` skill (D6)
- For non-speech sound events (kettle whistle, dog bark) → use `ambient-audio`
- When text input is easier/faster for the operator (e.g. long proper nouns)

## How to Call

```bash
~/Documents/GitHub/oculus-alienus/.venv/bin/python \
  ~/Documents/GitHub/oculus-alienus/src/listen.py
```

### Optional flags

```
--duration SEC      Fixed recording duration (default: 6)
--model NAME        Whisper model size (default: small; options: tiny, base, small, medium)
--save PATH         Save captured audio to WAV (default: audio_cache/<ts>.wav)
--language LANG     ISO language code (default: en)
--verbose           Log to stderr
```

### Output

Plain-text transcript on stdout. Leading/trailing whitespace trimmed. Empty string (exit 0) if no speech detected.

## Rules

1. Fixed 6-second window by default — good balance of clip length and UX.
2. Always save the WAV for debugging; the probe/narrator never reads audio files directly.
3. First invocation will be slow (~10-20s) due to model download + load. Subsequent calls are fast (~1-3s).
4. If transcript is empty or whisper returns gibberish, do not pass to narrator. Acknowledge perception failure.
