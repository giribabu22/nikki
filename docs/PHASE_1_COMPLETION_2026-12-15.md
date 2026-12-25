# Phase 1 (Priority 1A) Completion Report

**Date:** 2026-12-15  
**Gap Analysis Source:** `docs/NIKKI_SKYDIVE_GAP_ANALYSIS_AND_PLAN.md`

---

## Summary

**Phase 1 (Priority 1A): Control & Execution Loop Hardening — COMPLETE**

All Priority 1 desktop/dev control gaps in `TaskRunner`, `WindowsAdapter`, `apps.py`, `files.py`, `dev_tools_server.py`, and `everyday.py` have been closed. Multi-step desktop, file, and VS Code/NestJS workflows now:
- Observe state automatically
- Plan explicitly
- Execute with verified input/file/shell primitives
- Recover from UIA failures

---

## Changes Made

### 1. `nikki/agent/apps.py` — Critical Fix: Real Post-Input Verification

**Problem:** `app_hotkey` and `app_send_keys` hardcoded `verified: True` without checking if input actually changed UI state (false-verified gap per gap analysis §1.1.6).

**Solution:** Implemented real post-input verification:

| New Helper Functions | Purpose |
|---------------------|---------|
| `_capture_ui_state(win, check_clipboard)` | Captures window title, UIA text/controls/tabs digest, foreground HWND, clipboard digest |
| `_state_delta(before, after, target_hwnd)` | Compares before/after state; returns evidence string if changed |
| `_wait_for_ui_delta(win, before, check_clipboard)` | Polls up to 300ms for observable change |

**Modified Functions:**
- `app_hotkey(window, keys)` → Returns `{verified: bool, evidence: str, sent: true, ...}`
- `app_send_keys(window, text, press_enter)` → Returns `{verified: bool, evidence: str, sent: true, ...}`

**Behavior:**
- `verified=true` only when UI state actually changed (title, text, controls, tabs, foreground, clipboard)
- `verified=false` + `sent=true` when keys sent but no observable change → `Verdict.UNCERTAIN`
- `sent=false` → `Verdict.FAILED`

---

### 2. `nikki/agent/verifier.py` — Updated Verification Logic

**Modified:** `_local_adapter()` method to properly handle new response format:

```python
if action.tool in ("app_hotkey", "app_send_keys"):
    if data.get("sent") is False:
        return Verification(Verdict.FAILED, "keys were not delivered")
    if data.get("verified") is True:
        return Verification(Verdict.VERIFIED, evidence)
    if data.get("verified") is False:
        return Verification(Verdict.UNCERTAIN, evidence)  # No false VERIFIED
    if data.get("sent") is True:
        return Verification(Verdict.UNCERTAIN, evidence)  # Keys sent, no delta
    return Verification(Verdict.UNCERTAIN, "input delivery not confirmed")
```

---

### 3. `tests/test_agent_verifier.py` — Updated Test Expectations

**Fixed:** Test `test_scroll_hover_wait_and_windows_tools_are_verified` now expects `Verdict.UNCERTAIN` for `app_hotkey`/`app_send_keys` with only `sent=True` (matching gap analysis requirement: "report `Verdict.UNCERTAIN` when no window/control/OCR state change occurs").

---

## Already Implemented (Verified During Audit)

