# OCULUS ALIENUS

> *"Subject-7 returns to the chamber every dawn. Is the rite voluntary?"*

An interactive narrative experience built on [Hermes Agent](https://github.com/NousResearch/hermes-agent) where an alien probe — your laptop's camera and microphone — interprets the operator's environment as if seeing Earth for the first time. Built for the Nous Research × Kimi/Moonshot Creative Hackathon (April 2026).

## What it is

You boot a CRT terminal and become **the operator**, receiving telemetry from a probe that has woken up somewhere it doesn't recognize. The probe doesn't know it's on Earth. It logs your kitchen as a *"ritual chamber, six-burner combustion altar."* Your coffee mug is a *"ceremonial vessel."* Over time it builds a persistent ethnography of your life — names recurring subjects, forms hypotheses, revises them, and occasionally has an existential moment when it realizes the deity Subject-12 is, in fact, a houseplant.

## Stack

| Layer | Tool |
|---|---|
| Agent harness | Hermes Agent |
| Vision | Qwen2.5-VL 7B (Ollama, local) |
| Tool-calling | Qwen2.5-Coder 32B (Ollama, local) |
| Narrator prose | Kimi K2.6 (Moonshot API) |
| Speech in | whisper.cpp (Metal) |
| Ambient audio | Qwen2-Audio |
| Backend | FastAPI (`backend/server.py`) on `:8000` |
| Frontend | Web app — HTML/CSS/JS with CRT shaders (`web/`), browser handles camera + mic capture |

## Running

```bash
# backend
uvicorn backend.server:app --reload --port 8000

# frontend — serve web/ statically (any HTTP server)
python -m http.server --directory web 5173
```

Open `http://localhost:5173` and grant camera + mic access.

## Status

Web app replaced the original Textual TUI after Day 1. See `PROBE_SOUL.md` for the persona spec.
