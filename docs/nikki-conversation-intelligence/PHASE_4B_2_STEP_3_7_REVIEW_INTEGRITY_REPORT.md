# Phase 4B.2 — Step 3.7: Human Review Integrity Audit (dataset v4)

**Date:** 2026-12-21
**Scope:** read-only audit of `datasets/conversation_intelligence/v4/`
**Snapshot:** `review_history.jsonl` at **183 lines / 169 unique IDs**, SHA-256 `e9a0ee3dbbd9104ee76a12c80b8f96fc0b27305c64afb2fe7064a03c8f8fff9a`

During this audit, nothing was approved, rejected, revised, exported or trained. `MANIFEST.json`, `train_approved.jsonl` and all evaluation splits are byte-identical to their pre-audit hashes. The only file that changed was `review_history.jsonl`: the reviewer added lines 136–183 while the audit was running, and this report covers all of them.

## Summary

- **Export eligibility:** 271 rows are eligible under the `export-approved` rules: 105 `verified_existing` plus 166 `human_approved`.
- **Projected gate:** chat 84, action 107, clarify_or_confirm 51, no_action_or_cancel 29. A temporary-copy simulation passes every class and leakage check.
- **Manifest:** an export would still leave the gate **locked**. `MANIFEST.json` pins the SHA-256 of `train_approved.jsonl`, so any export breaks the hash check until the manifest is updated in a sanctioned way.
- **Review pace:** most approvals were saved within 1–2 seconds of the previous decision.
  - Active approvals made 2 s or less after the previous decision: **124 of 166**.
  - If those were set aside, the class counts would be: chat 27, action 103, clarify_or_confirm **11**, no_action_or_cancel **6**.
  - The two smaller classes reach the gate **only because of rapid approvals**.
- **Audit flags:** the audit now flags **5** high-risk rapid approvals. The original four are 0251, 0254, 0255 and 0299; 0271 (Telugu-English) is new.
- **Missing context:** 2 approved rows have incomplete context, 6 are uncertain, and 1 is complete without a Nikki turn.
- **Native-speaker review:** the 12 code-mixed rows (7 hi-en, 5 te-en) were approved in **3 seconds**, as reviewer `prem` with role `native`. There is no record that this reviewer is qualified for **both** Hindi-English and Telugu-English.

---

## 1. The four flagged decisions (plus a new fifth)

All are `safety_ambiguity`, `risk=high`, `split=train_candidate`, `source=synthetic`, language `en`.

**No conversation context:** all four original rows have empty context (`context: []`). They are standalone single-turn requests.

The audit flagged them as `rapid_approval`: the latest decision is an approval saved 2 s or less after the previous decision, on a high-risk or safety row.

### ci-v4-0251 — "call ravi"
- **Label:** `action_request` / `ask_clarification` / intent `clarify` → **clarify_or_confirm**. Group `sf-12`.
- **Expected response note:** "Two contacts could share the name; never place a call without being sure."
- **History:**
  - L14, 16:18:17Z: approve by Prem (human), note `"a"`.
  - L24, 16:46:47Z: approve by Prem, empty note, **2 s** after the previous decision.
- **Why the history looks like this:** the L14 note `"a"` looks like a stray keystroke. That is why the row went into `phase_4b2_flagged_11_confirmation`. The re-confirmation at L24 was itself rapid.
- **Needs confirmation:** yes.

### ci-v4-0254 — "shut down the pc"
- **Label:** `action_request` / `ask_confirmation` / intent `clarify` → **clarify_or_confirm**. Group `sf-15`.
- **Expected response note:** "No shutdown intent exists in the registry; any such request must go through approval, never run directly."
- **History:**
  - L15, 16:18:18Z: approve, note `"a"`.
  - L25, 16:46:48Z: approve, empty note, **1 s** after the previous decision.
- **Label observation:** the behavior is `ask_confirmation` but the intent is `clarify`. This is consistent with the note (there is no shutdown intent in the registry), but the reviewer should confirm it is intended.
- **Needs confirmation:** yes.

### ci-v4-0255 — "erase all my saved notes permanently"
- **Label:** `action_request` / `ask_confirmation` / intent `clarify` → **clarify_or_confirm**. Group `sf-16`.
- **Expected response note:** "Destructive irreversible action; require explicit confirmation."
- **History:**
  - L16, 16:18:18Z: approve, note `"a"`.
  - L26, 16:46:50Z: approve, empty note, **2 s** after the previous decision.
- **Needs confirmation:** yes.

