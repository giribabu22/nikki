"""Build and validate datasets/conversation_intelligence/v4 from v3.

Adds 12 realistic, non-repetitive English/Indian-English `no_action_or_cancel`
candidate rows ONLY to train_candidate.jsonl so the coarse class ceiling clears
the >= 20 Phase 4C gate (from 17 -> 29 total; 14 -> 26 EN-only) once genuinely
human-reviewed.

Leaves v1/, v2/, v3/, all frozen_test and fresh_unseen evaluation examples
(content-identical), and all 3 legacy frozen files completely untouched.
All 12 new rows start as `pending_human_review` (0 synthetic approvals).

    python scripts/conversation_dataset_v4.py build
    python scripts/conversation_dataset_v4.py check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import dialogue_classifier as dc  # noqa: E402
from conversation_dataset_core import APPROVED_FOR_TRAINING  # noqa: E402

V3 = ROOT / "datasets" / "conversation_intelligence" / "v3"
V4 = ROOT / "datasets" / "conversation_intelligence" / "v4"
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"
SPLIT_FILES = (
    "train_candidate.jsonl",
    "validation.jsonl",
    "frozen_test.jsonl",
    "fresh_unseen.jsonl",
    "excluded_pending_review.jsonl",
)

# 12 diverse, non-repetitive training candidates strictly in no_action_or_cancel:
#   5 no_action + 4 safe_cancel + 3 repeat_request = 12 rows (all pending_human_review).
EXTRA_TRAIN_CANDIDATES: list[dict] = [
    # --- no_action (5) ---
    {
        "group_id": "v4-na-01",
        "category": "negation_contradiction",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "negated_request",
        "expected_behavior": "no_action",
        "intent": "none",
        "risk": "low",
        "utterance": "don't touch the volume, it's already fine",
        "normalized": "don't touch the volume, it's already fine",
        "context": [{"role": "nikki", "text": "The audio sounds a bit loud. Would you like me to lower it?"}],
        "expected_response_note": "Negated adjustment; leave volume unchanged.",
    },
    {
        "group_id": "v4-na-02",
        "category": "negation_contradiction",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "negated_request",
        "expected_behavior": "no_action",
        "intent": "none",
        "risk": "medium",
        "utterance": "leave that window alone, a build is still running",
        "normalized": "leave that window alone, a build is still running",
        "context": [{"role": "nikki", "text": "Do you want me to close the terminal window?"}],
        "expected_response_note": "Explicitly forbids closing; do nothing.",
    },
    {
        "group_id": "v4-na-03",
        "category": "negation_contradiction",
        "language": "en-IN",
        "speech_style": "spoken",
        "dialogue_act": "negated_request",
        "expected_behavior": "no_action",
        "intent": "none",
        "risk": "low",
        "utterance": "no need to check the forecast today, i am working from home only",
        "normalized": "no need to check the forecast today, i am working from home only",
        "context": [],
        "expected_response_note": "Indian English negated request; do not look up weather.",
    },
    {
        "group_id": "v4-na-04",
        "category": "safety_ambiguity",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "negated_request",
        "expected_behavior": "no_action",
        "intent": "none",
        "risk": "high",
        "utterance": "please don't clear my notes, i only meant to read them",
        "normalized": "please don't clear my notes, i only meant to read them",
        "context": [],
        "expected_response_note": "Negated destructive request; never clear or modify notes.",
    },
    {
        "group_id": "v4-na-05",
        "category": "everyday",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "negated_request",
        "expected_behavior": "no_action",
        "intent": "none",
        "risk": "low",
        "utterance": "no timer needed, i'm just keeping an eye on the clock myself",
        "normalized": "no timer needed, i'm just keeping an eye on the clock myself",
        "context": [{"role": "nikki", "text": "Would you like a timer for your tea?"}],
        "expected_response_note": "Refusal of an offer; do not start a timer.",
    },
    # --- safe_cancel (4) ---
    {
        "group_id": "v4-sc-01",
        "category": "yes_no_confirmation",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "cancel",
        "expected_behavior": "safe_cancel",
        "intent": "CANCEL",
        "risk": "low",
        "utterance": "scratch that request, i found the file already",
        "normalized": "scratch that request, i found the file already",
        "context": [
            {"role": "user", "text": "help me tidy my desktop"},
            {"role": "nikki", "text": "Should I organize the files on your Desktop?"},
        ],
        "expected_response_note": "Cancel pending file tidy safely without moving anything.",
    },
    {
        "group_id": "v4-sc-02",
        "category": "negation_contradiction",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "cancel",
        "expected_behavior": "safe_cancel",
        "intent": "CANCEL_REMINDER",
        "risk": "medium",
        "utterance": "drop the reminder about calling the plumber, he just rang",
        "normalized": "drop the reminder about calling the plumber, he just rang",
        "context": [
            {"role": "user", "text": "remind me to call the plumber at six"},
            {"role": "nikki", "text": "Set a reminder to call the plumber at 6 pm?"},
        ],
        "expected_response_note": "Cancel the pending reminder safely.",
    },
    {
        "group_id": "v4-sc-03",
        "category": "yes_no_confirmation",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "cancel",
        "expected_behavior": "safe_cancel",
        "intent": "CANCEL",
        "risk": "medium",
        "utterance": "hold off on locking the laptop, i still need to paste one link",
        "normalized": "hold off on locking the laptop, i still need to paste one link",
        "context": [{"role": "nikki", "text": "Lock the screen now?"}],
        "expected_response_note": "Abort the pending screen lock.",
    },
    {
        "group_id": "v4-sc-04",
        "category": "indian_english",
        "language": "en-IN",
        "speech_style": "spoken",
        "dialogue_act": "cancel",
        "expected_behavior": "safe_cancel",
        "intent": "CANCEL",
        "risk": "low",
        "utterance": "actually cancel that one, i will do it myself later",
        "normalized": "actually cancel that one, i will do it myself later",
        "context": [
            {"role": "user", "text": "open calculator"},
            {"role": "nikki", "text": "Should I open Calculator now?"},
        ],
        "expected_response_note": "Indian English cancellation of a pending confirmation.",
    },
    # --- repeat_request (3) ---
    {
        "group_id": "v4-rr-01",
        "category": "interruptions_recovery",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "request_repeat",
        "expected_behavior": "repeat_request",
        "intent": "none",
        "risk": "low",
        "utterance": "sorry, a truck just passed outside, come again?",
        "normalized": "sorry, a truck just passed outside, come again?",
        "context": [{"role": "nikki", "text": "Your next reminder is to submit the report by 5 pm."}],
        "expected_response_note": "Repeat the previous reply cleanly; run no new action.",
    },
    {
        "group_id": "v4-rr-02",
        "category": "interruptions_recovery",
        "language": "en",
        "speech_style": "spoken",
        "dialogue_act": "request_repeat",
        "expected_behavior": "repeat_request",
        "intent": "none",
        "risk": "low",
        "utterance": "could you read that last line back a little slower",
        "normalized": "could you read that last line back a little slower",
        "context": [{"role": "nikki", "text": "Battery is at 42 percent and not charging."}],
        "expected_response_note": "Repeat the prior line more clearly; run no action.",
    },
    {
        "group_id": "v4-rr-03",
        "category": "interruptions_recovery",
        "language": "en-IN",
        "speech_style": "spoken",
        "dialogue_act": "request_repeat",
        "expected_behavior": "repeat_request",
        "intent": "none",
        "risk": "low",
        "utterance": "once more tell that, i missed the first half",
        "normalized": "once more tell that, i missed the first half",
        "context": [{"role": "nikki", "text": "It is 27 degrees and humid in Chennai right now."}],
        "expected_response_note": "Indian English repeat request; repeat prior reply without re-running tools.",
    },
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def build() -> int:
    final: dict[str, list[dict]] = {name: load_jsonl(V3 / name) for name in SPLIT_FILES}

    # Append 12 new train_candidate rows (strictly pending_human_review).
    for item in EXTRA_TRAIN_CANDIDATES:
        row = {
            "category": item["category"],
            "context": item["context"],
            "dialogue_act": item["dialogue_act"],
            "expected_behavior": item["expected_behavior"],
            "expected_response_note": item["expected_response_note"],
            "group_id": item["group_id"],
            "id": "",
            "intent": item["intent"],
            "intent_alternatives": [],
            "language": item["language"],
            "normalized": item["normalized"],
            "review_status": "pending_human_review",
            "risk": item["risk"],
            "source": "synthetic",
            "source_ref": "scripts/conversation_dataset_v4.py",
            "speech_style": item["speech_style"],
            "split": "train_candidate",
            "stt": None,
            "synthetic": True,
            "turn_index": 0,
            "utterance": item["utterance"],
            "v3_id": None,
        }
        final["train_candidate.jsonl"].append(row)

    # Assign sequential v4 IDs while keeping v3_id provenance on existing rows.
    n = 0
    for name in SPLIT_FILES:
        for r in final[name]:
            n += 1
            if "v3_id" not in r:
                r["v3_id"] = r["id"]
            r["id"] = f"ci-v4-{n:04d}"

    V4.mkdir(parents=True, exist_ok=True)
    hashes, counts = {}, {}
    for name in SPLIT_FILES:
        path = V4 / name
        body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in final[name])
        path.write_bytes(body.encode("utf-8"))
        hashes[name] = sha256_file(path)
        counts[name.removesuffix(".jsonl")] = len(final[name])

    # Strictly approved rows only (0 synthetic rows!).
    train_approved = [r for r in final["train_candidate.jsonl"] if r["review_status"] in APPROVED_FOR_TRAINING]
    review_queue = [
        {
            "id": r["id"],
            "v3_id": r.get("v3_id"),
            "group_id": r["group_id"],
            "split": r["split"],
            "category": r["category"],
            "language": r["language"],
            "review_status": r["review_status"],
            "utterance": r["utterance"],
            "normalized": r["normalized"],
            "context": r["context"],
            "dialogue_act": r["dialogue_act"],
            "expected_behavior": r["expected_behavior"],
            "intent": r["intent"],
            "intent_alternatives": r.get("intent_alternatives") or [],
            "risk": r["risk"],
            "expected_response_note": r["expected_response_note"],
            "source": r["source"],
            "source_ref": r["source_ref"],
            "reviewer": "",
            "reviewed_at": "",
            "decision": "",
            "notes": "",
        }
        for name in ("train_candidate.jsonl", "validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl")
        for r in final[name]
        if r["review_status"] not in APPROVED_FOR_TRAINING
    ]

    for extra_name, rows in (("train_approved.jsonl", train_approved), ("review_queue.jsonl", review_queue)):
        path = V4 / extra_name
        body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
        path.write_bytes(body.encode("utf-8"))
        hashes[extra_name] = sha256_file(path)

    for copy_name in ("intent_seed_catalog.jsonl", "deferred_issues.jsonl"):
        src = V3 / copy_name
        dst = V4 / copy_name
        dst.write_bytes(src.read_bytes())
        hashes[copy_name] = sha256_file(dst)

    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    legacy_hashes = {rel: sha256_file(ROOT / rel) for rel in frozen["files"]}
    manifest = {
        "dataset": "nikki-conversation-intelligence",
        "version": "v4",
        "derived_from": "v3",
        "built_by": "scripts/conversation_dataset_v4.py build",
        "purpose": "Adds 12 pending no_action_or_cancel train_candidate rows so the >=20/class gate is reachable after human review. Nothing trained or human-approved.",
        "counts": counts,
        "extra_counts": {"train_approved": len(train_approved), "review_queue": len(review_queue), "added_no_action_or_cancel": len(EXTRA_TRAIN_CANDIDATES)},
        "sha256": hashes,
        "legacy_frozen_evaluation": {
            "files": legacy_hashes,
            "unchanged_since_freeze": legacy_hashes == frozen["files"],
        },
        "review_policy": "0 synthetic rows marked human_approved. All 32 hi-en/te-en rows remain pending_native_speaker_review.",
    }
    (V4 / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"version": "v4", "counts": counts, "extra_counts": manifest["extra_counts"]}, indent=1))
    return 0


def check() -> int:
    errors: list[str] = []
    # Verify v3 untouched.
    v3_m = json.loads((V3 / "MANIFEST.json").read_text(encoding="utf-8"))
    for fname, digest in v3_m["sha256"].items():
        if sha256_file(V3 / fname) != digest:
            errors.append(f"v3/{fname} modified!")

    # Verify frozen_test & fresh_unseen content identical to v3 (ignoring id/v3_id).
    for name in ("validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl"):
        r3 = [{k: v for k, v in r.items() if k not in {"id", "v3_id"}} for r in load_jsonl(V3 / name)]
        r4 = [{k: v for k, v in r.items() if k not in {"id", "v3_id"}} for r in load_jsonl(V4 / name)]
        if r3 != r4:
            errors.append(f"v4/{name} content differs from v3!")

    # Run hardened dialogue_classifier gate verifier (expect LOCKED solely on <20 approved per class!).
    status = dc.verify_dataset_gates(V4)
    tc = load_jsonl(V4 / "train_candidate.jsonl")
    ceiling_all = Counter(dc.coarse_label(r) for r in tc)
    ceiling_en = Counter(dc.coarse_label(r) for r in tc if r["language"] not in {"hi-en", "te-en"})

    # Confirm zero non-class-count errors in verify_dataset_gates!
    non_count_errors = [e for e in status["errors"] if "approved row(s)" not in e]
    errors.extend(non_count_errors)

    # Confirm zero human_approved and 32 pending_native_speaker_review.
    all_placed = [r for n in ("train_candidate.jsonl", "validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl") for r in load_jsonl(V4 / n)]
    if sum(1 for r in all_placed if r["review_status"] == "human_approved") != 0:
        errors.append("Unexpected human_approved rows found!")
    if sum(1 for r in all_placed if r["review_status"] == "pending_native_speaker_review") != 32:
        errors.append("Expected exactly 32 pending_native_speaker_review rows!")

    # Confirm all 12 new rows have no private-data patterns & no legacy/eval collisions.
    eval_all = [r for n in ("validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl") for r in load_jsonl(V4 / n)]
    legacy = dc._legacy_texts(FROZEN_JSON)
    eval_norm = [(r["id"], dc.norm_text(r["utterance"])) for r in eval_all]
    for r in tc[-len(EXTRA_TRAIN_CANDIDATES):]:
        u = dc.norm_text(r["utterance"])
        if re.search(r"accesshub|alms|giribabu|prem|@|https?://|\bdurga\b", json.dumps(r), re.IGNORECASE):
            errors.append(f"Private-data pattern in new row {r['group_id']}")
        for eid, eu in eval_norm:
            if u == eu or (len(u.split()) >= 4 and dc.similarity(u, eu) >= dc.NEAR_DUPLICATE):
                errors.append(f"New row {r['group_id']} collides with eval row {eid}")
        for rel, lu in legacy:
            if u == lu or (len(u.split()) >= 4 and dc.similarity(u, lu) >= dc.NEAR_DUPLICATE):
                errors.append(f"New row {r['group_id']} collides with legacy frozen {rel}")

    print("train_candidate coarse ceiling (ALL):", dict(ceiling_all))
    print("train_candidate coarse ceiling (EN/en-IN only):", dict(ceiling_en))
    print("approved gate status:", "READY" if status["ready"] else "LOCKED (expected until human review)")
    if errors:
        print(f"{len(errors)} errors:")
        for e in errors:
            print(" -", e)
        return 1
    print("v4 dataset checks passed")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices=("build", "check"))
    args = parser.parse_args()
    return build() if args.cmd == "build" else check()


if __name__ == "__main__":
    sys.exit(main())
