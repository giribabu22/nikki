# Phase 4 Implementation Plan

- **Date:** 2026-12-17.
- **Status:** P4-R1 approved. P4-R2 closed 2026-12-17 (U0g formally deferred). P4-R3 approved with follow-up items. P4-R2 and P4-R3 are committed together. P4-R4 and P4-R5 (redefined by the owner as permission enforcement) are implemented and awaiting owner approval. See [§8](#8-status-and-follow-ups).
- **Covers:** deliverables 20–22: testing strategy, implementation roadmap, dependencies and risks. It also lists the open decisions and known limitations.

## 1. Implementation sequence

Each task is one reviewable slice with one green commit (or a short series). It ends with the tests named here passing and a stop for review, as Phase 1–3 were run.

| Task | Items | Goal | Exit criteria |
|---|---|---|---|
| **P4-R2** | U0 (a–g) | Close the safety and honesty gaps that don't need the new architecture | G1, G2, G3, G4 (interim), G10, G11 fixed; the 3 baseline failures pass; `test_every_intent.py` run alone shows no regression |
| **P4-R3** | U1 | One registry contract | `test_registry_contract.py` green: all 264 intents and all offered tools resolve to one spec with a tier |
| **P4-R4** | U4 | Extract the per-action pipeline (no behaviour change) | Full `tests/test_agent_*.py` unchanged and green; `test_gateway.py` green; one live agent task on the dev machine behaves the same |
| **P4-R5** | Permission enforcement (owner brief, 2026-12-17). U2 + U3 move to a later task | One permission check on every path ([P4-R5_PERMISSION_ENFORCEMENT.md](P4-R5_PERMISSION_ENFORCEMENT.md)). Originally: one gate, one broker | `test_policy_decide.py` table green; intent and MCP approvals hash-bound with TTL; HIGH via API → 403; one card for agent → MCP destructive calls |
| **P4-R6** | U5 | Everyday and planner on the pipeline; unified history | Schema v3 migrates a copy of a real v2 DB; every everyday run has a task row; "done (not checked)" wording |
| **P4-R7** | U6 + U8 | Evidence and idempotency | Shell mutations need `expect`; MCP results structured; double STT final → one note |
| **P4-R8** | U9 + U10 | Recovery and visibility | Kill-and-restart resumes at the right step; shell timeout leaves no child; Tasks page shows all types |
| **P4-R9** | U7 | Typed arguments for the top 10 intents | GPU route eval: no regression, 0 false actions; typed tests per intent |
| **P4-R10** | U11, then U12 | Missing capabilities, then workflows | Per-capability tests; workflow replay asks again for medium and high steps |

**Why this order:**

- U0 is independent and lowers risk immediately.
- U1 and U4 are the foundations that make U2, U3 and U5 single-place changes.
- U7 (typed arguments) is valuable but has the widest blast radius across 264 intents, so it comes after the gates are unified.

## 2. Testing strategy

### 2.1 Rules

- **Never claim a test passed unless it was run.** Each task report lists the exact command and its result.
- **Isolation:**
  - an isolated `NIKKI_DATA_DIR`;
  - `--basetemp` outside the repo;
  - no model calls in unit tests (scripted models, as `tests/agent_harness.py` and `tests/test_agent_task_runner.py` already do);
  - the existing `conftest.py` keeps the owner's `.env` out.
- **`tests/test_every_intent.py` runs on its own**, never in a batch.
- **Live UI tests use scratch windows only:**
  - a disposable Explorer window or a freshly launched app;
  - never the owner's open Notepad or other real windows;
  - Windows-only tests stay listed in `tests/windows_only.txt`.
- **Hardware:** CPU-only behaviour is checked with `--cpu-only` measurement scripts (`scripts/measure_agent.py`), not assumed.

### 2.2 Coverage by area (the brief's list)

| Area | Test files (new **bold**, existing plain) | What is asserted |
|---|---|---|
| Tool registration | **`test_registry_contract.py`**, `test_tool_registry.py` | One spec per tool; derived intent specs; safe defaults for unknown tools |
| Tool discovery | `test_mcp_registry_scoping.py`, `test_agent_task_runner.py` (domain tool offers) | The right tools are offered per domain; no tool offered without a spec |
| Tool execution | **`test_gateway.py`**, `test_agent_adapters.py`, `test_agent_apps.py`, `test_agent_files.py` | Executor called once; exceptions become receipts; timeouts honoured |
| Permission validation | **`test_policy_decide.py`**, `test_agent_policy.py`, `test_permissions.py`, `test_ui_policy.py` | Tier × source table; consent grants; forbidden never runs |
| Approval workflows | `test_agent_approvals.py`, `test_agent_approval_dialog.py`, `test_mcp_confirm_fail_closed.py`, **`test_intent_high_risk_confirm.py`** | Hash binding, TTL, single use, changed-target re-ask, HIGH always asks, API HIGH → 403 |
| Browser operations | `test_agent_browser_server.py`, `test_agent_isolated_browser.py`, `test_agent_user_browser.py`, `test_lazy_browser.py` | Navigate, fill, submit-ask, download verify, dialog handling (U11), idle close |
| Windows application control | `test_agent_apps.py`, `test_ui_automation.py`, `test_window_controller.py`, `test_agent_mouse_motion.py`, `test_agent_window_guard.py`; live: `LIVE_SMOKE_CHECKLIST.md` with scratch windows | Open, focus, snap, close verified by window state; sensitive-window preflight |
| File operations | `test_agent_files.py`, `test_agent_files_a5.py` | Allowed roots; Recycle Bin delete; read-back on write and edit; undo |
| Terminal operations | `test_agent_shell.py`, **`test_terminal_execute_policy.py`** | Tiers; forbidden; `expect` postconditions; Job Object kill (Windows-only) |
| Multi-step execution | `test_everyday_steps.py`, `test_agent_orchestrator_a4.py` | Stop on failure; escalation; one task with N events |
| Action verification | `test_agent_verifier.py`, `test_everyday_steps.py` | Evidence table in [EXECUTION_SECURITY_MODEL.md §3](EXECUTION_SECURITY_MODEL.md#3-evidence-based-verification); "unchecked" is never "verified" |
| Failure recovery | `test_agent_recovery.py`, `test_agent_escalation.py`, `test_work_state.py` | Replan, escalation, resume skips verified steps, half-done action asks |
| Duplicate prevention | `test_agent_store.py`, `test_reminders.py`, **U8 tests** | Guarded actions refused twice; idempotency index; same STT final twice → one create |
| Task cancellation | `test_agent_control_skydive.py`, `test_everyday_steps.py` | Cancel before execute, during approval wait, between everyday steps; receipt `cancelled` |
| Execution history | `test_agent_store.py`, **`test_store_schema_v3.py`**, `test_agent_tasks_page.py`, `test_api_v1.py`, `test_core_db_audit.py` | v2 → v3 migration in place; v2 rows readable; audit chain verifies |
| Regression for earlier phases | See §2.3 | — |

### 2.3 Regression suites

| Suite | Contents | When |
|---|---|---|
| **Execution baseline** (run in this audit) | `tests/test_agent_*.py tests/test_tool_registry.py tests/test_everyday_steps.py tests/test_ui_policy.py tests/test_ui_automation.py tests/test_ui_intents.py tests/test_mcp_*.py tests/test_api_v1.py tests/test_core_db_audit.py tests/test_work_state.py tests/test_permissions.py tests/test_window_controller.py tests/test_phase2_lifecycle.py tests/test_reauth_policy.py` | Every task |
| Intents | `tests/test_every_intent.py` **alone** | Every task that touches `core/intents.py`, `command_intents.py` or routing |
| Routing | `tests/test_ai_router.py`; `scripts/ai_route_eval.py` on GPU (0 false actions) | P4-R5, P4-R9 |
| Memory and continuity (R4–R7, R14) | `tests/test_semantic_memory.py`, `tests/test_preference_recall.py`, `tests/test_memory_fts.py`, `tests/test_work_state.py`, reference and reminder tests | Every task that touches `commands.py` or `store.py` |
| Full suite | `pytest` (over 10 minutes) | Before each push; known pre-existing failures listed in the task report |
| Live smoke | `docs/LIVE_SMOKE_CHECKLIST.md` on the real machine, scratch windows only | P4-R4, P4-R6, P4-R8 |

### 2.4 Baseline measured in this audit [TEST]

```
python -m pytest -q -p no:cacheprovider --basetemp=<scratch> <execution baseline files above>
```

| Result | Count |
|---|---|
| Passed | 980 |
| Failed | 3 |

The 3 failures, with their status:

| Test | Cause | Status |
|---|---|---|
| `test_agent_research.py::test_a_search_site_that_turns_the_browser_away_is_reported_as_that` | Receipt substring error mapping: `search_refused` → `permission_denied` (`agent/results.py:59`) | Deterministic. Real defect G11 → U0c |
| `test_agent_research.py::test_search_api_failure_is_reported_in_its_own_words` | Same mapping replaces the research failure reason with a generic one | Deterministic. Same fix |
| `test_agent_control_skydive.py::test_undo_last_supports_file_browser_desktop_and_blocks_unsafe` | `runner.join(5)` timed out in the batch | **Passes when run alone** [TEST]. Order-dependent → U0g |

**Not run in this audit:**

- the full suite;
- `tests/test_every_intent.py`;
- memory and routing suites;
- any live test.

The run used the working tree as it was, including uncommitted R4/R5/R14 changes that this audit did not modify.

## 3. Dependencies

| Dependency | Needed by | Status |
|---|---|---|
| No new Python packages | All items | `pywin32` (Job Object), `psutil`, `uiautomation` and Playwright are already pinned (`requirements.txt:36, 49, 86`) |
| `nikki.db` schema migration framework | U3, U5 | Exists (`Database.ensure_schema`, `agent/store.py:127-131`) |
| R4/R5/R14 working-tree changes | Not needed by Phase 4; they touch `commands.py` and `core/db.py` too | Should be committed or set aside before P4-R5/R6 touch the same files, to avoid mixed diffs. Another tool edits this tree concurrently: commit only Phase 4 hunks |
| GPU for the router eval | U7 acceptance | Dev machine only; CPU-only users get keyword routing |
| Real Windows desktop | Live smoke, Job Object test | Dev machine, scratch windows |

## 4. Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| U4 extraction changes agent behaviour subtly (state the runner keeps across steps: repeats, misses, page refresh) | Med | High | Move only the per-action block; keep loop state in the runner; the 631+ agent tests and one live task must match before and after |
| U2 changes which intents ask. More prompts annoy; fewer weaken safety | Med | Med | The tier × source table is reviewed first (decision D1); `test_every_intent.py` run alone; ship behind `NIKKI_UNIFIED_POLICY` for one release if wanted (decision D4) |
| Schema v3 on the owner's DB | Low | High | Additive columns only; test against a copy of a real v2 DB; `ensure_schema` is versioned and already used for v2 |
| More rows from everyday tasks | Med | Low | Existing prune (200 tasks / 30 days); measure after one week |
| The concurrent tool commits or stages overlapping files | Med | Med | Commit via a private index, by hunk; verify in an isolated checkout (the working practice since 2026-12-16) |
| CPU-only users see no improvement from U7 because the router is GPU-only | High | Med | U7 still helps the planner and keyword paths; the CPU router decision stays with R11 |
| Voice approvals for HIGH (D2) are slower than tapping | Low | Low | The dialog card is shown at the same time |

## 5. Open decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | Medium tier: may a spoken request that names the exact action, is reversible and is inside allowed roots run without a prompt ([EXECUTION_SECURITY_MODEL.md §2.1](EXECUTION_SECURITY_MODEL.md#21-per-tier))? | **Yes.** This keeps voice fast for "remind me…", "add a note…", "open…" while every model-chosen or proactive medium action asks |
| D2 | HIGH approvals only by voice or on-device dialog, never by the local API? | **Yes.** Any local process with the token could otherwise approve deletes, installs or sends |
| D3 | Financial actions: Forbidden (hand over to the user) rather than High? | **Yes.** Matches the existing card-number rule |
| D4 | Ship U2/U3 behind a setting for one release? | **No flag.** One policy is the point. Use the test table and live smoke instead; a flag doubles the paths to test |
| D5 | Default shell for `shell_exec`: keep `cmd.exe` (today) or switch to PowerShell? | **Keep cmd.exe** for now. PowerShell can be called explicitly; switching changes quoting for every existing command |

## 6. Known limitations

| Limitation | Kind |
|---|---|
| CPU-only numbers are from [DOC] sources (2026-12-06 measurements). Nothing was benchmarked in this audit, and the dev machine has a GPU | Verification gap |
| Behaviour under a UAC prompt or the secure desktop is not handled and was not tested | Assumption |
| Browser `alert`/`confirm` handling was not found by search; not tested live | Assumption |
| The order-dependent undo test (U0g) was not root-caused here | Open |
| Line numbers cite the working tree at `ac10bd54` plus uncommitted changes; they will drift as R4/R5/R14 land | Note |
| Multi-step agent work on CPU-only machines remains best-effort ([../nikki-phase-1-audit/PERFORMANCE_AUDIT.md](../nikki-phase-1-audit/PERFORMANCE_AUDIT.md)) | Product constraint |

## 7. Out of scope: separate research initiative

**Skydive / FreeFall operating-system architecture.** The audits `docs/NIKKI_SKYDIVE_GAP_ANALYSIS_AND_PLAN.md` and `docs/NIKKI_FREEFALL_AUDIT_2026-12-16.md` describe a wider operating-system-level architecture. It is **not** part of Phase 4. Phase 4 consolidates what Nikki already has. Any OS-level redesign should be a separate research initiative, evaluated after P4-R6 when the unified pipeline exists to measure it against.

## 8. Status and follow-ups

Updated 2026-12-17, after the P4-R2 close-out. P4-R2 and P4-R3 are committed together on `main` (not pushed).

### 8.1 Task status

| Task | Status |
|---|---|
| **P4-R1** | Complete and approved |
| **P4-R2** | **Closed** 2026-12-17. G1, G2, G3, G4 (interim), G10 and G11 are implemented with regression tests; F5–F7 are resolved. U0g is formally deferred (F9). `tests/test_agent_*.py`: 712 passed, 0 failed (3 runs, including the U0g test). `tests/test_every_intent.py` run alone: all pass |
| **P4-R3** | Approved with follow-up items. Committed with P4-R2. `test_registry_contract.py` covers all 264 intents and every offered tool. It depends on the P4-R2 G3 hunks (`tool_registry.py` `run_project_tests` row, `risk_engine.py`, `policy.py`), so it must be committed with or after P4-R2 |
| **P4-R4** | Implemented, awaiting owner approval. Report: [P4-R4_GATEWAY_PROPOSAL.md §9](P4-R4_GATEWAY_PROPOSAL.md#9-implementation-report). Live agent comparison done 2026-12-18 ([P4-R5 report §10.1](P4-R5_PERMISSION_ENFORCEMENT.md#101-what-was-checked)) |
| **P4-R5** | Redefined by the owner as permission enforcement. Implemented, with the owner-approved `network_lookup` permission, awaiting owner approval. Report: [P4-R5_PERMISSION_ENFORCEMENT.md](P4-R5_PERMISSION_ENFORCEMENT.md). U2 (`policy.decide`) and U3 (one broker) are deferred to a later task |

### 8.2 Follow-up items

| # | Item | Evidence | Due |
|---|---|---|---|
| F1 | **MCP tool identity.** Tool identity is the bare name. An external server that registers a trusted local name (for example `get_git_status`) replaces its schema and server routing (`core/mcp/tool_registry.py:298-303`, `core/mcp/client.py` `tool_to_server`), while `tool_registry.spec_for` keeps returning the trusted local metadata. Needs provider-qualified identity or collision refusal | `test_external_server_cannot_take_over_a_trusted_tool_name` is a strict `xfail` and starts failing once this is fixed | **Partly resolved in P4-R4/R5:** the agent refuses a non-bundled provider, and `MCPClient.initialize` does not register a trusted name from any other server. The `ToolRegistry` class itself still allows replacement, so the `xfail` stays |
| F2 | **Intent permissions come from the category map.** `Info & Web → browser_tabs` also covers CALCULATE (local evaluation), TIME_IN (HTTP lookup, no browser) and REPEAT_THAT (replays the last line). Enforcing these would block them for users who deny browser access. Review per intent, and decide whether network calls need their own capability | `tool_registry._CATEGORIES`; 49 intents map to `browser_tabs` | **Resolved in P4-R5:** every intent has a reviewed entry; 48 differ from their category ([§3 of the report](P4-R5_PERMISSION_ENFORCEMENT.md#3-intent-mapping-decisions)). Network capability: the owner approved a dedicated `network_lookup` permission for weather, news and currency on 2026-12-17, off by default ([§6 of the report](P4-R5_PERMISSION_ENFORCEMENT.md#6-network-lookup-permission)). Other HTTP lookups are still open (report §8, risk 2) |
| F3 | **Planner tool and intent mismatches.** `focus_mode` is tier high while `FOCUS_MODE` is medium. `run_task` has permission `none` while `AGENT_TASK` has `browser_agent`. `flush_dns_cache` and `set_display_brightness` have permission `none` while their intents and the MCP permission manager use `win_control` | `tool_registry.py` static rows vs. `_INTENT_ACTIONS` | **Permission part resolved in P4-R5** (tool rows raised to match). The `focus_mode` tier and `run_task` rows are unchanged |
| F4 | **`verifier` field semantics.** `"step"` names the `Verifier.step` dispatcher, which returns `uncertain` when it has no check for a tool. A non-empty value therefore does not mean a specific check exists. MCP tools run through `WindowsAdapter` are verified by `Verifier.step` but carry `verifier=""` | `tool_registry._specs`; `verifier.py:183, 250` | P4-R4 must not read a non-empty value as "verified"; settle in P4-R7 |
| F5 | **G4 DNS flush.** ~~`MCP_FLUSH_DNS` is a LOW intent and its handler calls `flush_dns_cache` with `confirmed=True`~~. **Resolved:** the intent is MEDIUM and its handler only opens a confirm thread (`pending_mcp_tool`); the tool runs with `confirmed=True` only from the user's yes in `commands._answer_confirm`. With no thread store it refuses. Interim until the hash-bound broker (U3, P4-R5) | `automation/command_intents.py` `_ask_before_mcp_tool`; `tests/test_mcp_framework.py::test_system_setting_intents_*` | Done |
| F6 | **G10 research queue.** **Resolved:** `research_next` refuses a fourth goal with a spoken reason ("I already have 3 tasks waiting …") and leaves the queue unchanged | `agent/control.py` `_QUEUE_LIMIT`; `tests/test_agent_control_skydive.py::test_research_queue_refuses_a_fourth_goal_instead_of_dropping_one` | Done |
| F7 | **Brightness classification.** **Resolved:** `set_display_brightness` is `REVERSIBLE` in the risk engine and MEDIUM in the registry row (tier stays high), so the agent asks (`policy._windows` → SYSTEM ask). `MCP_BRIGHTNESS` is MEDIUM and asks through the same confirm thread as F5 | `core/mcp/security/risk_engine.py`; `tests/test_mcp_framework.py::test_brightness_is_a_system_change_for_every_caller` | Done |
| F8 | **Approval-dialog test reliability.** `test_agent_approval_dialog.py::test_dialog_closes_itself_when_time_runs_out` fails intermittently (3 of 3 runs, then 1 of 5, then passes in the wider suite). Only a "Go ahead" click records `True` (`ui/ui_agent_approval.py:99`). The dialog is a real always-on-top window, and the test does not use an offscreen Qt platform. Root cause not determined; no link to P4-R2 or P4-R3 found | Review runs, 2026-12-17 | Test-reliability fix, any time |
| F9 | **U0g formally deferred.** `test_agent_control_skydive.py::test_undo_last_supports_file_browser_desktop_and_blocks_unsafe` takes a real UI Automation snapshot of the live foreground window (`apps.py:999`), so it passes or fails depending on the desktop. It passed in all 3 batch runs on 2026-12-17. No shared-state order dependence was found. Fix: stub the foreground snapshot in the test fixture | 2026-12-17 runs; memory note from the P4-R3 review | Test-reliability fix, any time; not a P4-R4 blocker |
| F10 | **MCP intents that speak a raw executor prompt.** `MCP_BACKUP_FOLDER` calls `create_folder_backup` (REVERSIBLE) without `confirmed`, so the executor returns `CONFIRMATION_REQUIRED: …` and the handler speaks it with no confirm thread to answer. Fails closed (nothing runs), but the yes goes nowhere. Pre-existing; found during the F5 fix | `automation/command_intents.py` `_handle_mcp_backup` | P4-R5 (broker), or reuse `_ask_before_mcp_tool` |
