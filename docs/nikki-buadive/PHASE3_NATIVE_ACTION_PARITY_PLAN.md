# Phase 3 Native Action Parity Plan — Nikki + BUADive

Date: 2026-12-29  
Status: **PLAN ONLY — GATE BLOCKED** (Step 0 live Windows desktop validation Tests A–F have not passed on an unlocked real desktop; zero Phase 3 code changes made).

---

## 1. Mandatory Precondition Status

Inspected:
- [PHASE1_COMPLETION_REPORT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/PHASE1_COMPLETION_REPORT.md)
- [PHASE2_COMPLETION_REPORT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/PHASE2_COMPLETION_REPORT.md)
- [STEP0_LIVE_DESKTOP_VALIDATION_REPORT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/STEP0_LIVE_DESKTOP_VALIDATION_REPORT.md)

Result: **Tests A–F = `0 passed, 0 failed, 6 BLOCKED`** (sandbox shell isolates window handles: `IsWindow(132180) == False`, Win32 error `1400`, `EnumWindows == 0`).

**Rule enforced:** Phase 3 implementation must **not** begin until Tests A–F pass on an unlocked Windows desktop.

---

## 2. Architecture to Preserve

```text
Nikki TaskRunner
    ↓
Nikki Gateway (nikki/agent/gateway.py::run_action)
    ↓
Authoritative Permission Store (nikki/core/permissions.py) + Policy (nikki/agent/policy.py & policy_file.py)
    ↓
ApprovalBroker (nikki/agent/approvals.py)
    ↓
Window Guard (nikki/agent/window_guard.py — hard-blocks system/admin/password managers/private browsing)
    ↓
ComputerDriver Interface (nikki/agent/drivers/base.py)
    ├── NIKKI_COMPUTER_BACKEND=python (default) ──▶ WindowsDriver
    └── NIKKI_COMPUTER_BACKEND=native           ──▶ RustControlDriver (nikki/agent/drivers/rust_ctl.py)
                                                        ↓ JSON-lines stdin/stdout + KillOnCloseJob
                                                    nikki-ctl.exe (native/nikki-ctl)
                                                        ├── buadive-uia
                                                        ├── buadive-cursor
                                                        └── buadive-core
                                                        ↓
                                                    Windows Desktop
```

No second execution loop, no LLM → sidecar path, no duplicate permission database.

---

## 3. Current vs. Target `ComputerDriver` Parity (18 Operations + Helpers)

| Task | Operation | Current `RustControlDriver` Status | BUADive Rust API Available (Verified) | New Permission ID Required |
| --- | --- | --- | --- | --- |
| Existing | `observe` (UIA only) | Implemented (no screenshot) | `UiaEngine::snapshot_foreground` / `snapshot_window` | `desktop_observe`, `ui_accessibility_read` |
| Existing | `list_windows` | Implemented | `UiaEngine::list_windows` | `window_info_read` |
| Existing | `query_controls` / `query_focused` | Implemented | `UiaEngine::query_controls` / `query_focused` | `ui_accessibility_read` |
| Existing | `list_browser_tabs` / `activate_browser_tab` | Implemented | `UiaEngine::list_browser_tabs` / `activate_browser_tab` | `browser_tabs`, `browser_tab_switch` |
| Existing | `verify_target` / `invoke_control` (`app_click`) | Implemented | `UiaEngine::verify_target` / `invoke` | `win_control` (existing) + `ui_invoke` |
| Existing | `cv_wait_transition` (`app_wait`) | Implemented | `cv_watch::capture_cv_frame` / `wait_for_visual_transition_cancellable` | `desktop_observe` |
| Existing | `stop_release_inputs` | Implemented | `input::emergency_release_all_inputs` | Internal safety (always allowed) |
| **P3-R1** | `type_into` (UIA SetValue) | `NotSupported` | `UiaEngine::set_value` | `keyboard_type` (default-deny / ask) |
| **P3-R1** | `toggle`, `select`, `expand`, `focus`, `scroll` | `NotSupported` | `UiaEngine::{toggle, select, expand, focus, scroll}` | `input_scroll` (for `scroll`) / `win_control` + approval policy |
| **P3-R2** | `click_point` | `NotSupported` | `input::mouse_click` + `PointerTarget` bounds check | `mouse_click` (default-deny / ask) |
| **P3-R2** | `send_keys` | `NotSupported` | `input::type_unicode_text` | `keyboard_type` (default-deny / ask) |
| **P3-R2** | `hotkey` | `NotSupported` | `input::send_hotkey` (block OS-escape/destructive combos unless approved) | `keyboard_hotkey` (default-deny / ask) |
| **P3-R2** | `drag` | `NotSupported` | `input::mouse_drag_cancellable` | `mouse_drag` (default-deny / ask) |
| **P3-R2** | `move` | `NotSupported` | `input::hover_point` | `mouse_move` (default-deny / ask) |
| **P3-R3** | `open_app` | `NotSupported` | `apps::AppCatalog::launch_app` (must check `AgentPolicy.may_launch`) | `app_launch` (ask) |
| **P3-R3** | `close_app` | `NotSupported` | `input::manage_window_hwnd(..., Close)` (graceful `WM_CLOSE` only — never kill) | `app_close` (ask, destructive) |
| **P3-R3** | `manage_window` | `NotSupported` | `input::manage_window_hwnd` (`Focus`/`Minimize`/`Maximize`/`Restore`) | `window_manage` (ask) |
| **P3-R4** | `screen_info` | `NotSupported` | `screenshot` display metrics + Win32 monitor enumeration | `desktop_observe` |
| **P3-R4** | `clipboard_read` | `NotSupported` | `clipboard::clipboard_read` (never log contents!) | `clipboard_read` (**default-deny / Disabled**) |
| **P3-R4** | `clipboard_write` | `NotSupported` | `clipboard::clipboard_write_text` (never log contents!) | `clipboard_write` (**default-deny / Ask**) |

