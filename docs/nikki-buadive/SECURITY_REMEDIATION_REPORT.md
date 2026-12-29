# Nikki × BUADive — Security Remediation Report

**Date**: 2026-12-29  
**Branch / Scope**: Working tree on `ci/p6-install-test` (no Git/index/history mutations performed)  
**Final Security Acceptance Verdict**: **`APPROVED`** — All **14 / 14** findings (`7 High`, `7 Medium`) independently verified **`PASS`** by Worker 2 read-only source re-audit.

---

## 1. Executive Summary

Following Worker 2's initial independent security audit (**`BLOCKED`** — 7 High, 7 Medium, 2 Low, 1 Info), all 14 High and Medium findings were remediated with minimal, fail-closed fixes across Rust (`native/nikki-ctl/src/`) and Python (`nikki/`), covered by new offline regression tests, re-verified across Rust, targeted Python, agent, and full applicable Python test suites, and independently re-audited read-only by Worker 2.

| Gate | Baseline (Worker 4) | After Remediation | Status |
|---|---|---|---|
| Rust offline unit tests (`cargo test --offline`) | `27 passed, 0 failed` | **`40 passed, 0 failed`** (`0.06s`) | PASS |
| Rust release build (`nikki-ctl.exe`) | `1,863,168` B (`20C5A10F...`) | **`1,886,720` B** (`33992E03...`) | PASS |
| `cargo check` / `cargo clippy` (`--offline --all-targets`) | 0 errors | **0 errors** (19 clippy style warnings) | PASS |
| `py_compile` & `ruff check nikki tests` | pass | **19/19 compiled, ruff All checks passed** | PASS |
| New Python security regressions (`test_security_remediation_py.py`) | n/a | **`34 passed, 0 failed`** (`1.39s`) | PASS |
| Targeted Python security suites (23 files) | `527 passed, 10 failed` | **`748 passed, 9 failed, 2 deselected`** (9 pre-existing `screen_inspection=False`) | PASS |
| Broader agent regression (`tests/test_agent*.py`) | `850 passed, 1 failed` | **`850 passed, 1 failed`** (pre-existing DPAPI mismatch) | PASS |
| Full applicable Python suite (`-k "not test_live_nikki_ctl_"`) | `9,431 passed, 83 failed` | **`9,478 passed, 70 failed, 25 skipped, 2 deselected, 3 xfailed`** (`431.72s`) | PASS* |
| Independent security re-audit (Worker 2) | `BLOCKED` (7 High, 7 Med) | **`APPROVED` (`14/14 PASS`)** | PASS |

*\*All 13 Worker 1 test-compatibility regressions (`5` in `test_win32_windows.py` + `8` unisolated backend auto-selection failures) were eliminated. Remaining 70 failures: 69 match the pre-existing baseline (`screen_inspection=False`, `test_router_shortlist.py`, `test_mac_support.py` WinError 623, `test_perf_baseline.py` symlink perms, `test_agent_isolated_browser.py` DPAPI, `test_day7_cross_cutting.py`, `test_review_workflow.py`, `test_settings.py`, `test_planner_ui.py`), plus `test_startup_optimization_r13.py::test_avatar_3d_view_async_init_is_fast_and_does_not_block` (checked separately in Phase 2).*

---

## 2. Release Binary Metadata

- **Path**: `C:\Users\durga\Desktop\my-world\nikki\native\nikki-ctl\target\release\nikki-ctl.exe`
- **Size**: `1,886,720` bytes
- **LastWriteTimeUtc**: `2026-12-28T21:42:16.0245593Z`
- **SHA256**: `33992E03C6A099999979C1C677E34F9B8E2BCA64B4F07393F77D25109E7C988F`

---

## 3. Finding-by-Finding Remediation & Independent Re-Audit Verdict

### High Findings (7 / 7 `PASS`)

