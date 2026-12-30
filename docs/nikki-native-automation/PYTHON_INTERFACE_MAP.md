# Python Interface & IPC v1 Map — Nikki Native Automation

> **Scope:** Read-only Phase 1 Architecture & Capability Audit of Nikki's Python automation stack, driver seam, execution/security pipeline, legacy duplicate paths, and stdio JSON-lines IPC v1 contract with `native/nikki-ctl`.
>
> **Boundaries:** Nikki's Python AI, memory, voice, and gateway architecture remain unchanged. Phase 7 release docs (`docs/nikki-phase-7/`) are untouched. No source files, Cargo manifests, or existing docs were modified by this audit.

---

## 1. Driver Seam & Backend Selection (`nikki/agent/drivers/`)

### 1.1 `ComputerDriver` Contract (`nikki/agent/drivers/base.py`)

`ComputerDriver` (`nikki/agent/drivers/base.py:34-95`) is the platform ABC beneath `WindowsAdapter`. `DRIVER_OPERATIONS` (`base.py:97-100`) collects all **18 abstract methods**:

| # | Method | Signature | Returns | `WindowsDriver` | `RustControlDriver` | `LinuxDriver` / `MacOSDriver` |
|---:|---|---|---|---|---|---|
| 1 | `observe` | `(window="", screenshot=False)` | `Observation` | `apps.app_snapshot` + optional `apps.app_screenshot` (`windows.py:63-75`) | IPC `observe` (`max_nodes=60` hardcoded) + optional `native_action(screenshot)` (`rust_ctl.py:932-960`) | Raises `NotSupported` (`stubs.py:12-33`) |
| 2 | `list_windows` | `()` (Rust adds `limit=50`) | `dict` | `apps.list_windows()` (`windows.py:77-78`) | IPC `list_windows` (`rust_ctl.py:962-968`) | `NotSupported` |
| 3 | `focus` | `(app)` | `dict` | `apps.focus_app(app)` (`windows.py:80-81`) | `_native(app, "focus")` (`rust_ctl.py:1250-1251`) | `NotSupported` |
| 4 | `click_control` | `(window, control)` | `dict` | `apps.app_click(window, control)` (`windows.py:83-84`) | `observe` + `invoke_control` (`rust_ctl.py:1253-1259`) | `NotSupported` |
| 5 | `click_point` | `(x, y, *, button="left", clicks=1, window="")` (Rust adds `expected_hwnd`, `expected_pid`) | `dict` | `apps.mouse_click(...)` (`windows.py:86-87`) | `_native(..., "click", ...)` — **rejects `"middle"` button** (`rust_ctl.py:347-348, 1261-1280`) | `NotSupported` |
| 6 | `type_into` | `(window, control, text, replace=False)` | `dict` | `apps.app_type(...)` (`windows.py:89-93`) | `observe` + IPC `set_value` (`rust_ctl.py:1153-1185`) | `NotSupported` |
| 7 | `send_keys` | `(window, text, press_enter=False)` | `dict` | `apps.app_send_keys(...)` (`windows.py:95-99`) | `_native(window, "type", ...)` (`rust_ctl.py:1282-1283`) | `NotSupported` |
| 8 | `hotkey` | `(window, keys)` | `dict` | `apps.app_hotkey(window, keys)` (`windows.py:101-102`) | `_native(window, "hotkey", ...)` (`rust_ctl.py:1285-1288`) | `NotSupported` |
| 9 | `scroll` | `(x, y, delta, window="")` (Rust adds `expected_hwnd`, `expected_pid`) | `dict` | `apps.mouse_scroll(...)` (`windows.py:104-105`) | `_native(..., "scroll", ...)` (`rust_ctl.py:1290-1308`) | `NotSupported` |
| 10 | `drag` | `(x1, y1, x2, y2, window="")` (Rust adds `expected_hwnd`, `expected_pid`) | `dict` | `apps.mouse_drag(...)` (`windows.py:107-108`) | `_native(..., "drag", ...)` (`rust_ctl.py:1310-1330`) | `NotSupported` |
| 11 | `move` | `(x, y, window="")` (Rust adds `expected_hwnd`, `expected_pid`) | `dict` | `apps.mouse_move(...)` (`windows.py:110-111`) | `_native(..., "move", ...)` (`rust_ctl.py:1332-1348`) | `NotSupported` |
| 12 | `wait` | `(window, timeout_s=10.0)` | `dict` | `apps.app_wait(...)` (`windows.py:113-114`) | Poll loop over `_resolve_hwnd` + `observe(max_nodes=1)` (`rust_ctl.py:1350-1366`) | `NotSupported` |
| 13 | `open_app` | `(app)` (Rust adds `*, approved_dev_admin=False`) | `dict` | `apps.open_app(app)` (`windows.py:116-117`) | `_native("", "launch", ...)` (`rust_ctl.py:1368-1371`) | `NotSupported` |
| 14 | `close_app` | `(app)` | `dict` | `apps.close_app(app)` (`windows.py:119-120`) | `_native(app, "manage", action="close")` (`rust_ctl.py:1373-1374`) | `NotSupported` |
| 15 | `manage_window` | `(app, action, side="")` | `dict` | `apps.window_manage(...)` (`windows.py:122-123`) | `_native(app, "manage", action=act)`; raises `NotSupported` only when `side` is set and `(act, side) != ("snap", "left"|"right")` (`rust_ctl.py:1376-1385`) | `NotSupported` |
| 16 | `screen_info` | `()` | `dict` | `apps.screen_info()` (`windows.py:125-126`) | `_native("", "screen_info")` (`rust_ctl.py:1387-1388`) | `NotSupported` |
| 17 | `clipboard_read` | `()` | `dict` | `apps.clipboard_read()` (`windows.py:128-129`) | `_native("", "clipboard_read")` (`rust_ctl.py:1443-1444`) | `NotSupported` |
| 18 | `clipboard_write` | `(text)` | `dict` | `apps.clipboard_write(text)` (`windows.py:131-132`) | `_native("", "clipboard_write", text=text)` (`rust_ctl.py:1446-1447`) | `NotSupported` |

**Stale docstring notice:** `nikki/agent/drivers/rust_ctl.py:22` states *"All other `ComputerDriver` mutating action methods explicitly raise `NotSupported`"*. That is **no longer true** — `RustControlDriver` implements all 18 `DRIVER_OPERATIONS` (asserted at `rust_ctl.py:1455`), and only raises `NotSupported` for invalid `manage_window(..., side=...)` combinations (`rust_ctl.py:1384`).

