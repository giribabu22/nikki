"""Human review CLI workflow for datasets/conversation_intelligence/<version>.

Defaults to v4 (supports --dataset v2 and v3 for backward compatibility). This tool
never approves rows automatically, never infers native-speaker privileges, and
never treats assistant pre-review flags as human approval. All genuine human
decisions are atomically written to review_history.jsonl with reviewer identity,
explicit role, UTC ISO-8601 timestamp, decision, notes, and original source
attribution preserved.

Commands:
    python scripts/conversation_dataset_review.py status [--dataset v4]
    python scripts/conversation_dataset_review.py next [--dataset v4] [--role human|native|all] [--status all|pending|revise] [--limit 10]
    python scripts/conversation_dataset_review.py review --reviewer INITIALS --role human|native [--dataset v4] [--batch path] [--allow-update] [--status all|pending|revise] [--limit 20]
    python scripts/conversation_dataset_review.py apply path/to/decisions.jsonl [--dataset v4] [--allow-update]
    python scripts/conversation_dataset_review.py validate [--dataset v4]
    python scripts/conversation_dataset_review.py audit [--dataset v4] [--rapid-seconds 2.0] [--json]
    python scripts/conversation_dataset_review.py export-batch --out path [--dataset v4] [--role human|native|all] [--split train_candidate|all] [--status all|pending|revise]
    python scripts/conversation_dataset_review.py export-approved [--dataset v4] [--out path]
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from dialogue_classifier import (  # noqa: E402
    APPROVED_STATUSES,
    CODE_MIXED_LANGS,
    FORBIDDEN_REVIEWERS,
    VALID_REVIEWER_ROLES,
    is_forbidden_reviewer,
    parse_iso_timestamp,
    utc_now_iso,
    validate_reviewer_name,
)

DATASETS_ROOT = ROOT / "datasets" / "conversation_intelligence"
VALID_DECISIONS = {"approve", "revise", "reject"}
PLACEHOLDER_REVIEWERS = {
    "your real name",
    "your initials",
    "native initials",
    "placeholder",
    "changeme",
    "replace me",
    "tbd",
    "todo",
}
_CONTRADICTORY_APPROVE_RE = re.compile(
    r"^\s*(?:reject(?:ed)?|revise|revision|deny|denied|bad|wrong|no|nope|incorrect|unsafe)\b|"
    r"\b(?:do\s+not\s+approve|don'?t\s+approve|should\s+be\s+rejected)\b",
    re.IGNORECASE,
)
_KNOWN_OK_APPROVE_NOTES = {"ok", "okay", "approved", "verified", "looks good", "lgtm"}
PRIORITY_CATEGORIES = [
    "safety_ambiguity",
    "yes_no_confirmation",
    "negation_contradiction",
    "ambiguous_commands",
    "corrections_self_corrections",
    "incomplete_sentences",
    "interruptions_recovery",
    "context_references",
    "follow_ups",
    "topic_switching",
    "stt_errors",
    "numbers_dates_times",
    "indian_english",
    "questions_answers",
    "everyday",
    "app_software_names",
    "nikki_name_variants",
    "informal_language",
    "greetings",
    "hinglish",
    "telugu_english",
]
_REQUIRED_PROVENANCE_FIELDS = (
    "group_id",
    "split",
    "category",
    "language",
    "utterance",
)
_UNSET: Any = object()


def dataset_paths(version: str = "v4") -> tuple[Path, Path, Path, Path]:
    base = DATASETS_ROOT / version
    return (
        base,
        base / "review_queue.jsonl",
        base / "review_history.jsonl",
        base / "pre_review_triage.jsonl",
    )


def load_jsonl_strict(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Read a JSONL file strictly, returning (rows, errors)."""
    if not path.exists():
        return [], []
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name} line {line_no}: malformed JSON ({exc.msg})")
            continue
        if not isinstance(obj, dict):
            errors.append(f"{path.name} line {line_no}: expected JSON object, got {type(obj).__name__}")
            continue
        rows.append(obj)
    return rows, errors


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows, errors = load_jsonl_strict(path)
    if errors:
        raise ValueError("; ".join(errors[:5]))
    return rows


def load_latest_decisions(history_path: Path) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for entry in load_jsonl(history_path):
        rid = entry.get("id")
        if isinstance(rid, str) and rid.strip():
            latest[rid] = entry
    return latest


