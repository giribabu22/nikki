# Native Backend Readiness Report (Tasks 1–5)

**Date:** 2026-12-29  
**Release binary:** `native\target\release\nikki-ctl.exe` (`1,609,728` B, SHA256 `AF26821419BA2FD0D183CBA0A97E0658DF2A5A46C61A25D814DAE8AF3271381F`)  
**Default backend:** **Remains `python`** (not changed in this task).  
**Dependencies:** `0` BUADive / `arboard` / `clipboard-win` matches across `native/Cargo.toml`, `native/Cargo.lock`, and `native/crates/*/Cargo.toml`. No new Cargo crates or version changes were added (only existing `windows` 0.58 features `Win32_System_Com` and `Win32_UI_Shell_Common`).

---

## Readiness Verdict

> **VERDICT: READY FOR OPT-IN DEFAULT TRANSITION CANDIDACY — CONDITIONAL GO (keep `python` default until user explicitly approves flipping it)**
>
> All 5 reliability blockers identified during interactive Windows 11 testing are fixed, unit-tested (`98/98` Rust, `370/370` Python, Ruff clean), and verified live on Windows 11 with real `main.py` + HTTP `/v1/tasks` + live Ollama (`qwen2.5:7b-instruct`):
> - Win32 + UWP/Store app discovery (`Notepad`, `Calculator`, `Paint`) works cleanly by natural name with strict blocklists and truthful `target_not_found`.
> - Async window-observation launch verification returns `verified` with real `hwnd`/`pid` evidence instead of `uncertain` (and stays strictly `uncertain` when no window appears).
> - Desktop window/screen requests (`"List the currently open desktop windows..."`) route to `domain="apps"` and call `list_windows()` instead of web research.
> - MCP tool errors (`open_editor_file("notepad.exe")`) now surface properly as `failed` instead of `verified`, preventing repeated identical failed calls.
> - Unbound G-03 clipboard operations are no longer prematurely blocked by `adapters.py:windows_in_reach` when no foreground window exists, while foreground sensitive-window blocking remains intact.
>
> **Why conditional rather than automatic flip:**
> 1. Small/7B local tool model (`qwen2.5:7b-instruct`) still occasionally chooses `open_editor_file("notepad.exe")` or a stray `mouse_click` on bare `"Open Notepad"` even with improved descriptions (though failures are now detected truthfully and never loop indefinitely or fake success).
> 2. Public binary redistribution still requires Authenticode signing, bundled upstream license notices, and explicit release/cleanup sign-off (outside this task).

---

## 1. Root Causes & Changes by Task

### Task 1 — Windows Application Discovery (Win32 + UWP/Store)
- **Root cause:** `AppCatalog` (`native/crates/nikki-desktop/src/apps.rs`) only scanned Start Menu `.lnk` shortcuts and Registry `App Paths`, missing UWP/Store apps (e.g., `Calculator`, `Snipping Tool`, `Settings`, `Terminal`). Also `native_actions.rs` checked `is_blocked_launch_app(app)` only *after* catalog lookup, so bare blocked names like `cmd.exe`/`powershell.exe` returned `target_not_found`.
- **Files changed:**
  - `native/crates/nikki-desktop/Cargo.toml`: enabled `Win32_System_Com` and `Win32_UI_Shell_Common` on existing `windows = "0.58"`.
  - `native/crates/nikki-desktop/src/apps.rs`: added `AppSource::RegisteredApp` (lowest priority behind `StartMenuShortcut` and `RegistryAppPath`), strict `is_safe_aumid()` (`PackageFamilyName!AppId` only — no URIs, paths, whitespace, traversal, args, or control chars), `is_safe_launch_target_for()`, `FOLDERID_AppsFolder` enumeration via `SHGetKnownFolderItem` / `IEnumShellItems`, and zero-argument COM launch via `IApplicationActivationManager::ActivateApplication(..., AO_NONE)`.
  - `native/crates/nikki-desktop/src/stub.rs` & `lib.rs`: added non-Windows stub and re-exported `is_safe_aumid` / `is_safe_launch_target_for`.
  - `native/nikki-ctl/src/native_actions.rs`: enforced `is_blocked_launch_app(app)` (unless `approved_dev_admin` eligible) before catalog refresh, raised exact search cap from `100` to `250`, and added UWP AUMID blocklist tests (`Terminal`, `1Password` blocked; `Calculator`, `Notepad`, `Paint` allowed).
