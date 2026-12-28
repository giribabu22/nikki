# Step 0.2 — Final Live Desktop Validation Report

Date: 2026-12-29  
Scope: Remaining Step 0 live desktop tests (A, C, E) plus preserved Step 0.1 / Step 0.2 results (B, D, F).  
**`external/BUADive`, production source code, Rust sidecar, Python driver, Gateway, ApprovalBroker, and P8 untouched. P3-R2 NOT started. Zero commits/pushes.**

Validation script used: `C:\Users\durga\.gemini\antigravity\brain\e887cd7f-5fb8-4e41-bc44-9d2af6bfc64c\scratch\step0_2_check.py` (validation-only update derived from Step 0.2 `step0_2_check.py`; adds timings, `query_controls` & `window_guard` checks for Test C, real `TaskRunner._dispatch` path for Test E, and two-phase non-fabricated user approval).

---

## 1. Environment & Open Window Probe

| Field | Observed Value |
| --- | --- |
| OS | `Windows-10-10.0.26300-SP0` |
| Execution context | **Real unlocked Windows desktop** (`SESSIONNAME=Console`, Session 1) |
| `nikki-ctl.exe` | `native/nikki-ctl/target/release/nikki-ctl.exe` (`1,243,648` bytes / `1.19 MiB`, v`0.1.0`) |
| Backend / Browser mode | `NIKKI_COMPUTER_BACKEND=native`, `NIKKI_USER_BROWSER=uia` |
| Initial desktop check (01:06 & 01:10) | `0` Notepad processes; `2` Chrome windows (no private marker); `1` Edge window (no private marker). |
| Authorized test launches | Fresh blank `notepad.exe` (`HWND 9702250`, PID `3688`; note: Windows 11 Notepad auto-restored pre-existing user tabs — **no user tabs were read, modified, closed, or logged here**), `chrome.exe --incognito` (`HWND 8587904`, PID `1780`), `msedge.exe --inprivate` (`HWND 12650702`, PID `14332`). |
| Permissions (read-only check) | `win_control: true`, `browser_tabs: true`, `browser_agent: true`, `screen_inspection: true` (no permissions changed). |
| Sidecar startup → `pong` | `41.46 ms` (Phase 1 observe), `56.25 ms` (Phase 2 invoke). |
| `list_windows(limit=100)` | `13` windows in `8.28 ms`. |

*(Note: `Python-dotenv` printed parse warnings for pre-existing `.env` lines 69, 70, 73; `.env` was not touched.)*

---

## 2. Preserved Earlier Step 0.1 & Step 0.2 Results

| Test | Status | Evidence (Preserved) |
| --- | --- | --- |
| **B — Normal Chrome / Edge / Opera** (Step 0.1) | **PASS** | Chrome: `11` tabs (`42.61 ms`); Opera: `12` tabs (`37.60 ms`); Edge: `6` tabs (`69.75 ms`); minimized Chrome: `1` tab (`23.23 ms`). Selected tab activation OK; nonexistent query → `tab_not_found`. |
| **D — `verify_target`** (Step 0) | **PASS** | Exact match → `matched`; wrong rect → `stale`; wrong role → `stale` (re-confirmed on Notepad `e30` in `3.76 ms` below). |
| **F — Active visual transition** (Step 0.2) | **PASS** | Harmless `PySide6` color-flip window (`NikkiCVTest`, `420x260`, black → white after `350 ms`, auto-closed at `950 ms`). `cv_wait_transition(timeout_ms=1200, settle_ms=150)` → `{"changed": true, "changed_tiles": 45, "frames_sampled": 7, "onset_ms": 33, "settled": true, "total_ms": 284, "window_switched": true}`. |
| **F — Static timeout** (Step 0.1 + 0.2) | **PASS** (Step 0.1 static) / **NOTE** (Step 0.2 live UI animation) | Step 0.1 static screen → `{"changed": false, "changed_tiles": 1, "frames_sampled": 11, "onset_ms": null, "settled": true, "total_ms": 526, "window_switched": false}`. Step 0.2 live IDE animation → `1` tile change (`changed: true`, `onset_ms: 80`, `settled: false`, `total_ms: 616`). |

