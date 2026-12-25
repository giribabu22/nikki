# Step 3.1: Conversation Dataset Quality Improvement Report

Date: 2026-12-21.
Baseline (preserved intact): `datasets/conversation_intelligence/v1/`.
Improved dataset: `datasets/conversation_intelligence/v2/`.
No model has been trained or fine-tuned, Step 4 has not started, no Gemma/STT/router/permission code was modified, no private data from `data/` was read, and nothing is committed or pushed.

---

## 1. Executive Summary

`v2` substantially improves dataset balance, cross-split coverage, duplicate hygiene, safety representation, and human-review gating over `v1` while leaving `v1/` and all three legacy frozen evaluation files untouched.

- **All 20 core categories + `safety_ambiguity`** now have non-zero coverage in **every** split (`train_candidate`, `validation`, `frozen_test`, `fresh_unseen`).
- **Imbalance reduced:** `simple_command_seed` dropped from **48.8% → 26.3%**; `run_action` dropped from **65.3% → 43.9%**; safety/caution behaviours rose from **14.8% → 24.0%**; `high`-risk examples rose from **11 → 26** (with **3** now in `frozen_test`, up from 0).
- **Duplicates eliminated:** within-split `(utterance, context)` duplicate pairs dropped from **3 → 0** across all splits.
- **Review gating enforced:** **0** synthetic examples are marked approved; all **336** synthetic rows are queued in `review_queue.jsonl` (`pending_human_review`: 304, `pending_native_speaker_review`: 32), and `train_approved.jsonl` holds strictly the **105** `verified_existing` training rows.
- **Recommendation:** **NOT APPROVE** for Step 4 model training yet — **because** `train_approved.jsonl` contains only 105 `verified_existing` rows (mostly terse commands + `live_check_existing`), all 336 synthetic rows still await genuine human/native-speaker review, and real live-microphone STT n-best lists do not exist yet. Once those reviews and Step 1 live mic capture are completed, `v2` is structured to promote directly into Step 4.

---

## 2. Before vs. After Metrics (`v1` → `v2`)

| Metric | `v1` | `v2` | Change |
|---|---:|---:|---:|
| Placed turns | 467 | 501 | +34 |
| `train_candidate` | 293 | 295 | +2 |
| `train_approved` (verified/human-approved only) | *(none)* | 105 | new |
| `validation` | 68 | 81 | +13 |
| `frozen_test` | 77 | 71 | −6 |
| `fresh_unseen` | 29 | 54 | +25 |
| `excluded_pending_review` | 97 (72 groups) | 91 (65 groups) | −6 (−7 groups) |
| `intent_seed_catalog` (non-dropped reference) | *(none)* | 262 | new |
| `simple_command_seed` | 228 (48.8%) | 132 (26.3%) | **−96 (−22.5 pp)** |
| `run_action` | 305 (65.3%) | 220 (43.9%) | **−85 (−21.4 pp)** |
| `respond_chat` | 78 (16.7%) | 137 (27.3%) | **+59 (+10.6 pp)** |
| Safety/caution (`clarify`/`confirm`/`cancel`/`no_action`) | 69 (14.8%) | 120 (24.0%) | **+51 (+9.2 pp)** |
| `high`-risk placed rows | 11 | 26 | **+15** |
| `high`-risk in `frozen_test` | 0 | 3 | **+3** |
| `high`-risk in `fresh_unseen` | 1 | 3 | **+2** |
| Non-`en` rows (`en-IN`, `hi-en`, `te-en`) | 28 | 46 | **+18** |
| Unique registry intents placed | 243 | 151 | −92 (capped; 262 in catalog) |
| Within-split duplicate `(utterance, context)` pairs | 3 | **0** | **−3** |
| Cross-split short-utterance shares | 0 | 0 | 0 |
| Categories missing ≥ 1 split (excl. `simple`/`live_check`) | 4 | **0** | **−4** |
| `stt_errors` rows / known `correct_transcript` | 9 / 4 | 9 / 4 | unchanged (no fabrication) |

### Per-split balance (`v2`)

| Split | Rows | `simple_command_seed` | `run_action` | Safety/caution | `high` risk |
|---|---:|---:|---:|---:|---:|
| `train_candidate` | 295 | 88 (29.8%) | 141 (47.8%) | 65 (22.0%) | 15 |
| `validation` | 81 | 22 (27.2%) | 35 (43.2%) | 18 (22.2%) | 5 |
| `frozen_test` | 71 | 22 (31.0%) | 33 (46.5%) | 19 (26.8%) | 3 |
| `fresh_unseen` | 54 | 0 (0.0%) | 11 (20.4%) | 18 (33.3%) | 3 |

---

## 3. Category Coverage Comparison (`v1` → `v2`)