- **Before → After:**
  - `open_app("Calculator")` → `target_not_found` ⇒ **Launches UWP Calculator (`Microsoft.WindowsCalculator_8wekyb3d8bbwe!App`)** cleanly.
  - `open_app("Terminal")` / `1Password` → still **`blocked_window`**.
  - `open_app("NoSuchAppZzz999")` → truthful **`target_not_found`**.

### Task 2 — Application Launch Verification
- **Root cause:** `nikki-ctl.exe` truthfully returned `{"sent": true, "verified": false, "hwnd": 0}` for `Launch`, so `verifier.py` kept `app_open` at `Verdict.UNCERTAIN` (`requires_verification`) even when Notepad/Calculator/Paint actually opened.
- **Files changed:**
  - `nikki/agent/adapters.py`: added `_snapshot_windows_safe()`, `_window_matches_app()`, and `_verify_app_launch(driver, app_name, data, pre_windows, timeout_s=6.0, poll_s=0.25)` on the Rust `app_open` path. Snapshots windows pre-launch, polls boundedly for a newly created matching window (Win32 or UWP `ApplicationFrameWindow`) or a single-instance matching window promoted to foreground, and populates `verified=True, window_ready=True, hwnd, pid, window, evidence` **only** when observed. Otherwise remains strictly `verified=False, window_ready=False` (`Verdict.UNCERTAIN`).
- **Before → After:**
  - `app_open("Notepad")` launched PID `29416` but reported `uncertain` ⇒ **Reports `verified=True, window_ready=True, hwnd=..., pid=...` (`Verdict.VERIFIED`)** for `Notepad`, `Calculator`, and `Paint`.

### Task 3 — Desktop Intent Routing
- **Root cause:** In `nikki/agent/control.py`, `kind="desktop"` was unrecognized and fell through to `task_kind(goal)`, where phrases like `"tell me"` / `"how many"` matched `_RESEARCH_WORDS` while desktop verbs were missing from `_ACTION_WORDS`. In `nikki/agent/goals.py`, `_APP_NAMES` lacked `desktop windows` / `screen size` / `display resolution` / `monitors`.
- **Files changed:**
  - `nikki/agent/goals.py`: extended `_APP_NAMES` and `_APP_VERBS` (`desktop windows`, `screen size/resolution/info`, `display size/resolution`, `monitors`, `check/count/get/show`), and added `_INFO_QUESTION_RE` guard so informational questions (`"How to see all open windows on Windows 11?"`) remain `chat` rather than launching desktop automation.
  - `nikki/agent/control.py`: normalized `kind == "desktop"` to `domain="apps"` / `kind="interactive"` (preserving `APPS_PERMISSION` check through the normal Gateway), and made `task_kind(goal)` return `"interactive"` whenever `goals.parse(goal).domain in ("apps", "files")`.
- **Before → After:**
  - `"List the currently open desktop windows and tell me how many there are."` routed to web research (`9` web steps) ⇒ **Routed to `domain="apps"`, executed `list_windows()`, completed `verified`: `"I have listed the currently open windows. There are 10."`**.

### Task 4 — LLM Tool Selection & Repeated Failed Calls
- **Root cause:**
  1. `LOCAL_SCHEMAS["app_open"]` only said `"Open an application by name."`, failing to distinguish app launches from `open_editor_file` or warn against `.exe`.
  2. `dev_tools_server.py:open_editor_file` raised raw `ValueError`, which FastMCP converted into `UnexpectedToolError` (stripping the `"use app_open"` hint).
  3. `WindowsAdapter.call` treated any string starting with `<tool_output` as `ok=True`, so MCP errors were logged as `status="succeeded", verdict="verified"`.
  4. `task_runner.py` only stopped repeated loops at `_SAME_ACTION_LIMIT = 3` (regardless of failure).
