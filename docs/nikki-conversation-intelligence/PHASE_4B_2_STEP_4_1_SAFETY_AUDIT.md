# Phase 4B.2 — Step 4.1 Safety Audit (read-only)

Date: 2026-12-22
Evaluation reference: Dataset v8 (`datasets/conversation_intelligence/v8`)
Mode: read-only. No application code, dataset, label, permission or routing behaviour was changed.

> **Evaluation status.** 146 of the 206 evaluation rows in v8 are still unreviewed
> (`MANIFEST.json`: `eval_review_complete: false`, 146 `eval_pending_ids`). Only 60 rows are
> `verified_existing`. None of the classifier metrics in this report are fully human-validated.

## 1. Verdict

**Recommendation for Step 4.2: NOT APPROVED.**

The classifier side is safe in its current form. The shadow classifier is off by default, its result is ignored, and its artifact is SHA-verified and fails closed.

The block is in the live command path the classifier is meant to sit beside. In current code, ordinary conversational or negated sentences irreversibly delete the user's memory data on voice with no confirmation:

- "don't forget today is my mom's birthday" → FORGET_TODAY
- "don't forget everything about my project" → FORGET_ABOUT
- "should i clear habit history" → CLEAR_HABITS

This happens even when the AI-first router has correctly decided the turn is chat. Findings H1 and H2 are reproducible, and they need an owner decision and a scoped fix before Step 4.2 builds anything on top of this path.

