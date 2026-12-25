"""Build and validate datasets/conversation_intelligence/v6 from v5.

Fixes the confirmed context defect on `ci-v4-0045` (ev-04: missing Nikki reply between
two consecutive user turns in scripts/conversation_dataset_seed.py:20-24) by inserting
an appropriate Nikki reply turn and resetting `ci-v4-0045` to `pending_human_review`
so a genuine human reviewer re-approves the corrected example.

Leaves v1/, v2/, v3/, v4/, v5/, validation/frozen_test/fresh_unseen content, and all
3 legacy frozen evaluation files completely untouched. Never fabricates human approvals.

Also exports 3 clean review batches under v6/pilots/:
  - v6_remaining_human_63.jsonl   (61 en + 2 en-IN, --role human)
  - v6_reconfirm_0045_fixed.jsonl (1 fixed row, --role human --allow-update)
  - v6_remaining_native_18.jsonl  (10 hi-en + 8 te-en, --role native)

    python scripts/conversation_dataset_v6.py build
    python scripts/conversation_dataset_v6.py check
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

V5 = ROOT / "datasets" / "conversation_intelligence" / "v5"
V6 = ROOT / "datasets" / "conversation_intelligence" / "v6"
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"

COPY_FILES = (
    "deferred_issues.jsonl",
    "excluded_pending_review.jsonl",
    "fresh_unseen.jsonl",
    "frozen_test.jsonl",
    "intent_seed_catalog.jsonl",
    "review_history.jsonl",
    "validation.jsonl",
)

EV04_FIX_ID = "ci-v4-0045"
EV04_FIXED_CONTEXT = [
    {"role": "user", "text": "i've been staring at this bug for two hours"},
    {"role": "user", "text": "i think i need a break"},
    {"role": "nikki", "text": "Two hours on one bug is a lot — taking a short break sounds like a good idea."},
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build() -> int:
    # Fail closed if v5 manifest is modified.
    v5_manifest = json.loads((V5 / "MANIFEST.json").read_text(encoding="utf-8"))
    for fname, digest in v5_manifest["sha256"].items():
        if sha256_file(V5 / fname) != digest:
            print(f"ERROR: v5/{fname} SHA-256 mismatch!", file=sys.stderr)
            return 1

    V6.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for fname in COPY_FILES:
        src = V5 / fname
        dst = V6 / fname
        shutil.copy2(src, dst)
        hashes[fname] = sha256_file(dst)

    # Fix ev-04 context on ci-v4-0045 in train_candidate.jsonl & review_queue.jsonl; reset status to pending_human_review.
    tc_rows = cdr.load_jsonl(V5 / "train_candidate.jsonl")
    fixed_found = False
    for r in tc_rows:
        if r["id"] == EV04_FIX_ID:
            r["context"] = [dict(t) for t in EV04_FIXED_CONTEXT]
            r["review_status"] = "pending_human_review"
            r["context_fix_note"] = (
                "v6: Added missing Nikki reply before user acknowledgement ('yeah you're right'); "
                "requires fresh human re-approval before entering train_approved.jsonl."
            )
            fixed_found = True
    if not fixed_found:
        print(f"ERROR: {EV04_FIX_ID} not found in v5/train_candidate.jsonl", file=sys.stderr)
        return 1
    cdr._write_jsonl_atomic(V6 / "train_candidate.jsonl", tc_rows)
    hashes["train_candidate.jsonl"] = sha256_file(V6 / "train_candidate.jsonl")

    rq_rows = cdr.load_jsonl(V5 / "review_queue.jsonl")
    for r in rq_rows:
        if r["id"] == EV04_FIX_ID:
            r["context"] = [dict(t) for t in EV04_FIXED_CONTEXT]
            r["review_status"] = "pending_human_review"
            r["expected_response_note"] = (
                "v6 context fix: Nikki turn added before acknowledgement; re-confirm with human review."
            )
    cdr._write_jsonl_atomic(V6 / "review_queue.jsonl", rq_rows)
    hashes["review_queue.jsonl"] = sha256_file(V6 / "review_queue.jsonl")

    # Exclude ci-v4-0045 from train_approved.jsonl until re-approved after its context change!
    ta_rows = [r for r in cdr.load_jsonl(V5 / "train_approved.jsonl") if r["id"] != EV04_FIX_ID]
    cdr._write_jsonl_atomic(V6 / "train_approved.jsonl", ta_rows)
    hashes["train_approved.jsonl"] = sha256_file(V6 / "train_approved.jsonl")

    # Export clean, role-separated review batches (0 fabricated decisions).
    history = cdr.load_jsonl(V6 / "review_history.jsonl")
    latest = {h["id"]: h for h in history if isinstance(h.get("id"), str)}
    q_by_id = {r["id"]: r for r in rq_rows}
    pending_human: list[dict] = []
    pending_native: list[dict] = []
    for r in tc_rows:
        if r["id"] == EV04_FIX_ID or r["review_status"] == "verified_existing":
            continue
        if r["id"] in latest:
            continue
        if r["language"] in dc.CODE_MIXED_LANGS:
            pending_native.append(q_by_id[r["id"]])
        else:
            pending_human.append(q_by_id[r["id"]])

    # Order en-IN first inside pending_human so Indian-English coverage is reviewed first.
    pending_human.sort(key=lambda r: (0 if r["language"] == "en-IN" else 1, dc.coarse_label(r), r["category"], r["id"]))
    pending_native.sort(key=lambda r: (r["language"], dc.coarse_label(r), r["id"]))

    pilots_dir = V6 / "pilots"
    pilots_dir.mkdir(parents=True, exist_ok=True)
    cdr._write_jsonl_atomic(pilots_dir / "v6_remaining_human_63.jsonl", pending_human)
    cdr._write_jsonl_atomic(pilots_dir / "v6_reconfirm_0045_fixed.jsonl", [q_by_id[EV04_FIX_ID]])
    cdr._write_jsonl_atomic(pilots_dir / "v6_remaining_native_18.jsonl", pending_native)

    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    legacy_hashes = {rel: sha256_file(ROOT / rel) for rel in frozen["files"]}
    class_counts = Counter(dc.coarse_label(r) for r in ta_rows)
    lang_counts = Counter(r.get("language", "unknown") for r in ta_rows)

    manifest = {
        "dataset": "nikki-conversation-intelligence",
        "version": "v6",
        "derived_from": "v5",
        "built_by": "scripts/conversation_dataset_v6.py build",
        "purpose": (
            "Fixes ev-04 context defect on ci-v4-0045 (adds missing Nikki reply, resets to pending_human_review "
            "and holds it out of train_approved.jsonl until re-approved) and prepares role-separated review batches "
            "for the remaining 81 pending train_candidate rows (63 en/en-IN + 18 hi-en/te-en native)."
        ),
        "scope": "en_and_en_IN_only_pending_native_review",
        "counts": {
            "excluded_pending_review": len(cdr.load_jsonl(V6 / "excluded_pending_review.jsonl")),
            "fresh_unseen": len(cdr.load_jsonl(V6 / "fresh_unseen.jsonl")),
            "frozen_test": len(cdr.load_jsonl(V6 / "frozen_test.jsonl")),
            "train_candidate": len(tc_rows),
            "validation": len(cdr.load_jsonl(V6 / "validation.jsonl")),
        },
        "extra_counts": {
            "train_approved": len(ta_rows),
            "train_approved_by_language": dict(lang_counts),
            "train_approved_by_coarse_class": {cls: class_counts[cls] for cls in dc.COARSE_CLASSES},
            "held_out_for_reconfirmation": [EV04_FIX_ID],
            "remaining_pending_human": len(pending_human),
            "remaining_pending_native": len(pending_native),
        },
        "sha256": hashes,
        "legacy_frozen_evaluation": {
            "files": legacy_hashes,
            "unchanged_since_freeze": legacy_hashes == frozen["files"],
        },
        "review_policy": (
            "Modified rows (ci-v4-0045) never inherit prior approvals; all 32 hi-en/te-en rows remain "
            "pending_native_speaker_review."
        ),
    }
    (V6 / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"version": "v6", "extra_counts": manifest["extra_counts"]}, indent=2))
    return 0


def check() -> int:
    errors: list[str] = []
    # Confirm v5 untouched.
    v5_m = json.loads((V5 / "MANIFEST.json").read_text(encoding="utf-8"))
    for fname, digest in v5_m["sha256"].items():
        if sha256_file(V5 / fname) != digest:
            errors.append(f"v5/{fname} modified!")

    # Confirm eval splits identical to v5.
    for fname in ("validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl"):
        if sha256_file(V6 / fname) != sha256_file(V5 / fname):
            errors.append(f"v6/{fname} differs from v5/{fname}!")

    # Confirm ci-v4-0045 is NOT in train_approved and has the fixed Nikki turn in train_candidate.
    ta = cdr.load_jsonl(V6 / "train_approved.jsonl")
    if any(r["id"] == EV04_FIX_ID for r in ta):
        errors.append(f"{EV04_FIX_ID} must not stay in v6/train_approved.jsonl before re-approval!")
    tc = {r["id"]: r for r in cdr.load_jsonl(V6 / "train_candidate.jsonl")}
    ctx_45 = tc[EV04_FIX_ID]["context"]
    if not any(t.get("role") == "nikki" for t in ctx_45):
        errors.append(f"{EV04_FIX_ID} missing Nikki turn in v6 context!")
    if any(r.get("language") in dc.CODE_MIXED_LANGS for r in ta):
        errors.append("Unexpected code-mixed row in v6/train_approved.jsonl!")

    status = dc.verify_dataset_gates(V6)
    errors.extend(status["errors"])
    print(json.dumps(status, indent=2))
    if errors:
        print(f"\n{len(errors)} error(s):", *errors, sep="\n - ")
        return 1
    print("\nv6 dataset checks passed (TRAINING GATE: READY)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build/check immutable v6 dataset snapshot.")
    parser.add_argument("cmd", choices=("build", "check"))
    args = parser.parse_args()
    return build() if args.cmd == "build" else check()


if __name__ == "__main__":
    sys.exit(main())