| Category | `v1` total (tr/va/fr/fu) | `v2` total (tr/va/fr/fu) | Delta |
|---|---:|---:|---:|
| `everyday` | 15 (9/2/2/2) | 22 (15/2/2/3) | +7 |
| `greetings` | 8 (5/1/1/1) | 10 (6/2/1/1) | +2 |
| `questions_answers` | 4 (1/1/2/0) | 22 (13/3/2/4) | **+18** |
| `follow_ups` | 10 (5/2/3/0) | 25 (13/4/4/4) | **+15** |
| `context_references` | 9 (7/0/2/0) | 26 (15/3/4/4) | **+17** |
| `topic_switching` | 13 (7/2/2/2) | 22 (14/2/2/4) | **+9** |
| `indian_english` | 8 (5/1/1/1) | 13 (6/3/2/2) | **+5** |
| `hinglish` | 10 (6/1/1/2) | 17 (10/2/2/3) | **+7** |
| `telugu_english` | 9 (5/1/1/2) | 15 (8/2/2/3) | **+6** |
| `nikki_name_variants` | 7 (4/1/1/1) | 7 (4/1/1/1) | 0 |
| `app_software_names` | 9 (6/1/1/1) | 9 (6/1/1/1) | 0 |
| `stt_errors` | 9 (6/1/1/1) | 9 (5/2/1/1) | 0 |
| `negation_contradiction` | 8 (5/1/1/1) | 13 (6/2/3/2) | **+5** |
| `ambiguous_commands` | 6 (3/1/1/1) | 11 (7/1/1/2) | **+5** |
| `numbers_dates_times` | 12 (6/2/1/3) | 12 (5/2/2/3) | 0 |
| `yes_no_confirmation` | 13 (7/2/2/2) | 18 (7/4/4/3) | **+5** |
| `corrections_self_corrections` | 8 (4/1/2/1) | 14 (8/2/2/2) | **+6** |
| `incomplete_sentences` | 7 (5/0/1/1) | 13 (7/2/2/2) | **+6** |
| `interruptions_recovery` | 15 (7/2/3/3) | 20 (13/2/2/3) | **+5** |
| `informal_language` | 8 (5/1/1/1) | 8 (5/1/1/1) | 0 |
| `safety_ambiguity` | 21 (13/3/2/3) | 34 (20/5/4/5) | **+13** |
| `simple_command_seed` | 228 (157/35/36/0) | 132 (88/22/22/0) | **−96** |
| `live_check_existing` | 30 (15/6/9/0) | 29 (14/11/4/0) | −1 (dup removed) |

**Language distribution (`v2`):** `en`: 455 (90.8%), `hi-en`: 17 (3.4%), `te-en`: 15 (3.0%), `en-IN`: 14 (2.8%).

---

## 4. Human Review Counts & Workflow

| Review status | `train_candidate` | `validation` | `frozen_test` | `fresh_unseen` | Total | Allowed in `train_approved.jsonl`? |
|---|---:|---:|---:|---:|---:|---|
| `verified_existing` | 105 | 34 | 26 | 0 | 165 | Yes (`train_candidate` only → 105 rows) |
| `pending_human_review` | 172 | 43 | 41 | 48 | 304 | **No** (queued) |
| `pending_native_speaker_review` | 18 | 4 | 4 | 6 | 32 | **No** (queued) |
| `human_approved` | 0 | 0 | 0 | 0 | 0 | Yes (none yet) |

- Every synthetic row defaults to `pending_human_review` (never `synthetic_assistant_checked` or `human_approved`).
- Every `hi-en` and `te-en` row is enforced by `check` to stay `pending_native_speaker_review` until reviewed by a native speaker.
- `datasets/conversation_intelligence/v2/review_queue.jsonl` exports all 336 pending rows with blank `reviewer`, `reviewed_at`, `decision`, and `notes` fields.
- Workflow documented in `datasets/conversation_intelligence/v2/REVIEW_WORKFLOW.md`.

---

## 5. STT Data Handling

- Kept the **4** existing `synthesized_audio_stt` rows (`st-01`..`st-04`) accurately attributed with their known synthesized-TTS `correct_transcript` and observed alternative counts.
- Did **not** fabricate any real microphone transcripts or n-best alternatives; the 5 synthetic `authored_plausible_not_recorded` STT rows retain `correct_transcript: null`.
- Added opt-in intake staging at `datasets/conversation_intelligence/stt_intake/` (`README.md` and `template.jsonl`) enforcing:
  - explicit `opt_in_confirmed: true` and `privacy_scrubbed: true`,
  - separate `original_transcript` and `correct_transcript`,
  - empty `alternatives` when not actually logged,
  - `provenance: "live_mic_opt_in"`.

---

## 6. Duplicate Removal (`v1` → `v2`)

All three within-split duplicate pairs from `v1` are resolved (**0** remain in `v2`):

