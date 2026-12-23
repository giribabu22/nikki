# Step 3 — Dataset preparation: completion report (v8)

**Date:** 2026-12-22
**Status:** Step 3.9 is complete. The training gate on v8 is **READY**. The process now stops for owner approval before Step 4.

## 1. What was built

`datasets/conversation_intelligence/v8/` was built from v7 with:

```powershell
scripts/conversation_dataset_v8.py build --allow-pending-eval
```

The v7 snapshot was not modified: its files are byte-identical before and after the build.

**Training data (`train_approved.jsonl`): 305 rows.**

| Group | Rows |
|---|---:|
| verified_existing | 105 |
| human_approved, reviewer role human | 182 |
| human_approved, reviewer role native | 18 |

- 0 rows are pending.
- 2 rejected rows were excluded: ci-v4-0244 and ci-v4-0259.

**By class:**

| Class | Rows |
|---|---:|
| chat | 85 |
| action | 139 |
| clarify_or_confirm | 52 |
| no_action_or_cancel | 29 |

**By language:**

| Language | Rows |
|---|---:|
| en | 277 |
| en-IN | 10 |
| hi-en | 10 |
| te-en | 8 |

**Evaluation splits:**
- `validation.jsonl`, `frozen_test.jsonl` and `fresh_unseen.jsonl` are byte-identical to v7.
- The 3 legacy frozen evaluation files are unchanged since they were frozen.
- No evaluation ID appears in the training data.

## 2. Evaluation review was not done (recorded, not hidden)

The owner chose not to review the 146 pending evaluation rows now, because of the time it would take. The owner asked for all 146 to be recorded as approved. That was **declined**: it would have written human-review records for rows that no human reviewed.

Instead, v8 records the true state.

**In `MANIFEST.json`:**
- `eval_review_complete: false`
- `eval_pending_ids` lists all 146 rows.

**In `eval_review_labels.jsonl`:** labels for the 60 `verified_existing` evaluation rows only.

| Split | Unreviewed | verified_existing |
|---|---:|---:|
| validation | 47 | 34 |
| frozen_test | 45 | 26 |
| fresh_unseen | 54 | 0 |

**What this means for later steps:**
- The evaluation splits are still used exactly as before.
- Metrics on them rest on labels that are partly unreviewed: 146 of the 206 evaluation rows.
- Every Step 4–7 report must state this.
- The review can still be finished at any time: apply the decisions into the history, then build v9 with the same builder, without the flag.

## 3. Open review concerns (carried forward, not resolved)

- **Audit flags:** `audit` flags 5 high-risk approvals as made too fast: 0251, 0254, 0255, 0271 and 0299. All five are in the training data. The owner has accepted fast approvals.
- **Fast recheck:** the 5 fast-approval re-checks in `v7/pilots/rapid_approval_recheck.jsonl` were not redone.
- **Conflict rows:**
  - 0244 was rejected with the note "ssd", which looks like a stray keystroke.
  - 0259 was rejected with the note "no need".
  - Both are excluded from training.
  - At 18:38:12 all three conflict rows were first approved in the same second; where that came from is unknown.
- **Missing context:** ci-v4-0079 ("haan ab continue karo") has no Nikki turn in its context and is still approved.
- **Native qualification:** nothing records that the hi-en and te-en reviewer is qualified in both languages.

## 4. Changes made in this step (uncommitted)

**`scripts/conversation_dataset_v8.py` (new)** has three commands:
- `plan`: read-only.
- `build`:
  - refuses on a source hash mismatch, invalid history, or an existing `v8/`;
  - refuses on pending evaluation rows unless `--allow-pending-eval` is given, and records that in the manifest.
- `check`:
  - confirms the evaluation splits are identical to v7;
  - confirms labels plus pending IDs cover every evaluation row exactly once, with row hashes matching;
  - confirms code-mixed labels come from a native reviewer;
  - confirms there is no overlap between training and evaluation;
  - runs the full training gate.

**`tests/test_conversation_dataset_v8.py` (new):** 11 tests, all passing.

**`scripts/conversation_dataset_review.py`:** `--dataset` now also accepts `v8`. No other change.

## 5. Validation

| Command | Result |
|---|---|
| `conversation_dataset_review.py validate --dataset v8` | valid (223 decisions) |
| `conversation_dataset_review.py audit --dataset v8` | 223 lines, 202 IDs, 5 flagged, 21 superseded |
| `conversation_dataset_v8.py check` | passed, TRAINING GATE: READY |
| `dialogue_classifier.py gate-check --dataset v8` | **TRAINING GATE: READY** |
| `pytest tests/test_conversation_dataset_v8.py tests/test_dialogue_classifier_scaffold.py` | all pass |

## 6. Step 3 acceptance

| Criterion | Status |
|---|---|
| Valid review history | ✅ |
| Verified training provenance (role checks, history match) | ✅ |
| No data leakage (group, exact, near-duplicate, legacy frozen) | ✅ |
| Correct manifest hashes | ✅ |
| At least 20 approved rows per class | ✅ (85 / 139 / 52 / 29) |
| Training gate passes | ✅ |
| Evaluation splits human-reviewed | ❌ 146 of 206 unreviewed; recorded in the manifest |

## 7. Next

**Owner approval of Step 3 is required before Step 4 starts.**

Step 4.1 is a read-only architecture and safety audit of the classifier, the router integration and the permission gateway. It uses v8 as the dataset.
