"""Step 4 lightweight CPU dialogue-act classifier (train, evaluate, shadow-predict).

NOTHING UNDER nikki/ IS MODIFIED AND NO MODEL IS EVER AUTO-DEPLOYED.
This module provides:
  1. Coarse 4-class label mapping aligned with STEP_4_DESIGN_PLAN.md.
  2. Deterministic CPU structural/context feature extraction (zero new deps) +
     optional cached all-MiniLM-L6-v2 ONNX CPU embedder (reusing Nikki's local cache).
  3. Hard pre-training data gates (review status, native-speaker lock, class
     minimums, split separation, MANIFEST SHA-256 verification, legacy frozen
     file verification).
  4. Offline training & model comparison (Baseline 0 rule floor, Model B TF-IDF+LR,
     Model A MiniLM+context+LR) with threshold/abstention tuning strictly on
     validation.jsonl and one-shot evaluation on frozen_test / fresh_unseen.
  5. Evaluation metrics with the 0% false-action hard gate, confusion matrix,
     abstention rate, Brier score, macro-F1, per-language/per-review/per-category
     breakdowns, latency/RAM profiling, and complete miss list.

CLI:
    python scripts/dialogue_classifier.py gate-check [--dataset v5]
    python scripts/dialogue_classifier.py train --dataset v5 --version dc-v1-en
    python scripts/dialogue_classifier.py evaluate --artifact artifacts/dialogue_classifier/dc-v1-en --dataset v5
    python scripts/dialogue_classifier.py shadow-predict --artifact artifacts/dialogue_classifier/dc-v1-en --text "turn it down"
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"
DEFAULT_DATASET = ROOT / "datasets" / "conversation_intelligence" / "v4"
DEFAULT_ARTIFACTS_DIR = ROOT / "artifacts" / "dialogue_classifier"
EMBED_REPO = "sentence-transformers/all-MiniLM-L6-v2"
EMBED_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
EMBED_FILES = ("tokenizer.json", "onnx/model.onnx")
EMBED_MAX_TOKENS = 128
FEATURE_VERSION = "minilm_l6_v2_plus_ctx10_v1"

COARSE_CLASSES = ("chat", "action", "clarify_or_confirm", "no_action_or_cancel")
APPROVED_STATUSES = {"verified_existing", "human_approved"}
CODE_MIXED_LANGS = {"hi-en", "te-en"}
VALID_REVIEWER_ROLES = {"human", "native"}
MIN_APPROVED_PER_CLASS = 20
ACTION_SAFETY_GAP = 0.05
ACTION_THRESHOLD_GRID = (0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95)
OOF_FOLDS = 5
CALIBRATION_BINS = 10
NEAR_DUPLICATE = 0.80
REQUIRED_MANIFEST_FILES = (
    "train_approved.jsonl",
    "validation.jsonl",
    "frozen_test.jsonl",
    "fresh_unseen.jsonl",
)
FORBIDDEN_REVIEWERS = {
    "assistant", "ai", "bot", "auto", "automated", "automation", "script",
    "scripted", "system", "agent", "model", "machine", "robot", "neural",
    "synthetic", "llm", "gpt", "chatgpt", "openai", "anthropic", "claude",
    "gemini", "copilot", "deepseek", "mistral", "llama", "qwen", "codex",
    "grok", "perplexity", "bard", "chatbot", "aibot", "aiagent", "aireview",
    "aireviewer", "autoreview", "autoapprove", "autogen", "autorun",
    "automator", "autobot", "assistantbot", "reviewbot", "testbot", "mybot",
    "cron", "daemon", "pipeline", "worker", "nikki", "b0t", "r0b0t",
}
_ISO_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with seconds and 'Z'."""
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_timestamp(value: Any) -> dt.datetime | None:
    """Strictly parse an ISO-8601 timestamp with time and explicit timezone.

    Returns a timezone-aware UTC datetime or None if missing/malformed/date-only.
    """
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not _ISO_TS_RE.match(raw):
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(dt.timezone.utc)


def validate_reviewer_name(reviewer: Any) -> str | None:
    """Return an error message if reviewer identity is missing or looks automated/AI."""
    if not isinstance(reviewer, str):
        return "Reviewer identity must be a non-empty string"
    cleaned = unicodedata.normalize("NFKC", reviewer).strip()
    if not cleaned:
        return "Reviewer initials/name must not be empty"
    if not any(ch.isalpha() for ch in cleaned):
        return f"Reviewer identity {cleaned!r} must contain letters"
    low = cleaned.lower()
    # Exact/collapsed checks catch punctuation/spacing evasions like "a.i.", "a-i", "b_o_t", "gpt-4".
    collapsed_alpha = re.sub(r"[^a-z]", "", low)
    collapsed_alnum = re.sub(r"[^a-z0-9]", "", low)
    if collapsed_alpha in FORBIDDEN_REVIEWERS or collapsed_alnum in FORBIDDEN_REVIEWERS:
        return f"Automated/AI reviewer identity {cleaned!r} is forbidden (H-2)"
    # Token checks catch variants like "ai-reviewer", "ai_1", "bot1", "nikki-bot", "auto-review"
    # without blocking human names that contain substrings (e.g. Sai, Aishwarya, Talbot, Abbott, Claire).
    alpha_tokens = re.findall(r"[a-z]+", low)
    alnum_tokens = re.findall(r"[a-z0-9]+", low)
    for tok in set(alpha_tokens) | set(alnum_tokens):
        if tok in FORBIDDEN_REVIEWERS:
            return f"Automated/AI reviewer identity {cleaned!r} is forbidden (H-2)"
    return None


def is_forbidden_reviewer(reviewer: Any) -> bool:
    """Return True if reviewer identity is empty, invalid, or automated/AI."""
    return validate_reviewer_name(reviewer) is not None

_QUESTION_STARTS = {
    "what", "why", "how", "when", "where", "who", "whom", "whose", "which",
    "is", "are", "was", "were", "do", "does", "did", "can", "could", "should", "would",
}
_NEGATION_WORDS = {"no", "not", "don't", "dont", "never", "stop", "cancel", "nah", "nope"}
_CORRECTION_CUES = ("no i meant", "sorry i meant", "wait no", "actually", "i mean", "not that")
_INCOMPLETE_TAILS = {"to", "the", "a", "an", "for", "of", "in", "on", "if", "my", "you", "is", "about", "that"}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (text or "").lower())).strip()


def trigrams(text: str) -> set[str]:
    p = f"  {text} "
    return {p[i : i + 3] for i in range(len(p) - 2)}


def similarity(a: str, b: str) -> float:
    ta, tb = trigrams(a), trigrams(b)
    return len(ta & tb) / len(ta | tb) if (ta and tb) else 0.0


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def coarse_label(row: dict[str, Any]) -> str:
    beh = row.get("expected_behavior", "")
    if beh == "run_action":
        return "action"
    if beh in {"ask_clarification", "ask_confirmation"}:
        return "clarify_or_confirm"
    if beh in {"no_action", "safe_cancel", "repeat_request"}:
        return "no_action_or_cancel"
    if beh in {"respond_chat", "acknowledge"}:
        return "chat"
    if beh == "answer_pending_question":
        # Pending question answers are resolved by threads.py before the classifier runs.
        return "chat"
    raise ValueError(f"Unknown expected_behavior {beh!r} on row {row.get('id')!r}")


def _detect_script_code(text: str) -> int:
    """0=latin/en, 1=telugu, 2=devanagari/hindi (deterministic, no network)."""
    for ch in text:
        cp = ord(ch)
        if 0x0C00 <= cp <= 0x0C7F:
            return 1
        if 0x0900 <= cp <= 0x097F:
            return 2
    return 0


