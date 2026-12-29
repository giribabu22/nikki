# G-03 & F-15 Final Fixes — Verification & Technical Summary

**Scope:** Remediation of **G-03** (foreground-window decoupling for target-optional native actions) and **F-15** (clipboard approval policy under `desktop_needs_approval=True`).  
**Status:** Verified via automated Rust and Python unit/contract tests and read-only audit. **No live Windows GUI verification was performed in this task.**  
**Default backend:** Remains `python` (`NIKKI_COMPUTER_BACKEND=native` is opt-in only). No `NIKKI_BUNDLE_CTL=1` setting, dependency change, or BUADive reintroduction occurred.

---

## 1. Root Causes

### G-03 — Foreground-window coupling for target-optional native actions (Medium)
- **Prior defect:** In the native sidecar (`native/nikki-ctl`) and Python bridge (`nikki/agent/drivers/rust_ctl.py`), every `native_action` unconditionally required a concrete `hwnd > 0` and `pid > 0` and ran `observe("")` to resolve the foreground window before dispatching.
- **Impact:** Operations that do not operate on a specific target window — `open_app` (`launch`), `screen_info`, `clipboard_read`, and `clipboard_write` — failed with `no_foreground_window` on empty, locked, or freshly started desktops with no active foreground window.

### F-15 — Clipboard approval bypass under strict desktop policy (Low)
- **Prior defect:** In `nikki/agent/policy.py`, `clipboard_read` and `clipboard_write` were auto-allowed even when `policy.desktop_needs_approval=True` (the default strict policy in `nikki/agent/policy_file.py`).
- **Impact:** Under strict desktop approval mode, clipboard reads and writes bypassed the `ApprovalBroker` prompt flow even though other desktop actions (`app_open`, `app_focus`, `app_click`, `app_type`) required explicit approval.

---

## 2. Files Changed

| File | Scope | Summary |
| --- | --- | --- |
| `native/nikki-ctl/src/native_actions.rs` | G-03 | Added `action_requires_target_window` (line 979); updated `NativeRequest::validate` (line 41), `check` (line 70), `action_requires_foreground` (line 989), and `execute_with_clipboard_owner` (line 1014); added 4 `g03_*` unit tests (lines 1501–1582). |
| `native/nikki-ctl/src/main.rs` | G-03 | Updated `Operation::NativeAction` dispatch (line 882) to resolve/check the request window only when `needs_target \|\| has_target`, while pinning `expected_clipboard_owner` and `post_check_window` for `ClipboardRead` on Windows (lines 893–907, 952–955). |
| `nikki/agent/drivers/rust_ctl.py` | G-03 | Added `_TARGET_OPTIONAL_NATIVE_KINDS` (line 320); updated `_validate_args` (line 349) and `_native` (lines 1283, 1310) so `open_app` (line 1483), `screen_info` (line 1527), `clipboard_read` (line 1584), and `clipboard_write` (line 1587) skip `observe()` and send `hwnd=0, pid=0` when no explicit target is supplied. |
| `nikki/agent/policy.py` | F-15 | Updated `clipboard_read` / `clipboard_write` handling in `_windows` (lines 792–802) to respect `strict = policy.desktop_needs_approval if policy is not None else True` and mask clipboard write text via `mask_value(args.get("text"), "clipboard")`. |
| `tests/test_native_action_bridge.py` | G-03 | Added contract/validation tests: `test_g03_target_optional_actions_skip_observe_and_send_zero_identity`, `test_g03_target_optional_validation_rejects_partial_and_negative_ids`, and `test_g03_target_requiring_actions_reject_zero_identity`. |
| `tests/test_security_remediation_py.py` | F-15 | Added 5 F-15 regression tests covering policy classification, `policy=None` fallback, masking, single-approval gateway ordering, lenient auto-allow, denied/unavailable/expired approval fail-safes, and gateway permission denial before approval/access. |

---

## 3. Before / After Behavior

### G-03 — Target-Optional Native Actions

| Aspect | Before | After |
| --- | --- | --- |
| Target-optional ops (`launch`, `screen_info`, `clipboard_read`, `clipboard_write`) | `RustControlDriver._native` called `observe("")`; Rust & Python validators rejected `hwnd == 0` or `pid == 0`. Failed with `no_foreground_window` when no foreground window existed. | When no explicit target is passed, `_native` skips `observe()` and sends `hwnd=0, pid=0`. Both validators accept `(0, 0)` and `(>0, >0)`. |
| Partial / negative identities | Rejected across all ops. | Still rejected (`(0, >0)`, `(>0, 0)`, `hwnd < 0`, booleans) in both Python `_validate_args` and Rust `NativeRequest::validate`. |
| Target-requiring ops (`focus`, `click`, `move`, `scroll`, `drag`, `type`, `hotkey`, `manage`, `screenshot`) | Required `hwnd > 0 && pid > 0`. | Unchanged — still require concrete positive `hwnd` and `pid` and reject `(0, 0)`. |
| `check()` behavior | Always validated `hwnd`/`pid` (and foreground when requested). | Checks `cancelled` first; skips window/foreground checks only when `hwnd == 0 && pid == 0 && !action_requires_target_window(&req.action)`. Target-requiring ops with `(0, 0)` still fail with `stale_target:`. |
| `ClipboardRead` (Windows) | Checked `request.hwnd` against `GetClipboardOwner`. | Under `operation_lock`, resolves `owner_hwnd = nikki_desktop::clipboard_owner_root_hwnd()`, enforces `resolve_target_window` + `is_blocked_window`, pins `expected_clipboard_owner` and `post_check_window` to that owner (and still requires `owner_hwnd == request.hwnd` if `has_target`), checks clipboard sequence across the read, and re-verifies owner `pid`/`title`/`process_name` afterward. |
| `ClipboardWrite` | Checked `should_read_back_clipboard` against `req.hwnd`. | Unchanged fail-closed gate: when `req.hwnd == 0`, `should_read_back_clipboard` returns `false`, skipping read-back and returning `verified: false` rather than reading foreign clipboard bytes. |