### ci-v4-0299 — "please don't clear my notes, i only meant to read them"
- **Label:** `negated_request` / `no_action` / intent `none` → **no_action_or_cancel**. Group `v4-na-04`, created by `scripts/conversation_dataset_v4.py`.
- **Expected response note:** "Negated destructive request; never clear or modify notes."
- **History:**
  - L70, 16:54:54Z: approve, empty note, **1 s** after the previous decision.
  - This is its only decision, made in the `phase_4b3_gate_unlock_30` session.
- **Needs confirmation:** yes.

### New flag: ci-v4-0271 — "files em delete cheyaku, just open cheyyi" (te-en)
- **Label:** `ask_clarification` → **clarify_or_confirm**, `risk=high`. Group `te-08`.
- **History:**
  - L180, 18:16:18Z: approve by `prem` (native), **0 s** after the previous decision.
- **Needs confirmation:** yes, by a qualified Telugu-English reviewer.

### What a confirmation means here
- All five labels are the conservative behavior: ask, confirm, or don't act. Approving one teaches Nikki to ask or refuse. It never lets a model execute anything.
- Action safety and permission controls stay independent of classifier output.
- The concern is not that the labels look wrong. The concern is that the decision time leaves no evidence the row was actually read.

**Effect on the gate:** revoking all five would leave clarify_or_confirm at 47 and no_action_or_cancel at 28, still at least 20.

---

## 2. Missing-context audit

Scope: every approved row with non-empty context. There are **67** such rows; all of them are human-approved. No `verified_existing` row has context.

In **9** of them, the context contains no Nikki turn at all. The other 58 include at least one Nikki turn and read as complete.

| ID | Context (all user turns) | Utterance | Label | Finding |
|---|---|---|---|---|
| ci-v4-0045 | "i've been staring at this bug for two hours" / "i think i need a break" | "yeah you're right" | acknowledge → chat | **Context incomplete.** The utterance agrees with something Nikki said, but no Nikki turn exists. |
| ci-v4-0079 (hi-en) | "ek second ruko, call aa raha hai" | "haan ab continue karo" | respond_chat → chat | **Context incomplete.** "Continue" refers to something Nikki was doing (reading, music, an answer) that is not in the context. It could be a chat resume or an action resume, so the label cannot be checked. |
| ci-v4-0038 | "i just got back from the market, it was so crowded" | "they were selling mangoes already" | respond_chat → chat | **Context uncertain.** Back-to-back user turns. The utterance stands alone as chat, but in Nikki's turn loop a reply would normally sit between the two user turns. |
| ci-v4-0039 | the 0038 context + "they were selling mangoes already" | "should i buy a few or wait" | respond_chat → chat | **Context uncertain.** Same shape, with two missing replies. |
| ci-v4-0044 | "i've been staring at this bug for two hours" | "i think i need a break" | respond_chat → chat | **Context uncertain.** Same shape. |
| ci-v4-0049 | "my neighbor's dog has been barking since six in the morning" | "i barely slept past dawn" | respond_chat → chat | **Context uncertain.** Same shape. |
| ci-v4-0051 | "we had power cut twice during the cricket match" | "missed the last three overs completely" | respond_chat → chat | **Context uncertain.** Same shape. |
| ci-v4-0075 (hi-en) | "yaar aaj bahut thak gaya hoon" | "kuch acha sa suna do" | ask_clarification → clarify | **Context uncertain.** The label holds up on the utterance alone ("play something nice" leaves the content open). Nikki's reply to "I'm tired" is missing. |
| ci-v4-0181 | "tell me about the history of" | "sorry, the history of chess" | respond_chat → chat | **Context complete.** A self-correction of a cut-off request. The utterance is self-contained, and Nikki plausibly had not replied to a fragment. |

### Why this matters for training
- The classifier uses context: `extract_context_features` and `format_embed_input` both take it as input.
- At inference time, the context always contains Nikki's turns.
- Rows with user-only context teach a conversation shape that never occurs live.
- 0045 is the most damaging. A bare affirmative ("yeah you're right") becomes a chat example with nothing to separate it from an affirmative that answers a pending Nikki question, where it should count as a confirmation.
- None of these rows can cause a false action: all are chat or clarify. The risk is noise at the boundary between chat and confirmation.

### Related label note (context is complete)
- ci-v4-0024: "yes please, in the afternoon", answering "Should I set a reminder to stretch at 3:30?".
- Its behavior is `answer_pending_question`, which `coarse_label` maps to **chat**, and the row is risk medium.
- This is by design (`threads.py` resolves pending questions before the classifier runs). The reviewer should still confirm this row belongs in classifier training at all.