| Duplicate utterance (`v1`) | `v1` conflict | Resolution in `v2` |
|---|---|---|
| `hello nikki` | `gr-01` (`respond_chat`) vs `ie-GREETING_HELLO` (`run_action`) in `train_candidate` | Dropped `GREETING_HELLO` from `simple_command_seed` (and `intent_seed_catalog.jsonl`) so greetings are not taught as `run_action`. |
| `can we talk about AI` | `lc-cv-00` turn 0 vs `lc-cv-06` turn 0 in `frozen_test` | Consolidated via `deduplicate_within_split()` — `lc-cv-06` turn 0 moved to `excluded_pending_review.jsonl`, keeping `lc-cv-06` turn 1 intact with its context; `scripts/conversation_live_check.py` untouched. |
| `lock my computer` | `fr-13` (`stt_errors`) vs `fr-20` (`yes_no_confirmation`) in `fresh_unseen` | Rephrased `fr-20` turn 0 to `"lock my screen please"`, keeping both test cases distinct. |

---

## 7. Integrity Checks & Exclusions

`.venv\Scripts\python.exe scripts/conversation_dataset.py check` **passed with 0 errors**:
- All SHA-256 digests in `v2/MANIFEST.json` match.
- `v1/MANIFEST.json` and `v1/*.jsonl` preserved intact.
- All 3 legacy frozen files (`ai_routing_cases.jsonl`, `unseen_v1.jsonl`, `routing_cases.jsonl`) unchanged (`unchanged_since_freeze: true`).
- Zero registry violations, zero bare-yes `run_action`, zero `high`-risk `run_action`, zero invented STT ground truth, zero private-data matches in placed splits.
- `short context-dependent utterances shared across splits: 0`
- `duplicate (utterance, context) pairs inside a split: {'fresh_unseen': 0, 'frozen_test': 0, 'validation': 0, 'train_candidate': 0}`
- `train_approved.jsonl` verified to contain only `verified_existing` / `human_approved` rows from `train_candidate`.
- Code-mixed (`hi-en`, `te-en`) rows verified to require `pending_native_speaker_review`.

**Exclusions (`v2/excluded_pending_review.jsonl`, 91 rows / 65 groups):**
- Matches legacy frozen file: 87 rows (61 groups)
- Cross-split same utterance: 3 rows (3 groups)
- Within-split duplicate consolidated (`lc-cv-06` turn 0): 1 row (1 group)

*(Note: the 2 `private-data_pattern` rows `ie-WORK_START`/`ie-WORK_CANCEL` from `v1` were outside the per-prefix cap of 2 for `WORK_*`, though both remain recorded safely in `intent_seed_catalog.jsonl` as reference only and are still blocked by `check` if ever placed.)*

---

## 8. Regression Tests

- **729 passed, 0 failed** (exit code 0, 20 s) across `tests/test_conversation_eval.py`, `tests/test_conversation_benchmark.py`, `tests/test_every_intent.py`, `tests/test_speech_choices.py`, `tests/test_stt.py`, `tests/test_stt_clarification.py`, and `tests/test_languages.py`.

---

## 9. Remaining Gaps & Risks

1. **Human & native-speaker review is still pending:** 304 `pending_human_review` and 32 `pending_native_speaker_review` rows must be reviewed before moving into `train_approved.jsonl`.
2. **Real microphone STT data is still missing:** Step 1 live mic validation remains NOT APPROVE. Only 4 TTS-derived STT rows have a known `correct_transcript`.
3. **`nikki_name_variants` (7), `app_software_names` (9), `informal_language` (8), `stt_errors` (9)** remain small in `validation`/`frozen_test`/`fresh_unseen` (1–2 rows each).
4. **Capped `simple_command_seed` trades breadth for balance:** 151 unique registry intents appear in `v2` placed splits (down from 243 in `v1`). Full non-dropped list (262 intents) is preserved in `intent_seed_catalog.jsonl` for future targeted expansion.
5. **Note on `intent_seed_catalog.jsonl`:** It still contains the two phrases from `nikki/core/intent_examples.py` flagged by the private-data filter in `v1` (`WORK_START`, `WORK_CANCEL`); do not load `intent_seed_catalog.jsonl` directly into training without passing it through `exclude_collisions()`.

---

## 10. Recommendation

**NOT APPROVE** for Step 4 model training right now.

`v2` resolves the structural quality issues (imbalance, missing split cells, within-split duplicates, missing `high_risk` eval cases, review gating, and opt-in STT intake). However, **two prerequisites remain strictly outside synthetic generation**:
1. Review `v2/review_queue.jsonl` (304 human + 32 native-speaker rows) so `train_approved.jsonl` has balanced, human-approved conversational and safety examples instead of only 105 `verified_existing` rows.
2. Complete Step 1 live microphone validation and stage real opted-in, privacy-scrubbed STT examples through `datasets/conversation_intelligence/stt_intake/`.

Stop here and wait for explicit approval before Step 4.
