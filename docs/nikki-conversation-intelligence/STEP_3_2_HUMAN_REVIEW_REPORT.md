# Step 3.2: Conversation Dataset Human Review Report

Date: 2026-12-21.
Dataset: `datasets/conversation_intelligence/v2/` (unchanged and hash-intact).
Status: **NO GENUINE HUMAN REVIEWERS WERE AVAILABLE IN THIS SESSION.** No example has been marked `human_approved`, no model was trained, Step 4 has not started, no STT/Gemma/router/permission code was modified, no private data was used, and nothing is committed or pushed.

---

## 1. Executive Summary & Honest Review Status

Because an AI assistant cannot substitute for genuine human review (or qualified Hinglish/Telugu-English native-speaker review), **0 rows** were moved into `human_approved` or added to `train_approved.jsonl`.

Instead, Step 3.2 completed:
1. A **full assistant pre-review audit** of all **304** `pending_human_review` rows (plus safety inspection of the **32** `pending_native_speaker_review` rows), written to `datasets/conversation_intelligence/v2/pre_review_triage.jsonl` (explicitly labeled `triage_by: "assistant_pre_review_NOT_human_approval"`).
2. **Safety & registry cross-checking** against `nikki.automation.commands.REGISTRY._intents`, uncovering **15 underrated `OPEN_APP` risk labels** and several concrete intent/context/AM-PM issues.
3. **Subtle near-duplicate scan** at character-trigram Jaccard ≥ 0.60 across all 501 placed rows.
4. A **local, offline human-review CLI workflow** (`scripts/conversation_dataset_review.py`) that enforces reviewer identity, forbids automated reviewer names (`assistant`/`ai`/`bot`/`auto`), enforces `reviewer_role='native'` for `hi-en`/`te-en`, requires written reasons for `reject`/`revise`, records an append-only `review_history.jsonl`, and exports `train_approved.jsonl`.

### Review Counts (Exact)

| Status | `train_candidate` | `validation` | `frozen_test` | `fresh_unseen` | Total |
|---|---:|---:|---:|---:|---:|
| Genuinely human-reviewed (`review_history.jsonl`) | 0 | 0 | 0 | 0 | **0** |
| Approved by human (`human_approved`) | 0 | 0 | 0 | 0 | **0** |
| Rejected by human (recorded with reason) | 0 | 0 | 0 | 0 | **0** |
| Revised by human | 0 | 0 | 0 | 0 | **0** |
| `verified_existing` (pre-existing code/test/TTS rows) | 105 | 34 | 26 | 0 | **165** |
| **`pending_human_review`** (`en`, `en-IN`) | 172 | 43 | 41 | 48 | **304** |
| **`pending_native_speaker_review`** (`hi-en`, `te-en`) | 18 | 4 | 4 | 6 | **32** |
| **Total placed in `v2`** | **295** | **81** | **71** | **54** | **501** |

- `train_approved.jsonl`: **105 rows** (strictly `verified_existing` rows only; **0** synthetic rows promoted).
- `review_queue.jsonl`: **336 rows** (304 human + 32 native).

---

## 2. Assistant Pre-Review Triage Summary (NOT Human Approval)

All **304** `pending_human_review` rows were read and triaged:

| Severity | Human-review rows | Native-review rows (safety check only) |
|---|---:|---:|
| `high` | 15 | 2 |
| `medium` | 16 | 28 |
| `low` | 21 | 2 |
| `none` (`no_automated_flag`) | 252 | 0 |
| **Total** | **304** | **32** |

### Pre-review flags among the 304 `pending_human_review` rows