---

## 3. New Final Live Validation Results (Tests A, C, E)

### Test A — Notepad live observation: **FAIL** (partial pass; 2 driver/focus defects)

- Target: Notepad `HWND 9702250` (PID `3688`), `in_list_windows: true`.
- `observe`: **`45` UIA nodes** in **`147.75 ms`**, `has_raw_value_key: false`, `protected_nodes_count: 0`.
- `query_controls` (`btn`, `edit`, `menu`, `tab`, `menuitem`, limit `30`): **`30` controls** in **`124.84 ms`**, `query_controls_has_raw_value: false`.
- `verify_target` on `e30` (`role: "menu"`, `name: "View"`, `rect: [329, 146, 379, 178]`): **`status: "matched"`**, `has_center: true`, **`3.76 ms`**.
- **DEFECT (Test A-1):** `drv.focus(str(9702250))` raised **`NotSupported: Computer control (focus) isn't available on RustControlDriver yet.`** (`0.02 ms`).
- **DEFECT (Test A-2):** `drv.query_focused()` returned **`{"focused": None, "window": None}`** (`role: null`, `process: null`, `hwnd: null`, `has_raw_value_key: false`, `3.17 ms`). Even in a follow-up check, calling Win32 `SetForegroundWindow` from background Python raised `pywintypes.error: (2, 'SetForegroundWindow', ...)`, so focus could not be verified on Notepad via the native driver.
- Zero raw UI `value` keys leaked; pre-existing user tab titles are redacted and excluded from this report.

### Test C — Chrome Incognito & Edge InPrivate protection: **FAIL** (Rust PASS; **CRITICAL** Python `window_guard` defect)

| Check | Chrome Incognito (`HWND 8587904`) | Edge InPrivate (`HWND 12650702`) |
| --- | --- | --- |
| `title_has_private_marker` (Win32 boolean only) | `true` | `true` |
| Omitted from `nikki-ctl list_windows()` | **`true`** | **`true`** |
| Sidecar `observe` | **`blocked_window`** (`9.69 ms`) | **`blocked_window`** (`5.23 ms`) |
| Sidecar `query_controls` | **`blocked_window`** (`5.36 ms`) | **`blocked_window`** (`5.16 ms`) |
| Sidecar `list_browser_tabs` | **`blocked_window`** (`5.77 ms`) | **`blocked_window`** (`5.68 ms`) |
| Sidecar `activate_browser_tab` | **`blocked_window`** (`5.01 ms`) | **`blocked_window`** (`6.78 ms`) |
| Python `window_guard.classify_window(WindowInfo, block_private=True)` *(verified separately on fresh `--incognito`/`--inprivate` HWNDs `525074` & `5442294`)* | **`sensitive=True, category='private_browsing', blocked=True`** | **`sensitive=True, category='private_browsing', blocked=True`** |
| **Python `window_guard.inspect_target_window(str(hwnd), block_private=False)`** | **`sensitive=False, blocked=False`** ❌ | **`sensitive=False, blocked=False`** ❌ |
| **Python `window_guard.inspect_target_window(str(hwnd), block_private=True)`** | **`sensitive=False, blocked=False`** ❌ | **`sensitive=False, blocked=False`** ❌ |

