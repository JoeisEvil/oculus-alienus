"""
ethnography.py — persistent dossier for probe Δ-7.

Commands:
    add         merge an observation (JSON on stdin) into the dossier
    show        dump dossier (full / --subject / --compact)
    name        assign a name to a subject
    hypothesis  record a hypothesis on a subject
    overturn    flip a hypothesis to overturned
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOSSIER_PATH = PROJECT_ROOT / "dossier.json"
ARCHIVE_PATH = PROJECT_ROOT / "dossier.archive.json"
VOCAB_PATH = PROJECT_ROOT / "vocabulary.json"
SM_THRESHOLD = 0.55
TOKEN_OVERLAP_THRESHOLD = 0.5
MAX_ACTIVE_SUBJECTS = 15

_STOPWORDS = {
    "the", "a", "an", "with", "on", "in", "of", "at", "and", "or", "to",
    "for", "from", "by", "is", "are", "was", "near", "over", "this",
    "that", "some", "its",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Hypothesis:
    text: str
    confidence: str
    set_at: str
    overturned_at: Optional[str] = None


@dataclass
class Subject:
    id: str
    first_seen: str
    last_seen: str
    occurrences: int
    descriptions: list[str]
    current_name: Optional[str] = None
    name_history: list[dict] = field(default_factory=list)
    hypotheses: list[dict] = field(default_factory=list)


def load_dossier() -> dict:
    if not DOSSIER_PATH.exists():
        return {
            "subjects": {},
            "meta": {
                "created_at": now_iso(),
                "last_updated": now_iso(),
                "total_observations": 0,
            },
        }
    return json.loads(DOSSIER_PATH.read_text())


def save_dossier(d: dict) -> None:
    d["meta"]["last_updated"] = now_iso()
    DOSSIER_PATH.write_text(json.dumps(d, indent=2))


def next_subject_id(d: dict) -> str:
    existing = [int(k.split("-")[1]) for k in d["subjects"] if k.startswith("S-")]
    n = max(existing, default=0) + 1
    return f"S-{n:03d}"


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _tokens(s: str) -> set[str]:
    import re
    words = re.findall(r"[A-Za-z]{3,}", s.lower())
    return {w for w in words if w not in _STOPWORDS}


def token_overlap(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def best_match(d: dict, description: str) -> tuple[Optional[str], float]:
    """Consider both SequenceMatcher ratio AND token-overlap; take the higher signal.

    Returns the matching subject id and the score (max of sm_ratio and token_overlap).
    """
    best_id, best_score = None, 0.0
    for sid, subj in d["subjects"].items():
        for prev in subj["descriptions"]:
            sm = similarity(description, prev)
            tok = token_overlap(description, prev)
            score = max(sm, tok)
            if score > best_score:
                best_id, best_score = sid, score
    return best_id, best_score


def _cap_and_archive(d: dict) -> list[str]:
    """If active dossier has more than MAX_ACTIVE_SUBJECTS, move the least-recently-seen
    ones with occurrences == 1 into the archive file. Returns list of archived ids."""
    subjects = d.get("subjects") or {}
    if len(subjects) <= MAX_ACTIVE_SUBJECTS:
        return []

    # candidates: least-recently-seen, lowest occurrences first
    ranked = sorted(
        subjects.items(),
        key=lambda kv: (kv[1].get("occurrences", 1), kv[1].get("last_seen", "")),
    )
    to_archive = ranked[: len(subjects) - MAX_ACTIVE_SUBJECTS]
    archived_ids: list[str] = []
    if not to_archive:
        return []

    archive = {"subjects": {}, "meta": {"archived_at": now_iso()}}
    if ARCHIVE_PATH.exists():
        try:
            archive = json.loads(ARCHIVE_PATH.read_text())
            archive.setdefault("subjects", {})
        except Exception:
            pass

    for sid, subj in to_archive:
        archive["subjects"][sid] = subj
        del subjects[sid]
        archived_ids.append(sid)

    archive.setdefault("meta", {})["last_archive"] = now_iso()
    ARCHIVE_PATH.write_text(json.dumps(archive, indent=2))
    return archived_ids


def cmd_add(args) -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        print("ERR: no observation on stdin", file=sys.stderr)
        return 1
    obs = json.loads(raw)

    d = load_dossier()
    ts = obs.get("timestamp") or now_iso()
    d["meta"]["total_observations"] = d["meta"].get("total_observations", 0) + 1

    matched, new = [], []
    for subj_obs in obs.get("subjects", []):
        desc = subj_obs.get("description", "").strip()
        if not desc:
            continue
        match_id, score = best_match(d, desc)
        if match_id and score >= SM_THRESHOLD:
            entry = d["subjects"][match_id]
            entry["last_seen"] = ts
            entry["occurrences"] += 1
            if desc not in entry["descriptions"]:
                entry["descriptions"].append(desc)
            matched.append(match_id)
        else:
            sid = next_subject_id(d)
            d["subjects"][sid] = asdict(
                Subject(
                    id=sid,
                    first_seen=ts,
                    last_seen=ts,
                    occurrences=1,
                    descriptions=[desc],
                )
            )
            new.append(sid)

    archived = _cap_and_archive(d)
    save_dossier(d)
    print(json.dumps({"matched": matched, "new": new, "archived": archived}, indent=2))
    return 0


def cmd_show(args) -> int:
    d = load_dossier()
    if args.subject:
        subj = d["subjects"].get(args.subject)
        if not subj:
            print(f"ERR: no such subject {args.subject}", file=sys.stderr)
            return 1
        print(json.dumps(subj, indent=2))
        return 0

    if args.compact:
        if not d["subjects"]:
            print("(empty dossier)")
            return 0
        for sid, subj in d["subjects"].items():
            name = subj.get("current_name") or "unnamed"
            occ = subj["occurrences"]
            desc = subj["descriptions"][-1] if subj["descriptions"] else "-"
            print(f"{sid}  [{name}]  x{occ}  — {desc}")
        return 0

    print(json.dumps(d, indent=2))
    return 0


def _append_vocab(term: str, source: str, subject_id: str) -> None:
    """Add an operator-confirmed word to vocabulary.json (light tracking)."""
    if not term:
        return
    if VOCAB_PATH.exists():
        try:
            data = json.loads(VOCAB_PATH.read_text())
        except Exception:
            data = {}
    else:
        data = {}
    words = data.setdefault("words", [])
    norm = term.strip().lower()
    if not norm:
        return
    # de-dupe
    if any((w.get("term") or "").lower() == norm for w in words):
        return
    words.append({
        "term": term.strip(),
        "source": source,
        "subject_id": subject_id,
        "acquired_at": now_iso(),
    })
    data.setdefault("meta", {})["last_updated"] = now_iso()
    data["meta"]["total"] = len(words)
    VOCAB_PATH.write_text(json.dumps(data, indent=2))


def cmd_name(args) -> int:
    d = load_dossier()
    subj = d["subjects"].get(args.subject_id)
    if not subj:
        print(f"ERR: no such subject {args.subject_id}", file=sys.stderr)
        return 1
    prior = subj.get("current_name")
    if prior:
        subj.setdefault("name_history", []).append({"name": prior, "ended_at": now_iso()})
    subj["current_name"] = args.name
    save_dossier(d)
    # also feed the vocabulary tracker — operator-confirmed terms become "words the probe has learned"
    _append_vocab(args.name, source="operator_confirmed_name", subject_id=args.subject_id)
    print(json.dumps({"subject": args.subject_id, "name": args.name, "prior": prior}))
    return 0


def cmd_vocab(args) -> int:
    """Manually push a word into the vocabulary (e.g., agent-detected operator term)."""
    _append_vocab(args.term, source=args.source or "operator_term", subject_id=args.subject_id or "")
    print(json.dumps({"added": args.term}))
    return 0


def cmd_hypothesis(args) -> int:
    d = load_dossier()
    subj = d["subjects"].get(args.subject_id)
    if not subj:
        print(f"ERR: no such subject {args.subject_id}", file=sys.stderr)
        return 1
    h = asdict(Hypothesis(text=args.text, confidence=args.confidence, set_at=now_iso()))
    subj.setdefault("hypotheses", []).append(h)
    save_dossier(d)
    print(json.dumps({"subject": args.subject_id, "hypothesis_index": len(subj["hypotheses"]) - 1}))
    return 0


def cmd_overturn(args) -> int:
    d = load_dossier()
    subj = d["subjects"].get(args.subject_id)
    if not subj or args.index >= len(subj.get("hypotheses", [])):
        print(f"ERR: no such subject/hypothesis", file=sys.stderr)
        return 1
    subj["hypotheses"][args.index]["overturned_at"] = now_iso()
    save_dossier(d)
    print(json.dumps({"subject": args.subject_id, "overturned": args.index}))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("add", help="merge observation JSON from stdin")

    show = sub.add_parser("show")
    show.add_argument("--subject", default=None)
    show.add_argument("--compact", action="store_true")

    name = sub.add_parser("name")
    name.add_argument("subject_id")
    name.add_argument("name")

    hyp = sub.add_parser("hypothesis")
    hyp.add_argument("subject_id")
    hyp.add_argument("text")
    hyp.add_argument("--confidence", default="low", choices=["low", "moderate", "high"])

    ov = sub.add_parser("overturn")
    ov.add_argument("subject_id")
    ov.add_argument("index", type=int)

    vc = sub.add_parser("vocab", help="record an operator-confirmed word")
    vc.add_argument("term")
    vc.add_argument("--source", default="operator_term")
    vc.add_argument("--subject-id", dest="subject_id", default=None)

    args = ap.parse_args()
    return {
        "add": cmd_add,
        "show": cmd_show,
        "name": cmd_name,
        "hypothesis": cmd_hypothesis,
        "overturn": cmd_overturn,
        "vocab": cmd_vocab,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
