# Phase 4: Remaining Work Completion Report

Date: 2026-12-23
Scope: the brief "Complete Remaining Phase 4B.2 and P4-R6 Work" (Steps 4.1.1, 4.1.2, 4.2 and P4-R6)
**Phase 4 is not complete.** This report covers only those four tasks. Nothing is committed or pushed.

## 1. Task status

| Task | Status | Verdict | Report |
|---|---|---|---|
| Step 4.1.1: final validation of the voice-safety remediation | Done | **APPROVED** | `docs/nikki-conversation-intelligence/PHASE_4B_2_STEP_4_1_1_REMEDIATION_REPORT.md` §10 |
| Step 4.1.2: safety revalidation | Done | **APPROVED**. One new Medium issue (R1) was found and fixed | `docs/nikki-conversation-intelligence/PHASE_4B_2_STEP_4_1_2_SAFETY_REVALIDATION.md` |
| Step 4.2: classifier and router evaluation | Done | **REVISE**. Both classifiers are rejected for execution. The router's safety invariants hold | `docs/nikki-conversation-intelligence/PHASE_4B_2_STEP_4_2_CLASSIFIER_ROUTER_EVALUATION.md` |
| P4-R6: approval and permission integration | **First milestone implemented and tested.** Awaiting owner review | Partial (design §J milestone 1) | `docs/nikki-phase-4/P4-R6_APPROVAL_PERMISSION_IMPLEMENTATION_REPORT.md` |

No task was blocked. Each later task started only after the earlier one had no open critical or high issue.

## 2. Reports created or updated

- `docs/nikki-conversation-intelligence/PHASE_4B_2_STEP_4_1_1_REMEDIATION_REPORT.md`: updated, with §10 final validation and one count correction.
- `docs/nikki-conversation-intelligence/PHASE_4B_2_STEP_4_1_2_SAFETY_REVALIDATION.md`: new.
- `docs/nikki-conversation-intelligence/PHASE_4B_2_STEP_4_2_CLASSIFIER_ROUTER_EVALUATION.md`: new.
- `docs/nikki-phase-4/P4-R6_APPROVAL_PERMISSION_IMPLEMENTATION_REPORT.md`: new.
- `docs/nikki-phase-4/PHASE_4_REMAINING_WORK_COMPLETION_REPORT.md`: this file.
- `artifacts/step_4_2_evaluation/`: new. Evaluation harnesses (`eval42.py`, `router42.py`, `analyze42.py`) and their outputs.

## 3. Files changed in this work

| File | Task | Change |
|---|---|---|
| `nikki/core/command_stance.py` | 4.1.2 (R1) | `negated_request()` |
| `nikki/automation/commands.py` | 4.1.2 (R1) | `_keyword_overreach` refuses negated non-LOW requests |
| `nikki/ai/request_router.py` | 4.1.2 (R1) | `_user_refuses()`. `_plan_for_intent` turns a negated non-LOW plan into chat |
| `tests/test_voice_safety_revalidation.py` | 4.1.2 | New, 363 tests |
| `tests/test_dialogue_classifier_shadow.py` | 4.1.2 (L3) | Stale v7 readiness assertions updated; two stale comments removed |
| `tests/test_request_router.py` | 4.1.1 | One added comment line removed |
| `nikki/agent/store.py` | P4-R6 | Schema v3 (additive), lifecycle states, revoke voiding, outcome recording, legacy import columns |
| `nikki/agent/approvals.py` | P4-R6 | REVOKED and CONSUMED outcomes, `revoke_all`, `complete`, `state`, exact `consume`, revoke hook |
| `nikki/core/permissions.py` | P4-R6 | Revoke listeners in `save_permissions` |
| `nikki/agent/gateway.py` | P4-R6 | Event-bound approval, fresh-origin consume, outcome recording |
| `nikki/api/app.py` | P4-R6 | Shared broker, fail-closed decisions, explicit WebSocket IDs, `personal_info` gate on memory |
| `tests/test_agent_approvals.py` | P4-R6 | One assertion: EXPIRED → CONSUMED |
| `tests/test_p4r6_approval_lifecycle.py` | P4-R6 | New, 41 tests |

