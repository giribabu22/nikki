from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import conversation_dataset_review as cdr  # noqa: E402
import dialogue_classifier as dc  # noqa: E402

DATASETS = ROOT / "datasets" / "conversation_intelligence"
V7 = DATASETS / "v7"
V8 = DATASETS / "v8"
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"
EVAL_SPLITS = ("validation", "frozen_test", "fresh_unseen")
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


def sha256_row(row: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def plan(src: Path = V7, holds: frozenset[str] = frozenset()) -> dict[str, Any]:
    errors: list[str] = []
    src_manifest = json.loads((src / "MANIFEST.json").read_text(encoding="utf-8"))
    for fname, digest in src_manifest["sha256"].items():
        if fname in {"review_history.jsonl", "train_approved.jsonl"}:
            continue
        if sha256_file(src / fname) != digest:
            errors.append(f"{src.name}/{fname} SHA-256 mismatch")

    queue_by_id = {r["id"]: r for r in cdr.load_jsonl(src / "review_queue.jsonl")}
    history, parse_errors = cdr.load_jsonl_strict(src / "review_history.jsonl")
    errors.extend(parse_errors)
    latest: dict[str, dict[str, Any]] = {}
    for line_no, entry in enumerate(history, start=1):
        errors.extend(cdr.validate_history_record(entry, queue_by_id, line_no))
        latest[entry.get("id")] = entry

    train_rows = cdr.load_jsonl(src / "train_candidate.jsonl")
    train_ids = {r["id"] for r in train_rows}
    unknown_holds = sorted(h for h in holds if h not in train_ids)
    if unknown_holds:
        errors.append(f"--hold ids not in train_candidate: {unknown_holds}")

    approved: list[dict[str, Any]] = []
    exported = Counter()
    skipped = Counter()
    for row in train_rows:
        rid = row["id"]
        dec = latest.get(rid)
        if rid in holds:
            skipped["owner_hold"] += 1
            continue
        if row.get("review_status") == "verified_existing":
            if row.get("language") in dc.CODE_MIXED_LANGS:
                skipped["invalid_code_mixed_verified"] += 1
            elif dec and dec.get("decision") in {"reject", "revise"}:
                skipped[dec["decision"]] += 1
            else:
                approved.append(row)
                exported["verified_existing"] += 1
            continue
        if dec is None:
            skipped["pending"] += 1
            continue
        if dec.get("decision") != "approve":
            skipped[dec.get("decision", "invalid_history")] += 1
            continue
        out = dict(row)
        out["review_status"] = "human_approved"
        out["reviewer"] = str(dec["reviewer"]).strip()
        out["reviewer_role"] = dec["reviewer_role"]
        out["reviewed_at"] = str(dec["reviewed_at"]).strip()
        notes = str(dec.get("notes") or "").strip()
        if notes:
            out["review_notes"] = notes
        approved.append(out)
        exported["human_approved_native" if dec["reviewer_role"] == "native" else "human_approved_human"] += 1

    eval_labels: list[dict[str, Any]] = []
    eval_pending_ids: list[str] = []
    eval_status = Counter()
    for split in EVAL_SPLITS:
        for row in cdr.load_jsonl(src / f"{split}.jsonl"):
            dec = latest.get(row["id"])
            verified = dec is None and row.get("review_status") == "verified_existing"
            status = dec["decision"] if dec else ("verified_existing" if verified else "pending")
            eval_status[(split, status)] += 1
            if dec is None and not verified:
                eval_pending_ids.append(row["id"])
                continue
            label = {
                "id": row["id"],
                "split": split,
                "row_sha256": sha256_row(row),
                "language": row.get("language"),
                "expected_behavior": row.get("expected_behavior"),
                "coarse_label": dc.coarse_label(row),
                "decision": status,
            }
            if dec is not None:
                label["reviewer"] = str(dec["reviewer"]).strip()
                label["reviewer_role"] = dec["reviewer_role"]
                label["reviewed_at"] = str(dec["reviewed_at"]).strip()
                notes = str(dec.get("notes") or "").strip()
                if notes:
                    label["notes"] = notes
            eval_labels.append(label)

    pending_eval = sum(n for (_, st), n in eval_status.items() if st == "pending")
    audit = cdr.audit_review_history(list(queue_by_id.values()), history)
    return {
        "errors": errors,
        "approved_rows": approved,
        "eval_labels": eval_labels,
        "history_lines": len(history),
        "history_unique_ids": len(latest),
        "queue_size": len(queue_by_id),
        "train_candidate": len(train_rows),
        "exported": dict(exported),
        "skipped": dict(skipped),
        "class_counts": {c: Counter(dc.coarse_label(r) for r in approved)[c] for c in dc.COARSE_CLASSES},
        "language_counts": dict(Counter(r.get("language", "unknown") for r in approved)),
        "eval_status": {f"{s}:{st}": n for (s, st), n in sorted(eval_status.items())},
        "pending_eval": pending_eval,
        "eval_pending_ids": sorted(eval_pending_ids),
        "eval_excluded_ids": sorted(l["id"] for l in eval_labels if l["decision"] in {"reject", "revise"}),
        "audit_flagged_ids": sorted(f["id"] for f in audit["flagged"]),
        "holds": sorted(holds),
    }


def _summary(p: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in p.items() if k not in {"approved_rows", "eval_labels"}}


def build(
    src: Path = V7,
    dst: Path = V8,
    holds: frozenset[str] = frozenset(),
    allow_pending_eval: bool = False,
) -> int:
    p = plan(src, holds)
    if p["errors"]:
        print(json.dumps(_summary(p), indent=2, ensure_ascii=False))
        print(f"ERROR: {len(p['errors'])} source error(s); nothing written.", file=sys.stderr)
        return 1
    if p["pending_eval"] and not allow_pending_eval:
        print(json.dumps(_summary(p), indent=2, ensure_ascii=False))
        print(f"ERROR: {p['pending_eval']} evaluation row(s) still pending human review; nothing written.", file=sys.stderr)
        return 1
    if dst.exists():
        print(f"ERROR: {dst} already exists; snapshots are immutable.", file=sys.stderr)
        return 1

    dst.mkdir(parents=True)
    hashes: dict[str, str] = {}
    for fname in COPY_FILES:
        shutil.copy2(src / fname, dst / fname)
        hashes[fname] = sha256_file(dst / fname)
    cdr._write_jsonl_atomic(dst / "train_approved.jsonl", p["approved_rows"])
    hashes["train_approved.jsonl"] = sha256_file(dst / "train_approved.jsonl")
    cdr._write_jsonl_atomic(dst / "eval_review_labels.jsonl", p["eval_labels"])
    hashes["eval_review_labels.jsonl"] = sha256_file(dst / "eval_review_labels.jsonl")

    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    legacy_hashes = {rel: sha256_file(ROOT / rel) for rel in frozen["files"]}
    manifest = {
        "dataset": "nikki-conversation-intelligence",
        "version": dst.name,
        "derived_from": src.name,
        "built_by": "scripts/conversation_dataset_v8.py build",
        "purpose": (
            "Promotes all validated train_candidate decisions and records human review of the "
            "validation, frozen_test and fresh_unseen splits in eval_review_labels.jsonl. "
            "Evaluation split files are byte-identical to the source snapshot."
        ),
        "eval_review_complete": p["pending_eval"] == 0,
        "eval_pending_ids": p["eval_pending_ids"],
        "counts": {
            "excluded_pending_review": len(cdr.load_jsonl(dst / "excluded_pending_review.jsonl")),
            "fresh_unseen": len(cdr.load_jsonl(dst / "fresh_unseen.jsonl")),
            "frozen_test": len(cdr.load_jsonl(dst / "frozen_test.jsonl")),
            "train_candidate": p["train_candidate"],
            "validation": len(cdr.load_jsonl(dst / "validation.jsonl")),
        },
        "extra_counts": {
            "train_approved": len(p["approved_rows"]),
            "train_approved_by_status": p["exported"],
            "train_approved_by_language": p["language_counts"],
            "train_approved_by_coarse_class": p["class_counts"],
            "skipped": p["skipped"],
            "eval_review_labels": len(p["eval_labels"]),
            "eval_review_status": p["eval_status"],
            "review_queue": p["queue_size"],
            "review_history_lines": p["history_lines"],
            "review_history_unique_ids": p["history_unique_ids"],
        },
        "owner_holds": p["holds"],
        "eval_excluded_ids": p["eval_excluded_ids"],
        "known_audit_notes": {"rapid_approval_flags": p["audit_flagged_ids"]},
        "sha256": hashes,
        "legacy_frozen_evaluation": {
            "files": legacy_hashes,
            "unchanged_since_freeze": legacy_hashes == frozen["files"],
        },
        "review_policy": (
            "train_approved rows come only from verified_existing or validated review_history approvals; "
            "hi-en/te-en require reviewer_role=native; evaluation rows are never used for training."
        ),
    }
    (dst / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({"version": dst.name, "extra_counts": manifest["extra_counts"]}, indent=2, ensure_ascii=False))
    return 0


def check(src: Path = V7, dst: Path = V8) -> int:
    errors: list[str] = []
    if not dst.exists():
        print(f"ERROR: {dst} does not exist; run build first.", file=sys.stderr)
        return 1
    for split in EVAL_SPLITS:
        if sha256_file(dst / f"{split}.jsonl") != sha256_file(src / f"{split}.jsonl"):
            errors.append(f"{dst.name}/{split}.jsonl differs from {src.name}")
    manifest = json.loads((dst / "MANIFEST.json").read_text(encoding="utf-8"))
    labels = cdr.load_jsonl(dst / "eval_review_labels.jsonl")
    rows = {r["id"]: r for s in EVAL_SPLITS for r in cdr.load_jsonl(dst / f"{s}.jsonl")}
    label_ids = [l["id"] for l in labels]
    pending_ids = list(manifest.get("eval_pending_ids") or [])
    covered = label_ids + pending_ids
    if len(covered) != len(set(covered)) or set(covered) != set(rows):
        errors.append("eval_review_labels.jsonl + eval_pending_ids do not cover every evaluation row exactly once")
    if bool(manifest.get("eval_review_complete")) != (not pending_ids):
        errors.append("eval_review_complete disagrees with eval_pending_ids")
    for l in labels:
        row = rows.get(l["id"])
        if row is not None and sha256_row(row) != l["row_sha256"]:
            errors.append(f"{l['id']}: eval label row hash mismatch")
        if l.get("language") in dc.CODE_MIXED_LANGS and l.get("reviewer_role") != "native":
            errors.append(f"{l['id']}: code-mixed eval label without native reviewer")
    train_ids = {r["id"] for r in cdr.load_jsonl(dst / "train_approved.jsonl")}
    if train_ids & set(rows):
        errors.append("evaluation ids present in train_approved.jsonl")
    status = dc.verify_dataset_gates(dst)
    errors.extend(status["errors"])
    print(json.dumps(status, indent=2))
    if errors:
        print(f"\n{len(errors)} error(s):", *errors, sep="\n - ")
        return 1
    print(f"\n{dst.name} dataset checks passed (TRAINING GATE: READY)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan/build/check immutable v8 dataset snapshot.")
    parser.add_argument("cmd", choices=("plan", "build", "check"))
    parser.add_argument("--hold", action="append", default=[], help="train_candidate id to hold out (owner decision).")
    parser.add_argument("--allow-pending-eval", action="store_true", help="Build while evaluation rows are unreviewed; recorded in MANIFEST.json.")
    args = parser.parse_args()
    holds = frozenset(args.hold)
    if args.cmd == "plan":
        p = plan(V7, holds)
        print(json.dumps(_summary(p), indent=2, ensure_ascii=False))
        return 1 if p["errors"] else 0
    if args.cmd == "build":
        return build(V7, V8, holds, allow_pending_eval=args.allow_pending_eval)
    return check(V7, V8)


if __name__ == "__main__":
    sys.exit(main())
