# P4-R6 · Approval & Permission Integration: Implementation Report

Date: 2026-12-23
Design: [P4-R6_APPROVAL_PERMISSION_INTEGRATION.md](P4-R6_APPROVAL_PERMISSION_INTEGRATION.md)
Preconditions: Step 4.1.1 APPROVED, Step 4.1.2 APPROVED, Step 4.2 written with no critical or high safety issue
Status: **first milestone implemented and tested. Not owner-approved. P4-R6 as a whole is not complete.** Nothing is committed.

## 1. Summary

This pass delivers the design's first milestone (§J). It works inside the existing gateway, approval broker, SQLite approval store and permission store, with no parallel approval system:

1. **Revocation voids approvals.** Turning off any permission voids every open approval, pending or approved-but-unused. A later re-grant does not bring an approval back, because the void is durable in the store.
2. **The approval is bound to the exact action, and to the target as seen fresh after the yes.** The final consume compares the fresh origin, not the one recorded before the question. The approval row now carries the gateway's real event ID as its action ID, and the tier.
3. **The lifecycle is explicit.** States are pending, approved, denied, cancelled, expired, revoked, changed, consumed, completed and failed. A consumed approval records whether its one dispatch completed or failed.
4. **The local API is no longer a side door.**
   - Approval decisions go through the shared broker, so waiting owners wake and other presenters close.
   - With no broker, the API refuses (503) instead of writing to the store.
   - Stale and missing approvals are reported as 409 and 404.
   - WebSocket decisions need an explicit `approval_id`; the API no longer falls back to "whatever the runner is waiting on".
   - Memory search and deletion need the `personal_info` permission (403 otherwise).

Before this change, two of these were real holes, reproduced on unchanged HEAD code (section 7):

- An approved click still ran after the page origin changed to another site between the yes and the dispatch.
- An approved click still ran after the permission was revoked and re-granted between the yes and the dispatch.

Both are now blocked.

## 2. Required behaviour and where it is enforced

| Requirement (brief) | Implementation | Test (`tests/test_p4r6_approval_lifecycle.py` unless noted) |
|---|---|---|
| Centralized authorization that fails closed | Unchanged R5 `gateway.authorize`, before inspection or prompting and again after yes. Unknown or invalid permission refuses. A permission check that raises refuses | `test_a_permission_denial_is_never_overridden_by_an_approval`; existing `test_gateway.py`, `test_permission_contract.py` |
| Approval bound to the exact action and parameters, never transferable | Broker HMAC over adapter, tool, args, origin and element fingerprint, now checked with the **fresh** origin. The approval ID is generated per request and never accepted from the caller; `ActionRequest.approval_id` is ignored | `test_an_approval_does_not_transfer_to_a_different_action`, `…_to_another_origin`, `test_a_request_carrying_another_approval_id_is_asked_again` |
| Stale, expired, cancelled, denied or consumed approvals cannot be reused | Conditional SQL: `decide_approval` only on pending and unexpired rows; `consume_approval` only on approved, unconsumed, unexpired rows with a matching hash. `consume` now reports CONSUMED, REVOKED, REJECTED or EXPIRED exactly | `test_denied_and_cancelled_actions_never_run`, `test_an_expired_approval_never_runs_and_cannot_be_approved_late`, `test_a_consumed_approval_cannot_be_reused_or_decided_again` |
| No duplicate execution | Single consumption, plus the existing duplicate-reservation guard in `results.execute` | `test_an_approved_action_runs_exactly_once_and_completes`; existing `test_gateway.py::test_a_guarded_action_is_not_run_twice` |
| Materially changed action needs renewed approval | Fresh re-inspection after yes; a name, origin or URL change gives CHANGED and voids the row | `test_a_materially_changed_target_needs_a_new_approval` (3 cases) |
| Revocation invalidates approvals | `permissions.save_permissions` notifies revoke listeners. The broker voids all open rows (`revoked`), wakes waiters and closes presenters | `test_revoking_a_permission_voids_a_pending_approval`, `test_revoke_then_regrant_after_yes_does_not_revive_the_approval`, `test_revoking_after_yes_but_before_dispatch_blocks_the_dispatch`, `test_a_grant_alone_never_voids_or_approves_anything` |
| Router failure cannot bypass approval | Unchanged 4.1.1 path: after FAILED or HIGH_RISK the keyword fallback dispatches with `require_confirmation` | `test_a_high_risk_request_asks_on_voice_and_typed_and_runs_once` (offline, router_none, router_error × voice, typed); Step 4.1.2 suite |
| Permission denial cannot be overridden by approval | Deny-first order. A pre-existing approved row for the same action does not help; the new request is refused before any prompt | `test_a_permission_denial_is_never_overridden_by_an_approval`, `test_a_denied_request_is_never_asked_or_run_after_a_yes`, `test_revoking_while_a_question_waits_blocks_the_yes` |
| Voice and typed behave consistently | Section 6 | `test_a_high_risk_request_asks_on_voice_and_typed_and_runs_once`, `test_a_denied_request_is_never_asked_or_run_after_a_yes`, `test_revoking_while_a_question_waits_blocks_the_yes` |
| Honest results | A consumed approval records `completed` only when the adapter reported `ok`; otherwise `failed`, including interrupts and exceptions. The event keeps its own verdict | `test_a_failed_dispatch_is_recorded_as_failed_not_completed` |
| `network_lookup` off by default | Unchanged | `test_network_lookup_stays_off_by_default`; Step 4.2 §7.2 |

