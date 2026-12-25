# Nikki Phase 4A — Classifier Scaffold Acceptance Review

Date: 2026-12-21.
Status: **RE-REVIEWED AFTER H-1..H-4, M-2, M-4, L-1, L-2 FIXES — `APPROVED`.**
No production code under `nikki/` was modified, no models were trained, no packages were installed, no datasets or frozen files were modified, shadow mode is not enabled, and nothing is committed or pushed.

---

## 1. Files Inspected

- [scripts/dialogue_classifier.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py) (344 lines)
- [tests/test_dialogue_classifier_scaffold.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_dialogue_classifier_scaffold.py)
- [docs/nikki-conversation-intelligence/STEP_4A_SCAFFOLD_REPORT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-conversation-intelligence/STEP_4A_SCAFFOLD_REPORT.md)
- [docs/nikki-conversation-intelligence/STEP_4_DESIGN_PLAN.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-conversation-intelligence/STEP_4_DESIGN_PLAN.md)
- [datasets/conversation_intelligence/v3/train_approved.jsonl](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v3/train_approved.jsonl) (read-only latency probe)

---

## 2. Architecture Findings

- **4-class mapping (`coarse_label`):** Maps cleanly to `("chat", "action", "clarify_or_confirm", "no_action_or_cancel")`; unknown `expected_behavior` raises `ValueError`. Note: `answer_pending_question` maps to `"chat"`, which is safe only when `threads.py` runs ahead of the classifier.
- **Feature extraction (`extract_context_features`):** Deterministic 10-float CPU stdlib vector (`has_context`, `last_turn_is_nikki_question`, `word_count_scaled`, `starts_with_question_word`, `has_negation_token`, `has_correction_cue`, `has_incomplete_tail`, `script_code`, `stt_conf_low`, `stt_conf_high`). Does **not** invent confidence when `stt.confidence` is `None`.
- **Isolation & compatibility:** Zero imports from `nikki/` (`HAS_NIKKI_IMPORT: False`). Completely decoupled from Nikki's runtime, safe to adopt behind a future `NIKKI_DIALOGUE_CLASSIFIER=off|shadow|on` flag.
- **Missing interfaces (expected in scaffold, needed by Phase 4C):** No `all-MiniLM-L6-v2` / ONNX embedder adapter (`HAS_EMBED_HOOK: False`), no training/artifact load-save interface (`HAS_TRAIN_FN: False`), and no fallback handler when an embedder or model file is absent.

---

## 3. Dataset Security Findings

**Defects reproduced via read-only probes:**
1. **Short (≤ 2-word) exact utterance leakage bypass (`dialogue_classifier.py:191`) — HIGH:**
   `if u == eu and words > 2:` skips exact matches on 1–2 word utterances **without** checking whether `last_context` matches. Probe reproduced: `"open chrome"` (`ctx=[]`) in both `train_approved.jsonl` and `frozen_test.jsonl` returned `ready: True, errors: []`.
2. **Fail-open manifest & frozen-file verification (`dialogue_classifier.py:146, 151`) — HIGH:**
   - `manifest.get("sha256", {})` iterates only over keys present in `MANIFEST.json`; an empty `{}` or missing required split file (`train_approved.jsonl`, `validation.jsonl`, `frozen_test.jsonl`, `fresh_unseen.jsonl`) silently passes.
   - `if frozen_json.exists():` skips legacy frozen hash verification silently when `FROZEN.json` is missing.
   - Probe reproduced: empty `sha256: {}` + missing `FROZEN.json` returned `ready: True, errors: []`.
3. **No provenance cross-check for `human_approved` or native role (`dialogue_classifier.py:172–177`) — HIGH:**
   `verify_dataset_gates` checks `review_status in APPROVED_STATUSES` and blocks `verified_existing` on `hi-en`/`te-en`, but does **not** verify `reviewer`, `reviewed_at`, `reviewer_role == "native"` (for `hi-en`/`te-en`), or matching entries in `review_history.jsonl`. A forged `human_approved` row passes if the manifest is rebuilt.
4. **No direct text-overlap check against the 3 legacy frozen files — MEDIUM:**
   Only their SHA-256 hashes are checked; `verify_dataset_gates` relies on the dataset builder having already excluded legacy frozen overlaps.

**What works properly:**
- Only `train_approved.jsonl` is read for training; non-`train_candidate` splits are rejected; `group_id` overlaps are rejected; Jaccard ≥ 0.80 near-duplicates (≥ 4 words) are rejected.
- Current `v3` `gate-check` correctly returns **`TRAINING GATE: LOCKED`** (`action=100`, `chat=4`, `clarify_or_confirm=1`, `no_action_or_cancel=0`).

---

## 4. Classification Safety Findings

