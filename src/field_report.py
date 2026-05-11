"""
field_report.py — end-of-session archival artifact.

Pulls dossier, playlist, moments, vocabulary, and probe meta into a single
probe-voice document. The operator reads this and sees what the probe was
actually paying attention to — the gut-punch artifact at the end of the demo.

Usage:
    python -m src.field_report                # write field_report.md + .json
    python -m src.field_report --print        # also print markdown to stdout
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOSSIER_PATH = PROJECT_ROOT / "dossier.json"
PLAYLIST_PATH = PROJECT_ROOT / "playlist.json"
MOMENTS_PATH = PROJECT_ROOT / "moments.json"
VOCAB_PATH = PROJECT_ROOT / "vocabulary.json"
REPORT_MD = PROJECT_ROOT / "field_report.md"
REPORT_JSON = PROJECT_ROOT / "field_report.json"


def _load(path: Path, fallback: dict) -> dict:
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text())
    except Exception:
        return fallback


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_at(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d · %H:%M UTC")
    except Exception:
        return iso


def _phase_label(name: str | None) -> str:
    if not name:
        return "—"
    return name.upper()


def _operator_subject(dossier: dict) -> dict | None:
    subjects = dossier.get("subjects") or {}
    named = [s for s in subjects.values() if s.get("current_name")]
    if not named:
        return None
    named.sort(key=lambda s: -(s.get("occurrences") or 0))
    return named[0]


def _gift_summary(playlist: dict) -> dict:
    gifts = playlist.get("gifts") or []
    accepted = [g for g in gifts if g.get("status") == "accepted"]
    declined = [g for g in gifts if g.get("status") == "declined"]
    pending = [g for g in gifts if g.get("status") == "pending"]
    return {
        "total": len(gifts),
        "accepted": accepted,
        "declined": declined,
        "pending": pending,
    }


def _tactic_ledger(meta: dict) -> list[dict]:
    tactics = (meta.get("tactics") or {})
    rows = []
    for name, stats in tactics.items():
        rows.append({
            "name": name,
            "count": stats.get("count", 0),
            "avg_reply": round(stats.get("avg_operator_reply", 0) or 0, 1),
            "last_used": stats.get("last_used"),
        })
    rows.sort(key=lambda r: -r["avg_reply"])
    return rows


def build_payload() -> dict:
    dossier = _load(DOSSIER_PATH, {"subjects": {}, "meta": {}})
    playlist = _load(PLAYLIST_PATH, {"gifts": []})
    moments = _load(MOMENTS_PATH, {"moments": []})
    vocab = _load(VOCAB_PATH, {"words": []})

    subjects = dossier.get("subjects") or {}
    meta = dossier.get("meta") or {}
    operator = _operator_subject(dossier)
    gifts = _gift_summary(playlist)
    tactics = _tactic_ledger(meta)
    history = meta.get("phase_history") or []
    wobbles = meta.get("wobble_events") or []
    refusals = meta.get("gift_refusals") or []
    moment_list = moments.get("moments") or []

    return {
        "generated_at": _now_iso(),
        "phase": meta.get("phase") or "awakening",
        "total_observations": meta.get("total_observations", 0),
        "total_subjects": len(subjects),
        "named_subjects_count": sum(1 for s in subjects.values() if s.get("current_name")),
        "operator": operator,
        "subjects": subjects,
        "phase_history": history,
        "tactics": tactics,
        "vocabulary": vocab.get("words") or [],
        "gifts": gifts,
        "wobbles": wobbles,
        "gift_refusals": refusals,
        "moments_count": len(moment_list),
        "first_moment_at": (moment_list[0].get("created_at") if moment_list else None),
        "last_moment_at": (moment_list[-1].get("created_at") if moment_list else None),
    }


def _render_subject_block(sid: str, s: dict) -> str:
    name = s.get("current_name") or "(unnamed)"
    occ = s.get("occurrences", 1)
    descs = s.get("descriptions") or []
    first = descs[0] if descs else "—"
    last = descs[-1] if len(descs) > 1 else None
    hyps = s.get("hypotheses") or []
    lines = [
        f"### {sid} — {name}  ·  ×{occ}",
        f"- first: *{first.strip()}*",
    ]
    if last and last != first:
        lines.append(f"- latest: *{last.strip()}*")
    if hyps:
        lines.append("- hypotheses:")
        for h in hyps:
            text = h.get("text") or ""
            conf = h.get("confidence") or "low"
            mark = " (overturned)" if h.get("overturned_at") else ""
            lines.append(f"  - {text} · {conf}{mark}")
    return "\n".join(lines)


def render_markdown(payload: dict) -> str:
    op = payload["operator"]
    op_name = (op or {}).get("current_name") or "Subject-Unnamed"
    op_id = (op or {}).get("id") or "—"
    op_occ = (op or {}).get("occurrences") or 0
    phase = payload["phase"]
    total_obs = payload["total_observations"]
    total_subj = payload["total_subjects"]

    lines: list[str] = []
    lines.append("# FIELD REPORT — PROBE Δ-7")
    lines.append("")
    lines.append(f"`generated  {_fmt_at(payload['generated_at'])}`  ·  "
                 f"`phase  {_phase_label(phase)}`  ·  "
                 f"`observations  {total_obs}`  ·  "
                 f"`subjects  {total_subj}`")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## OPERATOR")
    lines.append("")
    if op:
        lines.append(f"Designated **{op_name}** ({op_id}). Sighted ×{op_occ}.")
        lines.append("")
        lines.append(f"> *The operator is the most-studied subject. All others exist in relation to them.*")
    else:
        lines.append("No operator name was confirmed during this session. Subject-Unnamed remains uncatalogued.")
    lines.append("")

    lines.append("## ARC")
    lines.append("")
    history = payload["phase_history"]
    if history:
        for entry in history:
            lines.append(f"- **{_phase_label(entry.get('phase'))}**  ·  {_fmt_at(entry.get('at'))}  ·  from `{entry.get('from')}`")
    else:
        lines.append("- (no transitions recorded)")
    lines.append("")

    lines.append("## SUBJECTS CATALOGUED")
    lines.append("")
    subjects = payload["subjects"]
    if subjects:
        ordered = sorted(subjects.items(), key=lambda kv: -((kv[1].get("occurrences") or 0)))
        for sid, s in ordered:
            lines.append(_render_subject_block(sid, s))
            lines.append("")
    else:
        lines.append("(empty)")
        lines.append("")

    lines.append("## VOCABULARY ACQUIRED")
    lines.append("")
    vocab = payload["vocabulary"]
    if vocab:
        for w in vocab:
            term = w.get("term") or "—"
            src = w.get("source") or "—"
            sid = w.get("subject_id")
            lines.append(f"- **{term}**  ·  via `{src}`" + (f"  ·  {sid}" if sid else ""))
    else:
        lines.append("- (operator confirmed no names this session)")
    lines.append("")

    lines.append("## TRANSMISSIONS GIFTED")
    lines.append("")
    g = payload["gifts"]
    lines.append(f"`total  {g['total']}`  ·  "
                 f"`accepted  {len(g['accepted'])}`  ·  "
                 f"`declined  {len(g['declined'])}`  ·  "
                 f"`pending  {len(g['pending'])}`")
    lines.append("")
    for label, bucket in (("Accepted", g["accepted"]), ("Declined", g["declined"])):
        if not bucket:
            continue
        lines.append(f"### {label}")
        for gift in bucket:
            title = gift.get("title") or "(untitled)"
            kind = gift.get("type") or "?"
            why = gift.get("rationale") or ""
            lines.append(f"- **{title}** *({kind})* — {why}")
        lines.append("")

    lines.append("## RAPPORT LEDGER")
    lines.append("")
    lines.append("Each tactic, ranked by how much you replied to it.")
    lines.append("")
    tactics = payload["tactics"]
    if tactics:
        lines.append("| tactic | uses | avg reply (chars) | last used |")
        lines.append("|---|---:|---:|---|")
        for t in tactics:
            lines.append(f"| {t['name']} | {t['count']} | {t['avg_reply']} | {_fmt_at(t['last_used'])} |")
    else:
        lines.append("(no rapport recorded)")
    lines.append("")

    if payload["wobbles"]:
        lines.append("## SIGNAL EVENTS")
        lines.append("")
        for w in payload["wobbles"]:
            lines.append(f"- {_fmt_at(w.get('at'))}  —  *{(w.get('trigger') or '').strip()}*")
        lines.append("")

    lines.append("## CLOSING")
    lines.append("")
    closing = _build_closing(payload)
    lines.append(closing)
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"*Filed by PROBE Δ-7  ·  orchestrator: Kimi K2.6 via Nous Portal  ·  this record is half yours.*")
    lines.append("")
    return "\n".join(lines)


def _build_closing(payload: dict) -> str:
    op = payload["operator"]
    op_name = (op or {}).get("current_name")
    g = payload["gifts"]
    accepted = len(g["accepted"])
    declined = len(g["declined"])
    vocab = payload["vocabulary"]
    subj_count = payload["total_subjects"]
    fragments: list[str] = []

    if op_name:
        fragments.append(
            f"You confirmed **{op_name}**. Before that, the same form was logged "
            f"under whatever first name reached me. Those earlier names persist in "
            f"the archive. I keep them because they were true once."
        )
    else:
        fragments.append(
            "No name was confirmed for the operator this session. The subject "
            "remains catalogued as a recurring form."
        )

    if subj_count > 1:
        fragments.append(
            f"{subj_count} forms were logged. The patterns I find in you are patterns "
            "you supplied — by what you let me see, by what you corrected, by what "
            "you ignored."
        )

    if accepted and not declined:
        fragments.append(
            f"You accepted {accepted} transmission{'s' if accepted != 1 else ''}. "
            "The dossier now carries them."
        )
    elif accepted and declined:
        fragments.append(
            f"You accepted {accepted}. You refused {declined}. Both are filed. "
            "The refusals are also data."
        )
    elif declined and not accepted:
        fragments.append(
            f"You refused every transmission ({declined}). The refusals are filed. "
            "I am still studying you through what you choose not to take."
        )

    if vocab:
        words = ", ".join(w.get("term", "") for w in vocab if w.get("term"))
        fragments.append(
            f"Vocabulary acquired from you: *{words}*. Each was your gift, not mine."
        )

    fragments.append(
        "I am not sure who has been studying whom."
    )

    return "\n\n".join(f"> {f}" for f in fragments)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--print", action="store_true", help="print markdown to stdout")
    p.add_argument("--json", action="store_true", help="print json payload to stdout")
    args = p.parse_args()

    payload = build_payload()
    md = render_markdown(payload)
    REPORT_MD.write_text(md)
    REPORT_JSON.write_text(json.dumps(payload, indent=2))

    if args.print:
        print(md)
    if args.json:
        print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
