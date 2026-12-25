# Phase 4B.2 — Step 3.10: v4 export and first v4 classifier training

**Date:** 2026-12-21
**Authorisation:** owner instruction "Go ahead next task overall", given after the Step 3.9 dry-run.
**Result:** a shadow candidate artifact (`dc-v4-en-r1`) that misses every quality gate except zero false actions. Nikki's runtime behaviour is unchanged.

## 1. Export (done)

**Backups:** `train_approved.pre_export.bak` and `MANIFEST.pre_export.bak`, both in `datasets/conversation_intelligence/v4/`.

**Export:** `export-approved --dataset v4` wrote **274 rows**: 105 `verified_existing` and 169 `human_approved`. 33 rows were skipped because they are still pending.

- 0045 and 0079 are included, because the owner re-approved them in Step 3.8.
- The Step 3.7 recommendation to revise them still stands. Holding them now would need an owner `revise` decision.

**Manifest:** only the `train_approved.jsonl` hash and the `extra_counts.train_approved` count were updated. `conversation_dataset_v4.py build` was not used, because it would rebuild `train_approved.jsonl` from v3.

**Verification:**

| Command | Result |
|---|---|
| `validate` | valid (206 decisions) |
| `conversation_dataset_v4.py check` | passed; approved gate status READY |
| `gate-check` | **TRAINING GATE: READY** |

Per-class counts after the export:

| Class | Rows |
|---|---:|
| chat | 84 |
| action | 107 |
| clarify_or_confirm | 54 |
| no_action_or_cancel | 29 |

**Undo:** copy both `.bak` files back over the originals.

## 2. Training (done, shadow candidate only)

`dialogue_classifier.py train --dataset v4 --version dc-v4-en-r1`

**Model:** CPU only, using the cached MiniLM model with no downloads. The selected candidate is `model_a_minilm_ctx_lr_context_tail_C2.0`.

**Output:** a new directory, `artifacts/dialogue_classifier/dc-v4-en-r1/`. The existing `dc-v1-en` and `dc-v7-en-r1` artifacts were not touched.

**Runtime impact: none.** The app's shadow loader (`nikki/ai/dialogue_classifier_shadow.py`) defaults to `dc-v1-en`. The new model is not loaded unless `NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT` points at it. Thresholds and production logic are unchanged.

### Results by evaluation split

| Split | Macro-F1 | Accuracy on answered turns | Abstention | False actions |
|---|---:|---:|---:|---:|
| validation | 0.442 | 0.722 | 0.556 | 0 |
| frozen_test | 0.274 | 0.593 | 0.620 | 0 |
| fresh_unseen | 0.403 | 0.704 | 0.500 | 0 |

**Gates:**
- Passed: zero false actions.
- Failed: macro-F1 ≥ 0.85, clarify recall ≥ 0.90, and no_action recall ≥ 0.90.

**Frozen-test recall by class:**

| Class | Recall | Abstained |
|---|---:|---|
| action | 0.06 | 24 of 33 |
| chat | 0.44 | — |
| clarify_or_confirm | 0.35 | — |
| no_action_or_cancel | 0.00 | — |

**Resources:** p50 latency 9.4 ms, p99 latency 19.7 ms, about 145 MB of extra memory.

### Comparison with the existing artifacts

| Artifact | Data | Training rows | Frozen macro-F1 | Frozen abstention | False actions (frozen / fresh) |
|---|---|---:|---:|---:|---|
| dc-v1-en | v5 | 223 | 0.201 | 0.732 | 0 / 0 |
| **dc-v4-en-r1** | v4 | 274 | 0.274 | 0.620 | 0 / 0 |
| dc-v7-en-r1 | v7 | 304 | 0.320 | 0.606 | 0 / **1** |

## 3. Findings

1. **More of the same data does not close the gap.**
   - Going from 223 to 304 training rows moves frozen macro-F1 from 0.20 to only 0.32.
   - The safety floor keeps false actions at zero by making the model abstain on most action turns.
   - With a few hundred synthetic rows, MiniLM plus logistic regression cannot separate the four classes with the confidence the safety floor requires.
2. **v4 is not the newest dataset.** v5 and v7 already exist. v7 has more rows (304) and the best frozen F1, but it is also the only one with a false action on fresh_unseen. Further v4 work duplicates effort.
3. **Threshold retuning is blocked on human review.** This is recorded in the Step 4 threshold audit of 2026-12-21: 146 eval rows plus 5 rapid re-checks were exported to `v7/pilots`, awaiting review.

## 4. Recommended next task (owner decision)

Consolidate on **v7** and complete the pending **Step 4 threshold-audit human review** there. That is the actual blocker for any further classifier improvement.

Do not deploy or switch the shadow artifact. `dc-v4-en-r1` stays a shadow candidate only.