- **Cannot bypass existing safety controls:** Zero `nikki/` imports and no runtime wiring; safety keywords, `threads.py`, `verify_choice`, permissions, and `Risk` tiers are completely untouched and cannot be bypassed.
- **Cannot independently authorize execution:** Scaffold has no execution interface.
- **Abstention defect on `NaN` / length mismatch (`dialogue_classifier.py:306–320`) — HIGH:**
  Probe reproduced: `predict_with_abstention(['chat', 'action'], [float('nan'), 0.1])` returns **`('chat', {'chat': nan, 'action': 0.1})`** because `nan < required` and `nan < min_margin` both evaluate to `False`! `NaN` bypasses abstention and emits `'chat'` (which would skip `request_router` in shadow/on mode). Likewise, mismatched `len(classes) != len(prob_row)` silently drops classes.
- **Asymmetric threshold note — LOW:** Only `chat` (`0.75`) has an elevated threshold; `action` uses `0.55`. Acceptable only while `action` forwards to `request_router` + `verify_choice` + `Risk` tiers.

---

## 5. Evaluation Quality Findings

- **Correctly implemented:** `macro_f1`, `per_class_f1`, `per_class_recall` (abstentions correctly penalize recall without inflating FP), `false_actions` (`gold != "action"` and `pred == "action"`), `false_action_rate`, and hard gate booleans (`zero_false_actions`, `macro_f1_ge_085`, `clarify_recall_ge_090`, `no_action_recall_ge_090`). Evaluation takes read-only inputs and cannot influence training.
- **Gaps found:**
  - `per_class_precision` is computed internally (`dialogue_classifier.py:274`) but **not returned** in the report dict — **LOW**.
  - No `by_split` breakdown (relies on caller passing `frozen_test` and `fresh_unseen` separately) and empty input (`total=0`) returns `gates["zero_false_actions"] = True` — **MEDIUM**.
  - `by_language` and `by_review_status` report `total`/`correct` only (no per-language false-action count or macro-F1) — **MEDIUM**.
  - `misses` omits `context` (needed to diagnose follow-up/reference misses) — **LOW**.
  - `answer_pending_question` maps to `"chat"`, which skews offline scoring if evaluated without `threads.py` — **MEDIUM**.
  - No probability calibration metric (Brier/ECE) yet (expected for Phase 4C).

---

## 6. Performance Findings (Measured Read-Only)

Measured over **2,100 calls** (`20 × 105` real `v3/train_approved.jsonl` rows) running `extract_context_features()` + `predict_with_abstention()`:

| Metric | Measured | Target (`STEP_4_DESIGN_PLAN.md`) | Verdict |
|---|---:|---:|---|
| CPU latency p50 | **33.60 µs** (0.034 ms) | < 10 ms | Pass (~290× headroom) |
| CPU latency p90 | **40.70 µs** (0.041 ms) | ≤ 10 ms | Pass (~245× headroom) |
| CPU latency p99 | **69.40 µs** (0.069 ms) | ≤ 10 ms | Pass (~145× headroom) |
| Peak traced Python memory | **1.38 MB** (1,378,628 B) | ~100 MB (w/ embedder) | Pass |
| Additional VRAM | **0 MB** | 0 MB | Pass |
| Unnecessary model loading | **None** | None | Pass |

The `< 10 ms` CPU target (excluding embedding generation) is **realistic and easily achievable**; linear-head scoring on 384-d MiniLM embeddings adds < 0.2 ms in NumPy/scikit-learn.

---

## 7. Issues Summary

| ID | Severity | Location | Issue |
|---|---|---|---|
| **H-1** | **HIGH** | `dialogue_classifier.py:306–320` | `predict_with_abstention` lets `NaN` bypass threshold/margin checks and return `'chat'`; does not reject empty or mismatched `classes`/`prob_row` lengths. |
| **H-2** | **HIGH** | `dialogue_classifier.py:191` | `verify_dataset_gates` skips exact-utterance leakage check for `words <= 2` even when `last_context` is identical (reproduced with `"open chrome"`). |
| **H-3** | **HIGH** | `dialogue_classifier.py:146, 151` | Empty/partial `MANIFEST.json["sha256"]` and missing `FROZEN.json` **fail open** instead of raising errors (reproduced). |
| **H-4** | **HIGH** | `dialogue_classifier.py:172–177` | `human_approved` rows are not cross-checked against `review_history.jsonl`, `reviewer`, `reviewed_at`, or `reviewer_role == "native"` for `hi-en`/`te-en`. |
| **M-1** | MEDIUM | `dialogue_classifier.py` | Missing embedder adapter, training interface, and graceful fallback when model/embedder unavailable (deferred to Phase 4C). |
| **M-2** | MEDIUM | `dialogue_classifier.py:283–303` | `evaluate_predictions` lacks `by_split`, per-language false-action count/macro-F1, and returns `zero_false_actions=True` on empty input. |
| **M-3** | MEDIUM | `dialogue_classifier.py:73–75` | `answer_pending_question` maps to `"chat"`, which skews offline eval without `threads.py`. |
| **M-4** | MEDIUM | `dialogue_classifier.py:151–156` | No direct text-overlap leakage check against the 3 legacy frozen files (hash-only). |
| **L-1** | LOW | `dialogue_classifier.py:120` | `low.split()` misses punctuation-attached negation (`"no,"`, `"don't."`); should use normalized tokens. |
| **L-2** | LOW | `dialogue_classifier.py:274, 260` | `per_class_precision` not returned; `misses` omits `context`. |
| **L-3** | LOW | `dialogue_classifier.py:310–318` | Asymmetric threshold only elevates `chat` (`0.75`); document/enforce that `action` never authorizes execution directly. |