## 3. Lifecycle states

`store.approval_state(row, now)` and `ApprovalBroker.state(id)`:

| State | Stored as | Can it still lead to execution? |
|---|---|---|
| Pending | `decision = 'pending'`, unexpired | Only after a valid decision and consume |
| Approved | `decision = 'approved'`, unconsumed, unexpired | Only by one consume with a matching fresh hash |
| Denied | `rejected` | No. The same task is never asked again for the same action hash |
| Cancelled | `cancelled` or `void` (stop, pause, restart recovery) | No |
| Expired | `expired`, or pending/approved past `expires_at` | No |
| Revoked | `revoked` (a permission was turned off while open) | No, even after re-grant |
| Changed | `changed` (target differed at consume) | No |
| Consumed | approved and `consumed_at` set, no outcome yet | The one dispatch is in flight |
| Completed | consumed, `outcome = 'completed'` | Done |
| Failed | consumed, `outcome = 'failed'` | Done. No automatic retry under the same approval |

## 4. Files changed

| File | Change |
|---|---|
| `nikki/agent/store.py` | Schema v3, an additive migration through the existing component mechanism: `action_approvals.tier`, `outcome`, `outcome_at`, index `ix_approvals_open`. New: `approval_state()`, `APPROVAL_STATES`, `revoke_open_approvals()` (audited), `finish_approval()`, `AgentStore.approval_state()`. `create_approval()` takes an optional `tier`. The legacy `agent.db` import pins the v1 approval columns, so it keeps working after v3 |
| `nikki/agent/approvals.py` | `Outcome.REVOKED` and `Outcome.CONSUMED`; `ApprovalRequest.tier`; `request(..., tier=)`. New: `revoke_all()`, `complete()`, `state()`. `consume()` reports an already-consumed or otherwise unusable approval exactly. A module-level revoke hook voids open approvals through the shared broker, or the shared store if no broker exists yet |
| `nikki/core/permissions.py` | `add_revoke_listener()`. `save_permissions()` computes which switches went from on to off and notifies listeners even if the write raises. Read paths and defaults are unchanged |
| `nikki/agent/gateway.py` | The approval carries `action_id = event_id` and the tier. Consume uses the fresh element's origin or URL. A failed consume reports `changed`, `revoked`, `consumed` or `expired`. The terminal outcome is recorded on the approval: completed, failed, or failed on pause, interrupt or exception |
| `nikki/api/app.py` | The default broker is the shared one when the default store is used. With no broker, decisions return 503 over HTTP and `ok: false` over WebSocket; there is no store fallback. HTTP returns 409 for stale and 404 for unknown. WebSocket approve and deny need `approval_id`. `GET /v1/memory/search` and `DELETE /v1/memory/{id}` need `personal_info` (403) |
| `tests/test_agent_approvals.py` | One assertion: a second consume now returns `Outcome.CONSUMED` instead of `Outcome.EXPIRED`. Intentional contract change (section 5) |
| `tests/test_p4r6_approval_lifecycle.py` | New, 41 tests |

