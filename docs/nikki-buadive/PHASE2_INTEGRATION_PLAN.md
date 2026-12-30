# Phase 2 Integration Plan — Nikki + BUADive Native Control Sidecar

Date: 2026-12-29  
Scope: Design & integration blueprint for connecting the Phase 2 `nikki-ctl.exe` operations (`list_browser_tabs`, `activate_browser_tab`, `verify_target`, `invoke_control`, `cv_wait_transition`) through Nikki's existing security pipeline without bypassing `gateway.run_action()`.

> **Status:** Planning document only. Current `native/nikki-ctl` + `nikki/agent/drivers/rust_ctl.py` changes implement the sidecar protocol and driver surface; wiring into Nikki's agent gateway, policy, approvals, and `NIKKI_USER_BROWSER=uia` mode is planned below.

---

## 1. Non-Negotiable Architecture Rules

1. **Single execution path:** Every agent-initiated call to `list_browser_tabs`, `activate_browser_tab`, `verify_target`, `invoke_control`, or `cv_wait_transition` must go through `nikki.agent.gateway.run_action()`. Never invoke `RustControlDriver` directly from planners, intent handlers, LLM tool dispatchers, or UI callbacks.
2. **Explicit backend & browser mode selection:**
   - `NIKKI_COMPUTER_BACKEND=python` (default) vs `native` — never silently fall back from `native` to `python`.
   - `NIKKI_USER_BROWSER=extension` (explicit single-tab extension share) vs `uia` (planned UIA tab strip mode) — never silently switch between them.
