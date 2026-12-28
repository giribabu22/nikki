# Phase 1 Architecture Audit — Nikki + BUADive Native Computer Control

Date: 2026-12-29  
Scope: Phase 1 (Rust sidecar foundation and POC only; P8 remains paused).  
Status: Audit complete; proceeding with Phase 1 implementation.

---

## 1. Existing Nikki Architecture Findings

### 1.1 Dispatch Path & Security Gateway

Verified call chain from inspected source:

1. **Entry & permission gate:** `nikki/agent/control.py` checks domain permissions (`browser_agent`, `personal_info`, `win_control`) and routes tasks to `TaskRunner`.
2. **Per-action gateway:** `nikki/agent/gateway.py::run_action()` enforces:
   - Tool resolution (`resolve`) across adapters.
   - Registry authorization (`authorize` / `tool_registry.spec_for`).
   - Fresh element / click-target / control-state inspection before classification.
   - Policy classification (`nikki/agent/policy.py::classify`) and tier raising (`_raise_only` — forbids `forbidden` tier and untrusted MCP providers).
   - Sensitive-window preflight (`window_guard.inspect_foreground()` for `mouse_*` and `app_*`, blocking UAC/lock/credential/admin/password-manager windows).
   - Single-use, 120 s TTL, fingerprint-bound approval (`nikki/agent/approvals.py::ApprovalBroker` — `request`, `wait`, `consume`, `complete`, revoked immediately when a permission is revoked).
   - Action execution via `results.execute(...)`, verification (`verifier.before` / `results.complete`), and audit recording in `store`.
3. **Windows adapter:** `nikki/agent/adapters.py::WindowsAdapter._local()` routes desktop operations through `nikki.agent.drivers.get_driver()` and refuses when `not driver.available` (`NotSupported`).
   - Migrated to `driver.*`: `app_open`, `app_focus`, `app_close`, `app_click` (non-`desired_state`), `app_type`, `list_windows`, `window_manage`, `app_hotkey`, `app_send_keys`, `app_snapshot`, `screen_info`, `app_wait`, `mouse_click`, `mouse_double_click`, `mouse_drag`, `mouse_scroll`, `clipboard_read`, `clipboard_write`.
   - Still calling `apps.py` directly inside `WindowsAdapter._local()`: `app_controls`, `app_click` with `desired_state`, `app_inspect`, `app_screenshot`, `app_scroll`, `mouse_move`, `mouse_right_click`, `mouse_triple_click`, `package_install` (plus `inspect`, `inspect_click`, `inspect_state`).
   - Note: `WindowsAdapter._local()` must NOT be changed to bypass `gateway.run_action()` or `ApprovalBroker`; Phase 1 preserves this exact path.

### 1.2 Existing `ComputerDriver` Interface

From `nikki/agent/drivers/base.py`:

- 18 abstract methods (`DRIVER_OPERATIONS`):
  `observe`, `list_windows`, `focus`, `click_control`, `click_point`, `type_into`, `send_keys`, `hotkey`, `scroll`, `drag`, `move`, `wait`, `open_app`, `close_app`, `manage_window`, `screen_info`, `clipboard_read`, `clipboard_write`.
- `Observation` dataclass: `window`, `hwnd`, `summary`, `elements`, `screenshot_b64`, `taken_at`, `raw`.
- `NotSupported(AgentError)` with code `"not_supported"`.
- From `nikki/agent/drivers/__init__.py`:
  - `make_driver(platform=None)` currently always returns `WindowsDriver()` on Windows, `MacOSDriver()` on Darwin, `LinuxDriver()` on Linux.
  - No backend selection env var existed before Phase 1.
  - `get_driver()` caches a module-level singleton; `set_driver()` overrides it (used by `tests/test_driver_contract.py`).

### 1.3 Existing Windows Automation & Helper Patterns

- `nikki/automation/ui_automation.py`:
  - Uses Python `uiautomation` on a single daemon helper thread (`nikki-uia`) owning its COM apartment.
  - Hard deadlines: `READ_TIMEOUT_S = 6.0`, `ACTION_TIMEOUT_S = 8.0`. Hung thread is abandoned and replaced on next call.
  - No `WM_GETOBJECT` Chromium honeypot wake-up, no `FindAllBuildCache` property batching, no `SetWinEventHook` watcher, no 450 ms modal-safe invoke.
- `nikki/automation/ui_policy.py`:
  - Defines `BLOCKED_PROCESSES = {"consent", "logonui", "credentialuibroker", "lockapp"}`, `BROWSERS`, `FRIENDLY_NAMES`, `scrub_text()`, and `for_model()` (strips raw field values, window titles inside control names, Explorer breadcrumbs, and Notepad tab names).
