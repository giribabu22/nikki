# Phase 4 File-Level Roadmap

- **Date:** 2026-12-17.
- **Status:** a plan. Nothing here is implemented.
- **Covers:** deliverable 19 (exact files to create or modify).
- **Item IDs:** `U0`–`U12` ("unified"). They do not clash with Phase 1's R1–R15, Freefall's F1–F10, or the agent plan's A/B/C/K series. Where an item finishes an open Phase 1 item, the R-number is given.
- **Approach:** the same as Phase 1:
  - strangler-style, behaviour-preserving first;
  - one green commit per item;
  - existing tests keep passing;
  - no change to the turn order in `commands.handle`.

## Ranked list

| Rank | ID | Item | Impact | Complexity | Risk | Resource on 8 GB | Priority |
|---|---|---|---|---|---|---|---|
| 1 | U0 | Safety and honesty fixes (G1, G2, G3, G4-interim, G10, G11) | High (security) | S | Low | None | **P0** |
| 2 | U1 | Registry contract: extend `ToolSpec`, derive intent specs, consistency test | High (foundation) | M | Low | None | **P0** |
| 3 | U4 | Extract the per-action pipeline from `TaskRunner` into `agent/gateway.py` | High (foundation) | M | **Med** | None | **P0** |
| 4 | U2 | `policy.decide` as the one gate; tier table; source rules | High | M | Med | None | P1 |
| 5 | U3 | One approval broker for intents and MCP; local-only HIGH approvals | High | M | Med | None | P1 |
| 6 | U5 | Everyday and planner actions on the pipeline; `task_type='everyday'`; "unchecked" verdict (R3b) | High | M | Med | Low (more DB rows) | P1 |
| 7 | U6 | Evidence upgrades: shell `expect`, structured MCP results, foreground check for NAVIGATE | Med–High | M | Low | None | P1 |
| 8 | U8 | Idempotency keys for create-type actions (R8 remainder) | Med | S | Low | None | P2 |
| 9 | U9 | Per-step resume (R9 remainder); Job Object for shell; exact error codes | Med | M | Med | None | P2 |
| 10 | U7 | Typed tool → handler binding for the top 10 intents (R12) | Med (high on CPU-only) | L | Med–High | None | P2 |
| 11 | U10 | History and progress surface: Tasks page for every type; long MCP calls off `BrowserWorker` | Med | M | Low | None | P2 |
| 12 | U11 | Missing capabilities: browser dialogs, task-scoped file waits, process handles | Med | M | Low | Low | P3 |
| 13 | U12 | Wire `WorkflowStore` (replay verified sequences) | Med | M | Med | None | P3 |

---

## U0. Safety and honesty fixes (independent, small)

| Sub | File | Change | Test |
|---|---|---|---|
| U0a (G1) | `nikki/core/intents.py:240` | Ask when `intent.risk == Risk.HIGH` regardless of source; keep today's rule for MEDIUM until U2 | New `tests/test_intent_high_risk_confirm.py`: every HIGH intent spoken returns `CONFIRM_REQUIRED`; `FORGET_ALL_MEMORY` deletes nothing before "yes". Re-run `tests/test_every_intent.py` **on its own** |
| U0b (G2) | `nikki/automation/command_intents.py:1601-1632` | Classify `cmd` with `policy._classify_shell_tier`. Forbidden → refuse. Read tier → run. Otherwise `confirm_prompt` quoting the command ("Run `git push` in PowerShell?") | Extend `tests/test_ui_intents.py` or add `tests/test_terminal_execute_policy.py`: forbidden refused; system asks with the command text |
| U0c (G11) | `nikki/agent/results.py:23-35, 59` | Map by exact `error` code (and known prefixes), not substring; default `execution_failure`; keep the user-facing wording for known codes | Fixes 2 failing tests in `tests/test_agent_research.py`; add a table test for codes |
| U0d (G10) | `nikki/agent/control.py:626, 882-899` | When the queue holds 3, refuse the new goal with a spoken reason instead of appending | Extend `tests/test_agent_control_skydive.py` |
| U0e (G3) | `nikki/core/mcp/security/risk_engine.py:37, 42` | `run_project_tests` → `REVERSIBLE`; `set_display_brightness` → `REVERSIBLE` | Extend `tests/test_mcp_framework.py`; check `tests/test_agent_policy.py` expectations |
| U0f (G4, interim) | `nikki/automation/command_intents.py:609-616, 668-676` | `MCP_FLUSH_DNS` → `Risk.MEDIUM`; remove `confirmed=True`; let the executor's prompt run | Extend MCP intent tests |
| U0g | `tests/test_agent_control_skydive.py::test_undo_last_supports_file_browser_desktop_and_blocks_unsafe` | Find and fix the order dependence (it passes alone and fails in the batch [TEST]); likely shared `TaskRunner` or broker state | The test in the batch |