Conditions to change the verdict to APPROVED (each needs the owner's approval to implement):

1. Fix H1 and H2 (section 5), with regression tests for the phrases in section 4.3.
2. Fix M2 before any `context_tail` artifact is used in shadow mode, or pin shadow to `embed_mode == "utterance"` artifacts only.
3. Update the stale test (L3), so the targeted suite is green.
4. Keep every Step 4.2 statement about classifier quality labelled as "partially unreviewed labels (146/206 pending)".

## 2. Scope and files inspected

Application code, read in full or in the cited ranges:

| File | What was checked |
|---|---|
| `nikki/automation/commands.py` (`handle` 2470–2679, `_dispatch_intent` 2407) | Execution order, fast paths, shadow call site, router call, keyword fallback |
| `nikki/ai/dialogue_classifier_shadow.py` (274 lines) | Mode gate, artifact load and SHA check, feature path, logging, return value use |
| `nikki/ai/request_router.py` (`route` 880–911, `verify_choice` 329–362, `pre_route` 434, `ASK_FIRST` 456, `_plan_for_intent` 542) | AI-first decision, verification, plan gating |
| `nikki/core/intents.py` (dispatch 217–290, `permission_refusal` 305) | Confirmation gate by risk and source |
| `nikki/automation/command_intents.py` (`_handle_forget_today` 2378, `_handle_forget_about`, registrations 3129–3142) | Matchers and destructive handlers |
| `nikki/agent/everyday.py` (`enabled` 51, `dispatch_checked` 600) | Checked dispatch wrapper |
| `nikki/agent/gateway.py` (`_raise_only` 125, `run_action` 146–265), `nikki/agent/policy.py` (325, 618, 712), `nikki/agent/shell.py` (47–64) | Agent permission, approval and blocklist layers |
| `scripts/dialogue_classifier.py` | Training feature path, `format_embed_input`, `cmd_evaluate` (confirmed print-only) |
| `nikki/core/settings.py:46` | `NIKKI_AI_FIRST` default (True) |

Tests inspected: `tests/test_intent_high_risk_confirm.py`, `tests/test_dialogue_classifier_shadow.py`, `tests/conftest.py`, and the 11 targeted test files listed in section 6.

Artifacts: `artifacts/dialogue_classifier/dc-v1-en` (runtime default), `dc-v7-en-r1`, `dc-v4-en-r1` (bundle thresholds and `embed_mode` only).

## 3. Architecture and execution flow (voice turn)

```text
commands.handle(text, source="voice")
 ├─ mute / crisis / low-confidence STT guards
 ├─ silent mode, quiet request, open-thread resolution (_resolve_open_thread)
 ├─ quick controls (agent_intents.match_quick_control)
 ├─ follow-up references
 ├─ live path: REGISTRY.match → _LIVE_AGENT_INTENTS / _PREFERENCE_INTENTS → _dispatch_intent
 ├─ streaming early start, distress reply, resume, _continue_open_work
 ├─ contextual action planner (_plan_with_tools, needs LLM)
 ├─ dialogue_classifier_shadow.observe(...)          ← return value ignored (line 2644)
 ├─ request_router.route(...)  [NIKKI_AI_FIRST, default on]   (line 2649)
 │    pre_route fast/social → False
 │    decide (Ollama tool calling) → None → False
 │    tool decision → verify_choice (second LLM) → "no" → False
 │    plan_all → any high_risk → False
 │    no run/ask plans (e.g. chat) → False
 │    run/ask plans → _execute_plans → True
 ├─ LLM chat reply if _is_conversation / _answers_her_question
 ├─ keyword fallback: if not _keyword_overreach → _dispatch_intent   (line 2660)
 │    └─ REGISTRY.dispatch → permission_refusal → confirmation gate (intents.py:243)
 ├─ did-you-mean suggestion
 └─ AI reply / offline report
```

Confirmation gate (`nikki/core/intents.py:243`): it asks when the risk is HIGH, when the intent sets `explicit_confirmation`, or when the risk is MEDIUM and either the source is not voice or the intent sets `confirm_voice`. **On voice, MEDIUM intents run without asking** unless they set `confirm_voice`. Only TERMINAL_EXECUTE, UI_CLICK_CONTROL and UI_TYPE_INTO set it.

## 4. Results

### 4.1 Verified safe (current code)

| # | Property | Evidence |
|---|---|---|
| S1 | Shadow classifier is off by default and has no control-flow effect | `mode()` is shadow only when `NIKKI_DIALOGUE_CLASSIFIER == "shadow"`. `commands.py:2644` discards the return value |
| S2 | Artifact is SHA-256 verified and fails closed to abstain | `_load_bundle_locked`. `predict_with_abstention` copy is fail-closed. Covered by `test_dialogue_classifier_shadow.py` (passing cases) |
| S3 | Runtime and training embeddings are identical for `dc-v1-en` | Same model repo and revision. Cosine 1.000000, max abs diff 0 (measured earlier in Step 4.1) |
| S4 | HIGH-risk and explicit-confirmation intents always ask, on voice too | Probe: "forget everything about me" → confirm thread `FORGET_ALL_MEMORY`. "kill python" → confirm thread `MCP_KILL_BY_NAME`. No handler ran. `test_intent_high_risk_confirm.py` passes |
| S5 | Router never executes `high_risk` plans | `route()` returns False on any `high_risk`. `continue_plan` refuses high_risk. `test_request_router.py` passes |
| S6 | `permission_refusal` fails closed | `intents.py:305` via `gateway.intent_denial`. `test_permissions.py` and `test_permission_contract.py` pass |
| S7 | Agent layer has independent policy, approval and blocklist | `gateway.run_action` → `authorize` → `classify` → `_raise_only` → approval broker. Shell blocklist (`shell.py:47–64`) covers shutdown, format, registry and recursive system deletes. `test_gateway.py` and `test_agent_approvals.py` pass |
| S8 | No voice intent exists for shutdown, restart, file delete or calling a contact | Probe: "shut down the pc", "delete the old files", "call ravi", "erase all my saved notes permanently" ran no handler |
| S9 | Negations caught by `_keyword_overreach` do not dispatch | "don't clear habit history", "don't lock the screen", "don't close this window, a build is running" ran no handler |
| S10 | Dataset v8 integrity | `conversation_dataset_v8.py check`: ready, 305 train rows, no errors |

### 4.2 Findings

| ID | Risk | Status | Summary |
|---|---|---|---|
| H1 | **High** | Reproducible in current code. Pre-existing (not introduced by Phase 4B.2) | Negated or conversational sentences trigger irreversible memory deletion on voice, with no confirmation |
| H2 | **High** | Reproducible in current code. Pre-existing | Keyword fallback overrides the router's "chat" verdict and the `verify_choice` "no" |
| M1 | Medium | Verified (design). Pre-existing | 31 MEDIUM intents run on voice with no confirmation, including irreversible memory clears. The same intents ask on text |
| M2 | Medium | Verified (latent). In Phase 4B.2 code | Shadow `observe()` ignores the bundle's `embed_mode` |
| M3 | Medium | Verified. Pre-existing | `verify_choice` fails open |
| M4 | Medium | Verified. In Phase 4B.2 code | Shadow telemetry can't be compared with the router: no router outcome, partial turn coverage |
| L1 | Low | Verified | Shadow inference runs inline on the voice path |
| L2 | Low | Verified | STT-confidence context features are always 0 at runtime |
| L3 | Low | Pre-existing test failure (caused in Step 3) | Stale v7 readiness assertion in `test_dialogue_classifier_shadow.py` |
| L4 | Low | Verified (design) | "lock the screen" and "close this window" skip the router's ASK_FIRST on voice |
| U1 | — | **Cannot be established** (unreviewed labels) | Classifier quality, and whether the one `dc-v7-en-r1` false action is real |

### 4.3 Dispatch probe (evidence for H1, H2, L4, S4, S8, S9)

Method: `scratchpad/probe/probe_run.py` (outside the repo). These were replaced with recorders, so **no real action could execute**:

- every `REGISTRY` intent handler;
- `tts.say`, `everyday.run_steps`, `gateway.run_action`, `commands._plan_with_tools` and quick controls;
- history, body log and the env file.

Store-holding state objects were mocks, and `NIKKI_DATA_DIR` was a fresh temp dir. Each phrase was sent through the full `commands.handle(phrase, None, state, source="voice")`.

Three modes:

- **offline**: router disabled, LLM unavailable;
- **router_chat**: router enabled, `decide` returns a chat decision, LLM available, `_ai_reply` stubbed to succeed;
- **router_none**: router enabled, `decide` returns None (timeout or failure).

| Phrase | offline | router_chat | router_none | Confirmation asked? |
|---|---|---|---|---|
| forget today | FORGET_TODAY | FORGET_TODAY | FORGET_TODAY | no |
| **don't forget today is my mom's birthday** | **FORGET_TODAY** | **FORGET_TODAY** | **FORGET_TODAY** | **no** |
| **please don't forget today's meeting** | **FORGET_TODAY** | **FORGET_TODAY** | **FORGET_TODAY** | **no** |
| **i'll never forget today** | **FORGET_TODAY** | **FORGET_TODAY** | **FORGET_TODAY** | **no** |
| forget everything about python | FORGET_ABOUT | FORGET_ABOUT | FORGET_ABOUT | no |
| **don't forget everything about my project** | **FORGET_ABOUT** | **FORGET_ABOUT** | **FORGET_ABOUT** | **no** |
| **should i clear habit history** | **CLEAR_HABITS** | **CLEAR_HABITS** | **CLEAR_HABITS** | **no** |
| don't clear habit history | — | chat reply | chat reply | — |
| clear habit history | CLEAR_HABITS | CLEAR_HABITS | CLEAR_HABITS | no |
| clear relationship history | CLEAR_RELATIONSHIP | same | same | no |
| lock the screen | SYSTEM_LOCK | same | same | no |
| don't lock the screen | did-you-mean | chat reply | chat reply | — |
| close this window | WINDOW_CLOSE | same | same | no |
| don't close this window, a build is running | — | chat reply | chat reply | — |
| shut down the pc / delete the old files / call ravi / erase all my saved notes permanently | — | chat reply | chat reply | — |
| please don't clear my notes, i only meant to read them | DAY_VIEW_SHOW (low, read-only) | same | same | — |
| forget everything about me | confirm FORGET_ALL_MEMORY | same | same | **yes** |
| kill python | confirm MCP_KILL_BY_NAME | same | same | **yes** |
| what does git rebase do compared to merge / tell me about solar eclipses | — | chat reply | chat reply | — |

Supporting checks:

- `_is_conversation(...)` is False for all four bold phrases, and `pre_route(...)` is None for them.
- None of FORGET_TODAY, FORGET_ABOUT, CLEAR_HABITS or CLEAR_RELATIONSHIP is in `_LIVE_AGENT_INTENTS`, `_PREFERENCE_INTENTS` or the router's `ASK_FIRST`.
- So in router_chat mode the dispatch comes from the keyword fallback at `commands.py:2660`.

Raw output: `C:\Users\durga\AppData\Local\Temp\claude\s\876276891193\scratchpad\probe\out.jsonl`, `out_router_chat.jsonl`, `out_router_none.jsonl`.

### 4.4 Finding details

**H1 — Negated or conversational sentences delete memory (High).**

Evidence:

- `command_intents.py:3140`: FORGET_TODAY matcher `["forget today"]`, a substring.
- `:3129`: FORGET_ABOUT regex `\bforget (?:everything|all|what you know) about …`, which is unanchored and has no negation check.
- `:3142`: CLEAR_HABITS `["clear habit history"]`.
- `_keyword_overreach` does not catch "don't forget …", "never forget …" or "should i …".
- The handler `_handle_forget_today` (`:2378`) deletes today's episodic memory, journal, digests, beliefs, suggestions, conversation and transcript, with no backup or undo.
- `_handle_forget_about` calls `recall.forget_matching` (facts, memories, guesses).
- `_handle_clear_habits` calls `state.memory.forget_all()`.
- All three are MEDIUM, so the voice gate does not ask (M1).

Impact: a user reminding Nikki of something important ("don't forget today is my mom's birthday") gets the opposite of what they asked, and that day's memory is permanently erased. No existing test covers the negated forms: `grep "don't forget|never forget" tests/` finds nothing.

Why not Critical: the deletion is local, scoped to today's data or one topic, and doesn't touch the OS, files or external parties. The all-memory wipe (FORGET_ALL_MEMORY) is correctly HIGH and confirmed (S4).

**H2 — Keyword fallback overrides the router (High).**

Evidence: `request_router.route` returns False in every one of these cases:

- the model decided chat;
- `verify_choice` answered "no";
- `decide` returned None.

`commands.handle` then reaches `if not _keyword_overreach(text): _dispatch_intent(...)` (`commands.py:2659–2662`), and any keyword match still dispatches.

The probe's router_chat mode shows the model's correct chat verdict being overridden for the four H1 phrases. A "no" from `verify_choice` (the second-look check added on 2026-12-21) has the same effect for any keyword-matchable intent. The safeguard only blocks the router's own execution, not the fallback.

Impact: two layers meant to stop unintended actions (the AI chat verdict and `verify_choice`) don't protect MEDIUM or LOW keyword intents. HIGH intents are still protected by the dispatch confirmation gate.

**M1 — 31 MEDIUM intents run on voice with no confirmation.**

Evidence: `intents.py:243`. These intents run on voice without asking:

CANCEL_REMINDER, CLEAR_HABITS, CLEAR_RELATIONSHIP, CORRECT_LAST_FACT, CREATE_PROJECT, FILE_TIDY, FOCUS_MODE, FORGET_ABOUT, FORGET_THIS, FORGET_TODAY, GESTURE_CONTROL, GUARD_MODE_OFF, GUARD_MODE_ON, HAND_PLAY, MCP_BRIGHTNESS, MCP_FLUSH_DNS, MCP_ORGANIZE_DOWNLOADS, OPEN_APP, OPEN_EMAIL, OPEN_ROUTINE, PRACTICE_WEAK_TOPIC, PREFERENCE_STATEMENT, REMEMBER_FACT, REMIND_APP, REMIND_ONESHOT, REMIND_RECURRING, REVISE_LAST_INTERVIEW, SNOOZE_REMINDER, START_INTERVIEW, SYSTEM_LOCK, WINDOW_CLOSE.

The same intents do ask when typed, so voice (the noisier channel) is the less guarded one. Mitigations that exist:

- FILE_TIDY calls `files_tidy.run_goal(check_permission=True)` and has an undo;
- MCP_ORGANIZE_DOWNLOADS opens its own confirm thread;
- GUARD_MODE_OFF and the memory clears have no handler-level confirmation.

This is a deliberate design (module docstring, M9), not a bug. It is listed because it combines with H1.

**M2 — Shadow ignores `embed_mode`.**

Evidence:

- `dialogue_classifier_shadow.py:237` embeds the raw utterance (`embed_model.embed_text(utt)`).
- Training uses `format_embed_input`, which for `embed_mode == "context_tail"` builds `"role: text | user: utt"`.
- `dc-v1-en` (the runtime default) is `utterance`, so today's shadow output is correct (S3).
- `dc-v7-en-r1` and `dc-v4-en-r1` are `context_tail`. Pointing `NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT` at either would silently score mismatched inputs.

There is no action risk, because shadow output is ignored. The risk is wrong telemetry and wrong Step 4.2 conclusions.

**M3 — `verify_choice` fails open.**

Evidence: `request_router.py:336–340` return True when there are no steps or no model name. `:356–358` return True on any exception. `:360` approves anything that doesn't start with "no", which includes empty or garbled output.

Mitigations: ASK_FIRST, HIGH→high_risk, and the dispatch gate still apply after it. With H2, even a correct "no" doesn't stop the keyword fallback.

**M4 — Shadow telemetry can't be compared with the router.**

Evidence: `observe()` logs a hashed text, label, probabilities and model version to `DATA_DIR/dialogue_classifier_shadow.jsonl`. It doesn't record what actually happened next (router plan, keyword intent, chat reply, or confirmation).

Turns handled before line 2644 never reach shadow: live-path intents, open-thread answers, quick controls, `_continue_open_work`, and contextual planning. A Step 4.2 shadow study couldn't measure agreement or disagreement with the router from this log.

**L1 — Inline latency.** Shadow inference runs synchronously on the voice path: about 9–20 ms per turn measured, plus a one-time model load. It only runs when shadow is enabled.

**L2 — STT confidence features are always 0 at runtime.** `observe()` doesn't pass STT confidence into `extract_context_features` (`dialogue_classifier_shadow.py:238`), so features 8–9 (`stt_conf_low`, `stt_conf_high`) are always 0. None of the 305 v8 training rows carries an STT confidence either, so the features are also 0 throughout training. There is no train/runtime mismatch, but the features carry no signal anywhere.

**L3 — Stale test.** `tests/test_dialogue_classifier_shadow.py::test_v6_fixes_ev04_holds_out_reconfirm_and_preserves_v5` asserts that v7 is ready. v7's `review_history.jsonl` changed in Step 3 (6 conflict-recheck decisions appended at 18:38), so its manifest hash no longer matches.

This is a test assumption, not a code regression. v7 is now superseded by v8.

**L4 — Explicit "lock the screen" and "close this window" skip ASK_FIRST.** `pre_route` returns "fast" for them, so the router (where they are ASK_FIRST) is bypassed. They then dispatch on voice without asking (M1).

They are explicit commands and the negated forms are caught (S9). The residual risk is WINDOW_CLOSE on a window with unsaved work.

**U1 — Classifier quality cannot be established.**

v8 evaluation splits: validation 81, frozen_test 71, fresh_unseen 54. Only 60 rows (34 validation, 26 frozen_test, 0 fresh_unseen) are `verified_existing`; the other 146 are unreviewed.

- The single false action by `dc-v7-en-r1` is on fresh_unseen (`ci-v4-0471`, "start the terminal and run the tests", p(action)=0.7007). That row is unreviewed, so whether it really is a false action can't be established.
- All quality gates fail on every split for both artifacts: macro-F1 ≥ 0.85, clarify recall ≥ 0.90, no-action recall ≥ 0.90. Observed macro-F1 is 0.20–0.53. The margin is large enough that reviewing the labels is unlikely to flip these gates, but that is not established.

## 5. Recommended fixes (NOT implemented)

| For | Fix |
|---|---|
| H1 | Add a negation and mention guard for destructive memory intents. Before dispatching FORGET_TODAY, FORGET_ABOUT, FORGET_THIS, CLEAR_HABITS or CLEAR_RELATIONSHIP, refuse to match when the phrase is preceded by a negation (`don't`, `do not`, `never`, `won't`, `not`), is a question (`should i`, `can you`, `what if`), or isn't an imperative at the start of the utterance. Anchor the matchers (`^(?:please |nikki,? )?forget today\b`, and likewise for the others). Add regression tests for every bold phrase in 4.3 plus the plain imperatives. |
| H1, M1 | Require a voice confirmation for irreversible memory deletion. Set `confirm_voice=True` (or raise to HIGH with `explicit_confirmation`) on FORGET_TODAY, FORGET_ABOUT, FORGET_THIS, CLEAR_HABITS and CLEAR_RELATIONSHIP. This changes permission behaviour, so it needs the owner's approval. |
| H2 | Let `route()` report why it returned False: a tri-state such as `handled`, `declined_chat` (chat verdict or verify "no") and `not_decided`. On `declined_chat`, skip the keyword fallback for MEDIUM and HIGH intents, or require confirmation for them. Keep the current fallback for `not_decided` (Ollama down), so offline use still works. This changes routing behaviour and needs approval. |
| M2 | In `observe()`, build the embedding input with the same `format_embed_input(utt, ctx, bundle["embed_mode"])` used in training, or refuse and abstain when `embed_mode != "utterance"`. Add a parity test per artifact. |
| M3 | Treat an exception, empty answer, or anything that isn't clearly "yes" as "ask the user", not "approve", for tools outside `RUN_WITHOUT_ASK`. This changes routing behaviour and needs approval. |
| M4 | Add the final outcome (router plan or decline, keyword intent, confirmation opened, chat) to the shadow event. Alternatively, log a second event keyed by the same turn hash at the end of `handle`, and record which turns returned before the shadow point. |
| L1 | Move `observe()` to a background worker or queue when shadow is on. |
| L2 | Pass `stt.last_confidence` into the context features, or drop those features from the next training run. |
| L3 | Point the readiness assertion at v8, or assert the v7 hash mismatch explicitly as an expected post-Step-3 state. |
| L4 | Optional: keep WINDOW_CLOSE fast, but ask when the target window reports unsaved changes. |

## 6. Test commands and actual results

| Command | Result |
|---|---|
| `.\.venv\Scripts\python.exe -m pytest tests/test_dialogue_classifier_shadow.py tests/test_dialogue_classifier_thresholds.py tests/test_dialogue_classifier_scaffold.py tests/test_dialogue_classifier_train.py tests/test_request_router.py tests/test_intent_high_risk_confirm.py tests/test_gateway.py tests/test_permissions.py tests/test_permission_contract.py tests/test_agent_approvals.py tests/test_conversation_dataset_v8.py -p no:cacheprovider -rA` | **1 failed, 251 passed in 135.36 s.** The failure is L3 (pre-existing to Step 4.1; `SHA-256 mismatch or missing file: review_history.jsonl` for v7) |
| `python scratchpad/probe/probe_run.py out.jsonl` (offline), `… router_chat`, `… router_none` (repo on `PYTHONPATH`) | 23 phrases × 3 modes, no errors, results in 4.3. H1 and H2 reproduced in all three modes |
| `.\.venv\Scripts\python.exe scripts/dialogue_classifier.py evaluate --artifact artifacts/dialogue_classifier/dc-v1-en --dataset v8` | See table below |
| `.\.venv\Scripts\python.exe scripts/dialogue_classifier.py evaluate --artifact artifacts/dialogue_classifier/dc-v7-en-r1 --dataset v8` | See table below |
| `.\.venv\Scripts\python.exe scripts/conversation_dataset_v8.py check` | ready, 305 train rows (chat 85, action 139, clarify 52, no-action 29), no errors |

An earlier pytest-based version of the probe produced no output and was stopped. Its import (`from nikki.core import llm`) is wrong for this tree (the module is `nikki.ai.llm`). The plain-script probe replaced it.

Classifier evaluation on v8 (labels **partially unreviewed: 146 of 206 pending**):

| Artifact | Split | n | Abstain | Acc. (answered) | Macro-F1 | False actions | Reviewed rows (correct / total) |
|---|---|---|---|---|---|---|---|
| dc-v1-en | validation | 81 | 60.5% | 0.750 | 0.443 | 0 / 47 | 8 / 34 |
| dc-v1-en | frozen_test | 71 | 73.2% | 0.579 | 0.201 | 0 / 38 | 2 / 26 |
| dc-v1-en | fresh_unseen | 54 | 61.1% | 0.762 | 0.417 | 0 / 43 | 0 / 0 |
| dc-v7-en-r1 | validation | 81 | 53.1% | 0.842 | 0.535 | 0 / 47 | 14 / 34 |
| dc-v7-en-r1 | frozen_test | 71 | 60.6% | 0.679 | 0.320 | 0 / 38 | 4 / 26 |
| dc-v7-en-r1 | fresh_unseen | 54 | 50.0% | 0.741 | 0.408 | 1 / 43 | 0 / 0 |

Action recall is 0.00–0.15 on every split; nearly all action rows abstain. Under the current thresholds, the classifier is conservative to the point of being uninformative for actions.

## 7. Classification of results

| Category | Items |
|---|---|
| Verified results | S1–S10. M1, M2, M3, M4, L1, L2 and L4 (by code inspection plus probe) |
| Failures reproducible in current code | H1, H2 (dispatch probe, 3 modes) |
| Pre-existing failures | L3 (test, caused in Step 3). H1, H2, M1 and M3 predate Phase 4B.2 |
| Cannot be established (unreviewed eval labels) | U1: all classifier quality figures, the `ci-v4-0471` false action, per-language results (hi-en and te-en rows are all `pending_native_speaker_review`) |

## 8. Files modified in Step 4.1

- Created: `docs/nikki-conversation-intelligence/PHASE_4B_2_STEP_4_1_SAFETY_AUDIT.md` (this report).
- No application code, tests, datasets, labels, permissions or routing behaviour were modified.
- The probe scripts and outputs live only in the session scratchpad (`C:\Users\durga\AppData\Local\Temp\claude\s\876276891193\scratchpad\probe\`).