There are no code comments or docstrings in the new code. No permission default, frozen data, dataset or label was changed.

## 5. Contract changes

| Change | Before | After | Who is affected |
|---|---|---|---|
| Second consume of one approval | `Outcome.EXPIRED` | `Outcome.CONSUMED` | `tests/test_agent_approvals.py::test_double_consume_fails`, updated. Still fails closed |
| Gateway `Step.CHANGED` code when consume fails | `changed` or `expired` | `changed`, `revoked`, `consumed` or `expired` | No production caller branches on the code |
| HTTP `POST /v1/approvals/{id}`, not decided | 404 | 409 (stale), 404 (unknown), 503 (no broker) | No test expected 404 here |
| WebSocket approve or deny without an ID | Used the runner's current pending approval | Refused: "approval_id is required" | No existing client in the repo omits the ID |
| API memory routes | No permission check | `personal_info` required | Default is on, so nothing changes unless the user turns it off |
| API decisions in production (`start_local_api` passes no broker) | Written straight to SQLite; the runner only noticed by polling, and dialog or voice prompts stayed open | Through the shared broker | Listeners and presenters now see API decisions |
| Agent schema version | 2 | 3 | Additive. An older build opening a v3 database skips migration and still reads and writes |

## 6. Voice and typed consistency

For every approval-bound action the two channels follow one rule:

- **Broker approvals** (agent actions that need approval): one approval ID per request, decided by voice, dialog or API. Revocation, expiry, changed target and single consumption apply the same way to each channel.
- **Intent confirmations** (HIGH and explicit-confirmation intents): both channels ask, accept only a standalone "yes" (strict for explicit intents), re-check permissions after the yes and run once. This holds in offline, `router_none` and `router_error` modes (tests in section 2).
- **Permission-denied intents**: refused on both channels, never asked, and a following "yes" runs nothing.

**Not changed: the M1/L4 voice policy for ordinary MEDIUM intents.** Explicit voice commands such as "lock my screen" run without asking; typed ones ask. That is an existing, documented policy and an owner decision (Step 4.2 §7.4, R3). It concerns actions that do not require an approval on either channel.

## 7. Evidence that the gaps were real

The two scenarios were run on the unchanged HEAD versions of `gateway.py`, `approvals.py`, `store.py`, `permissions.py` and `test_gateway.py`, in a scratch copy of the repo:

| Scenario | HEAD | This change |
|---|---|---|
| Yes to "Place order" on `shop.example.test`; on re-inspection the element's origin is `evil.example.test` | **EXECUTED**: the click ran | `Step.CHANGED`, code `changed`, no click |
| Yes, then the permission is revoked and re-granted before dispatch | **EXECUTED**: the click ran | `Step.NO_ANSWER`, code `revoked`, no click |

The other new tests describe behaviour that is new here, such as lifecycle states, outcome recording and API codes. They import APIs added in this change, so they were not run against HEAD.

## 8. Commands and results

| Command | Result |
|---|---|
| `python -m pytest tests/test_p4r6_approval_lifecycle.py` | **41 passed**, 0 failed |
| `python -m pytest tests/test_gateway.py tests/test_agent_approvals.py tests/test_agent_store.py tests/test_api_v1.py tests/test_api_skydive_ws.py tests/test_agent_approval_dialog.py tests/test_work_state.py tests/test_permissions.py tests/test_network_lookup_permission.py tests/test_permission_contract.py` | All passed |
| `python -m pytest tests/test_api_v1.py tests/test_api_skydive_ws.py tests/test_e2e_live_skydive.py` | 19 tests: 12 passed, 6 skipped, 1 failed. The failure is `test_e2e_offline_skydive_file_shell_package_and_egress` with `runner.join(10)` False, identical in the pre-change baseline (`fails_base.xml`) and in the Task 1 full run |
| `python -m ruff check` on the 5 source files and 2 test files | All checks passed |
| Type check | **Not run.** Neither mypy nor pyright is installed in `.venv`, and nothing was installed |
| Full suite and `test_every_intent.py` | See section 8.1 |

### 8.1 Full regression

Run after all changes, 02:39–03:03 IST, with `QT_QPA_PLATFORM=offscreen GIT_CONFIG_COUNT=0 .venv\Scripts\python.exe -m pytest tests --ignore=tests/test_every_intent.py -p no:cacheprovider --junitxml=…`. Totals are read from the junit XML.