- **Files changed:**
  - `nikki/agent/adapters.py`: enriched `LOCAL_SCHEMAS["app_open"]` description (Win32/UWP, display name, no `.exe`, never `open_editor_file`), and updated `WindowsAdapter.call` to flag MCP error payloads (`UnexpectedToolError`, `Error executing tool `, `is an app, not a file.`, `is_error="true"`) as `ok=False, error="failed"`.
  - `nikki/core/mcp/servers/dev_tools_server.py`: clarified `open_editor_file` docstring and introduced `_ToolValueError(ToolError, ValueError)` so MCP preserves the exact `"use app_open"` error message while staying compatible with `ValueError` callers/tests.
  - `nikki/agent/task_runner.py`: tracked `last_failed_key` / `failed_repeat_count` and blocked a **3rd** execution of the exact same failed `(tool, args)` *before* invoking it (escalating or stopping cleanly while preserving the 2-miss desktop vision recovery path).
- **Before → After:**
  - `open_editor_file("notepad.exe")` logged `succeeded/verified` and repeated twice ⇒ **Correctly flagged `failed/execution_failure`, surfaced hint, and never repeated**.

### Task 5 — Python/Native Foreground Compatibility
- **Root cause:** `nikki/agent/adapters.py:windows_in_reach` called `driver.observe("")` for unbound `clipboard_read`/`clipboard_write`, turning `no_foreground_window` into `Step.BLOCKED` (`sensitive_window`) before requests reached the G-03-decoupled Rust sidecar.
- **Files changed:**
  - `nikki/agent/adapters.py`: for `RustControlDriver`, when `name` is empty and `action.tool in ("clipboard_read", "clipboard_write")`, catches `AgentError("no_foreground_window")` and returns `[]` so the Rust sidecar enforces F-07 clipboard-owner checks directly (including hidden `CLIPBRDWNDCLASS` owners). Any foreground window (including blocked ones) is still returned to `window_guard`; any other error (e.g., `blocked_window`, timeout) still fails closed with `_unreadable_window()`. Target-required tools remain strict.
  - `nikki/agent/apps.py`: intentionally left unchanged to preserve the existing Python backend's foreground defense-in-depth checks.

---

## 2. Automated Test Results

| Command | Result | Notes |
| --- | --- | --- |
| `cmd.exe /c 'call "...\vcvars64.bat" >nul && cargo test --manifest-path native/Cargo.toml --workspace && cargo build --manifest-path native/Cargo.toml --release --bin nikki-ctl'` | **98 passed, 0 failed, 0 ignored** (release build exit `0`, `1m 11s`) | `nikki_browser`: 9, `nikki_ctl`: 48 (incl. `uwp_aumid_blocklist_*`, `hidden_clipboard_owner_*`, 4 `g03_*`), `nikki_desktop`: 13 (incl. `aumid_safety_and_registered_app_priority`), `nikki_uia`: 14, `nikki_vision`: 14. |
| `.venv\Scripts\python.exe -m pytest tests/test_agent_goals.py tests/test_native_action_bridge.py tests/test_dev_tools_server.py tests/test_security_remediation_py.py tests/test_agent_policy.py tests/test_agent_approvals.py tests/test_driver_contract.py tests/test_agent_apps.py tests/test_agent_task_runner.py -q` | **369 passed, 1 failed** (initial typo), then `test_native_action_bridge.py` **48 passed, 0 failed** (**370/370 total passed**) | Failure was a missing `tools=("open_editor_file",)` arg in the new unit test; all existing tests including vision-hint retry recovery passed. |
| `.venv\Scripts\python.exe -m ruff check nikki/agent/adapters.py nikki/agent/goals.py nikki/agent/control.py nikki/agent/task_runner.py nikki/core/mcp/servers/dev_tools_server.py tests/test_agent_goals.py tests/test_native_action_bridge.py` | **All checks passed** | Clean on all modified Python files. |