### 1.2 Extra Methods & Parity Matrix (`WindowsDriver` vs `RustControlDriver`)

| Method / Property | `WindowsDriver` | `RustControlDriver` | Notes |
|---|---|---|---|
| `adaptive_scene(process)` | Implemented (`windows.py:20-41`) | **Missing** | Used by `nuace`/Paint adaptive workflows |
| `check_target(window, hwnd, points)` | Implemented (`windows.py:44-61`) | **Missing** | Dual-endpoint hit-test on drawing surfaces |
| `ping(timeout_s=None)` | Absent | Implemented (`rust_ctl.py:912-913`) | Sidecar health probe |
| `query_controls(window="", *, roles, name_hint, limit=30)` | Absent | Implemented (`rust_ctl.py:969-982`) | IPC `query_controls` |
| `query_focused()` | Absent | Implemented (`rust_ctl.py:984-985`) | IPC `query_focused` |
| `list_browser_tabs(window="")` | Absent | Implemented (`rust_ctl.py:987-989`) | IPC `list_browser_tabs` |
| `activate_browser_tab(window, query)` | Absent | Implemented (`rust_ctl.py:991-998`) | IPC `activate_browser_tab` |
| `verify_target(...)` | Absent | Implemented (`rust_ctl.py:1000-1014`) | IPC `verify_target` |
| `invoke_control(...)` | Absent | Implemented (`rust_ctl.py:1016-1030`) | IPC `invoke_control` |
| `toggle_control(...)` | Absent | Implemented (`rust_ctl.py:1032-1046`) | IPC `toggle` |
| `select_control(...)` | Absent | Implemented (`rust_ctl.py:1048-1062`) | IPC `select` |
| `expand_control(..., expand=True)` | Absent | Implemented (`rust_ctl.py:1064-1080`) | IPC `expand` |
| `focus_control(...)` | Absent | Implemented (`rust_ctl.py:1082-1096`) | IPC `focus` |
| `scroll_control(element_id, direction, ...)` | Absent | Implemented (`rust_ctl.py:1098-1114`) | IPC `scroll` (UIA ScrollPattern — unused by `ComputerDriver.scroll`) |
| `cv_wait_transition(timeout_ms, settle_ms)` | Absent | Implemented (`rust_ctl.py:1187-1194`) | IPC `cv_wait_transition` |
| `stop_release_inputs(timeout_s=1.0)` | Absent | Implemented (`rust_ctl.py:1196-1203`) | Fast-path cancel + emergency release |
| `shutdown()` / `close()` | Absent | Implemented (`rust_ctl.py:1205-1209`) | Calls `client.close()` |
| `wait_for_control(window, control, ...)` | Absent | Implemented (`rust_ctl.py:1390-1421`) | Polls `query_controls` |
| `diff_observations(before, after)` | Absent | Static method (`rust_ctl.py:1423-1441`) | Structural diff on `(id, role, name, rect)` |
| `screenshot(window="")` | Absent | Implemented (`rust_ctl.py:1449-1450`) | `_native(window, "screenshot")` |
| `desired_state` (`inspect_state` / state-set) | Via `apps.app_control_state` (`adapters.py:674-679`) | **Explicitly refused** (`adapters.py:667-673, 1013-1014`) | Needs definite before/after UIA state API |
| `read_control` (raw field text) | Via `ui_automation.read_control` (`ui_intents.py:294`) | **Explicitly refused** (`ui_intents.py:288-293`) | Privacy-hardened sidecar omits raw values |

### 1.3 Default Backend Selection (`nikki/agent/drivers/__init__.py`)

- Env var: `NIKKI_COMPUTER_BACKEND` (`__init__.py:9`).
- `_default_windows_backend()` unconditionally returns `"python"` (`__init__.py:13-14`).
- `selected_backend()` (`__init__.py:17-24`) returns `"python"` when unset/empty, accepts only `"python"` or `"native"`, and raises `ValueError` otherwise.
- `make_driver()` (`__init__.py:27-44`): on Windows `"native"` returns `RustControlDriver()` and `"python"` returns `WindowsDriver()`; on `darwin` returns `MacOSDriver()`; otherwise `LinuxDriver()`.
- Singleton caching: `get_driver()` / `set_driver()` / `reset_driver()` (`__init__.py:47-68`). `reset_driver()` calls `prev.shutdown()` best-effort before clearing `_driver`.
- Binary resolution: `default_sidecar_path()` (`rust_ctl.py:113-129`) checks in order:
  1. `NIKKI_CTL_PATH` env override (`rust_ctl.py:52, 115-117`)
  2. PyInstaller frozen bundle `<_MEIPASS>/nikki-ctl.exe` (`rust_ctl.py:118-122`)
  3. `native/nikki-ctl/target/release/nikki-ctl.exe` (`rust_ctl.py:124-126`)
  4. `native/nikki-ctl/target/debug/nikki-ctl.exe` (`rust_ctl.py:127-129`)
  - No automatic build, no silent fallback to `WindowsDriver` when absent (`sidecar_missing` raised at `rust_ctl.py:612-617`).

### 1.4 Sidecar Lifecycle & Error/Timeout Handling (`rust_ctl.py`)

- **Spawn (`RustControlClient.start`, `rust_ctl.py:608-661`):**
  - Launches `[exe_path, "--exclude-pid", str(exclude_pid)]` (`rust_ctl.py:605-606`) with `stdin/stdout/stderr=PIPE`, UTF-8 text mode, `bufsize=1`, `env=child_env(nikki_settings=False)`, `creationflags=_CREATE_NO_WINDOW` (`0x0800_0000`) on Windows.
  - Creates `_KillOnCloseJob` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `rust_ctl.py:132-216`) and calls `job.assign(proc)` (`rust_ctl.py:637-638`) so OS kills sidecar if Python exits abruptly.
  - Starts daemon threads `nikki-ctl-stdout` (`_stdout_loop`) and `nikki-ctl-stderr` (`_stderr_loop`, keeps last 40 lines truncated to 400 chars).
  - Registers `atexit.register(self.close)` once per client instance (`rust_ctl.py:657-659`).
  - Increments `self.restart_epoch` (`rust_ctl.py:661`) — used by `WindowsAdapter._sync_driver_epoch()` (`adapters.py:546-553`) and `wait`/`wait_for_control` (`rust_ctl.py:1355, 1364, 1405, 1418`) to invalidate stale element caches across restarts.