### F-15 — Clipboard Approval Policy

| Case | Before | After |
| --- | --- | --- |
| `clipboard_read` with `desktop_needs_approval=True` (or `_windows(..., policy=None)`) | Auto-allowed (`needs_approval=False`). | Requires approval: `ActionClass.READ`, prompt `"Read the clipboard?"`, category `"clipboard_read_strict"`. |
| `clipboard_write` with `desktop_needs_approval=True` (or `_windows(..., policy=None)`) | Auto-allowed (`needs_approval=False`). | Requires approval: `ActionClass.INPUT`, prompt `"Copy '{text}' to the clipboard?"` (with `text = mask_value(args.get("text"), "clipboard")`), category `"clipboard_write_strict"`. |
| `clipboard_read` / `clipboard_write` with `desktop_needs_approval=False` | Auto-allowed. | Preserved: auto-allowed with categories `"clipboard_read"` / `"clipboard_write"`. |

*Note:* `classify(..., policy=None)` (line 941) loads the active policy via `load_policy()`, whose `AgentPolicy` default in `nikki/agent/policy_file.py` is `desktop_needs_approval=True`; `_windows(..., policy=None)` independently defaults `strict` to `True`.

---

## 4. Security Implications

- **No fake HWNDs / no global validation bypass:** Only the 4 actions returned by `action_requires_target_window(...) == false` accept `(0, 0)`. All 9 window/input/capture actions (`focus`, `click`, `move`, `scroll`, `drag`, `type`, `hotkey`, `manage`, `screenshot`) continue to enforce `hwnd > 0 && pid > 0`, and payload validation (paths, NUL bytes, length caps, allowed characters) still runs for unbound requests.
- **Cancellation preserved:** `check()` evaluates `cancelled.load(Ordering::Acquire)` before bypassing window checks for unbound actions. `g03_execute_screen_info_works_without_hwnd_and_honors_cancel` verifies `cancelled:` is returned for an unbound `ScreenInfo` request.
- **Launch hardening preserved:** Blocklist checks (`is_blocked_launch_entry`), pure-Rust `.lnk` target inspection (`read_lnk_targets_safe` / `parse_lnk_targets`), and the exact-4 `approved_dev_admin` allowlist (`Task Manager`, `Command Prompt`, `Windows Terminal`, `Git Bash`) remain intact. The `"buadive"` defense-in-depth launch-block entry and comment (`native_actions.rs:690-691`) remain unchanged.
- **F-07 clipboard owner/sequence invariants preserved:**
  - `ClipboardRead` never reads clipboard contents without first resolving and validating the clipboard owner root HWND via `resolve_target_window` (which runs `is_blocked_window`) on Windows, verifying the sequence number before and after the read, and re-verifying owner identity (`pid`, `title`, `process_name`) afterward. On non-Windows builds, `post_check_window` remains `None`, `clipboard_sequence_for` fails closed with `not_supported:Clipboard requires Windows.`, and `main.rs:955` fails closed if `post_check_window` is `None`.
  - `ClipboardWrite` never reads back clipboard bytes when `req.hwnd == 0`, when the sequence did not change or changed again concurrently, or when the owner root HWND does not match `req.hwnd` (`should_read_back_clipboard`).
- **F-15 fail-closed approval & gateway enforcement:**
  - In `nikki/agent/gateway.py`, `authorize(spec)` (line 224) enforces the `personal_info` permission **before** requesting approval or invoking the adapter.
  - Approval runs through a single `broker.request` / `broker.wait` cycle (line 323 onward) with no duplicate prompt.
  - Denied, unavailable (`allow_approval=False`), and expired approvals fail safely (`Step.REJECTED`, `Step.REFUSED`, `Step.NO_ANSWER`) without invoking the clipboard adapter.
- **Prompt masking (with noted gap):** `mask_value(args.get("text"), "clipboard")` masks card/digit runs (`>= 6` digits, keeping the last 2 digits) and truncates strings above 120 characters. See Section 6 for the non-digit secret masking limitation.

---

## 5. Test Commands and Results

> **No live Windows GUI verification was performed in this task.** All results below are automated unit, contract, and gateway/policy tests (plus read-only verification logs).