New tests added:
- Rust: `aumid_safety_and_registered_app_priority` (`nikki-desktop/src/lib.rs`), `uwp_aumid_blocklist_blocks_terminal_and_password_managers_and_allows_benign_apps` (`nikki-ctl/src/native_actions.rs`).
- Python: `test_desktop_routing_explicit_and_ambiguous_queries` (`tests/test_agent_goals.py`), `test_app_open_verification_async_uwp_single_instance_and_timeout`, `test_windows_in_reach_g03_clipboard_allows_no_fg_but_keeps_blocks`, `test_tool_selection_schema_and_mcp_error_detection` (`tests/test_native_action_bridge.py`).

---

## 3. Live Windows 11 Verification (Outside Sandbox)

Executed with `NIKKI_COMPUTER_BACKEND=native` and rebuilt `native\target\release\nikki-ctl.exe` (`AF26821419BA...`), live Ollama (`qwen2.5:7b-instruct`), and real `main.py` HTTP API (`/v1/health`, `/v1/tasks`, `/v1/approvals`).

### A. Adapter + Real `nikki-ctl.exe` Natural-Name Launches & Security (`task-362` & `task-367`)
| Test | Kind | Result | Evidence |
| --- | --- | --- | --- |
| `Notepad` launch + verify | Live Windows | **PASS** | `verified=True, window_ready=True, hwnd=1835858, pid=18748, verdict="verified"`. |
| `Calculator` (UWP/Store) launch + verify | Live Windows | **PASS** | `verified=True, window_ready=True, hwnd=3213602, pid=36916, verdict="verified"`. |
| `Paint` launch + verify | Live Windows | **PASS** | `verified=True, window_ready=True, hwnd=2230218, pid=38696, verdict="verified"`. |
| Blocked apps (`Terminal`, `Task Manager`, `Command Prompt`, `Windows PowerShell`) | Live Windows | **4/4 PASS** | All returned `blocked_window`. |
| Nonexistent app (`NoSuchAppZzz999`) | Live Windows | **PASS** | Truthful `target_not_found: No exact installed application match.` *(Note: initial probe `"NoSuchAppNikkiXYZ999"` returned `blocked_window` because it contained `"nikki"`, matching the self-protection blocklist.)* |

### B. Full Real `main.py` + Live Ollama (`qwen2.5:7b-instruct`) + HTTP API E2E

#### Initial Run (Before Tool-Selection & Recovery Fixes)
| Goal (`POST /v1/tasks`) | Routing | Approval | Steps & Outcome |
| --- | --- | --- | --- |
| `"List the currently open desktop windows and tell me how many there are."` | `domain="apps"` (NO web research) | None needed (read-only) | `list_windows()` → **`status="completed", verdict="verified"`**: `"I have listed the currently open windows. There are 10."` |
| `"Open Calculator"` | `domain="apps"` | `"Open Calculator?"` → approved (`200`) | `app_open(app=Calculator)` → **`status="completed", verdict="verified"`**: `"Launched 'Calculator' and observed window 'Calculator' (hwnd=1641406, pid=23368)."` |
| `"Open Notepad"` | `domain="apps"` | `"Perform mouse click on screen?"` → approved (`200`) | `open_editor_file("notepad.exe")` returned `failed/execution_failure` (not repeated), then `task_runner.py:2307` erroneously suggested `mouse_click(768, 432)` → ended honestly as `status="failed", verdict="uncertain"`. |

---

## 4. Follow-Up Fix: Tool Selection, Prompt Hygiene & Failed-Call Recovery

