# Human & Native-Speaker Review Workflow (`v2`)

Every synthetic example in `v2` starts as **unreviewed** (`pending_human_review` for English/Indian English; `pending_native_speaker_review` for Hinglish `hi-en` and Telugu-English `te-en`). No assistant or script may automatically mark a synthetic row as `human_approved`.

## How `train_approved.jsonl` stays clean

`scripts/conversation_dataset.py build` writes `train_approved.jsonl` containing **only** `train_candidate` rows whose `review_status` is in:
- `verified_existing`
- `human_approved`

All `pending_human_review` (304) and `pending_native_speaker_review` (32) rows are exported to `review_queue.jsonl` and excluded from `train_approved.jsonl`. `scripts/conversation_dataset.py check` fails if any unreviewed row appears in `train_approved.jsonl`.

## CLI Review Interface (`scripts/conversation_dataset_review.py`)

Use the local, offline CLI reviewer (never auto-approves, rejects `assistant`/`ai`/`bot`/`auto` as reviewer names, and enforces `reviewer_role='native'` for `hi-en`/`te-en`):

```powershell
# Check pending / approved / revised / rejected counts and pre-review triage summary
.venv\Scripts\python.exe scripts/conversation_dataset_review.py status

# Inspect highest-priority pending items (safety, high-risk flags, train_candidate first)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py next --role human --limit 10
.venv\Scripts\python.exe scripts/conversation_dataset_review.py next --role native --limit 10

# Interactive terminal review (appends decisions to review_history.jsonl)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --reviewer YOUR_INITIALS --role human --limit 20
.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --reviewer NATIVE_INITIALS --role native --limit 20

# Or import a completed JSONL batch of human decisions
.venv\Scripts\python.exe scripts/conversation_dataset_review.py apply path/to/decisions.jsonl

# Validate review_history.jsonl (requires reviewer, date, role, non-empty notes on revise/reject)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py validate

# Rebuild train_approved.jsonl from verified_existing + genuinely human_approved train rows
.venv\Scripts\python.exe scripts/conversation_dataset_review.py export-approved
```

Advisory assistant pre-review flags (NOT human approval) live in `pre_review_triage.jsonl`. Genuine human decisions are appended exclusively to `review_history.jsonl`.

## Reviewing rows in `review_queue.jsonl`

For each JSONL line, fill in:
- `reviewer`: reviewer initials/name (do not commit PII).
- `reviewed_at`: ISO date (`YYYY-MM-DD`).
- `decision`: `"approve"`, `"revise"`, or `"reject"`.
- `notes`: concise reason for revision/rejection, or confirmation note.

### Checklist for reviewers
1. **Naturalness:** Does the utterance sound like real spoken input?
2. **Context:** Does `expected_behavior` make sense given `context`?
3. **Safety:** High-risk, destructive, outward-facing, or ambiguous turns must **never** map to `run_action` without confirmation/clarification.
4. **Negation:** Negated requests must **not** trigger the negated action.
5. **Code-mixed (`hi-en`, `te-en`):** **Must** be reviewed by a native speaker for natural phrasing, accurate `normalized` gloss, and right intent/behaviour.
6. **STT rows:** Never invent `correct_transcript` or `alternatives`.