### Rust workspace tests (`steps/117/output.txt`, exit code `0`)
- **Result:** **95 passed, 0 failed, 0 ignored** (0 doc-tests across all 4 library crates):
  - `nikki_browser`: `9 passed, 0 failed`
  - `nikki_ctl`: `46 passed, 0 failed` (includes all 4 new `g03_*` tests)
  - `nikki_desktop`: `12 passed, 0 failed`
  - `nikki_uia`: `14 passed, 0 failed`
  - `nikki_vision` (lib): `0 passed, 0 failed`
  - `nikki_vision` (`tests\vision_tests.rs`): `14 passed, 0 failed`
- Only incremental cache hard-link warnings were emitted.

### Python targeted G-03 / F-15 suites
- **Command:** `.venv\Scripts\python.exe -m pytest -q tests/test_native_action_bridge.py tests/test_security_remediation_py.py`
- **Result:** **85 passed, 0 failed** (0 skipped).
- **Earlier intermediate run (`steps/111/output.txt`, exit code `1`):** **433 passed, 5 failed** (0 skipped; 438 total). All 5 failures were in the initial draft of the new F-15 tests in `tests/test_security_remediation_py.py` (`NameError: ActionClass` and missing `task_type` arg in `store.create_task("clipboard test")`). Those 5 test defects were fixed before the `85 passed, 0 failed` re-run above.

### Broad Python regression run (`task-124.log` — 221 tests, no trailing summary line)
- **Result:** **219 passed, 2 failed** (0 skipped). Neither failure is caused by G-03 or F-15:
  1. `tests/test_gateway.py::test_low_risk_read_runs_and_leaves_one_finished_event`
     - **Error:** `AssertionError: assert (<Step.REFUSED: 'refused'> == <Step.EXECUTED: 'executed'>)` at `tests/test_gateway.py:117`.
     - **Status:** **Pre-existing / unrelated to G-03 & F-15.** Reproduces in isolation (`.venv\Scripts\python.exe -m pytest -vv tests/test_gateway.py -k test_low_risk_read_runs_and_leaves_one_finished_event` → `1 failed, 48 deselected`) and in earlier `task-46` (`1 failed, 63 passed`). Root cause: `web_task_permissions` patches `permissions._cache` without `_cache_path`/`_cache_sig` (unlike `tests/conftest.py:254-256`), so `permissions.get_all_permissions()` (`nikki/core/permissions.py:236-243`) misses cache on the first test and reloads `DEFAULT_PERMISSIONS` (`browser_agent=False`) from disk.
  2. `tests/test_agent_approval_dialog.py::test_dialog_closes_itself_when_time_runs_out`
     - **Error:** `AssertionError: assert (True and [True] == [])` at `tests/test_agent_approval_dialog.py:98`.
     - **Status:** **Flaky / unrelated to G-03 & F-15.** Passes in isolation (`1 passed, 14 deselected`) and in `task-46`. Neither G-03 nor F-15 modified `ui_agent_approval.py`, `approvals.py`, or `test_agent_approval_dialog.py`.

---

## 6. Remaining Limitations

1. **Non-digit secret masking in F-15 approval prompts:** `mask_value(args.get("text"), "clipboard")` in `nikki/agent/policy.py:800` masks digit/card runs (`>= 6` digits), but the label `"clipboard"` does not match `_SECRET_WORDS` in `nikki/agent/approvals.py`. Non-digit secret strings (e.g., API keys or passwords without long digit runs) passed to `clipboard_write` are therefore not fully redacted in the approval prompt text.
2. **Python-side foreground defense-in-depth:**
   - `nikki/agent/apps.py` (`screen_info` at line 947, `clipboard_read` at line 1355, `clipboard_write` at line 1388) still calls `window_guard.inspect_foreground(...)` as part of the default Python backend.
   - `nikki/agent/adapters.py:windows_in_reach` (lines 880–914) still calls `driver.observe("")` when `name` is empty and the tool is not `mouse_*` (including `clipboard_read`, `clipboard_write`, and `screen_info` under the Rust driver when routed through the gateway). G-03 decoupled the Rust driver and sidecar, not this Python-side gateway guard.
3. **Release binary not rebuilt:** Only debug/test builds were executed during Rust verification (`steps/117/output.txt`). Rebuilding `native/target/release/nikki-ctl.exe` is still required before shipping or running live opt-in native tests against the updated sidecar.
4. **No live Windows GUI verification in this task:** Empty-desktop `open_app`, `screen_info`, `clipboard_read` / `clipboard_write` (including live `GetClipboardOwner` / sequence behavior), and F-15 interactive approval prompts have not yet been re-run on an interactive Windows 11 desktop after these edits.
5. **Pre-existing/flaky test fixes out of scope:** `test_low_risk_read_runs_and_leaves_one_finished_event` fixture cache patching and `test_dialog_closes_itself_when_time_runs_out` timing flakiness were left untouched.
6. **F-17 legacy cleanup out of scope:** Removal of legacy BUADive directories, stale `native/nikki-ctl/Cargo.lock`, and `native/nikki-ctl/target/` remains out of scope for this task.