- **Emergency stop (`stop_release_inputs`, `rust_ctl.py:1196-1203`):**
  - Returns no-op dict if not running. Otherwise sends fast-path `stop_release_inputs` with `auto_start=False`; on `AgentError`, calls `terminate_force()`.
  - Triggered by `TaskRunner.pause()` (`task_runner.py:1166`), `TaskRunner.cancel()` (`task_runner.py:1182`), `RustControlClient.call()` timeout (`rust_ctl.py:795-797`), and `call_async()` `CancelledError` (`rust_ctl.py:820-827`).
- **Shutdown (`close` / `terminate_force`, `rust_ctl.py:830-874`):**
  - `close()` sends fast-path `shutdown` (`timeout_s=0.5`, `auto_start=False`), waits `SHUTDOWN_WAIT_S = 1.0`, then calls `terminate_force()`.
  - `terminate_force()` acquires `_lifecycle_lock`, calls `proc.terminate()` (wait `0.5s`) -> `proc.kill()` (wait `0.5s`), closes all pipes, closes `_KillOnCloseJob` handle, and fails all pending callers with `AgentError("sidecar_stopped", ...)`.
- **Timeout & protocol error handling (`rust_ctl.py:681-810`):**
  - Requests wait on per-call `threading.Event` keyed by UUID hex `id` (`rust_ctl.py:762, 775-790`).
  - Effective timeout clamped to `[MIN_TIMEOUT_S=0.1, MAX_TIMEOUT_S=10.0]` (`rust_ctl.py:55-56, 754`); for `cv_wait_transition`, auto-expanded to `max(default, (timeout_ms + settle_ms + 500) / 1000.0)` (`rust_ctl.py:749-751`).
  - On timeout, removes pending entry, sends `stop_release_inputs` (`timeout_s=0.5`, `auto_start=False`) so uncertain mutations are never retried blindly, falls back to `terminate_force()`, then raises `AgentError("sidecar_timeout", ...)`.
  - On EOF/crash/malformed JSON/missing `id`/oversized line, `_stdout_loop` fails all pending entries with `sidecar_crashed` or `sidecar_protocol_error`.

---

## 2. End-to-End Execution Pipeline

```mermaid
flowchart TD
    AI["Nikki AI / TaskRunner\n(task_runner.py)"] -->|"ActionRequest"| GW["Execution Gateway\n(gateway.py:run_action)"]
    GW --> AUTH["authorize(spec)\n(tool_registry + permissions)"]
    AUTH -->|"ok"| WG1["Pre-check window_guard\n(first_blocked, block_private=True)"]
    WG1 --> INSP["Target inspection\n(adapter.inspect / inspect_click / inspect_state)"]
    INSP --> POL["Policy classify + _raise_only\n(policy.py + policy_file.py)"]
    POL --> PRE["Preflight foreground check\n(TaskRunner._preflight_sensitive_window)"]
    PRE -->|"needs_approval"| BRK["ApprovalBroker\n(120s TTL, action_hash, voice/dialog)"]
    BRK --> RECHK["Re-authorize + Re-check window_guard\n+ Re-inspect + verify_control_target\n+ broker.consume()"]
    PRE -->|"auto-allowed"| RES["results.execute\n(store.reserve_event dedup)"]
    RECHK --> RES
    RES -->|"invoke"| ADP["Adapter\n(WindowsAdapter / UserBrowserAdapter / BrowserAdapter)"]
    ADP -->|"rust"| RCTL["RustControlDriver -> nikki-ctl.exe\n(JSON-lines stdio IPC v1)"]
    ADP -->|"python"| PYW["WindowsDriver -> apps.py\n(ui_automation / win32_windows / pyautogui)"]
    RCTL --> VER["Verifier.step + results.complete\n(receipt + store.finish_event)"]
    PYW --> VER

    subgraph LEGACY["Bypass Paths (Not Through Gateway)"]
        WC["window_controller.py\n(direct Rust/pyautogui/webbrowser)"]
        UIINT["ui_intents.py\n(confirm_voice + title-only pin)"]
        WEBA["web_actions.py\n(direct drv.hotkey / pyautogui)"]
    end
```

### 2.1 Stage-by-Stage Flow (`nikki/agent/`)

1. **`TaskRunner` (`task_runner.py`)**:
   - `_dispatch()` (`task_runner.py:1945-1951`) wraps every model/adaptive action into `ActionRequest(tool, args, "agent", task_id=...)` and calls `gateway.run_action(...)`.
   - `_shared_adapters()` (`task_runner.py:2838-2854`) registers `"browser"`, `"windows"`, optional `"user_browser"`, and optional `"overlay"`. **BUG:** line 2847 checks `user_browser.enabled()`, which is `mode() == "extension"` (`user_browser.py:104-106`), so **`NIKKI_USER_BROWSER=uia` is never registered by `shared()`!**
   - `_emergency_stop_driver()` (`task_runner.py:1142-1159`) calls `driver.stop_release_inputs()` on `pause()`/`cancel()`, falling back to `driver.client.terminate_force()`.
   - Adaptive Paint path (`_adaptive_step`, `task_runner.py:1953-2013`) goes through `_dispatch()` -> `gateway.run_action()`.
