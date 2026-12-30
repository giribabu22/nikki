# Phase 2 Completion Report — Nikki + BUADive Native Control & Gateway Wiring

Date: 2026-12-29  
Scope: Phase 2 — Native sidecar operations (`list_browser_tabs`, `activate_browser_tab`, `verify_target`, `invoke_control`, `cv_wait_transition`), Python driver alignment, optional PyInstaller packaging & notices, and full gateway/policy/approvals/`window_guard`/`user_browser`/`adapters` wiring (plus removing the stray `4` on line 1 of `nikki/automation/command_intents.py`). All P8 files and `external/BUADive` remain untouched.

## Overall Status: **VERIFIED (PENDING INTERACTIVE DESKTOP SMOKE CHECK & LICENSE CONFIRMATION)**

All automated Rust tests (`16/16`), Python unit/contract/integration suites (**`311/311` passed without `--noconftest`**), `py_compile` checks, `packaging/nikki.spec` AST check, live sidecar rejection/latency/RSS/CPU/orphan checks, and git-isolation audits passed under independent verification. Interactive unlocked-desktop validation against real user windows and upstream BUADive MIT `LICENSE` text confirmation remain required before public binary distribution or live desktop enablement.

---

## 1. Files Created & Modified in Phase 2

### Created
- `docs/nikki-buadive/PHASE2_INTEGRATION_PLAN.md`
- `docs/nikki-buadive/PHASE2_COMPLETION_REPORT.md`
- `tests/test_buadive_phase2_wiring.py` (11 end-to-end wiring tests through `gateway.run_action()`)

### Modified (Phase 2 Native Sidecar, Driver, Packaging & Notices)
- `native/nikki-ctl/src/protocol.rs`
- `native/nikki-ctl/src/main.rs`
- `nikki/agent/drivers/rust_ctl.py`
- `tests/test_rust_ctl_driver.py` (21 tests total)
- `packaging/nikki.spec` (+4 lines on `sys.platform == "win32"`: adds `nikki.agent.drivers.rust_ctl` to `hiddenimports` and conditionally appends `nikki-ctl.exe` to `binaries` **only** when present)
- `THIRD_PARTY_NOTICES.md` (records commit `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`, optional bundling behavior, and missing standalone `LICENSE` warning)

### Modified (Phase 2 Gateway, Policy, Approvals, Window Guard & Adapters)
- `nikki/automation/command_intents.py` (removed ONLY the stray `4` on line 1; matches HEAD)
- `nikki/agent/window_guard.py`
- `nikki/agent/policy.py`
- `nikki/agent/approvals.py`
- `nikki/agent/gateway.py`
- `nikki/agent/user_browser.py`
- `nikki/agent/adapters.py`