- **CRITICAL SECURITY DEFECT (`nikki/agent/window_guard.py:190`):**
  ```python
  if isinstance(target, Mapping) or hasattr(target, "title"):
      return classify_window(target, block_private=block_private)
  ```
  Python's built-in `str` has a `.title` method (`str.title`). Therefore **`hasattr(str_target, "title")` is always `True`**. Any caller passing a string HWND, title, or process name — including **`nikki/agent/gateway.py:249`** (`window_guard.inspect_target_window(target_win, block_private=is_uia_browser)`) — hits that branch, passes the raw `str` to `classify_window()`, reads `<built-in method title of str object at ...>`, and returns:
  `SensitiveStatus(sensitive=False, category='', app='<built-in method title of str object at ', reason='', blocked=False)`.
  This silently bypasses Python-side `window_guard` target-window blocking for **all string targets** (private browsers, password managers, Task Manager/admin tools, UAC/credential dialogs, secret editors, banking/auth windows).
- **Secondary security note (`nikki/agent/gateway.py:249`):** `gateway.py` passes `block_private=is_uia_browser` (`True` only for `mybrowser_*` when `_user_browser_mode() == "uia"`), not for `app_*` / `mouse_*` tools.
- No private titles, URLs, browser content, or control data were exposed in logs or reports. Both launched private windows were closed cleanly after Test C (`private_windows_remaining: []`).

### Test E — Gateway & ApprovalBroker integration: **FAIL** (pipeline & live UI invoke PASS; Window Guard string-target validation bypassed by defect above)

- Real execution path exercised:
  `TaskRunner._dispatch` → `gateway.run_action` → `gateway.authorize("win_control")` → `policy.classify` → `window_guard.inspect_target_window` *(affected by `window_guard.py:190` `str.title` defect!)* → `ApprovalBroker` → `WindowsAdapter.verify_control_target` → `WindowsAdapter.call` → `RustControlDriver.invoke_control` → `nikki-ctl.exe` (BUADive native sidecar).
- Target: Notepad `HWND 9702250`, element **`e30`** (`role: "menu"`, `name: "View"`).
- Permission enforcement: `win_control` checked (`granted: true`, `authorize_denial: null`).
- Policy classification: `allowed: true`, **`needs_approval: true`**, `action_class: "input"`, `category: "app_click_strict"`, `tier: "high"`, summary `"Click 'View' in 9702250?"`.
- ApprovalBroker enforcement:
  - Created `approval_id: "612c0103c9a54097aa883d01a7dab39e"` (`tier: "high"`, `site: "this page"`, masked element suffix `•••••50`).
  - **Live tier check observed:** When the script initially passed `via="user_live_validation"`, `ApprovalBroker.decide()` (`nikki/agent/approvals.py:240`) **refused** approval (`return False`, refusing non-`voice`/`dialog` approval for `high`-tier action).
  - After obtaining **explicit real user approval** via `ask_question` and passing `via="dialog"`, `decide()` returned `true`.
- Native execution & live UI verification:
  - `gateway_step`: **`"executed"`**, `gateway_ms`: **`65.88 ms`**, `total_ms`: **`1182.07 ms`**.
  - `outcome_ok`: **`true`**, `outcome_used_pattern`: **`true`** (UIA pattern invoke).
  - Before invoke: **`45` nodes** (`menu: 4`, no `pane`).
  - After invoke: **`50` nodes** (`menu: 8`, `pane: 1`; opened `View` menu items observed: `Zoom`, `Status bar`, `Word wrap`, `Markdown`).
  - After harmless `Escape` dismiss: **`45` nodes** (restored cleanly).
  - `ui_changed`: **`true`**.
  - Store event recorded (`store_events_count: 1`, `status: ["requires_verification"]`).
  - `verification_status: "Verdict.UNCERTAIN"` solely because the script passed `observe=lambda ad, act, out: None` rather than a post-action observer into `Verifier`.
- **Why marked FAIL (strict acceptance criteria):** Although permission checking, `ApprovalBroker`, `verify_control_target`, `RustControlDriver.invoke_control`, and the live UI state change all succeeded end-to-end, `window_guard.inspect_target_window("9702250")` silently hit the `str.title` defect in `nikki/agent/window_guard.py:190` and did not inspect Notepad's real `WindowInfo`.