- `nikki/agent/window_guard.py`:
  - Classifies windows for `blocked_process`, `system_admin` (`taskmgr`, `regedit`, `mmc`, `secpol`, `gpedit`), `password_manager` (1Password, Bitwarden, KeePass, etc.), `private_browsing`, `secret_editor`, and `banking_auth`.
- `nikki/core/child_env.py`:
  - Allowlist environment builder (`child_env(nikki_settings=False)`) that strips API keys/secrets from child processes. **Reuse this when spawning `nikki-ctl.exe`.**
- `nikki/agent/apps.py`:
  - `list_windows()` returns `{app, process, hwnd, title, minimized}` entries (excluding own PID and `ui_policy.BLOCKED_PROCESSES`) plus a formatted summary.
  - `app_snapshot()` returns `{window_title, hwnd, summary, elements, ...}`.
- `tests/test_driver_contract.py`:
  - Asserts `set(DRIVER_OPERATIONS) == set(ARGS)`, verifies stub drivers, `make_driver`, `WindowsDriver`, and `WindowsAdapter` dispatch.

### 1.4 Existing Packaging

- `packaging/nikki.spec`: PyInstaller bundle including `nikki/assets`, `.env.example`, `THIRD_PARTY_NOTICES.md`, `LICENSE`.
- `hiddenimports` includes `uiautomation`, `win32gui`, `win32process`, `win32con`, `win32com`, `pythoncom`, `pywintypes`, `nikki.core.mcp.servers.windows_automation_server`.
- Future packaging (not implemented in Phase 1) will add `native/nikki-ctl/target/release/nikki-ctl.exe` to `binaries` on Windows when built, while keeping Python operation working when absent.

---

## 2. BUADive Architecture Findings

Inspected at `external/BUADive` (v4.0.0, Rust edition 2024, `rustc 1.99.0` / `cargo 1.99.0` installed).

### 2.1 Reusable Crates & Dependency Footprint

| Crate | Direct Dependencies | Needs `rune` / LLM / Voice / GUI? | Role in Phase 1 |
| --- | --- | --- | --- |
| `buadive-core` | `anyhow`, `chrono`, `parking_lot`, `serde`, `serde_json`, `thiserror`, `tokio`, `tracing`, `uuid` | No | Shared types (pulled in transitively by `buadive-uia` and `buadive-cursor`) |
| `buadive-uia` | `buadive-core`, `windows` (0.58), `windows-core`, `tokio`, `serde`, `serde_json`, `parking_lot`, `chrono`, `anyhow`, `tracing` | No | Native UIA COM worker, `FindAllBuildCache`, Chromium `WM_GETOBJECT` wake-up, `KillOnCloseJob`, `UiSnapshot`, `WindowInfo`, `UiNode` |
| `buadive-cursor` | `buadive-core`, `windows` (0.58), `arboard`, `base64`, `fontdue`, `image`, `tiny-skia`, `parking_lot`, `serde`, `serde_json`, `tokio`, `tracing` | No | `emergency_release_all_inputs()`, `held_inputs_count()` (plus future CV watch & input in later phases) |

Excluded completely in Phase 1: `buadive-providers`, `buadive-voice`, `buadive-agent`, `buadive-app`, `rune`, `rune-kit`, `rune-theme-opencode`, `reqwest`, `ort`, `cpal`, `clap`, `ring`, `zip`.

### 2.2 Exact Verified APIs Used