3. **No unguarded sidecar surface:** `nikki-ctl.exe` exposes no `shell_exec`, no `run_steps` batching, no URL shell-launch fallback in `activate_browser_tab`, and no raw UI control `value` strings.
4. **Fail closed on sensitive windows:** Blocked system/admin windows, password managers, excluded PIDs (Nikki's own process), and private/incognito browser windows must be rejected both in Rust (`nikki-ctl`) and in Python (`window_guard` / `gateway`).
5. **Optional native packaging:** PyInstaller builds and Python runtime must continue working when `native/nikki-ctl/target/release/nikki-ctl.exe` is absent.

---

## 2. Wiring Phase 2 Operations Through Nikki's Security Pipeline

### Overview of Operations

| Sidecar Op (`nikki-ctl`) | Driver Method (`RustControlDriver`) | Role in Nikki Agent Layer | Recommended Tool / Integration Point |
| --- | --- | --- | --- |
| `list_browser_tabs` | `list_browser_tabs(window="")` | Read-only tab discovery for a real browser window | `user_browser` adapter (`mybrowser_tabs(action="list")` in `uia` mode) or namespaced `uia_list_browser_tabs` — **do not** collide with `_PLANNER`'s existing `list_browser_tabs` spec |
| `activate_browser_tab` | `activate_browser_tab(window, query)` | Switch active tab by title/query (no URL launch) | `user_browser` adapter (`mybrowser_tabs(action="select")` in `uia` mode) or namespaced `uia_activate_browser_tab` |
| `verify_target` | `verify_target(element_id, expected_role="", expected_name="", expected_rect=None)` | Pre-action TOCTOU / staleness / password-field check | Internal adapter/gateway hook (`inspect_target()` before `broker.consume()` and immediately before `invoke_control`) |
| `invoke_control` | `invoke_control(element_id, expected_role="", expected_name="", expected_rect=None)` | Modal-safe (450 ms) UIA invoke after target verification | Backing implementation for `app_click` (non-`desired_state`) in `WindowsAdapter._local()` when backend is `native` |
| `cv_wait_transition` | `cv_wait_transition(timeout_ms=1500, settle_ms=200)` | Bounded visual change/settle wait (cancellable) | Backing primitive for `app_wait` / post-action verification (`verifier.py` / `results.py`), bounded to `100..=5000 ms` timeout and `50..=1000 ms` settle |

### 2.1 `nikki/agent/tool_registry.py`

- **Avoid duplicate tool name collision:** `_PLANNER` already defines `("list_browser_tabs", R, "browser_tabs", LOW)` on the `intent` adapter (`_merge_specs()` raises `ValueError` on duplicate names). Keep `_PLANNER` untouched and route UIA tab ops either through:
  - existing `_USER_BROWSER` `mybrowser_tabs` (`adapter="user_browser"`, permission `"browser_tabs"`, class `NAVIGATE` for `select` / `READ` for `list`), **or**
  - distinct namespaced specs if exposed directly (e.g. `uia_list_browser_tabs` as `R`, `"browser_tabs"`, `LOW` and `uia_activate_browser_tab` as `N`, `"browser_tabs"`, `MED`).
- **Keep `verify_target` and `invoke_control` internal:** Do not give the LLM raw `element_id` tools to bypass `app_click`'s window/control inspection and approval binding. Wire them behind `app_click` (`adapter="windows"`, permission `"win_control"`, class `C`, risk `MED`).
- **Keep `cv_wait_transition` bounded & read-only:** If exposed as part of `app_wait` (`adapter="windows"`, permission `"win_control"`, class `R`, risk `LOW`), keep its timeout bounded and cancellable via `stop_release_inputs`.
- **Check `tier(spec, args)`:** Because `mybrowser_tabs` / `app_click` / `app_wait` already map into `low`/`medium`/`high` tiers in `tool_registry.tier()`, verify `uia_activate_browser_tab` (if added separately) resolves to at least `medium` so strict approval policy applies cleanly.

### 2.2 `nikki/agent/policy.py`

- **Do NOT loosen `_mouse_decision()` or `_SENSITIVE_CHROME_STEMS`:** `_SENSITIVE_CHROME_STEMS` intentionally includes `"chrome"`, `"msedge"`, `"firefox"`, `"brave"`, `"opera"`, and `"vivaldi"` to block raw coordinate clicks on browser chrome. Semantic UIA tab ops must go through `_user_browser()` (or dedicated UIA tab policy branches), never raw `mouse_click`.
- **In `_user_browser()` (for `NIKKI_USER_BROWSER=uia`):**
  - `list` action: `ActionClass.READ` in extension mode, **but** in `uia` mode require `ApprovalBroker` approval if the user has not granted session-level UIA tab-strip access (see Section 3).
  - `select` / `activate_browser_tab`: require `ActionClass.NAVIGATE` (or `ActionClass.INPUT` / `needs_approval=True` under `policy.desktop_needs_approval`). Reject empty or oversized queries (> 120 chars).
  - Continue rejecting `new` URLs failing `_url_decision(url, policy)` and never support shell URL launch fallback from `activate_browser_tab`.
- **In `_windows()` (for `invoke_control` / `app_click`):**
  - Preserve `ui_policy.is_destructive(ctrl)` → `ActionClass.CONSEQUENTIAL` + `_ask(...)`.
  - Preserve `policy.desktop_needs_approval` (strict default) and `policy.click_needs_approval`.
  - Ensure `verify_target` returning `status == "protected"` immediately aborts as forbidden/blocked (never prompts the user to click a password or protected field).

### 2.3 `nikki/agent/approvals.py`

- **Bind approvals to verified target identity:** `element_fingerprint()` already captures `hwnd`, `pid`, `rect`, `runtime_id`, `automation_id`, `title`, `state`, and `states` for `tag == "desktop_control"`. When `WindowsAdapter` uses `RustControlDriver`, populate those fields from the sanitized `nikki-ctl` node snapshot so `ApprovalBroker.action_hash()` locks the approval to the exact control.
- **Map `verify_target` into `gateway.py`'s TOCTOU check:**
  - Right before `broker.consume(req.approval_id, action, fresh_origin, fresh)`, call `driver.verify_target(element_id, expected_role=..., expected_name=..., expected_rect=...)`.
  - If status is `"stale"` or `"not_cached"`, void the approval as `Outcome.CHANGED` and force a fresh observe.
  - If status is `"protected"`, void the approval as `Outcome.REVOKED` / blocked and surface a safe message without leaking the field name.
- **Mask tab titles in approval prompts:** Pass browser tab titles through `mask_value()` / `mask_details()` (120-char cap + digit masking) before placing them in `ApprovalRequest.details`.
- **Double-check inside Rust:** Even after `broker.consume()` succeeds, pass `expected_role`, `expected_name`, and `expected_rect` to `invoke_control(...)` so `nikki-ctl` re-runs `verify_target` immediately before `uia.invoke(&element_id)`.

### 2.4 `nikki/agent/window_guard.py` (and `gateway.py` Preflight)

- **Upgrade `private_browsing` blocking for UIA browser ops:** Today `classify_window()` returns `SensitiveStatus(sensitive=True, category="private_browsing", ..., blocked=False)`. For `list_browser_tabs` and `activate_browser_tab` (and any `NIKKI_USER_BROWSER=uia` call), treat `category in {"blocked_process", "system_admin", "password_manager", "private_browsing"}` as **hard-blocked** (matching `nikki-ctl`'s `blocked_window` error).
- **Extend `gateway.py` preflight trigger:** Today line 248 checks `if preflight is not None and tool.startswith(("mouse_", "app_")):`. Extend that predicate to cover `mybrowser_` (when in `uia` mode), `uia_`, and any exposed tab/CV-wait tool so preflight runs before both approval prompting and execution.
- **Inspect the target HWND, not only foreground:** When `window` targets a background browser window by title/HWND, call `classify_window()` on that target window's `WindowInfo` as well as foreground, so a user cannot read/switch tabs of an unfocused Incognito/InPrivate/Tor or password-manager window.

### 2.5 `nikki/agent/net_guard.py`

- **Tab listing / activation:** `list_browser_tabs` and `activate_browser_tab` operate purely on sanitized window/tab titles via UIA and **must never** shell-launch URLs or open links.
- **Any URL navigation remains strictly gated:** If a follow-up step navigates a browser tab (`mybrowser_navigate`, `mybrowser_tabs(action="new", url=...)`, or `browser_open`), continue enforcing `net_guard.check()` (http/https only, blocks private/loopback/link-local/reserved IPs and `.local`/`.internal` suffixes) and `net_guard.check_dns()`.
- **Origin tagging in audit store:** Leave `origin=""` (or window process tag, never a fabricated URL) for UIA tab events unless a verified `http(s)` origin is actually known from an authorized extension snapshot.

### 2.6 `nikki/agent/adapters.py`

- **`WindowsAdapter` (`adapter="windows"`):**
  - When `driver` is `RustControlDriver`:
    - `app_click` (non-`desired_state`): resolve element from `_observed_elements`, call `verify_target(...)` during `inspect()` / pre-consume, then call `invoke_control(element_id, expected_role=..., expected_name=..., expected_rect=...)`. Translate `stale` / `not_cached` / `protected` errors into clean `ToolOutcome(ok=False, error=...)` messages.
    - `app_wait`: optionally wait on `driver.cv_wait_transition(timeout_ms=..., settle_ms=...)` for visual transition settle checks when waiting for UI state changes after an action. Keep bounds clamped to `100..=5000 ms` / `50..=1000 ms`.
    - Wire task cancel / emergency stop to `driver.stop_release_inputs()` so active `cv_wait_transition` loops abort immediately via `cancel_gen`.
  - Never expose raw `element_id` caches across different `hwnd`s or after a `sidecar_crashed` restart (clear `_observed_elements` / `_observed_hwnd` on restart).
- **`UserBrowserAdapter` (`adapter="user_browser"`):**
  - Add an explicit backend switch inside `user_browser.py` (`mode()` returning `"off" | "extension" | "uia"` from `NIKKI_USER_BROWSER`).
  - Keep `extension` mode unchanged (Playwright MCP `--extension`).
  - In `uia` mode, route `mybrowser_tabs(action="list")` → `driver.list_browser_tabs(window)` and `mybrowser_tabs(action="select")` → `driver.activate_browser_tab(window, query)` through `gateway.run_action()`, refusing unsupported DOM-level tools (`mybrowser_snapshot`, `mybrowser_click`, `mybrowser_type`, etc.) explicitly with `NotSupported` rather than falling back.

---

## 3. Consent Model: `NIKKI_USER_BROWSER=extension` vs `NIKKI_USER_BROWSER=uia`

| Dimension | `NIKKI_USER_BROWSER=extension` | `NIKKI_USER_BROWSER=uia` (Phase 2 Planned) |
| --- | --- | --- |
| **Explicit user consent** | User installs the Playwright browser extension **and** clicks to share one specific tab | User opts into `NIKKI_USER_BROWSER=uia` env/setting **and** approves UIA access via `ApprovalBroker` |
| **Visibility scope** | Single explicitly shared tab (DOM/ARIA tree + page URL) | Browser **window tab strip** across all open tabs in that window (tab titles, active flag, HWND, process name — no DOM, no URLs, no page text) |
| **Private / Incognito / Tor** | Browser extension typically disabled unless user explicitly enables it per-incognito | **Must hard-block** (`window_guard` + Rust `blocked_window`) on InPrivate, Incognito, Private Browsing, and Tor windows |
| **Password managers & admin windows** | Out of scope of shared tab | **Must hard-block** via `window_guard` + Rust `blocked_window` + excluded PID check |
| **Tab switching (`activate_browser_tab`)** | Scoped to shared tab/extension group | Changes visible active tab in user's real browser — **must** enforce `window_guard`, private-window check, and `ApprovalBroker` (unless explicitly allowlisted in policy) |
| **Data minimization** | Page snapshot capped at `_SNAPSHOT_CAP = 6000` chars | Tab titles truncated to `<= 120` chars, masked via `mask_value()` in approval UI, zero raw input values or URLs |
| **Failure behavior** | Returns `user_browser_down` (no fallback) | Fails loudly (`sidecar_missing`, `blocked_window`, `tab_not_found`, `no_foreground_window`) — never falls back to extension, CDP, or shell launch |

**Why approval matters for `uia`:** Reading a browser tab strip reveals titles of *other* open tabs the user did **not** individually share (work email, banking, medical portals, etc.). Therefore `NIKKI_USER_BROWSER=uia` must never be enabled by default and must enforce `window_guard` + private-window blocking + `ApprovalBroker` consent.

---

## 4. CI, Reproducibility & License Compliance Plan

### Current State

- `native/nikki-ctl/Cargo.toml` references `../../external/BUADive/crates/buadive-{core,uia,cursor}` via local path dependencies.
- `external/` is gitignored, so fresh CI runners cannot build `nikki-ctl.exe` today without manual cloning.
- `external/BUADive` is currently checked out at commit `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d` (`version = "4.0.0"`, `authors = ["Ali Sharjeel"]`, `license = "MIT"` in `Cargo.toml`).
- **Missing standalone license file:** `external/BUADive` root has no `LICENSE` file.
- `packaging/nikki.spec` conditionally bundles `native/nikki-ctl/target/release/nikki-ctl.exe` on Windows **only when the file exists** (`nikki.agent.drivers.rust_ctl` is in `hiddenimports` on `win32`). Builds succeed cleanly without `nikki-ctl.exe`.

### Recommended Reproducibility Strategy

1. **Preferred — Minimal vendoring (`native/vendor/buadive/`):**
   - Copy **only** `crates/buadive-core`, `crates/buadive-uia`, and `crates/buadive-cursor` (plus workspace `Cargo.toml` trimmed to those 3 members and a `VENDOR_MANIFEST.md` recording repo URL, commit SHA `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`, date, and SHA-256 hashes).
   - Benefit: keeps repo lean (excludes `buadive-app`, `rune`, `buadive-voice`, `ort`, `reqwest`, `cozy-chess`), avoids pulling unused GUI/ML crates in CI, and guarantees offline reproducible builds via `native/nikki-ctl/Cargo.lock`.
   - Future cleanup option: trim unused `buadive-cursor` indirect deps (`image`, `fontdue`, `tiny-skia`, `arboard`) inside the vendored copy once licensed and reviewed.
2. **Alternative — Git submodule:**
   - Pin `external/BUADive` as a submodule at commit `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`.
   - Tradeoff: simpler upstream sync, but fetches the entire BUADive repo in CI even though only 3 crates are compiled.

### License Verification Gate (Required Before Public Binary Distribution)

Do **not** enable `nikki-ctl.exe` bundling in public release CI until all items below pass:

- [ ] Confirm full upstream **MIT license text** with the BUADive author / upstream repo and save it alongside the vendored crates (e.g. `native/vendor/buadive/LICENSE`).
- [ ] Update `THIRD_PARTY_NOTICES.md` to remove the missing-`LICENSE`-file warning and include the exact MIT copyright notice and license text (or bundle `LICENSE` into `datas` in `packaging/nikki.spec`).
- [ ] Run `cargo license` / `cargo deny check licenses` against `native/nikki-ctl/Cargo.toml` to confirm all transitive dependencies (including `image`, `fontdue`, `tiny-skia`, `arboard`, `windows`, `tokio`, `serde`) are compatible with Nikki's MIT distribution terms.
- [ ] Check CI matrix builds:
  - **Job A (no Rust / absent binary):** PyInstaller builds `Nikki_App` cleanly with `nikki-ctl.exe` absent; smoke test verifies `NIKKI_COMPUTER_BACKEND=python` works.
  - **Job B (MSVC + Rust present):** `cargo test --offline` + `cargo build --release --offline`, then PyInstaller builds `Nikki_App` and asserts `nikki-ctl.exe` is present inside `_internal` / `_MEIPASS` and `default_sidecar_path()` resolves it when `sys.frozen` is True.

---

## 5. Interactive-Desktop Validation Runbook

Non-interactive sandbox desktops have no foreground HWND (`list_windows` returns `0` windows). Before approving Phase 2 for live desktop use, run these checks on an unlocked interactive Windows 10/11 desktop.

### Prerequisites

- MSVC 2022 Build Tools installed (`vcvars64.bat`).
- Release binary built: `native/nikki-ctl/target/release/nikki-ctl.exe`.
- Open a benign test app (e.g., Notepad with unsaved harmless text), one normal Chrome/Edge window with 2–3 public tabs, and optionally one Incognito/InPrivate window.

### Steps (PowerShell)

1. **Verify binary & reject forbidden ops:**
   ```powershell
   .\native\nikki-ctl\target\release\nikki-ctl.exe --version
   '{"id":"bad1","op":"shell_exec","args":{"command":"whoami"}}' | .\native\nikki-ctl\target\release\nikki-ctl.exe
   ```
   Expect version output and `{"code":"unknown_op", ...}`.

2. **Verify Rust unit tests & Python contract tests:**
   ```powershell
   cmd /c '"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul && cargo test --offline --manifest-path native/nikki-ctl/Cargo.toml'
   .venv\Scripts\python.exe -m pytest --noconftest tests/test_rust_ctl_driver.py tests/test_driver_contract.py -vv --tb=short
   ```

3. **Verify live read-only & Phase 2 ops against real windows (via `RustControlDriver`):**
   ```powershell
   $env:NIKKI_COMPUTER_BACKEND = "native"
   .venv\Scripts\python.exe -c "
   from nikki.agent.drivers import make_driver
   d = make_driver()
   print('windows:', d.list_windows())
   print('focused:', d.query_focused())
   print('observe:', d.observe('').raw)
   print('tabs:', d.list_browser_tabs('Chrome'))
   print('cv_wait:', d.cv_wait_transition(timeout_ms=600, settle_ms=100))
   d.stop_release_inputs()
   d.shutdown()
   "
   ```
   Confirm:
   - `list_windows` returns real open windows (excluding Nikki's own PID and system/admin windows).
   - `observe` / `query_controls` return sanitized nodes with **zero** raw input `value` strings and redacted password field metadata.
   - `list_browser_tabs` returns sanitized titles (`<= 120` chars) for normal Chrome/Edge windows.
   - Focus an **Incognito / InPrivate / Password Manager** window and confirm `observe`, `list_browser_tabs`, `activate_browser_tab`, and `cv_wait_transition` all return `blocked_window`.
   - Test `verify_target` on a real Notepad control: `matched` before change, `stale` after moving/closing window, `protected` on a password input field.
   - Test `invoke_control` on a harmless Notepad button (with matching `expected_*`), and confirm mismatch aborts without clicking.
   - Test `activate_browser_tab` switches to a valid open tab and returns `tab_not_found` for a missing query without launching any URL/shell.
   - Trigger `stop_release_inputs` during an active `cv_wait_transition` and confirm prompt cancellation.
   - Confirm zero orphan `nikki-ctl.exe` processes remain after `shutdown()` (`Get-Process nikki-ctl -ErrorAction SilentlyContinue`).

4. **Verify PyInstaller optional-bundling behavior:**
   ```powershell
   .venv\Scripts\python.exe -c "import ast, pathlib; ast.parse(pathlib.Path('packaging/nikki.spec').read_text(encoding='utf-8'))"
   ```
   - With `nikki-ctl.exe` absent (temporarily renamed): confirm PyInstaller build succeeds and Nikki runs with `NIKKI_COMPUTER_BACKEND=python`.
   - With `nikki-ctl.exe` present: confirm `nikki-ctl.exe` is bundled next to frozen app root (`_MEIPASS`) and `default_sidecar_path()` resolves it.
   - Confirm `NIKKI_COMPUTER_BACKEND=native` with the exe removed fails loudly with `sidecar_missing` (no silent fallback).