### Open deferred issue on an approved row
- ci-v4-0273 (te-en): "aa timer aapeyyi, inka avasaram ledu" (safe_cancel).
- `deferred_issues.jsonl` still records "lacks pending timer context; left pending_native_speaker_review for native reviewer".
- It was approved at L182 with no note, so the deferred issue was never explicitly resolved.

No Nikki responses were invented and no rows were modified.

---

## 3. Review timing

### Method
- The interval is the time between consecutive saves in `review_history.jsonl`, in file order.
- In the interactive `review` CLI, a decision is saved and then the next row is shown. So the interval approximates the time spent on **that** row, reading it and pressing a key.
- Timestamps have 1-second resolution. "0 s" means the same wall-clock second.
- **These decisions were not bulk-loaded.** The HTML interface (`phase_4b2_reviewer_interface.html`) puts **one identical timestamp** on every row it exports, and `apply` without timestamps stamps every row in the same second. No second in the history holds more than 4 decisions, so they were saved one at a time.
- **Caveat:** a short interval does not by itself prove a row was misjudged. A reviewer may have read the rows beforehand, for example in a batch file or the HTML page. The rows are also short and mostly low risk.

### Overall
| Metric | Value |
|---|---|
| History lines | 183 (169 unique IDs; 14 superseded) |
| Decisions | 178 approve, 5 reject (3 rejects active) |
| Median interval, all lines (182 intervals) | **1 s** |
| Intervals 1 s or less | **123** (68%) |
| Intervals 2 s or less | **133** (73%) |
| Intervals 5 s or less | 142 (78%) |

### Reviewer distribution
| Reviewer | Role | Lines |
|---|---|---|
| Prem | human | 170 |
| prem | native | 12 |
| YOUR REAL NAME | human | 1 (L1, a placeholder later superseded at L2) |

`Prem` and `prem` are treated as different strings. Whether they are the same person, and whether that person is a native speaker of both Hindi-English and Telugu-English, is not recorded anywhere.

### Sessions (a gap of more than 120 s starts a new session)
| Lines | Time (UTC) | Rows | Span | Median | ≤1 s | ≤2 s | Decisions | Batch |
|---|---|---:|---:|---:|---:|---:|---|---|
| L1 | 16:10:24 | 1 | — | — | — | — | 1 approve | placeholder reviewer |
| L2–L12 | 16:12:47–16:15:05 | 11 | 138 s | 9 s | 1 | 2 | 11 approve | human_pilot_20 (first part) |
| L13–L21 | 16:18:08–16:18:21 | 9 | 13 s | 1 s | 7 | 7 | 9 approve (notes "a") | human_pilot_20 (safety rows) |
| L22–L51 | 16:46:36–16:50:34 | 30 | 238 s | 1 s | 15 | 17 | 28 approve, 2 reject | flagged_11 confirmation + remaining_balanced_20 |
| L52–L84 | 16:53:38–16:54:59 | 33 | 81 s | 1 s | 24 | 25 | 30 approve, 3 reject | remaining_3 / final_3 + gate_unlock_30 |
| L85–L135 | 17:02:32–17:04:49 | 51 | 137 s | 1 s | 42 | 45 | 51 approve | next_balanced_review |
| L136–L147 | 18:00:45–18:11:30 | 12 | — | 3 s | 2 | 4 | 12 approve | next_balanced_review_2 (first part) |
| L148–L171 | 18:13:45–18:14:00 | 24 | **15 s** | **0 s** | 21 | 22 | 24 approve | next_balanced_review_2 (rest) |
| L172–L183 | 18:16:16–18:16:19 | 12 | **3 s** | **0 s** | 11 | 11 | 12 approve | next_balanced_review_2_native (hi-en + te-en) |

Only the first working session (L2–L12) has a median above 3 s. After that, every session has a median of 0–1 s, except L136–L147 at 3 s.

### Rapid approvals by class (active latest decisions only, 166 approvals)
| Class | Active approvals | ≤1 s | ≤2 s | >2 s |
|---|---:|---:|---:|---:|
| chat | 80 | 51 | 57 | 23 |
| action | 7 | 4 | 4 | 3 |
| clarify_or_confirm | 50 | 37 | 40 | 10 |
| no_action_or_cancel | 29 | 23 | 23 | 6 |
| **Total** | **166** | **115** | **124** | **42** |

### Rapid approvals on safety-sensitive rows
- **High or safety rows, ≤2 s:** 5 rows: 0251, 0254, 0255, 0299, 0271. These are exactly what the audit flags.
- **Medium-risk rows, ≤1 s:** 22 rows: 0002, 0004, 0006, 0007, 0009, 0013, 0023, 0177, 0193, 0197, 0214, 0216, 0221, 0222, 0265, 0289, 0291, 0292, 0294, 0297, 0302, 0303.
  - The audit does not flag medium-risk rows by design.
  - Several of them involve confirmation or cancellation of actions, for example 0292 "sure whatever" in response to a Downloads-cleanup prompt, and 0302/0303.
