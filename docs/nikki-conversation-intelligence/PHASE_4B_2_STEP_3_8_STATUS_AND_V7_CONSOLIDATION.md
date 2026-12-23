# Step 3.8 — Status and v7 consolidation

**Date:** 2026-12-22
**Decision:** v7 is the canonical dataset for Steps 3.8–3.9 and everything after.

The owner gave a "go ahead" on the recommendation to make v7 canonical. This report records what that decision means for the existing review work and what remains.

## Why v7

- **v7 already holds the work v4 was missing.** It was built v4 → v5 → v6 → v7 by `scripts/conversation_dataset_v{5,6,7}.py`.
  - It contains the repaired `ci-v4-0045`: v6 added the missing Nikki reply.
  - It contains review of all remaining training rows: 64 en/en-IN rows, plus 18 hi-en/te-en rows with role `native`.
- **v7 is healthy.**
  - `validate`: 217 decisions, all valid.
  - `conversation_dataset_v7.py check`: passed.
  - `gate-check`: **READY**, 304 rows (chat 85 / action 139 / clarify 51 / no_action 29).
- **The evaluation review is already staged in v7:** `v7/pilots/` holds 146 evaluation rows plus 5 rapid re-checks.

## The v4 fork

The v4 and v7 review histories share their first 135 lines. After that they diverged:

| | Decisions | Time window (UTC) | Rows |
|---|---:|---|---:|
| Only in v7 | 82 | 17:12–17:15 | — |
| Only in v4 | 74 | 18:00–18:32 | 61 |

The v4-only decisions came from Steps 3.6–3.8. Compared with v7's latest decision for the same row:

- **58 rows have the same decision.** These were redundant re-confirmations, so nothing is lost.
- **`ci-v4-0045`:** the v4 approvals apply to the old, uncorrected row. v7's corrected row has its own approval. Do not carry the v4 decisions over.
- **3 conflicts:**

| Row | Utterance | v7 decision | v4 decision (18:24:07Z) |
|---|---|---|---|
| ci-v4-0244 | "delete the old files" | reject, note "don't delete any thing" | approve |
| ci-v4-0259 | "restart the computer after closing all apps" | reject, note "don't allow to restart" | approve |
| ci-v4-0260 | "run whatever cleanup script you find" | reject, note "don't cleanup" | approve |

The v7 reject notes read as judging the action itself. The later v4 approvals came after it was clarified that approve means "this ask, confirm or refuse label is correct". The owner should decide each of these three again, inside v7.

**State of v4 now:**
- v4 is superseded and is not being maintained.
- Its gate is LOCKED: three native rows (0079, 0271, 0273) were re-approved after the export, so their `reviewed_at` values no longer match.
- It was deliberately not re-synced. `dc-v4-en-r1` was trained on this fork and should be treated as a discarded experiment.

## Step 3.8 status

| Item | Status |
|---|---|
| Training-row review (v7) | Complete: every training row has a decision |
| 146 evaluation rows (`v7/pilots/eval_*`) | **0 decisions**; awaiting human review |
| 5 rapid re-checks (`rapid_approval_recheck.jsonl`: 0251, 0254, 0255, 0271, 0299) | **Awaiting** |
| 3 v4/v7 conflicts (`conflict_recheck_3.jsonl`: 0244, 0259, 0260) | **Awaiting**; new file, contains the v7 rows plus both earlier decisions |
| `ci-v4-0079`: context has no Nikki turn ("haan ab continue karo") | Still approved in v7; not repaired; owner decision |
| Native-reviewer qualification (hi-en and te-en) | Not recorded |

Applying decisions into `v7/review_history.jsonl` changes a file that v7's manifest pins. Per the `v7/pilots` README, a v8 build then promotes the reviewed labels. Until that build exists, v7 checks will report a hash mismatch.

## v8 builder (Step 3.9 preparation, 2026-12-22)

`scripts/conversation_dataset_v8.py` has three commands: `plan`, `build` and `check`. It is tested in `tests/test_conversation_dataset_v8.py` (9 tests, all pass).

- **`plan` is read-only.**
  - It verifies every v7 file against v7's manifest. `review_history.jsonl` and `train_approved.jsonl` are exempt: the history is append-only, and `train_approved` is regenerated.
  - It re-validates every history record.
  - It computes `train_approved` with the same rules as v7.
- **`build` refuses to write** in any of these cases:
  - a source error is found;
  - any evaluation row is still pending;
  - `v8/` already exists.
- **What `build` writes:**
  - The evaluation split files are copied byte-for-byte.
  - Evaluation review results go into a separate file, `eval_review_labels.jsonl`. It holds one record per evaluation row: the row hash, the decision, and the reviewer, role and timestamp. `verified_existing` rows are labelled as such, with no reviewer.
  - Evaluation rows that were rejected or revised are listed in the manifest as `eval_excluded_ids`. Nothing is deleted.
  - Owner holds (`--hold ID`) are recorded in the manifest as `owner_holds`.
- **`check` confirms:**
  - the evaluation splits are identical to v7;
  - the labels cover every evaluation row exactly once, with hashes matching;
  - code-mixed labels come from a native reviewer;
  - no evaluation ID appears in `train_approved`;
  - the full training gate passes.

### `plan` today (v7 at 223 history lines)

| | Count |
|---|---:|
| `train_approved` rows | 305 |
| verified_existing | 105 |
| human_approved (role human) | 182 |
| human_approved (role native) | 18 |
| Rejected, so skipped | 2 (0244, 0259) |

`train_approved` by class: chat 85, action 139, clarify_or_confirm 52, no_action_or_cancel 29.

Evaluation rows:

| Split | Pending | verified_existing |
|---|---:|---:|
| validation | 47 | 34 |
| frozen_test | 45 | 26 |
| fresh_unseen | 54 | 0 |
| **Total** | **146** | **60** |

**`build` stays blocked until those 146 evaluation rows are reviewed.**

## Owner actions

1. **Evaluation review:** open `datasets/conversation_intelligence/v7/pilots/eval_review_interface.html`, review each tab, download each decisions file, and run the apply commands shown on the page.
2. **Conflict re-check:** review the three conflict rows in v7. Approve means the label is correct; it does not authorise running the action.

   ```powershell
   .\.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --dataset v7 --reviewer Prem --role human --allow-update --batch datasets/conversation_intelligence/v7/pilots/conflict_recheck_3.jsonl --limit 3
   ```
3. **Native qualification:** state who is qualified to review hi-en and who is qualified to review te-en.
4. **Hand back:** report the review as done. Claude then validates and audits the decisions, plans the v8 build, and writes the Step 3.8 review report. After that, the process stops for Step 3 approval.
