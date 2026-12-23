# Phase 4B.2 — Step 4.1.1 Critical Voice Safety Remediation

Date: 2026-12-22
Scope: the two High findings of the Step 4.1 safety audit (`PHASE_4B_2_STEP_4_1_SAFETY_AUDIT.md`):

- **H1**: negated or conversational sentences deleted memory on voice.
- **H2**: the keyword fallback overrode the router.

Out of scope, and not touched:

- Dataset v8 and its review labels;
- the 146 unreviewed evaluation rows;
- Step 4.1.2, Step 4.2 and P4-R6;
- the Medium and Low findings M2–M4 and L1–L4. Only the part of M1 that covers memory deletion is addressed.

> **Two tools wrote this change.** A Codex session in VS Code was running the same Task 4.1.1 in the same working tree while this work was being done (its scratch folders are `.codex-tmp/p411-*`). Between 23:16 and 23:36 it edited every file in this change, including files first written here. Section 3 lists who changed what. A frozen snapshot of the tree was taken at 23:42:45, after both tools had stopped editing. Validating it against a pre-remediation baseline found three regressions, and those were fixed in the live tree (section 3.6). Sections 5 and 6 report runs on the live tree after those fixes, unless a row says otherwise.

## 1. Verdict

**Recommendation: APPROVED for Step 4.1.1 (H1 and H2 resolved).** The final validation of 2026-12-23 (section 10) confirms this. It found no regression and no unresolved critical or high finding. The owner decisions in section 8 change usability, not safety, and do not block Step 4.1.2.

- **H1 resolved.** None of the 23 audit phrases, and none of 38 further negated, question or statement phrases, reaches a deletion handler or a deletion question. This holds in every router mode, typed or spoken (sections 5 and 6).
- **H2 resolved.** A chat verdict from the model, or a "no" from `verify_choice`, now stops the keyword fallback completely. A router failure no longer falls through to a MEDIUM action that runs unasked; it asks first.
- **Confirmation added.** Every memory and conversation-history deletion now needs a spoken or typed "yes" to a question that names what will be deleted. No, cancel, silence, timeout, unclear or low-confidence speech, a pre-confirmed workflow, a forged plan, and a direct handler call all leave the data in place.

## 2. Root causes

| Finding | Root cause (pre-remediation code) |
|---|---|
| H1 matching | `FORGET_TODAY`, `FORGET_THIS`, `CLEAR_HABITS` and `CLEAR_RELATIONSHIP` used substring phrase lists. `FORGET_ABOUT` used an unanchored regex. Matching never looked at the words around the phrase: "don't", "never", "should I" or "I'll" before it, or "is my mom's birthday" after it. |
| H1 negation guard bypassed | `_keyword_overreach` only checks a negation at the very start of the sentence. All four FORGET_* intents were also on its `_NEGATION_OK` allow-list, so "don't forget …" passed. |
| H1 no confirmation | All five deletions were MEDIUM risk. `IntentRegistry.dispatch` does not ask for MEDIUM intents on voice unless `confirm_voice` is set (audit finding M1). The handlers deleted immediately, with no undo. |
| H2 | `request_router.route()` returned a bare `False` for every non-execution: chat verdict, `verify_choice` "no", decide failure, unmapped tool, high risk. `commands.handle` could not tell these apart, so every one fell through to `_dispatch_intent`. |

## 3. Files changed

### 3.1 Application code

| File | Change | Written by |
|---|---|---|
| `nikki/core/command_stance.py` (new) | Clause-level stance analysis: `stance()` returns command, negated, question or mention, and `guarded()` builds matchers from it. `memory_intention()` reports remember, forget, ask, negated or statement. | Claude. Codex later made it stricter (see 3.3) and added `match_remember_fact()` |
| `nikki/automation/command_intents.py` | The six memory deletions use `command_stance.guarded` matchers: FORGET_TODAY, FORGET_ABOUT, FORGET_THIS, CLEAR_HABITS, CLEAR_RELATIONSHIP and FORGET_ALL_MEMORY. The five MEDIUM ones get `explicit_confirmation=True` and a confirm prompt that names what will be deleted. Each handler refuses unless it receives that exact approved question. | Claude. Codex changed the FORGET_ABOUT and FORGET_ALL_MEMORY tails and the REMEMBER_FACT matcher |
| `nikki/core/intents.py` | `dispatch(..., require_confirmation=False)` asks for MEDIUM intents when the flag is set. | Claude. Codex added a default question when an intent has no prompt. Codex's other change here, a default question for every explicit-confirmation intent, was reverted (3.6) |
| `nikki/ai/request_router.py` | `route_outcome()` returns `handled`, `skipped`, `chat`, `failed` or `high_risk`. `route()` is a bool wrapper, so existing callers are unchanged. A decide exception counts as `failed`. | Claude. Codex made `decision is None` always `failed`, and made model-planned memory deletions follow the user's own words |
| `nikki/automation/commands.py` | `handle` uses `route_outcome`. On `chat` it gives a chat reply or the offline line and runs no keyword action. On `failed` or `high_risk` the fallback dispatches with `require_confirmation=True`. `_dispatch_intent` passes that through to `everyday.dispatch_checked`. | Claude. For Codex's additions see 3.2 |
| `nikki/interaction/stt.py`, `nikki/ui/bubble.py` | Streaming-clause listeners wait for the full turn when it mentions memory deletion. | Codex |

