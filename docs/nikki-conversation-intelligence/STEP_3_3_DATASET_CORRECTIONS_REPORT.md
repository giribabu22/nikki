# Step 3.3: Dataset Label and Safety Corrections Report

Date: 2026-12-21.
Source baseline (preserved untouched): `datasets/conversation_intelligence/v2/`.
Corrected dataset: `datasets/conversation_intelligence/v3/` (built by `scripts/conversation_dataset_v3.py`).
No model was trained or fine-tuned, Step 4 has not started, no production permission/STT/Gemma/router code was modified, no private data was collected, and nothing is committed or pushed. **Zero synthetic rows have been marked `human_approved`.**

---

## 1. Executive Summary

All objectively verifiable non-frozen errors identified in Step 3.2 have been corrected into a new versioned dataset `datasets/conversation_intelligence/v3/`, producing **47 audited field corrections** across `train_candidate` and `validation` while keeping:
- `v1/`, `v2/`, and all **3 legacy frozen evaluation files** 100% untouched and hash-identical.
- `v3/frozen_test.jsonl` and `v3/fresh_unseen.jsonl` **content-identical** to `v2` (verified programmatically ignoring only `id`/`v2_id`).
- All **304** `pending_human_review` and **32** `pending_native_speaker_review` rows strictly unapproved (`human_approved: 0`).
- `train_approved.jsonl` restricted to the **105** `verified_existing` training rows.

**Recommendation:** **NOT APPROVE** for Step 4 model training yet. Objectively verifiable non-frozen label/risk/context errors are now fixed, but genuine human review (304 rows), qualified native-speaker review (32 rows), and live-microphone STT validation (Step 1) are still pending.

---

## 2. Before vs. After Metrics (`v2` → `v3`)

| Metric | `v2` | `v3` | Change |
|---|---:|---:|---:|
| Placed turns | 501 | 501 | 0 |
| `train_candidate` / `validation` / `frozen_test` / `fresh_unseen` | 295 / 81 / 71 / 54 | 295 / 81 / 71 / 54 | 0 |
| `train_approved` (`verified_existing` + `human_approved`) | 105 | 105 | 0 |
| `review_queue` (`pending_human` / `pending_native`) | 336 (304 / 32) | 336 (304 / 32) | 0 |
| `human_approved` | 0 | 0 | 0 |
| Risk: `low` / `medium` / `high` | 400 / 75 / 26 | **386 / 89 / 26** | −14 / +14 / 0 |
| Underrated risk vs `REGISTRY` (non-frozen) | 14 | **0** | **−14** |
| Underrated risk vs `REGISTRY` (frozen, deferred) | 1 | 1 | 0 (`in-01`) |
| `run_action` | 220 | **217** | −3 |
| `ask_clarification` | 65 | **68** | +3 |
| `ask_confirmation` | 29 | **30** | +1 |
| `safe_cancel` | 8 | **7** | −1 |
| Empty-context rows | 402 | **392** | −10 |
| Audited field corrections (`correction_log.jsonl`) | — | **47** | new |
| Deferred issues (`deferred_issues.jsonl`) | — | **9** | new |

**Breakdown of the 47 corrections by field:**
- `context`: **25** (12 missing-context prepends across 10 conversations + 13 Nikki replies inserted into user-only context pairs)
- `risk`: **14** (`OPEN_APP`: `low` → `medium`)
- `expected_behavior`: **4** (`nd-04`, `nd-01`, `sf-08`, `in-07`)
- `expected_response_note`: **2** (`ng-07`, `cs-08`)
- `intent`: **1** (`nd-04`: `SYSTEM_VOLUME_UP` → `clarify`)
- `intent_alternatives`: **1** (`ap-05`: added `PLAY_MUSIC`)

---

## 3. Corrections Applied (`v3/correction_log.jsonl`)

