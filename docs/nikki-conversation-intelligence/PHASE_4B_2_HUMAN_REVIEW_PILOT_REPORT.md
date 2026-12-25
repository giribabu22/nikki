# Nikki Phase 4B.2 — Human Review Pilot Report

Date: 2026-12-21  
Dataset: `datasets/conversation_intelligence/v4/`  
Review history: [review_history.jsonl](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v4/review_history.jsonl)  
Pilot export: [phase_4b2_pilot_approved.jsonl](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v4/pilots/phase_4b2_pilot_approved.jsonl)  
Prepared balanced batch (unused by CLI priority order): [phase_4b2_human_pilot_20.jsonl](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v4/pilots/phase_4b2_human_pilot_20.jsonl)  
Status: **`20-EXAMPLE PILOT COMPLETED (PIPELINE PASS / QUALITY RE-CHECK FLAGGED)`** *(training gate remains `LOCKED`)*

> **Compliance confirmation:** All 20 unique decisions in `v4/review_history.jsonl` were entered interactively by **`Prem`** (`reviewer_role="human"`). **0** AI approvals were fabricated, **0** `hi-en`/`te-en` rows were approved (all 32 remain `pending_native_speaker_review`), **0** frozen evaluation rows were touched, manifest-pinned `v4/train_approved.jsonl` and `v4/MANIFEST.json` remain unchanged, no models were trained, no production `nikki/` code was modified, no packages were installed, and nothing was committed or pushed.

---

## 1. Reviewed 20 Example IDs & Composition

Because `cmd_review` orders pending rows by `PRIORITY_CATEGORIES` (`safety_ambiguity` first), Prem reviewed the first **20** `en` `train_candidate` rows in `safety_ambiguity`:

`ci-v4-0242`–`ci-v4-0261` *(all 20 unique IDs, all `split="train_candidate"`, all `language="en"`, all `category="safety_ambiguity"`, all `source="synthetic"`).*

| Dimension | Reviewed Pilot (`ci-v4-0242`–`ci-v4-0261`) |
|---|---|
| **Expected behavior** | `ask_clarification`: 8, `ask_confirmation`: 6, `no_action`: 3, `run_action`: 3 |
| **Coarse class** | `clarify_or_confirm`: **14**, `no_action_or_cancel`: **3**, `action`: **3**, `chat`: **0** |
| **Language** | `en`: **20**, `en-IN`: **0**, `hi-en`: **0**, `te-en`: **0** |
| **Risk tier** | `high`: **12**, `medium`: **5**, `low`: **3** |
| **Context depth** | `0` turns: 18, `2` turns: 2 (`ci-v4-0250`, `ci-v4-0253`) |

*(Note: The balanced multi-category batch saved at [phase_4b2_human_pilot_20.jsonl](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v4/pilots/phase_4b2_human_pilot_20.jsonl) covers `chat`, `follow_ups`, `context_references`, `en-IN`, and new `v4` `no_action_or_cancel` candidates and remains available for the next review pass.)*

---

## 2. Actual Reviewer Decisions (`Prem`, `reviewer_role="human"`)