| Run | Tests | Passed | Failed | Errors | Skipped | Time |
|---|---|---|---|---|---|---|
| Task 1 baseline (`full_live2`, before R1 and P4-R6) | 7,623 | 7,565 | 27 | 5 | 26 | 2,115 s |
| **After P4-R6** | **8,027** | **7,979** | **22** | **0** | 26 | 1,435 s |
| `tests/test_every_intent.py` alone, after P4-R6 | 548 | **548** | 0 | 0 | 0 | 18 s |

The 404 extra tests are the 363 in `test_voice_safety_revalidation.py` and the 41 in `test_p4r6_approval_lifecycle.py`.

- **New failures: 0.** All 22 failing IDs are in the baseline's failing set, with the same causes (completion report §5).
- **Now passing (10).** These baseline failures passed in this run:
  - class D and E timing and leaked-thread tests: `mixed_download_and_move`, `tts_lazy_import`, `agent_follow_ups`, `agent_injection` ×3, `orchestrator_a4`;
  - `scenarios[file_recycle_approved]`, `agent_control_skydive::test_undo_last…` and `follow_up_references::test_entity_follow_up…`, which may have been fixed by concurrent edits from another session.

  They are not claimed as fixed by P4-R6.
- `test_dialogue_classifier_shadow::test_v6_fixes…` (L3) still fails on the live tree only because of the CRLF frozen fixture. It passes on the LF copy (Step 4.1.2 §5.2).

## 9. Not done in this milestone

These design items remain open. None is claimed:

| Design ref | Open item |
|---|---|
| C3, D "MCP cannot bypass the gateway" | `confirmed=True` passed by `agent/adapters.py`, `commands.py` and `command_intents.py` still satisfies reversible MCP confirmation without broker evidence. Provider binding at send, nested approval IDs and no-retry-after-send are not done |
| C1 | Intent confirmations keep their own thread mechanism (`approved_question`, strict yes) rather than broker rows. They are bound to the question text and the re-matched intent, not to an HMAC |
| C4, C5 | Snapshots, thumbnails, undo, file-tidy loops, resume-URL, camera and recording frames are not re-authorized per effect |
| C6 | Redirect-time re-check of grants in `browser_mcp_server.py` |
| C7, D2/D3 | Channel matrix: HIGH approvals can still be decided over the authenticated local API. The tier is now stored, so enforcing this is a small change, but it is an owner decision (I) |
| C8 (partly done) | Revoke voids all open approvals in-process. Grant revisions are not bound into the HMAC. A revoke written by another process (the onboarding wizard in a second process) is not observed until that process's own hook fires |
| C9, C10 | Onboarding stale-save protection; checked atomic permission writes; failed-save reporting; per-worker refresh |
| D "Decisions are auditable" (partly done) | Revocations are now audited. Full lifecycle correlation (question → decision → consume → outcome in one audit chain) is not complete |
| I, provider and API access | API memory deletion is gated by `personal_info` but does not require a local HIGH approval |

## 10. Risks of this change

| Risk | Level | Note |
|---|---|---|
| Revoking any permission voids all open approvals, including ones unrelated to that permission | Low (fail closed) | The user is asked again. Chosen because approval rows do not yet record which permissions an action needs |
| Schema v3 on the user's real database | Low | Additive `ALTER TABLE` plus one index, through the existing migration mechanism. Applied when the app restarts with this code; the running app is not affected |
| Production API decisions now wake the runner and close dialog and voice prompts | Intended | Previously an API "yes" left the local dialog open and acted only through polling |
| The revoke hook runs inside `save_permissions` | Low | Listener exceptions are swallowed and logged. The permission write still happens |

## 11. Owner decisions needed

1. Should HIGH-tier approvals be refused over HTTP and WebSocket and require a local voice or dialog decision (design I)?
2. Should API memory deletion require a local approval as well as `personal_info`?
3. MCP `confirmed=True`: migrate the positive MCP tests to broker evidence (design I, "Legacy contracts")?
4. The M1/L4 voice policy for MEDIUM intents (Step 4.2 R2 and R3).
5. Review and commit this milestone. It is not committed.
