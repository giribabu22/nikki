# `nikki-conversation-intelligence` v3

Step 3.3 corrected dataset derived from `v2/`. **Only non-frozen splits (`train_candidate` and `validation`) were updated.** `v1/`, `v2/`, `frozen_test.jsonl` content, `fresh_unseen.jsonl` content, and all 3 legacy frozen evaluation files are unchanged. **No synthetic row has been human-approved and no model has been trained.**

See [STEP_3_3_DATASET_CORRECTIONS_REPORT.md](../../../docs/nikki-conversation-intelligence/STEP_3_3_DATASET_CORRECTIONS_REPORT.md) for the full correction log, deferred issues, before/after metrics, and approval status.

## Key Files
- `train_candidate.jsonl` (295) — corrected candidate training pool (`105` verified + `172` pending human + `18` pending native)
- `train_approved.jsonl` (105) — strictly `verified_existing` + `human_approved` rows (0 synthetic)
- `validation.jsonl` (81) — corrected validation split
- `frozen_test.jsonl` (71) — content-identical to `v2/frozen_test.jsonl`
- `fresh_unseen.jsonl` (54) — content-identical to `v2/fresh_unseen.jsonl`
- `excluded_pending_review.jsonl` (91) — quarantined collisions
- `review_queue.jsonl` (336) — 304 `pending_human_review` + 32 `pending_native_speaker_review`
- `correction_log.jsonl` (47) — field-level audit log of every Step 3.3 change
- `deferred_issues.jsonl` (9) — frozen-eval and native-review items intentionally left untouched
- `intent_seed_catalog.jsonl` (262) — reference catalog copied unchanged from `v2`
- `MANIFEST.json` — SHA-256 digests and verification metadata

## Commands
```powershell
.venv\Scripts\python.exe scripts/conversation_dataset_v3.py build
.venv\Scripts\python.exe scripts/conversation_dataset_v3.py check
```