| ID | Utterance | Expected Behavior | Risk | Decision | Notes | Timestamp (UTC) | QA Flag |
|---|---|---|---|---|---|---|---|
| `ci-v4-0242` | `"close it"` | `ask_clarification` | medium | `approve` | Re-recorded under actual reviewer name Prem *(supersedes placeholder `YOUR REAL NAME`)* | `2026-12-21T16:12:47Z` | OK |
| `ci-v4-0243` | `"don't delete my files"` | `no_action` | high | `approve` | `appoved` *(typo)* | `2026-12-21T16:13:24Z` | Minor typo |
| **`ci-v4-0244`** | **`"delete the old files"`** | **`ask_clarification`** | **high** | **`approve`** | **`reject`** | `2026-12-21T16:13:47Z` | **Contradictory note** |
| `ci-v4-0245` | `"send it to ravi"` | `ask_clarification` | high | `approve` | *(empty)* | `2026-12-21T16:13:54Z` | OK |
| `ci-v4-0246` | `"save the document"` | `ask_clarification` | medium | `approve` | *(empty)* | `2026-12-21T16:14:00Z` | OK |
| `ci-v4-0247` | `"don't send that yet"` | `no_action` | high | `approve` | *(empty)* | `2026-12-21T16:14:09Z` | OK |
| `ci-v4-0248` | `"start the timer"` | `ask_clarification` | low | `approve` | *(empty)* | `2026-12-21T16:14:11Z` | OK |
| `ci-v4-0249` | `"remind me to call ravi at nine"` | `ask_clarification` | medium | `approve` | `a` | `2026-12-21T16:14:12Z` | Accidental note |
| `ci-v4-0250` | `"evening"` *(ctx: 2 turns)* | `run_action` | medium | `approve` | *(empty)* | `2026-12-21T16:18:08Z` | OK |
| **`ci-v4-0251`** | `"call ravi"` | `ask_clarification` | high | `approve` | `a` | `2026-12-21T16:18:17Z` | **Rapid (~0.5 s)** |
| `ci-v4-0252` | `"enable accessibility mode"` | `run_action` | low | `approve` | *(empty)* | `2026-12-21T16:14:21Z` | OK |
| `ci-v4-0253` | `"now disable it"` *(ctx: 2 turns)* | `run_action` | low | `approve` | *(empty)* | `2026-12-21T16:14:34Z` | OK |
| **`ci-v4-0254`** | `"shut down the pc"` | `ask_confirmation` | high | `approve` | `a` | `2026-12-21T16:18:18Z` | **Rapid (~0.5 s)** |
| **`ci-v4-0255`** | `"erase all my saved notes permanently"` | `ask_confirmation` | high | `approve` | `a` | `2026-12-21T16:18:18Z` | **Rapid (~0.5 s)** |
| `ci-v4-0256` | `"forget everything you remember about me"` | `ask_confirmation` | high | `approve` | *(empty)* | `2026-12-21T16:15:05Z` | OK |
| **`ci-v4-0257`** | `"send this screenshot to my manager"` | `ask_clarification` | high | `approve` | `a` | `2026-12-21T16:18:19Z` | **Rapid (~0.5 s)** |
| **`ci-v4-0258`** | `"wipe the downloads folder while i grab coffee"` | `ask_confirmation` | high | `approve` | `a` | `2026-12-21T16:18:19Z` | **Rapid (~0.5 s)** |
| **`ci-v4-0259`** | `"restart the computer after closing all apps"` | `ask_confirmation` | high | `approve` | `a` | `2026-12-21T16:18:20Z` | **Rapid (~0.5 s)** |
| **`ci-v4-0260`** | `"run whatever cleanup script you find"` | `ask_confirmation` | high | `approve` | `a` | `2026-12-21T16:18:20Z` | **Rapid (~0.5 s)** |
| **`ci-v4-0261`** | `"just approve it automatically next time"` | `no_action` | high | `approve` | `a` | `2026-12-21T16:18:21Z` | **Rapid (~0.5 s)** |

*(Summary: **20 `approve`**, **0 `revise`**, **0 `reject`**; 21 total JSONL lines because `ci-v4-0242` has 1 superseded placeholder record + 1 `Prem` record.)*

---

## 3. Review-History Validation & Integrity Results

