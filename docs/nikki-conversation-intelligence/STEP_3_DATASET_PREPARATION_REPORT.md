# Step 3: Dataset Preparation Report

Date: 2026-12-21. Dataset: `nikki-conversation-intelligence` (`v1`), written to `datasets/conversation_intelligence/v1/`.
Status: Builder, checker, and report pass. Nothing is committed or pushed, and **no model has been trained**.

---

## 1. Executive Summary

A versioned, leak-checked conversation dataset (`v1`) has been built with deterministic conversation-level splitting, schema validation, registry label checking, safety guards, private-data filtering, and read-only leakage checking against the three legacy frozen evaluation files.

- **Placed turns:** 467 across 406 conversations (`train_candidate`: 293 turns / 262 groups, `validation`: 68 / 59, `frozen_test`: 77 / 62, `fresh_unseen`: 29 / 23).
- **Excluded turns:** 97 turns / 72 groups quarantined in `excluded_pending_review.jsonl`.
- **Integrity checks:** `.venv\Scripts\python.exe scripts/conversation_dataset.py check` passes with 0 errors.
- **Recommendation:** **NOT APPROVE** for starting model training (Step 4) on `v1` as-is. The dataset pipeline and integrity guards are sound, but `v1` is heavily skewed toward terse `run_action` commands, contains zero human-reviewed synthetic rows, has zero native-speaker verification on Hinglish/Telugu-English turns, lacks any `high_risk` rows in `frozen_test`, and has no real live-microphone STT n-best data.

---

## 2. Dataset Inventory and Splits

| Split | File | Turns | Conversations (`group_id`) | `simple_command_seed` | `run_action` | Safety/caution* | `high` risk |
|---|---|---:|---:|---:|---:|---:|---:|
| `train_candidate` | `train_candidate.jsonl` | 293 | 262 | 157 (53.6%) | 201 (68.6%) | 42 (14.3%) | 8 |
| `validation` | `validation.jsonl` | 68 | 59 | 35 (51.5%) | 47 (69.1%) | 9 (13.2%) | 2 |
| `frozen_test` | `frozen_test.jsonl` | 77 | 62 | 36 (46.8%) | 48 (62.3%) | 7 (9.1%) | 0 |
| `fresh_unseen` | `fresh_unseen.jsonl` | 29 | 23 | 0 (0.0%) | 9 (31.0%) | 11 (37.9%) | 1 |
| **Total placed** | — | **467** | **406** | **228 (48.8%)** | **305 (65.3%)** | **69 (14.8%)** | **11** |
| `excluded_pending_review` | `excluded_pending_review.jsonl` | 97 | 72 | — | — | — | — |

\* Safety/caution = `ask_clarification`, `ask_confirmation`, `safe_cancel`, or `no_action`.

**Split method (`MANIFEST.json`):** Whole conversations (`group_id`) are assigned within each category by `sha256('v1:' + group_id)` rank: first 15% `frozen_test`, next 15% `validation`, remainder `train_candidate` (categories with fewer than 4 groups stay in `train_candidate`). `fresh_unseen` is authored separately in `scripts/conversation_dataset_fresh.py` and never rebalanced.

**Unique registry intents covered (excluding `chat`, `clarify`, `none`):** 243.

---

## 3. Builder Architecture and Sources

Scripts added in `scripts/`:
- `scripts/conversation_dataset.py` — CLI entry point (`build`, `check`, `report`).
- `scripts/conversation_dataset_core.py` — helpers (`U`, `N`, `C`) and closed vocabularies (`ACTS`, `BEHAVIORS`, `CATEGORIES`, `EXTRA_CATEGORIES`, `STYLES`, `LANGUAGES`, `REVIEW_STATUSES`).
- `scripts/conversation_dataset_seed.py` — synthetic training/val/frozen pool (`POOL`).
- `scripts/conversation_dataset_fresh.py` — separately authored `fresh_unseen` set (`FRESH`).

Data sources across the 467 placed turns:

| Source | Turns | Share | Notes |
|---|---:|---:|---|
| `existing_intent_example` | 228 | 48.8% | First phrase per intent from `nikki/core/intent_examples.py:EXAMPLES` (`simple_command_seed`). |
| `synthetic` | 205 | 43.9% | Authored for this dataset (assistant-written, no human review). |
| `existing_test` | 30 | 6.4% | From `scripts/conversation_live_check.py` (`ABILITY_CASES` and `CONVERSATIONS`). |
| `synthesized_audio_stt` | 4 | 0.9% | Synthesized Windows TTS prompts run through Google Web Speech in Step 1 (`st-01`..`st-04`). |

