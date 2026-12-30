# Nikki + BUADive Integration Plan

> **STOP NOTICE:** This document is strictly a **PLAN**. **No code changes, builds, installs, or git operations were performed** as part of this audit. Explicit approval is required before starting any pre-P3-R2 fixes, Step 0.2 re-validation, or P3-R2 implementation.

---

## 1. Executive Summary (10 Deliverable Points)

1. **Architecture Strategy:** Reuse and extend the existing `native/nikki-ctl` (`nikki-ctl.exe`, `1.19 MiB` release) rather than introducing a second sidecar.
2. **Crate Scope:** Link only `buadive-core`, `buadive-uia`, and `buadive-cursor`. Exclude `buadive-agent`, `buadive-providers`, `buadive-app`, and `buadive-voice`.
3. **Authoritative Control Plane:** Nikki (Python) remains the sole planner, voice interface, memory owner, and policy/security authority (`gateway.py`, `approvals.py`, `window_guard.py`, `results.py`).
4. **Current Status:** Phase 1 (POC), Phase 2 (wiring), and **P3-R1** (6 UIA pattern actions) are implemented. **P3-R2** (native mouse & keyboard) is **NOT started**.
5. **Critical Blocker:** `nikki/agent/window_guard.py:190` checks `hasattr(target, "title")`, which is always `True` for Python `str` (`str.title`), causing string targets from `gateway.py:249` to fail open (`sensitive=False, blocked=False`).
6. **Step 0.2 Live Validation:** **INCOMPLETE** — Tests B, D, F pass; Test A fails (`RustControlDriver.focus()` raises `NotSupported`, `query_focused()` returned `null`); Tests C & E hit the `window_guard.py:190` bug.
7. **IPC Design:** Extend strict stdio JSON-lines protocol v1 (`64 KiB` max line) with fast-path `ping`, `stop_release_inputs`, `shutdown`, `cancel_gen` epoch, and structured error codes.
8. **Security Guarantees:** Enforce no Gateway/ApprovalBroker/Window Guard bypass, `val="[PROTECTED]"` + zero raw `value` emission, `emergency_release_all_inputs()` + `_KillOnCloseJob` lifecycle safety, and fail-closed `UNVERIFIED` outcomes.
9. **Performance Baseline:** Release exe `1,243,648` B (`1.19 MiB`), `165` Rust packages in `Cargo.lock`, `31` Python entries in `requirements.txt`, `1` sidecar process, zero Docker requirement.
10. **Documentation Drift:** `PHASE3_IMPLEMENTATION_REPORT.md` cites a stale exe size (`1,145,856` B vs current `1,243,648` B) and should be refreshed after Step 0.2 passes.

---

## 2. File Inventory: Reuse, Modify, New

### BUADive Files to Reuse (Read-Only Upstream Crates)
- `external/BUADive/crates/buadive-core/src/`: `lib.rs`, `config.rs`, `steer.rs`, `trace.rs`, `network.rs`, `app_notes.rs`, `paths.rs`.
- `external/BUADive/crates/buadive-uia/src/`: `lib.rs`, `engine.rs`, `engine/windows.rs`, `chromium.rs`, `helper.rs`, `types.rs`, `watcher.rs`, `watcher/windows.rs`.
- `external/BUADive/crates/buadive-cursor/src/`: `lib.rs`, `input.rs`, `input/windows.rs`, `screenshot.rs`, `screenshot/windows.rs`, `som.rs`, `cv_watch.rs`, `lens.rs`, `lens/windows.rs`, `apps.rs`, `apps/windows.rs`, `clipboard.rs`, `clipboard/windows.rs`, `panel/windows.rs`, `overlay.rs`.

### Existing Nikki Files to Modify (When Approved)
- `nikki/agent/window_guard.py` — fix line `190` (`hasattr(target, "title")` bug so `str` targets cannot fail open).
- `nikki/agent/drivers/rust_ctl.py` — implement P3-R2..R4 methods currently raising `NotSupported` (`focus`, `click_control`, `click_point`, `send_keys`, `hotkey`, `scroll`, and later `drag`, `move`, `open_app`, `close_app`, `manage_window`, `screen_info`, `clipboard_read`, `clipboard_write`).
- `native/nikki-ctl/src/main.rs` — dispatch P3-R2..R4 IPC ops with `cancel_gen`, timeouts, and pre-action `verify_target_before_action()`.
- `native/nikki-ctl/src/protocol.rs` — define request/response schemas and structured error codes for P3-R2..R4.
- `tests/test_rust_ctl_driver.py` — add unit and mock-sidecar tests for `focus`, `query_focused`, P3-R2 input ops, cancellation, and error paths.
- `tests/test_buadive_phase2_wiring.py` — add regression tests verifying `window_guard.py:190` blocks string targets for private browsers, password managers, UAC, and admin tools.
- `docs/nikki-buadive/PHASE3_IMPLEMENTATION_REPORT.md` — update stale binary size (`1,145,856` B → `1,243,648` B / latest release build).

### New Files Required
- **None required for P3-R2** — existing `native/nikki-ctl/src/{main.rs,protocol.rs,tabs.rs}` and `nikki/agent/drivers/rust_ctl.py` are sufficient.
- **Optional (only if `main.rs`/`protocol.rs` grow too large):** split P3-R2 native input handlers into `native/nikki-ctl/src/input.rs` during implementation.

---

## 3. Phased Implementation Sequence (PLAN ONLY)

