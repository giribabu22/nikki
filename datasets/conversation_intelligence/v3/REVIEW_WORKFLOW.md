# Human & Native-Speaker Review Workflow (`v3`)

All **336** synthetic rows in `v3/review_queue.jsonl` remain **unreviewed** (`pending_human_review`: 304, `pending_native_speaker_review`: 32). Automated reviewer names (`assistant`, `ai`, `bot`, `auto`, `script`, `system`) are blocked by both `conversation_dataset_review.py` and `dialogue_classifier.py`.

## Commands (run from repository root)

```powershell
# 1. Check current pending / approved / revised / rejected counts
.venv\Scripts\python.exe scripts/conversation_dataset_review.py status --dataset v3

# 2. Preview prioritized pending rows (safety & train_candidate first)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py next --dataset v3 --role human --limit 15
.venv\Scripts\python.exe scripts/conversation_dataset_review.py next --dataset v3 --role native --limit 15

# 3. Interactive terminal review (appends to v3/review_history.jsonl)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --dataset v3 --reviewer YOUR_INITIALS --role human --limit 25
.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --dataset v3 --reviewer NATIVE_INITIALS --role native --limit 32

# 4. Or export a JSONL batch to review offline, then apply it
.venv\Scripts\python.exe scripts/conversation_dataset_review.py export-batch --dataset v3 --role human --split train_candidate --out batch_human_train.jsonl
.venv\Scripts\python.exe scripts/conversation_dataset_review.py apply batch_human_train_decisions.jsonl --dataset v3

# 5. Validate review history (enforces H-4 provenance & native role)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py validate --dataset v3

# 6. Export approved train rows (updates v3/train_approved.jsonl) and re-check gate
.venv\Scripts\python.exe scripts/conversation_dataset_review.py export-approved --dataset v3
.venv\Scripts\python.exe scripts/dialogue_classifier.py gate-check --dataset v3
```

*(Note: After exporting an updated `train_approved.jsonl`, update `v3/MANIFEST.json`'s `sha256["train_approved.jsonl"]` only via an authorized manifest refresh — never alter `frozen_test.jsonl` or `fresh_unseen.jsonl`.)*
