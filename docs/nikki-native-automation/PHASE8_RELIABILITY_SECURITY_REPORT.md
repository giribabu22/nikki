# Phase 8 — Reliability, Performance & Security Verification Report

**Date**: 2026-12-29  
**Auditor**: `p8-hardening` (read-only audit + offline test verification)  
**Verdict**: **`PASS`** (after 3 defects found during audit were fixed by `p6-unify` and re-verified)

---

## 1. Executive Summary

Independent verification of the clean-room MIT Rust workspace (`native/Cargo.toml`) and Python execution layer (`nikki/`) confirms **zero `buadive-*` / `arboard` / `clipboard-win` dependencies**, **zero copyleft/unknown/BSL-1.0 licenses**, **91/91 Rust workspace tests passing**, **0 Clippy errors** (7 non-blocking style/unused-import warnings), **ruff clean**, **449/449 targeted Python tests passing** initially plus **111/111 re-verification tests passing** (including 2 new regressions for Phase 8 fixes), and a **-303,104 B (-16.0%)** release binary size reduction.

During the audit, **3 concrete defects** were caught before PASS and fixed by `p6-unify` (#35 -> #36):

1. **BLOCKING** — `nikki/agent/drivers/rust_ctl.py:130-135`: `default_sidecar_path()` still resolved to the legacy standalone path `native/nikki-ctl/target/{release,debug}/nikki-ctl.exe` (which still contains the stale `1,897,472` B BUADive-linked binary on disk). Updated to `native/target/{release,debug}/nikki-ctl.exe`; live resolution now returns `native\target\release\nikki-ctl.exe` (`1,594,368` B).
2. **HIGH (`G-01`)** — `nikki/agent/control.py:347-349`: `sync_user_browser()` still called `user_browser.enabled()` instead of `user_browser.any_enabled()`, which would remove `UserBrowserAdapter` when `NIKKI_USER_BROWSER=uia`. Updated to `user_browser.any_enabled()`.
3. **MEDIUM** — `packaging/nikki.spec:110-112`: `_nikki_ctl_exe` still pointed to `ROOT / "native" / "nikki-ctl" / "target" / "release" / "nikki-ctl.exe"` with an outdated BUADive comment. Updated to `ROOT / "native" / "target" / "release" / "nikki-ctl.exe"`.

---

## 2. Dependency & License Audit

### 2.1 Zero `buadive-*` / `arboard` / `clipboard-win` Check

Searched `native/Cargo.toml`, `native/Cargo.lock`, `native/nikki-ctl/Cargo.toml`, `native/nikki-ctl/src/*.rs`, `native/crates/nikki-*/Cargo.toml`, and `native/crates/nikki-*/src/*.rs` for `buadive|arboard|clipboard-win|tiny-skia|error-code`:

- **`native/Cargo.toml` / `native/Cargo.lock` / `native/nikki-ctl/Cargo.toml` / `native/crates/nikki-*/Cargo.toml`**: **0 matches**.
- **Source hits (all benign comments or denylist string)**:
  - `native/nikki-ctl/src/native_actions.rs:678-679`: `"buadive"` defense-in-depth launch-block string literal (and explanatory comment).
  - `native/crates/nikki-desktop/src/clipboard.rs:1`: doc comment noting zero `arboard` dependency.
  - `native/crates/nikki-desktop/src/lib.rs:3`: doc comment noting clean-room replacement of `buadive-cursor`.
- **`nikki/`, `tests/`, `packaging/`**: 0 remaining `nikki-ctl/target` path references after fix #36.

### 2.2 License Audit (`cargo metadata --manifest-path native/Cargo.toml --offline`)

- **Total resolved packages**: `61` (`54` reachable on `x86_64-pc-windows-msvc` per Phase 7; all `61` including cross-arch `windows_*` target crates audited here).
- **Workspace crates (5/5 `MIT`)**: `nikki-browser 0.1.0`, `nikki-ctl 0.1.0`, `nikki-desktop 0.1.0`, `nikki-uia 0.1.0`, `nikki-vision 0.1.0`.
- **GPL / AGPL / LGPL / MPL / SSPL / Unknown / Empty**: **0** (`[]`).
- **`BSL-1.0` remaining**: **0** (`arboard`, `clipboard-win`, `error-code` completely eliminated).
- **License breakdown (61 total packages)**:
  - `MIT OR Apache-2.0`: 38
  - `MIT`: 9
  - `Apache-2.0 OR MIT`: 2
  - `Unlicense OR MIT`: 2
  - `MIT OR Zlib OR Apache-2.0`: 2
  - `MIT OR Apache-2.0 OR Zlib`: 2
  - `BSD-3-Clause OR Apache-2.0`: 2 (`moxcms 0.8.2`, `pxfm 0.2.5`)
  - `0BSD OR MIT OR Apache-2.0`: 1 (`adler2 2.0.1`)
  - `Zlib OR Apache-2.0 OR MIT`: 1 (`bytemuck 1.25.2`)
  - `Zlib`: 1 (`zlib-rs 0.6.10`)
  - `(MIT OR Apache-2.0) AND Unicode-3.0`: 1 (`unicode-ident 1.0.27`)

---

## 3. Release Binary Size & Metadata

| Artifact | Path | Size (bytes) | Delta | Notes |
| --- | --- | ---: | ---: | --- |
| **Old BUADive-linked binary** | `native/nikki-ctl/target/release/nikki-ctl.exe` | `1,897,472` | baseline | Legacy timestamp `2026-12-29 10:42:14`; **no longer referenced** |
| **New clean-room binary** | `native/target/release/nikki-ctl.exe` | **`1,594,368`** | **`-303,104` (-16.0%)** | Timestamp `2026-12-29 13:23:34`; resolved by `default_sidecar_path()` |

- **SHA256**: `1EFB80A1C0B6F193242124B5AF31AA2E6F18F89F2A2651977F1291C6E61EF5B2`
- **Python resolution check**: `default_sidecar_path()` -> `C:\Users\durga\Desktop\my-world\nikki\native\target\release\nikki-ctl.exe` (`1,594,368` B).

---

## 4. Offline Verification Suite Results

| Check | Command | Result |
| --- | --- | --- |
| **Rust workspace tests** | `cargo test --manifest-path native/Cargo.toml --workspace --offline` | **`91 passed, 0 failed`** (`nikki-browser`: 9, `nikki-ctl`: 42, `nikki-desktop`: 12, `nikki-uia`: 14, `nikki-vision`: 14, doc-tests: 0) |
| **Rust clippy** | `cargo clippy --manifest-path native/Cargo.toml --workspace --all-targets --offline` | **`exit 0`, 0 errors**, 7 unique non-blocking warnings (`nikki-vision` test: 1, `nikki-desktop`: 5, `nikki-ctl`: 1 unused `CV_H`/`CV_W` in `window_capture.rs:4`) |
| **Python lint** | `.venv\Scripts\ruff.exe check nikki tests` | **`All checks passed!`** (`exit 0`) |
| **Python targeted suite (12 files)** | `pytest -q -k "not test_live_nikki_ctl_" test_native_phase6_gaps.py test_rust_ctl_driver.py test_native_action_bridge.py test_security_remediation_py.py test_buadive_phase2_wiring.py test_phase6_unification.py test_agent_policy.py test_agent_window_guard.py test_agent_actions.py test_agent_apps.py test_core_desktop_controls.py test_win32_windows.py` | **`449 passed, 0 failed`** (`exit 0`, 55s) |
| **Post-fix Python re-verify (5 files)** | `pytest -q -k "not test_live_nikki_ctl_" test_native_phase6_gaps.py test_rust_ctl_driver.py test_buadive_phase2_wiring.py test_phase6_unification.py test_security_remediation_py.py` | **`111 passed, 0 failed`** (`exit 0`, 26s; includes 2 new tests for #36 -> **451** total across the 12 files) |

---

## 5. Security & Reliability Invariants

### 5.1 Core Runtime Invariants

| Invariant | Verification Evidence | Status |
| --- | --- | --- |
| **Unified `InputTracker` coverage** | `native_actions.rs` routes mouse/VK/type `SendInput` through `nikki_desktop::{send_mouse_button_with_tracker, ButtonGuard::global, send_vk_with_tracker, type_unicode_text}`. | **PASS** |
| **Emergency release** | `main.rs:150` (`release_and_cancel`) and `native_actions.rs:983` (`Drop` guard on `execute`) call `desktop::emergency_release_all_inputs()`; `held_inputs_count()` wired at `main.rs:1153`. | **PASS** |
| **`PrintWindow`-only CV / zero desktop DC** | Zero `BitBlt`, `StretchBlt`, `GetDC(None)`, `GetWindowDC` calls in `native/nikki-ctl/src/{window_capture,native_actions,main}.rs` or `native/crates/nikki-desktop/src/*.rs`. `window_capture.rs:54` uses `PrintWindow(..., PRINT_WINDOW_FLAGS(2))`. | **PASS** |
| **Least-privilege foreground focus** | Zero `AllowSetForegroundWindow` / `ASFW_ANY` calls in `nikki-desktop/src/window.rs` (only comments explicitly prohibiting it). | **PASS** |
| **Zero raw `value` emission** | `protocol.rs::sanitize_node` redacts protected/secret fields and emits `has_value` only; `main.rs::format_verified_pattern_result` never leaks raw values. Verified by Rust unit tests (`sanitizes_nodes_tabs_verify_and_cv_reports`, `format_verified_pattern_result_never_leaks_and_refuses_fallback`). | **PASS** |
| **`_KillOnCloseJob` orphan protection** | `nikki/agent/drivers/rust_ctl.py:139-229` initializes and assigns `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` and now logs `log.warning(...)` on init/assign failure (`G-08`). | **PASS** |

### 5.2 Phase 6/8 Integration Gaps (`G-01`–`G-10`)

| ID | Summary | Status |
| --- | --- | --- |
| **G-01** | `user_browser.any_enabled()` used in both `task_runner.py:2840` and (after #36) `control.py:347-349`. | **PASS** |
| **G-02** | `verifier.py` keeps `sent: true, verified: false` strictly `Verdict.UNCERTAIN`; `native_actions.rs` verifies post-action state for `Focus` and `Manage` honestly. | **PASS** |
| **G-03** | `NativeRequest` still requires `hwnd > 0 && pid > 0` for `launch`/`screen_info`/`clipboard_*` to stay fail-closed and wire-compatible with `_native()` and `test_native_action_bridge.py`. | **PARTIAL / DEFERRED** |
| **G-04** | `adapters.py` tracks `_observed_pid`, fails closed with `target_not_cached` on cache miss, and forwards `expected_hwnd`/`expected_pid` on non-pointer actions (`rust_ctl.py` kwargs wired). | **PASS** |
| **G-05** | `rust_ctl.py:701-730` reads exact UTF-8 byte length via `raw_buf.readline(MAX_LINE_BYTES + 1)`, validates UTF-8, and calls `self.terminate_force()` on framing error. | **PASS** |
| **G-06** | `rust_ctl.py:432` validates `name_hint` length in UTF-8 bytes matching `protocol.rs`. | **PASS** |
| **G-07** | `rust_ctl.py` unregisters `atexit` handler and resets `_atexit_registered` in `close()`. | **PASS** |
| **G-08** | `_KillOnCloseJob` emits `log.warning(...)` on init/assign failures (`rust_ctl.py:152-218`). | **PASS** |
| **G-09** | `_stderr_loop` stores `redact_text(text)[:400]` (`rust_ctl.py:690`). | **PASS** |
| **G-10** | `results.py` maps structured sidecar/driver error codes explicitly instead of collapsing to `"execution_failure"`. | **PASS** |

### 5.3 Security Regression Findings (`F-01`–`F-17`)

- **`F-01`–`F-14`**: All **14/14** regression suites verified **`PASS`** across `cargo test` (`42/42` in `nikki-ctl`, including launch blocklist/alias/`.lnk`, hotkey modifier RAII guard, guarded `PrintWindow` CV loop, strict point target, clipboard sequence/owner gate, screenshot pre/post password scan, tab allowlist/sensitive filter, verify verdict guard) and Python `test_security_remediation_py.py` (`PASS` in both the 12-file run and post-fix re-verify).
- **`F-15` (Low — OPEN / Deferred)**: `nikki/agent/policy.py:792-795` still auto-allows `clipboard_read` and `clipboard_write` even when `desktop_needs_approval=True`. Tracked as a follow-up policy hardening item.
- **`F-16` (Low — RESOLVED)**: Byte-accurate `MAX_LINE_BYTES` framing and fail-closed UTF-8/protocol handling implemented in `rust_ctl.py:701-730` (same fix as `G-05`).
- **`F-17` (Info — OPEN / Awaiting User Cleanup)**: Legacy `native/nikki-ctl/target/` (`1,897,472` B old exe + build artifacts), stale `native/nikki-ctl/Cargo.lock`, untracked `native/crates/buadive-*`, and gitignored `external/BUADive/` remain on disk pending user-confirmed deletion. `native/target/` should be added to `.gitignore` before committing build outputs.

---

## 6. Non-Blocking Follow-Ups

1. Remove legacy `native/crates/buadive-*`, `external/BUADive/`, `native/nikki-ctl/Cargo.lock`, and `native/nikki-ctl/target/` once user confirms.
2. Add `native/target/` to `.gitignore`.
3. Optionally address `F-15` (`clipboard_read`/`clipboard_write` approval under `desktop_needs_approval=True`), `G-03` (foreground-optional `launch`/`screen_info`/`clipboard_*`), and the 7 non-blocking Clippy lints (`cargo clippy --fix` safe cleanup).

---

**Ready for Phase 9 live Windows smoke testing** against `native/target/release/nikki-ctl.exe` (`1,594,368` B, SHA256 `1EFB80A1C0B6F193242124B5AF31AA2E6F18F89F2A2651977F1291C6E61EF5B2`).