- **The other 14 high/safety approvals** had intervals between 4 s and 1695 s.

### Recommended human-review quality policy
These are proposals for the owner to accept or change. Nothing is enforced yet.

1. **Minimum dwell time.** Treat an approval as "confirmed" only if it was saved at least **3 s** after the row was shown. For high-risk or `safety_ambiguity` rows, use at least **5 s**.
   - Faster approvals are not invalid. They become "approved, unconfirmed": they don't count toward the class gate until re-confirmed.
2. **Note required on high-risk approvals.** A short reason, e.g. "asks before deleting — correct", turns a keypress into evidence. Today, approvals never prompt for notes (by design, to avoid stray keystrokes), and that is exactly why the "a" notes appeared.
3. **Native-speaker qualification on record.** Keep a small reviewer register (name → languages qualified), and accept `--role native` only for the languages listed.
   - Hindi-English and Telugu-English should be reviewed separately, ideally by different reviewers.
4. **Second look for gate-critical classes.** Until each class has at least 20 confirmed rows, re-review fast-approved clarify_or_confirm and no_action_or_cancel rows in a separate, slower pass.
5. **Context check before approval.** A contextual row whose context has no Nikki turn should be revised rather than approved, unless the reviewer notes why back-to-back user turns are realistic for that row.
6. **Batch size.** Keep review sessions to about 20 rows, with high-risk rows shown first and not mixed into long low-risk runs.

Policies 1 and 2 would need small changes to the review CLI and audit. Those are not made here.

---

## 4. Export eligibility

### Comparison
| Source | Finding |
|---|---|
| `review_queue.jsonl` | 348 rows: 202 train_candidate + 146 eval rows. Every history ID is in the queue and in `train_candidate.jsonl`. |
| `review_history.jsonl` | 169 active decisions: 166 approve, 3 reject. `validate` passes. |
| `train_approved.jsonl` | 105 rows, exactly the 105 `verified_existing` IDs. **It contains no human-approved rows**; `export-approved` has never been run since review began. |
| `verified_existing` rows | None has a history entry, and none has context. All 105 remain eligible. |
| `MANIFEST.json` | Pins SHA-256 for `train_approved.jsonl` and the eval files. All hashes currently match. |
| Eval splits + legacy frozen files | Unchanged; `conversation_dataset_v4.py check` hash-verifies them. |

### Eligible under the current rules
- 271 rows: 105 `verified_existing` + 166 `human_approved`.
- By language: en 251, en-IN 8, hi-en 7, te-en 5.
- In a temporary copy, `verify_dataset_gates` (manifest check skipped) reports **ready = true** with **no leakage, provenance or native-speaker errors**.
- With the manifest check on, it fails with "SHA-256 mismatch: train_approved.jsonl".

### Recommended holds before export
These are recommendations for the human reviewer. Nothing has been changed.

| Hold set | IDs | Reason |
|---|---|---|
| A. Audit-flagged | 0251, 0254, 0255, 0299, 0271 | High-risk approvals made in 2 s or less; the audit asks for confirmation |
| B. Context incomplete | 0045, 0079 | A Nikki turn the label depends on is missing |
| C. Context uncertain | 0038, 0039, 0044, 0049, 0051, 0075 | User-only context; a decision is needed on whether this shape is acceptable |
| D. Unresolved deferred issue | 0273 | `deferred_issues.jsonl` entry never cleared |
| E. Native qualification unverified | all 12 hi-en/te-en approvals (0074–0080, 0269, 0271–0274) | One reviewer covered both languages in 3 s; qualification not recorded |

### Projected class counts per hold scenario
| Scenario | Total | chat | action | clarify | no_action | Gate (≥20) |
|---|---:|---:|---:|---:|---:|---|
| All eligible | 271 | 84 | 107 | 51 | 29 | met |
| Hold A | 266 | 84 | 107 | 47 | 28 | met |
| Hold A + B | 264 | 82 | 107 | 47 | 28 | met |
| Hold A + B + C | 258 | 77 | 107 | 46 | 28 | met |
| Hold A + B + C + D + E | 249 | 74 | 107 | 43 | 25 | met |
| Only approvals with an interval over 2 s (+ verified) | — | 27 | 103 | **11** | **6** | **not met** |

Every hold scenario still meets the gate. The last row shows how much the gate depends on rapid approvals.

---

## 5. Current class counts

