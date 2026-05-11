"""
observe.py — capture one camera frame, send to local Qwen2.5-VL (Ollama),
emit a structured observation as JSON on stdout.

Progress and warnings go to stderr. JSON-only on stdout so the caller can pipe it.

Usage:
    python src/observe.py
    python src/observe.py --model qwen25vl-lean --save captures/foo.jpg
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import requests

OLLAMA_URL = "http://localhost:11434/v1/chat/completions"
DEFAULT_MODEL = "qwen25vl-lean"
DEFAULT_CAPTURE_DIR = Path(__file__).resolve().parent.parent / "captures"

PROBE_PROMPT = """\
You are an autonomous reconnaissance probe observing an unfamiliar environment.
Describe only what you can see. Do not speculate beyond the frame.

Output a single JSON object — no prose, no markdown fences. Schema:

{
  "subjects": [
    {"id": <int>, "description": "<clinical noun phrase, 4-12 words>"}
  ],
  "location_hypothesis": "<short phrase, low confidence>",
  "novelty_score": <float 0.0-1.0>
}

Rules:
- Number subjects starting at 1.
- If the frame is too dark or obscured, return subjects: [] and explain in location_hypothesis.
- Novelty score reflects how unfamiliar the scene would be to a first-time visitor.
- Keep descriptions clinical. No human-culture assumptions (do not say "kitchen", "office").
"""


def log(msg: str, *, verbose: bool) -> None:
    if verbose:
        print(msg, file=sys.stderr, flush=True)


def capture_frame(save_path: Path, verbose: bool) -> Path:
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        sys.exit("ERR: camera could not be opened (check macOS permissions)")
    # flush autoexposure warmup frames
    for _ in range(5):
        cap.read()
    ok, frame = cap.read()
    cap.release()
    if not ok:
        sys.exit("ERR: camera opened but frame capture failed")
    save_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(save_path), frame)
    log(f"captured {save_path} ({save_path.stat().st_size} bytes)", verbose=verbose)
    return save_path


def encode_image(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def query_vl(image_b64: str, model: str, timeout: int, verbose: bool) -> tuple[str, int]:
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROBE_PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                ],
            }
        ],
        "temperature": 0.3,
    }
    start = time.monotonic()
    log(f"querying {model}...", verbose=verbose)
    r = requests.post(OLLAMA_URL, json=payload, timeout=timeout)
    r.raise_for_status()
    latency_ms = int((time.monotonic() - start) * 1000)
    return r.json()["choices"][0]["message"]["content"], latency_ms


JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def extract_json(raw: str) -> dict:
    cleaned = JSON_FENCE.sub("", raw).strip()
    # if model wrapped JSON in prose, grab the first {...} block
    if not cleaned.startswith("{"):
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if m:
            cleaned = m.group(0)
    return json.loads(cleaned)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", type=Path, default=None, help="output path for JPEG")
    ap.add_argument("--image", type=Path, default=None,
                    help="use an existing JPEG instead of capturing from local camera")
    ap.add_argument("--stdin-image", action="store_true",
                    help="read image bytes from stdin (binary) instead of capturing")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    ts_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    ts_path = now.strftime("%Y-%m-%dT%H-%M-%S")
    save_path = args.save or (DEFAULT_CAPTURE_DIR / f"{ts_path}.jpg")

    # decide where the image comes from: local cam, file path, or stdin bytes
    if args.stdin_image:
        data = sys.stdin.buffer.read()
        if not data:
            sys.exit("ERR: --stdin-image but no bytes on stdin")
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(data)
        path = save_path
        log(f"wrote {path} from stdin ({len(data)} bytes)", verbose=args.verbose)
    elif args.image:
        path = args.image.resolve()
        if not path.exists():
            sys.exit(f"ERR: --image path not found: {path}")
        log(f"using existing image {path} ({path.stat().st_size} bytes)", verbose=args.verbose)
    else:
        path = capture_frame(save_path, verbose=args.verbose)

    raw, latency_ms = query_vl(encode_image(path), args.model, args.timeout, args.verbose)

    try:
        observation = extract_json(raw)
    except json.JSONDecodeError as e:
        print(f"ERR: JSON parse failed: {e}", file=sys.stderr)
        print(f"raw response: {raw}", file=sys.stderr)
        return 1

    observation["timestamp"] = ts_iso
    observation["capture_path"] = str(path.relative_to(Path.cwd())) if path.is_relative_to(Path.cwd()) else str(path)
    observation["latency_ms"] = latency_ms
    observation["model"] = args.model

    print(json.dumps(observation, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