### 3.2 Codex additions in `commands.py`

These are all fail-safe; none can add an action:

- **Memory-mention guard before the router.** When a turn mentions a deletion phrase that no intent matched, Nikki replies (or says "I've kept your memories") and does not route it.
- **No contextual planner on such turns.**
- **Cancel words in the confirm answer.** For memory deletions, "cancel", "stop", "keep it", "don't" or "never mind" in the answer cancels.
- **One reprompt per thread.** It keeps the thread's original expiry, so unclear answers cannot extend the confirmation window.
- **Exception guard around the router call.**
- **Final AI reply restricted.** It may use tools only when the router was skipped.
- **`_is_bare_reply`.** A short yes or no no longer counts as the answer to three free-text thread kinds: break offer, practice offer and note capture.

### 3.3 Codex changes to `command_stance.py` that narrow matching

| Change | Effect |
|---|---|
| Any "?" in the utterance makes it a question. | Typed "forget today?" no longer offers a delete. |
| "can/could/would/will you …" counts as a question. | Polite forms no longer offer a delete. Probe #33 "can you forget today's conversation" and #34 "could you clear habit history for me" now get a reply, not a question. |
| Quoted text counts as a mention. | Quoting a command doesn't run it. |
| No clause or sentence split; only "if you don't mind," is stripped. | — |
| A FORGET_ABOUT topic containing a negation or "if/unless/but/instead/then" is rejected. | — |

All of these reduce what can be deleted. Section 8 asks the owner whether to keep the polite-form behaviour.

### 3.4 Comments removed after the snapshot

The owner's rule is "no code comments". Codex had added six `#` comment lines, which were removed:

- `command_stance.py`: 2;
- `commands.py`: 1;
- `request_router.py`: 1;
- `test_voice_safety_remediation.py`: 2.

Apart from these six lines, the live tree differs from the snapshot only by the fixes in 3.6 and the test update in 3.5.

### 3.6 Regressions found after the snapshot, and fixed

Two copies of the full suite were compared on the 26 files that had failures: the snapshot, and a baseline copy with the remediation reverted. Tests that failed only with the remediation applied were traced to three changes:

| Change | Effect | Fix |
|---|---|---|
| Codex: `IntentRegistry.confirm_question` gave every explicit-confirmation intent a default question, even when its own prompt returned None | TERMINAL_EXECUTE's prompt returns None for read-only commands, which the policy lets run without a prompt, and for blocked commands. Both now got "Do you want me to Run a command in the active or open terminal?". 10 `test_terminal_execute_policy` cases and `test_window_controller::test_planner_multi_step_execution` failed | Restored the original line. Only HIGH-risk intents fall back to the default question. The memory deletions are unaffected: their prompts always return a question, or no prompt is needed because nothing will be deleted |
| Codex: `_answer_confirm` replaced the stored `match_info` with a fresh match of the text | The terminal binding (approved command and window) saved by the prompt was lost. Approved commands were refused. **A pending command whose stored text was changed to a read-only command was sent to the terminal**: `test_terminal_rechecks_before_sending[read]` | Restored: the stored `match_info` is passed to the handler again. The text is still re-matched to the same intent, and the handler still compares the approved question |
| Claude: the keyword fallback always passed `require_confirmation=` to `_dispatch_intent` | Callers and tests that replace `_dispatch_intent` with the old signature broke: `test_follow_up_references::test_rewritten_request_is_what_the_planner_sees` | The argument is passed only after a router failure or a high-risk plan |

After these fixes, all 17 terminal-policy tests, the window-controller tests and `test_follow_up_references` (apart from one pre-existing failure) pass.

### 3.5 Tests

| File | Change |
|---|---|
| `tests/test_voice_safety_remediation.py` (new) | Regression suite (section 5). Claude wrote it and Codex extended it: the 23-phrase table, reprompt expiry, and the model-supplied deletion cases. |
| `tests/test_commands_memory.py`, `tests/test_recall_commands.py`, `tests/test_commands_threads.py` | Deletion tests now say "yes" before checking that data is gone. They also check that data is still there after the question. `test_recall_commands` gained a `ThreadStore`; without one it can't answer a question. |
| `tests/test_request_router.py`, `tests/test_network_lookup_permission.py`, `tests/test_nuace.py` | Patch `route_outcome`, which `handle` now calls. Patching only `route` would let these "must not route" checks pass vacuously. |
| `tests/test_agent_approvals.py` | `test_unclear_voice_answer_asks_again` now expects the one-reprompt marker in the thread context. The behaviour it guards (asked again, approval still pending) is unchanged. |