2. **Gateway (`gateway.py:run_action`, L178-439)**:
   - Resolves single owner adapter (`resolve()`, L129-135).
   - `authorize(spec)` (L65-91, called L199) checks `tool_registry.PERMISSIONS` and `permissions.is_granted` (plus `network_lookup` for online search tools).
   - Determines `guarded` (L209-211): `is_uia_browser` when `tool.startswith("mybrowser_")` and `_user_browser_mode() == "uia"`, else `tool.startswith(("mouse_", "app_", "window_", "clipboard_"))` or `bool(args.get("window"))`.
   - First `window_guard` check (`_blocked_window`, L142-153, L213-227) calls `adapter.windows_in_reach(action)` -> `window_guard.first_blocked(..., block_private=True)` (`window_guard.py:269-275`). Note `app_open` is exempt from `blocked_window` here (L214).
   - Target binding & inspection (L231-269):
     - `rust_pointer_tool` (`app_scroll`, `mouse_move`, `mouse_drag`, `mouse_scroll` when `driver.name == "rust"`, L234-237) + `adapter.point_tools` (`mouse_click`, `mouse_double_click`, `mouse_right_click`, `mouse_triple_click`) bind `action.point_target` via `adapter.inspect_click(args)`.
     - `state_tool` (`app_click` with `"desired_state"` in `args`, L244) calls `adapter.inspect_state(args)` -> explicitly returns `not_supported` on Rust (`adapters.py:667-673`).
   - Policy classification (L272-275): `policy.classify(...)` + `_raise_only(...)` (L165-175), which can only **tighten** (enforces `tier == "forbidden"` and `bundled_provider()` for MCP tools).
   - Preflight check (L285-295): exempts `app_open`, `app_focus`, `list_windows`, `window_manage` (L26). For `is_uia_browser`, also blocks `category == "private_browsing"`.
   - Approval flow (`ApprovalBroker`, `gateway.py:297-382`):
     - `action_hash()` (`approvals.py:166-173`) hashes `adapter`, `tool`, `args`, `origin`, and `element_fingerprint(element)` (`approvals.py:72-82`, which includes `hwnd`, `pid`, `rect`, `runtime_id`, `automation_id`, `title`, `state`, `states` for `desktop_control` and `hwnd`, `pid`, `rect`, `class_name`, `process` for `window`).
     - TTL is `APPROVAL_TTL_S = 120.0` (`approvals.py:26`). `tier == "high"` (used for `app_open` dev/admin apps: `policy.py:685-693`) requires `via in ("voice", "dialog")` (`approvals.py:242-254`).
     - After approval, gateway **re-runs** `authorize(spec)`, `blocked_window()`, `inspect_target()`, `adapter.verify_control_target(action, element)` (L333-367 — returns `Step.CHANGED` on `stale`/`not_cached`, `Step.BLOCKED` on `protected`), and `broker.consume()` (L370).
   - Consumed approval proof is stored in `_ACTIVE_APPROVAL` `ContextVar` (`gateway.py:29-46, 388-406`), read by `adapters.py:976-983` to set `approved_dev_admin=True` strictly for the 4 allowlisted dev/admin tools.
3. **Policy & Policy File (`policy.py`, `policy_file.py`)**:
   - `AgentPolicy` (`policy_file.py:48-82`) loads `data/automation_policy.json` (defaults: `fill_needs_approval=False`, `click_needs_approval=False`, `download="approval"`, `desktop_needs_approval=True`, 25 `DEFAULT_LAUNCH_APPS`). Can only tighten except `download` and `desktop_needs_approval`.
   - `policy.py` launch tiers: `_SENSITIVE_LAUNCH_APPS` (`policy.py:56-91`) -> forbidden; `_APPROVAL_GATED_LAUNCH_APPS` (`policy.py:43-54`: `taskmgr`, `cmd`, `wt`/`windowsterminal`, `git bash`/`bash`) -> `tier="high"` approval.
   - `policy.py:384` allows `"middle"` mouse button in `_MOUSE_BUTTONS` — mismatches `nikki-ctl`!
   - `policy.py:829-858` `_user_browser()` in `uia` mode allows ONLY `mybrowser_tabs` with `action` in `("list", "select")`, both requiring approval (`mybrowser_tabs_list_uia` / `mybrowser_tabs_select_uia`).
4. **Window Guard (`window_guard.py`)**:
   - Hard-blocks: `ui_policy.BLOCKED_PROCESSES` (`consent`, `logonui`, `credentialuibroker`, `lockapp`), `_ADMIN_BLOCKED_STEMS` (`taskmgr`, `regedit`, `mmc`, `secpol`, `gpedit`), `_PROTECTED_CLASSES` (`Credential Dialog Xaml Host`), `_PASSWORD_MANAGER_STEMS` (12 stems), `_SYSTEM_TITLE_RE`, `_PASSWORD_TITLE_RE`, empty/unreadable process (`unverified()` fail-closed).
   - Self PID (`os.getpid()`) returns `category="self", blocked=False` in `classify_window()` (`window_guard.py:119-120`), while `ui_policy.check()` (`ui_policy.py:178-179`) and `policy._mouse_decision()` (`policy.py:439-440`) hard-block self PID.
   - `private_browsing` (`tor`, incognito/inprivate/private markers) is `blocked=False` by default, `blocked=True` when `block_private=True` (`first_blocked` and `is_uia_browser_blocked` always pass `block_private=True`).
   - `secret_editor` (`.env`, `secrets.*`, `id_rsa`, `.pem`/`.key`/etc.) and `banking_auth` regex matches return `sensitive=True, blocked=False`.
5. **Adapters (`adapters.py`, `user_browser.py`)**:
   - `WindowsAdapter._local()` (`adapters.py:922-1351`) dispatches desktop tools to `get_driver()`.
   - When `driver.name == "rust"`:
     - `app_open` (`adapters.py:972-987`): passes `approved_dev_admin=True` iff `gateway.active_approval_for(action)` and `policy._is_approval_gated_launch_app(app_name)`.
     - `app_controls` (`adapters.py:1001-1008`): calls `driver.query_controls(win)`.
     - `app_click` (`adapters.py:1011-1025`): refuses `desired_state`; uses cached `_find_observed_node` + `invoke_control`, **silently falls through** to `driver.click_control` (re-observe) if not cached!
     - `app_type` (`adapters.py:1027-1055`): uses cached `_find_observed_node` + **direct `driver.client.call("set_value", ...)`**, silently falls through to `driver.type_into` if not cached!
     - `app_wait` (`adapters.py:1143-1166`): calls `driver.cv_wait_transition` (ignores `window` arg!).
     - Pointer tools (`click_point`, `scroll`, `drag`, `move`, `adapters.py:1118-1315`): pass `expected_hwnd` and `expected_pid` from `action.point_target`.
     - Non-pointer native tools (`focus`, `close_app`, `manage_window`, `hotkey`, `send_keys`, `screenshot`): do **NOT** pass `expected_hwnd`/`expected_pid`.
   - `UserBrowserAdapter` (`user_browser.py:354-731`):
     - Strict explicit separation between `NIKKI_USER_BROWSER=extension` (Playwright MCP `@playwright/mcp@0.0.86`, L24) and `uia` (tab strip only via `RustControlDriver`).
     - In `uia` mode, `_call_uia()` (L422-502) refuses every tool except `mybrowser_tabs(action="list"|"select")`, requires `driver.name == "rust"` and `driver.available`, runs `window_guard.first_blocked`, and masks tab titles via `approvals.mask_value(..., "tab_title")`.