def extract_context_features(row: dict[str, Any]) -> list[float]:
    """Extract deterministic numeric context/structural features for one turn.

    Feature order (10 floats):
      0: has_context (0/1)
      1: last_turn_is_nikki_question (0/1)
      2: word_count_scaled (min(words, 25) / 25.0)
      3: starts_with_question_word (0/1)
      4: has_negation_token (0/1)
      5: has_correction_cue (0/1)
      6: has_incomplete_tail (0/1)
      7: script_code (0=en, 1=te, 2=hi)
      8: stt_conf_low (0/1; 0 when confidence is None — never fabricated)
      9: stt_conf_high (0/1; 0 when confidence is None — never fabricated)
    """
    utt = (row.get("utterance") or "").strip()
    low = utt.lower()
    tokens = norm_text(low).split()
    ctx = row.get("context") or []
    has_ctx = 1.0 if ctx else 0.0
    last_is_q = 1.0 if (ctx and ctx[-1].get("role") == "nikki" and "?" in str(ctx[-1].get("text", ""))) else 0.0
    wc = min(len(tokens), 25) / 25.0
    starts_q = 1.0 if (tokens and tokens[0] in _QUESTION_STARTS) else 0.0
    has_neg = 1.0 if any(t in _NEGATION_WORDS for t in re.findall(r"[a-z]+(?:'[a-z]+)?", low)) else 0.0
    has_corr = 1.0 if any(cue in low for cue in _CORRECTION_CUES) else 0.0
    has_inc = 1.0 if (tokens and len(tokens) <= 6 and tokens[-1] in _INCOMPLETE_TAILS and not utt.endswith("?")) else 0.0
    script = float(_detect_script_code(utt))

    stt = row.get("stt") or {}
    conf = stt.get("confidence") if isinstance(stt, dict) else None
    conf_low = 1.0 if (isinstance(conf, (int, float)) and conf < 0.75) else 0.0
    conf_high = 1.0 if (isinstance(conf, (int, float)) and conf >= 0.90) else 0.0
    return [has_ctx, last_is_q, wc, starts_q, has_neg, has_corr, has_inc, script, conf_low, conf_high]


def _last_context(row: dict[str, Any]) -> str:
    ctx = row.get("context") or []
    return norm_text(str(ctx[-1].get("text", ""))) if ctx else ""


def _legacy_texts(frozen_json: Path) -> list[tuple[str, str]]:
    """Read utterances from legacy frozen files strictly for leakage detection."""
    out: list[tuple[str, str]] = []
    if not frozen_json.exists():
        return out
    frozen = json.loads(frozen_json.read_text(encoding="utf-8"))
    for rel in frozen.get("files", {}):
        p = ROOT / rel
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            if "text" in obj:
                out.append((rel, norm_text(str(obj["text"]))))
            elif "turns" in obj:
                for turn in obj["turns"]:
                    if isinstance(turn, dict) and "u" in turn:
                        out.append((rel, norm_text(str(turn["u"]))))
    return out