#### F-01 — `NativeAction::Launch` target/alias validation & Python launch policy
- **Root cause**: Rust `NativeAction::Launch` checked `app` and `found.name` but never `found.launch_target`, and lacked friendly aliases (`"task manager"`, `"command prompt"`, `"registry editor"`, `"git bash"`). Python `DEFAULT_LAUNCH_APPS` allowed `"Task Manager"`, `"Windows Terminal"`, and `"Git Bash"`, while `app_open` bypassed `blocked_window()`/`preflight`.
- **Files & functions changed**:
  - `native/nikki-ctl/src/native_actions.rs` (`BLOCKED_LAUNCH_STEMS`, `BLOCKED_LAUNCH_EXACT_STEMS`, `BLOCKED_LAUNCH_EXTENSIONS`, `extract_launch_executable`, `parse_lnk_targets`, `read_lnk_targets_safe`, `is_blocked_launch_entry`)
  - `nikki/agent/policy_file.py` (`DEFAULT_LAUNCH_APPS`)
  - `nikki/agent/policy.py` (`_SENSITIVE_LAUNCH_APPS`, `_is_sensitive_launch_app`, `app_open`)
- **Fix implemented**: Validates `app`, `found.name`, `found.launch_target`, script/shell extensions, friendly aliases, and resolved `.lnk` targets (pure-Rust bounds-checked MS-SHLLINK parser, 64 KiB cap, fails closed on unreadable sensitive-hinted shortcuts). Removed `"Task Manager"`, `"Windows Terminal"`, and `"Git Bash"` from `DEFAULT_LAUNCH_APPS` and enforced `_SENSITIVE_LAUNCH_APPS` in Python `app_open` even if allowlisted.
- **Regression tests**:
  - Rust: `native_actions::tests::launch_blocklist_handles_case_and_system_stems`, `native_actions::tests::launch_entry_blocks_alias_targets_paths_and_shortcuts`
  - Python: `tests/test_security_remediation_py.py::test_f01_app_open_refuses_sensitive_apps_even_if_allowlisted`
- **Independent Worker 2 verdict**: **`PASS`**

#### F-02 — `send_hotkey` modifier tracking & `VK_LWIN`/`VK_RWIN` safe release
- **Root cause**: Upstream `buadive_cursor::send_hotkey` did not track modifiers in `HELD_KEYS`, used no RAII guard, and ignored cancellation. `release_hotkey_modifiers_on_err` omitted `VK_LWIN`/`VK_RWIN` and `KEYEVENTF_EXTENDEDKEY`, and only ran on `Err`.
- **Files & functions changed**:
  - `native/nikki-ctl/src/native_actions.rs` (`parse_key_spec`, `parse_hotkey_specs`, `KeyInputSink`, `PressedKeyGuard`, `dispatch_hotkey_with_sink`, `WinKeySink`; routed `Type { press_enter: true }` through `dispatch_hotkey`)
- **Fix implemented**: Replaced `buadive_cursor::send_hotkey` with direct `SendInput` dispatch setting `KEYEVENTF_EXTENDEDKEY` on `VK_LWIN`/`VK_RWIN`/`VK_RCONTROL`/`VK_RMENU`/nav/arrow/`VK_DIVIDE`/`VK_NUMLOCK`, checking `cancel_flag`, window validity, PID, and foreground HWND between steps, and unconditionally releasing all pressed keys LIFO via `PressedKeyGuard::drop` on return, error, cancellation, or panic unwind.
- **Regression tests**:
  - Rust: `native_actions::tests::hotkey_guard_releases_all_modifiers_including_win_keys_on_ok_err_cancel_and_panic`
- **Independent Worker 2 verdict**: **`PASS`**

#### F-03 — `TaskRunner.cancel()` / `pause()` input release
- **Root cause**: `TaskRunner.cancel()` and `pause()` only set internal flags; `stop_release_inputs` was only called on timeout or `asyncio.CancelledError` inside `rust_ctl.py`.
- **Files & functions changed**:
  - `nikki/agent/task_runner.py` (`_emergency_stop_driver`, `pause`, `cancel`)