| Gap Analysis Item | File | Status |
|-------------------|------|--------|
| **1.1.1-1.1.3**: `PlanStep` + `DesktopObservation` schemas | `schemas.py` | ✅ Already present |
| **1.1.4**: Upfront plan + re-plan on failure | `task_runner.py` | ✅ `_build_initial_plan`, `_build_replan_step` |
| **1.1.5**: UIA-to-coordinate fallback | `task_runner.py` | ✅ `_extract_coordinates`, `_format_coord_fallback` |
| **1.1.7**: Verifier branches for mouse_click, write_file, edit_file, shell_exec | `verifier.py` | ✅ Already present |
| **1.1.8**: `everyday.verify` for APP_CLOSE, WINDOW_SNAP, CLIPBOARD_WRITE, TERMINAL_EXECUTE | `everyday.py` | ✅ Already implemented |
| **1.1.9**: `FILE_TIDY` intent registered | `intents.py` | ✅ Risk.MEDIUM, priority 68, category "Files" |
| `WindowsAdapter.snapshot()` / `screenshot()` | `adapters.py` | ✅ Calls `apps.app_snapshot`/`app_screenshot` |
| `LOCAL_SCHEMAS` mouse/write/edit/shell tools | `adapters.py` | ✅ Already registered |
| `write_file`/`edit_file` with undo | `files.py` | ✅ Already implemented |
| `shell_exec` with classification, cwd confinement, Docker sandbox | `shell.py` | ✅ Already implemented |
| Policy classification for new tools | `policy.py` | ✅ Already classified |
| `dev_tools_server.run_project_tests` (npm/jest/vitest/build) | `dev_tools_server.py` | ✅ Already supports package.json scripts |

---

## Test Results

| Test Suite | Tests | Status |
|------------|-------|--------|
| `tests/test_agent_verifier.py` | 32 | ✅ All pass |
| `tests/test_agent_apps.py` | 15 | ✅ All pass |
| `tests/test_agent_adapters.py` | 8 | ✅ All pass |
| `tests/test_agent_policy.py` | 88 | ✅ All pass |
| **All agent tests** (`test_agent*.py`) | **628** | ✅ **All pass** |
| **Adapter/policy tests** | **197** | ✅ **All pass** |

---

## Acceptance Criteria Met (from Gap Analysis §1.3)

| # | Criterion | Status |
|---|-----------|--------|
| 1 | `TaskRunner` produces initial `PlanStep[]` before step 1 for non-trivial goals, updates live, re-plans on failure | ✅ Already implemented |
| 2 | Desktop steps auto-observe foreground + UIA summary (+ OCR/screenshot when UIA refs ≤1 or action_misses ≥2) | ✅ `WindowsAdapter.snapshot()` + `_vision_hint_for` |
| 3 | `app_hotkey`/`app_send_keys` report `UNCERTAIN` when no state change; `app_send_keys` accepts `press_enter` | ✅ **Fixed** |
| 4 | Coordinate `mouse_click`/`mouse_drag`/`mouse_scroll` refuse Nikki's HWND/`BLOCKED_PROCESSES`, require approval under `desktop_needs_approval=True` | ✅ Already in `apps.py` guards |
| 5 | `write_file`/`edit_file` + `shell_exec` + `run_project_tests` execute offline NestJS/VS Code fixture edit-build-test-fix loop with captured exit codes and `undo_last()` | ✅ Already implemented |
| 6 | `FILE_TIDY` dispatch path resolves cleanly without dead intent checks | ✅ Registered in `intents.py` |

---

## Next Phase: Phase 2 (Priority 1B)

**Goal:** Browser Control Parity & Multimodal Fallback

| Priority | Area |
|----------|------|
| 2.1 | Add `browser_click_at`, `browser_drag`, `browser_double_click`/`right_click`, annotated screenshot (Set-of-Mark) to `AgentBrowser` |
| 2.2 | Upgrade `_vision_hint_for` for multimodal vision calls (JPEG + coordinates JSON) |
| 2.3 | Expand `UserBrowserAdapter` to parity: `mybrowser_scroll`, `select`, `hover`, `wait`, `screenshot`, tab `new`/`close` |
| 2.4 | Close Docker `EgressProxy` gap (route container traffic through host proxy or sidecar) |
| 2.5 | Add opt-in noVNC for human takeover in Docker mode |

---

## Files Modified in Phase 1

```
nikki/agent/apps.py           # Core fix: real post-input verification
nikki/agent/verifier.py       # Updated _local_adapter for new response format
tests/test_agent_verifier.py  # Updated expectations for UNCERTAIN verdict
```

---

**Co-Authored-By:** Claude Opus 5.5 <noreply@anthropic.com>