## U1. Registry contract

| File | Change |
|---|---|
| `nikki/agent/tool_registry.py:26-42` | Add optional `ToolSpec` fields: `schema`, `verifier`, `idempotent`, `undo`, `tier_override` (defaults keep all 157 rows valid). Fill `verifier` and `undo` for the tools the verifier already handles (`verifier.py:298-309`) |
| `nikki/agent/tool_registry.py` (new functions) | `intent_spec(intent) -> ToolSpec` derives a spec for any `Intent`. Adapter `intent`; class from `Risk` and category; permission from a category map (Memory → `personal_info`, Apps → `win_control`, Info & Web → `browser_tabs`, …); risk from the intent. `spec_for` checks `SPECS`, then intents, then the safe default |
| `nikki/agent/tool_registry.py` | `tier(spec, args) -> str` (the table in [EXECUTION_SECURITY_MODEL.md §1](EXECUTION_SECURITY_MODEL.md#1-risk-tiers)) |
| `nikki/agent/schemas.py` | `ActionRequest` dataclass ([UNIFIED_EXECUTION_DESIGN.md §5.2](UNIFIED_EXECUTION_DESIGN.md#52-actionrequest-new-in-agentschemaspy)); `PolicyDecision.tier: str = ""` |
| **Tests (new)** `tests/test_registry_contract.py` | Every offered tool (router 43, planner 44, adapters' schemas, overlay) has exactly one spec; every spec with a model-facing schema has `schema` set; all 264 intents get a spec; HIGH intents map to tier `high`; unknown names map to `high` |

## U4. Per-action pipeline extraction (behaviour-preserving)

| File | Change |
|---|---|
| `nikki/agent/gateway.py` (**new**, the only new production module, ~200 lines) | `run_action(request, *, executor, broker, store, verifier, cancel, policy_ctx, inspect=None)`. The code moves from `task_runner.py:2253-2440`: element inspection, classify, refusal receipt, sensitive-window preflight, approval request/wait/consume, `results.execute`, `results.complete`, undo entry. Returns `(receipt, outcome, verification, decision)` |
| `nikki/agent/task_runner.py:2253-2440` | Replace the inline sequence with a `gateway.run_action` call. Keep the loop-level state (summaries, repeats, plan steps, page refresh, takeover) in the runner |
| `nikki/agent/results.py` | No change in U4 (exact codes come in U0c) |
| **Tests** | The full `tests/test_agent_*.py` suite must pass unchanged (980 pass, 3 fail at audit time; after U0c and U0g all should pass). New `tests/test_gateway.py` with fake executors covers: refuse, ask→approve→changed, ask→reject, duplicate, cancel during approval, exception → receipt |

**Why this ranks before U2 and U3:** once the pipeline is one function, U2 and U3 change one place instead of five.

## U2. One policy decision

| File | Change |
|---|---|
| `nikki/agent/policy.py` | `decide(request, element=None, context=None, policy=None) -> PolicyDecision`. Adapter tools → `classify` (unchanged); `intent` adapter → tier table + source rule; `mcp` → `RiskEngine` mapped to a tier; consent via `tool_registry.allowed`. Set `decision.tier` |
| `nikki/core/intents.py:226-262` | `dispatch` asks `policy.decide` for ALLOW/ASK/NEVER instead of the inline risk/source test. Keep `confirm_question` and the thread mechanics |
| `nikki/ai/request_router.py:428-448` | `needs_asking` and `_plan_for_intent` delegate to `policy.decide` with `source="router"` (keeps `asked_to_act` as the medium-tier wording test) |
| `nikki/automation/web_actions.py:416-452` | `browse_click` checks `policy.danger_reasons` on the link or button first (G9) |
| **Tests** | `tests/test_policy_decide.py`: a table of (tool, tier, source) → decision covering [EXECUTION_SECURITY_MODEL.md §2.2](EXECUTION_SECURITY_MODEL.md#22-per-source). Re-run `tests/test_ai_router.py`, `tests/test_every_intent.py` (alone), `tests/test_agent_policy.py` |

## U3. One approval broker

| File | Change |
|---|---|
| `nikki/agent/approvals.py` | `ApprovalBroker.request` accepts non-agent actions (`kind='intent'`/`'mcp'`); `action_hash` over `ActionRequest` (tool + canonical args + target fingerprint); `decided_via` recorded; `decide()` refuses `via='api'` when the tier is HIGH (decision D2) |
| `nikki/agent/store.py:24, 50-57, 369-425` | Schema v3 (see U5); `create_approval(..., kind, tier)` |
| `nikki/ai/threads.py`, `nikki/automation/commands.py:1295-1360` (`_answer_confirm`) | A CONFIRM thread holds an `approval_id`; "yes" calls `broker.decide(id, True, "voice")`; the pending intent runs through `gateway.run_action` with that id |
| `nikki/core/mcp/tool_executor.py:65-94` | `execute(tool, args, approval_id="")` consumes via the broker; skip `request_ui_approval` when a consumed approval is passed (G12); keep `confirmed` as a deprecated alias for one release |
| `nikki/agent/adapters.py:766`, `nikki/automation/commands.py:1311`, `nikki/automation/command_intents.py:612` | Pass `approval_id` instead of `confirmed=True` |
| `nikki/api/app.py:619-624` | 403 `local_decision_required` for HIGH |
| `nikki/ui/ui_agent_approval.py`, `nikki/ui/ui_confirmation_dialog.py` | One card for intent, MCP and agent asks (reuse `AgentApprovalDialog`); keep `InteractiveConfirmationDialog` as the fallback |
| **Tests** | Extend `tests/test_agent_approvals.py`, `tests/test_mcp_confirm_fail_closed.py`, `tests/test_api_v1.py`. New: an intent approval expires after the TTL; an MCP approval cannot be re-used; HIGH via API → 403 |

## U5. Everyday and planner on the pipeline

| File | Change |
|---|---|
| `nikki/agent/everyday.py:600-648` | `dispatch_checked` creates or reuses an `agent_tasks` row (`task_type='everyday'`, `source`, `turn_id`) and runs each step through `gateway.run_action` with an intent executor (`REGISTRY.dispatch(..., confirmed=<approved>)`) and an intent verifier (`everyday.verify`) |
| `nikki/agent/everyday.py:453-506` | The final `return "ok", ""` becomes `return "unchecked", "no check for this action"` (R3b). Toasts say "done (not checked)" (`everyday.py:79-85`) |
| `nikki/ai/planner.py:1273` | `REGISTRY.dispatch(..., source="ai_planner")` → `everyday.dispatch_checked(..., source="ai_planner")`, so planner actions are verified and recorded |
| `nikki/agent/store.py` | Schema v3 columns ([UNIFIED_EXECUTION_DESIGN.md §4](UNIFIED_EXECUTION_DESIGN.md#4-database-changes-schema-v3-additive-only)); `finish_event(..., evidence=, attempt=, retry_of=)`; `list_tasks(type=None)` |
| `nikki/agent/results.py:136-140` | Persist `evidence`, `attempt`, `retry_of` |
| `nikki/ui/bubble.py:445` | Create `turn_id` per job; pass it through `commands.handle` (keyword-only parameter, default `""`) |
| **Tests** | Extend `tests/test_everyday_steps.py` (unchecked verdict; task row per run; a 3-step run = 1 task + 3 events). New `tests/test_store_schema_v3.py`: v2 DB upgrades in place; v2 rows still readable; the unique idempotency index. Run `tests/test_core_db_audit.py` |

## U6. Evidence upgrades

| File | Change |
|---|---|
| `nikki/agent/shell.py:529-601` | Optional `expect` argument: `{"path_exists": …}`, `{"path_changed": …}`, `{"stdout_matches": …}`, `{"port_listening": n}`. `verified = ok and (tier == "read" or expect_met)` |
| `nikki/agent/adapters.py` (`LOCAL_SCHEMAS["shell_exec"]`) | Expose `expect` to the model |
| `nikki/agent/verifier.py:335-348, 438-454` | Shell as above. NAVIGATE / `window_manage`: compare the foreground HWND title with the target (`everyday._foreground_hwnd`, `:129`) instead of trusting adapter data |
| `nikki/core/mcp/servers/*.py`, `nikki/core/mcp/tool_executor.py` | Servers return JSON `{ok, evidence, …}` (the agent browser server already does, `agent_browser_server.py:1-8`); the executor parses JSON when present and audits `ok` / `failed` from it. A plain string is `uncertain` |
| **Tests** | Extend `tests/test_agent_shell.py`, `tests/test_agent_verifier.py`, `tests/test_mcp_framework.py` |

## U7. Typed arguments (R12)

| File | Change |
|---|---|
| `nikki/core/intents.py:70-80` | `Intent.handle_args` (optional) |
| `nikki/ai/request_router.py:378-470` | `Plan` keeps `args`; when the matched intent has `handle_args`, the pipeline calls it with validated arguments |
| `nikki/automation/command_intents.py` | `handle_args` for 10 intents, one per commit, by router frequency: `REMIND_ONESHOT`, `TIMER_SET`, `NOTE_ADD`, `TODO_ADD`, `OPEN_APP`, `WINDOW_SNAP`, `WINDOW_FOCUS`, `PLAY_MUSIC`, `WEB_SEARCH`, `SYSTEM_VOLUME_UP/DOWN` |
| **Tests** | `scripts/ai_route_eval.py` on GPU: no regression and 0 false actions; per-intent typed tests |

## U8. Idempotency (R8 remainder)

| File | Change |
|---|---|
| `nikki/companion/notes.py:113-119`, `nikki/mind/tasks.py`, `nikki/ai/semantic_memory.py` (add) | Accept `request_id`; reject an identical create within 60 s (normalised text) |
| `nikki/agent/gateway.py` | Compute `idempotency_key` for specs with `idempotent=False` and a create class |
| **Tests** | Same STT final twice → one note, one to-do, one fact |

## U9. Recovery

| File | Change |
|---|---|
| `nikki/agent/task_runner.py:986-1033, 1946-2006` | On resume, load the last verified event id from the checkpoint; skip plan steps already `done`; if the last event is `running`, ask before continuing |
| `nikki/mind/work_state.py:454` | Record the last event status in the reconcile report |
| `nikki/agent/shell.py:565-584` | Windows: start under a Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` via `pywin32`, already pinned at `requirements.txt:36`); close the job on timeout or cancel |
| **Tests** | Kill-and-restart test with a scripted model (extend `tests/test_agent_recovery.py`); a shell timeout test that spawns a child (`ping -n 30`) and asserts it is gone |

## U10. History and progress surface

| File | Change |
|---|---|
| `nikki/ui/ui_agent_tasks.py` | Type filter (agent / everyday / mcp); per-event tier, verdict and evidence |
| `nikki/ui/ui_task_chip.py` | Show everyday runs of 2+ steps |
| `nikki/automation/command_intents.py` (MCP intents with timeouts over 10 s: `create_folder_backup`, `run_project_tests`, `organize_downloads`) | Run on a worker thread; speak the result when done (avoids blocking `BrowserWorker`, P3) |
| `nikki/api/app.py:539-553` | `type` filter; event fields |
| **Tests** | `tests/test_agent_tasks_page.py`, `tests/test_api_v1.py` |

## U11. Missing capabilities (smallest useful versions)

| Capability | File | Change |
|---|---|---|
| Browser dialogs | `nikki/agent/browser_session.py:287-500` | `page.on("dialog")`: dismiss `beforeunload`; surface `confirm`/`alert` text to the runner as an observation; never auto-accept |
| Task-scoped file wait | `nikki/agent/files.py` | `wait_for_file(path, timeout_s, stable_s)` polling (no watcher service); a READ tool `files_wait` |
| Process handles | `nikki/agent/shell.py` | `shell_start` / `shell_poll` / `shell_stop` with a bounded registry (max 3, killed on task end) |
| Idle close for the intent browser | `nikki/automation/browser.py:134-170` | Close `LazyBrowser` after N idle minutes (reuse `NIKKI_AGENT_IDLE_CLOSE_MIN`) |

## U12. Saved workflows

`nikki/agent/workflow_store.py` (unchanged API) is wired from `everyday`/`TaskRunner` completion when the task verdict is `verified`. A replay goes through `gateway.run_action` and asks again for medium- and high-tier steps. Only after U5 and U6.

## Files touched, by package

| Package | Files |
|---|---|
| `nikki/agent/` | `gateway.py` (**new**), `tool_registry.py`, `schemas.py`, `policy.py`, `approvals.py`, `store.py`, `results.py`, `task_runner.py`, `everyday.py`, `verifier.py`, `shell.py`, `adapters.py`, `control.py`, `files.py`, `browser_session.py`, `workflow_store.py` (wiring only) |
| `nikki/core/` | `intents.py`, `mcp/tool_executor.py`, `mcp/security/risk_engine.py`, `mcp/servers/*.py` (U6 JSON results) |
| `nikki/ai/` | `request_router.py`, `planner.py`, `threads.py` |
| `nikki/automation/` | `command_intents.py`, `commands.py`, `web_actions.py`, `browser.py` |
| `nikki/companion/`, `nikki/mind/` | `notes.py`, `tasks.py`, `work_state.py`; `ai/semantic_memory.py` (U8 only) |
| `nikki/ui/` | `bubble.py`, `ui_agent_tasks.py`, `ui_task_chip.py`, `ui_agent_approval.py`, `ui_confirmation_dialog.py` |
| `nikki/api/` | `app.py` |
| `tests/` | New: `test_intent_high_risk_confirm.py`, `test_terminal_execute_policy.py`, `test_registry_contract.py`, `test_gateway.py`, `test_policy_decide.py`, `test_store_schema_v3.py`. Extended: listed per item |

**Not touched:**

- `nikki/avatar/`, `nikki/perception/` (read-only reuse);
- `nikki/interaction/` except where called;
- memory modules beyond U8's `request_id`;
- `core/db.py` memory migrations;
- R4/R5/R14 code currently uncommitted in the working tree.
