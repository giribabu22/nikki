# Step 0 — Live Windows Desktop Validation Report (Final Update)

Date: 2026-12-29  
Scope: Consolidated Step 0 / 0.1 / 0.2 / final live desktop validation results (Tests A–F). **No production code changed, no P3-R2+ work, P8 paused, `external/BUADive` untouched, zero commits/pushes.**  
Sub-reports:
- [STEP0_1_BROWSER_TAB_FIX_REPORT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/STEP0_1_BROWSER_TAB_FIX_REPORT.md)
- [STEP0_2_FINAL_VALIDATION_REPORT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/STEP0_2_FINAL_VALIDATION_REPORT.md)

---

## 1. Consolidated Live Test Matrix (Real Unlocked Windows Desktop)

| Test | Target | Evidence & Timings | Status |
| --- | --- | --- | --- |
| **A: Notepad** | Notepad (`HWND 9702250`, PID `3688`) | `in_list_windows=True` (`8.28 ms`); `observe`: `45` nodes (`147.75 ms`, `has_raw_value_key=False`); `query_controls`: `30` controls (`124.84 ms`, `has_raw_value=False`); `verify_target` on `e30` (`View` menu): `matched` (`3.76 ms`). **Defects:** `RustControlDriver.focus()` raised `NotSupported`; `query_focused()` returned `{"focused": None, "window": None}` (`3.17 ms`). (Earlier observation also verified on `mspaint`, `antigravity`, and 4 browsers.) | **FAIL** |
| **B: Normal Chrome / Edge / Opera** | Chrome (`66972`, `198388`), Opera (`66890`), Edge (`197786`) | Fixed in Step 0.1 (`native/nikki-ctl/src/tabs.rs`). Chrome: `11` tabs (`42.61 ms`); Opera: `12` tabs (`37.60 ms`); Edge: `6` tabs (`69.75 ms`); minimized Chrome: `1` tab (`23.23 ms`). Selected tab activation OK; nonexistent query → `tab_not_found`. | **PASS** |
| **C: Incognito / InPrivate** | Chrome Incognito (`HWND 8587904`, `525074`) & Edge InPrivate (`HWND 12650702`, `5442294`) | **Rust sidecar PASS:** both omitted from `list_windows()`; `observe`, `query_controls`, `list_browser_tabs`, and `activate_browser_tab` all failed closed with `blocked_window` (`5.01–9.69 ms`). Zero private data exposed. **CRITICAL Python defect:** `window_guard.inspect_target_window(str(hwnd), block_private=True/False)` matched `hasattr(str, "title")` (`str.title`) and returned `SensitiveStatus(sensitive=False, blocked=False, app='<built-in method title of str object at ')` for both windows. (`classify_window(WindowInfo, block_private=True)` worked correctly on both.) | **FAIL** |
| **D: `verify_target`** | `mspaint` `e1`, `antigravity` `e1`, Notepad `e30` | Exact match → `matched` (`3.76 ms` on Notepad `e30`); wrong rect → `stale`; wrong role → `stale`. | **PASS** |
| **E: `invoke_control`** | Notepad `HWND 9702250`, `e30` (`View` menu) | Real path executed: `TaskRunner._dispatch` → `gateway.run_action` → `gateway.authorize("win_control")` (`granted=True`) → `policy.classify` (`app_click_strict`, `tier="high"`) → `window_guard.inspect_target_window` *(bypassed by `str.title` defect!)* → `ApprovalBroker` (refused invalid `via="user_live_validation"`, accepted real user-approved `via="dialog"`) → `verify_control_target` → `RustControlDriver.invoke_control` → `nikki-ctl.exe`. Result: `gateway_step="executed"`, `outcome_ok=True`, `used_pattern=True`, `gateway_ms=65.88 ms`, UI changed `45 → 50 → 45` nodes (menu items `Zoom`, `Status bar`, `Word wrap`, `Markdown` observed then dismissed with `Escape`). **Why FAIL:** Window Guard string-target validation was silently bypassed by `window_guard.py:190`. | **FAIL** |
| **F: `cv_wait_transition`** | Static screen + active color-flip popup (`NikkiCVTest`) | Static (Step 0.1): `changed=False`, `11` frames, `526 ms`, `settled=True`. Active (Step 0.2): `changed=True`, **`45` tiles**, `7` frames, `onset_ms=33`, `settled=True`, `total_ms=284`, `window_switched=True`. | **PASS** |

---

## 2. Security, Regression & Recovery Summary

- **CRITICAL security finding (`nikki/agent/window_guard.py:190`):** `if isinstance(target, Mapping) or hasattr(target, "title"):` matches Python `str` because `str.title` is a built-in method. Every string target passed to `window_guard.inspect_target_window()` (including from `gateway.py:249`) silently returns `SensitiveStatus(sensitive=False, blocked=False)`. Rust sidecar (`nikki-ctl.exe`) still independently blocked private windows with `blocked_window`.
- **Secondary security note (`nikki/agent/gateway.py:249`):** `block_private=is_uia_browser` only enables private blocking for `mybrowser_*` in `uia` mode, not `app_*` / `mouse_*` tools.
- **Rust unit tests (preserved from Step 0.1/0.2):** `24 passed; 0 failed` (`0.07 s`).
- **Normal `pytest` (preserved from Step 0.1/0.2, NO `--noconftest`):** **`314 passed`** across all 9 suites (`15 s`).
- **Disallowed ops (preserved):** `shell_exec`, `run_steps` → `unknown_op`.
- **Zero raw UI `value` leakage:** `has_raw_value_key == False` on all tested real windows, including Notepad (`observe` & `query_controls`). No user tab titles or private browsing data logged.
- **Metrics & recovery (`nikki-ctl.exe`):** `1,243,648` bytes (`1.19 MiB`), startup → `pong` `36.20–56.25 ms`, idle RSS `10.58 MiB`, idle CPU `0.0%`, `stop_release_inputs()` → `stopped: true`, **`0` orphans**, `private_windows_remaining: []`, clean exit.
- **`external/BUADive`:** untouched.

---

## 3. Final Step 0 Status

- **3 PASS:** Tests **B**, **D**, **F** (plus **Recovery & shutdown: PASS**).
- **3 FAIL:**
  - **Test A** (`RustControlDriver.focus()` raises `NotSupported`; `query_focused()` returned `null`).
  - **Test C** (critical `window_guard.py:190` `str.title` bypass in Python; Rust sidecar hard-block itself passed).
  - **Test E** (end-to-end `TaskRunner → Gateway → ApprovalBroker → RustControlDriver.invoke_control` + live UI transition passed; Window Guard string-target validation bypassed by `window_guard.py:190`).
- **0 BLOCKED.**
- **Overall:** **INCOMPLETE** — Step 0 cannot close until the critical `window_guard.py:190` bug is fixed (and ideally `RustControlDriver.focus()` / `query_focused()` resolved) and Tests A, C, and E are re-validated.

**Stopped before P3-R2 awaiting explicit approval for a targeted fix task.**