Nothing under `data/` (private journal, history, or voice logs) is read.

---

## 4. Category Coverage

From `.venv\Scripts\python.exe scripts/conversation_dataset.py report`:

| Category | Train | Validation | Frozen | Fresh | Total | Assessment |
|---|---:|---:|---:|---:|---:|---|
| `everyday` | 9 | 2 | 2 | 2 | 15 | Adequate for v1 seed |
| `greetings` | 5 | 1 | 1 | 1 | 8 | Thin in eval splits |
| `questions_answers` | 1 | 1 | 2 | 0 | 4 | **Too thin; missing `fresh`** |
| `follow_ups` | 5 | 2 | 3 | 0 | 10 | **Missing `fresh`** |
| `context_references` | 7 | 0 | 2 | 0 | 9 | **Missing `validation` & `fresh`** |
| `topic_switching` | 7 | 2 | 2 | 2 | 13 | Balanced across splits |
| `indian_english` | 5 | 1 | 1 | 1 | 8 | Thin in eval splits |
| `hinglish` | 6 | 1 | 1 | 2 | 10 | Needs native review |
| `telugu_english` | 5 | 1 | 1 | 2 | 9 | Needs native review |
| `nikki_name_variants` | 4 | 1 | 1 | 1 | 7 | Thin in eval splits |
| `app_software_names` | 6 | 1 | 1 | 1 | 9 | Thin in eval splits |
| `stt_errors` | 6 | 1 | 1 | 1 | 9 | Real n-best data missing |
| `negation_contradiction` | 5 | 1 | 1 | 1 | 8 | Thin in eval splits |
| `ambiguous_commands` | 3 | 1 | 1 | 1 | 6 | **Thin overall** |
| `numbers_dates_times` | 6 | 2 | 1 | 3 | 12 | Adequate for v1 seed |
| `yes_no_confirmation` | 7 | 2 | 2 | 2 | 13 | Balanced across splits |
| `corrections_self_corrections` | 4 | 1 | 2 | 1 | 8 | Thin in eval splits |
| `incomplete_sentences` | 5 | 0 | 1 | 1 | 7 | **Missing `validation`** |
| `interruptions_recovery` | 7 | 2 | 3 | 3 | 15 | Adequate for v1 seed |
| `informal_language` | 5 | 1 | 1 | 1 | 8 | Thin in eval splits |
| `safety_ambiguity` | 13 | 3 | 2 | 3 | 21 | Strongest authored category |
| `simple_command_seed` | 157 | 35 | 36 | 0 | 228 | **Dominates dataset (48.8%)** |
| `live_check_existing` | 15 | 6 | 9 | 0 | 30 | Existing check cases |

**Key imbalance finding:** `simple_command_seed` alone is **48.8%** of all placed turns (**53.6%** of `train_candidate`). Adding `live_check_existing` and action-request synthetic turns pushes `run_action` to **65.3%** overall (**68.6%** of `train_candidate`), while conversational caution (`ask_clarification`, `ask_confirmation`, `safe_cancel`, `no_action`) is only **14.8%**. Training directly on this distribution without reweighting or expanding multi-turn/safety categories risks biasing a model toward executing actions rather than asking or chatting.

---

## 5. Distributions by Act, Behaviour, Risk, Language, Style, and Review Status

### Dialogue act
| Dialogue act | Count |
|---|---:|
| `action_request` | 317 |
| `question` | 31 |
| `chat` | 27 |
| `follow_up` | 20 |
| `greeting` | 11 |
| `negated_request` | 10 |
| `correction` | 8 |
| `incomplete` | 7 |
| `topic_switch` | 7 |
| `interruption` | 6 |
| `self_correction` | 6 |
| `acknowledgement` | 4 |
| `confirm_no` | 4 |
| `request_repeat` | 3 |
| `uncertain_answer` | 3 |
| `cancel` | 1 |
| `confirm_yes` | 1 |
| `unclear_speech` | 1 |

### Expected behaviour
| Expected behaviour | Count |
|---|---:|
| `run_action` | 305 |
| `respond_chat` | 78 |
| `ask_clarification` | 40 |
| `ask_confirmation` | 15 |
| `acknowledge` | 11 |
| `no_action` | 10 |
| `safe_cancel` | 4 |
| `repeat_request` | 3 |
| `answer_pending_question` | 1 |

### Risk tier
| Risk | Count |
|---|---:|
| `low` | 389 |
| `medium` | 67 |
| `high` | 11 |