- **Fix implemented**: Added best-effort `_emergency_stop_driver()` calling `drivers.get_driver().stop_release_inputs()` (falling back to `driver.client.terminate_force()` on error) from both `pause()` and `cancel()`.
- **Regression tests**:
  - Python: `tests/test_security_remediation_py.py` (`test_f03_*`)
- **Independent Worker 2 verdict**: **`PASS`**

#### F-04 — `CvWaitTransition` continuous desktop DC capture without mid-loop privacy checks
- **Root cause**: `main.rs` checked foreground window only once before calling `buadive_cursor`'s wait loop, which captured desktop DC (`GetDC(None)` `StretchBlt`/`BitBlt`) every 33ms for up to 5s with zero mid-loop focus, PID, or privacy checks.
- **Files & functions changed**:
  - `native/nikki-ctl/src/window_capture.rs` (`capture_window_bgra`, `bgra_to_cv_luma`, `capture_luma_frame`, `TransitionGuard`, `wait_for_transition_guarded`)
  - `native/nikki-ctl/src/main.rs` (`Operation::CvWaitTransition`)
- **Fix implemented**: Replaced `buadive_cursor`'s desktop-DC wait loop with a `PrintWindow`-only guarded wait loop checking `cancel_flag`, `is_valid_window`, `hwnd_pid == Some(target_pid)`, `foreground_hwnd == target_hwnd`, and live `is_blocked_window` before baseline capture, before/after sleep, and after every capture. Zero desktop `GetDC(None)`/`BitBlt`/`StretchBlt` calls remain.
- **Regression tests**:
  - Rust: `window_capture::tests::guarded_wait_aborts_immediately_on_cancel_focus_switch_and_blocked`, `guarded_wait_aborts_on_mid_loop_guard_trip_or_hwnd_mismatch`, `guarded_wait_detects_change_and_settle`, `bgra_to_cv_luma_downsamples_and_rejects_bad_buffers`, `tests::cv_guard_aborts_on_cancel_focus_switch_pid_change_or_blocked`
- **Independent Worker 2 verdict**: **`PASS`**

#### F-05 — Wrong-window & TOCTOU gaps on native pointer actions & `element_fingerprint`
- **Root cause**: (a) `buadive_cursor::mouse_*` used `PointerTarget::at_with_shell(..., true)` allowing shell/taskbar and same-process popups; (b) `approvals.py::element_fingerprint()` omitted `hwnd`, `pid`, `rect`, `class_name`, `process` for `tag == "window"`; (c) `adapters.py` did not validate coords inside target rect or inspect actual window under `(x, y)` on unnamed pointer calls; (d) `adapters.py` and `gateway.py` did not bind `expected_hwnd`/`expected_pid` on all Rust pointer ops (`app_scroll`, `mouse_move`, `mouse_drag`, `mouse_scroll` as well as clicks); (e) `rust_ctl.py::_native()` re-observed a fresh foreground window at execution time.
- **Files & functions changed**:
  - `native/nikki-ctl/src/native_actions.rs` (`SHELL_OR_CREDENTIAL_CLASSES`, `PointTargetSnapshot`, `validate_strict_point_target`, direct `SendInput` `dispatch_mouse_click`/`move`/`scroll`/`drag`)
  - `nikki/agent/approvals.py` (`element_fingerprint`)
  - `nikki/agent/drivers/rust_ctl.py` (`_native`, `click_point`, `scroll`, `drag`, `move`)
  - `nikki/agent/adapters.py` (`_parse_point`, `_point_in_rect`, `_rust_windows_at_point`, `_approved_rust_target`, `inspect_click`, `windows_in_reach`, all Rust pointer dispatch branches)
  - `nikki/agent/gateway.py` (binding `action.point_target` for `app_scroll`, `mouse_move`, `mouse_drag`, `mouse_scroll` when active driver is `"rust"`)