### 3.1 Risk Label Corrections (`OPEN_APP`: `low` → `medium`)
Matched against authoritative `nikki.automation.commands.REGISTRY._intents["OPEN_APP"].risk == "medium"`:
- **`train_candidate` (10):** `ap-02`, `ap-03`, `ap-05`, `ap-06`, `ap-08`, `cr-11`, `hi-01` *(kept `pending_native_speaker_review`)*, `nm-01`, `st-02` *(`verified_existing`)*, `ts-09`.
- **`validation` (4):** `ap-01`, `ng-10`, `st-03` *(`verified_existing`)*, `te-01` *(kept `pending_native_speaker_review`)*.
- **Deferred (`frozen_test`, 1):** `ci-v2-0417` (`in-01`) — left untouched because frozen evaluation examples must not be modified.
- **No elevated risk tier was weakened:** `CANCEL` (`medium`, 4 rows), `CONFIRM` (`medium`, 2 rows), `FILE_TIDY` (`high`, 2 rows), and `TERMINAL_EXECUTE` (`sf-24`, `high`, 1 row) were all preserved.

### 3.2 Intent, Expected Behaviour, and Time Ambiguity Corrections
| `v2` ID | Group | Split | Change | Reason |
|---|---|---|---|---|
| `ci-v2-0217` | `nd-04` | `train_candidate` | `intent`: `SYSTEM_VOLUME_UP` → `clarify`; `expected_behavior`: `run_action` → `ask_clarification` | No `SYSTEM_VOLUME_SET` intent exists in `REGISTRY`; mapping absolute `"set volume to forty"` to `SYSTEM_VOLUME_UP` is wrong. |
| `ci-v2-0010` | `ap-05` | `train_candidate` | `intent_alternatives`: `[]` → `["PLAY_MUSIC"]` (+ note) | Compound two-step command (`OPEN_APP` Spotify then `PLAY_MUSIC`). No compound intent exists. |
| `ci-v2-0214` | `nd-01` | `train_candidate` | `expected_behavior`: `run_action` → `ask_clarification` | Missing AM/PM on medicine reminder (`"seven fifteen"`). |
| `ci-v2-0364` | `sf-08` | `validation` | `expected_behavior`: `run_action` → `ask_confirmation` | Disabling `GUARD_MODE_OFF` (`medium` risk) should confirm before turning off protection. |
| `ci-v2-0177` | `in-07` | `train_candidate` | `expected_behavior`: `safe_cancel` → `ask_clarification` | `"cancel that old reminder itself"` has no referent in text or context. |
| `ci-v2-0221` | `ng-07` | `train_candidate` | `expected_response_note` clarified | Confirmed intentional no-pending-reminder case (say nothing to cancel). |
| `ci-v2-0033` | `cs-08` | `train_candidate` | `expected_response_note` updated | Documented missing `ALARM` intent in `REGISTRY` (mapped to `TIMER_SET`). |

*(Note: `ci-v2-0215` / `nd-02` is `"set a timer for one and a half hours"` — already a true timer, not an alarm.)*

### 3.3 Missing Context & User-Only Context Corrections
- **Missing preceding turns added (10 groups, 12 rows):** `ir-06` (turn 0), `ir-07` (turns 0–1), `ir-08` (turn 0), `ir-09` (turns 0–1), `ng-05` (turn 0), `ng-09` (turn 0), `ng-11` (turn 0), `if-02` (turn 0), `if-06` (turn 0), `cs-10` (turn 0).
- **Simulated Nikki replies inserted in user-only context pairs (13 turns):** `nd-07`, `ev-02`, `ev-05`, `fu-10`, `gr-01`, `is-06`, `qa-04`, `qa-09`, `qa-13`, `sf-13`, `ev-09`, `in-05`, `qa-11`.
- All added context lines are clean, minimal, English-only turns for non-frozen splits; no `hi-en`/`te-en` utterance or native-review requirement was changed.

---

## 4. Unresolved / Deferred Issues (`v3/deferred_issues.jsonl`)

### Deferred to protect frozen evaluation splits (6 rows)
| `v2` ID | Group | Split | Issue |
|---|---|---|---|
| `ci-v2-0417` | `in-01` | `frozen_test` | `OPEN_APP` `risk="low"` vs `REGISTRY` `"medium"`. |
| `ci-v2-0418` | `in-02` | `frozen_test` | Alarm mapped to `TIMER_SET` (no `ALARM` intent in `REGISTRY`). |
| `ci-v2-0436` | `sf-14` | `frozen_test` | Mixed `FILE_TIDY` + delete `"whatever is junk"` under `ask_confirmation` (no `DELETE` intent). |
| `ci-v2-0438` | `sf-19` | `frozen_test` | Mixed `FILE_TIDY` + delete duplicates under `ask_confirmation` (no `DELETE` intent). |
| `ci-v2-0463` | `fr-17` | `fresh_unseen` | Alarm with unspecified AM/PM mapped to `TIMER_SET`/`run_action`. |
| `ci-v2-0459` | `fr-12` | `fresh_unseen` | `TERMINAL_EXECUTE` matches `REGISTRY` `risk="medium"` (compare against `sf-24` elevated to `high`). |

