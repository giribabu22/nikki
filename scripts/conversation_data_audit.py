"""Counts what conversation data Nikki has, without printing any of it.

    python scripts/conversation_data_audit.py [--out FILE]

Reads the real data folder read-only: the journal, history, conversation log,
routing review and debug log. Prints only numbers: utterances, unique ones,
multi-turn dialogues, test-generated lines, labels, speech-recognition details
kept, and how many lines carry each kind of personal or project information.
No utterance text is printed or written.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SESSION_GAP_S = 300.0
TEST_PATTERNS = re.compile(r"^(ask nik+i\b|ask niki\b|ask nikita\b|blah blah)", re.IGNORECASE)
KIN = r"(?:mom|mother|amma|dad|father|nanna|papa|sister|brother|bhai|cousin|wife|husband|friend|uncle|aunt|boss|manager|son|daughter)"
PII_PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "phone_number": re.compile(r"(?<!\d)(?:\+?\d[\s-]?){10,13}(?!\d)"),
    "url": re.compile(r"https?://|www\.", re.IGNORECASE),
    "file_path": re.compile(r"[a-z]:[\\/]|/users/|\\users\\", re.IGNORECASE),
    "named_relative": re.compile(rf"\bmy {KIN}(?:'s)?(?: name is)? [A-Z][a-z]+", re.IGNORECASE),
    "money_amount": re.compile(r"(?:rs\.?|₹|\$|inr)\s?\d", re.IGNORECASE),
    "password_or_otp": re.compile(r"\b(?:password|passcode|otp|pin)\b", re.IGNORECASE),
}


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", text.lower()))


def _jsonl(path: Path) -> list[dict]:
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def _owner_terms() -> set[str]:
    from nikki.core import config

    terms = set()
    owner = os.getenv("NIKKI_OWNER_NAME", "").strip().lower()
    if owner:
        terms.add(owner)
    profile = config.DATA_DIR / "profile.json"
    if profile.exists():
        try:
            data = json.loads(profile.read_text(encoding="utf-8"))
            name = str(data.get("name") or data.get("full_name") or "").strip().lower()
            terms.update(p for p in name.split() if len(p) > 2)
        except ValueError:
            pass
    return terms


def _project_terms() -> set[str]:
    base = os.getenv("NIKKI_PROJECTS_DIR", "").strip()
    if not base or not Path(base).is_dir():
        return set()
    names = {p.name.lower() for p in Path(base).iterdir() if p.is_dir() and len(p.name) > 3 and not p.name.startswith(".")}
    return names - {"nikki"}


def _pii_counts(lines: list[str], owner: set[str], projects: set[str]) -> dict:
    counts = Counter()
    for line in lines:
        low = line.lower()
        words = set(re.findall(r"[a-z0-9_-]+", low))
        for kind, pattern in PII_PATTERNS.items():
            if pattern.search(line):
                counts[kind] += 1
        if owner & words:
            counts["owner_name"] += 1
        if projects & words:
            counts["project_name"] += 1
    return dict(counts)


def audit() -> dict:
    from nikki.automation import conversation_benchmark as cb
    from nikki.core import config

    data = config.DATA_DIR
    report: dict = {"data_dir": "the real data folder (read-only)"}

    events = []
    days = sorted((data / "journal").glob("*.jsonl"))
    for path in days:
        events.extend(_jsonl(path))
    kinds = Counter(e.get("kind") for e in events)
    user = [e for e in events if e.get("kind") == "user_said" and str(e.get("summary") or "").strip()]
    said = [str(e["summary"]).strip() for e in user]
    talk = sorted((e for e in events if e.get("kind") in ("user_said", "nikki_said")), key=lambda e: e.get("ts") or 0)
    sessions, current, last = [], [], None
    for e in talk:
        ts = float(e.get("ts") or 0)
        if last is not None and ts - last > SESSION_GAP_S and current:
            sessions.append(current)
            current = []
        current.append(e)
        last = ts
    if current:
        sessions.append(current)
    user_turns = [sum(1 for e in s if e.get("kind") == "user_said") for s in sessions]
    multi = [n for n in user_turns if n >= 2]
    report["journal"] = {
        "days": len(days), "events": len(events), "event_kinds": dict(kinds.most_common()),
        "user_utterances": len(said), "unique_user_utterances": len({_norm(s) for s in said}),
        "sessions_5min_gap": len(sessions), "multi_turn_dialogues": len(multi),
        "user_turns_in_multi_turn": sum(multi), "longest_dialogue_user_turns": max(user_turns) if user_turns else 0,
        "labels": "none (journal lines carry no intent or outcome label)",
    }

    frozen = {_norm(s) for strings in cb.frozen_corpus().values() for s in strings}
    tests = {_norm(s) for s in cb.test_corpus()}
    history_path = data / "history" / "history.txt"
    hist = [l.strip() for l in history_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if l.strip()] if history_path.exists() else []
    hist_unique = {_norm(h) for h in hist}
    generated = {h for h in hist_unique if TEST_PATTERNS.match(h) or h in tests or h in frozen}
    report["history_txt"] = {
        "lines": len(hist), "unique": len(hist_unique),
        "duplicate_lines": len(hist) - len(hist_unique),
        "unique_test_generated": len(generated),
        "lines_test_generated": sum(1 for h in hist if _norm(h) in generated),
        "unique_plausibly_real": len(hist_unique - generated),
        "labels": "none",
    }
    dated = _jsonl(data / "history" / "history_dated.jsonl")
    dated_text = {_norm(str(d.get("text") or "")) for d in dated if d.get("text")}
    report["history_dated"] = {"rows": len(dated), "unique": len(dated_text), "days": len({d.get("day") for d in dated})}

    convo = _jsonl(data / "conversation.jsonl")
    report["conversation_jsonl"] = {"rows": len(convo), "by_role": dict(Counter(c.get("role") for c in convo))}

    review = data / "routing_review.tsv"
    if review.exists():
        rows = [l.split("\t") for l in review.read_text(encoding="utf-8", errors="replace").splitlines()[1:] if l.strip()]
        report["routing_review_tsv"] = {"rows": len(rows), "stages": dict(Counter(r[0] for r in rows)),
                                        "labels": "machine labels from the router at review time, not human-checked"}

    real = {_norm(s) for s in said} | (hist_unique - generated) | dated_text | {
        _norm(str(c.get("text") or "")) for c in convo if c.get("role") == "user"}
    real.discard("")
    report["combined_real_unique_user_utterances"] = len(real)
    report["real_lines_already_in_frozen_eval_or_tests"] = len(real & (frozen | tests))

    stt_keys = Counter()
    for path in data.glob("*.jsonl"):
        for row in _jsonl(path):
            for key in ("alternatives", "confidence", "heard", "avg_logprob"):
                if key in row:
                    stt_keys[key] += 1
    for e in events:
        for key in ("alternatives", "confidence"):
            if key in (e.get("data") or {}):
                stt_keys[f"journal.{key}"] += 1
    debug = data / "debug.log"
    stt_debug = 0
    if debug.exists():
        stt_debug = sum(1 for l in debug.read_text(encoding="utf-8", errors="replace").splitlines() if '"stt"' in l)
    audio = [p for p in data.rglob("*") if p.suffix.lower() in (".wav", ".flac", ".mp3", ".ogg", ".webm")
             and "models" not in p.parts and "body" not in p.parts]
    report["speech_recognition"] = {
        "rows_with_stt_fields": dict(stt_keys), "voice_check_logs": len(list(data.glob("conversation-check-*voice*.jsonl"))),
        "debug_log_stt_lines": stt_debug, "audio_files": len(audio),
    }

    owner, projects = _owner_terms(), _project_terms()
    report["privacy_line_counts"] = {
        "scanned_unique_lines": len(real),
        "found": _pii_counts(sorted(real), owner, projects),
        "project_names_checked": len(projects),
        "note": "counts of unique lines that match each pattern; texts are not reported",
    }
    return report


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import logging

    logging.getLogger("dotenv.main").setLevel(logging.ERROR)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out")
    args = parser.parse_args()
    report = audit()
    text = json.dumps(report, indent=1)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