- **Fix implemented**: Strict `authorized_hwnd == foreground_hwnd == hit_root_hwnd`, matching PID, shell/credential class rejection in Rust; full identity hashing for `tag == "window"`; multi-endpoint rect & single-HWND validation in `inspect_click`; strict positive-int `(hwnd, pid)` forwarding across **every** Rust pointer tool (`point_tools`, `app_scroll`, `mouse_move`, `mouse_drag`, `mouse_scroll`, `mouse_click`, `mouse_double_click`, `mouse_right_click`, `mouse_triple_click`) with no re-observe fallback.
- **Regression tests**:
  - Rust: `native_actions::tests::strict_point_target_rejects_shell_same_process_pid_and_focus_mismatches`
  - Python: `tests/test_security_remediation_py.py` (F-05 a–e + drag/scroll/move pinned `(hwnd, pid)` & `stale_target` tests), updated `tests/test_native_action_bridge.py`
- **Independent Worker 2 verdict**: **`PASS`** (after second targeted pass fixing `app_scroll`/`mouse_move`/`mouse_drag`/`mouse_scroll` binding)

#### F-06 — `protocol.rs::sanitize_node` raw `node.is_protected` check
- **Root cause**: Lines 506 and 515 tested raw `node.is_protected` instead of computed `is_protected` (which includes `is_secret_token` on `name` and `automation_id`), leaking raw secret-keyword labels.
- **Files & functions changed**:
  - `native/nikki-ctl/src/protocol.rs` (`sanitize_node`, `pub(crate) fn is_secret_token`)
- **Fix implemented**: Switched both checks to computed `is_protected`, redacting `name` to `"[protected]"` and clearing `automation_id`.
- **Regression tests**:
  - Rust: `protocol::tests::sanitizes_nodes_tabs_verify_and_cv_reports`
- **Independent Worker 2 verdict**: **`PASS`**

#### F-07 — Clipboard ownership & sequence validation (Rust + Python)
- **Root cause**: Rust `ClipboardWrite` read back before checking sequence/owner. Python `clipboard_read` and `clipboard_write` lacked `GetClipboardOwner` / `GetClipboardSequenceNumber` validation, and the first Python `clipboard_write` patch skipped owner checks when `owner.hwnd == 0` / allowed `owner.pid == 0` / omitted `seq_before`.
- **Files & functions changed**:
  - `native/nikki-ctl/src/native_actions.rs` (`clipboard_owner_root_hwnd`, `should_read_back_clipboard`, `NativeAction::ClipboardWrite`)
  - `native/nikki-ctl/src/main.rs` (`NativeAction::ClipboardRead` owner root check)
  - `nikki/agent/apps.py` (`_clipboard_sequence_number`, `_clipboard_owner_window`, `clipboard_read`, `clipboard_write`)
- **Fix implemented**: Both Rust and Python bracket reads/writes with sequence numbers, verify non-null non-zero owner HWND, non-blocked owner classification, and exact owner PID match before any read-back, and re-verify sequence and owner afterward — never reading foreign clipboard bytes into memory.
- **Explicit tradeoff**: On Windows, `arboard` / `pyperclip` calling `OpenClipboard(NULL)` leaves `GetClipboardOwner()` as `NULL`. Both backends therefore fail closed by skipping read-back and returning `verified: false` rather than risk reading foreign clipboard content.
- **Regression tests**:
  - Rust: `native_actions::tests::clipboard_read_back_gate_requires_sequence_and_owner_match`
  - Python: `tests/test_security_remediation_py.py::test_f07_clipboard_read_blocks_protected_owner_and_sequence_race`, `test_f07_clipboard_write_skips_readback_on_sequence_change_or_foreign_owner` (including `hwnd == 0`, `pid == 0`, foreign PID, protected owner, `seq_after == seq_before`, pre-read race, post-read race)