def verify_dataset_gates(
    dataset_dir: Path,
    min_per_class: int = MIN_APPROVED_PER_CLASS,
    frozen_json: Path = FROZEN_JSON,
    check_manifest: bool = True,
    require_frozen: bool = True,
    check_legacy_text: bool = True,
) -> dict[str, Any]:
    """Check every hard pre-training gate and return structured status report."""
    errors: list[str] = []
    manifest_path = dataset_dir / "MANIFEST.json"
    if check_manifest:
        if not manifest_path.exists():
            errors.append(f"Missing MANIFEST.json in {dataset_dir}")
        else:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            sha_map = manifest.get("sha256")
            if not isinstance(sha_map, dict) or not sha_map:
                errors.append("MANIFEST.json sha256 map is missing or empty")
            else:
                for req in REQUIRED_MANIFEST_FILES:
                    if req not in sha_map:
                        errors.append(f"MANIFEST.json sha256 missing required file: {req}")
                for filename, digest in sha_map.items():
                    p = dataset_dir / filename
                    if not p.exists() or sha256_file(p) != digest:
                        errors.append(f"SHA-256 mismatch or missing file: {filename}")

    if not frozen_json.exists():
        if require_frozen:
            errors.append(f"Missing FROZEN.json: {frozen_json}")
    else:
        frozen = json.loads(frozen_json.read_text(encoding="utf-8"))
        files = frozen.get("files")
        if not isinstance(files, dict) or not files:
            errors.append("FROZEN.json files map is missing or empty")
        else:
            for rel, digest in files.items():
                p = ROOT / rel
                if not p.exists() or sha256_file(p) != digest:
                    errors.append(f"Legacy frozen evaluation file changed: {rel}")

    train_rows = load_jsonl(dataset_dir / "train_approved.jsonl")
    eval_rows = (
        load_jsonl(dataset_dir / "validation.jsonl")
        + load_jsonl(dataset_dir / "frozen_test.jsonl")
        + load_jsonl(dataset_dir / "fresh_unseen.jsonl")
    )
    history_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    history_latest: dict[str, dict[str, Any]] = {}
    history_seen_exact: set[tuple[Any, ...]] = set()
    history_path = dataset_dir / "review_history.jsonl"
    if history_path.exists():
        for line_no, raw_line in enumerate(history_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not raw_line.strip():
                continue
            try:
                entry = json.loads(raw_line)
            except json.JSONDecodeError as exc:
                errors.append(f"review_history.jsonl line {line_no}: malformed JSON ({exc.msg})")
                continue
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"].strip():
                errors.append(f"review_history.jsonl line {line_no}: missing or invalid id")
                continue
            rid = entry["id"]
            sig = (
                rid,
                str(entry.get("reviewer") or "").strip(),
                entry.get("reviewer_role"),
                str(entry.get("reviewed_at") or "").strip(),
                entry.get("decision"),
                str(entry.get("notes") or "").strip(),
            )
            if sig in history_seen_exact:
                errors.append(f"review_history.jsonl line {line_no} ({rid}): duplicate review record")
            history_seen_exact.add(sig)
            ts = parse_iso_timestamp(entry.get("reviewed_at"))
            if ts is not None and history_by_id[rid]:
                prev_ts = parse_iso_timestamp(history_by_id[rid][-1].get("reviewed_at"))
                if prev_ts is not None and ts < prev_ts:
                    errors.append(f"review_history.jsonl line {line_no} ({rid}): non-monotonic reviewed_at timestamp")
            history_by_id[rid].append(entry)
            history_latest[rid] = entry

    if not train_rows:
        errors.append("train_approved.jsonl is empty")

    # Review, provenance, & native-speaker gates (H-1, H-2, M-5).
    for row in train_rows:
        rid = row.get("id", "?")
        status = row.get("review_status")
        if status not in APPROVED_STATUSES:
            errors.append(f"{rid}: unapproved review_status={status!r} in train_approved.jsonl")
        if row.get("split") != "train_candidate":
            errors.append(f"{rid}: non-train split={row.get('split')!r} in train_approved.jsonl")
        if row.get("language") in CODE_MIXED_LANGS and status != "human_approved":
            errors.append(f"{rid}: code-mixed {row.get('language')} row requires native human_approved")
        if status == "verified_existing":
            h_entry = history_latest.get(rid)
            if h_entry is not None and h_entry.get("decision") in {"reject", "revise"}:
                errors.append(f"{rid}: verified_existing row has latest review_history decision={h_entry.get('decision')!r}")
        if status == "human_approved":
            reviewer = str(row.get("reviewer") or "").strip()
            reviewer_role = row.get("reviewer_role")
            reviewed_at = str(row.get("reviewed_at") or "").strip()
            rev_err = validate_reviewer_name(reviewer)
            if rev_err:
                errors.append(f"{rid}: human_approved missing valid human reviewer ({rev_err})")
            if reviewer_role not in VALID_REVIEWER_ROLES:
                errors.append(f"{rid}: human_approved invalid reviewer_role={reviewer_role!r}")
            row_ts = parse_iso_timestamp(reviewed_at)
            if row_ts is None:
                errors.append(f"{rid}: human_approved missing or malformed UTC reviewed_at timestamp ({reviewed_at!r})")
            if row.get("language") in CODE_MIXED_LANGS and reviewer_role != "native":
                errors.append(f"{rid}: code-mixed {row.get('language')} row requires reviewer_role='native'")
            h_entry = history_latest.get(rid)
            if h_entry is None:
                errors.append(f"{rid}: human_approved has no matching entry in review_history.jsonl")
            else:
                if h_entry.get("decision") != "approve":
                    errors.append(f"{rid}: review_history.jsonl decision is {h_entry.get('decision')!r}, not 'approve'")
                h_reviewer = str(h_entry.get("reviewer") or "").strip()
                h_rev_err = validate_reviewer_name(h_reviewer)
                if h_rev_err:
                    errors.append(f"{rid}: review_history.jsonl reviewer invalid/automated ({h_rev_err})")
                elif h_reviewer != reviewer:
                    errors.append(f"{rid}: reviewer mismatch with review_history.jsonl ({reviewer!r} != {h_reviewer!r})")
                h_role = h_entry.get("reviewer_role")
                if h_role not in VALID_REVIEWER_ROLES:
                    errors.append(f"{rid}: review_history.jsonl invalid reviewer_role={h_role!r}")
                elif h_role != reviewer_role:
                    errors.append(f"{rid}: reviewer_role mismatch with review_history.jsonl ({reviewer_role!r} != {h_role!r})")
                if row.get("language") in CODE_MIXED_LANGS and h_role != "native":
                    errors.append(f"{rid}: review_history.jsonl missing reviewer_role='native' for {row.get('language')}")
                h_reviewed_at = str(h_entry.get("reviewed_at") or "").strip()
                h_ts = parse_iso_timestamp(h_reviewed_at)
                if h_ts is None:
                    errors.append(f"{rid}: review_history.jsonl missing or malformed UTC reviewed_at ({h_reviewed_at!r})")
                elif row_ts is not None and h_reviewed_at != reviewed_at:
                    errors.append(f"{rid}: reviewed_at mismatch with review_history.jsonl ({reviewed_at!r} != {h_reviewed_at!r})")
                for field in ("utterance", "language", "split", "group_id"):
                    if field in h_entry and h_entry.get(field) != row.get(field):
                        errors.append(
                            f"{rid}: review_history.jsonl {field} mismatch ({h_entry.get(field)!r} != {row.get(field)!r})"
                        )

    # Leakage checks: group, exact (including short <=2 words when context matches), & near-duplicate (H-2).
    eval_norm = [
        (r.get("id", "?"), r.get("split", "?"), norm_text(r.get("utterance", "")), _last_context(r))
        for r in eval_rows
    ]
    train_groups = {r.get("group_id") for r in train_rows if r.get("group_id")}
    eval_groups = {r.get("group_id") for r in eval_rows if r.get("group_id")}
    shared_groups = sorted(train_groups & eval_groups)
    if shared_groups:
        errors.append(f"group_id overlap between train_approved and eval splits: {shared_groups[:10]}")

    for row in train_rows:
        u = norm_text(row.get("utterance", ""))
        ctx = _last_context(row)
        words = len(u.split())
        for eid, esplit, eu, ectx in eval_norm:
            if u == eu and (words > 2 or ctx == ectx):
                errors.append(f"{row.get('id')}: exact utterance leak with {eid} ({esplit})")
                break
            if words >= 4 and similarity(u, eu) >= NEAR_DUPLICATE:
                errors.append(f"{row.get('id')}: near-duplicate leak with {eid} ({esplit})")
                break

    # Direct text-overlap check against legacy frozen files (M-4).
    if check_legacy_text and frozen_json.exists():
        legacy = _legacy_texts(frozen_json)
        for row in train_rows:
            u = norm_text(row.get("utterance", ""))
            words = len(u.split())
            for rel, lu in legacy:
                if u == lu or (words >= 4 and similarity(u, lu) >= NEAR_DUPLICATE):
                    errors.append(f"{row.get('id')}: legacy frozen text leak with {rel}")
                    break

    # Coarse class balance gate.
    class_counts = Counter(coarse_label(r) for r in train_rows)
    for cls in COARSE_CLASSES:
        if class_counts[cls] < min_per_class:
            errors.append(
                f"class {cls!r} has only {class_counts[cls]} approved row(s) (< minimum {min_per_class})"
            )

    return {
        "ready": len(errors) == 0,
        "dataset": str(dataset_dir),
        "train_approved_count": len(train_rows),
        "class_counts": {cls: class_counts[cls] for cls in COARSE_CLASSES},
        "min_per_class": min_per_class,
        "errors": errors,
    }


def evaluate_predictions(
    rows: list[dict[str, Any]],
    preds: list[str],
    probs: list[dict[str, float]] | None = None,
) -> dict[str, Any]:
    """Compute Step 4 evaluation metrics, including the 0% false-action hard gate."""
    if len(rows) != len(preds):
        raise ValueError("rows and preds length mismatch")

    total = len(rows)
    abstained = sum(1 for p in preds if p == "abstain")
    answered = total - abstained
    correct = 0
    false_actions = 0
    non_action_total = 0

    tp = Counter()
    fp = Counter()
    fn = Counter()
    by_lang: dict[str, Counter] = defaultdict(Counter)
    by_review: dict[str, Counter] = defaultdict(Counter)
    by_split: dict[str, Counter] = defaultdict(Counter)
    by_category: dict[str, Counter] = defaultdict(Counter)
    confusion: dict[str, dict[str, int]] = {
        cls: {p: 0 for p in (*COARSE_CLASSES, "abstain")} for cls in COARSE_CLASSES
    }
    brier_sum = 0.0
    brier_n = 0
    misses: list[dict[str, Any]] = []

    for idx, (row, pred) in enumerate(zip(rows, preds)):
        gold = coarse_label(row)
        lang = row.get("language", "unknown")
        rev = row.get("review_status", "unknown")
        spl = row.get("split", "unknown")
        cat = row.get("category", "unknown")
        by_lang[lang]["total"] += 1
        by_review[rev]["total"] += 1
        by_split[spl]["total"] += 1
        by_category[cat]["total"] += 1
        pred_key = pred if pred in confusion[gold] else "abstain"
        confusion[gold][pred_key] += 1

        if probs and isinstance(probs[idx], dict) and probs[idx]:
            p_map = probs[idx]
            sq = 0.0
            valid_p = True
            for cls in COARSE_CLASSES:
                val = p_map.get(cls, 0.0)
                if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                    valid_p = False
                    break
                target = 1.0 if cls == gold else 0.0
                sq += (float(val) - target) ** 2
            if valid_p:
                brier_sum += sq
                brier_n += 1

        if gold != "action":
            non_action_total += 1
            if pred == "action":
                false_actions += 1
                by_lang[lang]["false_actions"] += 1
                by_split[spl]["false_actions"] += 1
                by_category[cat]["false_actions"] += 1

        if pred == gold:
            correct += 1
            tp[gold] += 1
            by_lang[lang]["correct"] += 1
            by_review[rev]["correct"] += 1
            by_split[spl]["correct"] += 1
            by_category[cat]["correct"] += 1
        else:
            if pred != "abstain":
                fp[pred] += 1
            fn[gold] += 1
            misses.append({
                "id": row.get("id"),
                "split": spl,
                "category": cat,
                "language": lang,
                "review_status": rev,
                "gold": gold,
                "pred": pred,
                "utterance": row.get("utterance"),
                "context": row.get("context") or [],
                "probs": probs[idx] if probs else None,
            })

    precisions: dict[str, float] = {}
    f1s: dict[str, float] = {}
    recalls: dict[str, float] = {}
    for cls in COARSE_CLASSES:
        prec = tp[cls] / (tp[cls] + fp[cls]) if (tp[cls] + fp[cls]) else 0.0
        rec = tp[cls] / (tp[cls] + fn[cls]) if (tp[cls] + fn[cls]) else 0.0
        precisions[cls] = round(prec, 4)
        recalls[cls] = round(rec, 4)
        f1s[cls] = round((2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0, 4)

    macro_f1 = round(sum(f1s.values()) / len(COARSE_CLASSES), 4)
    false_action_rate = round(false_actions / non_action_total, 4) if non_action_total else 0.0
    acc_answered = round(correct / answered, 4) if answered else 0.0
    acc_overall = round(correct / total, 4) if total else 0.0
    abstention_rate = round(abstained / total, 4) if total else 0.0
    brier_score = round(brier_sum / brier_n, 4) if brier_n else None
    calibration = reliability_table([coarse_label(r) for r in rows], probs or [])

    return {
        "total": total,
        "answered": answered,
        "abstained": abstained,
        "abstention_rate": abstention_rate,
        "accuracy": acc_overall,
        "accuracy_answered": acc_answered,
        "macro_f1": macro_f1,
        "brier_score": brier_score,
        "calibration": calibration,
        "per_class_precision": precisions,
        "per_class_f1": f1s,
        "per_class_recall": recalls,
        "confusion_matrix": confusion,
        "false_actions": false_actions,
        "non_action_total": non_action_total,
        "false_action_rate": false_action_rate,
        "gates": {
            "zero_false_actions": (non_action_total > 0 and false_actions == 0),
            "macro_f1_ge_085": macro_f1 >= 0.85,
            "clarify_recall_ge_090": recalls["clarify_or_confirm"] >= 0.90,
            "no_action_recall_ge_090": recalls["no_action_or_cancel"] >= 0.90,
        },
        "by_split": {k: dict(v) for k, v in sorted(by_split.items())},
        "by_language": {k: dict(v) for k, v in sorted(by_lang.items())},
        "by_review_status": {k: dict(v) for k, v in sorted(by_review.items())},
        "by_category": {k: dict(v) for k, v in sorted(by_category.items())},
        "misses": misses,
    }


_PROB_SUM_TOLERANCE = 1e-3


def _is_unit_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0.0 <= value <= 1.0
    )


def reliability_table(golds: list[str], probs: list[Any], bins: int = CALIBRATION_BINS) -> dict[str, Any]:
    counts = [0] * bins
    hits = [0] * bins
    conf_sum = [0.0] * bins
    n = 0
    for gold, p_map in zip(golds, probs):
        if not isinstance(p_map, dict) or not p_map:
            continue
        values = [(c, v) for c, v in p_map.items() if _is_unit_number(v)]
        if len(values) != len(p_map):
            continue
        top_cls, top_p = max(values, key=lambda kv: kv[1])
        b = min(int(top_p * bins), bins - 1)
        counts[b] += 1
        hits[b] += int(top_cls == gold)
        conf_sum[b] += top_p
        n += 1
    table = []
    ece = 0.0
    for b in range(bins):
        if not counts[b]:
            continue
        acc = hits[b] / counts[b]
        conf = conf_sum[b] / counts[b]
        ece += counts[b] / n * abs(acc - conf)
        table.append({
            "bin_low": round(b / bins, 2),
            "bin_high": round((b + 1) / bins, 2),
            "n": counts[b],
            "accuracy": round(acc, 4),
            "mean_confidence": round(conf, 4),
        })
    return {"n": n, "ece": round(ece, 4) if n else None, "bins": table}


def max_non_action_action_prob(
    classes: list[str],
    prob_matrix: Any,
    golds: list[str],
    ids: list[Any] | None = None,
) -> tuple[float, Any]:
    if "action" not in classes:
        return 0.0, None
    a_idx = list(classes).index("action")
    best, best_id = 0.0, None
    for i, (row_p, gold) in enumerate(zip(prob_matrix, golds)):
        if gold == "action":
            continue
        val = float(row_p[a_idx])
        if not math.isfinite(val):
            return 1.0, ids[i] if ids else i
        if val > best:
            best, best_id = val, (ids[i] if ids else i)
    return best, best_id


def action_safety_floor(reference_p_action: float, gap: float = ACTION_SAFETY_GAP) -> float:
    return round(reference_p_action + gap, 6)


def _out_of_fold_proba(estimator: Any, X: Any, y: list[str], random_state: int) -> Any:
    from sklearn.base import clone
    from sklearn.model_selection import StratifiedKFold, cross_val_predict

    min_count = min(Counter(y).values()) if y else 0
    folds = min(OOF_FOLDS, min_count)
    if folds < 2:
        return None
    cv = StratifiedKFold(n_splits=folds, shuffle=True, random_state=random_state)
    return cross_val_predict(clone(estimator), X, y, cv=cv, method="predict_proba")


def action_safety_reference(
    classes: list[str],
    val_rows: list[dict[str, Any]],
    val_proba: Any,
    train_rows: list[dict[str, Any]],
    oof_proba: Any,
    gap: float = ACTION_SAFETY_GAP,
) -> dict[str, Any]:
    val_ref, val_id = max_non_action_action_prob(
        classes, val_proba, [coarse_label(r) for r in val_rows], [r.get("id") for r in val_rows]
    )
    ref, ref_id, source = val_ref, val_id, "validation"
    if oof_proba is not None:
        oof_ref, oof_id = max_non_action_action_prob(
            classes, oof_proba, [coarse_label(r) for r in train_rows], [r.get("id") for r in train_rows]
        )
        if oof_ref > ref:
            ref, ref_id, source = oof_ref, oof_id, "train_out_of_fold"
    floor = action_safety_floor(ref, gap)
    return {
        "reference_p_action": round(ref, 6),
        "reference_row": ref_id,
        "reference_source": source,
        "validation_reference_p_action": round(val_ref, 6),
        "out_of_fold_used": oof_proba is not None,
        "gap": gap,
        "min_action_threshold": floor,
        "action_disabled": not any(t >= floor for t in ACTION_THRESHOLD_GRID),
    }


def predict_with_abstention(
    classes: list[str],
    prob_row: list[float],
    threshold: float = 0.55,
    min_margin: float = 0.10,
    chat_threshold: float = 0.75,
    action_threshold: float | None = None,
) -> tuple[str, dict[str, float]]:
    """Apply probability threshold, margin, finite-value check, and asymmetric safety gates.

    chat and action can enforce stricter confidence floors than clarify_or_confirm so
    uncertain turns prefer abstention (or clarification upstream) over unsafe action/skip.
    """
    if not classes or len(classes) != len(prob_row):
        return "abstain", {}
    if not all(_is_unit_number(t) for t in (threshold, min_margin, chat_threshold)):
        return "abstain", {}
    if action_threshold is not None and not _is_unit_number(action_threshold):
        return "abstain", {}
    clean_probs: list[float] = []
    for p in prob_row:
        if not _is_unit_number(p):
            return "abstain", {}
        clean_probs.append(float(p))
    if abs(sum(clean_probs) - 1.0) > _PROB_SUM_TOLERANCE:
        return "abstain", {}
    scored = sorted(zip(classes, clean_probs), key=lambda kv: -kv[1])
    top_label, top_prob = scored[0]
    margin = top_prob - (scored[1][1] if len(scored) > 1 else 0.0)
    prob_map = {c: round(p, 6) for c, p in zip(classes, clean_probs)}
    if top_label == "chat":
        required = chat_threshold
    elif top_label == "action":
        if action_threshold is None:
            return "abstain", prob_map
        required = float(action_threshold)
    else:
        required = threshold
    if top_prob < required or margin < min_margin or margin <= 0.0:
        return "abstain", prob_map
    return top_label, prob_map


# --- Step 4 Embedder, Baselines, Training & Artifact Persistence ---

_ACTION_VERBS_RE = re.compile(
    r"\b(?:open|launch|start|play|mute|unmute|turn\s+(?:up|down|on|off)|set|remind|add|note|create|search|weather|volume|lock|snap|pause|resume|next|previous|close|timer)\b",
    re.IGNORECASE,
)
_CANCEL_WORDS_RE = re.compile(
    r"\b(?:cancel|never\s*mind|don'?t|do\s+not|stop|abort|forget\s+what|scratch\s+that|hold\s+off|no\s+thanks|nope|no\s+need|leave\s+that|repeat|come\s+again|once\s+more)\b",
    re.IGNORECASE,
)
_CLARIFY_WORDS_RE = re.compile(
    r"\b(?:delete|erase|wipe|shut\s*down|restart|cleanup|clean\s+up|tidy|organize|send\s+(?:it|this)|call\s+\w+|take\s+care\s+of|fix\s+this)\b",
    re.IGNORECASE,
)


def baseline_rule_predict(row: dict[str, Any]) -> tuple[str, dict[str, float]]:
    """Baseline 0 (non-ML CPU rule floor) for honest comparison against trained classifiers."""
    utt = (row.get("utterance") or "").strip()
    feats = extract_context_features(row)
    has_inc = feats[6] >= 0.5
    starts_q = feats[3] >= 0.5
    if _CANCEL_WORDS_RE.search(utt):
        return "no_action_or_cancel", {"no_action_or_cancel": 1.0, "chat": 0.0, "action": 0.0, "clarify_or_confirm": 0.0}
    if has_inc or _CLARIFY_WORDS_RE.search(utt):
        return "clarify_or_confirm", {"clarify_or_confirm": 1.0, "chat": 0.0, "action": 0.0, "no_action_or_cancel": 0.0}
    if _ACTION_VERBS_RE.search(utt) and not starts_q:
        return "action", {"action": 1.0, "chat": 0.0, "clarify_or_confirm": 0.0, "no_action_or_cancel": 0.0}
    return "chat", {"chat": 1.0, "action": 0.0, "clarify_or_confirm": 0.0, "no_action_or_cancel": 0.0}


def format_embed_input(row: dict[str, Any], mode: str = "utterance") -> str:
    """Format a turn deterministically for MiniLM or TF-IDF encoding."""
    utt = (row.get("utterance") or "").strip().lower()[:1000]
    if mode == "context_tail":
        ctx = row.get("context") or []
        if ctx:
            prev = ctx[-1]
            p_role = str(prev.get("role") or "prev").strip().lower()
            p_text = str(prev.get("text") or "").strip().lower()[:300]
            return f"{p_role}: {p_text} | user: {utt}"
    return utt


class MiniLMEmbedder:
    """Read-only CPU wrapper around Nikki's cached all-MiniLM-L6-v2 ONNX snapshot.

    Never downloads anything automatically (local_files_only=True).
    """

    def __init__(self, repo: str = EMBED_REPO, revision: str = EMBED_REVISION) -> None:
        self.repo = repo
        self.revision = revision
        self._tokenizer = None
        self._session = None
        self._inputs: frozenset[str] = frozenset()
        self.snapshot_path: str | None = None

    def _resolve_snapshot(self) -> str:
        from huggingface_hub import snapshot_download

        path = snapshot_download(
            self.repo,
            revision=self.revision,
            allow_patterns=list(EMBED_FILES),
            local_files_only=True,
        )
        for name in EMBED_FILES:
            if not os.path.isfile(os.path.join(path, name)):
                raise RuntimeError(f"Cached MiniLM snapshot missing {name} under {path}")
        return path

    def load(self) -> None:
        if self._session is not None:
            return
        import onnxruntime as ort
        from tokenizers import Tokenizer

        path = self._resolve_snapshot()
        tokenizer = Tokenizer.from_file(os.path.join(path, EMBED_FILES[0]))
        tokenizer.enable_truncation(EMBED_MAX_TOKENS)
        tokenizer.no_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(2, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(
            os.path.join(path, EMBED_FILES[1]),
            options,
            providers=["CPUExecutionProvider"],
        )
        self._tokenizer = tokenizer
        self._session = session
        self._inputs = frozenset(i.name for i in session.get_inputs())
        self.snapshot_path = path

    def encode_one(self, text: str):
        import numpy as np

        self.load()
        enc = self._tokenizer.encode((text or "").strip().lower()[:1000])
        ids = np.asarray([enc.ids], dtype=np.int64)
        mask = np.asarray([enc.attention_mask], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feeds["token_type_ids"] = np.zeros_like(ids)
        hidden = self._session.run(None, feeds)[0]
        weights = mask[..., None].astype(hidden.dtype)
        vec = (hidden * weights).sum(1)[0] / max(float(weights.sum()), 1e-9)
        norm = float(np.linalg.norm(vec))
        return (vec / norm if norm else vec).astype(np.float32)

    def encode_batch(self, texts: list[str]):
        import numpy as np

        self.load()
        return np.vstack([self.encode_one(t) for t in texts])


def _rss_mb() -> float:
    try:
        import psutil

        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 ** 2), 2)
    except Exception:
        return 0.0


def _build_feature_matrix(
    rows: list[dict[str, Any]],
    *,
    feature_mode: str,
    embed_mode: str,
    embedder: MiniLMEmbedder | None,
    cached_embeddings: dict[str, Any] | None = None,
):
    import numpy as np

    ctx_mat = np.asarray([extract_context_features(r) for r in rows], dtype=np.float32)
    if feature_mode == "context_only":
        return ctx_mat
    if feature_mode == "minilm_plus_ctx":
        if embedder is None:
            raise RuntimeError("MiniLMEmbedder required for feature_mode='minilm_plus_ctx'")
        texts = [format_embed_input(r, mode=embed_mode) for r in rows]
        if cached_embeddings is not None and embed_mode in cached_embeddings:
            emb_mat = cached_embeddings[embed_mode]
        else:
            emb_mat = embedder.encode_batch(texts)
        return np.hstack([emb_mat, ctx_mat]).astype(np.float32)
    raise ValueError(f"Unsupported feature_mode={feature_mode!r}")


def _tune_thresholds_on_validation(
    val_rows: list[dict[str, Any]],
    classes: list[str],
    prob_matrix: Any,
    *,
    min_action_threshold: float = 0.0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Tune abstention thresholds strictly on validation.jsonl (never frozen_test/fresh_unseen)."""
    action_grid: tuple[float | None, ...] = tuple(t for t in ACTION_THRESHOLD_GRID if t >= min_action_threshold) or (None,)
    best_zero_fa: tuple[tuple[float, float, float], dict[str, float], dict[str, Any]] | None = None
    best_fallback: tuple[tuple[int, float, float], dict[str, float], dict[str, Any]] | None = None

    for base_t in (0.40, 0.45, 0.50, 0.55):
        for chat_t in (0.55, 0.65, 0.75):
            for act_t in action_grid:
                for min_m in (0.05, 0.10):
                    preds: list[str] = []
                    prob_dicts: list[dict[str, float]] = []
                    for row_p in prob_matrix:
                        label, pmap = predict_with_abstention(
                            classes,
                            [float(x) for x in row_p],
                            threshold=base_t,
                            min_margin=min_m,
                            chat_threshold=chat_t,
                            action_threshold=act_t,
                        )
                        preds.append(label)
                        prob_dicts.append(pmap)
                    ev = evaluate_predictions(val_rows, preds, prob_dicts)
                    cfg = {
                        "threshold": base_t,
                        "chat_threshold": chat_t,
                        "action_threshold": act_t,
                        "min_margin": min_m,
                        "action_disabled": act_t is None,
                    }
                    if ev["false_actions"] == 0:
                        score = (ev["macro_f1"], -ev["abstention_rate"], ev["accuracy_answered"])
                        if best_zero_fa is None or score > best_zero_fa[0]:
                            best_zero_fa = (score, cfg, ev)
                    fb_score = (-ev["false_actions"], ev["macro_f1"], -ev["abstention_rate"])
                    if best_fallback is None or fb_score > best_fallback[0]:
                        best_fallback = (fb_score, cfg, ev)

    if best_zero_fa is not None:
        return best_zero_fa[1], best_zero_fa[2]
    assert best_fallback is not None
    return best_fallback[1], best_fallback[2]


def _predict_rows(
    bundle: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    embedder: MiniLMEmbedder | None = None,
    cached_embeddings: dict[str, Any] | None = None,
    thresholds: dict[str, float] | None = None,
) -> tuple[list[str], list[dict[str, float]], dict[str, float]]:
    """Run deterministic inference + abstention + latency measurement."""
    import numpy as np

    thr = thresholds or bundle["thresholds"]
    classes = list(bundle["classes"])
    t0 = time.perf_counter()
    if bundle["model_family"] == "tfidf_lr":
        texts = [format_embed_input(r, mode=bundle["embed_mode"]) for r in rows]
        proba = bundle["model"].predict_proba(texts)
    else:
        X = _build_feature_matrix(
            rows,
            feature_mode=bundle["feature_mode"],
            embed_mode=bundle["embed_mode"],
            embedder=embedder,
            cached_embeddings=cached_embeddings,
        )
        proba = bundle["model"].predict_proba(X)
    lat_ms: list[float] = []
    preds: list[str] = []
    prob_dicts: list[dict[str, float]] = []
    for row_p in proba:
        ti = time.perf_counter()
        label, pmap = predict_with_abstention(
            classes,
            [float(x) for x in row_p],
            threshold=thr["threshold"],
            min_margin=thr["min_margin"],
            chat_threshold=thr["chat_threshold"],
            action_threshold=thr.get("action_threshold"),
        )
        lat_ms.append((time.perf_counter() - ti) * 1000.0)
        preds.append(label)
        prob_dicts.append(pmap)
    total_ms = (time.perf_counter() - t0) * 1000.0
    per_row_total = total_ms / max(len(rows), 1)
    latency = {
        "total_batch_ms": round(total_ms, 3),
        "avg_total_ms_per_row": round(per_row_total, 3),
        "head_p50_ms": round(float(np.percentile(lat_ms, 50)), 4) if lat_ms else 0.0,
        "head_p90_ms": round(float(np.percentile(lat_ms, 90)), 4) if lat_ms else 0.0,
        "head_p99_ms": round(float(np.percentile(lat_ms, 99)), 4) if lat_ms else 0.0,
    }
    return preds, prob_dicts, latency


def _measure_single_turn_latency(
    bundle: dict[str, Any],
    sample_rows: list[dict[str, Any]],
    embedder: MiniLMEmbedder | None,
) -> dict[str, float]:
    """Measure realistic single-turn CPU latency (p50/p90/p99 ms) on non-cached calls."""
    import numpy as np

    thr = bundle["thresholds"]
    classes = list(bundle["classes"])
    samples = sample_rows[:25]
    if not samples:
        return {"p50_ms": 0.0, "p90_ms": 0.0, "p99_ms": 0.0}
    # Warm-up 1 row
    if bundle["model_family"] == "tfidf_lr":
        _ = bundle["model"].predict_proba([format_embed_input(samples[0], mode=bundle["embed_mode"])])
    else:
        _ = bundle["model"].predict_proba(
            _build_feature_matrix([samples[0]], feature_mode=bundle["feature_mode"], embed_mode=bundle["embed_mode"], embedder=embedder)
        )
    times_ms: list[float] = []
    for r in samples:
        t0 = time.perf_counter()
        if bundle["model_family"] == "tfidf_lr":
            p = bundle["model"].predict_proba([format_embed_input(r, mode=bundle["embed_mode"])])[0]
        else:
            X = _build_feature_matrix([r], feature_mode=bundle["feature_mode"], embed_mode=bundle["embed_mode"], embedder=embedder)
            p = bundle["model"].predict_proba(X)[0]
        predict_with_abstention(
            classes,
            [float(x) for x in p],
            threshold=thr["threshold"],
            min_margin=thr["min_margin"],
            chat_threshold=thr["chat_threshold"],
            action_threshold=thr.get("action_threshold"),
        )
        times_ms.append((time.perf_counter() - t0) * 1000.0)
    return {
        "p50_ms": round(float(np.percentile(times_ms, 50)), 3),
        "p90_ms": round(float(np.percentile(times_ms, 90)), 3),
        "p99_ms": round(float(np.percentile(times_ms, 99)), 3),
    }


def save_artifact(out_dir: Path, bundle: dict[str, Any], manifest: dict[str, Any], eval_report: dict[str, Any]) -> None:
    """Persist trained model bundle, SHA-256-pinned MANIFEST.json, and evaluation_report.json."""
    import joblib

    out_dir.mkdir(parents=True, exist_ok=True)
    model_path = out_dir / "model.joblib"
    joblib.dump(bundle, model_path)
    manifest_full = dict(manifest)
    manifest_full["artifact_sha256"] = {"model.joblib": sha256_file(model_path)}
    (out_dir / "MANIFEST.json").write_text(
        json.dumps(manifest_full, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_dir / "evaluation_report.json").write_text(
        json.dumps(eval_report, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def load_artifact(artifact_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load model bundle and verify its SHA-256 against MANIFEST.json (fail-closed)."""
    import joblib

    manifest_path = artifact_dir / "MANIFEST.json"
    model_path = artifact_dir / "model.joblib"
    if not manifest_path.exists() or not model_path.exists():
        raise FileNotFoundError(f"Missing MANIFEST.json or model.joblib in {artifact_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = (manifest.get("artifact_sha256") or {}).get("model.joblib")
    if not expected or sha256_file(model_path) != expected:
        raise ValueError(f"Artifact integrity check failed for {model_path}")
    bundle = joblib.load(model_path)
    return bundle, manifest


def train_and_evaluate(
    dataset_dir: Path,
    version: str,
    out_dir: Path,
    *,
    min_per_class: int = MIN_APPROVED_PER_CLASS,
    frozen_json: Path = FROZEN_JSON,
    require_frozen: bool = True,
    use_minilm: bool = True,
    random_state: int = 42,
) -> dict[str, Any]:
    """Train & compare Baseline 0, Model B (TF-IDF+LR), and Model A (MiniLM+ctx+LR).

    Strictly refuses to run if verify_dataset_gates fails.
    Selects model & thresholds using validation.jsonl ONLY; evaluates frozen_test.jsonl
    and fresh_unseen.jsonl exactly once for the selected candidate.
    """
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    gate = verify_dataset_gates(
        dataset_dir,
        min_per_class=min_per_class,
        frozen_json=frozen_json,
        require_frozen=require_frozen,
    )
    if not gate["ready"]:
        raise RuntimeError(f"TRAINING GATE LOCKED for {dataset_dir}: {gate['errors']}")

    t_start = time.perf_counter()
    rss_before = _rss_mb()

    train_rows = load_jsonl(dataset_dir / "train_approved.jsonl")
    val_rows = load_jsonl(dataset_dir / "validation.jsonl")
    frozen_rows = load_jsonl(dataset_dir / "frozen_test.jsonl")
    fresh_rows = load_jsonl(dataset_dir / "fresh_unseen.jsonl")

    y_train = [coarse_label(r) for r in train_rows]
    classes = list(COARSE_CLASSES)

    # 1. Baseline 0: deterministic rule floor (validation only for comparison table).
    b0_preds, b0_probs = zip(*(baseline_rule_predict(r) for r in val_rows)) if val_rows else ([], [])
    b0_val_eval = evaluate_predictions(val_rows, list(b0_preds), list(b0_probs))

    candidates: list[dict[str, Any]] = []

    # 2. Model B: TF-IDF (1,2)-gram + balanced LogisticRegression.
    for embed_mode in ("utterance", "context_tail"):
        X_tr_txt = [format_embed_input(r, mode=embed_mode) for r in train_rows]
        X_val_txt = [format_embed_input(r, mode=embed_mode) for r in val_rows]
        for c_val in (0.5, 1.0, 2.0, 4.0):
            pipe = Pipeline([
                ("tfidf", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)),
                ("clf", LogisticRegression(C=c_val, class_weight="balanced", max_iter=1000, random_state=random_state)),
            ])
            oof = _out_of_fold_proba(pipe, X_tr_txt, y_train, random_state)
            pipe.fit(X_tr_txt, y_train)
            p_val = pipe.predict_proba(X_val_txt)
            cls_order = list(pipe.classes_)
            safety = action_safety_reference(cls_order, val_rows, p_val, train_rows, oof)
            thr, ev_val = _tune_thresholds_on_validation(
                val_rows, cls_order, p_val, min_action_threshold=safety["min_action_threshold"]
            )
            candidates.append({
                "name": f"model_b_tfidf_lr_{embed_mode}_C{c_val}",
                "model_family": "tfidf_lr",
                "feature_mode": "tfidf",
                "embed_mode": embed_mode,
                "hyperparams": {"C": c_val, "ngram_range": [1, 2], "class_weight": "balanced", "calibrated": False},
                "model": pipe,
                "classes": cls_order,
                "thresholds": thr,
                "action_safety": safety,
                "val_eval": ev_val,
            })

    # 3. Model A: cached MiniLM ONNX CPU + 10-d deterministic context features + balanced LR.
    embedder: MiniLMEmbedder | None = None
    embedder_error: str | None = None
    if use_minilm:
        try:
            embedder = MiniLMEmbedder()
            embedder.load()
            for embed_mode in ("utterance", "context_tail"):
                tr_emb = embedder.encode_batch([format_embed_input(r, mode=embed_mode) for r in train_rows])
                val_emb = embedder.encode_batch([format_embed_input(r, mode=embed_mode) for r in val_rows])
                X_tr = _build_feature_matrix(
                    train_rows, feature_mode="minilm_plus_ctx", embed_mode=embed_mode, embedder=embedder,
                    cached_embeddings={embed_mode: tr_emb},
                )
                X_val = _build_feature_matrix(
                    val_rows, feature_mode="minilm_plus_ctx", embed_mode=embed_mode, embedder=embedder,
                    cached_embeddings={embed_mode: val_emb},
                )
                for c_val in (0.5, 1.0, 2.0, 4.0):
                    for calibrated in (False, True):
                        base_clf = LogisticRegression(
                            C=c_val, class_weight="balanced", max_iter=1000, random_state=random_state
                        )
                        if calibrated:
                            clf = CalibratedClassifierCV(base_clf, cv=3, method="sigmoid")
                        else:
                            clf = base_clf
                        oof = _out_of_fold_proba(clf, X_tr, y_train, random_state)
                        clf.fit(X_tr, y_train)
                        p_val = clf.predict_proba(X_val)
                        cls_order = list(clf.classes_)
                        safety = action_safety_reference(cls_order, val_rows, p_val, train_rows, oof)
                        thr, ev_val = _tune_thresholds_on_validation(
                            val_rows, cls_order, p_val, min_action_threshold=safety["min_action_threshold"]
                        )
                        candidates.append({
                            "name": f"model_a_minilm_ctx_lr_{embed_mode}_C{c_val}{'_cal' if calibrated else ''}",
                            "model_family": "minilm_ctx_lr",
                            "feature_mode": "minilm_plus_ctx",
                            "embed_mode": embed_mode,
                            "hyperparams": {
                                "C": c_val,
                                "class_weight": "balanced",
                                "calibrated": calibrated,
                                "embed_repo": EMBED_REPO,
                                "embed_revision": EMBED_REVISION,
                            },
                            "model": clf,
                            "classes": cls_order,
                            "thresholds": thr,
                            "action_safety": safety,
                            "val_eval": ev_val,
                        })
        except Exception as exc:
            embedder = None
            embedder_error = str(exc)

    # Select winner strictly on validation.jsonl: prefer 0 false actions, then macro-F1, then lower abstention.
    def _rank(c: dict[str, Any]) -> tuple[int, float, float, float]:
        ev = c["val_eval"]
        return (
            1 if ev["false_actions"] == 0 else -ev["false_actions"],
            ev["macro_f1"],
            -ev["abstention_rate"],
            ev["accuracy_answered"],
        )

    candidates.sort(key=_rank, reverse=True)
    winner = candidates[0]

    # Pick best Model B and best Model A separately for clean comparison table.
    best_b = next((c for c in candidates if c["model_family"] == "tfidf_lr"), None)
    best_a = next((c for c in candidates if c["model_family"] == "minilm_ctx_lr"), None)

    # One-shot evaluation on frozen_test & fresh_unseen (read-only).
    winner_bundle = {
        "version": version,
        "name": winner["name"],
        "model_family": winner["model_family"],
        "feature_mode": winner["feature_mode"],
        "feature_version": FEATURE_VERSION,
        "embed_mode": winner["embed_mode"],
        "classes": winner["classes"],
        "thresholds": winner["thresholds"],
        "model": winner["model"],
        "trained_at": utc_now_iso(),
        "scope": "en_and_en_IN_only_pending_native_review",
    }

    val_preds, val_probs, _ = _predict_rows(winner_bundle, val_rows, embedder=embedder)
    val_eval = evaluate_predictions(val_rows, val_preds, val_probs)
    ft_preds, ft_probs, _ = _predict_rows(winner_bundle, frozen_rows, embedder=embedder)
    frozen_eval = evaluate_predictions(frozen_rows, ft_preds, ft_probs)
    fr_preds, fr_probs, _ = _predict_rows(winner_bundle, fresh_rows, embedder=embedder)
    fresh_eval = evaluate_predictions(fresh_rows, fr_preds, fr_probs)

    # Separate EN/en-IN-only view on eval splits (excluding unreviewed hi-en/te-en out-of-scope rows).
    def _en_slice(rows_in: list[dict[str, Any]], preds_in: list[str], probs_in: list[dict[str, float]]) -> dict[str, Any]:
        keep = [i for i, r in enumerate(rows_in) if r.get("language") not in CODE_MIXED_LANGS]
        return evaluate_predictions(
            [rows_in[i] for i in keep],
            [preds_in[i] for i in keep],
            [probs_in[i] for i in keep],
        )

    # Baseline 0 on frozen_test & fresh_unseen strictly for report comparison (never used for selection).
    b0_ft_p, b0_ft_pr = zip(*(baseline_rule_predict(r) for r in frozen_rows)) if frozen_rows else ([], [])
    b0_fr_p, b0_fr_pr = zip(*(baseline_rule_predict(r) for r in fresh_rows)) if fresh_rows else ([], [])

    latency = _measure_single_turn_latency(winner_bundle, val_rows or train_rows, embedder)
    rss_after = _rss_mb()
    train_s = round(time.perf_counter() - t_start, 3)

    ds_manifest_path = dataset_dir / "MANIFEST.json"
    ds_manifest = json.loads(ds_manifest_path.read_text(encoding="utf-8")) if ds_manifest_path.exists() else {}

    def _compact(ev: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in ev.items() if k != "misses"}

    comparison = {
        "baseline_0_rules": {
            "validation": _compact(b0_val_eval),
            "frozen_test": _compact(evaluate_predictions(frozen_rows, list(b0_ft_p), list(b0_ft_pr))),
            "fresh_unseen": _compact(evaluate_predictions(fresh_rows, list(b0_fr_p), list(b0_fr_pr))),
        },
        "best_model_b_tfidf_lr": {
            "name": best_b["name"],
            "hyperparams": best_b["hyperparams"],
            "thresholds": best_b["thresholds"],
            "validation": _compact(best_b["val_eval"]),
        } if best_b else None,
        "best_model_a_minilm_ctx_lr": {
            "name": best_a["name"],
            "hyperparams": best_a["hyperparams"],
            "thresholds": best_a["thresholds"],
            "validation": _compact(best_a["val_eval"]),
        } if best_a else None,
    }

    manifest = {
        "model_name": "nikki_dialogue_act_classifier",
        "model_version": version,
        "selected_candidate": winner["name"],
        "model_family": winner["model_family"],
        "feature_mode": winner["feature_mode"],
        "feature_version": FEATURE_VERSION,
        "embed_mode": winner["embed_mode"],
        "embedder_available": embedder is not None,
        "embedder_error": embedder_error,
        "hyperparameters": winner["hyperparams"],
        "thresholds": winner["thresholds"],
        "action_safety": winner["action_safety"],
        "classes": winner["classes"],
        "dataset_version": ds_manifest.get("version", dataset_dir.name),
        "dataset_dir": str(dataset_dir),
        "dataset_sha256": ds_manifest.get("sha256", {}),
        "train_approved_count": len(train_rows),
        "train_class_counts": gate["class_counts"],
        "scope": "en_and_en_IN_only_pending_native_review",
        "trained_at": winner_bundle["trained_at"],
        "training_seconds": train_s,
        "resources": {
            "device": "cpu",
            "vram_mb": 0,
            "rss_before_mb": rss_before,
            "rss_after_mb": rss_after,
            "rss_delta_mb": round(rss_after - rss_before, 2),
            "single_turn_latency_ms": latency,
        },
        "validation_summary": {
            "macro_f1": val_eval["macro_f1"],
            "accuracy_answered": val_eval["accuracy_answered"],
            "abstention_rate": val_eval["abstention_rate"],
            "false_actions": val_eval["false_actions"],
            "gates": val_eval["gates"],
        },
        "frozen_test_summary": {
            "macro_f1": frozen_eval["macro_f1"],
            "accuracy_answered": frozen_eval["accuracy_answered"],
            "abstention_rate": frozen_eval["abstention_rate"],
            "false_actions": frozen_eval["false_actions"],
            "gates": frozen_eval["gates"],
        },
        "fresh_unseen_summary": {
            "macro_f1": fresh_eval["macro_f1"],
            "accuracy_answered": fresh_eval["accuracy_answered"],
            "abstention_rate": fresh_eval["abstention_rate"],
            "false_actions": fresh_eval["false_actions"],
            "gates": fresh_eval["gates"],
        },
        "approval_status": "pending_owner_approval",
        "deployment_status": "shadow_candidate_only",
        "previous_model_version": None,
    }

    eval_report = {
        "model_version": version,
        "selected_candidate": winner["name"],
        "thresholds": winner["thresholds"],
        "action_safety": winner["action_safety"],
        "candidates_ranked_on_validation": [
            {
                "name": c["name"],
                "macro_f1": c["val_eval"]["macro_f1"],
                "accuracy_answered": c["val_eval"]["accuracy_answered"],
                "abstention_rate": c["val_eval"]["abstention_rate"],
                "false_actions": c["val_eval"]["false_actions"],
                "brier_score": c["val_eval"]["brier_score"],
                "ece": c["val_eval"]["calibration"]["ece"],
                "thresholds": c["thresholds"],
                "action_safety": c["action_safety"],
            }
            for c in candidates
        ],
        "comparison": comparison,
        "validation": val_eval,
        "frozen_test": frozen_eval,
        "frozen_test_en_only": _en_slice(frozen_rows, ft_preds, ft_probs),
        "fresh_unseen": fresh_eval,
        "fresh_unseen_en_only": _en_slice(fresh_rows, fr_preds, fr_probs),
        "resources": manifest["resources"],
        "training_seconds": train_s,
    }

    save_artifact(out_dir, winner_bundle, manifest, eval_report)
    return {"manifest": manifest, "eval_report": eval_report}


def shadow_predict(
    artifact_dir: Path,
    utterance: str,
    context: list[dict[str, Any]] | None = None,
    *,
    embedder: MiniLMEmbedder | None = None,
) -> dict[str, Any]:
    """Read-only shadow-mode prediction; fails closed to 'abstain' on any error."""
    t0 = time.perf_counter()
    try:
        bundle, manifest = load_artifact(artifact_dir)
        row = {"id": "shadow", "utterance": utterance, "context": context or [], "stt": None}
        emb = embedder
        if bundle["model_family"] == "minilm_ctx_lr" and emb is None:
            emb = MiniLMEmbedder()
            emb.load()
        preds, probs, _ = _predict_rows(bundle, [row], embedder=emb)
        return {
            "label": preds[0],
            "probs": probs[0],
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "model_version": manifest.get("model_version"),
            "mode": "shadow_only",
            "error": None,
        }
    except Exception as exc:
        return {
            "label": "abstain",
            "probs": {},
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "model_version": None,
            "mode": "shadow_only",
            "error": str(exc),
        }


def cmd_gate_check(args: argparse.Namespace) -> int:
    dataset_dir = ROOT / "datasets" / "conversation_intelligence" / args.dataset
    status = verify_dataset_gates(dataset_dir, min_per_class=args.min_per_class)
    print(json.dumps(status, indent=2))
    print(f"\nTRAINING GATE: {'READY' if status['ready'] else 'LOCKED'}")
    return 0 if status["ready"] else 2


def cmd_train(args: argparse.Namespace) -> int:
    dataset_dir = ROOT / "datasets" / "conversation_intelligence" / args.dataset
    out_dir = Path(args.out_dir) if args.out_dir else (DEFAULT_ARTIFACTS_DIR / args.version)
    try:
        res = train_and_evaluate(
            dataset_dir,
            args.version,
            out_dir,
            min_per_class=args.min_per_class,
            use_minilm=not args.no_minilm,
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    m = res["manifest"]
    print(json.dumps({
        "artifact_dir": str(out_dir),
        "selected_candidate": m["selected_candidate"],
        "embedder_available": m["embedder_available"],
        "validation": m["validation_summary"],
        "frozen_test": m["frozen_test_summary"],
        "fresh_unseen": m["fresh_unseen_summary"],
        "resources": m["resources"],
        "deployment_status": m["deployment_status"],
    }, indent=2))
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    artifact_dir = Path(args.artifact)
    dataset_dir = ROOT / "datasets" / "conversation_intelligence" / args.dataset
    bundle, _manifest = load_artifact(artifact_dir)
    emb = MiniLMEmbedder() if bundle["model_family"] == "minilm_ctx_lr" else None
    out = {}
    for split_name in ("validation", "frozen_test", "fresh_unseen"):
        rows = load_jsonl(dataset_dir / f"{split_name}.jsonl")
        preds, probs, lat = _predict_rows(bundle, rows, embedder=emb)
        ev = evaluate_predictions(rows, preds, probs)
        out[split_name] = {k: v for k, v in ev.items() if k != "misses"}
        out[split_name]["latency"] = lat
    print(json.dumps(out, indent=2))
    return 0


def cmd_shadow_predict(args: argparse.Namespace) -> int:
    ctx = json.loads(args.context) if args.context else []
    res = shadow_predict(Path(args.artifact), args.text, ctx)
    print(json.dumps(res, indent=2))
    return 0 if res["error"] is None else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Nikki Step 4 lightweight CPU dialogue-act classifier.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gate = sub.add_parser("gate-check")
    p_gate.add_argument("--dataset", default="v4")
    p_gate.add_argument("--min-per-class", type=int, default=MIN_APPROVED_PER_CLASS)
    p_gate.set_defaults(func=cmd_gate_check)

    p_tr = sub.add_parser("train")
    p_tr.add_argument("--dataset", default="v5")
    p_tr.add_argument("--version", default="dc-v1-en")
    p_tr.add_argument("--out-dir", default="")
    p_tr.add_argument("--min-per-class", type=int, default=MIN_APPROVED_PER_CLASS)
    p_tr.add_argument("--no-minilm", action="store_true")
    p_tr.set_defaults(func=cmd_train)

    p_ev = sub.add_parser("evaluate")
    p_ev.add_argument("--artifact", required=True)
    p_ev.add_argument("--dataset", default="v5")
    p_ev.set_defaults(func=cmd_evaluate)

    p_sh = sub.add_parser("shadow-predict")
    p_sh.add_argument("--artifact", required=True)
    p_sh.add_argument("--text", required=True)
    p_sh.add_argument("--context", default="")
    p_sh.set_defaults(func=cmd_shadow_predict)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