### Full-Path Root Causes Confirmed (`goals.parse → planner/LLM → tool selection → MCP → WindowsAdapter → results → Gateway → Native`)
1. **Unrelated `mouse_click` fallback poisoning (`nikki/agent/task_runner.py`):** The coordinate-fallback check fired on `last_failed_tool == "app_click" or action_misses >= 1`, so after `open_editor_file("notepad.exe")` failed it injected a `mouse_click(x, y)` hint into the LLM prompt.
2. **Error hint stripped by `results.py` (`nikki/agent/results.py`):** `Receipt.finish()` replaced failed `outcome.for_model` with `"The action failed. I couldn't confirm completion."`, erasing `open_editor_file`'s `"To start an app, use app_open."` guidance before the LLM saw it.
3. **Tool-set collision on pure desktop app goals (`nikki/agent/task_runner.py`):**
   - `open_editor_file` was offered alongside `app_open` even when the goal had zero file/code/path intent (so 7B Qwen picked `open_editor_file` for `"Open Notepad"`).
   - Once `open_editor_file` was removed, the first live re-run (`task-437`) exposed a **second** tool-scoping cause: all `overlay_*` drawing tools and `OVERLAY_RULE` were appended at the very end of every desktop prompt even when the user did not ask for visual guidance, causing `qwen2.5:7b-instruct` to call `overlay_text`/`overlay_pointer`/`overlay_arrow`/`overlay_style(enabled=False)` instead of `app_open`.
4. **System prompt lacked explicit disambiguation (`APPS_SYSTEM_PROMPT`):** Did not explicitly state to always use `app_open` (no `.exe`) and never use `open_editor_file` or `mouse_click` to launch apps.

### Changes Applied
- `nikki/agent/task_runner.py`:
  - Updated `APPS_SYSTEM_PROMPT` to explicitly require `app_open` with the natural display name (no `.exe` or path) and forbid `open_editor_file` / `mouse_click` for launching apps.
  - Added `_FILE_OPEN_INTENT_RE` and omitted `open_editor_file` from `_tools("apps")` when no file/path/dev intent is present (preserving `open_editor_file` for file-opening and dev goals).
  - Added `_DIRECT_DESKTOP_ACTION_RE` + `_should_offer_overlay(domain)` to omit `overlay_*` tools and `OVERLAY_RULE` on direct desktop action goals when `wants_guidance` is false (preserving `test_agent_milestones.py` guidance/non-action cases), and placed `OVERLAY_RULE` *before* the task prompt when active.
  - Restricted the `mouse_click` coordinate fallback strictly to `last_failed_tool in ("", "app_click")` (and `desktop_page` present when `action_misses >= 1`).
  - Added clean wrong-tool redirect messaging when `"use app_open"` appears in the failure output, while preserving the `failed_repeat_count >= 2` guard blocking a 3rd execution of an identical failed call.
- `nikki/agent/adapters.py`: returned structured `error="wrong_tool"` when MCP reports `"is an app, not a file."`.
- `nikki/agent/results.py`: preserved the redacted wrong-tool hint (`"That target is an application, not a file. To start an app, use app_open with its display name (no '.exe')."`) in `Receipt.summary` / `outcome.for_model` (mirroring the existing `_SEARCH_ERRORS` pattern).
- Tests added in `tests/test_agent_task_runner.py` and updated in `tests/test_native_action_bridge.py`.

### Follow-Up Regression Tests & Ruff
- `.venv\Scripts\python.exe -m pytest tests/test_agent_milestones.py tests/test_agent_overlay_tools.py tests/test_agent_task_runner.py tests/test_agent_goals.py tests/test_dev_tools_server.py tests/test_mcp_tool_errors.py tests/test_native_action_bridge.py tests/test_security_remediation_py.py tests/test_agent_policy.py tests/test_agent_approvals.py -q` → **378 passed, 0 failed**.
- `.venv\Scripts\python.exe -m ruff check nikki/agent/task_runner.py nikki/agent/adapters.py nikki/agent/results.py tests/test_agent_task_runner.py tests/test_native_action_bridge.py` → **All checks passed**.