6. **Execution Receipts & Verifier (`results.py`, `verifier.py`)**:
   - `results.execute()` (`results.py:130-161`) enforces idempotent reservation via `store.reserve_event(event_id, guarded)` (blocks duplicate execution of `COMMITTING` and `DESKTOP_EFFECTS`).
   - `results.complete()` (`results.py:164-184`) runs `verifier.step()`, redacts `evidence` via `redact_text()[:300]`, updates `lifecycle`, finishes DB event, and emits `action_result`.
   - `Verifier._local_adapter()` (`verifier.py:319-336`) requires `data.get("verified") is True` for `DESKTOP_EFFECTS` — because `native_actions.rs:1179-1180` returns `{"sent": true, "verified": false}` for most native actions (click, move, scroll, drag, type, hotkey, focus, manage, launch), **every Rust `native_action` desktop effect is marked `Verdict.UNCERTAIN` (`requires_verification`)**, causing `TaskRunner` (`task_runner.py:2656-2666`) to **fail/halt the task immediately after one native action**.

---

## 3. Reusable Nikki-Owned Logic vs Legacy Duplicate Paths

| Module | Role | Classification | Key Evidence & Notes |
|---|---|---|---|
| `nikki/agent/window_guard.py` | Sensitive/private/blocked window classifier | **REUSE (Python authority)** | Canonical Python policy; keep in sync with Rust `protocol.rs` via shared test fixture |
| `nikki/automation/ui_policy.py` | Process allowlist, destructive control check, `for_model()` redaction | **REUSE (Python authority)** | `BLOCKED_PROCESSES`, `BROWSERS`, `is_destructive()`, `scrub_text()`, `for_model()` (`ui_policy.py:32-34, 198-269`) |
| `nikki/agent/gateway.py`, `approvals.py`, `policy.py`, `policy_file.py`, `results.py`, `verifier.py` | Single execution/approval/receipt/verification pipeline | **REUSE (unchanged core)** | Roadmap explicitly keeps gateway/policy/approval architecture intact |
| `nikki/perception/win32_windows.py` | Win32 `EnumWindows`, `ApplicationFrameHost` child unwrapping, DWM `visible_rect`, `_cloaked`, `window_at_point`, window focus/close/min/max/restore/snap | **DUPLICATE / LEGACY BACKEND** | Keep for `WindowsDriver` & non-native fallback + `window_guard` lookup; Rust sidecar replaces runtime manipulation on `native` backend. Note `win32_windows.py:139-165` handles UWP `ApplicationFrameHost` -> `CoreWindow` unwrapping (must be replicated in Rust `nikki-uia` / `nikki-desktop`). |
| `nikki/automation/ui_automation.py` | Dedicated COM helper thread (`nikki-uia`), tree walk, menu search, `control_state`, `point_target`, `text_selection`, `type_into_control`, `click_control`, `read_control` | **LEGACY DUPLICATE (to supersede for `native`)** | Contains valuable battle-tested domain rules (Chromium warmup `_CHROMIUM_WARMUP_S=1.5`, Explorer nested-duplicate filter, window-chrome refusal, menu-bar search excluding System menu, modal detection, Win32 `EM_GETSEL` fallback) — port those *behaviors* cleanly into `nikki-uia`. |
| `nikki/automation/window_controller.py` | Voice/direct window & browser controls | **LEGACY DUPLICATE + GATEWAY BYPASS** | Partially routes to `_rust_driver()` (`window_controller.py:36-47`), but: (a) **bypasses `gateway`/`ApprovalBroker`/`Verifier`**, (b) duplicates raw `uiautomation` tab walks (`L371-405, 600-630`), (c) uses `pyautogui` fallbacks (`L409-415, 444-456, 474-480, 496-502, 536-544, 560-566, 583-595, 667-731`), (d) uses `webbrowser.open()` fallbacks (`L439-441, 516-518`), (e) spawns VS Code/Notepad directly via `subprocess.Popen` (`L326-341`). |
| `nikki/automation/ui_intents.py` | Voice intents (`UI_LIST_CONTROLS`, `UI_READ_CONTROL`, `UI_CLICK_CONTROL`, `UI_TYPE_INTO`, `UI_REPORT`) | **LEGACY DUPLICATE + SEPARATE CONFIRMATION** | Uses `REGISTRY` + `confirm_voice` (not `ApprovalBroker`). Pins only `(hwnd, title)` (`L119-121, 192-206`), not `pid` or `runtime_id`. Hardcodes `not_supported` for `UI_READ_CONTROL` on Rust (`L288-293`). |
| `nikki/automation/web_actions.py` | Legacy Playwright voice flows (YouTube, Meet, Google Books, browsing) | **LEGACY DUPLICATE** | Separate from `BrowserAdapter` MCP server. `browse_scroll()` (`L390-406`) calls `drv.hotkey` directly without gateway/approval when no page is open, falling back to `pyautogui.scroll`. `browse_back`/`browse_forward` (`L474-510`) call `window_controller` directly. |
| `nikki/perception/proactive_vision.py` | Screen capture + `_protected_visible()` fail-closed check + dhash monitor + OCR fallback | **REUSE (higher-level vision orchestration)** | Encodes `_protected_visible()` (`L89-108`) across ALL visible non-minimized non-cloaked windows and `analyze_screen()` (`L147-212`). Coordinate/capture primitives should move to `nikki-vision`, while LLM/ambient orchestration stays in Python. |
| `nikki/agent/apps.py` | `WindowsDriver` implementation + `package_install` + `app_inspect` OCR + `app_snapshot` (`desktop_scene`) + `clipboard_*` | **HYBRID (legacy driver + reusable `package_install`)** | `package_install` (`L1471-1614`) has strict allowlist/validation and stays in Python. Desktop/window/UIA/clipboard paths duplicate `nikki-ctl`. |

---

## 4. Complete Stdio JSON-Lines IPC v1 Contract (`rust_ctl.py` <-> `native/nikki-ctl`)

### 4.1 Envelope & Transport Limits

- **Protocol version:** `"1"` (`rust_ctl.py:50`, `protocol.rs:32`).
- **Framing:** One UTF-8 JSON object per `\n`-terminated line on stdin/stdout; stderr reserved for diagnostics.
- **Request envelope:** `{"id": "<ascii-graphic 1..128>", "op": "<op>", "args": {...}, "timeout_ms": <100..10000>}` (`rust_ctl.py:763-772`, `protocol.rs:251-265, 1018-1047`).
- **Success response:** `{"id": "<id>", "ok": true, "protocol_version": "1", "result": {...}}` (`protocol.rs:280-291`).
- **Error response:** `{"id": "<id|null>", "ok": false, "protocol_version": "1", "error": {"code": "...", "message": "..."}}` (`protocol.rs:293-303`).
- **Limits:**

