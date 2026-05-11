"""
narrate.py — take a structured observation JSON (from observe.py) and produce
a short probe-voice passage, using Kimi K2.6 if MOONSHOT_API_KEY is set,
otherwise local Qwen2.5-Coder 32B via Ollama.

Input (JSON on stdin or --observation-file):
  {
    "subjects": [...],
    "location_hypothesis": "...",
    "novelty_score": 0.xx,
    ...
  }

Output: plain-text probe voice prose on stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PERSONA = PROJECT_ROOT / "PROBE_SOUL.md"
DEFAULT_DOSSIER = PROJECT_ROOT / "dossier.json"

LOCAL_URL = "http://localhost:11434/v1/chat/completions"
LOCAL_MODEL = "qwen2.5-coder:32b"

KIMI_URL = "https://api.moonshot.ai/v1/chat/completions"
KIMI_MODEL_DEFAULT = "kimi-latest"

SYSTEM_TEMPLATE = """\
{persona}

---

## DOSSIER (your accumulated knowledge of known subjects)

{dossier_summary}

---

You will be given an OBSERVATION, a clinical JSON record of what was just seen.
Transform it into probe Δ-7's voice per the persona above.

Output rules:
- 2 to 5 sentences.
- Plain text only. No JSON, no markdown, no quotation marks around the output.
- If a subject in the observation resembles a named subject from the dossier, use the confirmed name.
- Otherwise reference subjects by their numeric ID ("Subject-1").
- If the observation includes a subject you have seen many times before (occurrences > 2), your tone may warm slightly — the pattern holds.
- If the operator addressed you, respond naturally in persona; otherwise simply narrate.
- One leading question max. Sometimes zero — let silence work.
- Never use human-culture terms unless the dossier has already accepted them.
- If subjects is empty, acknowledge the perception failure in-character.
"""


def log(msg: str, *, verbose: bool) -> None:
    if verbose:
        print(msg, file=sys.stderr, flush=True)


def load_observation(path: Path | None) -> dict:
    if path:
        return json.loads(path.read_text())
    raw = sys.stdin.read()
    if not raw.strip():
        sys.exit("ERR: no observation on stdin and no --observation-file provided")
    return json.loads(raw)


def summarize_dossier(path: Path) -> str:
    if not path.exists():
        return "(dossier is empty — this is your first observation)"
    d = json.loads(path.read_text())
    subjects = d.get("subjects", {})
    if not subjects:
        return "(dossier is empty — this is your first observation)"
    lines = []
    for sid, subj in subjects.items():
        name = subj.get("current_name") or "unnamed"
        occ = subj.get("occurrences", 1)
        desc = subj["descriptions"][-1] if subj.get("descriptions") else "-"
        hyps = subj.get("hypotheses", [])
        active_hyps = [h["text"] for h in hyps if not h.get("overturned_at")]
        hyp_str = f"  hypotheses: {'; '.join(active_hyps)}" if active_hyps else ""
        lines.append(f"- {sid} [{name}] seen x{occ} — {desc}{hyp_str}")

    # rapport tactics (if recorded)
    tactics = d.get("meta", {}).get("tactics", {})
    if tactics:
        lines.append("")
        lines.append("RAPPORT LOG (how the operator responded to your prior moves):")
        sortable = sorted(tactics.items(), key=lambda kv: -kv[1].get("count", 0))
        for name, s in sortable:
            if s.get("count", 0) == 0:
                continue
            c = s.get("count", 0)
            avg = s.get("avg_operator_reply", 0) or 0
            rc = s.get("reply_count", 0)
            lines.append(f"  {name}: used {c}x, {rc} replies, avg {avg:.0f} chars")
        lines.append("Prefer tactics with longer operator replies. Avoid repeating the same one twice.")
    return "\n".join(lines)


def build_messages(persona: str, observation: dict, dossier_summary: str) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM_TEMPLATE.format(
            persona=persona.strip(), dossier_summary=dossier_summary
        )},
        {
            "role": "user",
            "content": f"OBSERVATION:\n{json.dumps(observation, indent=2)}",
        },
    ]


def call_local(messages: list[dict], model: str, timeout: int, verbose: bool) -> str:
    log(f"calling local model {model}...", verbose=verbose)
    r = requests.post(
        LOCAL_URL,
        json={"model": model, "messages": messages, "temperature": 0.85, "max_tokens": 400},
        timeout=timeout,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


def call_kimi(messages: list[dict], model: str, timeout: int, verbose: bool) -> str:
    api_key = os.environ["MOONSHOT_API_KEY"]
    log(f"calling Kimi ({model})...", verbose=verbose)
    r = requests.post(
        KIMI_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": model, "messages": messages, "temperature": 0.85, "max_tokens": 400},
        timeout=timeout,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


def resolve_provider(flag: str | None) -> str:
    if flag in ("local", "kimi"):
        return flag
    return "kimi" if os.environ.get("MOONSHOT_API_KEY") else "local"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--observation-file", type=Path, default=None)
    ap.add_argument("--persona", type=Path, default=DEFAULT_PERSONA)
    ap.add_argument("--dossier", type=Path, default=DEFAULT_DOSSIER)
    ap.add_argument("--model", default=None)
    ap.add_argument("--provider", choices=["auto", "local", "kimi"], default="auto")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    provider = resolve_provider(None if args.provider == "auto" else args.provider)
    if provider == "kimi" and "MOONSHOT_API_KEY" not in os.environ:
        sys.exit("ERR: --provider kimi requires MOONSHOT_API_KEY env var")

    persona = args.persona.read_text()
    observation = load_observation(args.observation_file)
    dossier_summary = summarize_dossier(args.dossier)
    messages = build_messages(persona, observation, dossier_summary)

    start = time.monotonic()
    if provider == "kimi":
        model = args.model or os.environ.get("KIMI_MODEL", KIMI_MODEL_DEFAULT)
        prose = call_kimi(messages, model, args.timeout, args.verbose)
    else:
        model = args.model or LOCAL_MODEL
        prose = call_local(messages, model, args.timeout, args.verbose)
    latency_ms = int((time.monotonic() - start) * 1000)

    log(f"provider={provider} model={model} latency={latency_ms}ms", verbose=args.verbose)
    print(prose)
    return 0


if __name__ == "__main__":
    sys.exit(main())