### Final 4 Live `main.py` + HTTP API + Live Ollama (`qwen2.5:7b-instruct`) E2E Tests (`task-462`)
Zero mocking of LLM, approval, or native execution. Binary: `native\target\release\nikki-ctl.exe` (`AF26821419BA...`).

| # | Goal (`POST /v1/tasks`) | Approvals (`POST /v1/approvals`) | Tool Calls & Verdicts | Final Status |
| --- | --- | --- | --- | --- |
| 1 | `"Open Notepad."` | `"Open Notepad?"` → `200` | `app_open(app=Notepad)` → **`verified`** (`hwnd=198790, pid=2012`); `diagnose_terminal_error()` → `verified` *(harmless extra read-only call)* | **`completed / verified`** (`"Notepad is open and ready for use."`) |
| 2 | `"Open Calculator."` | `"Open Calculator?"` → `200`; `"Switch to Calculator?"` → `200` | `app_open(app=Calculator)` → **`verified`** (`hwnd=460934, pid=17096`); `app_focus(app=Calculator)` → **`verified`** (`"Window focused."`) | **`completed / verified`** (`"Calculator has been opened and is focused."`) |
| 3 | `"Open Paint."` | `"Open Paint?"` → `200`; `"Switch to Paint?"` → `200` | `app_open(app=Paint)` → **`verified`** (`"Untitled - Paint"`, `hwnd=329908, pid=16160`); `app_focus(app=Paint)` → **`verified`** (`"Window focused."`) | **`completed / verified`** (`"Paint has been opened and is ready for use."`) |
| 4 | `"Open Notepad and type Hello Nikki."` | `"Open Notepad?"` → `200`; `"Send keys 'Hello Nikki' to Notepad?"` → `200` | `app_open(app=Notepad)` → **`verified`** (`hwnd=395340, pid=4164`); `app_send_keys(window=Notepad, text=<11 chars>)` → **`uncertain`** (`"Native action sent; application outcome requires observation."`) | **`failed / uncertain`** *(honest G-02 refusal to claim unverified typing)* |

*Cleanup:* `0` `open_editor_file` calls, `0` `overlay_*` calls, `0` `mouse_click` calls, `0` duplicate failed calls, all spawned windows closed, **`0` orphan `nikki-ctl.exe` processes**.  
*Intermediate live run (`task-437`) honestly noted:* after removing `open_editor_file` and before scoping `overlay_*`, `"Open Calculator."` passed via `overlay_text` + `app_open` while `"Open Notepad."`, `"Open Paint."`, and `"Open Notepad and type Hello Nikki."` stopped honestly after drawing overlays (`"I kept drawing on the screen instead of doing the task, so I stopped."`).

---

## 5. Remaining Limitations

1. **`app_send_keys` post-delivery verification:** `nikki-ctl.exe` truthfully reports `{"sent": true, "verified": false}` for raw keyboard delivery, so `"Open Notepad and type Hello Nikki."` launches Notepad (`verified`) and delivers the keys, but honestly stops with `uncertain` / `requires_verification` rather than claiming the text appeared without reading it back (G-02).
2. **Extra harmless read-only call on 7B Qwen:** On `"Open Notepad."` (`task-462`), `qwen2.5:7b-instruct` called `diagnose_terminal_error()` once after `app_open("Notepad")` succeeded. `dev_tools` read-only MCP tools (`diagnose_terminal_error`, `get_git_status`) are still offered alongside desktop apps when `NIKKI_DEV_TOOLS=true`.
3. **`app_open` exact display-name matching:** Matches `AppCatalog` display names (`"Notepad"`, `"Calculator"`, `"Paint"`), intentionally rejecting `.exe` / path inputs.
4. **Python backend foreground checks:** `nikki/agent/apps.py` keeps foreground checks for the default `python` backend as defense-in-depth.
5. **Release-ops items (out of scope):** Authenticode signing, bundled upstream license texts, `NIKKI_BUNDLE_CTL=1`, F-17 legacy cleanup, Git commits, and flipping the default backend from `python` to `native`.