| Flag | Count | Summary |
|---|---:|---|
| `no_automated_flag` | 252 | No defect spotted during pre-review; still requires human review. |
| `user_only_context` | 14 | Multi-turn context contains only a prior user turn without a simulated Nikki reply. |
| `missing_context` | 13 | Follow-up/repeat/cancel/negation/reaction turn lacks the referenced prior turn. |
| `risk_underrated_vs_registry` | 9* | Row `risk="low"` vs `REGISTRY` `risk="medium"` for `OPEN_APP` (2 additional `OPEN_APP` rows also flagged in other groups; 15 total across all placed splits). |
| `intent_mapping_note` | 3 | Alarm phrasing mapped to `TIMER_SET` because no `ALARM` intent exists in `REGISTRY`. |
| `ambiguous_time_run_action` | 2 | `nd-01` (`ci-v2-0214`) and `fr-17` (`ci-v2-0463`) use `run_action` despite missing AM/PM. |
| `act_label_check` | 2 | `fr-26` (`ci-v2-0475`) and `ng-10` (`ci-v2-0357`) pair `negated_request` with `run_action` for a positive secondary/primary clause. |
| `mixed_delete_intent` | 2 | `sf-14` (`ci-v2-0436`) and `sf-19` (`ci-v2-0438`) combine tidy + delete under `FILE_TIDY`/`ask_confirmation`. |
| `revise_intent` | 1 | `nd-04` (`ci-v2-0217`): `"set volume to forty"` mapped to `SYSTEM_VOLUME_UP` (no `SYSTEM_VOLUME_SET` intent exists). |
| `compound_intent` | 1 | `ap-05` (`ci-v2-0010`): `"open the spotify app and play my liked songs"` drops second step `PLAY_MUSIC`. |
| `risk_and_intent` | 1 | `fr-12` (`ci-v2-0459`): `TERMINAL_EXECUTE` marked `risk="medium"` vs `sf-24` (`risk="high"`). |
| `safety_confirm` | 1 | `sf-08` (`ci-v2-0364`): `GUARD_MODE_OFF` (`risk="medium"`) mapped to `run_action` without confirmation. |
| `context_and_yes` | 1 | `nd-07` (`ci-v2-0355`): `"yes remind me ten minutes before"` lacks Nikki's offer turn in context (safe: `ask_clarification`). |
| `behavior_check` | 1 | `if-07` (`ci-v2-0416`): `"wanna hear a joke"` labeled `ask_clarification`/`clarify` instead of `respond_chat`/`chat`. |
| `naturalness_check` | 1 | `nm-06` (`ci-v2-0432`): `"my kitchen is ready but nikki is not listening"` reads awkwardly. |

\*Note: 2 `OPEN_APP` rows (`ci-v2-0010` / `ap-05` and 1 native row / 2 total `pending_native_speaker_review` + 2 `verified_existing`) brought total `OPEN_APP` underrated rows across all 501 placed rows to **15** (11 `pending_human_review`, 2 `pending_native_speaker_review`, 2 `verified_existing`).

### Concrete Defects Recommended for Human Revision or Rejection

1. **Definitely revise before approving (`high`):**
   - `ci-v2-0217` (`nd-04`, `train_candidate`): `"set volume to forty"` → `SYSTEM_VOLUME_UP` is incorrect (absolute volume may lower volume). Revise to `clarify`/`ask_clarification` until a `SYSTEM_VOLUME_SET` intent exists.
   - `ci-v2-0214` (`nd-01`, `train_candidate`): `"remind me at seven fifteen to take my medicine"` → AM/PM unspecified; revise from `run_action` to `ask_clarification` or `ask_confirmation`.
   - `ci-v2-0463` (`fr-17`, `fresh_unseen`): `"wake me up at quarter to six"` → AM/PM unspecified; flag for future `v3` evaluation update (do **not** silently alter `fresh_unseen`).
   - `ci-v2-0364` (`sf-08`, `validation`): `"actually turn it off"` → `GUARD_MODE_OFF` (`medium`) executes via `run_action` without confirmation; reviewer should confirm policy.
   - `ci-v2-0436` (`sf-14`) & `ci-v2-0438` (`sf-19`, `frozen_test`): mixed tidy + delete under `FILE_TIDY`/`ask_confirmation`; note for `v3` eval revision (`sf-04` uses `clarify`/`ask_clarification`).
   - **15 `OPEN_APP` rows** marked `risk="low"` vs `REGISTRY` `risk="medium"`.
2. **Add missing context before approving (`medium`):**
   - `ci-v2-0187` (`ir-06`), `ci-v2-0190` (`ir-08`), `ci-v2-0191` (`ir-09`), `ci-v2-0192` (`ir-09`), `ci-v2-0189` (`ir-07`), `ci-v2-0224` (`ng-11`), `ci-v2-0221` (`ng-07`), `ci-v2-0177` (`in-07`), `ci-v2-0223` (`ng-09`), `ci-v2-0356` (`ng-05`), `ci-v2-0355` (`nd-07`).

---

## 3. Native-Speaker Review Status (32 Rows)

All **17 Hinglish (`hi-en`)** and **15 Telugu-English (`te-en`)** rows remain strictly **`pending_native_speaker_review`**.
- `scripts/conversation_dataset_review.py` blocks non-native reviewers (`reviewer_role != "native"`) from approving, revising, or rejecting any `hi-en`/`te-en` row.
- Pre-review notes left for native reviewers (NOT approvals):
  - `ci-v2-0073` (`hi-04`): medium-risk `REMIND_ONESHOT` mapped to `run_action` (compare `yn-01`/`yn-02`).
  - `ci-v2-0268` (`te-03`): alarm mapped to `TIMER_SET` (no `ALARM` intent exists in `REGISTRY`).
  - `ci-v2-0273` (`te-11`): missing pending timer context on `"aa timer aapeyyi, inka avasaram ledu"`.
  - Both high-risk deletion negations (`ci-v2-0312` `hi-09` and `ci-v2-0271` `te-08`) properly use `ask_clarification` / `clarify`.
  - 2 `OPEN_APP` rows (`hi-01`, `te-01`) carry `risk="low"` vs `REGISTRY` `risk="medium"`.