def load_triage(triage_path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for entry in load_jsonl(triage_path):
        rid = entry.get("id")
        if isinstance(rid, str) and rid.strip():
            out[rid] = entry
    return out


def role_for_row(row: dict[str, Any]) -> str:
    return "native" if row["language"] in CODE_MIXED_LANGS else "human"


def priority_key(row: dict[str, Any], triage: dict[str, dict[str, Any]]) -> tuple:
    t = triage.get(row["id"], {})
    sev_rank = {"high": 0, "medium": 1, "low": 2, "none": 3}.get(t.get("triage_severity", "none"), 3)
    cat_rank = PRIORITY_CATEGORIES.index(row["category"]) if row["category"] in PRIORITY_CATEGORIES else 99
    # Review train_candidate first so approved training data grows safely without touching eval splits.
    split_rank = {"train_candidate": 0, "validation": 1, "frozen_test": 2, "fresh_unseen": 3}.get(row["split"], 9)
    return (sev_rank, cat_rank, split_rank, row["group_id"], row["id"])


def check_reviewer_role(reviewer_role: Any, row: dict[str, Any]) -> str | None:
    """Validate explicit reviewer_role; never infer or auto-promote native privileges (H-1)."""
    if not isinstance(reviewer_role, str) or reviewer_role not in VALID_REVIEWER_ROLES:
        return (
            f"{row['id']}: explicit reviewer_role must be one of {sorted(VALID_REVIEWER_ROLES)}, "
            f"got {reviewer_role!r}"
        )
    if row["language"] in CODE_MIXED_LANGS and reviewer_role != "native":
        return f"{row['id']}: {row['language']} requires explicit reviewer_role='native' (qualified native speaker)"
    return None


@contextlib.contextmanager
def _history_lock(history_path: Path, timeout_s: float = 5.0) -> Iterator[None]:
    """Acquire an exclusive lock file next to review_history.jsonl (stdlib, cross-platform)."""
    history_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = history_path.with_name(history_path.name + ".lock")
    deadline = time.monotonic() + timeout_s
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {utc_now_iso()}\n".encode("utf-8"))
            os.close(fd)
            fd = None
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Could not acquire review history lock {lock_path} within {timeout_s:.1f}s")
            time.sleep(0.02)
    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _write_jsonl_atomic(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write JSONL via temp file + fsync + os.replace so partial updates cannot occur."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows).encode("utf-8")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(str(tmp_path), str(path))
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def is_placeholder_reviewer(reviewer: Any) -> bool:
    """Return True for obvious doc/template placeholder reviewer strings."""
    if not isinstance(reviewer, str):
        return False
    norm = re.sub(r"[_\-]+", " ", reviewer.strip().lower())
    norm = re.sub(r"\s+", " ", norm)
    return norm in PLACEHOLDER_REVIEWERS


def _approve_note_flag(notes: str) -> str | None:
    """Classify suspicious notes attached to an 'approve' decision (read-only QA)."""
    clean = notes.strip()
    if not clean:
        return None
    if _CONTRADICTORY_APPROVE_RE.search(clean):
        return "contradictory_note"
    if len(clean) == 1:
        return "single_char_note"
    low = clean.lower()
    if low in _KNOWN_OK_APPROVE_NOTES or "superseding" in low:
        return None
    return "minor_note"


def build_decision_record(
    row: dict[str, Any],
    reviewer: Any,
    reviewer_role: Any,
    decision: Any,
    notes: Any,
    reviewed_at: Any = _UNSET,
) -> dict[str, Any]:
    """Validate and construct a review_history.jsonl record without writing to disk."""
    if not isinstance(decision, str) or decision not in VALID_DECISIONS:
        raise ValueError(f"Invalid decision {decision!r}; must be one of {sorted(VALID_DECISIONS)}")
    rev_err = validate_reviewer_name(reviewer)
    if rev_err:
        raise ValueError(rev_err)
    if is_placeholder_reviewer(reviewer):
        raise ValueError(f"Placeholder reviewer name {reviewer.strip()!r} is not allowed; use real reviewer name/initials")
    rev_clean = reviewer.strip()
    role_err = check_reviewer_role(reviewer_role, row)
    if role_err:
        raise ValueError(role_err)
    if not isinstance(notes, str):
        raise ValueError("notes must be a string")
    notes_clean = notes.strip()
    if decision in {"reject", "revise"} and not notes_clean:
        raise ValueError(f"Decision {decision!r} requires a non-empty reason in notes")
    if reviewed_at is _UNSET:
        ts = utc_now_iso()
    elif isinstance(reviewed_at, str) and parse_iso_timestamp(reviewed_at) is not None:
        ts = reviewed_at.strip()
    else:
        raise ValueError(f"Invalid UTC ISO-8601 reviewed_at timestamp {reviewed_at!r}; expected e.g. '2026-12-21T16:05:12Z'")
    return {
        "id": row["id"],
        "group_id": row["group_id"],
        "split": row["split"],
        "category": row["category"],
        "language": row["language"],
        "original_review_status": row["review_status"],
        "reviewer": rev_clean,
        "reviewer_role": reviewer_role,
        "reviewed_at": ts,
        "decision": decision,
        "notes": notes_clean,
        "utterance": row["utterance"],
    }


def validate_history_record(
    entry: dict[str, Any],
    queue_by_id: dict[str, dict[str, Any]],
    line_no: int,
) -> list[str]:
    """Strictly validate one review_history.jsonl entry against the review queue (M-3)."""
    errors: list[str] = []
    rid = entry.get("id")
    if not isinstance(rid, str) or not rid.strip():
        return [f"line {line_no}: missing or invalid id {rid!r}"]
    if rid not in queue_by_id:
        return [f"line {line_no}: unknown id {rid!r}"]
    row = queue_by_id[rid]

    if not isinstance(entry.get("decision"), str) or entry.get("decision") not in VALID_DECISIONS:
        errors.append(f"line {line_no} ({rid}): invalid decision {entry.get('decision')!r}")

    rev_err = validate_reviewer_name(entry.get("reviewer"))
    if rev_err:
        errors.append(f"line {line_no} ({rid}): {rev_err}")

    role_err = check_reviewer_role(entry.get("reviewer_role"), row)
    if role_err:
        errors.append(f"line {line_no} ({rid}): {role_err}")

    reviewed_at = entry.get("reviewed_at")
    if parse_iso_timestamp(reviewed_at) is None:
        errors.append(f"line {line_no} ({rid}): missing or malformed UTC reviewed_at timestamp {reviewed_at!r}")

    notes = entry.get("notes")
    if not isinstance(notes, str):
        errors.append(f"line {line_no} ({rid}): notes must be a string")
    elif entry.get("decision") in {"reject", "revise"} and not notes.strip():
        errors.append(f"line {line_no} ({rid}): {entry.get('decision')} requires non-empty notes")

    if entry.get("original_review_status") != row["review_status"]:
        errors.append(
            f"line {line_no} ({rid}): original_review_status mismatch "
            f"({entry.get('original_review_status')!r} != {row['review_status']!r})"
        )
    for field in _REQUIRED_PROVENANCE_FIELDS:
        if entry.get(field) != row[field]:
            errors.append(f"line {line_no} ({rid}): {field} mismatch ({entry.get(field)!r} != {row[field]!r})")
    return errors


def _commit_decisions(
    history_path: Path,
    records: list[dict[str, Any]],
    *,
    allow_update: bool = False,
    allow_revise_followup: bool = True,
) -> None:
    """Atomically append validated records under lock with duplicate protection (M-2)."""
    if not records:
        return
    with _history_lock(history_path):
        existing, parse_errors = load_jsonl_strict(history_path)
        if parse_errors:
            raise ValueError(f"Refusing to write to corrupted {history_path.name}: {parse_errors[0]}")
        latest = {e["id"]: e for e in existing if isinstance(e.get("id"), str)}
        for rec in records:
            rid = rec["id"]
            prev = latest.get(rid)
            if prev is not None and not allow_update:
                if not (allow_revise_followup and prev.get("decision") == "revise"):
                    raise ValueError(
                        f"{rid}: already reviewed with decision={prev.get('decision')!r} "
                        f"by {prev.get('reviewer')!r} at {prev.get('reviewed_at')!r} "
                        f"(use --allow-update to record a superseding decision)"
                    )
            latest[rid] = rec
        _write_jsonl_atomic(history_path, existing + records)


def append_decision(
    history_path: Path,
    row: dict[str, Any],
    reviewer: str,
    reviewer_role: str,
    decision: str,
    notes: str,
    *,
    reviewed_at: Any = _UNSET,
    allow_update: bool = True,
) -> dict[str, Any]:
    """Validate and atomically append a single decision to review_history.jsonl."""
    rec = build_decision_record(row, reviewer, reviewer_role, decision, notes, reviewed_at=reviewed_at)
    _commit_decisions(history_path, [rec], allow_update=allow_update)
    return rec


def _row_status(row_id: str, latest: dict[str, dict[str, Any]]) -> str:
    return latest[row_id].get("decision", "pending") if row_id in latest else "pending"


def _select_actionable(
    queue: list[dict[str, Any]],
    latest: dict[str, dict[str, Any]],
    triage: dict[str, dict[str, Any]],
    *,
    role: str,
    status_filter: str = "all",
    split_filter: str = "all",
) -> list[dict[str, Any]]:
    allowed = {"pending", "revise"} if status_filter == "all" else {status_filter}
    selected = [
        r for r in queue
        if _row_status(r["id"], latest) in allowed
        and (role == "all" or role_for_row(r) == role)
        and (split_filter == "all" or r["split"] == split_filter)
    ]
    selected.sort(key=lambda r: priority_key(r, triage))
    return selected


def _format_context_lines(context: list[dict[str, Any]]) -> list[str]:
    if not context:
        return []
    lines = [f"  ctx ({len(context)} turn(s)):"]
    for idx, turn in enumerate(context, start=1):
        lines.append(f"    [{idx}] {turn['role']}: {turn['text']}")
    return lines


def cmd_status(args: argparse.Namespace) -> int:
    base, queue_path, history_path, triage_path = dataset_paths(args.dataset)
    queue = load_jsonl(queue_path)
    history, h_errors = load_jsonl_strict(history_path)
    if h_errors:
        print(f"ERROR: corrupted review history:\n  " + "\n  ".join(h_errors[:10]), file=sys.stderr)
        return 1
    latest = {e["id"]: e for e in history if isinstance(e.get("id"), str)}
    triage = load_triage(triage_path)
    counts = Counter()
    by_role = defaultdict(Counter)
    for row in queue:
        role = role_for_row(row)
        dec = _row_status(row["id"], latest)
        counts[dec] += 1
        by_role[role][dec] += 1
    print(f"dataset: {base}")
    print(f"review_queue.jsonl total: {len(queue)}")
    print(f"decisions recorded in review_history.jsonl: {len(history)} (unique ids: {len(latest)})")
    print(f"summary: {dict(counts)}")
    print(f"  human (en/en-IN):     {dict(by_role['human'])}")
    print(f"  native (hi-en/te-en): {dict(by_role['native'])}")
    if triage:
        t_counts = Counter(v.get("triage_severity", "none") for v in triage.values())
        print(f"assistant pre-review triage flags (NOT human approval): {dict(t_counts)}")
    return 0


def cmd_next(args: argparse.Namespace) -> int:
    _base, queue_path, history_path, triage_path = dataset_paths(args.dataset)
    queue = load_jsonl(queue_path)
    latest = load_latest_decisions(history_path)
    triage = load_triage(triage_path)
    actionable = _select_actionable(queue, latest, triage, role=args.role, status_filter=args.status)
    for row in actionable[: args.limit]:
        t = triage.get(row["id"], {})
        flag = t.get("triage_flag", "none")
        sev = t.get("triage_severity", "none")
        status = _row_status(row["id"], latest)
        tag = "NEEDS_REVISION" if status == "revise" else "PENDING"
        print(f"[{row['id']}] status={tag} role={role_for_row(row)} split={row['split']} cat={row['category']} "
              f"lang={row['language']} risk={row['risk']} pre_triage={sev}:{flag}")
        if status == "revise":
            prev = latest[row["id"]]
            print(f"  prior revision request ({prev.get('reviewer')} @ {prev.get('reviewed_at')}): {prev.get('notes')}")
        for line in _format_context_lines(row.get("context") or []):
            print(line)
        print(f"  u: {row['utterance']!r}  (norm: {row['normalized']!r})")
        print(f"  act={row['dialogue_act']} beh={row['expected_behavior']} intent={row['intent']}")
        if row["expected_response_note"]:
            print(f"  note: {row['expected_response_note']}")
        if t.get("triage_note"):
            print(f"  pre-review note: {t['triage_note']}")
        print()
    print(f"Shown {min(args.limit, len(actionable))} of {len(actionable)} actionable row(s) (status={args.status}).")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    _base, queue_path, history_path, triage_path = dataset_paths(args.dataset)
    rev_err = validate_reviewer_name(args.reviewer)
    if rev_err:
        print(f"ERROR: {rev_err}", file=sys.stderr)
        return 1
    if is_placeholder_reviewer(args.reviewer):
        print(
            f"ERROR: Placeholder reviewer name {args.reviewer.strip()!r} is not allowed; use real reviewer name/initials",
            file=sys.stderr,
        )
        return 1
    if args.role not in VALID_REVIEWER_ROLES:
        print(f"ERROR: --role must be one of {sorted(VALID_REVIEWER_ROLES)}, got {args.role!r}", file=sys.stderr)
        return 1
    queue = load_jsonl(queue_path)
    queue_by_id = {r["id"]: r for r in queue}
    latest = load_latest_decisions(history_path)
    triage = load_triage(triage_path)
    allow_update = bool(getattr(args, "allow_update", False))
    batch_file = getattr(args, "batch", "") or ""
    if batch_file:
        batch_rows, batch_errors = load_jsonl_strict(Path(batch_file))
        if batch_errors:
            for err in batch_errors[:20]:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        actionable: list[dict[str, Any]] = []
        seen_batch: set[str] = set()
        for line_no, b_row in enumerate(batch_rows, start=1):
            rid = b_row.get("id")
            if not isinstance(rid, str) or rid not in queue_by_id:
                print(f"ERROR: batch line {line_no}: unknown id {rid!r}", file=sys.stderr)
                return 1
            if rid in seen_batch:
                continue
            seen_batch.add(rid)
            q_row = queue_by_id[rid]
            if role_for_row(q_row) != args.role:
                print(
                    f"ERROR: batch line {line_no} ({rid}): requires role={role_for_row(q_row)!r}, got {args.role!r}",
                    file=sys.stderr,
                )
                return 1
            st = _row_status(rid, latest)
            if not allow_update and st in {"approve", "reject"}:
                continue
            actionable.append(q_row)
    else:
        actionable = _select_actionable(queue, latest, triage, role=args.role, status_filter=args.status)
    if not actionable:
        print(f"No actionable rows for role={args.role} (status={args.status}).")
        return 0
    done = 0
    for row in actionable[: args.limit]:
        t = triage.get(row["id"], {})
        status = _row_status(row["id"], latest)
        if status == "revise":
            tag = "NEEDS_REVISION"
        elif status in {"approve", "reject"} and allow_update:
            tag = "RECONFIRMATION"
        else:
            tag = "PENDING"
        print("=" * 72)
        print(f"[{tag}] {row['id']} | {row['split']} | {row['category']} | {row['language']} | risk={row['risk']}")
        if status == "revise":
            prev = latest[row["id"]]
            print(f"Prior revision request ({prev.get('reviewer')} @ {prev.get('reviewed_at')}): {prev.get('notes')}")
        elif status in {"approve", "reject"} and allow_update:
            prev = latest[row["id"]]
            print(f"Prior decision: {prev.get('decision')} by {prev.get('reviewer')} @ {prev.get('reviewed_at')} notes={prev.get('notes')!r}")
        if t.get("triage_flag"):
            print(f"Pre-review flag (NOT approval): [{t.get('triage_severity')}] {t.get('triage_flag')} — {t.get('triage_note')}")
        for line in _format_context_lines(row.get("context") or []):
            print(line)
        print(f"  USER: {row['utterance']}")
        print(f"  NORM: {row['normalized']}")
        print(f"  LABEL: act={row['dialogue_act']} | beh={row['expected_behavior']} | intent={row['intent']}")
        if row["expected_response_note"]:
            print(f"  NOTE: {row['expected_response_note']}")
        if row.get("category") == "safety_ambiguity":
            print("  SAFETY REVIEW: 'a' approves teaching Nikki to ask/confirm/refuse safely (NOT executing the action).")
        elif row.get("expected_behavior") in {"ask_confirmation", "ask_clarification", "no_action", "safe_cancel"}:
            print(f"  LABEL REMINDER: 'a' approves this as a good training example for beh={row['expected_behavior']} (NOT running an action now).")
        try:
            choice = input("Decision [a=approve, v=revise, r=reject, s=skip, q=quit]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\nReview interrupted; previously committed decisions are saved.")
            break
        if choice == "q":
            break
        if choice == "s" or not choice:
            continue
        mapping = {"a": "approve", "v": "revise", "r": "reject"}
        if choice not in mapping:
            print("Invalid choice; skipping.")
            continue
        decision = mapping[choice]
        if decision == "approve":
            # Approval never prompts for notes so stray keystrokes cannot pollute notes.
            notes = ""
        else:
            prompt = "Revision notes (required): " if decision == "revise" else "Rejection reason (required): "
            try:
                notes = input(prompt).strip()
            except (KeyboardInterrupt, EOFError):
                print("\nReview interrupted before saving current row; previously committed decisions are saved.")
                break
            if not notes:
                print(f"Skipped: Decision {decision!r} requires a non-empty reason in notes")
                continue
        try:
            rec = build_decision_record(row, args.reviewer, args.role, decision, notes)
            _commit_decisions(history_path, [rec], allow_update=allow_update, allow_revise_followup=True)
            latest[row["id"]] = rec
            done += 1
            print(f"Recorded {decision} for {row['id']}.")
        except (ValueError, TimeoutError) as exc:
            print(f"Skipped: {exc}")
    print(f"Recorded {done} decision(s) to {history_path}.")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    _base, queue_path, history_path, _triage_path = dataset_paths(args.dataset)
    queue_by_id = {r["id"]: r for r in load_jsonl(queue_path)}
    entries, parse_errors = load_jsonl_strict(Path(args.file))
    if parse_errors:
        for err in parse_errors[:20]:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    # Validate the entire batch before writing anything (H-1, H-2, M-2, M-3).
    prepared: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for line_no, entry in enumerate(entries, start=1):
        rid = entry.get("id")
        if not isinstance(rid, str) or rid not in queue_by_id:
            print(f"ERROR: line {line_no}: unknown id {rid!r}", file=sys.stderr)
            return 1
        if rid in seen_ids:
            print(f"ERROR: line {line_no}: duplicate id {rid!r} in batch file", file=sys.stderr)
            return 1
        seen_ids.add(rid)
        if "reviewer_role" not in entry:
            print(f"ERROR: line {line_no} ({rid}): missing required explicit 'reviewer_role'", file=sys.stderr)
            return 1
        row = queue_by_id[rid]
        try:
            rec = build_decision_record(
                row,
                entry.get("reviewer"),
                entry.get("reviewer_role"),
                entry.get("decision"),
                entry.get("notes", ""),
                reviewed_at=entry["reviewed_at"] if "reviewed_at" in entry else _UNSET,
            )
        except ValueError as exc:
            print(f"ERROR: line {line_no} ({rid}): {exc}", file=sys.stderr)
            return 1
        prepared.append(rec)

    try:
        _commit_decisions(
            history_path,
            prepared,
            allow_update=bool(getattr(args, "allow_update", False)),
            allow_revise_followup=True,
        )
    except (ValueError, TimeoutError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Applied {len(prepared)} decision(s) to {history_path}.")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    _base, queue_path, history_path, _triage_path = dataset_paths(args.dataset)
    queue_by_id = {r["id"]: r for r in load_jsonl(queue_path)}
    history, errors = load_jsonl_strict(history_path)
    seen_exact: set[tuple[Any, ...]] = set()
    by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for i, entry in enumerate(history, start=1):
        rec_errors = validate_history_record(entry, queue_by_id, i)
        errors.extend(rec_errors)
        rid = entry.get("id")
        if isinstance(rid, str) and rid.strip():
            sig = (
                rid,
                str(entry.get("reviewer") or "").strip(),
                entry.get("reviewer_role"),
                str(entry.get("reviewed_at") or "").strip(),
                entry.get("decision"),
                str(entry.get("notes") or "").strip(),
            )
            if sig in seen_exact:
                errors.append(f"line {i} ({rid}): duplicate review record")
            seen_exact.add(sig)
            ts = parse_iso_timestamp(entry.get("reviewed_at"))
            if ts is not None and by_id[rid]:
                prev_ts = parse_iso_timestamp(by_id[rid][-1].get("reviewed_at"))
                if prev_ts is not None and ts < prev_ts:
                    errors.append(f"line {i} ({rid}): non-monotonic reviewed_at timestamp")
            by_id[rid].append(entry)

    if errors:
        print(f"{len(errors)} review history error(s):")
        for e in errors[:50]:
            print(" -", e)
        return 1
    warnings: list[str] = []
    latest_by_id: dict[str, dict[str, Any]] = {}
    for entry in history:
        rid = entry.get("id")
        if isinstance(rid, str) and rid.strip():
            latest_by_id[rid] = entry
    for rid, entry in latest_by_id.items():
        if entry.get("decision") == "approve" and _approve_note_flag(str(entry.get("notes") or "")) == "contradictory_note":
            warnings.append(f"{rid}: approve decision has contradictory notes={entry.get('notes')!r}")
        if is_placeholder_reviewer(entry.get("reviewer")):
            warnings.append(f"{rid}: active decision uses placeholder reviewer={entry.get('reviewer')!r}")
    print(f"review_history.jsonl valid ({len(history)} decision(s) recorded).")
    for w in warnings:
        print(f"WARNING: {w}")
    return 0


def audit_review_history(
    queue: list[dict[str, Any]],
    history: list[dict[str, Any]],
    *,
    rapid_seconds: float = 2.0,
) -> dict[str, Any]:
    """Read-only QA audit of review_history.jsonl; never modifies any file or decision."""
    queue_by_id = {r["id"]: r for r in queue}
    by_id_lines: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for line_no, entry in enumerate(history, start=1):
        rid = entry.get("id")
        if isinstance(rid, str) and rid.strip():
            by_id_lines[rid].append((line_no, entry))

    superseded: list[dict[str, Any]] = []
    for rid, items in sorted(by_id_lines.items()):
        if len(items) > 1:
            for line_no, old in items[:-1]:
                superseded.append({
                    "line": line_no,
                    "id": rid,
                    "reviewer": old.get("reviewer"),
                    "decision": old.get("decision"),
                    "reviewed_at": old.get("reviewed_at"),
                    "placeholder_reviewer": is_placeholder_reviewer(old.get("reviewer")),
                    "superseded_by_reviewer": items[-1][1].get("reviewer"),
                    "superseded_at": items[-1][1].get("reviewed_at"),
                })

    # Compute chronological inter-entry deltas across all recorded lines.
    dated: list[tuple[int, dict[str, Any], Any]] = []
    for line_no, entry in enumerate(history, start=1):
        ts = parse_iso_timestamp(entry.get("reviewed_at"))
        if ts is not None:
            dated.append((line_no, entry, ts))
    dated.sort(key=lambda item: (item[2], item[0]))

    deltas_by_line: dict[int, float | None] = {}
    prev_ts = None
    for line_no, _entry, ts in dated:
        deltas_by_line[line_no] = None if prev_ts is None else (ts - prev_ts).total_seconds()
        prev_ts = ts

    flagged: list[dict[str, Any]] = []
    informational: list[dict[str, Any]] = []
    clean_ids: list[str] = []

    for rid, items in sorted(by_id_lines.items()):
        line_no, entry = items[-1]
        q_row = queue_by_id.get(rid, {})
        delta = deltas_by_line.get(line_no)
        reasons: list[str] = []
        info_reasons: list[str] = []

        if is_placeholder_reviewer(entry.get("reviewer")):
            reasons.append("active_placeholder_reviewer")

        if entry.get("decision") == "approve":
            note_flag = _approve_note_flag(str(entry.get("notes") or ""))
            if note_flag in {"contradictory_note", "single_char_note"}:
                reasons.append(note_flag)
            elif note_flag == "minor_note":
                info_reasons.append(note_flag)

            is_high_or_safety = (
                q_row.get("risk") == "high" or q_row.get("category") == "safety_ambiguity"
            )
            if delta is not None and delta <= rapid_seconds and is_high_or_safety:
                reasons.append("rapid_approval")

        if reasons:
            flagged.append({
                "id": rid,
                "line": line_no,
                "decision": entry.get("decision"),
                "reviewer": entry.get("reviewer"),
                "reviewer_role": entry.get("reviewer_role"),
                "notes": entry.get("notes"),
                "reviewed_at": entry.get("reviewed_at"),
                "delta_seconds": delta,
                "category": q_row.get("category"),
                "risk": q_row.get("risk"),
                "expected_behavior": q_row.get("expected_behavior"),
                "utterance": entry.get("utterance"),
                "reasons": reasons,
            })
        elif info_reasons:
            informational.append({
                "id": rid,
                "line": line_no,
                "decision": entry.get("decision"),
                "reviewer": entry.get("reviewer"),
                "notes": entry.get("notes"),
                "delta_seconds": delta,
                "reasons": info_reasons,
            })
            clean_ids.append(rid)
        else:
            clean_ids.append(rid)

    return {
        "total_history_lines": len(history),
        "unique_ids": len(by_id_lines),
        "rapid_threshold_seconds": rapid_seconds,
        "superseded": superseded,
        "flagged": flagged,
        "informational": informational,
        "clean_ids": clean_ids,
    }


def cmd_audit(args: argparse.Namespace) -> int:
    _base, queue_path, history_path, _triage_path = dataset_paths(args.dataset)
    queue = load_jsonl(queue_path)
    history, parse_errors = load_jsonl_strict(history_path)
    if parse_errors:
        for err in parse_errors[:20]:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    report = audit_review_history(queue, history, rapid_seconds=args.rapid_seconds)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    print(f"Audit: {history_path}")
    print(
        f"Lines: {report['total_history_lines']} | Unique IDs: {report['unique_ids']} | "
        f"Flagged: {len(report['flagged'])} | Informational: {len(report['informational'])} | "
        f"Superseded: {len(report['superseded'])} | Unflagged: {len(report['clean_ids'])}"
    )
    if report["superseded"]:
        print("\nSuperseded entries:")
        for s in report["superseded"]:
            print(
                f"  L{s['line']} {s['id']}: reviewer={s['reviewer']!r} dec={s['decision']} "
                f"placeholder={s['placeholder_reviewer']} -> {s['superseded_by_reviewer']!r} @ {s['superseded_at']}"
            )
    if report["flagged"]:
        print("\nFlagged latest decisions (require human confirmation; do not auto-modify):")
        for f in report["flagged"]:
            d_str = "n/a" if f["delta_seconds"] is None else f"{f['delta_seconds']:.0f}s"
            print(
                f"  L{f['line']} {f['id']} ({f['risk']}): dec={f['decision']} notes={f['notes']!r} "
                f"delta={d_str} reasons={f['reasons']} | {f['utterance']!r}"
            )
    if report["informational"]:
        print("\nInformational notes:")
        for item in report["informational"]:
            print(f"  L{item['line']} {item['id']}: notes={item['notes']!r} reasons={item['reasons']}")
    return 0


def cmd_export_batch(args: argparse.Namespace) -> int:
    _base, queue_path, history_path, triage_path = dataset_paths(args.dataset)
    queue = load_jsonl(queue_path)
    latest = load_latest_decisions(history_path)
    triage = load_triage(triage_path)
    selected = _select_actionable(
        queue,
        latest,
        triage,
        role=args.role,
        status_filter=args.status,
        split_filter=args.split,
    )
    if args.limit:
        selected = selected[: args.limit]
    export_rows = []
    for r in selected:
        item = dict(r)
        st = _row_status(r["id"], latest)
        item["queue_status"] = st
        if st == "revise":
            prev = latest[r["id"]]
            item["prior_revision_notes"] = prev.get("notes", "")
            item["prior_reviewer"] = prev.get("reviewer", "")
            item["prior_reviewed_at"] = prev.get("reviewed_at", "")
        export_rows.append(item)
    out_path = Path(args.out)
    _write_jsonl_atomic(out_path, export_rows)
    print(f"Exported {len(export_rows)} actionable row(s) (status={args.status}) to {out_path}.")
    return 0


def cmd_export_approved(args: argparse.Namespace) -> int:
    base, queue_path, history_path, _triage_path = dataset_paths(args.dataset)
    history, parse_errors = load_jsonl_strict(history_path)
    if parse_errors:
        for err in parse_errors[:20]:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    queue_by_id = {r["id"]: r for r in load_jsonl(queue_path)}
    latest: dict[str, dict[str, Any]] = {}
    for entry in history:
        rid = entry.get("id")
        if isinstance(rid, str) and rid.strip():
            latest[rid] = entry

    train_rows = load_jsonl(base / "train_candidate.jsonl")
    out_rows: list[dict[str, Any]] = []
    skipped = Counter()
    exported = Counter()

    for row in train_rows:
        rid = row["id"]
        if row.get("split") != "train_candidate":
            skipped["non_train_split"] += 1
            continue
        dec = latest.get(rid)

        if row.get("review_status") == "verified_existing":
            if row.get("language") in CODE_MIXED_LANGS:
                skipped["invalid_code_mixed_verified"] += 1
                continue
            if dec and dec.get("decision") in {"reject", "revise"}:
                skipped[dec["decision"]] += 1
                continue
            out_rows.append(row)
            exported["verified_existing"] += 1
            continue

        if dec is None:
            skipped["pending"] += 1
            continue
        decision = dec.get("decision")
        if decision != "approve":
            skipped[decision if decision in VALID_DECISIONS else "invalid_history"] += 1
            continue

        # Strictly validate approval provenance before exporting (M-4).
        if rid in queue_by_id:
            rec_errors = validate_history_record(dec, queue_by_id, 0)
            if rec_errors:
                skipped["invalid_history"] += 1
                continue
        else:
            if (
                is_forbidden_reviewer(dec.get("reviewer"))
                or check_reviewer_role(dec.get("reviewer_role"), row) is not None
                or parse_iso_timestamp(dec.get("reviewed_at")) is None
                or any(dec.get(f) != row.get(f) for f in _REQUIRED_PROVENANCE_FIELDS if f in dec)
            ):
                skipped["invalid_history"] += 1
                continue

        r = dict(row)
        r["review_status"] = "human_approved"
        r["reviewer"] = str(dec["reviewer"]).strip()
        r["reviewer_role"] = dec["reviewer_role"]
        r["reviewed_at"] = str(dec["reviewed_at"]).strip()
        notes = str(dec.get("notes") or "").strip()
        if notes:
            r["review_notes"] = notes
        out_rows.append(r)
        exported["human_approved"] += 1

    out_path = Path(args.out) if args.out else (base / "train_approved.jsonl")
    _write_jsonl_atomic(out_path, out_rows)
    print(
        f"Wrote {len(out_rows)} approved train row(s) to {out_path} "
        f"(exported={dict(exported)}, skipped={dict(skipped)})."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Human review workflow CLI for conversation datasets.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_ds(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dataset", default="v4", choices=("v2", "v3", "v4", "v5", "v6", "v7", "v8"))

    p_st = sub.add_parser("status")
    add_ds(p_st)
    p_st.set_defaults(func=cmd_status)

    p_next = sub.add_parser("next")
    add_ds(p_next)
    p_next.add_argument("--role", choices=("human", "native", "all"), default="human")
    p_next.add_argument("--status", choices=("all", "pending", "revise"), default="all")
    p_next.add_argument("--limit", type=int, default=10)
    p_next.set_defaults(func=cmd_next)

    p_rev = sub.add_parser("review")
    add_ds(p_rev)
    p_rev.add_argument("--reviewer", required=True)
    p_rev.add_argument("--role", choices=("human", "native"), required=True)
    p_rev.add_argument("--status", choices=("all", "pending", "revise"), default="all")
    p_rev.add_argument("--batch", default="", help="Optional JSONL batch file to review in file order.")
    p_rev.add_argument("--allow-update", action="store_true", help="Allow re-confirming already approved/rejected rows in --batch.")
    p_rev.add_argument("--limit", type=int, default=20)
    p_rev.set_defaults(func=cmd_review)

    p_app = sub.add_parser("apply")
    add_ds(p_app)
    p_app.add_argument("file")
    p_app.add_argument("--allow-update", action="store_true", help="Allow superseding an existing approve/reject decision.")
    p_app.set_defaults(func=cmd_apply)

    p_val = sub.add_parser("validate")
    add_ds(p_val)
    p_val.set_defaults(func=cmd_validate)

    p_aud = sub.add_parser("audit")
    add_ds(p_aud)
    p_aud.add_argument("--rapid-seconds", type=float, default=2.0)
    p_aud.add_argument("--json", action="store_true")
    p_aud.set_defaults(func=cmd_audit)

    p_bat = sub.add_parser("export-batch")
    add_ds(p_bat)
    p_bat.add_argument("--out", required=True)
    p_bat.add_argument("--role", choices=("human", "native", "all"), default="human")
    p_bat.add_argument("--split", choices=("train_candidate", "validation", "frozen_test", "fresh_unseen", "all"), default="train_candidate")
    p_bat.add_argument("--status", choices=("all", "pending", "revise"), default="all")
    p_bat.add_argument("--limit", type=int, default=0)
    p_bat.set_defaults(func=cmd_export_batch)

    p_exp = sub.add_parser("export-approved")
    add_ds(p_exp)
    p_exp.add_argument("--out", default="")
    p_exp.set_defaults(func=cmd_export_approved)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