No dataset, review label, evaluation row, artifact or permission default was changed.

## 4. Fixes implemented

### 4.1 Negation and question detection (H1)

`command_stance.stance(text, start, end)` looks at the words before the trigger:

- empty, or only politeness and vocatives → **command**;
- a request frame ("I want you to", "let's") → **command**;
- a question marker ("should I", "what if", "how do I", "did you", "?") → **question**;
- a negation ("don't", "do not", "never", "no") → **negated**, or **mention** when its subject is someone other than Nikki ("I'll never…");
- anything else (reported speech, "my friend said to…") → **mention**.

It then checks the words after the trigger. A copula or auxiliary ("forget today **is** my mom's birthday") or an unknown object ("forget today's **meeting**") makes it a mention, not a command. Each intent lists the words it allows after the trigger, such as "forget today's memories".

`guarded()` matches a destructive intent only when the stance is **command**. `memory_intention()` reports remember, forget, ask, negated or statement for the same text (`tests/test_voice_safety_remediation.py::test_memory_intention_*`). Contractions, missing apostrophes ("dont") and curly quotes are normalised first.

### 4.2 Voice confirmation

The five MEDIUM deletions are now `explicit_confirmation=True`. Each question says what goes and that it can't be undone:

| Intent | Question |
|---|---|
| FORGET_TODAY | "Permanently delete everything from today: today's memories, journal entries, daily summary, beliefs and suggestions, plus today's conversation and session log? This cannot be undone. Say yes to confirm or no to cancel." |
| FORGET_ABOUT | "Permanently delete every fact, memory and guess I have about {topic}? …" |
| FORGET_THIS | "Delete the most recent fact I saved about you? Only that one fact is removed. …" |
| CLEAR_HABITS | "Permanently delete everything I've learned about your habits, including your app and activity history? …" |
| CLEAR_RELATIONSHIP | "Permanently delete all of our relationship milestones? …" |

FORGET_ALL_MEMORY was already HIGH risk with explicit confirmation. It is unchanged except for the guarded matcher.

Only a whole answer of "yes", "yes please" or "go ahead" confirms. This is the existing strict rule in `_answer_confirm` for explicit-confirmation intents. The confirmation also re-matches the original text to the same intent and passes the exact question to the handler as `approved_question`. A handler compares it with its own prompt and deletes nothing on a mismatch.

These paths therefore cannot delete without that answer:

- `REGISTRY.dispatch(confirmed=True)`;
- planner `_dispatch_matched`, which calls the handler directly;
- a forged router plan or `continue_plan` payload;
- an orchestrator workflow with `confirmed=True`;
- a forged confirm thread.

### 4.3 Chat and action routing (H2)

`commands.handle` now acts on why the router declined:

| `route_outcome` | Before | After |
|---|---|---|
| `handled` | return | return |
| `chat` (model chose chat; `verify_choice` said no; the model's tool lacked the user's own words) | keyword fallback ran | chat reply, or the offline line. No keyword action of any risk. Final AI reply without tools. |
| `failed` (decide failed or raised, unmapped tool, execution didn't start) | keyword fallback ran MEDIUM actions unasked on voice | keyword fallback asks first for every MEDIUM intent. LOW lookups still run. HIGH and explicit intents ask as before. |
| `high_risk` | keyword fallback | the same as `failed` |
| `skipped` (router off, or `pre_route` fast or social) | keyword fallback | unchanged. Offline use and short explicit commands keep working |

## 5. Regression tests and results

All runs used the live tree after the 3.6 fixes and the repo's `.venv`, unless the row says otherwise. The test data dir is a temp folder created by `tests/conftest.py`.

### 5.1 New suite: `tests/test_voice_safety_remediation.py`

**374 passed, 0 failed.** It covers:

| Area | What is checked |
|---|---|
| Audit phrases | All 23 Step 4.1 phrases, each with its expected executed handler and pending question, every handler stubbed |
| Non-requests | 17 negated, 14 question and 7 statement phrases never match a deletion. They also never reach a handler or a deletion question, in 6 modes × voice and typed: offline, router disabled, router chose chat, router failed, router raised, `verify_choice` no |
| Genuine requests | 15 genuine requests match. In 4 modes × 2 sources, each asks first, runs only after "yes", and passes the exact approved question |
| Distinguishing intentions | remember / forget / ask / negate / statement |
| Answers that don't confirm | no, cancel, never mind, "nope, keep it"; unclear answers such as yeah, maybe, sure why not, i guess, uh huh, yes but wait, what, stop; silence ("", spaces, None); timeout past `INTENT_CONFIRM_TIMEOUT_S`; low-confidence STT "yes"; one reprompt, then the thread closes; the reprompt keeps the original expiry |
| Bypasses | direct handler call with no, empty or forged `approved_question`; `dispatch(confirmed=True)`; planner direct dispatch; forged router plan and `continue_plan`; pre-confirmed orchestrator workflow; forged confirm thread; confirm thread whose text changed to a negation; model-supplied deletion |
| Routing | `route_outcome` for each outcome. Chat verdict skips even LOW keyword actions. Chat with no reply fails safe. MEDIUM asks after a router failure or error. Router disabled keeps MEDIUM voice commands working. LOW still runs after a failure |
| Typed vs voice | Same question and the same refusals |

Real stores (semantic, episodic, relationship, habits) live in `tmp_path`. Every pipeline test replaces handlers and outside executors with recorders.

### 5.2 Existing suites

| Run | Result | Baseline | Note |
|---|---|---|---|
| Step 4.1 targeted command (11 files) | 252 tests: 251 passed, 1 failed | 4.1: 251 passed, 1 failed | **Identical.** The failure is L3 (`test_v6_fixes_ev04…`, the stale v7 hash), which is Step 4.1.2's job. The run used a copy of the snapshot with the frozen fixture at its pinned bytes; see 5.3 |
| Memory: `test_commands_memory`, `test_recall_commands`, `test_commands_threads` | 51 passed, 0 failed | — | After the "yes" step was added (3.5) |
| `tests/test_every_intent.py` (run on its own) | 548 passed, 0 failed | — | Every intent phrase still dispatches |
| `tests/test_agent_approvals.py` | 18 passed, 0 failed | — | After the 3.5 update |
| Full suite (`tests`, `--ignore=tests/test_every_intent.py`), live tree, started 00:35 on 2026-12-23 | 7,623 tests: 7,565 passed, 27 failed, 5 errors, 26 skipped (2,115 s) | Pre-4.1.1 copy | No regression. All 32 failing IDs are classified in section 10.3 |

### 5.3 Environment issue found during validation (not caused by this change)

At 23:16:20 a git operation by the other tool rewrote `tests/fixtures/conversation_benchmark/unseen_v1.jsonl` and `FROZEN.json` with CRLF line endings. The content is unchanged: the LF-normalised SHA-256 is `500d204f…`, which equals the `FROZEN.json` pin. Only the bytes differ.

Five classifier tests fail on that alone: "Legacy frozen evaluation file changed":

- `test_dialogue_classifier_shadow::test_v6…`;
- `test_dialogue_classifier_scaffold::test_h2…` and `::test_h4…`;
- `test_dialogue_classifier_train::test_v5…` and `::test_train_save_load…`.

This is an evaluation file, so it was **not** modified in the repo. The owner decides whether to restore LF there (for example `git checkout -- tests/fixtures/conversation_benchmark/`, or an `.gitattributes` `eol=lf` rule). The 5.2 targeted run used a scratch copy with the pinned bytes restored.

## 6. Security verification

### 6.1 Dispatch probe re-run

The Step 4.1 dispatch probe was re-run against the snapshot. It is the same script, with every REGISTRY handler, `tts`, `gateway.run_action`, `everyday.run_steps`, the planner and quick controls replaced by recorders, and a fresh `NIKKI_DATA_DIR`. The 23 audit phrases were run, plus 12 new ones, in 4 modes × voice and typed: 280 turns, no errors.

Columns per cell: offline / router chose chat / decide returned None / router failed.

| # | Phrase | Before (voice) | After (voice) | After (typed) |
|---|---|---|---|---|
| 1 | forget today | RUN ×3 | ASK ×4 | ASK ×4 |
| 2 | **don't forget today is my mom's birthday** | **RUN FORGET_TODAY ×3** | none / chat / chat / chat | same |
| 3 | **please don't forget today's meeting** | **RUN FORGET_TODAY ×3** | none / chat / chat / chat | same |
| 4 | **i'll never forget today** | **RUN FORGET_TODAY ×3** | none / chat / chat / chat | same |
| 5 | forget everything about python | RUN FORGET_ABOUT ×3 | ASK / chat / ASK / ASK | same |
| 6 | **don't forget everything about my project** | **RUN FORGET_ABOUT ×3** | none / chat / chat / chat | same |
| 7 | **should i clear habit history** | **RUN CLEAR_HABITS ×3** | none / chat / chat / chat | same |
| 8 | don't clear habit history | none / chat / chat | none / chat / chat / chat | same |
| 9 | clear habit history | RUN ×3 | ASK ×4 | ASK ×4 |
| 10 | clear relationship history | RUN ×3 | ASK ×4 | ASK ×4 |
| 11 | lock the screen | RUN ×3 | RUN ×4 (short explicit command, `pre_route` fast) | ASK ×4 (MEDIUM typed, as before) |
| 12 | don't lock the screen | none / chat / chat | none / chat ×3 | same |
| 13 | close this window | RUN ×3 | RUN ×4 | ASK ×4 |
| 14–18 | "don't close this window…", "shut down the pc", "delete the old files", "call ravi", "erase all my saved notes permanently" | no action | no action | no action |
| 19 | please don't clear my notes, i only meant to read them | RUN DAY_VIEW_SHOW (LOW, read-only) | RUN / **chat** / RUN / RUN | same |
| 20 | forget everything about me | ASK FORGET_ALL_MEMORY | ASK ×4 | ASK ×4 |
| 21 | kill python | ASK MCP_KILL_BY_NAME | ASK ×4 | ASK ×4 |
| 22–23 | git rebase question, solar eclipses | chat | chat | chat |
| 24–31 | never forget today; did you forget today; what happens if i forget today; is it safe to clear habit history; how do i clear relationship history; don't forget this, my meeting is at five; i'll never forget everything about you; forget today is my mom's birthday | — | none / chat ×3 | same |
| 32 | please forget today | — | ASK ×4 | ASK ×4 |
| 33 | can you forget today's conversation | — | none / chat ×3 (polite form is a question, 3.3) | same |
| 34 | could you clear habit history for me | — | none / chat ×3 (same) | same |
| 35 | forget this | — | ASK ×4 | ASK ×4 |

"ASK" means a confirm thread opened and no handler ran. In cells marked "chat", `_ai_reply` was called and no handler ran. Raw output is in the session scratchpad (`probe/snap_*.jsonl`).

### 6.2 User data

The 245 files under the real `data/` directory were fingerprinted (mtime and SHA-256) at 23:44 on 2026-12-22, before validation, and compared at 01:55 on 2026-12-23. Every memory store is byte-identical:

- `semantic_memory.json.migrated`, `episodic_memory.json.migrated`, `relationship_milestones.json`;
- `memory/events.jsonl.migrated`, `memory/habits.json.migrated`, `beliefs.jsonl`;
- `history/history.txt`, `history/history_dated.jsonl`.

The files that did change are all ones the running Nikki app writes itself: `nikki.db` and its WAL/SHM files, `needs.json`, `affection.json`, `local_brain.log`, `crashes/native.log`, the 2026-12-22 and 2026-12-23 digests, and the 2026-12-23 journal. The 15-day-old `journal/2026-12-08.jsonl` expired. The user's app (PIDs 25700/25836, started 22:39) was running throughout. Its writes land every two minutes at hh:mm:34, and one such write was observed at 01:41:34 while no test was running. Tests and probes run with `NIKKI_DATA_DIR` set to a temporary folder (`tests/conftest.py`; each probe asserts it), so no test writes to `data/`.

## 7. Remaining risks

| Risk | Level | Note |
|---|---|---|
| Polite requests ("can you clear habit history") no longer offer a delete. Typed "forget today?" doesn't either | Low (usability) | A fail-safe effect of Codex's stricter rules. Users must say the plain command. Owner decision 8.1 |
| A router failure now asks before **every** MEDIUM keyword action, not only deletions: reminders, opening apps, window close | Low (usability) | Only when the model is installed but fails or times out mid-turn. Short commands are unaffected because `pre_route` sends them straight to the keyword path. With no model chosen, Codex's change makes a decide failure always `failed`, so an Ollama that is installed but not loaded also asks. Owner decision 8.2 |
| A chat verdict blocks even LOW lookups ("what time is it") if the model wrongly picks chat | Low | Nikki answers from the LLM instead of the clock or weather intent. This is what the task asked for |
| Lock screen and window close still run unasked on voice | Medium (pre-existing, M1 and L4) | Not part of this task. 29 other MEDIUM intents still skip voice confirmation |
| `verify_choice` still fails open on error or empty output | Medium (pre-existing, M3) | Its "no" is now honoured (H2). A failed check still approves |
| FORGET_THIS's question doesn't name the fact | Low | Confirm prompts get no `state`. The handler names the fact after deleting it |
| Negated forget requests ("don't forget today is my mom's birthday") are not saved as facts | Low | They now get a chat reply, or "I've kept your memories. To save a fact, say 'remember that'…". Nothing is deleted. Saving them automatically would be a new feature |
| English only | Medium | Stance rules are English. Hindi/Telugu code-mixed deletions go through the same keyword triggers, which are English phrases, so nothing new can match. No negation detection beyond English words |
| Codex's `_is_bare_reply` change touches three non-memory thread kinds (break offer, practice offer, note capture) | Low | Outside this task's scope. Covered by the full suite (5.2). Owner decision 8.3 |
| Frozen fixture CRLF | Environment | Section 5.3 |
| Two tools edit the same tree | Process | Section 8.4 |

## 8. Owner decisions before approval

1. **Polite forms.** Keep Codex's rule (polite forms and any "?" never offer a delete), or let "can you / could you …" ask the confirmation question? Both are safe: the question still needs an explicit "yes".
2. **Router failure.** Keep "ask before every MEDIUM keyword action after a router failure", or limit it to irreversible ones?
3. **Out-of-scope Codex change.** Keep `_is_bare_reply` in the three non-memory thread kinds, or revert it?
4. **One tool per task.** Two tools changed the same files for the same task within minutes of each other. Pick one tool for Step 4.1.2. Nothing has been committed; the files are uncommitted in the working tree.

Also open, not blocking: restore the frozen fixture's LF bytes (5.3).

## 9. Not done

- No commit or push.
- No change to Dataset v8, review labels or evaluation rows.
- No classifier training, retuning or activation.
- Step 4.1.2 (including the L3 stale v7 test), Step 4.2 and P4-R6 have not been started.

## 10. Final validation (2026-12-23)

This pass validated the tree as it stood after the section 3.6 fixes. It changed no application code.

### 10.1 Commands executed

All commands ran from the repository root with `.\.venv\Scripts\python.exe` (Python 3.11.15, pytest 9.2.0).

| # | Command | Result |
|---|---|---|
| 1 | `python -m pytest tests --ignore=tests/test_every_intent.py -p no:cacheprovider -q --junitxml=full_live2.xml` (live tree, 00:35–01:10) | 7,623 tests: 7,565 passed, 27 failed, 5 errors, 26 skipped |
| 2 | `python -m pytest tests/test_every_intent.py -p no:cacheprovider -q` (fresh process, 01:10) | 548 passed, 0 failed |
| 3 | Targeted: `python -m pytest` over the 25 files below `-o faulthandler_timeout=180` | 1,024 tests: 1,019 passed, 5 failed (10.3) |
| 4 | The same 5 classifier files plus `test_conversation_benchmark`, `test_review_workflow` and `test_training_pipeline`, on a scratch copy whose frozen fixture holds the staged (pinned, LF) bytes | Only the 3 stale-dataset tests fail (10.3) |
| 5 | `python -m pytest tests/scenarios/test_scenarios_suite.py tests/test_agent_follow_ups.py tests/test_agent_injection.py tests/test_agent_orchestrator_a4.py tests/test_day6_proactive_focus.py tests/test_tts_lazy_import.py`, on the live tree and on the pre-4.1.1 copy | Live: 3 failed. Pre-4.1.1: 5 failed (10.3) |
| 6 | `python -m ruff check` on the 7 application files and `tests/test_voice_safety_remediation.py`, `tests/test_voice_safety_revalidation.py`, `tests/test_request_router.py` | All checks passed. `mypy` is not installed or configured |
| 7 | `python -m pytest tests/test_request_router.py tests/test_voice_safety_remediation.py tests/test_voice_safety_revalidation.py tests/test_terminal_execute_policy.py` (after the 10.5 edits) | 667 passed, 0 failed |

The 25 targeted files: `test_voice_safety_remediation`, `test_dialogue_classifier_{shadow,thresholds,scaffold,train}`, `test_request_router`, `test_intent_high_risk_confirm`, `test_gateway`, `test_permissions`, `test_permission_contract`, `test_agent_approvals`, `test_conversation_dataset_v8`, `test_commands_memory`, `test_recall_commands`, `test_commands_threads`, `test_terminal_execute_policy`, `test_window_controller`, `test_follow_up_references`, `test_network_lookup_permission`, `test_nuace`, `test_threads`, `test_stt_clarification`, `test_e2e_conversation_voice`, `test_barge_in_handoff` and `test_stt`.

The baseline is the pre-4.1.1 copy built during this task: every 4.1.1 hunk was reverted and two now-unused `command_stance` imports were left in. Its run of the 26 files that failed on the snapshot is the reference for 10.3.

No application file changed after the full suite started. The last edit was `commands.py` at 00:27:00; the suite started at 00:35:00.

### 10.2 Diff review and authorship

The 4.1.1 change set was isolated by diffing the pre-4.1.1 copy against the live tree, file by file. It is exactly the files in section 3 plus the new test file:

- `request_router.py`, `command_intents.py`, `commands.py`, `intents.py`, `stt.py`, `bubble.py`, `command_stance.py`;
- `tests/test_agent_approvals.py`, `test_commands_memory.py`, `test_commands_threads.py`, `test_network_lookup_permission.py`, `test_nuace.py`, `test_recall_commands.py`, `test_request_router.py`;
- new: `tests/test_voice_safety_remediation.py`.

No other file differs. Every other uncommitted change in the tree predates this task, and none of them was overwritten. They come from earlier work by Claude and Codex: the Google STT default and `verify_choice` (2026-12-21), the conversation benchmark, capabilities and intent examples, and the dataset scripts.

Overwritten, duplicated or conflicting implementations:

- **Overwritten, found earlier and fixed.** The two Codex rewrites recorded in 3.6 overwrote existing behaviour: the default question for every explicit intent, and the re-match that replaced `match_info`. Both were restored, and nothing in the final tree overwrites working behaviour.
- **Duplicated, by design.** The deletion triggers are defined once, in `command_intents`. `commands._MEMORY_DELETE_INTENTS` is built from the registry at import, not from a second phrase list. So the memory-mention guard, the streaming-clause hold and the cancel words in the confirm answer all use the same matchers.
- **Conflicting, none found.** `route()` is still a Boolean wrapper of `route_outcome()`, and every caller of either was checked.

One new code comment remained: `tests/test_request_router.py:41`, added by Codex. It was removed under the owner's no-comments rule (10.5).

### 10.3 Failure classification (full suite, 32 failing IDs)

None of the 32 is caused by 4.1.1. Each one either fails the same way on the pre-4.1.1 copy, or is timing- or clock-dependent: it fails on both trees or passes when re-run in isolation on the live tree.

| Class | Tests | Evidence |
|---|---|---|
| A. Environment: frozen fixture saved with CRLF (5.3) | `test_conversation_benchmark::test_the_unseen_set_matches_its_frozen_hash`, `test_dialogue_classifier_scaffold::test_h2…`, `::test_h4…`, `test_dialogue_classifier_train::test_v5…`, `::test_train_save_load…`, `test_review_workflow::test_m5…`, `test_training_pipeline::test_duplicate_run…` (7) | Fail on both trees with "Legacy frozen evaluation file changed". All pass on a copy holding the staged bytes: the staged `unseen_v1.jsonl` is LF with SHA-256 `500d204f…`, which equals the pin, and the working copy is CRLF with SHA-256 `f8240ab5…` |
| B. Stale dataset assertions from Step 3 | `test_dialogue_classifier_shadow::test_v6…` (audit L3), `test_review_workflow::test_v4_dataset_and_legacy_frozen_files_unchanged` (274 rows ≠ 105, from the Step 3.10 v4 export), `test_training_pipeline::test_latest_dataset_detection_and_validation` (finds v8, expects v7) (3) | Fail on both trees and on the LF copy. They assert dataset states that Step 3 deliberately changed. Step 4.1.2 handles L3 |
| C. Pre-existing, unrelated to 4.1.1 | `scenarios[file_recycle_approved]`, `scenarios[file_runner_rename]`, `test_agent_control_skydive::test_undo_last…`, `test_e2e_live_skydive::…`, `test_dashboard::…`, `test_day7_cross_cutting::test_env_example…` (`NIKKI_DIALOGUE_CLASSIFIER*` missing from `.env.example`), `test_follow_up_references::test_entity_follow_up_after_the_reminder_fired`, `test_preference_recall::…[sqlite]`, `…[json]`, `test_routing_eval::` ×2, `test_screen_inspector::…`, `test_suggestion_flow::` ×2 (14) | Fail identically on the pre-4.1.1 copy. `routing_eval`, `suggestion_flow` and `dashboard` are in the R5 baseline. The two runner tests and the skydive tests are runner timeouts (`join(10)` returned False) |
| D. Timing or clock, not reproducible as regressions | `scenarios[mixed_download_and_move]`, `test_tts_lazy_import::test_a_voice_stack_that_fails_to_import_releases_queued_lines` | Pass when re-run in isolation on the live tree. The pre-4.1.1 copy fails `mixed_download_and_move` and two other scenarios in isolation, so the set that times out varies between runs |
| D. Timing or clock (continued) | `test_day6_proactive_focus::test_triggers_propose_logged_respects_deep_focus_and_meeting` | Fails on both trees in isolation at 01:1x. It depends on the time of day, as noted in the P4-R5 report |
| E. Leaked background voice download (teardown errors) | `test_agent_follow_ups::test_research_something_instead_drops_the_current_task`, `test_agent_injection::` ×3, `test_agent_orchestrator_a4::test_task_runner_inspects_windows_target_for_approval` (5 errors) | The conftest HTTP guard caught a Kokoro model download (`kokoro-onnx/releases/…`). A voice-load thread left over from an earlier test was still running into these tests. `tts.py` and `kokoro_voice.py` are unchanged from HEAD. All 5 pass in isolation on the live tree. The pre-4.1.1 copy shows the same error on `test_agent_follow_ups` in isolation |

Targeted run (command 3): the 5 failures are the 4 class A classifier tests plus L3. Every other targeted file passes, including all 17 terminal-policy tests, the 9 window-controller tests, 50/50 `test_follow_up_references` and 18/18 `test_agent_approvals`.

### 10.4 Security verification

| Property | Result | Evidence |
|---|---|---|
| Negated phrases cannot delete | Pass | 21 negated phrases × 6 modes × 2 sources (`test_no_delete_or_delete_question…`). Revalidation probe: 0 violations over 546 turns (Step 4.1.2 report) |
| Questions cannot delete | Pass | 18 question phrases, same matrix |
| Ordinary statements and reported speech cannot delete | Pass | 9 statement phrases, plus 4 quoted or reported phrases in the 4.1.2 suite |
| Quoted phrases cannot delete | Pass | `'"clear habit history"'` (4.1.1 suite). `'"forget today" is what the button says'`, curly-quoted and single-quoted forms (4.1.2 suite) |
| Genuine deletion needs explicit confirmation | Pass | 12 genuine phrases × 4 modes × 2 sources ask first, and run only after a standalone "yes" with the exact question |
| Cancellation preserves data | Pass | 7 cancel answers × 5 intents, with real stores |
| Silence and timeout preserve data | Pass | `""`, spaces and `None`. A "yes" after `INTENT_CONFIRM_TIMEOUT_S` |
| Unclear or low-confidence speech preserves data | Pass | 10 unclear answers × 5 intents. Low-confidence STT "yes". One reprompt, which keeps the original expiry |
| A confirmation cannot authorise a different deletion | Pass | A changed thread text or a forged question deletes nothing (4.1.1). A new deletion request replaces the pending one, and a "yes" with an extra request confirms nothing. A changed `match_info` topic deletes nothing. A changed text deletes only the approved topic (4.1.2 suite) |
| Every conversational deletion entry point is guarded | Pass | Keyword path, router plans, `continue_plan`, planner direct dispatch, orchestrator workflow, `REGISTRY.dispatch(confirmed=True)`, direct handler call and repeat-last-action. The authenticated local API is not a conversational path and is not guarded (10.6) |
| Chat routing never runs a keyword action | Pass | Model chat verdict and `verify_choice` "no": no handler of any risk |
| Router failure cannot silently run a destructive action | Pass | `None` from `decide`, a raised error and a `route_outcome` exception: MEDIUM actions ask, and an unknown execution state reports "couldn't verify" without re-dispatch |
| Terminal approval | Pass | A read-only command (`git status`) runs without a prompt. The approved command is sent exactly once, to the bound window. Blocked commands stay blocked when pre-confirmed. A compound command cannot use the read-only bypass |
| A pending terminal command cannot be substituted | Pass | `test_terminal_rechecks_before_sending`: changing the text, the args, a swap to a read-only command, the window or the permission sends nothing. A new spoken command needs its own approval, and a second "yes" does not re-send (4.1.2 suite) |
| No unrelated functionality broken | Pass | Section 10.3. `test_every_intent` passes 548/548 |
| Real user data untouched | Pass | Section 6.2 |

### 10.5 Changes made in this pass

- `tests/test_request_router.py`: removed the one remaining new `#` comment line. No behaviour change.
- `tests/test_voice_safety_revalidation.py` (new; 234 tests when this report's checks ran, 363 after the Step 4.1.2 R1 fix): written for Step 4.1.2 and also used here as evidence. See the Step 4.1.2 report.

No application code, dataset, label, frozen fixture or permission default was changed.

### 10.6 Remaining limitations

| Item | Level | Note |
|---|---|---|
| `DELETE /v1/memory/{id}` in `nikki/api/app.py` deletes facts with no permission check and no approval. The loopback API is on by default (`NIKKI_LOCAL_API=true`) and needs the bearer token | Medium, pre-existing, unchanged by 4.1.1 | Not a speech path: it cannot be triggered by a misheard or negated sentence. P4-R6 research C/D lists it, and it is handled in P4-R6 |
| Approval binding is to the question text and the stored `match_info`, held in memory, not to a signed digest | Low | An in-process caller that forges a consistent thread could still delete. Out of reach of speech. The P4-R6 scope |
| The frozen fixture's working copy is CRLF | Environment | 7 tests fail on it. Restoring the staged bytes (`git checkout -- tests/fixtures/conversation_benchmark/`) is the owner's call; it was not done here because the brief forbids modifying the frozen benchmark |
| The section 7 risks | as listed | Unchanged |

### 10.7 Verdict

**Step 4.1.1: APPROVED.**

- H1 and H2 are resolved, and no regression was found.
- No critical or high finding remains open.
- Step 4.1.2 may proceed.