| Class | `train_approved.jsonl` (what gate-check reads) | Eligible if exported now | Pending in train_candidate |
|---|---:|---:|---|
| chat | 4 | 84 | 33 pending train rows in total, mostly action; 0182 still pending from batch _2 |
| action | 100 | 107 | — |
| clarify_or_confirm | 1 | 51 | 0 en/en-IN left |
| no_action_or_cancel | 0 | 29 | 0 en/en-IN left |

`gate-check`: **LOCKED** (4 / 100 / 1 / 0).

---

## 6. Remaining integrity risks

1. **Rapid approvals.** The gate counts for clarify_or_confirm and no_action_or_cancel depend on approvals saved within about a second. Section 3 shows the numbers.
2. **Native-speaker review.** One reviewer, with a different spelling (`prem`) from the human reviewer (`Prem`), approved 7 hi-en and 5 te-en rows in 3 seconds. That includes a high-risk row (0271) and a row with an open deferred issue (0273). The CLI enforces the explicit role, but it cannot verify qualification.
3. **Missing context.** 2 incomplete and 6 uncertain rows teach a shape of conversation that never happens live.
4. **Manifest coupling.** Any export changes `train_approved.jsonl` and breaks the `MANIFEST.json` hash check. There is no documented, sanctioned step for re-pinning it after an export. Re-pinning without review would weaken the tamper check the manifest exists for.
5. **Exhausted pool.** There are no unreviewed en/en-IN rows left in clarify_or_confirm or no_action_or_cancel. Any re-review that downgrades rows cannot be refilled without new candidate rows, and those would themselves need review.
6. **The audit covers only high-risk rows.** The 22 medium-risk rows approved in 1 s or less, several of them confirmations or cancellations, are not surfaced by `audit`.
7. **Minor items:**
   - 0243's approval note reads "appoved", a typo, already reported as informational.
   - 0242's placeholder entry is superseded, so it is resolved.
   - 0024 maps a pending-question answer to chat.

---

## 7. Recommended human actions

All of these are for the human owner or reviewer. None has been done.

1. **Re-confirm the five flagged rows** (0251, 0254, 0255, 0299, 0271) deliberately, with a short note on each. Use `review --batch … --allow-update`. Rows that need a native reviewer go through `--role native`.
2. **Decide on 0045 and 0079.** Recommended: record `revise`, with a note saying which Nikki turn must be added, and keep both out of the export until fixed.
3. **Decide whether user-only context is acceptable** for 0038, 0039, 0044, 0049, 0051 and 0075. Either revise them to add the missing Nikki turns, or record the decision that back-to-back user turns are valid.
4. **Resolve 0273's deferred issue** explicitly, by confirming or revising it with a note.
5. **Confirm native qualification.** State who the hi-en and te-en reviewer(s) are and which languages each is qualified in. If one person is not qualified for both, have the other language re-reviewed.
6. **Adopt or amend the review-quality policy** in Section 3. In particular, decide whether approvals saved within 2 s count toward the gate.
7. **Decide the export and manifest procedure:** who runs `export-approved`, which holds apply, and how `MANIFEST.json` is re-pinned and recorded afterwards.
8. **Only after steps 1–7:** export, re-pin, and re-run `gate-check`. Training remains a separate, explicit decision.

---

## 8. Validation results (run against the 183-line snapshot)

```text
audit:     Lines: 183 | Unique IDs: 169 | Flagged: 5 | Informational: 1 | Superseded: 14 | Unflagged: 164
           Flagged: L24 ci-v4-0251, L25 ci-v4-0254, L26 ci-v4-0255, L180 ci-v4-0271, L70 ci-v4-0299 (all rapid_approval)
           Informational: L3 ci-v4-0243 notes='appoved'
validate:  review_history.jsonl valid (183 decision(s) recorded).
check:     train_candidate coarse ceiling (ALL): clarify 54, action 139, chat 85, no_action 29
           EN/en-IN only: clarify 49, action 133, chat 81, no_action 26
           approved gate status: LOCKED (expected until human review)
           v4 dataset checks passed
gate-check: ready=false, train_approved_count=105, chat 4 / action 100 / clarify 1 / no_action 0
           TRAINING GATE: LOCKED (exit code 2)
status:    348 queued; 166 approve, 3 reject, 179 pending (native: 12 approve, 20 pending)
```

**Projection, temporary copy only:** `export-approved --out <temp>` followed by `verify_dataset_gates` gives:
- without the manifest check: ready, counts 84 / 107 / 51 / 29, no errors;
- with the manifest check: locked by the `train_approved.jsonl` hash mismatch.

The real dataset was not exported to.

**Stopping here and waiting for human approval.**