### Explicitly Untouched
- `external/BUADive`: `git -C external/BUADive status -s` is completely empty (pinned locally at `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`).
- `nikki/agent/tool_registry.py`: untouched (no duplicate collision with `_PLANNER`'s existing `list_browser_tabs` spec; existing `_USER_BROWSER` `mybrowser_tabs`, `app_click`, and `app_wait` reused cleanly).
- All pre-existing P8 and unrelated workspace files untouched; no commits or pushes performed.
- `nikki/agent/drivers/__init__.py` remains from Phase 1 (`NIKKI_COMPUTER_BACKEND=python|native`, default `"python"`).

---

## 2. Phase 2a — Native Sidecar & Python Driver (`PROTOCOL_VERSION = "1"`)

All 5 additive operations implemented in `native/nikki-ctl` and mirrored with strict client-side pre-spawn validation in `nikki/agent/drivers/rust_ctl.py` (unknown keys rejected with `invalid_args`; booleans rejected for integer fields; `query`/`expected_name` control chars rejected):

| Operation | Purpose | Key Safeguards |
| --- | --- | --- |
| `list_browser_tabs` | List sanitized tabs for a browser window (`hwnd` optional `>= 0`) | `IsWindow` (`no_foreground_window`), `is_blocked_window` (including private/incognito), `buadive_uia::is_browser_process` (`not_a_browser`), titles truncated to `<= 120` chars |
| `activate_browser_tab` | Switch active tab by `query` (`1..=120` chars, no control chars) | Same window/private/browser checks; returns `tab_not_found` on miss; **no URL shell-launch fallback** |
| `verify_target` | Verify cached `element_id` (`expected_role`, `expected_name`, `expected_rect`) | Returns `matched` / `stale` / `protected` / `not_cached`; **never leaks protected field names** |
| `invoke_control` | Modal-safe (450 ms) UIA invoke on `element_id` | Always executes `verify_target` first; aborts on `stale_target`, `protected_field`, or `target_not_cached` |
| `cv_wait_transition` | Cancellable visual change/settle wait (`timeout_ms` `100..=5000`, `settle_ms` `50..=1000`) | Foreground window guard; hooked to `cancel_gen` (`AtomicBool` flipped by `stop_release_inputs` / `shutdown` / EOF / timeout); outer request timeout auto-expands up to `10000 ms` when omitted |

Additional hardening:
- `observe`, `query_controls`, `query_focused`, `list_browser_tabs`, `activate_browser_tab`, and `cv_wait_transition` validate HWND with `hwnd != 0 && IsWindow(hwnd)` and return clean `no_foreground_window` instead of raw `uia_error: ElementFromHandle failed`.
- `is_blocked_window` hard-blocks private/incognito titles (`inprivate`, `incognito`, `private browsing`, `private window`, plus browser-only `(private)`, `[private]`, `- private`, `— private`, `– private`, `private - brave`, `private - opera`).
- Still excluded: **no** `shell_exec`, **no** `run_steps` batching, **no** raw UI control `value` strings (`SafeNode` emits `has_value: bool` only), **no** stdout debug logs, 64 KiB bounded line reader, fast-path `stop_release_inputs` / `shutdown`.
- `RustControlClient.restart_epoch` increments on each `start()` so `WindowsAdapter` invalidates cached `_observed_hwnd` / `_observed_elements` after crash/restart.

---

## 3. Phase 2b — Gateway, Policy, Approvals, Window Guard & Adapter Wiring

1. **`nikki/agent/window_guard.py`:**
   - `classify_window(win, *, block_private=False)` preserves full backwards compatibility (default `private_browsing` stays `blocked=False` for existing callers).
   - `is_uia_browser_blocked(win)` calls `classify_window(win, block_private=True)` to hard-block `private_browsing` alongside `blocked_process`, `system_admin`, and `password_manager`.
   - `inspect_target_window(target, *, block_private=False)` inspects mappings, `WindowInfo`, HWND ints, or title/process strings so unfocused/background private or password-manager browser windows are also blocked.
   - `inspect_foreground(*, block_private=False)` supports private-window blocking in UIA browser mode.
2. **`nikki/agent/policy.py`:**
   - `_mouse_decision()` and `_SENSITIVE_CHROME_STEMS` remain **completely unchanged**.
   - In `_user_browser()` when `mode() == "uia"`:
     - `mybrowser_tabs(action="list")` asks for approval (`ActionClass.READ`, category `"mybrowser_tabs_list_uia"`).
     - `mybrowser_tabs(action="select")` validates query (`1..=120` chars, no control chars; else `invalid_args`), masks query via `mask_value()`, and asks for approval (`ActionClass.NAVIGATE`, category `"mybrowser_tabs_select_uia"`).
     - `mybrowser_tabs(action="new"|"close"|other)` and all other `mybrowser_*` DOM tools return `not_supported`.
     - `extension` / `off` mode behavior is unchanged.
   - In `_windows()` for `app_click`: elements with `is_protected=True` or `status == "protected"` are refused as forbidden (`protected_field`) with no field-name leak.
3. **`nikki/agent/approvals.py`:**
   - `element_fingerprint()` preserves all 8 sanitized desktop fields (`hwnd`, `pid`, `rect`, `runtime_id`, `automation_id`, `title`, `state`, `states`).
   - `_details()` omits `element["name"]` when `is_protected` is true and includes `window` / `tab` metadata for `mybrowser_tabs`, masked through `mask_details()` / `mask_value()` (120-char cap + digit masking).
4. **`nikki/agent/gateway.py`:**
   - Preflight extends beyond `mouse_`/`app_` to cover `mybrowser_` when `user_browser.mode() == "uia"`, hard-blocking `private_browsing` even if `preflight()` returned `blocked=False` and inspecting unfocused `args["window"]` targets via `window_guard.inspect_target_window(..., block_private=is_uia_browser)`.
   - TOCTOU hook calls `adapter.verify_control_target(action, element)` immediately before `broker.consume(...)`: `stale`/`not_cached` voids as `Outcome.CHANGED` / `Step.CHANGED`; `protected` voids as `Outcome.REVOKED` / `Step.BLOCKED` with no field-name leak.
5. **`nikki/agent/user_browser.py`:**
   - Added `mode() -> "off" | "extension" | "uia"` and `uia_enabled() -> bool` while keeping `enabled()` as `mode() == "extension"`.
   - `UserBrowserAdapter` lazily initializes `_TextLink` only in `extension` mode.
   - In `uia` mode: `mybrowser_tabs(action="list"|"select")` routes through `RustControlDriver`, enforces `window_guard.inspect_target_window(..., block_private=True)` + `is_uia_browser_blocked()` + `inspect_foreground(block_private=True)`, masks tab titles, rejects non-`rust` driver (`not_supported`) and absent sidecar (`sidecar_missing`) loudly with **no** silent fallback, and refuses all DOM tools and `new`/`close` tab actions with `not_supported`.
6. **`nikki/agent/adapters.py`:**
   - `WindowsAdapter` on `RustControlDriver` tracks `restart_epoch`, clears `_observed_hwnd` / `_observed_elements` on `sidecar_crashed` or epoch change, exposes `verify_control_target(action, element)`, routes `app_click` (non-`desired_state`) through `invoke_control(..., expected_role, expected_name, expected_rect)` (omitting `"[protected]"` names), and routes `app_wait` through `cv_wait_transition` clamped to `100..5000 ms` / `50..1000 ms`.
   - `WindowsDriver` (`python` backend) behavior is unchanged.
7. **`nikki/automation/command_intents.py`:**
   - Removed the stray `4` on line 1; normal `pytest` now runs cleanly without `--noconftest`.

---

## 4. Verified Test Results & Checks

### Rust Sidecar (`native/nikki-ctl`)
- `cargo test --offline --manifest-path native/nikki-ctl/Cargo.toml`: **`16 passed; 0 failed; 0 ignored`** (`0.05s`)
- `cargo build --release --offline --manifest-path native/nikki-ctl/Cargo.toml`: exit `0` (`13.88s`)

### Python Checks & Regression Suite (NO `--noconftest`)
- `py_compile` on `command_intents.py`, `window_guard.py`, `policy.py`, `approvals.py`, `gateway.py`, `user_browser.py`, `adapters.py`, `rust_ctl.py`: exit `0`
- `ast.parse` on `packaging/nikki.spec`: **`AST OK`** (exit `0`)
- Full suite run:
  ```text
  .venv\Scripts\python.exe -m pytest \
    tests/test_buadive_phase2_wiring.py \
    tests/test_rust_ctl_driver.py \
    tests/test_driver_contract.py \
    tests/test_agent_adapters.py \
    tests/test_agent_policy.py \
    tests/test_agent_approvals.py \
    tests/test_gateway.py \
    tests/test_agent_user_browser.py \
    tests/test_ui_policy.py -q --tb=short
  ```
  Result: **`311 passed`** (exit `0`):
  - `tests/test_agent_adapters.py`: 8
  - `tests/test_agent_approvals.py`: 42
  - `tests/test_agent_policy.py`: 142
  - `tests/test_agent_user_browser.py`: 15
  - `tests/test_buadive_phase2_wiring.py`: 11
  - `tests/test_driver_contract.py`: 8
  - `tests/test_gateway.py`: 49
  - `tests/test_rust_ctl_driver.py`: 21
  - `tests/test_ui_policy.py`: 15

---

## 5. Verified Live Release Binary Metrics (`nikki-ctl.exe`)

| Metric | Phase 1 | Phase 2 (Verified) |
| --- | --- | --- |
| Release binary size | `995,840` bytes (`0.95 MiB`) | **`1,102,336` bytes (`1.05 MiB`)** |
| Steady-state `ping` RTT | median `0.13 ms` | **avg `0.109 ms`**, max `0.312 ms` (5x; initial warm `37.729 ms`) |
| `stop_release_inputs` RTT | `0.13 – 0.17 ms` | **avg `0.099 ms`**, max `0.160 ms` (5x) |
| Disallowed ops (`shell_exec`, `run_steps`) | `shell_exec` -> `unknown_op` | Both return **`unknown_op`** |
| Idle RSS | `10.23 MiB` | **`10,731,520` bytes (`10.23 MiB`)** |
| Idle CPU (1s) | `0.0%` | **`0.000%`** |
| Clean `shutdown()` | `rc=0`, no orphans | `ok=True` (`0.170 ms`), `rc=0`, `stderr_len=0`, **`0` orphans** (verified via `CreateToolhelp32Snapshot`) |

---

## 6. Verified Security Invariants

- Single execution path enforced through `gateway.run_action()`; no raw `element_id` tools exposed to LLMs.
- `_mouse_decision()` and `_SENSITIVE_CHROME_STEMS` remain intact.
- `shell_exec`, `run_steps`, URL shell-launch fallback, and raw UI control `value` strings remain absent.
- Blocked/system/admin/password-manager/excluded-PID and private/incognito windows are rejected on both Rust (`nikki-ctl`) and Python (`window_guard` / `gateway`) layers, including unfocused target windows.
- `NIKKI_USER_BROWSER=uia` enforces explicit `ApprovalBroker` consent and masked tab titles; `extension` mode remains unaffected; no silent fallback between `python`/`native` or `extension`/`uia`.
- `verify_target` runs strictly before `broker.consume()` (`stale`/`not_cached` -> `Outcome.CHANGED`, `protected` -> `Outcome.REVOKED` / `Step.BLOCKED`) and again inside Rust immediately prior to `uia.invoke`.
- `packaging/nikki.spec` includes `nikki-ctl.exe` only when present on disk; builds and Python runtime continue working when absent.

---

## 7. Remaining Open Items & Minor Notes

1. **Interactive unlocked-desktop validation (required before enabling for live use):** Because the automated run executed on a non-interactive sandbox desktop (no foreground HWND), validate real Notepad/Chrome/Edge/Incognito/password-manager flows on an unlocked Windows 10/11 desktop using the runbook in [PHASE2_INTEGRATION_PLAN.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/PHASE2_INTEGRATION_PLAN.md) §5.
2. **CI reproducibility & license gate (required before public binary distribution):** `external/BUADive` is gitignored and has no standalone `LICENSE` file (`Cargo.toml` declares `license = "MIT"`). Vendor only `buadive-{core,uia,cursor}` (or pin a submodule at commit `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`), confirm and include the full upstream MIT license text, and audit transitive crate licenses before shipping `nikki-ctl.exe` in public installers.
3. **Minor non-blocking edge note:** If `mybrowser_tabs(action="select", query=None, title="Docs")` is called, `policy.py` strictly rejects `query=None` (`invalid_args`) while `user_browser.py` falls back to `title` (fails closed at the gateway).
4. **Optional PyInstaller build matrix test:** Verify both absent-binary (`NIKKI_COMPUTER_BACKEND=python`) and present-binary (`_MEIPASS/nikki-ctl.exe`) frozen builds in CI once vendoring/license clearance is complete.