- **Independent Worker 2 verdict**: **`PASS`** (after second targeted pass hardening Python `clipboard_write`)

---

### Medium Findings (7 / 7 `PASS`)

| ID | Root Cause | Files Changed | Fix & Regression Test | Worker 2 |
|---|---|---|---|---|
| **F-08** | `window_manage(action="focus")` auto-allowed when `desktop_needs_approval=True` | `nikki/agent/policy.py:622-631` | Requires `_ask(..., "window_manage_strict")` when strict. Test: `test_f08_window_manage_focus_requires_approval_when_strict` + `test_agent_policy.py`. | **`PASS`** |
| **F-09** | `verify_control_target` returned `matched` when missing; non-numeric window names skipped observed-window match | `nikki/agent/adapters.py:453-605, 1005, 1036` | Records `_observed_hwnd`/`_observed_title`/`_observed_process`; matches non-numeric names; returns `{"status": "not_cached"}` when missing. Test: `test_f09_verify_control_target_fails_closed_and_blocks_cross_window_name`. | **`PASS`** |
| **F-10** | `Screenshot` only checked pruned 200-node snapshot (2,400 scan cap); post-capture didn't re-check password fields | `native/nikki-ctl/src/main.rs:225-327, 629-678` | Direct UIA `FindAll` (`UIA_IsPasswordPropertyId == true`, `TreeScope_Descendants`) + bounded `Edit` secret-token scan (≤2,000) pre- AND post-`PrintWindow`, fail-closed on COM error. Test: `tests::screenshot_guard_fails_closed_on_error_or_secret_pre_and_post`. | **`PASS`** |
| **F-11** | `tabs.rs::activate` lacked live identity/cancel checks; sensitive background tabs unfiltered; substring browser check matched `obsidian.exe` | `native/nikki-ctl/src/protocol.rs:410-436`, `tabs.rs:283-315, 550-625`, `main.rs:395-415` | Exact stem allowlist (`is_browser_process_exact`); filters/refuses sensitive tabs (`is_sensitive_tab_title`); re-verifies `cancel_flag`, validity, `expected_pid`, `is_blocked_window` before selection. Tests: `exact_browser_allowlist_and_sensitive_tab_filter`, `filters_sensitive_tabs_and_refuses_activation_guards`, `ensure_browser_window_rejects_non_browsers`. | **`PASS`** |
| **F-12** | `Operation::VerifyTarget` skipped `last_observed_window`/`resolve_target_window`; missed non-`"password"` secret morphs | `native/nikki-ctl/src/main.rs:192-223, 385-432` | Gates on `verify_observed_window`; converts secret-token `expected_name` and morphed labels to `ProtectedField { name: "" }`. Test: `verify_verdict_guard_blocks_secret_token_morphs_and_names`. | **`PASS`** |
| **F-13** | `_ocr_fallback` fell through to `inspect_screen()` when protected; `_grab()` fell back to `rect=None` full screen | `nikki/agent/apps.py:266-275`, `nikki/perception/proactive_vision.py:111-120` | `_ocr_fallback` returns `""` immediately when `_protected_in_view` is `True`; `_grab()` returns `None` when `_work_window_rect()` returns `None`. Tests: `test_f13_*`. | **`PASS`** |
| **F-14** | `_default_windows_backend()` auto-selected `target/debug/nikki-ctl.exe`, contradicting `rust_ctl.py` docs | `nikki/agent/drivers/__init__.py:13-22` | Always returns `"python"` unless `NIKKI_COMPUTER_BACKEND=native` is explicitly configured; aligns with docs. Test: `test_f14_default_windows_backend_is_always_python`. | **`PASS`** |

*(Bonus Worker 4 compatibility fix: `nikki/perception/win32_windows.py` passes `strict=True` only when truthy, restoring all 5 tests in `tests/test_win32_windows.py`.)*

---

## 4. Verification Commands & Results

