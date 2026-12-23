# `nikki-conversation-intelligence` v1

Versioned, leak-checked conversation dataset for later evaluation and training work. **Nothing in this directory has been used to train any model.**

For the full coverage analysis, exclusions, limitations, and approval status, see [STEP_3_DATASET_PREPARATION_REPORT.md](../../../docs/nikki-conversation-intelligence/STEP_3_DATASET_PREPARATION_REPORT.md).

## Files

| File | Turns | Conversations | Purpose |
|---|---:|---:|---|
| `train_candidate.jsonl` | 293 | 262 | Candidate training pool (not yet approved for training as-is). |
| `validation.jsonl` | 68 | 59 | Validation split for tuning and early checks. |
| `frozen_test.jsonl` | 77 | 62 | Held-out test split. **Never train on this.** |
| `fresh_unseen.jsonl` | 29 | 23 | Separately authored unseen set. **Never train on or rebalance this.** |
| `excluded_pending_review.jsonl` | 97 | 72 | Quarantined rows that collided with legacy frozen files, another split, or private-data patterns. **Never train on or evaluate with this.** |
| `MANIFEST.json` | — | — | Split counts, SHA-256 hashes, split method, near-duplicate rule, and legacy frozen file verification. |

## Split and Leakage Policy

- Whole conversations (`group_id`) are assigned within each category by `sha256('v1:' + group_id)` rank: first 15% `frozen_test`, next 15% `validation`, remainder `train_candidate` (categories with fewer than 4 groups stay in `train_candidate`).
- `fresh_unseen` is authored separately in `scripts/conversation_dataset_fresh.py` and never rebalanced.
- Collision priority: `legacy frozen files > fresh_unseen > frozen_test > validation > train_candidate`. Any collision excludes the entire lower-priority conversation.
- Near-duplicate rule: character trigram Jaccard ≥ 0.80 for utterances with 4+ words, or identical utterances (identical ≤ 2-word utterances are allowed across splits only when preceding context differs).
- Legacy frozen evaluation files (`tests/fixtures/ai_routing_cases.jsonl`, `tests/fixtures/conversation_benchmark/unseen_v1.jsonl`, `tests/fixtures/routing_cases.jsonl`) are read **only** for leakage detection and hash verification.
- Nothing under `data/` (private journal, history, voice logs) is read.

## Row Schema (JSONL)

Key fields per turn:
- `id` — unique row id (`ci-v1-XXXX`)
- `group_id`, `turn_index` — conversation identifier and position
- `split` — one of the five splits above (`excluded_pending_review` rows also include `original_split` and `exclusion_reason`)
- `category` — one of the 20 core categories, `safety_ambiguity`, `simple_command_seed`, or `live_check_existing`
- `utterance`, `normalized` — raw and normalized user text
- `context` — preceding turns (`[{"role": "user"|"nikki", "text": "..."}]`)
- `dialogue_act`, `expected_behavior`, `expected_response_note`
- `intent`, `intent_alternatives` — Nikki registry intent(s) or `chat`/`clarify`/`none`
- `risk` — `low`, `medium`, or `high`
- `language` (`en`, `en-IN`, `hi-en`, `te-en`), `speech_style`
- `source`, `source_ref`, `synthetic`, `review_status`
- `stt` — optional object (`original_transcript`, `alternatives`, `correct_transcript`, `alternatives_change_action`, `clarification_required`, `provenance`)

## Commands

Run from the repository root using the project virtualenv:

```powershell
# Rebuild all splits and MANIFEST.json
.venv\Scripts\python.exe scripts/conversation_dataset.py build

# Verify hashes, schema, registry labels, safety guards, private-data filter, and leakage
.venv\Scripts\python.exe scripts/conversation_dataset.py check

# Print coverage and distribution tables
.venv\Scripts\python.exe scripts/conversation_dataset.py report
```

## Known Caveats

- All 205 `synthetic` turns are assistant-authored and have not been human-reviewed.
- All 19 `hi-en` and `te-en` turns are marked `pending_native_speaker_review`.
- Only 4 STT rows have a known `correct_transcript` (from Windows synthesized TTS through Google Web Speech, not real microphone recordings).
- `simple_command_seed` (228 turns, 48.8%) and `run_action` (305 turns, 65.3%) dominate `train_candidate`.
