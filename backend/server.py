"""
OCULUS ALIENUS backend — FastAPI app.

Run:
    cd ~/Documents/GitHub/oculus-alienus
    .venv/bin/uvicorn backend.server:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import base64

from fastapi import FastAPI, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.orchestrator import (
    listen_audio,
    observe_frame,
    run_turn,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"
SRC_DIR = PROJECT_ROOT / "src"
VENV_PY = PROJECT_ROOT / ".venv" / "bin" / "python"
PLAYLIST_PATH = PROJECT_ROOT / "playlist.json"
DOSSIER_PATH = PROJECT_ROOT / "dossier.json"
CAPTURES_DIR = PROJECT_ROOT / "captures"
MOMENTS_PATH = PROJECT_ROOT / "moments.json"

app = FastAPI(title="OCULUS ALIENUS")


class TurnRequest(BaseModel):
    operator_input: str = ""
    do_observe: bool = True
    frame_b64: str | None = None  # optional browser-captured JPEG, base64 (no data: prefix)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


def _read_playlist() -> dict:
    if not PLAYLIST_PATH.exists():
        return {"gifts": [], "meta": {"total": 0}}
    return json.loads(PLAYLIST_PATH.read_text())


def _write_playlist(d: dict) -> None:
    from datetime import datetime, timezone as _tz
    d.setdefault("meta", {})["last_updated"] = datetime.now(_tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    d["meta"]["total"] = len(d.get("gifts", []))
    PLAYLIST_PATH.write_text(json.dumps(d, indent=2))


import subprocess
_prewarm_lock = {"in_flight": False}


def _fire_and_forget_prewarm() -> None:
    """Spawn a speculative gift-ascii prewarm in the background. Non-blocking.
    Only one at a time — subsequent calls are ignored while the previous is running."""
    if _prewarm_lock["in_flight"]:
        return

    def _worker():
        try:
            _prewarm_lock["in_flight"] = True
            subprocess.run(
                [str(VENV_PY), str(SRC_DIR / "gift_ascii.py"), "--prewarm"],
                capture_output=True,
                text=True,
                timeout=240,
            )
        except Exception:
            pass
        finally:
            _prewarm_lock["in_flight"] = False

    import threading
    t = threading.Thread(target=_worker, daemon=True)
    t.start()


@app.get("/api/playlist")
def api_playlist(include_pending: bool = False, include_declined: bool = False) -> dict:
    """Return the playlist. By default only accepted gifts are visible.

    Pass include_pending=true to include pending (awaiting disclosure),
    include_declined=true to include refused gifts.
    """
    raw = _read_playlist()
    gifts = raw.get("gifts", [])
    filtered = []
    for g in gifts:
        status = g.get("status", "accepted")  # legacy gifts without status treated as accepted
        if status == "accepted":
            filtered.append(g)
        elif status == "pending" and include_pending:
            filtered.append(g)
        elif status == "declined" and include_declined:
            filtered.append(g)
    return {"gifts": filtered, "meta": raw.get("meta", {})}


def _update_gift_status(gift_id: str, new_status: str) -> dict | None:
    raw = _read_playlist()
    gifts = raw.get("gifts", [])
    for g in gifts:
        if g.get("id") == gift_id:
            g["status"] = new_status
            from datetime import datetime, timezone as _tz
            g[f"{new_status}_at"] = datetime.now(_tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            _write_playlist(raw)
            return g
    return None


@app.post("/api/gifts/{gift_id}/accept")
def api_gift_accept(gift_id: str) -> dict:
    g = _update_gift_status(gift_id, "accepted")
    if not g:
        return {"error": "gift not found"}
    return g


@app.post("/api/gifts/{gift_id}/decline")
def api_gift_decline(gift_id: str) -> dict:
    g = _update_gift_status(gift_id, "declined")
    if not g:
        return {"error": "gift not found"}
    # also record a rapport signal: operator refused a gift
    try:
        from backend import rapport as _rapport
        # We don't have direct plumbing, so just log via a dossier meta entry
        import json as _json
        dpath = DOSSIER_PATH
        if dpath.exists():
            d = _json.loads(dpath.read_text())
            meta = d.setdefault("meta", {})
            refusals = meta.setdefault("gift_refusals", [])
            refusals.append({
                "gift_id": gift_id,
                "subject_id": g.get("subject_id"),
                "at": g.get("declined_at"),
            })
            dpath.write_text(_json.dumps(d, indent=2))
    except Exception:
        pass
    return g


def _read_dossier() -> dict:
    if not DOSSIER_PATH.exists():
        return {"subjects": {}, "meta": {}}
    return json.loads(DOSSIER_PATH.read_text())


@app.get("/api/dossier")
def api_dossier() -> dict:
    """Compact summary for the frontend HUD: named operator + top-rapport tactic + counts."""
    d = _read_dossier()
    subjects = d.get("subjects") or {}
    meta = d.get("meta") or {}
    named = [
        {
            "id": sid,
            "name": s.get("current_name"),
            "occurrences": s.get("occurrences", 1),
            "last_seen": s.get("last_seen"),
        }
        for sid, s in subjects.items()
        if s.get("current_name")
    ]
    # pick primary "operator" — most-observed named subject
    named.sort(key=lambda x: -x["occurrences"])
    operator = named[0] if named else None
    tactics = meta.get("tactics") or {}
    last_tactic = meta.get("last_tactic")
    # best-performing tactic by avg operator reply length
    if tactics:
        best = max(
            tactics.items(),
            key=lambda kv: kv[1].get("avg_operator_reply", 0) or 0,
        )
        best_tactic = {"name": best[0], "avg_reply": best[1].get("avg_operator_reply", 0)}
    else:
        best_tactic = None
    from backend import phases as _phases
    cur_phase = _phases.current_phase()
    return {
        "total_subjects": len(subjects),
        "total_observations": meta.get("total_observations", 0),
        "operator": operator,
        "last_tactic": last_tactic,
        "best_tactic": best_tactic,
        "all_named": named,
        "phase": cur_phase.name,
        "phase_index": cur_phase.index,
        "phase_label": cur_phase.label,
        "phase_history": meta.get("phase_history", []),
    }


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")

CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/captures", StaticFiles(directory=CAPTURES_DIR), name="captures")


def _read_moments() -> dict:
    if not MOMENTS_PATH.exists():
        return {"moments": [], "meta": {"total": 0}}
    try:
        return json.loads(MOMENTS_PATH.read_text())
    except Exception:
        return {"moments": [], "meta": {"total": 0}}


def _append_moment(moment: dict) -> None:
    data = _read_moments()
    data.setdefault("moments", []).append(moment)
    from datetime import datetime, timezone as _tz
    data.setdefault("meta", {})["last_updated"] = datetime.now(_tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["meta"]["total"] = len(data["moments"])
    MOMENTS_PATH.write_text(json.dumps(data, indent=2))


@app.get("/api/moments")
def api_moments() -> dict:
    return _read_moments()


@app.get("/api/field-report")
def api_field_report() -> dict:
    """Generate a fresh probe-voice field report from the current state."""
    from src.field_report import build_payload, render_markdown
    payload = build_payload()
    return {
        "payload": payload,
        "markdown": render_markdown(payload),
    }


_NO_CACHE_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate",
    "Pragma": "no-cache",
    "Expires": "0",
}


def _asset(path: str) -> FileResponse:
    return FileResponse(WEB_DIR / path, headers=_NO_CACHE_HEADERS)


@app.get("/style.css")
def css():
    return _asset("style.css")


@app.get("/app.js")
def js():
    return _asset("app.js")


@app.get("/tone-engine.js")
def tone_js():
    return _asset("tone-engine.js")


@app.get("/noise-field.js")
def noise_js():
    return _asset("noise-field.js")


@app.get("/noise-bg.html")
@app.get("/noise-bg")
def noise_bg():
    """Standalone fullscreen noise-field for promo-video backgrounds."""
    return _asset("noise-bg.html")


def _decode_frame(b64: str | None) -> bytes | None:
    if not b64:
        return None
    # tolerate data: URL prefixes
    if "," in b64 and b64.startswith("data:"):
        b64 = b64.split(",", 1)[1]
    return base64.b64decode(b64)


@app.post("/api/turn")
async def api_turn(body: TurnRequest) -> dict:
    """Synchronous turn — runs full perceive→remember→narrate cycle."""
    frame_bytes = _decode_frame(body.frame_b64)
    result = await asyncio.to_thread(
        run_turn,
        operator_input=body.operator_input,
        do_observe=body.do_observe,
        frame_bytes=frame_bytes,
    )
    return result


@app.post("/api/observe")
async def api_observe(image: UploadFile | None = None) -> dict:
    """If image is provided, observe that frame. Otherwise capture from local cam."""
    image_bytes = await image.read() if image else None
    obs = await asyncio.to_thread(observe_frame, image_bytes=image_bytes)
    return obs


@app.post("/api/listen")
async def api_listen(audio: UploadFile) -> dict:
    """Transcribe an uploaded WAV (16kHz mono) via mlx-whisper."""
    wav_bytes = await audio.read()
    transcript = await asyncio.to_thread(listen_audio, wav_bytes=wav_bytes)
    return {"transcript": transcript}


@app.websocket("/ws/session")
async def ws_session(ws: WebSocket):
    """Bidirectional session stream.

    Client → server messages: {"type": "turn", "operator_input": str, "do_observe": bool}
    Server → client messages:
      {"type": "tick_start"}
      {"type": "observation", "data": {...}}
      {"type": "dossier", "data": {...}}
      {"type": "prose_token", "text": "..."}    (streamed char-by-char)
      {"type": "tick_end"}
      {"type": "error", "message": "..."}
    """
    await ws.accept()
    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            if msg.get("type") != "turn":
                await ws.send_json({"type": "error", "message": f"unknown message type {msg.get('type')!r}"})
                continue

            await ws.send_json({"type": "tick_start"})

            gifts_before = len(_read_playlist().get("gifts", []))

            try:
                frame_bytes = _decode_frame(msg.get("frame_b64"))
                frame_ascii_str = msg.get("frame_ascii")
                operator_input_str = msg.get("operator_input", "")
                result = await asyncio.to_thread(
                    run_turn,
                    operator_input=operator_input_str,
                    do_observe=msg.get("do_observe", True),
                    frame_bytes=frame_bytes,
                )
            except Exception as e:
                await ws.send_json({"type": "error", "message": str(e)})
                continue

            # If a frame was attached to this turn, archive the moment paired with the
            # probe's prose response — surface in the UI as a "captured moment."
            from backend.orchestrator import consume_last_saved_frame
            saved_frame = consume_last_saved_frame()
            if saved_frame is not None:
                from datetime import datetime, timezone as _tz
                moment_id = f"moment-{datetime.now(_tz.utc).strftime('%Y%m%dT%H%M%S%f')}"
                relpath = saved_frame.relative_to(PROJECT_ROOT) if saved_frame.is_relative_to(PROJECT_ROOT) else saved_frame
                # the captures/ mount serves files relative to CAPTURES_DIR
                cap_url = f"/captures/{saved_frame.name}"
                moment = {
                    "id": moment_id,
                    "image_url": cap_url,
                    "image_path": str(relpath),
                    "ascii": frame_ascii_str,
                    "operator_input": operator_input_str,
                    "prose": result.get("prose", ""),
                    "tactic": result.get("tactic"),
                    "phase": result.get("phase"),
                    "dossier_diff": result.get("dossier_diff"),
                    "created_at": datetime.now(_tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                _append_moment(moment)
                await ws.send_json({"type": "moment", "data": moment})

            # detect any new gifts the agent created during this turn
            playlist_after = _read_playlist()
            new_gifts = playlist_after.get("gifts", [])[gifts_before:]
            for gift in new_gifts:
                # new gifts default to status=pending → emit gift_pending so the
                # frontend can show a disclosure modal. legacy/accepted gifts
                # emit the plain gift event for backwards compat.
                if gift.get("status") == "pending":
                    await ws.send_json({"type": "gift_pending", "data": gift})
                else:
                    await ws.send_json({"type": "gift", "data": gift})

            # fire background speculative gift prewarm for the NEXT turn (non-blocking)
            _fire_and_forget_prewarm()

            if result.get("observation"):
                await ws.send_json({"type": "observation", "data": result["observation"]})
            if result.get("dossier_diff"):
                await ws.send_json({"type": "dossier", "data": result["dossier_diff"]})

            # stream prose token-by-token (cheap typewriter effect — server-paced)
            for ch in result.get("prose", ""):
                await ws.send_json({"type": "prose_token", "text": ch})
                await asyncio.sleep(0.012)  # ~80 chars/sec

            await ws.send_json({"type": "tick_end"})
    except WebSocketDisconnect:
        return
