"""
D1 smoke test: capture one frame from the default camera, send it to Qwen2.5-VL
via Ollama's /v1/chat/completions endpoint, print the structured observation.

Triggers macOS camera permission prompt on first run.

Usage:
    python src/smoke_test.py
"""

import base64
import json
import sys
from pathlib import Path

import cv2
import requests

OLLAMA_URL = "http://localhost:11434/v1/chat/completions"
MODEL = "qwen25vl-lean"
CAPTURE_PATH = Path("captures/smoke.jpg")

PROBE_PROMPT = (
    "You are an autonomous reconnaissance probe observing an unfamiliar environment. "
    "Describe what you see in a single JSON object with these keys: "
    "subjects (list of objects with 'id' and 'description'), "
    "location_hypothesis (string, low confidence), "
    "novelty_score (0.0 to 1.0). "
    "Use clinical language. Do not speculate beyond what is visible. "
    "Output ONLY the JSON object, no prose."
)


def capture_frame() -> Path:
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        sys.exit("could not open camera (check macOS permissions)")
    for _ in range(5):
        cap.read()
    ok, frame = cap.read()
    cap.release()
    if not ok:
        sys.exit("camera opened but frame capture failed")
    CAPTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(CAPTURE_PATH), frame)
    return CAPTURE_PATH


def encode_image(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def query_vl(image_b64: str) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROBE_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                    },
                ],
            }
        ],
        "temperature": 0.3,
    }
    r = requests.post(OLLAMA_URL, json=payload, timeout=120)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def main():
    print(">>> capturing frame...")
    path = capture_frame()
    print(f"    wrote {path} ({path.stat().st_size} bytes)")

    print(">>> querying Qwen2.5-VL...")
    raw = query_vl(encode_image(path))
    print("--- raw response ---")
    print(raw)

    try:
        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(cleaned)
        print("--- parsed ---")
        print(json.dumps(parsed, indent=2))
    except json.JSONDecodeError as e:
        print(f"!!! JSON parse failed: {e}")


if __name__ == "__main__":
    main()