*(Existing note: `observe(screenshot=True)` remains outside Phase 3 unless explicitly scoped with `screen_inspection`.)*

---

## 4. Per-Task Implementation Specification (After Step 0 Passes)

### P3-R1 — UIA Pattern Actions (`type_into`, `toggle`, `select`, `expand`, `focus`, `scroll`)
- Validate `element_id` + `expected_role` + `expected_name` + `expected_rect` via `UiaEngine::verify_target` **before** every pattern call.
- Reject `StaleTarget`, `ProtectedField` (password/OTP/PIN/card fields), disabled, or offscreen elements with clean error codes (`stale_target`, `protected_field`, `control_disabled`, `target_not_cached`).
- Never emit typed secret text or raw field `value` in logs, responses, or errors.
- Return `{used_pattern, message, center}` + post-action verification flag; never claim success when `used_pattern == false` without actual verification.
- Guard `scroll` direction to an allowlist (`up`, `down`, `left`, `right`).

### P3-R2 — Native Mouse & Keyboard (`click_point`, `send_keys`, `hotkey`, `drag`, `move`)
- Check `window_guard` (foreground + target HWND, `block_private=True` where browser) before every call.
- Enforce strict virtual-desktop coordinate bounds (multi-monitor aware via `SM_XVIRTUALSCREEN`/`SM_YVIRTUALSCREEN`/`SM_CXVIRTUALSCREEN`/`SM_CYVIRTUALSCREEN`).
- Reject targets overlapping Nikki's own PID/windows or any active approval/confirmation dialog HWND (`set_confirm_dialog_hwnd` pattern from BUADive so synthetic input can **never** click Approve on its own prompt!).
- Map `SendInput` returning `0` explicitly to `uipi_blocked` (never claim success, never bypass integrity levels).
- Allowlist safe hotkey modifiers/keys (match Nikki's `ALLOWED_MODIFIERS` / reject `Win+L`, `Ctrl+Alt+Del`, etc. as forbidden).
- Bind `drag` and `send_keys` to `cancel_gen` and run `emergency_release_all_inputs()` on cancel, timeout, crash, or EOF.

### P3-R3 — Window & Application Management (`open_app`, `close_app`, `manage_window`)
- `open_app`: validate app name against `AgentPolicy.may_launch(app)` AND reject `BLOCKED_PROCESSES` / `ADMIN_BLOCKED_STEMS` / `PASSWORD_MANAGER_STEMS` before launching. Verify window appeared and report real HWND/PID.
- `close_app`: graceful `WM_CLOSE` only — **never** `TerminateProcess` / `taskkill /F`. Refuse Nikki's own PID, Windows shell, and blocked/admin windows. Verify closure and report honest `closed: bool`.
- `manage_window`: allowlist `focus`, `minimize`, `maximize`, `restore`, plus bounded positioning only if requested within visible virtual-screen bounds. Re-verify target HWND is still valid and not blocked.

### P3-R4 — Screen & Clipboard (`screen_info`, `clipboard_read`, `clipboard_write`)
- `screen_info`: return actual primary & multi-monitor bounds/DPI scale; no screenshots.
- `clipboard_read`: gated by dedicated `clipboard_read` permission (**default `False` / Disabled**). Truncate returned text, mask known secret patterns if surfaced in UI, and **never** log clipboard contents to stdout/stderr/traces/audit logs.
- `clipboard_write`: gated by dedicated `clipboard_write` permission (**default `False` / Ask**). Reject empty/oversized (> 64 KiB) payloads; never log written text.

### P3-R5 — Permission & Approval Backend Integration
- Extend `nikki/core/permissions.py` (single authoritative source, `schema_version: 2`, safe v1→v2 migration, fail-closed on corrupt/invalid config).
- Map every tool in `tool_registry.py` and `policy.py` to its exact permission ID and approval mode.
- Update `gateway.py` and `approvals.py` so every newly enabled native op runs through permission check → window guard → `ApprovalBroker` → TOCTOU verify → execute → verify.

### P3-R6 — Nikki Settings/Menu Permission UI Integration
- See [PHASE3_PERMISSION_UI_DESIGN.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/PHASE3_PERMISSION_UI_DESIGN.md).

### P3-R7 — Regression, Security & Live Desktop Validation
- Rust unit tests + Python mocked/gateway tests + real interactive-desktop tests for every new op.
- Re-measure `nikki-ctl.exe` binary size, cold/warm startup, idle/active RSS, CPU%, and per-op latency.

---

## 5. Exact Manual Requirements to Unlock Phase 3

Run the PowerShell script in [STEP0_LIVE_DESKTOP_VALIDATION_REPORT.md §5](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/STEP0_LIVE_DESKTOP_VALIDATION_REPORT.md#L79-L148) on an unlocked interactive Windows desktop with:
1. **Notepad** open (Test A, Test D, Test E, Test F).
2. **Normal Chrome or Edge** open with 2–3 non-sensitive tabs (Test B).
3. **Incognito / InPrivate** window open (Test C — confirm `blocked_window` on all 4 ops).
4. Share the outputs so Tests A–F can be updated from `BLOCKED` to verified `PASS`/`FAIL`, then explicitly approve starting **P3-R1**.