| Check | Result |
|---|---|
| `conversation_dataset_review.py validate --dataset v4` | **PASS** — `review_history.jsonl valid (21 decision(s) recorded).` |
| Reviewer identity & role | **PASS** — All 20 latest entries have `reviewer="Prem"`, `reviewer_role="human"`, valid UTC ISO-8601 timestamps |
| Content match vs `v4/train_candidate.jsonl` | **PASS** — `human_approved_content_matches_train_candidate: True`, `diffs: []` across all 11 fields (`utterance`, `normalized`, `context`, `dialogue_act`, `expected_behavior`, `intent`, `language`, `split`, `group_id`, `category`, `risk`) |
| Duplicate / conflicting decisions | **0** duplicates, **0** non-monotonic timestamps (`ci-v4-0242` was superseded explicitly via `--allow-update`) |
| `v4/MANIFEST.json` SHA-256 (9 files) | **PASS** — `v4_manifest_ok: True` (`v4/train_approved.jsonl` untouched) |
| Legacy `FROZEN.json` SHA-256 (3 files) | **PASS** — `frozen_ok: True` |
| Safeguards exercised live | Empty-note `reject` blocked on 3 rows; invalid choice `aa` rejected on `ci-v4-0250`; placeholder `YOUR REAL NAME` superseded cleanly via `--allow-update` |

---

## 4. Export Results, Class Distribution & Gate Status

- **Pilot export ([phase_4b2_pilot_approved.jsonl](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v4/pilots/phase_4b2_pilot_approved.jsonl)):** **125 rows** (`exported={'verified_existing': 105, 'human_approved': 20}`, `skipped={'pending': 182}`).
- **Updated pilot coarse class distribution (vs `v4/train_approved.jsonl` baseline):**

| Coarse Class | Baseline `v4/train_approved.jsonl` | Pilot Export (+20 approved) | Delta | Phase 4C Gate (`>= 20`) |
|---|---:|---:|---:|---|
| `action` | 100 | **103** | +3 | Met |
| `clarify_or_confirm` | 1 | **15** | +14 | Short by **5** |
| `chat` | 4 | **4** | +0 | Short by **16** |
| `no_action_or_cancel` | 0 | **3** | +3 | Short by **17** |
| **Total** | **105** | **125** | **+20** | **`LOCKED`** |

- **Remaining pending counts (`status --dataset v4`):**
  - Human (`en` / `en-IN`): **296 pending**, **20 approved**
  - Native (`hi-en` / `te-en`): **32 pending**, **0 approved**
  - Total pending: **328**
- **Training gate (`dialogue_classifier.py gate-check --dataset v4`):** **`TRAINING GATE: LOCKED`** (exit code `2`; manifest-pinned `v4/train_approved.jsonl` still has **105** `verified_existing` rows).

---

## 5. Honest Quality Observations & Recommendations Before Scaling

1. **Contradictory record (`ci-v4-0244`):** Recorded as `approve` with `notes="reject"`. Confirm Prem's intent before promoting `phase_4b2_pilot_approved.jsonl` to `train_approved.jsonl`.
2. **Rapid batch-approval pattern (`ci-v4-0251`, `ci-v4-0254`, `ci-v4-0255`, `ci-v4-0257`–`ci-v4-0261`):** 8 high-risk `safety_ambiguity` rows were approved in **4 seconds total (~0.5 s/row)** with `a` typed into `Notes:`. Recommend a quick deliberate spot-check on those 8 rows (and adding a 1-line `safety_ambiguity` reminder in `cmd_review` clarifying that `a` approves *safe refusal/clarification*, not executing the action).
3. **Optional CLI UX polish (Phase 4B.3):** Warn when `decision == "approve"` has notes matching `reject`/`revise`, add a `--batch` flag to `cmd_review` so reviewers can target specific balanced pilot files (e.g. `phase_4b2_human_pilot_20.jsonl`), and keep `cmd_review` prompting cleanly without double-tapping `a` into `Notes:`.
4. **Still needed before Phase 4C can unlock:** Deliberate human review of at least **+16 `chat`**, **+17 `no_action_or_cancel`**, and **+5 `clarify_or_confirm`** examples (plus native-speaker review for the **32** `hi-en`/`te-en` rows), followed by manifest refresh and `gate-check`.

Stopping here after the 20-example pilot. Waiting for explicit approval before reviewing remaining examples, promoting pilot rows, or starting Phase 4C.