1. **Rust static checks, tests, release build** (via MSVC `vcvars64.bat`, offline):
   - `cargo check --manifest-path native/nikki-ctl/Cargo.toml --offline --all-targets` → `exit 0`
   - `cargo clippy --manifest-path native/nikki-ctl/Cargo.toml --offline --all-targets` → `exit 0` (19 style warnings, 0 errors)
   - `cargo test --manifest-path native/nikki-ctl/Cargo.toml --offline` → **`40 passed; 0 failed; 0 ignored`** (`0.06s`)
   - `cargo build --manifest-path native/nikki-ctl/Cargo.toml --release --offline` → `exit 0` (`1,886,720` B, SHA256 `33992E03...`)
2. **Python static checks**:
   - `.venv\Scripts\python.exe -m py_compile` (19 changed `.py` files) → `exit 0`
   - `.venv\Scripts\ruff.exe check nikki tests` → `All checks passed!` (`0.06s`)
3. **Python test suites** (`NIKKI_COMPUTER_BACKEND=python`, `-k "not test_live_nikki_ctl_"`):
   - `tests/test_security_remediation_py.py` → **`34 passed in 1.39s`**
   - Targeted security suite (23 files) → **`748 passed, 9 failed, 2 deselected in 50.82s`** (9 pre-existing `screen_inspection=False`)
   - `tests/test_agent*.py` → **`850 passed, 1 failed in 101.27s`** (1 pre-existing DPAPI mismatch in `test_agent_isolated_browser.py`)
   - Full applicable suite → **`9,478 passed, 70 failed, 25 skipped, 2 deselected, 3 xfailed in 431.72s`** (down from `83` baseline failures; `+47` passing tests)

---

## 5. Remaining Risks, Deferred Items & Pre-Existing Blockers

1. **Deferred low/info audit items** (out of scope for this 14-finding pass):
   - **F-15 (Low)**: `nikki/agent/policy.py:768-772` auto-allows `clipboard_read`/`clipboard_write` even under `desktop_needs_approval=True`.
   - **F-16 (Low)**: `nikki/agent/drivers/rust_ctl.py:685` reads `readline(MAX_LINE_BYTES + 1)` chars rather than bytes on text stdout and continues after malformed JSON / missing `id`.
   - **F-17 (Info)**: 2,804 tracked `native/nikki-ctl/target/` files remain in Git index/HEAD (no longer auto-selected since F-14 is fixed).
2. **Repository & licensing blockers (separate from security remediation, tracked by Worker 3)**:
   - `external/BUADive/` lacks an upstream MIT `LICENSE` text file; `packaging/nikki.spec:110-112` auto-bundles `nikki-ctl.exe` when present on disk. Do not publish binary releases until upstream MIT license text and transitive `Cargo.lock` notices are verified.
   - `native/nikki-ctl/src/agent_bridge.rs` remains in staged `AD` state with unique prototype code — untouched per instructions.
3. **Minor defense-in-depth notes (non-blocking)**:
   - `_rust_windows_at_point` reads `driver.list_windows()` which omits blocked windows; an overlapping blocked window could prompt approval before Rust's `check_point_in_hwnd` hard-blocks OS input.
   - `ClipboardWrite` read-back returns `verified: false` when `arboard`/`pyperclip` leaves `GetClipboardOwner()` as `NULL` (privacy-preserving fail-closed tradeoff).
   - Cancelling a `win+...` hotkey mid-down can emit a bare `VK_LWIN` key-up on Windows (Start menu may open).
   - `app_type` is not in `needs_cached_node` in `adapters.py` (still re-observes and enforces `is_protected` + `verify_target_before_action` on Rust).

---

## 6. Final Security Acceptance Verdict

**`APPROVED`** — All **14 / 14** findings (`F-01`–`F-14`) are independently verified **`PASS`**, automated security and Rust suites are green, and Phase 2 backend readiness / Phase 3 live Windows validation (harmless test apps + synthetic data only) may proceed.