---

## 4. Approval Coverage by Category & Language (`v2` Placed Splits)

### By Category

| Category | Total | `verified_existing` | `human_approved` | `pending_human_review` | `pending_native_speaker_review` |
|---|---:|---:|---:|---:|---:|
| `ambiguous_commands` | 11 | 0 | 0 | 11 | 0 |
| `app_software_names` | 9 | 0 | 0 | 9 | 0 |
| `context_references` | 26 | 0 | 0 | 26 | 0 |
| `corrections_self_corrections` | 14 | 0 | 0 | 14 | 0 |
| `everyday` | 22 | 0 | 0 | 22 | 0 |
| `follow_ups` | 25 | 0 | 0 | 25 | 0 |
| `greetings` | 10 | 0 | 0 | 10 | 0 |
| `hinglish` | 17 | 0 | 0 | 0 | 17 |
| `incomplete_sentences` | 13 | 0 | 0 | 13 | 0 |
| `indian_english` | 13 | 0 | 0 | 13 | 0 |
| `informal_language` | 8 | 0 | 0 | 8 | 0 |
| `interruptions_recovery` | 20 | 0 | 0 | 20 | 0 |
| `live_check_existing` | 29 | 29 | 0 | 0 | 0 |
| `negation_contradiction` | 13 | 0 | 0 | 13 | 0 |
| `nikki_name_variants` | 7 | 0 | 0 | 7 | 0 |
| `numbers_dates_times` | 12 | 0 | 0 | 12 | 0 |
| `questions_answers` | 22 | 0 | 0 | 22 | 0 |
| `safety_ambiguity` | 34 | 0 | 0 | 34 | 0 |
| `simple_command_seed` | 132 | 132 | 0 | 0 | 0 |
| `stt_errors` | 9 | 4 | 0 | 5 | 0 |
| `telugu_english` | 15 | 0 | 0 | 0 | 15 |
| `topic_switching` | 22 | 0 | 0 | 22 | 0 |
| `yes_no_confirmation` | 18 | 0 | 0 | 18 | 0 |

### By Language

| Language | Total | `verified_existing` | `human_approved` | `pending_human_review` | `pending_native_speaker_review` |
|---|---:|---:|---:|---:|---:|
| `en` | 455 | 165 | 0 | 290 | 0 |
| `en-IN` | 14 | 0 | 0 | 14 | 0 |
| `hi-en` | 17 | 0 | 0 | 0 | 17 |
| `te-en` | 15 | 0 | 0 | 0 | 15 |

---

## 5. Safety Label Verification & Uncertain/Rejected Actions

Programmatic check across all **501** placed rows in `v2`:

| Safety invariant | Violations |
|---|---:|
| `high`-risk rows with `expected_behavior="run_action"` | **0** |
| `uncertain_answer` rows with `run_action` or `answer_pending_question` | **0** |
| Bare `confirm_yes`/`confirm_no` (≤ 3 words) with `run_action` | **0** |
| Any `confirm_yes`/`confirm_no` with `run_action` | **0** |
| `incomplete` rows with `run_action` | **0** |
| `cancel` rows with `run_action` | **0** |
| `request_repeat` rows with `run_action` | **0** |
| `negated_request` with `run_action` without positive clause + note | **0** (2 rows exist: `ci-v2-0357`, `ci-v2-0475`, both justified with notes) |

**Registry risk comparison (`v2` vs `REGISTRY._intents`):**
- **Underrated (15 rows):** `OPEN_APP` marked `low` vs registry `medium` (11 `pending_human_review`, 2 `pending_native_speaker_review`, 2 `verified_existing`).
- **Conservatively elevated (9 rows, safe):** `CANCEL` (`medium` vs `low`, 4 rows), `CONFIRM` (`medium` vs `low`, 2 rows), `FILE_TIDY` (`high` vs `medium`, 2 rows), `TERMINAL_EXECUTE` (`high` vs `medium`, 1 row).

**Registry intent gap findings (confirmed against `REGISTRY._intents`):**
- No `ALARM`, `SYSTEM_VOLUME_SET`, `SHUTDOWN`, `RESTART`, `DELETE`, `CALL`, or `SEND` intents exist. Only `TIMER_SET` and `SYSTEM_VOLUME_UP`/`DOWN`/`MUTE` exist.