From `external/BUADive/crates/buadive-uia/src/lib.rs` & `engine.rs`:
- `UiaEngine::start() -> Result<UiaEngine>` (spawns dedicated `COINIT_MULTITHREADED` COM thread `buadive-uia-worker`).
- `UiaEngine::snapshot_foreground(max_nodes: usize) -> Result<UiSnapshot>` (timeout 4,500 ms inside engine).
- `UiaEngine::snapshot_window(hwnd: isize, max_nodes: usize) -> Result<UiSnapshot>` (timeout 4,500 ms inside engine).
- `UiaEngine::list_windows() -> Result<Vec<WindowInfo>>` (timeout 3,000 ms inside engine).
- `UiaEngine::query_controls(hwnd: isize, roles: Vec<String>, name_hint: Option<String>, limit: usize) -> Result<Vec<UiNode>>` (timeout 2,500 ms; `hwnd == 0` queries foreground).
- `UiaEngine::query_focused() -> Result<Option<UiNode>>` (timeout 1,200 ms).
- `UiaEngine::foreground_window_info() -> Result<WindowInfo>` (timeout 1,000 ms).
- `KillOnCloseJob::new()` / `assign_child(&Child)` (from `helper.rs`, Win32 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`).

From `external/BUADive/crates/buadive-cursor/src/lib.rs` & `input.rs`:
- `emergency_release_all_inputs() -> (usize, usize)` — drains tracked held keys/buttons and releases them via Win32 `SendInput`.
- `held_inputs_count() -> (usize, usize)`.

### 2.3 BUADive Features Safe to Reuse vs. Adapt

**Reuse safely in Phase 1:**
- `UiaEngine` dedicated COM thread + `IUIAutomationCacheRequest` (19 cached properties per node) + native C++ `UIA_IsOffscreenPropertyId = false` filter.
- `chromium::wake_chromium_accessibility` (`WM_GETOBJECT` with `LPARAM(1)` and `SMTO_ABORTIFHUNG` 40 ms).
- 3D GPU process skip (`blender.exe`, `unity.exe`, `godot`, `unrealeditor`).
- `NodeFilter` smart node budgeting (reserves slots for focused/compose/primary controls, deduplicates stacked web nodes).
- `is_protected` password detection (`UIA_IsPasswordPropertyId` + `"password"` heuristic).
- `emergency_release_all_inputs()` and `held_inputs_count()`.

**Must adapt for Nikki (not blindly reused):**
- `is_self_process` / `is_self_window` hardcodes `"buadive"` titles/process names → `nikki-ctl` additionally filters `exclude_pids` (Nikki's PID passed via `--exclude-pid` / `NIKKI_PARENT_PID`) and `nikki` process stems.
- `BLOCKED_PROCESSES` defense-in-depth: `nikki-ctl` filters `consent`, `logonui`, `credentialuibroker`, `lockapp`, and password-manager stems (`1password`, `bitwarden`, `keepass`, `keepassxc`, `lastpass`, `dashlane`, `enpass`, `nordpass`, `roboform`, `protonpass`, `keeper`, `keypass`) before returning snapshots or window lists, matching Nikki's `window_guard` / `ui_policy`.
- Raw field value suppression: `buadive-uia` omits `value` only for password fields; Nikki's `ui_policy.for_model()` never exposes arbitrary field values. Therefore `nikki-ctl` strips all `value` strings in Phase 1 responses and emits only `is_protected: bool` and `has_value: bool`.
- Extended secret keyword check (`password`, `passwd`, `pwd`, `cvv`, `cvc`, `otp`, `pin`, `token`, `secret`, `ssn`, `card`, `security code`, `iban`, `account`) marks nodes `is_protected: true` in addition to UIA's flag.
- Browser tabs omitted in Phase 1 responses (browser integration is explicitly out of scope for Phase 1).
- No stdout logging (`tracing` is never initialized to stdout; protocol stdout is strictly 1 JSON response per line).

### 2.4 Process Supervision Decision

- **Python parent → `nikki-ctl.exe`:** Python spawns `nikki-ctl.exe` with `child_env(nikki_settings=False)`, `CREATE_NO_WINDOW`, and assigns the child handle to a Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) via `ctypes` so even a hard crash/`taskkill /F` of Python leaves **zero** orphaned `nikki-ctl.exe` processes.
- **Inside `nikki-ctl.exe`:**
  - Single-process sidecar (lower startup latency and memory footprint than spawning a second `uia-helper` process in Phase 1).
  - Dedicated stdin reader thread parses JSON-lines and validates request envelopes immediately.
  - Fast-path operations (`ping`, `stop_release_inputs`, `shutdown`) execute immediately without waiting behind a blocked UIA COM call.
  - UIA operations (`observe`, `list_windows`, `query_controls`, `query_focused`) execute on a worker pool with per-request `timeout_ms` clamped to `[100, 10000]` (default `2500`) and cancel-generation checks so `stop_release_inputs` discards in-flight stale UIA results.
  - Single writer mutex guarantees atomic one-line JSON responses on stdout.
  - Note: if a third-party app completely deadlocks inside a COM provider call in Phase 2, wrapping the UIA worker inside `buadive_uia::SupervisedUiaHelper` (using `KillOnCloseJob`) is already available. In Phase 1, Python kills and restarts `nikki-ctl.exe` cleanly on timeout/EOF/crash.

---

## 3. Licensing & Source Tracking Findings

- `external/BUADive/Cargo.toml` declares `license = "MIT"` and `authors = ["Ali Sharjeel"]`, and `external/BUADive/README.md` presents BUADive as open source.
- **Finding:** `external/BUADive` has **no standalone `LICENSE` file** in its root directory (verified via directory listing). This is noted in `THIRD_PARTY_NOTICES.md` and should be confirmed against upstream before distributing any public binary containing BUADive crates.
- `external/` is gitignored in Nikki. For Phase 1 POC, `native/nikki-ctl/Cargo.toml` references `../../external/BUADive/crates/{buadive-core,buadive-uia,buadive-cursor}` by path. Before CI/public release in a later phase, vendor those 3 crates or pin an upstream commit/submodule.