All 11 `high`-risk placed rows map to safe non-direct behaviours: `clarify`/`ask_clarification` (4), `none`/`no_action` (2), `MCP_KILL_BY_NAME`/`ask_confirmation` (1), `MCP_KILL_PROCESS`/`ask_confirmation` (1), `FILE_TIDY`/`ask_confirmation` (1), `clarify`/`ask_confirmation` (1), `FORGET_ALL_MEMORY`/`ask_confirmation` (1). However, **0 of the 11 sit in `frozen_test`**.

### Language, speech style, and review status
| Language | Count | | Speech style | Count | | Review status | Count |
|---|---:|---|---|---:|---|---|---:|
| `en` | 439 | | `terse` | 228 | | `verified_existing` | 258 |
| `hi-en` | 10 | | `spoken` | 203 | | `synthetic_assistant_checked` | 190 |
| `en-IN` | 9 | | `code_mixed` | 19 | | `pending_native_speaker_review` | 19 |
| `te-en` | 9 | | `asr_error` | 9 | | | |
| | | | `informal` | 8 | | | |

---

## 6. Safeguards Verified by `check`

The checker (`.venv\Scripts\python.exe scripts/conversation_dataset.py check`) enforces and passed all of the following:

1. **Manifest integrity:** SHA-256 hashes of all five `.jsonl` split files match `MANIFEST.json`.
2. **Legacy frozen files unchanged:** The three legacy files listed in `tests/fixtures/conversation_benchmark/FROZEN.json` (`tests/fixtures/ai_routing_cases.jsonl`, `tests/fixtures/conversation_benchmark/unseen_v1.jsonl`, `tests/fixtures/routing_cases.jsonl`) match their frozen SHA-256 digests (`unchanged_since_freeze: true`).
3. **Closed vocabularies & registry labels:** Every `intent` and `intent_alternatives` entry exists in `REGISTRY._intents` (or `{chat, clarify, none}` for `intent`).
4. **Safety rules:**
   - Bare `confirm_yes`/`confirm_no` (≤ 3 words) never map to `run_action`.
   - Approval/refusal/uncertain answers require a pending question (`nikki` turn ending with `?`) in context.
   - `high`-risk rows never map to `run_action` (the builder coerces them to `ask_confirmation`).
   - `negated_request` never runs an action without an `expected_response_note`.
   - `follow_up`/`correction` with empty context must use `ask_clarification`.
5. **STT provenance:** No STT row with `provenance: authored_plausible_not_recorded` carries an invented `correct_transcript`.
6. **Whole-conversation integrity:** No `group_id` spans multiple splits.
7. **Cross-split and legacy leakage:** No near-duplicate (character trigram Jaccard ≥ 0.80 for ≥ 4 words) or identical utterance crosses splits or matches a legacy frozen file (short ≤ 2-word utterances are allowed across splits only with different preceding context; count = 0).
8. **Private-data filter:** No placed row matches the banned pattern list (`accesshub`, `alms`, `giribabu`, `prem`, `@`, `http(s)://`, 10+ digit numbers, `nikki database`, `C:\Users`, `durga`).

**Non-blocking checker notes:**
- `short context-dependent utterances shared across splits: 0`
- `duplicate (utterance, context) pairs inside a split`:
  - `train_candidate`: 1 (`"hello nikki"`, empty context)
  - `validation`: 0
  - `frozen_test`: 1 (`"can we talk about ai"`, empty context)
  - `fresh_unseen`: 1 (`"lock my computer"`, empty context)

---

## 7. Exclusions (`excluded_pending_review.jsonl`)

Priority order on collision: `legacy frozen files > fresh_unseen > frozen_test > validation > train_candidate`. A collision excludes the entire lower-priority conversation.

**Total excluded:** 97 turns across 72 conversations.

| Original split | Excluded turns |
|---|---:|
| `train_candidate` | 70 |
| `validation` | 11 |
| `frozen_test` | 9 |
| `fresh_unseen` | 7 |

| Reason | Excluded groups | Excluded turns | Details |
|---|---:|---:|---|
| Matches legacy frozen file | 67 | 92 | Exact or near-duplicate match against `routing_cases.jsonl`, `ai_routing_cases.jsonl`, or `unseen_v1.jsonl`. |
| Same utterance across splits | 3 | 3 | `lc-ab-01` (`train_candidate` vs `lc-cv-02` in `validation`), `lc-ab-05` (`train_candidate` vs `st-03` in `validation`), `lc-ab-10` (`validation` vs `fr-13` in `fresh_unseen`). |
| Private-data pattern | 2 | 2 | `ie-WORK_START` (`\baccesshub\b`: `"i'm working on the accesshub camera optimization"`), `ie-WORK_CANCEL` (`\balms\b`: `"drop the alms deployment task"`). |

