# v7 evaluation-split review (2026-12-21)

These are the 146 evaluation rows that no human had reviewed yet, plus the 5 earlier approvals flagged as too quick. Exported with `scripts/conversation_dataset_review.py export-batch --dataset v7`.

| File | Rows | Role needed |
|---|---|---|
| eval_validation_human.jsonl | 43 | human |
| eval_frozen_test_human.jsonl | 41 | human |
| eval_fresh_unseen_human.jsonl | 48 | human |
| eval_native_all.jsonl | 14 (7 hi-en, 7 te-en; 4 validation, 4 frozen_test, 6 fresh_unseen) | native |
| rapid_approval_recheck.jsonl | 5 (ci-v4-0251, 0254, 0255, 0271 te-en, 0299) | human, and native for 0271 |

## How to review

1. Open `eval_review_interface.html` in a browser. It works offline and has one tab per file.
2. Enter your name and role. For each row, choose approve, revise or reject. Revise and reject need a reason.
3. Download each tab's decisions file and move it into this folder.
4. Run the apply commands shown at the bottom of the page. The rapid re-check needs `--allow-update`. Then run `validate` and `audit`.

## Rules

- The page shows no classifier prediction, so the review stays blind to the model being scored.
- Each decision is timestamped when you click it, so the rapid-approval audit measures your real review pace.
- Decisions go into `review_history.jsonl` only. The validation, frozen_test and fresh_unseen files in v7 are never edited. A v8 build promotes the reviewed labels, and the classifier is then retrained and retuned on them.
