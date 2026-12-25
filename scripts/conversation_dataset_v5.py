"""Build and validate datasets/conversation_intelligence/v5 from v4 + human review history.

Leaves v1/, v2/, v3/, v4/, validation/frozen_test/fresh_unseen content, and all 3 legacy
frozen evaluation files completely untouched. Promotes ONLY verified_existing and
genuinely human_approved en/en-IN rows (from v4/review_history.jsonl) into
v5/train_approved.jsonl. All 32 hi-en/te-en rows remain pending_native_speaker_review.

    python scripts/conversation_dataset_v5.py build
    python scripts/conversation_dataset_v5.py check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import conversation_dataset_review as cdr  # noqa: E402
import dialogue_classifier as dc  # noqa: E402

V4 = ROOT / "datasets" / "conversation_intelligence" / "v4"
V5 = ROOT / "datasets" / "conversation_intelligence" / "v5"
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"

COPY_FILES = (
    "deferred_issues.jsonl",
    "excluded_pending_review.jsonl",
    "fresh_unseen.jsonl",
    "frozen_test.jsonl",
    "intent_seed_catalog.jsonl",
    "review_history.jsonl",
    "review_queue.jsonl",
    "train_candidate.jsonl",
    "validation.jsonl",
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build() -> int:
    # Fail closed if v4 manifest or review history is invalid.
    v4_manifest = json.loads((V4 / "MANIFEST.json").read_text(encoding="utf-8"))
    for fname, digest in v4_manifest["sha256"].items():
        if sha256_file(V4 / fname) != digest:
            print(f"ERROR: v4/{fname} SHA-256 mismatch!", file=sys.stderr)
            return 1

    queue_by_id = {r["id"]: r for r in cdr.load_jsonl(V4 / "review_queue.jsonl")}
    history, parse_errors = cdr.load_jsonl_strict(V4 / "review_history.jsonl")
    if parse_errors:
        print(f"ERROR: v4/review_history.jsonl invalid: {parse_errors[0]}", file=sys.stderr)
        return 1

    latest: dict[str, dict] = {}
    for line_no, entry in enumerate(history, start=1):
        rec_errors = cdr.validate_history_record(entry, queue_by_id, line_no)
        if rec_errors:
            print(f"ERROR: {rec_errors[0]}", file=sys.stderr)
            return 1
        latest[entry["id"]] = entry

    V5.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for fname in COPY_FILES:
        src = V4 / fname
        dst = V5 / fname
        shutil.copy2(src, dst)
        hashes[fname] = sha256_file(dst)

    # Export strictly approved train_candidate rows (never hi-en/te-en without native role).
    train_rows = cdr.load_jsonl(V5 / "train_candidate.jsonl")
    approved_rows: list[dict] = []
    exported = Counter()
    skipped = Counter()

    for row in train_rows:
        rid = row["id"]
        if row.get("split") != "train_candidate":
            skipped["non_train_split"] += 1
            continue
        dec = latest.get(rid)
        if row.get("review_status") == "verified_existing":
            if row.get("language") in dc.CODE_MIXED_LANGS:
                skipped["invalid_code_mixed_verified"] += 1
                continue
            if dec and dec.get("decision") in {"reject", "revise"}:
                skipped[dec["decision"]] += 1
                continue
            approved_rows.append(row)
            exported["verified_existing"] += 1
            continue
        if dec is None:
            skipped["pending"] += 1
            continue
        decision = dec.get("decision")
        if decision != "approve":
            skipped[decision if decision in cdr.VALID_DECISIONS else "invalid_history"] += 1
            continue
        if rid in queue_by_id and cdr.validate_history_record(dec, queue_by_id, 0):
            skipped["invalid_history"] += 1
            continue
        out_row = dict(row)
        out_row["review_status"] = "human_approved"
        out_row["reviewer"] = str(dec["reviewer"]).strip()
        out_row["reviewer_role"] = dec["reviewer_role"]
        out_row["reviewed_at"] = str(dec["reviewed_at"]).strip()
        notes = str(dec.get("notes") or "").strip()
        if notes:
            out_row["review_notes"] = notes
        approved_rows.append(out_row)
        exported["human_approved"] += 1

    cdr._write_jsonl_atomic(V5 / "train_approved.jsonl", approved_rows)
    hashes["train_approved.jsonl"] = sha256_file(V5 / "train_approved.jsonl")

    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    legacy_hashes = {rel: sha256_file(ROOT / rel) for rel in frozen["files"]}
    class_counts = Counter(dc.coarse_label(r) for r in approved_rows)
    lang_counts = Counter(r.get("language", "unknown") for r in approved_rows)

    manifest = {
        "dataset": "nikki-conversation-intelligence",
        "version": "v5",
        "derived_from": "v4",
        "built_by": "scripts/conversation_dataset_v5.py build",
        "purpose": (
            "Immutable snapshot promoting genuinely human-approved en/en-IN rows from "
            "v4/review_history.jsonl while leaving v4/ untouched. Zero synthetic approvals; "
            "all 32 hi-en/te-en rows remain pending_native_speaker_review."
        ),
        "scope": "en_and_en_IN_only_pending_native_review",
        "counts": {
            "excluded_pending_review": len(cdr.load_jsonl(V5 / "excluded_pending_review.jsonl")),
            "fresh_unseen": len(cdr.load_jsonl(V5 / "fresh_unseen.jsonl")),
            "frozen_test": len(cdr.load_jsonl(V5 / "frozen_test.jsonl")),
            "train_candidate": len(train_rows),
            "validation": len(cdr.load_jsonl(V5 / "validation.jsonl")),
        },
        "extra_counts": {
            "train_approved": len(approved_rows),
            "train_approved_by_status": dict(exported),
            "train_approved_by_language": dict(lang_counts),
            "train_approved_by_coarse_class": {cls: class_counts[cls] for cls in dc.COARSE_CLASSES},
            "skipped": dict(skipped),
            "review_queue": len(queue_by_id),
            "review_history_lines": len(history),
            "review_history_unique_ids": len(latest),
        },
        "known_audit_notes": {
            "context_defect_flagged": ["ci-v4-0045"],
            "rapid_approval_flags": ["ci-v4-0251", "ci-v4-0254", "ci-v4-0255", "ci-v4-0299"],
        },
        "sha256": hashes,
        "legacy_frozen_evaluation": {
            "files": legacy_hashes,
            "unchanged_since_freeze": legacy_hashes == frozen["files"],
        },
        "review_policy": (
            "Only verified_existing and genuinely human_approved en/en-IN rows promoted. "
            "All 32 hi-en/te-en rows remain pending_native_speaker_review."
        ),
    }
    (V5 / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"version": "v5", "extra_counts": manifest["extra_counts"]}, indent=2))
    return 0


def check() -> int:
    errors: list[str] = []
    # Confirm v4 completely untouched.
    v4_m = json.loads((V4 / "MANIFEST.json").read_text(encoding="utf-8"))
    for fname, digest in v4_m["sha256"].items():
        if sha256_file(V4 / fname) != digest:
            errors.append(f"v4/{fname} modified!")

    # Confirm eval splits identical to v4.
    for fname in ("validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl"):
        if sha256_file(V5 / fname) != sha256_file(V4 / fname):
            errors.append(f"v5/{fname} differs from v4/{fname}!")

    # Confirm 0 hi-en/te-en in train_approved.
    ta = cdr.load_jsonl(V5 / "train_approved.jsonl")
    cm = [r["id"] for r in ta if r.get("language") in dc.CODE_MIXED_LANGS]
    if cm:
        errors.append(f"Code-mixed rows unexpectedly in train_approved: {cm}")

    status = dc.verify_dataset_gates(V5)
    errors.extend(status["errors"])

    print(json.dumps(status, indent=2))
    if errors:
        print(f"\n{len(errors)} error(s):", *errors, sep="\n - ")
        return 1
    print("\nv5 dataset checks passed (TRAINING GATE: READY)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build/check immutable v5 approved dataset snapshot.")
    parser.add_argument("cmd", choices=("build", "check"))
    args = parser.parse_args()
    return build() if args.cmd == "build" else check()


if __name__ == "__main__":
    sys.exit(main())