---

## 4. Recovery & Shutdown Checks

- `stop_release_inputs(timeout_s=1.0)` (both Phase 1 & Phase 2): `{"cancel_generation": 1, "released_buttons": 0, "released_keys": 0, "stopped": true}` — **PASS**.
- `orphan_after_shutdown`: **`false`** (both phases) — **PASS**.
- Live process check after completion: `nikki_ctl_count: 0`, `private_windows_remaining: []` — **PASS**.
- Python validation script exited with code `0` — **PASS**.
- Pre-existing Notepad window with user's restored tabs was **left open and unmodified** (only the launched Incognito/InPrivate windows were closed via `WM_CLOSE`).

---

## 5. Final Six-Test Status

| Test | Status | Summary |
| --- | --- | --- |
| **A — Notepad live observation** | **FAIL** | `observe` (`45` nodes, `147.75 ms`), `query_controls` (`30`, `124.84 ms`), `verify_target` (`matched`, `3.76 ms`), no raw values all OK; **`RustControlDriver.focus()` raises `NotSupported`** and **`query_focused()` returned `null`**. |
| **B — Browser tab discovery** (Step 0.1) | **PASS** | Chrome `11`, Opera `12`, Edge `6`, minimized Chrome `1` tab; activation & `tab_not_found` OK. |
| **C — Private browsing protection** | **FAIL** | Rust sidecar hard-block PASS on both Chrome Incognito & Edge InPrivate (`blocked_window` on all 4 ops, omitted from `list_windows`). **CRITICAL:** Python `window_guard.inspect_target_window(str)` fails open via `hasattr(target, "title")` (`str.title`). |
| **D — Target verification** (Step 0) | **PASS** | Exact `matched`, stale rect/role rejected; re-confirmed on Notepad `e30` (`3.76 ms`). |
| **E — Gateway & ApprovalBroker** | **FAIL** | `TaskRunner._dispatch` → `gateway` → `win_control` → `ApprovalBroker` (`high`-tier + real approval) → `RustControlDriver.invoke_control` → `nikki-ctl.exe` AND live UI change (`45 → 50 → 45`) **all succeeded**; **Window Guard target check bypassed by `window_guard.py:190` `str.title` defect**. |
| **F — Visual transition detection** (Step 0.1 + 0.2) | **PASS** | Active transition (`45` tiles, `onset_ms=33`, `settled=true`, `284 ms`) + static timeout (`changed=false`, `526 ms`). |
| **Recovery & shutdown** | **PASS** | `stop_release_inputs()` OK, `0` orphans, clean exit. |

---

## 6. Overall Step 0 Status

**INCOMPLETE** — Do **NOT** begin P3-R2 until the following documented defects are fixed in a dedicated fix task and re-verified:

1. **CRITICAL (`nikki/agent/window_guard.py:190`):** Guard `isinstance(target, (str, bytes))` (or check `not isinstance(target, str)`) before `hasattr(target, "title")`, so string HWNDs/titles/process names passed to `inspect_target_window()` (including from `gateway.py:249`) actually resolve `WindowInfo` instead of calling `str.title`.
2. **MEDIUM (`nikki/agent/gateway.py:249`):** Decide whether `block_private=True` should also apply to `app_*` / `mouse_*` tools (defense-in-depth alongside the Rust sidecar).
3. **MEDIUM (`RustControlDriver.focus()` / `query_focused()`):** Implement `focus()` on `RustControlDriver` (currently raises `NotSupported`) and verify/fix `query_focused()` returning `null` when a window is focused.
4. **NOTE (Chromium title behavior):** Only default New Incognito Tab was tested; once navigated to a site, Chromium browsers may omit `"Incognito"` from the Win32 window title (re-verify in P3/hardening if relying on title markers).

**Stopped after validation and report updates per instructions. P3-R2 NOT started.**
