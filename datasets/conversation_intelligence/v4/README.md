# `nikki-conversation-intelligence` v4

Derived from `v3/` by adding **12 diverse, non-repetitive English/Indian-English `no_action_or_cancel` candidate rows** (5 `no_action`, 4 `safe_cancel`, 3 `repeat_request`) exclusively to `train_candidate.jsonl`.

`v1/`, `v2/`, `v3/`, `validation.jsonl` content, `frozen_test.jsonl` content, `fresh_unseen.jsonl` content, and all 3 legacy frozen evaluation files are **unchanged and hash-verified**. **0 synthetic rows have been human-approved and no model has been trained.**

## Counts
- `train_candidate.jsonl`: **307** (105 `verified_existing`, 184 `pending_human_review`, 18 `pending_native_speaker_review`)
- `train_approved.jsonl`: **105** (`verified_existing` only — **0** synthetic)
- `validation.jsonl`: **81** (content-identical to `v3`)
- `frozen_test.jsonl`: **71** (content-identical to `v3`)
- `fresh_unseen.jsonl`: **54** (content-identical to `v3`)
- `review_queue.jsonl`: **348** (316 `pending_human_review` + 32 `pending_native_speaker_review`)

### Coarse class ceiling in `train_candidate.jsonl` (Phase 4C gate: `≥ 20`)
- `action`: **139** (133 EN/en-IN) — already met (100 verified)
- `chat`: **85** (81 EN/en-IN) — reachable (4 verified)
- `clarify_or_confirm`: **54** (49 EN/en-IN) — reachable (1 verified)
- `no_action_or_cancel`: **29** (26 EN/en-IN) — **now reachable** (0 verified; was 17/14 in `v3`)

## Commands
```powershell
# Verify v4 integrity, v3 & frozen hashes, leakage, and gate math
.venv\Scripts\python.exe scripts/conversation_dataset_v4.py check

# Start human / native-speaker review on v4
.venv\Scripts\python.exe scripts/conversation_dataset_review.py status --dataset v4
.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --dataset v4 --reviewer YOUR_INITIALS --role human --limit 25
.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --dataset v4 --reviewer NATIVE_INITIALS --role native --limit 32

# Re-check training gate after genuine reviews & export-approved
.venv\Scripts\python.exe scripts/conversation_dataset_review.py export-approved --dataset v4
.venv\Scripts\python.exe scripts/dialogue_classifier.py gate-check --dataset v4
```
