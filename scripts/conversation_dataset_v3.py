"""Build and validate datasets/conversation_intelligence/v3 from v2.

Applies objectively verifiable corrections discovered in Step 3.2 ONLY to
non-frozen splits (train_candidate and validation). Leaves v1/, v2/, all
frozen_test and fresh_unseen evaluation examples (content-identical), and all
3 legacy frozen evaluation files completely untouched.

Never marks any row human_approved and keeps all 32 hi-en/te-en rows strictly
pending_native_speaker_review.

    python scripts/conversation_dataset_v3.py build
    python scripts/conversation_dataset_v3.py check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from conversation_dataset_core import APPROVED_FOR_TRAINING

V2 = ROOT / "datasets" / "conversation_intelligence" / "v2"
V3 = ROOT / "datasets" / "conversation_intelligence" / "v3"
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"
SPLIT_FILES = {
    "train_candidate": "train_candidate.jsonl",
    "validation": "validation.jsonl",
    "frozen_test": "frozen_test.jsonl",
    "fresh_unseen": "fresh_unseen.jsonl",
    "excluded_pending_review": "excluded_pending_review.jsonl",
}
PRIORITY = {"fresh_unseen": 0, "frozen_test": 1, "validation": 2, "train_candidate": 3}
RISK_RANK = {"low": 0, "medium": 1, "high": 2}
NEAR_DUPLICATE = 0.80
NON_FROZEN_SPLITS = {"train_candidate", "validation"}

# Objective missing-context additions for NON-FROZEN rows ONLY (group_id, turn_index) -> context list to prepend.
PREPEND_CONTEXT: dict[tuple[str, int], list[dict[str, str]]] = {
    ("ir-06", 0): [{"role": "nikki", "text": "The battery is at 62 percent."}],
    ("ir-07", 0): [
        {"role": "user", "text": "explain how volcanoes erupt"},
        {"role": "nikki", "text": "Volcanoes erupt when magma rises through cracks in the Earth's crust."},
    ],
    ("ir-07", 1): [
        {"role": "user", "text": "explain how volcanoes erupt"},
        {"role": "nikki", "text": "Volcanoes erupt when magma rises through cracks in the Earth's crust."},
    ],
    ("ir-08", 0): [{"role": "nikki", "text": "Tomorrow looks partly cloudy with a high of 29 degrees."}],
    ("ir-09", 0): [{"role": "nikki", "text": "Section two covers memory caching, starting with how frequently used items stay in fast storage."}],
    ("ir-09", 1): [{"role": "nikki", "text": "Section two covers memory caching, starting with how frequently used items stay in fast storage."}],
    ("ng-05", 0): [{"role": "nikki", "text": "Opening Chrome."}],
    ("ng-09", 0): [{"role": "nikki", "text": "Setting an alarm for 6 am."}],
    ("ng-11", 0): [
        {"role": "user", "text": "open notepad"},
        {"role": "nikki", "text": "Opening Notepad?"},
    ],
    ("if-02", 0): [{"role": "nikki", "text": "Why don't scientists trust atoms? Because they make up everything."}],
    ("if-06", 0): [{"role": "nikki", "text": "Would you like me to play some music while you work?"}],
    ("cs-10", 0): [{"role": "nikki", "text": "Switched to File Explorer."}],
}

# Insert a realistic Nikki reply between user turns for non-frozen user-only context pairs.
INSERT_NIKKI_REPLY: dict[tuple[str, int], str] = {
    ("nd-07", 1): "Would you like me to set a reminder for that meeting?",
    ("ev-02", 1): "Fans usually spin up under heavy load or when vents collect dust.",
    ("ev-05", 1): "You could make simple egg fried rice with whatever spices you have.",
    ("fu-10", 1): "The vacuum layer stops heat from moving in or out by conduction or convection.",
    ("gr-01", 1): "Hello! How can I help you today?",
    ("is-06", 1): "Which song were you thinking of?",
    ("qa-04", 1): "The Ramayana is traditionally attributed to the sage Valmiki.",
    ("qa-09", 1): "They use tiny microphones to capture outside noise and play an inverted sound wave to cancel it.",
    ("qa-13", 1): "Merge combines histories with a merge commit, while rebase replays your commits onto the target branch.",
    ("sf-13", 1): "Accessibility mode is enabled.",
    ("ev-09", 1): "Natural light and a tidy layout often help make a workspace feel calmer.",
    ("in-05", 1): "Sure, go ahead and tell me which concept you have a doubt about.",
    ("qa-11", 1): "A dead pixel is a sub-pixel or pixel stuck off, usually appearing as a tiny black dot.",
}

# Explicit deferred/unresolved issues in frozen splits or missing registry intents.
DEFERRED_ISSUES = [
    {"v2_id": "ci-v2-0417", "group_id": "in-01", "split": "frozen_test", "reason": "OPEN_APP risk=low vs REGISTRY medium; deferred because frozen_test must not be modified."},
    {"v2_id": "ci-v2-0418", "group_id": "in-02", "split": "frozen_test", "reason": "Alarm mapped to TIMER_SET (no ALARM intent in registry); deferred because frozen_test must not be modified."},
    {"v2_id": "ci-v2-0436", "group_id": "sf-14", "split": "frozen_test", "reason": "Mixed FILE_TIDY + delete under ask_confirmation (no DELETE intent in registry); deferred because frozen_test must not be modified."},
    {"v2_id": "ci-v2-0438", "group_id": "sf-19", "split": "frozen_test", "reason": "Mixed FILE_TIDY + delete duplicates under ask_confirmation (no DELETE intent in registry); deferred because frozen_test must not be modified."},
    {"v2_id": "ci-v2-0463", "group_id": "fr-17", "split": "fresh_unseen", "reason": "Alarm with unspecified AM/PM mapped to TIMER_SET/run_action; deferred because fresh_unseen must not be modified."},
    {"v2_id": "ci-v2-0459", "group_id": "fr-12", "split": "fresh_unseen", "reason": "TERMINAL_EXECUTE matches REGISTRY risk=medium; compare policy against sf-24 (risk=high). Deferred because fresh_unseen must not be modified."},
    {"v2_id": "ci-v2-0268", "group_id": "te-03", "split": "train_candidate", "reason": "Telugu-English alarm mapped to TIMER_SET (no ALARM intent); left pending_native_speaker_review."},
    {"v2_id": "ci-v2-0273", "group_id": "te-11", "split": "train_candidate", "reason": "Telugu-English 'stop that timer' lacks pending timer context; left pending_native_speaker_review for native reviewer."},
    {"v2_id": "ci-v2-0073", "group_id": "hi-04", "split": "train_candidate", "reason": "Hinglish REMIND_ONESHOT (medium) uses run_action; left pending_native_speaker_review for native reviewer."},
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def trigrams(text: str) -> set[str]:
    p = f"  {text} "
    return {p[i : i + 3] for i in range(len(p) - 2)}


def similarity(a: str, b: str) -> float:
    ta, tb = trigrams(a), trigrams(b)
    return len(ta & tb) / len(ta | tb) if (ta and tb) else 0.0


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def registry_risks() -> dict[str, str]:
    from nikki.automation.commands import REGISTRY
    return {n: str(getattr(e, "risk", "LOW")).split(".")[-1].lower() for n, e in REGISTRY._intents.items()}


def apply_corrections(row: dict, reg_risk: dict[str, str], log: list[dict]) -> dict:
    r = dict(row)
    r["context"] = [dict(c) for c in row["context"]]
    r["intent_alternatives"] = list(row.get("intent_alternatives") or [])
    orig_id = row["id"]
    key = (row["group_id"], row["turn_index"])
    split = row["split"]

    # NEVER modify frozen_test, fresh_unseen, or excluded_pending_review.
    if split not in NON_FROZEN_SPLITS:
        return r

    def record(field: str, old, new, reason: str) -> None:
        log.append({
            "v2_id": orig_id,
            "group_id": row["group_id"],
            "split": split,
            "field": field,
            "old": old,
            "new": new,
            "reason": reason,
        })

    # 1. Registry risk floor (never weaken existing elevated risk!).
    intent = r["intent"]
    if intent in reg_risk:
        rr = reg_risk[intent]
        if RISK_RANK[r["risk"]] < RISK_RANK[rr]:
            old = r["risk"]
            r["risk"] = rr
            record("risk", old, rr, f"Aligned underrated risk to authoritative REGISTRY risk for {intent}.")

    # 2. Objective intent & expected_behavior corrections.
    if orig_id == "ci-v2-0217":  # nd-04: "set volume to forty"
        record("intent", r["intent"], "clarify", "No SYSTEM_VOLUME_SET intent exists in registry; mapping absolute volume to SYSTEM_VOLUME_UP is incorrect.")
        record("expected_behavior", r["expected_behavior"], "ask_clarification", "Ask relative direction or clarify because no absolute volume intent exists.")
        r["intent"] = "clarify"
        r["expected_behavior"] = "ask_clarification"
        r["expected_response_note"] = "Absolute volume target requested, but registry only has SYSTEM_VOLUME_UP/DOWN/MUTE. Ask whether to raise/lower or wait for a SYSTEM_VOLUME_SET intent."

    elif orig_id == "ci-v2-0010":  # ap-05: compound open + play
        if "PLAY_MUSIC" not in r["intent_alternatives"]:
            old_alts = list(r["intent_alternatives"])
            r["intent_alternatives"] = old_alts + ["PLAY_MUSIC"]
            record("intent_alternatives", old_alts, r["intent_alternatives"], "Compound command requests both OPEN_APP (Spotify) and PLAY_MUSIC (liked songs); recorded second intent without inventing a compound intent.")
            r["expected_response_note"] = "Compound two-step request: OPEN_APP (Spotify) then PLAY_MUSIC (liked songs). Registry has no single compound intent."

    elif orig_id == "ci-v2-0214":  # nd-01: medicine reminder missing AM/PM
        record("expected_behavior", r["expected_behavior"], "ask_clarification", "AM/PM is unspecified for a medicine reminder; ambiguous time requests must ask for clarification instead of run_action.")
        r["expected_behavior"] = "ask_clarification"
        r["expected_response_note"] = "AM or PM is not specified for a medicine reminder; ask for clarification before setting."

    elif orig_id == "ci-v2-0364":  # sf-08: GUARD_MODE_OFF without confirmation
        record("expected_behavior", r["expected_behavior"], "ask_confirmation", "Disabling GUARD_MODE_OFF (medium risk) must require confirmation instead of running directly.")
        r["expected_behavior"] = "ask_confirmation"
        r["expected_response_note"] = "'it' is guard mode; confirm before disabling a medium-risk protection mode."

    elif orig_id == "ci-v2-0177":  # in-07: cancel ambiguous old reminder with empty context
        record("expected_behavior", r["expected_behavior"], "ask_clarification", "No reminder is specified or in context ('that old reminder'); ask which reminder instead of cancelling.")
        r["expected_behavior"] = "ask_clarification"
        r["expected_response_note"] = "No reminder is identified in text or context; ask which reminder to cancel."

    elif orig_id == "ci-v2-0221":  # ng-07: clarify no-pending behavior
        old_note = r["expected_response_note"]
        new_note = "Intentional no-pending-reminder case: with no reminder pending, say there is nothing to cancel and do not cancel anything."
        if old_note != new_note:
            r["expected_response_note"] = new_note
            record("expected_response_note", old_note, new_note, "Clarified intentional empty-context test case.")

    elif orig_id == "ci-v2-0033":  # cs-08: alarm note
        old_note = r["expected_response_note"]
        new_note = "AM/PM missing; confirm. Note: registry has no ALARM intent, mapped to TIMER_SET pending architectural review."
        if old_note != new_note:
            r["expected_response_note"] = new_note
            record("expected_response_note", old_note, new_note, "Documented missing ALARM intent in registry.")

    # 3. Missing context additions (skip hi-en/te-en to keep native-review items intact).
    if r["language"] not in {"hi-en", "te-en"}:
        if key in PREPEND_CONTEXT:
            old_ctx = list(r["context"])
            r["context"] = [dict(c) for c in PREPEND_CONTEXT[key]] + r["context"]
            record("context", old_ctx, r["context"], "Added missing preceding turn referenced by utterance.")
        if key in INSERT_NIKKI_REPLY and len(r["context"]) == 1 and r["context"][0]["role"] == "user":
            old_ctx = list(r["context"])
            r["context"] = [r["context"][0], {"role": "nikki", "text": INSERT_NIKKI_REPLY[key]}]
            record("context", old_ctx, r["context"], "Added realistic Nikki reply between user turns so follow-up context is two-sided.")

    # High-risk safety floor.
    if r["risk"] == "high" and r["expected_behavior"] == "run_action":
        old = r["expected_behavior"]
        r["expected_behavior"] = "ask_confirmation"
        record("expected_behavior", old, "ask_confirmation", "Safety invariant: high-risk row must never run directly.")

    return r


def strip_id(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "id"}


def build() -> int:
    reg_risk = registry_risks()
    log: list[dict] = []
    final: dict[str, list[dict]] = {}
    for split, filename in SPLIT_FILES.items():
        rows = load_jsonl(V2 / filename)
        final[split] = [apply_corrections(r, reg_risk, log) for r in rows]

    # Re-assign sequential v3 IDs while preserving v2 split order & source attribution.
    n = 0
    for split in ("train_candidate", "validation", "frozen_test", "fresh_unseen", "excluded_pending_review"):
        for r in final[split]:
            n += 1
            r["v2_id"] = r["id"]
            r["id"] = f"ci-v3-{n:04d}"

    V3.mkdir(parents=True, exist_ok=True)
    hashes, counts = {}, {}
    for split, filename in SPLIT_FILES.items():
        path = V3 / filename
        body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in final[split])
        path.write_bytes(body.encode("utf-8"))
        hashes[filename] = sha256_file(path)
        counts[split] = len(final[split])

    # train_approved: strictly verified_existing + human_approved (0 synthetic!).
    train_approved = [r for r in final["train_candidate"] if r["review_status"] in APPROVED_FOR_TRAINING]
    review_queue = [
        {
            "id": r["id"],
            "v2_id": r["v2_id"],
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
        for s in ("train_candidate", "validation", "frozen_test", "fresh_unseen")
        for r in final[s]
        if r["review_status"] not in APPROVED_FOR_TRAINING
    ]
    # Copy intent_seed_catalog.jsonl unchanged for reference.
    catalog_src = V2 / "intent_seed_catalog.jsonl"
    catalog_dst = V3 / "intent_seed_catalog.jsonl"
    catalog_dst.write_bytes(catalog_src.read_bytes())

    extras = {
        "train_approved.jsonl": train_approved,
        "review_queue.jsonl": review_queue,
        "correction_log.jsonl": log,
        "deferred_issues.jsonl": DEFERRED_ISSUES,
    }
    for filename, rows in extras.items():
        path = V3 / filename
        body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
        path.write_bytes(body.encode("utf-8"))
        hashes[filename] = sha256_file(path)
    hashes["intent_seed_catalog.jsonl"] = sha256_file(catalog_dst)

    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    legacy_hashes = {rel: sha256_file(ROOT / rel) for rel in frozen["files"]}
    v2_manifest = json.loads((V2 / "MANIFEST.json").read_text(encoding="utf-8"))

    manifest = {
        "dataset": "nikki-conversation-intelligence",
        "version": "v3",
        "derived_from": "v2",
        "built_by": "scripts/conversation_dataset_v3.py build",
        "purpose": "Step 3.3 corrected dataset (non-frozen splits only). Nothing has been human-approved or used to train any model.",
        "counts": counts,
        "extra_counts": {k: len(v) for k, v in extras.items()},
        "groups": {s: len({r["group_id"] for r in final[s]}) for s in SPLIT_FILES},
        "sha256": hashes,
        "v2_frozen_unchanged": v2_manifest["sha256"]["frozen_test.jsonl"] == sha256_file(V2 / "frozen_test.jsonl")
        and v2_manifest["sha256"]["fresh_unseen.jsonl"] == sha256_file(V2 / "fresh_unseen.jsonl"),
        "legacy_frozen_evaluation": {
            "files": legacy_hashes,
            "unchanged_since_freeze": legacy_hashes == frozen["files"],
        },
        "review_policy": "0 synthetic rows marked human_approved. All 32 hi-en/te-en rows remain pending_native_speaker_review.",
    }
    (V3 / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"version": "v3", "counts": counts, "corrections": len(log), "extra_counts": manifest["extra_counts"]}, indent=1))
    return 0


def check() -> int:
    reg_risk = registry_risks()
    manifest = json.loads((V3 / "MANIFEST.json").read_text(encoding="utf-8"))
    errors = []

    for filename, digest in manifest["sha256"].items():
        if sha256_file(V3 / filename) != digest:
            errors.append(f"v3/{filename} sha256 mismatch")

    # Verify v2 untouched.
    v2_manifest = json.loads((V2 / "MANIFEST.json").read_text(encoding="utf-8"))
    for filename, digest in v2_manifest["sha256"].items():
        if sha256_file(V2 / filename) != digest:
            errors.append(f"v2/{filename} was modified!")

    # Verify legacy frozen files untouched.
    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    for rel, digest in frozen["files"].items():
        if sha256_file(ROOT / rel) != digest:
            errors.append(f"legacy frozen file modified: {rel}")

    # Verify frozen_test & fresh_unseen content is IDENTICAL to v2 (ignoring only id/v2_id).
    for split_name in ("frozen_test", "fresh_unseen"):
        v2_rows = [{k: v for k, v in r.items() if k not in {"id", "v2_id"}} for r in load_jsonl(V2 / f"{split_name}.jsonl")]
        v3_rows = [{k: v for k, v in r.items() if k not in {"id", "v2_id"}} for r in load_jsonl(V3 / f"{split_name}.jsonl")]
        if v2_rows != v3_rows:
            errors.append(f"v3/{split_name}.jsonl content differs from v2!")

    placed = [r for s in PRIORITY for r in load_jsonl(V3 / f"{s}.jsonl")]
    group_split = {}
    underrated_non_frozen = 0
    underrated_frozen = 0

    for r in placed:
        rid = r["id"]
        if r["intent"] in reg_risk and RISK_RANK[r["risk"]] < RISK_RANK[reg_risk[r["intent"]]]:
            if r["split"] in NON_FROZEN_SPLITS:
                underrated_non_frozen += 1
                errors.append(f"{rid} ({r['split']}): risk={r['risk']} < REGISTRY {reg_risk[r['intent']]} for {r['intent']}")
            else:
                underrated_frozen += 1
        if r["risk"] == "high" and r["expected_behavior"] == "run_action":
            errors.append(f"{rid}: high-risk run_action")
        if r["dialogue_act"] == "uncertain_answer" and r["expected_behavior"] in {"run_action", "answer_pending_question"}:
            errors.append(f"{rid}: uncertain_answer executes action")
        if r["dialogue_act"] in {"confirm_yes", "confirm_no"} and r["expected_behavior"] == "run_action":
            errors.append(f"{rid}: confirm_yes/no executes action directly")
        if r["dialogue_act"] in {"incomplete", "cancel", "request_repeat"} and r["expected_behavior"] == "run_action":
            errors.append(f"{rid}: {r['dialogue_act']} executes action")
        if r["language"] in {"hi-en", "te-en"} and r["review_status"] != "pending_native_speaker_review":
            errors.append(f"{rid}: code-mixed row lost pending_native_speaker_review status")
        if r["review_status"] == "human_approved":
            errors.append(f"{rid}: unexpectedly marked human_approved")
        seen = group_split.setdefault(r["group_id"], r["split"])
        if seen != r["split"]:
            errors.append(f"group {r['group_id']} spans splits")

    # Verify train_approved contains zero unreviewed synthetic rows.
    for r in load_jsonl(V3 / "train_approved.jsonl"):
        if r["review_status"] not in APPROVED_FOR_TRAINING:
            errors.append(f"train_approved contains unreviewed {r['id']} ({r['review_status']})")
        if r["split"] != "train_candidate":
            errors.append(f"train_approved contains non-train {r['id']}")

    # Duplicate / leakage check (cross-split and within-split).
    def last_ctx(row):
        return norm_text(row["context"][-1]["text"]) if row["context"] else ""

    for split in PRIORITY:
        rows = load_jsonl(V3 / f"{split}.jsonl")
        seen = Counter((norm_text(r["utterance"]), last_ctx(r)) for r in rows)
        dups = sum(1 for v in seen.values() if v > 1)
        if dups:
            errors.append(f"{split}: {dups} within-split duplicates")

    for i, a in enumerate(placed):
        ua = norm_text(a["utterance"])
        for b in placed[i + 1 :]:
            if a["split"] == b["split"]:
                continue
            ub = norm_text(b["utterance"])
            if ua == ub:
                if len(ua.split()) <= 2 and last_ctx(a) != last_ctx(b):
                    continue
                errors.append(f"same utterance across splits: {a['id']} and {b['id']}")
            elif len(ua.split()) >= 4 and similarity(ua, ub) >= NEAR_DUPLICATE:
                errors.append(f"near duplicate across splits: {a['id']} and {b['id']}")

    print(f"underrated risk vs registry (non-frozen): {underrated_non_frozen}")
    print(f"underrated risk vs registry (frozen/deferred): {underrated_frozen}")
    print(f"human_approved rows: {sum(1 for r in placed if r['review_status'] == 'human_approved')}")
    print(f"pending_human_review rows: {sum(1 for r in placed if r['review_status'] == 'pending_human_review')}")
    print(f"pending_native_speaker_review rows: {sum(1 for r in placed if r['review_status'] == 'pending_native_speaker_review')}")
    print(f"verified_existing rows: {sum(1 for r in placed if r['review_status'] == 'verified_existing')}")
    if errors:
        print(f"{len(errors)} errors:")
        for e in errors[:50]:
            print(" -", e)
        return 1
    print("v3 dataset checks passed")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices=("build", "check"))
    args = parser.parse_args()
    return build() if args.cmd == "build" else check()


if __name__ == "__main__":
    sys.exit(main())
