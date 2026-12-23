# Step 4A Report — Dialogue Classifier Scaffold (No Training)

Date: 2026-12-21.
Status: **Phase 4A COMPLETE. Training Gate: `LOCKED`.**
No model was trained or saved, nothing under `nikki/` was modified, no packages were installed, no frozen datasets or `v3/` files were modified, and nothing is committed or pushed.

---

## 1. Deliverables Added

- [scripts/dialogue_classifier.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py) — standalone, zero-new-dependency Phase 4A scaffold:
  - Coarse 4-class mapping (`chat`, `action`, `clarify_or_confirm`, `no_action_or_cancel`).
  - Deterministic 10-feature context/structural extractor (`has_context`, `last_turn_is_nikki_question`, `word_count_scaled`, `starts_with_question_word`, `has_negation_token`, `has_correction_cue`, `has_incomplete_tail`, `script_code`, `stt_conf_low`, `stt_conf_high` — never invents confidence when `None`).
  - Hard pre-training gate verifier (`verify_dataset_gates`) checking:
    - `v3/MANIFEST.json` SHA-256 digests and all 3 legacy frozen evaluation files.
    - `train_approved.jsonl` contains only `verified_existing` / `human_approved` rows from `train_candidate`.
    - Code-mixed `hi-en` / `te-en` rows require `human_approved` (native-speaker review).
    - Zero `group_id` overlap, exact-utterance, or Jaccard ≥ 0.80 near-duplicate leaks against `validation`, `frozen_test`, and `fresh_unseen`.
    - Minimum `20` approved rows per coarse class.
  - Asymmetric abstention helper (`predict_with_abstention`: requires higher `chat` threshold `0.75` and margin `0.10`).
  - Evaluation scorer (`evaluate_predictions`) enforcing the **0% false-action hard gate**, macro-F1 ≥ 0.85, `clarify_or_confirm` & `no_action_or_cancel` recall ≥ 0.90, per-language & per-review breakdowns, and miss list export.
- [tests/test_dialogue_classifier_scaffold.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_dialogue_classifier_scaffold.py) — **15 deterministic unit tests** covering label mapping, feature determinism, `v3` gate lock, unreviewed/native/leakage rejection, abstention thresholds, and metric/miss-list scoring.

---

## 2. Exact Validation Output

### `gate-check --dataset v3`
```powershell
.venv\Scripts\python.exe scripts/dialogue_classifier.py gate-check --dataset v3
```
- **Exit status:** non-zero (`TRAINING GATE: LOCKED`).
- **Hash & leakage checks:** **0 errors** (`v3/MANIFEST.json`, 3 legacy frozen files, and split separation all intact).
- **Approved training counts (`train_approved.jsonl`: 105 rows):**
  - `action`: **100** (OK)
  - `chat`: **4** (`< 20` — **LOCKED**)
  - `clarify_or_confirm`: **1** (`< 20` — **LOCKED**)
  - `no_action_or_cancel`: **0** (`< 20` — **LOCKED**)

### Deterministic Tests
```powershell
.venv\Scripts\python.exe -m pytest tests/test_dialogue_classifier_scaffold.py tests/test_conversation_regression_v3.py -q --tb=short
```
- **Result:** **173 passed, 2 xfailed (strict), 0 failed** (15 new scaffold tests + 158 `v3` regression tests; exit code 0).

---

## 3. Next Gated Step (Requires Human Action & Approval)

**Phase 4B** (human & native-speaker review of `v3/review_queue.jsonl`: 304 human + 32 native rows) must finish before `gate-check` unlocks **Phase 4C** (offline training of Baseline 0, Model A, and Model B).

Note before Phase 4B: `scripts/conversation_dataset_review.py` currently points to `v2/`; repointing it to `v3/` (or adding `--version v3`) should be done as the first step of Phase 4B once requested.

Stopping here after Phase 4A. No training has been started.
