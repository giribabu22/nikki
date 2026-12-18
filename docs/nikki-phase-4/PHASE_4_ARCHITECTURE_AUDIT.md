# Phase 4 Architecture Audit: Execution as Built

- **Date:** 2026-12-17
- **Scope:** P4-R1. Audit only; no application code was changed.
- **Code read:** the working tree on `main` at `ac10bd54`, including uncommitted changes that were present when the audit started (see [README.md](README.md#working-tree-at-audit-time)).
- **Evidence tags:** the same tags as the Phase 1 audit. **[CODE]** read in the source (`path:line`); **[PROBE]** executed against real modules with an isolated `NIKKI_DATA_DIR` and no model calls; **[TEST]** an existing pytest run in this audit; **[DOC]** an earlier document; **[ASSUMPTION]** not verified, stated as such.

This document covers deliverables 1–13. The proposed design is in [UNIFIED_EXECUTION_DESIGN.md](UNIFIED_EXECUTION_DESIGN.md).

---

## 1. Executive summary

Nikki already has most of a unified execution system. It is split across two execution engines and five permission gates, and the strongest parts sit in only one of those paths.

**What is strong (keep and build on):**

- **The agent action pipeline** in `nikki/agent/task_runner.py:2296-2440`:
  - policy classification;
  - a hash-bound, single-use, time-limited approval, with the element re-inspected after approval;
  - a duplicate-execution reservation;
  - adapter execution;
  - per-step verification;
  - a persisted receipt.

  This is the right shape for every action Nikki takes.
- **A formal task state machine** with legal transitions, `interrupted` and `recoverable` states, and startup reconciliation (`nikki/agent/schemas.py:9-60`, `nikki/mind/work_state.py:454`, wired at `nikki/ui/bubble.py:1076`).
- **Secret-free child processes.** Phase 1's S1 and S2 are closed: every subprocess path uses the `child_env` allowlist (`nikki/core/child_env.py`, 14 call sites) [CODE].
- **Broad tool coverage:**
  - 157 tool specs [PROBE];
  - 264 intents [PROBE];
  - 6 in-repo MCP servers;
  - Windows UI Automation, OCR and coordinate fallback;
  - three browser modes;
  - files confined to allowed roots, with Recycle Bin deletes and undo.

**What keeps it from being one assistant:**

1. **Two execution engines with different guarantees.**
   - `everyday.run_steps` runs the intent path: up to 3 steps, no persisted task, and a default verdict of `ok`.
   - `TaskRunner` is the agent loop: persisted, approvals, verified.

   Most voice requests take the first path, so most of Nikki's actions get the weaker guarantees.
2. **Five approval and confirmation gates with different rules** (§8). They differ in:
   - whether the decision is bound to a hash;
   - whether it expires;
   - whether the source of the request changes the rule.
3. **Typed tool calls are still flattened to English and re-parsed** (`nikki/ai/request_router.py:378-381`). Phase 1's R12 is still open.
4. **Verification is often not evidence-based.** Three examples:
   - intents with no check are reported `ok` (`nikki/agent/everyday.py:506`);
   - a shell command counts as verified when its exit code is 0 (`nikki/agent/shell.py:599`);
   - MCP results are plain strings, and every completed call is audited as `ok`.

**Security findings that need attention before Phase 4 builds on these paths** (details in [EXECUTION_SECURITY_MODEL.md](EXECUTION_SECURITY_MODEL.md)):

- **G1 (High).** "Forget everything about me", spoken, wipes all memory with no confirmation.
  - `FORGET_ALL_MEMORY` is HIGH risk but `confirm_voice=False`.
  - The intent gate only asks when the source is not voice (`nikki/core/intents.py:240`, `nikki/automation/command_intents.py:3047`) [CODE, PROBE].
- **G2 (Medium-High).** The `TERMINAL_EXECUTE` voice intent types any command into an open terminal (`command_intents.py:1601-1615`).
  - It bypasses the shell classifier and forbidden list that protect the agent's `shell_exec`.
  - Its confirmation question does not say which command will run.
- **G3 (Medium).** The MCP `run_project_tests` tool is classed `READ_ONLY` (`nikki/core/mcp/security/risk_engine.py:42`). It runs repository test code, which can execute anything the project contains, with no approval.

**Recommendation in one line:** keep both engines, but route every action through one pipeline:

- one registry entry;
- one policy decision;
- one approval broker;
- one receipt with evidence.

The pipeline is extracted from the code the agent already has, not written from scratch.

---

## 2. Existing execution architecture (area A)

### 2.1 Entry points

A request reaches execution through one of these front ends. The turn order in `nikki/automation/commands.py:2415-2610` (`handle`) decides which one runs.

| # | Front end | Where | Chooses actions by | Executes through |
|---|---|---|---|---|
| 1 | Keyword intents | `nikki/core/intents.py:151-273` (`REGISTRY.match`, `dispatch`) | Phrase / regex match, priority order | Intent handler with raw text |
| 2 | Everyday checked dispatch | `nikki/agent/everyday.py:600-648` (`dispatch_checked`), `:764-814` (`run_steps`) | A list of up to 3 (intent, command) steps | `REGISTRY.dispatch` + `verify` + one retry + rescue |
| 3 | AI-first router | `nikki/ai/request_router.py:252` (`decide`), `:557` (`plan_all`), `:708` (`route`) | Ollama tool calling, up to 3 calls | `command_for` → English → front end 2 |
| 4 | LLM planner (contextual actions) | `nikki/automation/commands.py:1815` (`_plan_with_tools`), `nikki/ai/planner.py:1273` | Chat-model tool calling | `REGISTRY.dispatch(source="ai_planner")`. Note: **not** through `dispatch_checked`, so no everyday verification |
| 5 | Computer-use agent | `nikki/agent/control.py:374` (`start`), `nikki/agent/task_runner.py:1892` (`_run`) | Step model, one tool per step | Adapters under `agent/policy.classify` and `ApprovalBroker` |
| 6 | MCP client | `nikki/core/mcp/tool_executor.py:65-122` | Direct calls from intents, agent adapter, threads | MCP server (stdio) or in-process browser tools |
| 7 | Proactive | `nikki/mind/triggers.py:517-598`, `nikki/core/orchestrator.py:352-660` | Suggestions → `mind/decide.decide_action` | Front ends 1, 2 or 5 |
| 8 | Local API | `nikki/api/app.py:519` (`POST /v1/tasks`), `:784` (`/v1/chat`) | API client | Front end 5, or a chat reply |

The turn order is the same as Phase 1 recorded ([../nikki-phase-1-audit/CURRENT_ARCHITECTURE.md §1](../nikki-phase-1-audit/CURRENT_ARCHITECTURE.md#1-one-spoken-turn-the-real-branch-order)), with two additions after quick controls: R6 follow-up references (`commands.py:1698`, called at `:2525-2531`) and R7 "continue open work" (`commands.py:2066`, called at `:2568`).

### 2.2 The two execution engines

| Property | `everyday` (intent path) | `TaskRunner` (agent path) |
|---|---|---|
| Size | `agent/everyday.py`, 832 lines | `agent/task_runner.py`, 2,657 lines |
| Steps | Up to 3 (`MAX_STEPS`, `everyday.py:14`) | 8 on-device, 30 cloud (`task_runner.py:47-48`); 10-minute time cap (`:49`) |
| Thread | `BrowserWorker` thread, blocking the conversation | Own thread (`task_runner.py:980, 1025`) |
| Persisted task | **No.** Audit row and journal only | `agent_tasks`, `agent_action_events`, `action_approvals` (`agent/store.py:30-57`) |
| Gate | Intent risk + source (`core/intents.py:240`) | `policy.classify` → ALLOW / ASK / NEVER (`agent/policy.py:772`) |
| Approval | Confirm thread, text-bound, expiring (`ai/threads.py`) | `ApprovalBroker`: SHA-bound, 120 s TTL, single-use, element re-inspected (`agent/approvals.py:26, 142-253`; `task_runner.py:2382-2392`) |
| Duplicate guard | Reminders only (`request_id` table, `core/db.py:240`; `companion/reminders.py:877-933`) | `store.reserve_event` refuses a second attempt of a guarded action (`agent/results.py:94-103`) |
| Verification | `everyday.verify` for 11 intent families; **any other intent returns `ok`** (`everyday.py:453-506`) | `Verifier.step` per tool and `Verifier.task` over all steps (`agent/verifier.py:100, 461`) |
| Receipt | `StepResult(intent, command, status, detail)` (`everyday.py:39`) | `Receipt` with status, evidence, error code, attempt, `retry_of` (`agent/results.py:38-89`), but **the evidence is only emitted, not stored** beyond `result_summary` |
| Retry | Once, for window and music intents (`everyday.py:16, 633-640`) | Replan up to 2 (`task_runner.py:184`), escalation to a larger model, repeat guard (`:2234-2244`) |
| Escalation | Fails over to `TaskRunner` (`everyday.py:533-547, 725-761`) | — |
| Cancel | `everyday.cancel()` between steps (`:651`) | `_cancel` event checked each loop and during approval waits (`task_runner.py:2025, 2346`) |
| Pause / takeover | — | Pause, mouse-override pause (`:2404-2420`), CAPTCHA or login takeover (`:2514-2523`) |

### 2.3 Task state and lifecycle

- **Task statuses** (`agent/schemas.py:9-21`): `created → planning → running → (waiting_approval | waiting_user | paused | verifying) → completed | failed | cancelled`, plus `interrupted → recoverable`. Transitions are checked (`schemas.py:26-60`).
- **Startup reconcile (R7)** (`mind/work_state.py:454`, called from `ui/bubble.py:1076`):
  - live tasks become `interrupted`;
  - open approvals are voided;
  - a task becomes `recoverable` only when no action was left half-done ([../nikki-phase-1-audit/FILE_LEVEL_ROADMAP.md, R7 status](../nikki-phase-1-audit/FILE_LEVEL_ROADMAP.md#r7-work-state-continuity)).
- **Resume:**
  - `TaskRunner.resume_task` (`task_runner.py:986`) reloads the plan steps, summaries and last URL, then continues the loop (`:1946-2006`);
  - it resumes at the **step-loop level**; there is no replay guard per step beyond `reserve_event`.
  - R9's per-step resume is still open.
- **Component health:** `core/lifecycle.py` keeps process-local states (`busy`, `degraded`, `failed`, …) per component, with a correlation id. The receipt code sets `agent_action` states (`agent/results.py:108-135`).
- **In-memory only:**
  - the everyday current-run record (`everyday._current`);
  - the agent goal queue (`control._queue`, `deque(maxlen=3)`, `control.py:626`), where **a fourth queued goal silently evicts the oldest** (`:895-897`);
  - the turn trace (`core/orchestrator.py:73`).

### 2.4 Action logging

| Log | Writer | Contents |
|---|---|---|
| `audit_log` (HMAC chain) | `core/audit.py`, called by `audit_intent` (`core/intents.py`), `everyday` (`everyday.py:568, 645`), MCP (`tool_executor.py:125-136`), agent store | Category, name, actor, risk, args (redacted), outcome |
| `agent_action_events` | `agent/store.py:279-348` | Tool, HMAC of the arguments, class, status, verdict, summary, error |
| Journal | `ai/session_journal.py` via `_action_done` | User-visible action lines |
| Debug log | `core/debug_log.py` | Developer events |

**Gap.** There is no single "what did Nikki do in this turn" record. An everyday run, the MCP call it made, and the agent task it escalated to are three unlinked rows. No shared `turn_id` or `task_id` ties them together.

---

## 3. Browser automation (area B)

Nikki has **five browser surfaces**. They do not overlap in purpose, but they do overlap in capability.

| Surface | Module | Engine | Profile | Used by |
|---|---|---|---|---|
| Intent browser | `automation/browser.py:77-170` (`Browser`, `LazyBrowser`), `automation/web_actions.py` | Playwright sync, persistent context | `.browser_profile*` | Music, Meet, book search, `browse_*` intents on the `BrowserWorker` thread |
| Agent browser | `agent/browser_session.py:229-1296` (`AgentBrowser`) behind `core/mcp/servers/agent_browser_server.py`, via `agent/mcp_link.py` | Playwright async in a child MCP server | Isolated `.browser_profile-agent` (`browser_session.py:139`) | `TaskRunner` `browser_*` tools |
| User's own browser | `agent/user_browser.py:222-410` | Microsoft `@playwright/mcp` (Node) | The user's Chrome/Edge | `mybrowser_*` tools, opt-in |
| Desktop tab control | `automation/window_controller.py:230-520` | Keyboard shortcuts into a real browser window | User's | `switch_browser_tab`, `new_browser_tab`, … intents and planner tools |
| Web inspection MCP | `core/mcp/servers/browser_mcp_server.py` | In-process; SSRF-safe fetch | — | `fetch_webpage_summary`, `get_open_browser_tabs`, `open_url_in_browser` |

### Capability matrix

| Capability | Status | Evidence |
|---|---|---|
| Navigation, back, tabs | Present (agent, user browser, desktop keys) | `browser_session.py:554-635`; `user_browser.py:298`; `window_controller.py:244-520` |
| Page interaction (click, fill, select, press, hover, drag, scroll) | Present (agent and user browser) | `browser_session.py:841-1053` |
| Coordinate click (canvas, cross-origin iframe) | Present, with Set-of-Mark fallback hints | `browser_session.py:850`; `task_runner.py:2110-2126` |
| Form filling | Present; secret fields refused in the user browser; card numbers refused (Luhn) | `policy.py:63-81, 744-753` |
| Download | Present, verified by file presence in the downloads folder | `browser_session.py:1091`; `verifier.py:258` |
| Upload | Present, confined to upload roots | `browser_session.py:153, 1118-1145` |
| Screenshot and inspection | Present; annotated screenshots; read-mode text | `browser_session.py:1146-1248` |
| Session persistence | Present: `save_storage_state` (agent); persistent profiles (intent, user) | `browser_session.py:502` |
| Permissions | `browser_agent` grant (default off) and `browser_tabs`; URL policy; cross-origin activation asks; CAPTCHA and login hand over | `core/permissions.py`; `policy.py:83-160, 797-823` |
| SSRF guard | Present for the agent browser and the inspection MCP | `core/permissions.py:39-66`; `agent/net_guard.py`; `agent/egress_proxy.py` |
| Idle shutdown | Agent browser: after 10 minutes (`task_runner.py:51, 1724`). MCP servers: `close_if_idle` (`connection_manager.py:146`). **Intent `LazyBrowser`: none** once started | [CODE] |
| Browser-side verification | Same-site URL check, success/error page text, download presence (`verifier.py:14-75, 258`) | [CODE] |

**Gaps:**

- the intent browser path (front ends 1 and 2) does not use the agent policy, so URL policy and danger-click detection do not apply to `browse_click` (`web_actions.py:416`) [CODE];
- browser dialogs (`alert`/`confirm`/`beforeunload`) are not handled explicitly [ASSUMPTION: not found by search, not tested live];
- the intent browser has no idle close.

---

## 4. Windows operating-system control (area C)

| Capability | Status | Where |
|---|---|---|
| Mouse control | **Present.** Click, double, right, triple, drag, scroll, move. Human-like motion, a user-override pause, sensitive-window preflight and point-target checks | `agent/apps.py:507-710`; `agent/mouse_motion.py`; `agent/window_guard.py`; `task_runner.py:2324-2334` |
| Keyboard | **Present.** `app_send_keys` and `app_hotkey` with UI-delta verification. Intent `send_keys_to_target` and `send_hotkey` have no verification | `apps.py:885-930`; `interaction/system_control.py:571-600` |
| Window management | **Present.** Focus, minimize, maximize, restore, snap, close. Two implementations | `apps.py:296`; `automation/window_controller.py:38-140` |
| Application launch | **Present.** Start-menu, App Paths and registry index; allow-list for the agent (`policy.may_launch`) | `automation/app_launcher.py:126-415`; `policy.py:648` |
| Application switching | **Present** | `apps.py:84`; `window_controller.py:38` |
| Screen inspection | **Present.** UIA tree, WinRT OCR with boxes, WGC/DXcam/MSS capture, desktop scene, optional vision model | `automation/ui_automation.py`; `perception/ocr.py`; `perception/capture.py`; `perception/desktop_scene.py`; `perception/screen_inspector.py` |
| Clipboard | **Present.** Read and write, with clipboard verification on the intent path | `apps.py:1091-1120`; `everyday.py:385` |
| Desktop interaction (icons, Start, taskbar) | Partial: coordinate clicks only; `perception/icon_targets.py` exists | [CODE] |
| Process management | Partial: list and kill (MCP, with confirm); top processes spoken. **No start-with-args or monitor-until-exit** outside `shell_exec` | `windows_automation_server.py:355-427`; `system_control.py:154` |
| System information | **Present.** Battery, disk, network, uptime, Wi-Fi, system summary | `system_control.py:92-230`; `windows_automation_server.py:21, 315` |
| System settings | Partial: volume, brightness, microphone mute, lock, focus mode. No display, power or network configuration (deliberately) | [CODE] |
| Package install | Present, gated: SYSTEM class, HIGH risk, always asks; dry-run supported | `apps.py:1130-1290`; `policy.py:576-585` |
| Emergency stop | **Present.** Double-Esc global hook, `NIKKI_DOUBLE_ESC_KILL` | `interaction/kill_hotkey.py` |
| Secure desktop / UAC | Not handled; a UAC prompt blocks input automation [ASSUMPTION based on Windows behaviour; not tested] | — |
| Virtual desktops, multi-monitor targeting | DPI-aware mapping exists (`perception/dpi.py`). No virtual-desktop control | [CODE] |

---

## 5. File-system operations (area D)

| Capability | Status | Where |
|---|---|---|
| Read | Present: MCP `read_file` (6,000 chars); Office `read_docx`, `read_xlsx`, `read_pdf` | `windows_automation_server.py:186`; `office_server.py` |
| Write and edit | Present: `write_file` (create, or overwrite = ask) and `edit_file` (always ask); exact read-back verification | `agent/files.py:432-504`; `policy.py:443-483`; `verifier.py:404-412` |
| Folder creation | Implicit in `write_file`/`move_any`; no dedicated tool | [CODE] |
| Search | Present: `find_files` (allowed roots); MCP `search_files` | `files.py:327`; `windows_automation_server.py:205` |
| Move, copy, rename | Present, with undo log | `files.py:79-392, 95-138, 505` |
| Delete | **Recycle Bin only** (`SHFileOperationW` with `FOF_ALLOWUNDO`); DESTRUCTIVE class; asks | `files.py:394-430`; `policy.py:615-616` |
| Monitoring | **Missing.** No `watchdog`, `ReadDirectoryChangesW` or `QFileSystemWatcher` anywhere | [CODE: search] |
| Document processing | Present: docx, xlsx, pdf read; docx fill and xlsx write with read-back | `office_server.py` |
| Permissions | Allowed roots, protected roots refused, `.git`/`.env`/executable types never written | `files.py:140-330`; `policy.py:443-483` |
| Organise downloads | Present: `FILE_TIDY` skill and MCP `organize_downloads` (dry-run default) | `agent/skills/files_tidy.py`; `windows_automation_server.py:263` |

---

## 6. Terminal and command execution (area E)

Nikki has **four ways to run a command**. Each has different safety rules.

| Path | Where | Shell | Classification | Approval | Timeout | Output | Verification |
|---|---|---|---|---|---|---|---|
| Agent `shell_exec` | `agent/shell.py:529-601`; `policy.py:486-561` | `cmd.exe` via `subprocess.run(shell=True)` (local) or Docker sandbox | Forbidden / read / build_test / system tiers; `env:` and `%VAR%` → system (`policy.py:492`) | Read: allow. Others: ask | 300 s max (`shell.py:18`); **kills only the shell, not its process tree** [CODE; Windows `subprocess` behaviour] | Redacted, capped at 4,000 chars (`shell.py:15, 120-130`) | **`verified = exit_code == 0`** (`shell.py:599`) |
| Voice `TERMINAL_EXECUTE` | `automation/command_intents.py:1601-1632` | Keystrokes into an open PowerShell, Windows Terminal or cmd window | **None.** Not passed through the shell classifier | `confirm_voice=True`, with the generic question "Do you want me to run a command in the active or open terminal?" (`core/intents.py:204-213`) | None | Not captured; everyday reads terminal text afterwards (`everyday.py:416`) | Terminal-text check |
| MCP `run_project_tests` | `core/mcp/servers/dev_tools_server.py:231, 438` | Subprocess with `child_env` | `READ_ONLY` (`risk_engine.py:42`) | **None** | 120 s (`tool_executor.py:35`) | Structured JSON | Exit status in the JSON |
| `package_install` | `agent/apps.py:1199` | winget / pip / npm with `child_env` | Validated manager and package (`apps.py:1130`) | Always asks | Package timeout | Capped | Exit code + `verified` |

**Missing:**

- a Python execution tool, separate from `shell_exec` running `python …`;
- persistent or long-running process handles (start, poll, stop);
- streaming output;
- PowerShell as the default shell: `shell=True` uses `COMSPEC` (cmd.exe). PowerShell runs only when the command itself starts `powershell …`.

---

## 7. Tool orchestration (area F)

| Aspect | Status | Evidence |
|---|---|---|
| Tool registry | `agent/tool_registry.py`: **157 `ToolSpec`s** (name, adapter, action class, permission, risk, cost) [PROBE]. Unknown tools default to DESTRUCTIVE (`:241-242`) | By adapter: intent 49, windows 32, mcp 30, browser 24, user_browser 12, overlay 7, files 2, shell 1 |
| Intent registry | `core/intents.py` `REGISTRY`: **264 intents** (229 LOW, 32 MEDIUM, 3 HIGH) [PROBE] | Only 49 intents have a `ToolSpec`; the other 215 exist only as keyword intents |
| MCP registry | `core/mcp/tool_registry.py`: discovered from servers, OpenAI-schema export | [CODE] |
| Tool schemas | Split across `agent/adapters.py` (`BROWSER_SCHEMAS` 20, `LOCAL_SCHEMAS` 42), `ai/planner.py:28` (`TOOL_DEFINITIONS` 44), `agent/user_browser.py:239`, `agent/overlay_tools.py`, and the MCP registry [PROBE] | 9 `ToolSpec`s have no in-repo schema (some internal, e.g. `browser_inspect`) [PROBE] |
| Discovery | Per-domain tool offer (`task_runner.py:1151-1183`); router offers 43 tools [PROBE]; MCP scoping (`tests/test_mcp_registry_scoping.py`) | — |
| Selection | Model tool calling (router, planner, step model) or keyword match | — |
| Invocation | Adapter `call(AgentAction) → ToolOutcome` (`task_runner.py:239-255`); intent handler `(state, text, **kw) → ActionResult`; MCP `call_tool_sync → str` | Three result types |
| Result handling | `ToolOutcome(ok, for_model, data, error)`; `ActionResult(ok, speech, data, …)`; MCP plain string with `CONFIRMATION_REQUIRED:` / `Action blocked:` prefixes | The string protocol is fragile |
| Multi-tool coordination | Router up to 3 calls → `run_steps`; agent replan; everyday → agent escalation | — |
| Error recovery | Agent: replan, escalate, repeat guard, coordinate fallback. Everyday: one retry, rescue | — |
| Error taxonomy | `Receipt` maps errors to codes by **substring** (`results.py:23-35, 59`). `search_refused` contains `refused` and is mislabelled `permission_denied`; the user hears "I don't have permission to perform that action." [TEST: `test_agent_research.py::test_a_search_site_that_turns_the_browser_away_is_reported_as_that` fails on this] | Defect |
| `WorkflowStore` | Still imported by no module [CODE: search] | Phase 1 A6 unchanged |

---

## 8. Approval and security architecture (area G)

### 8.1 Five gates

| Gate | Where | Bound to | Expiry | Single-use | Source-dependent |
|---|---|---|---|---|---|
| Consent grants | `core/permissions.py` (`is_granted`) | Capability | — | — | No |
| Intent confirm | `core/intents.py:240` → `ai/threads.py` CONFIRM thread | Intent name + text | Yes (thread expiry; reminder questions persisted) | Yes (thread closes) | **Yes.** MEDIUM/HIGH ask only when `source != "voice"` or `confirm_voice` |
| Router ask-first | `ai/request_router.py:428-448` | Plan | Via thread | Via thread | Asks unless the wording clearly asks for the action |
| Agent policy + broker | `agent/policy.py:772`; `agent/approvals.py:117-265`; `agent/store.py:369-425` | SHA of (action, origin, element fingerprint) | 120 s | Yes (`consume`); rejected hashes remembered | No |
| MCP confirm | `core/mcp/tool_executor.py:76-94`; `security/confirmation_manager.py` | **Bare `confirmed: bool`** | **No** | No | Caller-dependent; e.g. `MCP_FLUSH_DNS` (LOW intent) passes `confirmed=True` (`command_intents.py:612, 668-676`) |

A sixth gate, `automation/ui_policy.py`, limits which apps may be clicked or typed into. It is a target filter, not an approval.

### 8.2 Other controls

| Control | Status | Evidence |
|---|---|---|
| Sensitive action detection | Danger words on buttons, Luhn card detection, secret-field detection, settings pages, cross-origin activation, Enter-to-submit | `policy.py:63-160, 731-757`; `agent/danger.py` |
| Duplicate action prevention | Agent: `reserve_event` for guarded tools. Reminders: `request_id` table. **Notes, to-dos and facts: none** | `results.py:94-103`; `core/db.py:240` |
| Audit | HMAC chain with `verify()` and a `/v1/audit/verify` endpoint | `core/audit.py`; `api/app.py:845` |
| Dangerous commands | Shell forbidden regex and tiers; protected working directories | `policy.py:486-561`; `agent/shell.py:274-410` |
| Data protection | Argument HMAC only; redaction; untrusted-content framing; MCP output sanitiser; secret-free child environments | `agent/store.py:1-5`; `core/redact.py`; `task_runner.py:76-150`; `core/mcp/security/sanitizer.py`; `core/child_env.py` |
| API approvals | `POST /v1/approvals/{id}` approves any pending approval with the bearer token, any risk | `api/app.py:619-624` |

---

## 9. UI and interaction (area H)

| Need | Present | Where |
|---|---|---|
| Desktop UI | Hub with menu-mirrored pages; Tasks page with controls, history, audit and policy editor | `ui/ui_app_window.py`; `ui/ui_agent_tasks.py` |
| Voice | STT (faster-whisper) → `commands.handle`; voice approvals (`approvals.answer_by_voice`); wake word; spoken stop interrupts everyday steps | `interaction/stt.py`; `agent/approvals.py:332`; `agent/intents.py` |
| Text | Chat bar → `BrowserWorker` job (`source="typed"`) | `ui/bubble.py:320`; `ui/ui_chat_bar.py` |
| Notifications | Toasts; agenda (spoken at a good moment); Windows notification reader | `ui/ui_toast.py`; `ai/agenda.py`; `companion/notifications.py` |
| Execution progress | Agent: task chip with live steps, pinned HUD, SSE/WebSocket events with thumbnails. Everyday: step toasts and bus events | `ui/ui_task_chip.py`; `api/app.py:628-780`; `everyday.py:785-813` |
| Approval dialogs | Agent: `AgentApprovalDialog` plus voice. MCP destructive: `InteractiveConfirmationDialog`. Intents: spoken question and bubble only | `ui/ui_agent_approval.py`; `ui/ui_confirmation_dialog.py` |
| Error reporting | `verifier.speech_for` (honest verdict wording); everyday "That didn't work: …" | `verifier.py:483`; `everyday.py:643-644` |
| Background execution | Agent tasks on their own thread, with queue, pause and steer. Everyday and intents block the `BrowserWorker` thread | `task_runner.py:980`; `bubble.py:205-445` |

**Gaps:**

- the Hub Tasks page shows agent tasks only. Everyday runs, MCP calls and intent actions are not visible as tasks;
- intent confirmations have no visual card;
- MCP destructive calls made from the agent are asked twice: once by the agent broker, then again by the MCP dialog, because `confirmed=True` still triggers `request_ui_approval` for DESTRUCTIVE (`tool_executor.py:86-92`; `adapters.py:766`).

---

## 10. Missing capabilities

| # | Missing | Impact | Proposed home |
|---|---|---|---|
| M1 | One action pipeline for intents, everyday, MCP and agent | Unequal safety and verification by path | [UNIFIED_EXECUTION_DESIGN.md §2](UNIFIED_EXECUTION_DESIGN.md#2-components) |
| M2 | Typed arguments from model tool calls to handlers (R12) | Routing accuracy lost at execution | Intent `handle_args` |
| M3 | An "unchecked" verdict for everyday steps (R3b) | Success overstated | `everyday.verify` |
| M4 | Evidence for shell and MCP mutations beyond exit codes or strings | "Returned successfully" treated as "succeeded" | Verifier expectations |
| M5 | Per-step resume after a crash (R9 remainder) | Resume repeats or skips steps | `TaskRunner` + checkpoint |
| M6 | Persisted everyday and MCP executions with a turn id | No unified history | `agent_tasks` with `task_type='everyday'` |
| M7 | Idempotency for notes, to-dos, facts (R8 remainder) | Double creates on repeated STT finals | `request_id` reuse |
| M8 | Process-tree kill on shell timeout | Orphan processes | Windows Job Object |
| M9 | Long-running process handles (start, poll, stop, stream) | No "run the server and tell me when it's up" | `shell` adapter extension |
| M10 | File-system watching | No "tell me when the download finishes" | Task-scoped polling first |
| M11 | Browser dialog handling | Agent may stall on `confirm()` | `AgentBrowser` dialog handler |
| M12 | Workflow replay (`WorkflowStore` wiring) | Verified sequences cannot be reused | After M1–M4 |
| M13 | Visual card for intent confirmations | Voice-only confirm is easy to miss | Reuse `AgentApprovalDialog` |

---

## 11. Duplicate or overlapping implementations

| Area | Implementations | Recommendation |
|---|---|---|
| Execution engines | `everyday.run_steps`; `TaskRunner._run`; `orchestrator.run_everyday_steps`, a wrapper around `run_steps` | Keep both engines with clear roles. Share one per-action pipeline |
| Approval and confirm | Intent threads; router ask-first; `ApprovalBroker`; MCP `ConfirmationManager` | One broker; threads and dialogs become presenters |
| Window control | `agent/apps.py` (verified); `automation/window_controller.py` (unverified); `interaction/system_control.py` keys | Intents call the `apps.py` functions; keep `window_controller` for browser-tab keys only |
| Terminal execution | `shell_exec`; `TERMINAL_EXECUTE` keystrokes; `window_controller.execute_in_terminal`; MCP `run_project_tests` | One classifier (`policy._shell`) for all four |
| Tool metadata | `ToolSpec`; `Intent`; MCP registry; schemas in 5 places | `ToolSpec` is the contract; others reference it |
| Risk vocabularies | `Risk` (LOW/MEDIUM/HIGH); `ActionClass` (7); MCP `RiskMode` (3) | One tier function mapping all three ([EXECUTION_SECURITY_MODEL.md §1](EXECUTION_SECURITY_MODEL.md#1-risk-tiers)) |
| Browsers | 5 surfaces (§3) | Keep. Route the intent browser's `browse_click` through the browser policy |
| Undo | `agent/files.py` undo log (persisted); `control.push_undo` stack | Keep; reference the undo id from the receipt |
| Result types | `ActionResult`; `ToolOutcome`; MCP string; `StepResult`; `Receipt` | `Receipt` is the record; others adapt to it |

---

## 12. Security gaps (summary)

Full analysis and policies are in [EXECUTION_SECURITY_MODEL.md](EXECUTION_SECURITY_MODEL.md#4-gaps-found-in-this-audit).

| ID | Gap | Severity |
|---|---|---|
| G1 | Voice HIGH intents run without confirmation (`FORGET_ALL_MEMORY`) | **High** |
| G2 | `TERMINAL_EXECUTE` bypasses shell classification; the confirm question hides the command | **Medium-High** |
| G3 | MCP `run_project_tests` is `READ_ONLY` and runs repository code without approval; `set_display_brightness` is `READ_ONLY` | Medium |
| G4 | MCP confirmation is a bare boolean: no hash, no expiry; a LOW intent passes `confirmed=True` | Medium |
| G5 | Exit code 0 counts as verified for any shell tier | Medium |
| G6 | Shell timeout leaves child processes running | Medium |
| G7 | API approvals carry the same weight as on-device approvals for every tier | Low-Medium |
| G8 | Confirmation depends on source: voice MEDIUM runs, typed MEDIUM asks | Medium (consistency) |
| G9 | The intent browser's `browse_click` skips the browser danger policy | Low-Medium |
| G10 | Agent goal queue evicts silently at 3 | Low |

**Closed since Phase 1:**

- S1/S2 (secrets in child environments): `core/child_env.py` [CODE];
- the `env:` probe is now the system tier (`policy.py:492`; `shell.py:117`) [CODE].

---

## 13. Performance bottlenecks

The target is 8 GB RAM, CPU-only. This audit ran on the development machine (i7-13650HX, 31.7 GB, RTX 4060 8 GB). **Nothing was benchmarked here.** CPU-only numbers come from [../nikki-phase-1-audit/PERFORMANCE_AUDIT.md](../nikki-phase-1-audit/PERFORMANCE_AUDIT.md) [DOC].

| # | Bottleneck | Evidence | Effect on the 8 GB CPU target |
|---|---|---|---|
| P1 | Multi-step agent on CPU models | 7.6–18.9 s per step; every CPU model failed the 4-action fixture [DOC `AGENT_MEASUREMENTS.md:142-156`] | Agent tasks must stay opt-in or cloud-assisted; everyday deterministic paths carry the load |
| P2 | AI-first router disabled without GPU | `request_router.py:23, 140-163` | Keyword routing only (58% in the routing eval [DOC]); typed arguments (U7) matter more on CPU |
| P3 | `BrowserWorker` runs every intent serially on one thread with an **unbounded** job queue | `ui/bubble.py:213, 445` | A slow MCP call (up to 120 s for `create_folder_backup` or `run_project_tests`) or a 10 s window wait blocks conversation |
| P4 | Up to three Chromium instances and a Node process | §3. Agent browser ~620 MB peak [DOC] | The intent `LazyBrowser` never idles out; the agent browser and MCP servers do |
| P5 | Router prompt ≈ 4,100 tokens for 43 tools [DOC, PROBE] | — | Matters only if a CPU router is enabled |
| P6 | Verification waits | `WINDOW_WAIT_S=10` (`everyday.py:12`); UI-delta polling (`apps.py:865`) | Bounded; acceptable |
| P7 | SSE queue bounded at 256; shell output capped at 4,000 chars; summaries deque-bounded | `api/app.py:630`; `shell.py:15`; `task_runner.py:1930` | Good, keep |

---

## 14. Status of earlier roadmap items relevant to execution

| Item | Status at audit time | Evidence |
|---|---|---|
| R1 absolute reminder times | Committed (`7d033a16`) | git log |
| R2 durable reminders and request ids | Present (`reminder_requests` table), introduced in `51748fc3` | `core/db.py:240` |
| R3a honest reminder and timer results | Committed (`6850e2b1`) | git log |
| R3b "unchecked" verdict | **Open** | `everyday.py:506` |
| R7 work-state continuity and startup reconcile | Committed locally (`ac10bd54`) | `mind/work_state.py:454` |
| R8 idempotency | Partial (reminders only) | §8.2 |
| R9 per-step resume | Open | §2.3 |
| R12 typed binding, one policy entry | Open | `request_router.py:378` |
| R13a secret-free children | Done, in `51748fc3` | `core/child_env.py` |
| R4, R5, R14 | Uncommitted in the working tree, outside execution scope; **not modified by this audit** | git status |
