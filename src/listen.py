"""
listen.py — record N seconds from the default mic, transcribe with mlx-whisper
(Apple Silicon native), print transcript to stdout.

First run downloads model weights to ~/.cache/huggingface (~150MB for 'small').
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import sounddevice as sd
import wave

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_AUDIO_DIR = PROJECT_ROOT / "audio_cache"
SAMPLE_RATE = 16000  # whisper's native rate

MODEL_REPOS = {
    "tiny":   "mlx-community/whisper-tiny-mlx",
    "base":   "mlx-community/whisper-base-mlx",
    "small":  "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
}


def log(msg: str, *, verbose: bool) -> None:
    if verbose:
        print(msg, file=sys.stderr, flush=True)


def record(duration: float, save_path: Path, verbose: bool) -> Path:
    log(f"recording {duration:.1f}s @ {SAMPLE_RATE}Hz...", verbose=verbose)
    audio = sd.rec(int(duration * SAMPLE_RATE), samplerate=SAMPLE_RATE,
                   channels=1, dtype="int16")
    sd.wait()
    save_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(save_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # int16
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio.tobytes())
    log(f"saved {save_path}", verbose=verbose)
    return save_path


def transcribe(wav_path: Path, model: str, language: str, verbose: bool) -> str:
    import mlx_whisper
    repo = MODEL_REPOS.get(model, model)
    log(f"transcribing via {repo}...", verbose=verbose)
    result = mlx_whisper.transcribe(
        str(wav_path),
        path_or_hf_repo=repo,
        language=language,
    )
    return result.get("text", "").strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=6.0)
    ap.add_argument("--model", default="small")
    ap.add_argument("--language", default="en")
    ap.add_argument("--save", type=Path, default=None)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H-%M-%S")
    save_path = args.save or (DEFAULT_AUDIO_DIR / f"{ts}.wav")

    start = time.monotonic()
    wav = record(args.duration, save_path, verbose=args.verbose)
    transcript = transcribe(wav, args.model, args.language, verbose=args.verbose)
    elapsed_ms = int((time.monotonic() - start) * 1000)

    log(f"transcript latency: {elapsed_ms}ms", verbose=args.verbose)
    print(transcript)
    return 0


if __name__ == "__main__":
    sys.exit(main())