### Phase 0 (Pre-P3-R2 Fixes & Step 0.2 Re-validation)
1. Fix `nikki/agent/window_guard.py:190` so `inspect_target_window(str)` properly resolves `WindowInfo` or fails closed instead of hitting `str.title`.
2. Add unit tests covering string targets (HWND, title, process name) for UAC, admin tools, password managers, and private browser windows.
3. Investigate and fix Test A failures (`RustControlDriver.focus()` raising `NotSupported` and `query_focused()` returning `null`).
4. Rebuild `native/nikki-ctl` release binary if Rust changes are made, and re-run **Step 0.2** live desktop validation (Tests A–F).
5. Refresh `PHASE3_IMPLEMENTATION_REPORT.md` with the verified release binary size and Step 0.2 results.

### Phase P3-R2 (Native Mouse & Keyboard Input)
1. Add IPC schemas in `native/nikki-ctl/src/protocol.rs` for `click_control`, `click_point`, `send_keys`, `hotkey`, `drag`, `move`, and wheel `scroll`.
2. Wire handlers in `native/nikki-ctl/src/main.rs` using `buadive-cursor::input::windows` (`SendInput`), pre-action `verify_target_before_action()`, `cancel_gen` checks, explicit UIPI error reporting when `SendInput == 0`, and `emergency_release_all_inputs()` on cancel/EOF/shutdown.
3. Implement matching methods in `nikki/agent/drivers/rust_ctl.py`, keeping all calls routed through `gateway.py`, `window_guard.py`, and `ApprovalBroker`.
4. Validate with unit tests, mock sidecar tests, and live desktop smoke checks.

### Phase P3-R3 (Screenshots, Overlay & CV Enhancements)
1. Wire `observe(screenshot=True)` using `buadive-cursor/src/screenshot/windows.rs` (GDI `StretchBlt` / `PrintWindow` / `BitBlt`) and optional Set-of-Mark (`som.rs`).
2. Keep `WDA_EXCLUDEFROMCAPTURE` enforced on any overlay window.

### Phase P3-R4 (Apps, Window Management & Clipboard)
1. Wire `open_app`, `close_app`, `manage_window`, `screen_info`, `clipboard_read`, `clipboard_write` behind `gateway.py` and `ApprovalBroker`.
2. Keep self-launch blocking from `apps/windows.rs` and `CF_HDROP` safety from `clipboard/windows.rs`.

---

## 4. Testing Strategy

- **Rust unit tests (`cargo test`):**
  - Existing upstream coverage: `buadive-core` (`44` tests; `43` runnable on Windows), `buadive-uia` (`9+` inline unit tests), `buadive-cursor` (`18` inline unit tests + `1` `#[ignore]` `tests/overlay.rs`).
  - `native/nikki-ctl`: add unit tests for new P3-R2..R4 request validation, `cancel_gen` rejection, `verify_target_before_action()`, and zero raw `value` serialization.
- **Python unit tests (`pytest`):**
  - `window_guard.py` regression tests (string targets, private browser, password manager, UAC, admin tools).
  - `gateway.py` / `approvals.py` tests confirming TTL, action-hash binding, single-use `consume()`, and `UNVERIFIED` status on desktop failures.
  - `rust_ctl.py` tests for every new driver method and loud failure on missing binary / crash / timeout / malformed JSON.
- **Mock sidecar IPC tests:**
  - Exercise `RustControlClient` against a fake stdio JSON-lines process covering fast-path `stop_release_inputs`, `shutdown`, timeouts, oversized lines (`> 64 KiB`), and malformed JSON.
- **Live desktop smoke validation:**
  - Re-run Step 0.2 (Tests A–F) against real Windows desktop windows (Notepad / sandbox target / browser) after Phase 0 fixes and again after P3-R2.

---

## 5. Risks, Mitigations & Unresolved Questions

| Risk / Question | Details | Mitigation / Next Step |
| --- | --- | --- |
| **`window_guard.py:190` fail-open bug** | `hasattr(target, "title")` is always `True` for `str`, bypassing `WindowInfo` checks. | **Must fix first** before Step 0.2 re-run or any P3-R2 work. |
| **Hardcoded fallback paths in `buadive-core`** | `config.rs:default_voice_paths` contains hardcoded fallback `C:\Users\alish\AppData\Local` and `C:\AppsNew\LocalJarvis\...`. | Confirm `nikki-ctl` never invokes `default_voice_paths`; do not copy BUADive voice config into Nikki. |
| **Plaintext BYOK config in `buadive-core`** | `%APPDATA%\BUADive-Computer\config.json` stores BYOK API keys in plaintext JSON. | Nikki does not use `buadive-providers` or BUADive's `config.json`; keep API keys in Nikki's existing secret storage. |
| **`buadive-voice` exclusion** | `buadive-agent` depends on `buadive-voice` in `Cargo.toml:12` (tests/arena/bench) and `buadive-app` is tightly coupled to it. | Keep both crates excluded from `native/nikki-ctl`. |
| **`buadive-app` Rune UI vs Nikki UI** | `buadive-app` uses Rune + `tiny-skia` + native Win32 notch/tray (not Tauri/WebView2/egui). | Do not embed `buadive-app`; Nikki retains its own UI and confirmation surfaces. |
| **Dirty working tree & `target/` files** | `2,804` entries under `native/nikki-ctl/target/` in Nikki repo working tree. | Ensure `target/` stays gitignored and never committed. |
| **Stale docs** | `PHASE3_IMPLEMENTATION_REPORT.md` reports `1,145,856` B vs current `1,243,648` B. | Update doc only after Phase 0 rebuild and Step 0.2 re-validation. |

---

## 6. STOP Notice

**No production code, BUADive source, existing documentation, or git state has been modified.**  
This deliverable completes the read-only architecture and integration planning phase.  
**Awaiting explicit user approval before:**
1. Fixing `nikki/agent/window_guard.py:190` and re-running Step 0.2 validation.
2. Starting **P3-R2** (native mouse & keyboard input) or any subsequent phase.