| Constant | Python (`rust_ctl.py`) | Rust (`protocol.rs` / `native_actions.rs`) | Match? |
|---|---:|---:|---|
| `MAX_LINE_BYTES` | `65_536` (`L57`) | `65_536` (`protocol.rs:33`) | **BUG:** Python `stream.readline(MAX_LINE_BYTES + 1)` (`L691`) counts **chars**, not bytes |
| `MIN_TIMEOUT_S/MS` / `MAX_TIMEOUT_S/MS` | `0.1s` / `10.0s` (`L55-56`) | `100ms` / `10_000ms` (`protocol.rs:36-37`) | Exact |
| `DEFAULT_TIMEOUT_S/MS` | `2.5s` (`L54`) | `2_500ms` (`protocol.rs:35`) | Exact |
| `MAX_NODES_CAP` | `200` (`L58`) | `200` (`protocol.rs:39`) | Exact |
| `MAX_WINDOWS_CAP` | `100` (`L59`) | `100` (`protocol.rs:41`) | Exact |
| `MAX_CONTROLS_CAP` | `100` (`L60`) | `100` (`protocol.rs:43`) | Exact |
| `MAX_ROLES_LEN` | `12` (`L61`) | `12` (`protocol.rs:44`) | Exact |
| `MAX_NAME_HINT_LEN` | `120` chars (`L62, 422-423`) | `120` **bytes** (`protocol.rs:45, 1145-1149`) | **Mismatch** on non-ASCII |
| `MAX_TAB_QUERY_LEN` | `120` chars (`L63`) | `120` chars (`protocol.rs:46, 906`) | Exact |
| `MAX_TABS_CAP` | *(not enforced in Python)* | `100` (`protocol.rs:47`) (`tabs.rs:25`: `MAX_TABS = 48`) | Rust caps stricter |
| `MAX_ELEMENT_ID_LEN` | `32` (`L64`) | `32` (`protocol.rs:48`) | Exact |
| `MAX_EXPECTED_ROLE_LEN` | `24` (`L65`) | `24` (`protocol.rs:49`) | Exact |
| `MAX_EXPECTED_NAME_LEN` | `80` (`L66`) | `80` (`protocol.rs:50`) | Exact |
| `MAX_VALUE_LEN` / `MAX_SET_VALUE_LEN` | `4_000` chars (`L67`) | `4_000` chars (`protocol.rs:51`, `native_actions.rs:46-47`) | Exact (JSON escaping can still breach 64 KiB) |
| `CV_TIMEOUT_MS` / `CV_SETTLE_MS` | `100..5_000` / `50..1_000` (`L68-73`) | `100..5_000` / `50..1_000` (`protocol.rs:53-58`) | Exact |
| Screenshot base64 payload cap | *(none beyond line cap)* | `48_000` bytes; thumbnailed `426x240` JPEG q65 (`window_capture.rs:73-77`) | **Major perception gap** |
| Output truncation (`title`/`process`/`name`/`auto_id`/`verify`/`invoke`) | *(pass-through)* | `120` / `64` / `80` / `64` / `120` / `160` chars (`protocol.rs:59-64`) | Rust-side |

### 4.2 Operations Table (19 Ops)

**Fast-path ops** (handled directly on stdin reader thread, never blocked by `operation_lock` or UIA/CV calls; `main.rs:1111-1138`):

| Op | Args | Result | Notes |
|---|---|---|---|
| `ping` | `{}` | `{pong, version, protocol_version, held_keys, held_buttons}` | Health & stuck-input counter |
| `stop_release_inputs` | `{}` | `{stopped, cancel_generation, released_keys, released_buttons}` | Increments `cancel_gen`, clears `last_observed_window`, flips all `active_cancels`, releases inputs |
| `shutdown` | `{}` | `{shutting_down: true}` | Sets `shutting_down`, runs `release_and_cancel()`, breaks reader loop (`runtime.shutdown_timeout(500ms)`) |

**Serialized async/blocking ops** (run under `operation_lock: Arc<tokio::sync::Mutex<()>>`, `main.rs:422-910`):

| Op | Args | Key Guards & Behavior |
|---|---|---|
| `observe` | `{hwnd=0, max_nodes=60}` | Clears then sets `last_observed_window`; skips blocked windows; returns `SafeSnapshot` |
| `list_windows` | `{limit=50}` | Excludes blocked & `exclude_pids`; returns `{count, windows: SafeWindow[]}` |
| `query_controls` | `{hwnd=0, roles?, name_hint?, limit=30}` | Sets `last_observed_window`; returns `{window, count, controls: SafeNode[]}` |
| `query_focused` | `{}` | Sets `last_observed_window`; returns `{window, focused: SafeNode|null}` |
| `list_browser_tabs` | `{hwnd=0}` | `ensure_browser_window` (exact stem match); depth 18 / visited 320 / tabs 48 (`tabs.rs:23-26`); filters sensitive tab titles (`tabs.rs:277-281`) |
| `activate_browser_tab` | `{hwnd=0, query}` | Exact browser check + live PID/blocked recheck + cancel flag + `check_tab_activation_allowed`; no URL shell fallback |
| `verify_target` | `{element_id, expected_role?, expected_name?, expected_rect?}` | Calls `verify_observed_window` + `guard_verify_verdict`; returns `SafeVerifyResult` |
| `invoke_control` | `{element_id, expected_*?}` | Calls `verify_target_before_action` -> `uia.invoke` |
| `set_value` | `{element_id, value, expected_*?}` | Fails closed with `pattern_unavailable` if no ValuePattern; fixed safe message |
| `toggle` | `{element_id, expected_*?}` | Fails closed with `pattern_unavailable` |
| `select` | `{element_id, expected_*?}` | Fails closed with `pattern_unavailable` |
| `expand` | `{element_id, expand=true, expected_*?}` | Fails closed with `pattern_unavailable` |
| `focus` | `{element_id, expected_*?}` | Fails closed with `pattern_unavailable` |
| `scroll` | `{element_id, direction, expected_*?}` | `up|down|left|right`; fails closed with `pattern_unavailable` |
| `cv_wait_transition` | `{timeout_ms=1500, settle_ms=200}` | `PrintWindow`-only 96x54 luma frame (`window_capture.rs:101-106`); polls 33ms; aborts on cancel, focus switch, PID change, or blocked window |
| `native_action` | `{hwnd, pid, action: {kind, ...}}` | 13 kinds: `focus`, `click` (`left`/`right`, 1..3), `move`, `scroll` (`|delta|<=100`), `drag`, `type` (`<=4000`, `press_enter`), `hotkey` (`<=120` ASCII), `manage` (`minimize|maximize|restore|close|snap_left|snap_right`), `clipboard_read`, `clipboard_write` (`<=4000`), `screenshot`, `screen_info`, `launch` (`app`, optional `approved_dev_admin`) |