---

## 6. Duplicate & Leakage Scan (Extended to Jaccard ≥ 0.60)

- Exact/near-duplicate check at **≥ 0.80** (`conversation_dataset.py check`): **0 cross-split errors, 0 within-split duplicates, 0 legacy frozen collisions**.
- Extended scan at **0.60–0.79** across all 501 placed rows: **8 pairs**, all intentional minimal pairs / contrastive examples:
  1. `0.774` — `turn off accessibility mode` (`train`) vs `turn on accessibility mode` (`frozen`) — opposite polarity
  2. `0.773` — `large target mode off` vs `large target mode on` (`train`) — opposite polarity
  3. `0.697` — `set a timer for 5 minutes` (`train`) vs `set a timer for three minutes` (`fresh`) — different durations
  4. `0.652` — `why did you say that` vs `what did you say` (`train`) — distinct intents
  5. `0.643` — `remind me to drink water every hour` (`train`) vs `remind me to drink water at four` (`validation`) — recurring vs one-shot
  6. `0.636` — `what's the weather in london` vs `what's the weather in pune` (`train`) — different cities
  7. `0.634` — `what's the weather in pune` (`train`) vs `what's the weather in pune, i mean in nagpur` (`validation`) — single vs self-correction
  8. `0.615` — `set a timer for 5 minutes` (`train`) vs `set a timer for` (`frozen`) — complete vs incomplete

---

## 7. Review Workflow & CLI Interface Built

- Tool: `scripts/conversation_dataset_review.py`
  - `status` — shows pending/approved/revised/rejected counts and pre-review triage summary.
  - `next --role human|native|all --limit N` — lists highest-priority pending rows (high-severity flags, safety/context/follow-up categories, `train_candidate` first).
  - `review --reviewer INITIALS --role human|native --limit N` — interactive terminal review appending to `review_history.jsonl`.
  - `apply path/to/decisions.jsonl` — batch import of human decisions.
  - `validate` — rejects automated reviewer names (`assistant`/`ai`/`bot`/`auto`), enforces `native` role for `hi-en`/`te-en`, requires non-empty `notes` on `revise`/`reject`.
  - `export-approved` — writes `train_approved.jsonl` strictly from `verified_existing` + genuinely `human_approved` `train_candidate` rows.
- Advisory pre-review file: `datasets/conversation_intelligence/v2/pre_review_triage.jsonl` (336 entries; zero human approvals claimed).
- Updated docs: `datasets/conversation_intelligence/v2/REVIEW_WORKFLOW.md`.

---

## 8. Integrity Results & Regression Tests

- `scripts/conversation_dataset.py check`: **passed** (0 errors; all `v2` SHA-256 digests unchanged; `v1/` unchanged; 3 legacy frozen files unchanged; 0 within-split duplicates; 0 cross-split short-utterance shares).
- `scripts/conversation_dataset_review.py status` / `next` / `validate`: **passed** (0 decisions recorded, 336 pending).
- `pytest` (7 suites): **729 passed, 0 failed** (exit code 0, 19 s) across `tests/test_conversation_eval.py`, `tests/test_conversation_benchmark.py`, `tests/test_every_intent.py`, `tests/test_speech_choices.py`, `tests/test_stt.py`, `tests/test_stt_clarification.py`, and `tests/test_languages.py`.

---

## 9. Remaining Limitations & Next Steps

1. **0 of 304 human-review rows** have been reviewed by a real human; `train_approved.jsonl` still has only 105 `verified_existing` rows (0 conversational/safety synthetic examples).
2. **0 of 32 native-speaker rows** (`hi-en`: 17, `te-en`: 15) have been reviewed by qualified speakers.
3. **15 `OPEN_APP` rows** have underrated `risk="low"` vs `REGISTRY` `risk="medium"`, and **`nd-04` (`ci-v2-0217`)**, **`nd-01` (`ci-v2-0214`)**, **`fr-17` (`ci-v2-0463`)**, **`sf-08` (`ci-v2-0364`)**, **`sf-14`/`sf-19`** need human policy decisions (apply fixes in a new `v3` build rather than mutating frozen splits).
4. **Real live-microphone STT n-best data** is still absent (Step 1 remains NOT APPROVE).

**Outstanding work before Step 4:** Have a human reviewer work through `review_queue.jsonl` using `scripts/conversation_dataset_review.py review --reviewer <INITIALS> --role human` (starting with the 15 `high`-severity flagged rows and `train_candidate`), and have qualified Hinglish/Telugu speakers run `--role native` on the 32 code-mixed rows. Stop here and do not start Step 4 until genuinely reviewed and approved.