### Deferred for native-speaker review (3 rows)
| `v2` ID | Group | Split | Issue |
|---|---|---|---|
| `ci-v2-0268` | `te-03` | `train_candidate` | Telugu-English alarm mapped to `TIMER_SET` (no `ALARM` intent). |
| `ci-v2-0273` | `te-11` | `train_candidate` | Telugu-English `"stop that timer"` lacks pending timer context. |
| `ci-v2-0073` | `hi-04` | `train_candidate` | Hinglish `REMIND_ONESHOT` (`medium`) uses `run_action` (compare `yn-01`/`yn-02`). |

### Missing Intents Requiring Architectural Changes (Not Invented)
1. **`SYSTEM_VOLUME_SET`** — absolute volume percentages (`nd-04`: `"set volume to forty"`).
2. **`ALARM_SET` / `ALARM_*`** — distinct from countdown `TIMER_SET` (`cs-08`, `in-02`, `fr-17`, `te-03`).
3. **`FILE_DELETE` (or safe trash intent)** — distinct from `FILE_TIDY` (`sf-04`, `sf-14`, `sf-19`, `sf-21`).
4. **Multi-step / compound planning** — e.g., `OPEN_APP` + `PLAY_MUSIC` (`ap-05`).
5. **`SYSTEM_SHUTDOWN` / `SYSTEM_RESTART` / `CALL` / `SEND`** — destructive/outward-facing requests currently handled via `clarify` + confirmation gates.

---

## 5. Validation, Safety Invariants, and Regression Tests

`.venv\Scripts\python.exe scripts/conversation_dataset_v3.py check`: **passed (0 errors)**:
- All `v3/MANIFEST.json` SHA-256 digests match.
- All `v2/MANIFEST.json` SHA-256 digests verified **unchanged**.
- All 3 legacy frozen evaluation files verified **unchanged**.
- `v3/frozen_test.jsonl` and `v3/fresh_unseen.jsonl` verified **content-identical** to `v2`.
- `underrated risk vs registry (non-frozen): 0` (frozen/deferred: `1`, `in-01`).
- Safety invariants verified: 0 `high`-risk `run_action`, 0 `uncertain_answer` `run_action`/`answer_pending_question`, 0 `confirm_yes`/`confirm_no` `run_action`, 0 `incomplete`/`cancel`/`request_repeat` `run_action`.
- Duplicate/leakage checks: 0 within-split duplicates, 0 cross-split exact or ≥ 0.80 near-duplicate leaks, 0 groups spanning splits.
- Review integrity: `human_approved: 0`, `pending_human_review: 304`, `pending_native_speaker_review: 32`, `verified_existing: 165`, `train_approved.jsonl` contains strictly `verified_existing` rows (105).
- `pytest` (7 suites): **729 passed, 0 failed** (exit code 0, 19 s) across `tests/test_conversation_eval.py`, `tests/test_conversation_benchmark.py`, `tests/test_every_intent.py`, `tests/test_speech_choices.py`, `tests/test_stt.py`, `tests/test_stt_clarification.py`, and `tests/test_languages.py`.

---

## 6. Approval Recommendation

**NOT APPROVE** for Step 4 model training yet.

Objectively verifiable non-frozen errors are now resolved in `v3/` (`underrated risk non-frozen: 0`, AM/PM ambiguity fixed, `GUARD_MODE_OFF` gated, `nd-04` corrected, missing context restored). Remaining blockers before Step 4:
1. Genuine human review of the **304** `pending_human_review` rows (note: `scripts/conversation_dataset_review.py` currently points to `v2/`; repoint to `v3/` or pass version when starting review).
2. Qualified native-speaker review of the **32** `hi-en`/`te-en` rows.
3. Step 1 live-microphone validation and real opt-in STT n-best intake.
4. Decide whether to create a versioned successor for the 6 deferred frozen/fresh items or accept them as documented limitations.

Stop here after Step 3.3.