*Stale doc notice:* `protocol.rs:3-24` omits `native_action` from its header list and claims *"no raw OS input injection"*.

### 4.3 Error Codes

- **Sidecar protocol / transport (`main.rs:334-367, 1070-1102`, `protocol.rs`):** `invalid_json`, `invalid_utf8`, `request_too_large`, `invalid_request`, `invalid_args`, `unknown_op`, `timeout`, `cancelled`, `no_foreground_window`, `target_not_found`, `blocked_window`, `not_a_browser`, `tab_not_found`, `stale_target`, `protected_field`, `target_not_cached`, `pattern_unavailable`, `cv_error`, `uia_error`, `capture_failed`, `response_too_large`, `not_supported`.
- **Client-side (`rust_ctl.py`):** `sidecar_missing`, `sidecar_start_failed`, `sidecar_crashed`, `sidecar_timeout`, `sidecar_stopped`, `sidecar_protocol_error`, `sidecar_error`, `window_not_found`, `control_not_found`, `ambiguous_control`, `value_exists`, `invalid_args`, `invalid_request`, `request_too_large`.
- **Receipt normalization gap (`results.py:21-60`):** `results._ERRORS` does **not** map `blocked_window`, `protected_field`, `target_not_cached`, `pattern_unavailable`, `sidecar_missing`, `sidecar_crashed`, `sidecar_timeout`, `sidecar_protocol_error`, `window_not_found`, `control_not_found`, `ambiguous_control`, `value_exists`, `tab_not_found`, `not_a_browser`, or `cv_error` — they all collapse to generic `"execution_failure"` (except `sidecar_timeout` isn't matched by `== "timeout"`!).

### 4.4 Redaction Guarantees

- **No raw UI values emitted:** `SafeNode` (`protocol.rs:475-511`) replaces `value` with `has_value: bool`, masks `name` as `"[protected]"` and clears `automation_id` when `is_protected || is_secret_token(name) || is_secret_token(automation_id)`.
- **No secret field names on verify:** `guard_verify_verdict()` (`main.rs:196-214`) and `sanitize_verify_result()` (`protocol.rs:527-549`) never echo password/secret field names.
- **No `set_value` echo:** `rust_ctl.py:424` never echoes `value` in validation errors; `main.rs:647-652` returns a static message (`"Set value on element via UIA ValuePattern."`).
- **No `text`/`keys` echo in `_native` return:** `rust_ctl.py:1236, 1246` strips `"text"` and `"keys"` from returned dicts.
- **Gaps:**
  - `rust_ctl.py:680` appends raw stderr lines (truncated to 400 chars) to `_stderr_tail` **without** calling `redact_text()`.
  - `protocol.rs:125-140` secret keyword list and `approvals.py:85` `_SECRET_WORDS` are duplicated and drift (e.g., `approvals.py` matches `card`, `pan\b`, `account n`; `protocol.rs` matches `credit card`, `aadhaar`, `iban`, `ssn` but not bare `card` or `account n`).
  - `window_guard.py:45-47` (`_BROWSER_STEMS`, 11 entries incl. `tor`) and `protocol.rs:369-383` (`BROWSER_PROCESS_STEMS`, 13 entries adding `waterfox`, `librewolf`, `helium`, keeping `tor` separate in `PRIVATE_PROCESS_STEMS`) are duplicated.

---

## 5. Verified Gaps & Bugs Against Roadmap Phases 2–6 and 8–9

### 5.1 Critical Bugs (Fix First)

| ID | Phase | Severity | Location | Finding |
|---|---|---|---|---|
| **G-01** | Phase 4 | **High** | `nikki/agent/task_runner.py:2847`, `nikki/agent/user_browser.py:104-106` | `_shared_adapters()` checks `if user_browser.enabled():` (`mode() == "extension"`). When `NIKKI_USER_BROWSER=uia`, `UserBrowserAdapter` is **never registered** on the shared `TaskRunner`. |
| **G-02** | Phase 3/6 | **High** | `native/nikki-ctl/src/native_actions.rs:1179-1180`, `nikki/agent/verifier.py:319-336`, `nikki/agent/task_runner.py:2656-2666` | Most `native_action` responses return `{"sent": true, "verified": false}`. `Verifier._local_adapter()` (`verifier.py:333-336`) turns any `DESKTOP_EFFECTS` call without `verified=True` into `Verdict.UNCERTAIN`, and `TaskRunner` immediately **halts the task as `FAILED`** after one action. |
| **G-03** | Phase 3 | **High** | `nikki/agent/drivers/rust_ctl.py:1212-1248, 1368-1388, 1443-1447`, `native/nikki-ctl/src/main.rs:887-898`, `native_actions.rs:38, 1174` | `open_app`, `screen_info`, `clipboard_read`, and `clipboard_write` call `_native("", kind)` which observes the foreground window (`hwnd=0`) to supply required `hwnd`/`pid`. Fails if no window or a blocked window is in front; `launch` also requires foreground unchanged right before spawning; `clipboard_read` rejects clipboard owned by any non-foreground window (diverges from `apps.py:1401-1410`). |
| **G-04** | Phase 6/8 | **High** | `nikki/agent/adapters.py:1018-1055`, `nikki/agent/drivers/rust_ctl.py:1250-1288, 1373-1385` | `app_click` / `app_type` silently fall through to `driver.click_control` / `driver.type_into` (fresh `observe`) if the approval-time node isn't in cache. Non-pointer `_native()` actions (`focus`, `hotkey`, `send_keys`, `close_app`, `manage_window`) do **not** pass `expected_hwnd`/`expected_pid` from approval state. |
| **G-05** | Phase 8 | **Medium** | `nikki/agent/drivers/rust_ctl.py:691` | `stream.readline(MAX_LINE_BYTES + 1)` in text mode reads **characters**, not bytes — multi-byte UTF-8 lines can allocate up to ~262 KiB before the byte check runs. |
| **G-06** | Phase 8 | **Medium** | `nikki/agent/drivers/rust_ctl.py:422-423` vs `native/nikki-ctl/src/protocol.rs:1145-1149` | `name_hint` limit checked in Python codepoints vs Rust UTF-8 bytes. |
| **G-07** | Phase 8 | **Medium** | `nikki/agent/drivers/rust_ctl.py:657-659`, `nikki/ui/ui_agent_mcp_settings.py:247` | `atexit.register(self.close)` is never unregistered on `close()`, leaking short-lived `RustControlClient` instances (e.g., settings UI probes) until exit. |
| **G-08** | Phase 8 | **Medium** | `nikki/agent/drivers/rust_ctl.py:195, 211` | `_KillOnCloseJob` initialization/assignment failures are silently swallowed at `DEBUG` level; sidecar runs without orphan protection. |
| **G-09** | Phase 8 | **Medium** | `nikki/agent/drivers/rust_ctl.py:680` | `_stderr_tail` stores raw sidecar stderr lines without `redact_text()`. |
| **G-10** | Phase 6 | **Medium** | `nikki/agent/results.py:21-60` | 15+ sidecar/driver error codes (`blocked_window`, `protected_field`, `target_not_cached`, `pattern_unavailable`, `sidecar_*`, `window_not_found`, `control_not_found`, `ambiguous_control`, `value_exists`, `tab_not_found`, `not_a_browser`, `cv_error`) collapse into generic `"execution_failure"`. |

### 5.2 Capability Gaps by Phase

- **Phase 2 (Clean-room `nikki-uia`):**
  - Replace all `buadive-uia` imports (`UiaEngine`, `TargetVerification`, `WindowInfo`, `UiNode`, `UiSnapshot`, `BrowserTab`, `score_browser_tab_match`, `wake_chromium_accessibility`, `engine::window_info_from_hwnd`).
  - Add definite control-state inspection & mutation (`ToggleState`, `IsSelected`, `ExpandCollapseState`) to unblock `app_click(desired_state=...)` (`adapters.py:667-673, 1013-1014`).
  - Add `point_target` (`ControlFromPoint`) hit-testing and `UWP ApplicationFrameHost -> CoreWindow` unwrapping (parity with `win32_windows.py:139-165`).
  - Port `ui_automation.py` heuristics: Chromium warmup retry, Explorer nested-duplicate suppression, window-chrome click refusal, menu-bar search (excluding System menu), modal-dialog detection, Win32 `EM_GETSEL` edit selection check.
  - Decide whether `UI_READ_CONTROL` (`ui_intents.py:288-293`) remains intentionally forbidden or gains a non-password gated IPC op.
  - Allow configurable `max_nodes` on `ComputerDriver.observe` (currently hardcoded `60` at `rust_ctl.py:934`).
- **Phase 3 (Clean-room `nikki-desktop`):**
  - Replace all `buadive-cursor` imports (`emergency_release_all_inputs`, `held_inputs_count`, `focus_window_by_hwnd`, `type_unicode_text`, `manage_window_hwnd`, `clipboard_read`, `clipboard_write_text`, `AppCatalog`).
  - Add `"middle"` mouse button support (already allowed in `policy.py:384`, `apps.py:26`, `adapters.py:165`; rejected at `rust_ctl.py:347-348` and `native_actions.rs:41`).
  - Return per-monitor DPI specs + logical/native cursor coords + foreground app from `screen_info` (parity with `apps.py:1145-1155` and `nikki/perception/dpi.py`).
  - Add smooth human-cancellable mouse motion / `MouseOverrideError` detection (currently Python-only in `nikki/agent/mouse_motion.py`).
  - Decouple `launch`, `screen_info`, and `clipboard_*` from requiring a foreground `hwnd` (`G-03`).
  - Provide structured post-action observation/verification evidence for `DESKTOP_EFFECTS` (resolving `G-02`).
  - Wire `expected_hwnd`/`expected_pid` on all `_native()` actions (`G-04`).
- **Phase 4 (Browser Automation):**
  - Fix `task_runner.py:2847` (`G-01`) so `NIKKI_USER_BROWSER=uia` registers `UserBrowserAdapter`.
  - Keep strict separation between Playwright MCP (`extension`) and UIA tabs (`uia`), with zero silent fallback.
  - Remove legacy `uiautomation` tab walks and `webbrowser.open()` / `pyautogui` fallbacks in `window_controller.py`.
- **Phase 5 (Visual Perception & Replanning):**
  - Lift the `426x240` JPEG q65 / `48_000`-byte IPC screenshot ceiling (`window_capture.rs:73-77`) — too small for OCR/VLM coordinate grounding (compare `apps.py:451` `1280x1280` q80). Use a bounded binary frame or short-lived protected pipe/memory channel.
  - Re-evaluate `main.rs:900-924` screenshot guard rejecting `snapshot.is_sparse` or `snapshot.nodes.len() >= 200` (`main.rs:909-911`; blocks VS Code, Chrome, Explorer, Paint, Figma). Keep the unbounded `UIA_IsPasswordPropertyId` pre/post scan (`main.rs:285-296`).
  - Implement `adaptive_scene(process)` and `check_target(window, hwnd, points)` on `RustControlDriver` (`windows.py:20-61`).
- **Phase 6 (Unified Execution):**
  - Route `window_controller.py`, `ui_intents.py`, and `web_actions.py` through `gateway.run_action()` + `ApprovalBroker` + `Verifier` (eliminating direct `drv.hotkey`, `pyautogui`, `subprocess.Popen`, and title-only confirmation pins).
  - Fix `adapters.py:1018-1055` silent re-observe fallthrough (`G-04`) and remove direct `driver.client.call("set_value", ...)` bypass in `adapters.py:1043`.
  - Update stale docstrings in `rust_ctl.py:22` and `protocol.rs:3-24`.
- **Phase 8 (Reliability & Security):**
  - Unify secret keywords (`approvals.py:85` vs `protocol.rs:125-140`) and blocked/browser process lists (`window_guard.py:12-47` vs `protocol.rs:94-119, 369-383`) via a shared contract test fixture.
  - Fix `G-05`, `G-06`, `G-07`, `G-08`, `G-09`, `G-10`.
  - Ensure `RustControlClient` handles `stop_release_inputs` timeout without leaving `_proc` half-torn down (`rust_ctl.py:697` calls `proc.terminate()` outside `_lifecycle_lock`).
- **Phase 9 (Live Windows Testing):**
  - Run live end-to-end tests with `NIKKI_COMPUTER_BACKEND=native` and `NIKKI_USER_BROWSER=uia` covering all 18 `ComputerDriver` ops, `desired_state`, `middle` click, `adaptive_scene`, `check_target`, multi-monitor mixed DPI, high-res screenshots on sparse/>200-node apps, blocked/private/password windows, Chrome/Edge/Firefox/Opera/Arc/Dia tabs, and `stop_release_inputs` under hung COM and `MouseOverrideError`.
