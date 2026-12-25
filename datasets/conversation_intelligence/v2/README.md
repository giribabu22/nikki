# `nikki-conversation-intelligence` v2

Versioned, leak-checked conversation dataset produced by Step 3.1. `v1/` is preserved intact as the baseline. **Nothing in this directory has been used to train any model.**

See [STEP_3_1_DATASET_QUALITY_REPORT.md](../../../docs/nikki-conversation-intelligence/STEP_3_1_DATASET_QUALITY_REPORT.md) for before-and-after metrics vs `v1`, coverage, review counts, integrity checks, and approval status.

## Files

| File | Rows | Purpose |
|---|---:|---|
| `train_candidate.jsonl` | 295 | Full training candidate pool (includes unreviewed synthetic & native-review rows). |
| `train_approved.jsonl` | 105 | Training subset restricted to `verified_existing` and `human_approved` rows only. **0 unreviewed synthetic rows.** |
| `validation.jsonl` | 81 | Validation split (whole-conversation hash assignment). |
| `frozen_test.jsonl` | 71 | Held-out test split. **Never train on this.** |
| `fresh_unseen.jsonl` | 54 | Separately authored unseen set. **Never train on or rebalance this.** |
| `excluded_pending_review.jsonl` | 91 | Quarantined collisions (87 legacy frozen, 3 cross-split, 1 within-split duplicate). **Never train on or evaluate with this.** |
| `review_queue.jsonl` | 336 | All placed rows awaiting human review (`pending_human_review`: 304) or native-speaker review (`pending_native_speaker_review`: 32). |
| `intent_seed_catalog.jsonl` | 262 | Full non-dropped intent example catalog from `nikki/core/intent_examples.py` kept for reference. |
| `REVIEW_WORKFLOW.md` | — | Instructions for human and native-speaker review. |
| `MANIFEST.json` | — | Counts, SHA-256 digests, split/cap/review policies, and legacy frozen hash verification. |

## Commands

```powershell
.venv\Scripts\python.exe scripts/conversation_dataset.py build
.venv\Scripts\python.exe scripts/conversation_dataset.py check
.venv\Scripts\python.exe scripts/conversation_dataset.py report
```

For future opt-in, privacy-approved real microphone STT examples, see [../stt_intake/README.md](../stt_intake/README.md).