*(Critical issues: **0**. High issues: **4**. Medium issues: **4**. Low issues: **3**.)*

---

## 8. Exact Verification Commands & Results

```powershell
# 1. Latency & memory benchmark (read-only)
.venv\Scripts\python.exe -c "import sys, time, json, tracemalloc; ..."
# -> calls=2100 p50=33.60us p90=40.70us p99=69.40us mem_peak=1378628B

# 2. Leakage & fail-open manifest probe (read-only, temp dir)
.venv\Scripts\python.exe -c "... verify_dataset_gates(t, min_per_class=0, frozen_json=t/'missing.json') ..."
# -> SHORT_LEAK_EMPTY_MANIFEST: {'ready': True, ..., 'errors': []}
# -> MISSING_FROZEN_SKIPPED: False

# 3. Abstention & empty-eval probe (read-only)
.venv\Scripts\python.exe -c "... predict_with_abstention(['chat','action'], [float('nan'), 0.1]) ..."
# -> FORGED_NAN_PROB: ('chat', {'chat': nan, 'action': 0.1})
# -> MISMATCH_LEN: ('chat', {'chat': 0.9})
# -> ZERO_ROWS_EVAL: {..., 'gates': {'zero_false_actions': True, ...}}

# 4. Scaffold isolation check (read-only)
# -> HAS_NIKKI_IMPORT: False, HAS_EMBED_HOOK: False, HAS_TRAIN_FN: False
```

---

## 9. Fixes Applied & Verified

All **4 HIGH-severity** issues (H-1..H-4) plus **M-2, M-4, L-1, L-2** have been fixed in [scripts/dialogue_classifier.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py) and covered by **5 new unit tests** in [tests/test_dialogue_classifier_scaffold.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_dialogue_classifier_scaffold.py) (now **20** scaffold tests):

| ID | Status | Verification |
|---|---|---|
| **H-1** | **FIXED** | `predict_with_abstention` rejects `NaN`/`inf`/negative/bool values and empty/mismatched `classes`/`prob_row` lengths, failing closed to `("abstain", {})`. |
| **H-2** | **FIXED** | `verify_dataset_gates` checks exact utterance leaks for `words <= 2` whenever `_last_context(row) == _last_context(eval_row)`; different context remains allowed. |
| **H-3** | **FIXED** | `verify_dataset_gates` fails closed if `FROZEN.json` is missing or empty, and requires `train_approved.jsonl`, `validation.jsonl`, `frozen_test.jsonl`, `fresh_unseen.jsonl` in `MANIFEST.json["sha256"]`. |
| **H-4** | **FIXED** | `human_approved` rows must carry valid non-automated `reviewer`, `reviewed_at`, matching `review_history.jsonl` `"approve"` entry, and `reviewer_role == "native"` for `hi-en`/`te-en`. |
| **M-2** | **FIXED** | `evaluate_predictions` returns `per_class_precision`, `by_split`, per-language/per-split `false_actions`, and `zero_false_actions=False` on empty input. |
| **M-4** | **FIXED** | Direct text-overlap check added against the 3 legacy frozen files (`_legacy_texts`). |
| **L-1** | **FIXED** | Negation detection uses regex word tokens instead of whitespace split (catches `"no,"`, `"don't."`). |
| **L-2** | **FIXED** | `misses` entries now include `context`. |

**Verification commands after fixes:**
```powershell
.venv\Scripts\python.exe scripts/dialogue_classifier.py gate-check --dataset v3
# -> TRAINING GATE: LOCKED (0 hash/leakage/provenance errors; action=100, chat=4, clarify_or_confirm=1, no_action_or_cancel=0)

.venv\Scripts\python.exe -m pytest tests/test_dialogue_classifier_scaffold.py tests/test_conversation_regression_v3.py -q --tb=short
# -> 178 passed, 2 xfailed (strict), 0 failed (exit code 0)
```

*(Remaining non-blocking Phase 4C items: **M-1** embedder/trainer interface, **M-3** offline handling of `answer_pending_question`, **L-3** keeping `action` routed through `request_router` + `verify_choice` + `Risk` tiers.)*

---

## 10. Final Decision

**`APPROVED`**

**0 Critical, 0 High** issues remain. Dataset leakage protections, fail-closed manifest/frozen verification, provenance/native-role enforcement, abstention safety, and evaluation metrics are all verified and tested.

Stopping here. Do **not** begin Phase 4B human review or Phase 4C training without explicit approval.