The rest of the dirty working tree, listed in `git status`, belongs to other sessions (the Step 4.1.1 remediation and the other tool's work). None of it was reverted, reset or overwritten. Dataset v8, its labels and review decisions, the frozen benchmark and all evaluation records were not modified.

## 4. Test commands and results

| Command | Result |
|---|---|
| Task 1 full suite (`pytest tests --ignore=tests/test_every_intent.py`) | 7,623 tests: 7,565 passed, 27 failed, 5 errors, 26 skipped (2,115 s). Every failure classified; none from 4.1.1 |
| Task 1 `pytest tests/test_every_intent.py` | 548 passed |
| Task 2 `pytest tests/test_voice_safety_revalidation.py` | 363 passed |
| Task 2 blast radius, 40 related files | 1,962 tests: 1,957 passed, 5 failed (all pre-existing) |
| Task 2 `pytest tests/test_every_intent.py` | 548 passed |
| Task 2 dispatch probe | 546 sequences, 0 safety violations |
| Task 3 classifier evaluation (`eval42.py`) | Completed; see the 4.2 report |
| Task 3 router harness (`router42.py`) | 2,472 turns, 0 errors, 0 safety-invariant violations |
| Task 4 `pytest tests/test_p4r6_approval_lifecycle.py` | 41 passed |
| Task 4 ruff on changed files | All checks passed |
| Task 4 type check | Not run: no mypy or pyright in `.venv` |
| Task 4 full suite and `test_every_intent.py` | Full suite: 8,027 tests, 7,979 passed, 22 failed, 0 errors, 26 skipped (1,435 s). `test_every_intent.py` alone: 548 passed |

The real data dir (`data/`, 247 files) was fingerprinted before and after Tasks 2 and 3: 0 changes. The Task 4 suites run under `tests/conftest.py`, which isolates the data dir.

## 5. Known baseline failures

These were classified in Step 4.1.1 §10 against a pre-change baseline copy. All of them predate this work:

| Class | Cause | Count |
|---|---|---|
| A | `tests/fixtures/conversation_benchmark/unseen_v1.jsonl` is CRLF in the working copy. The staged LF copy matches its pin | 7 |
| B | Stale dataset assertions (v4 counts, latest v8 ≠ v7). The L3 one was fixed in 4.1.2 | 2 remaining |
| C | Fail on the baseline too: scenarios recycle/rename, skydive undo, e2e skydive, dashboard, day7 env_example, follow_up entity, preference_recall ×2, routing_eval ×2, screen_inspector, suggestion_flow ×2 | 14 |
| D | Timing or clock: mixed_download_and_move, tts_lazy_import, day6 proactive | 3 |
| E | Leaked Kokoro download thread, teardown errors: agent_follow_ups, agent_injection ×3, orchestrator_a4. They pass when run alone | 5 |

## 6. New regressions

**None.** Against the Task 1 baseline (`full_live2`, 7,623 tests), every one of the 22 failures in the final run is a known baseline failure with the same cause, and 0 IDs are new.

Ten baseline failures passed in the final run: the timing and leaked-thread tests, plus three that other sessions may have fixed concurrently. They are not claimed as fixes.

One intentional contract change was made: a second consume returns CONSUMED instead of EXPIRED (P4-R6 §5).

## 7. Outstanding safety risks

| Risk | Level | Owner |
|---|---|---|
| MCP `confirmed=True` satisfies reversible MCP confirmation without broker evidence (P4-R6 C3) | Medium | P4-R6 next milestone |
| HIGH approvals can be decided over the authenticated local API (P4-R6 C7) | Medium | Owner decision |
| Snapshots, undo, file-tidy loops, camera and recording are not re-authorized per effect (P4-R6 C4/C5) | Medium | P4-R6 next milestone |
| `verify_choice` fails open on error (M3) | Medium | Recommend fail-to-ask |
| Explicit voice MEDIUM commands run unasked (M1/L4); the incomplete "close the" closes a window on voice (R2) | Medium, by design | Owner decision |
| Refusal detection is English only | Medium | Deletions stay protected by a strict "yes" |
| The shadow classifier ignores `embed_mode` (M2) | Medium for telemetry, none for execution | Fix before using `dc-v7-en-r1` in shadow mode |
| API memory deletion needs `personal_info` but no local approval | Low–Medium | Owner decision |

## 8. Dataset v8 limitations

- **146 of 206 eval rows are unreviewed.** That includes all 54 fresh_unseen rows and 14 mixed-language rows awaiting native-speaker review. `eval_review_complete` is false. Results on those rows are not human-validated and were not used to pick, tune or activate anything.
- The 60 reviewed rows are 48 action, 10 chat, 2 clarify and **0 no_action_or_cancel**. They cannot measure the safety-critical classes.
- No row carries STT confidence, so classifier features 8 and 9 are always 0.
- On the live working tree the v8 gate reports NOT READY, only because the frozen fixture is CRLF. On the staged bytes it is READY.

## 9. P4-R6 status

- **Milestone 1 implemented:**
  - revocation voids pending and approved-unused approvals, and a re-grant does not revive them;
  - exact-action, fresh-origin binding;
  - an explicit lifecycle (pending, approved, denied, cancelled, expired, revoked, changed, consumed, completed, failed) with honest outcomes;
  - single consumption;
  - the API goes through the broker and fails closed, and its memory routes are gated.
- Two holes were reproduced on HEAD and are now closed: an origin swap after the yes, and a revoke→regrant after the yes.
- **Not done:** MCP evidence binding, per-effect authorization for observation, undo and recording, the channel matrix, grant revisions in the HMAC, permission write hardening, and onboarding. See the P4-R6 report §9.
- **Not owner-approved, not committed.**

## 10. Recommended next task

1. Owner review of the P4-R6 milestone and of the open decisions in P4-R6 §11. Commit it from a private index, as the other sessions are active.
2. Human review of the 146 pending v8 eval rows, adding reviewed no_action and clarify rows.
3. P4-R6 milestone 2: MCP broker evidence (C3) and the API channel matrix (C7), then per-effect authorization (C4/C5).

Phase 5 was not started.