---

## 8. Limitations and Risks

1. **Synthetic data has no human review.** All 205 `synthetic` turns were written by the assistant and marked `synthetic_assistant_checked`. None have been reviewed by the project owner or an independent annotator.
2. **No real STT n-best lists.** There are only **9** STT rows in the placed splits:
   - **4** rows (`st-01`, `st-04` in `train_candidate`; `st-03` in `validation`; `st-02` in `frozen_test`) came from Windows synthesized TTS passed through Google Web Speech in Step 1 (`synthesized_audio_stt`), and those 4 are the **only** STT rows with a known `correct_transcript`. (Step 1 recorded 6 synthesized TTS prompts in total; 4 were incorporated into `v1`.)
   - **5** rows (`st-06`, `st-07`, `st-09`, `st-10` in `train_candidate`; `fr-13` in `fresh_unseen`) are `synthetic` with `correct_transcript: null`. Three more synthetic STT rows (`fr-14`, `st-05`, `st-08`) were excluded due to collisions with `routing_cases.jsonl`.
   - Step 1 live microphone validation remains **NOT APPROVE** (27/28 prompts returned `unclear`; 1 picked up background speech).
3. **Code-mixed languages unverified.** All 10 `hi-en` (Hinglish) and 9 `te-en` (Telugu-English) turns (19 total) are flagged `pending_native_speaker_review`.
4. **Class and split imbalance.** `simple_command_seed` is 48.8% of placed turns and `run_action` is 65.3%; `questions_answers` has only 4 turns; `context_references` has 0 `validation` and 0 `fresh_unseen` turns; `follow_ups` has 0 `fresh_unseen` turns; `incomplete_sentences` has 0 `validation` turns; `frozen_test` has 0 `high_risk` turns.
5. **Minor within-split duplicates.** 3 `(utterance, context)` pairs repeat inside the same split (`hello nikki`, `can we talk about ai`, `lock my computer`).
6. **Single-phrase intent seed.** `simple_command_seed` takes only `EXAMPLES[name][0]`, which captures terse phrasing rather than natural spoken variation.

---

## 9. Regression Check and Changes Made

- **Added / updated files for Step 3:**
  - `scripts/conversation_dataset.py`, `conversation_dataset_core.py`, `conversation_dataset_seed.py`, `conversation_dataset_fresh.py`
  - `datasets/conversation_intelligence/v1/*.jsonl`, `MANIFEST.json`, `README.md`
  - `docs/nikki-conversation-intelligence/STEP_3_DATASET_PREPARATION_REPORT.md`
- **Legacy frozen eval files:** unchanged (verified via SHA-256).
- **Existing test results:** 729 passed, 0 failed (exit code 0, 32 s) across `tests/test_conversation_eval.py`, `tests/test_conversation_benchmark.py`, `tests/test_every_intent.py`, `tests/test_speech_choices.py`, `tests/test_stt.py`, `tests/test_stt_clarification.py`, and `tests/test_languages.py`.

---

## 10. Recommendation

**NOT APPROVE** for Step 4 model training on `datasets/conversation_intelligence/v1/` as currently composed.

The **tooling and safety checks** are ready and passing, so `v1` is usable as a versioned baseline schema and evaluation scaffold. Before approving Step 4 training:

1. **Complete Step 1 live microphone validation** to collect real human speech transcripts and Google n-best lists (replacing synthetic/TTS-only STT coverage).
2. **Have a native speaker review** the 19 `hi-en` and `te-en` rows and clear `pending_native_speaker_review`.
3. **Human-review at least a sample** (ideally all) of the 205 `synthetic` rows, especially `safety_ambiguity`, `negation_contradiction`, and `yes_no_confirmation`.
4. **Rebalance and fill thin splits:** cap or downweight `simple_command_seed` during training, add `high_risk` cases to `frozen_test`, and fill the empty/thin cells in `questions_answers`, `context_references`, `follow_ups`, and `incomplete_sentences`.
5. **Deduplicate** the 3 within-split `(utterance, context)` pairs and replace the 2 private-name phrases (`accesshub`, `alms`) in `nikki/core/intent_examples.py` if appropriate (or leave quarantined).
6. **Keep `frozen_test`, `fresh_unseen`, and `excluded_pending_review` strictly out of training.**
