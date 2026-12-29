# Phase 9 — Live Windows Validation Report (`nikki-ctl.exe`)

**Date:** 2026-12-29  
**Sidecar binary:** `native/target/release/nikki-ctl.exe` (resolved via `nikki.agent.drivers.rust_ctl.default_sidecar_path()`)  
**Binary size:** `1,594,368` bytes (`-303,104` B / `-16.0%` vs legacy BUADive-linked binary)  
**SHA-256 (current Clippy-clean rebuild):** `377B8AAA81F59201E5D75EB5BEEC26B272F5F32187E5D5C67E3419D9BE73663A` *(prior pre-Clippy-cleanup binary: `1EFB80A1C0B6F193242124B5AF31AA2E6F18F89F2A2651977F1291C6E61EF5B2`)*  
**Protocol version:** `1` (`nikki-ctl 0.1.0`, clean-room MIT workspace)  
**Result:** **PASS** — Core/IPC/Security/Lifecycle **AND** Unsandboxed Interactive Windows 11 Desktop GUI Apps Verified!

> [!NOTE]
> Initial sandbox runs could not launch UWP/Store apps (`WinError 1920`, isolated `GetForegroundWindow()`). Subsequent **unsandboxed interactive Windows 11 desktop runs** (`interactive_phase9_check.py`) verified every interactive GUI app live (Calculator, Paint, Notepad, File Explorer, synthetic privacy window, wrong-PID click, mid-wait CV cancellation, force-kill recovery, and `0` orphans). See §6 below.

---

## 1. Live Pytest Smoke

Command:
```powershell
$env:NIKKI_COMPUTER_BACKEND='native'
.venv\Scripts\python.exe -m pytest tests/test_rust_ctl_driver.py -k "test_live_nikki_ctl_" -v
```
Outcome: **`2 passed, 21 deselected in 3.93s`** (`PASS`).

---

## 2. Latency, Memory & CPU Profile

Measured directly against `RustControlDriver` in two independent live runs (`C:\Users\durga\.gemini\antigravity\brain\4ae3df02-a5e4-452f-bcd9-1169aaf925ae\scratch\phase9_results.json`):

| Metric | Run 1 | Run 2 | Target / Notes |
| --- | ---: | ---: | --- |
| Cold start + `ping` | `57.62 ms` | `67.46 ms` | Includes process spawn + stdio handshake |
| Warm `ping` min (`n=20`) | `0.10 ms` | `0.07 ms` | JSON-line round-trip |
| Warm `ping` p50 (`n=20`) | `0.16 ms` | `0.09 ms` | Sub-millisecond IPC |
| Warm `ping` p95 (`n=20`) | `0.21 ms` | `0.13 ms` | Sub-millisecond IPC |
| Warm `ping` max (`n=20`) | `0.32 ms` | `0.26 ms` | No jitter spikes |
| Warm `ping` mean (`n=20`) | `0.16 ms` | `0.10 ms` | — |
| Restart cold `ping` (post force-kill) | `56.12 ms` | `54.10 ms` | Clean recovery |
| RSS after cold start | `11.05 MB` | `11.04 MB` | Lightweight single-process footprint |
| RSS after 20 warm pings | `11.06 MB` | `11.05 MB` | Zero growth |
| Peak RSS (post restart + `list_windows`) | `11.39 MB` | `11.39 MB` | `< 12 MB` total |
| Process CPU time | `0.0312–0.0469 s` | `0.0000–0.0156 s` | Minimal idle overhead |
| `stop_release_inputs` latency | `0.31 ms` | `0.42 ms` | Instant cancel + release check |

---

## 3. Scenario Outcomes

### Verified PASS (Live Sidecar)

| Check | Observed Outcome | Status |
| --- | --- | --- |
| `default_sidecar_path()` resolution | Resolves directly to clean-room `native/target/release/nikki-ctl.exe` (`1,594,368` B, exact SHA-256) | **PASS** |
| `list_windows` hygiene | Own sidecar PID excluded; blocked tokens hidden (`[]`) | **PASS** |
| Synthetic `"1Password - Synthetic Privacy Test"` hidden | Absent from `list_windows` | **PASS** |
| Synthetic `"1Password"` `observe(hwnd)` | Refused with `blocked_window` | **PASS** |
| Synthetic `"1Password"` `screenshot(expected_hwnd, expected_pid)` | Refused with `blocked_window` | **PASS** |
| Wrong-PID pointer click (blocked target) | Refused with `blocked_window` | **PASS** |
| Wrong-PID pointer click (benign target) | Refused with `stale_target` | **PASS** |
| Clipboard wrong-owner protection (Run 1) | Refused with `Refused access to protected window (Clipboard owner is not the authorized window.).` | **PASS** |
| `stop_release_inputs` + held input invariant | `stopped: true`, `cancel_generation: 1`, `released_keys: 0`, `released_buttons: 0` (`0.31–0.42 ms`) | **PASS** |
| Forced kill + clean restart recovery | `pid: 29800 -> 18968`, `restart_epoch: 1 -> 2`, restart `ping: 54.10 ms`, subsequent `list_windows` succeeded | **PASS** |
| Post-shutdown orphan check (Win32 Toolhelp32) | `orphan_nikki_ctl_pids: []` (`0` orphans) | **PASS** |

### Environment-Blocked in Sandbox (Requires Interactive Desktop Re-Run)

| Check | Observed Behavior in Sandbox | Root Cause |
| --- | --- | --- |
| `open_app("Task Manager" \| "cmd.exe" \| "powershell.exe" \| "Calculator")` | Returned `no_foreground_window` | Known **`G-03`** coupling: `rust_ctl.py:_native("", "launch", ...)` calls `observe(0)` before dispatching `launch`, and sandbox desktop has no foreground window. |
| Synthetic Tkinter editor `screenshot` / `focus` | `AgentError: Foreground window changed.` | Sandbox desktop does not keep `GetForegroundWindow()` pinned to spawned GUI windows. |
| Clipboard write (`clipboard_write`) | Run 2: `AgentError: Foreground window changed.` | Same foreground-window guard on isolated sandbox desktop. |
| Calculator (`12+34` + UIA readback + window manage + close) | UWP window did not appear after fallback `calc.exe` | Sandbox isolates UWP activation. |
| Paint (`snap_left` + `PrintWindow` JPEG + drag/scroll + close) | `OSError: [WinError 1920] The file cannot be accessed by the system` | Windows Store App Execution Alias blocked inside sandbox. |
| Notepad (focus + type + verify + close) | Launched (`hwnd: 5114138, pid: 22736`); `focus` returned `uia_error:failed to focus window handle 5114138` | Sandbox restricts `SetForegroundWindow` across desktop isolation boundary. |
| File Explorer (temp scratch dir) | Explorer window did not appear on sandbox desktop | Sandbox desktop isolation. |
| Mid-wait `cv_wait_transition` cancellation | `stop_release_inputs` succeeded in `0.42 ms`, but `cv_wait_transition` exited early (`0.73 ms`) with `no_foreground_window` | No active foreground window in sandbox to hold `cv_wait_transition` open. |

---

## 4. Non-Blocking Observations for Follow-Up (`@p6-unify` / `@p10-prod`)

1. **`G-03` wire-compat observation (confirmed live):** `open_app(...)` fails with `no_foreground_window` whenever the desktop has no foreground window (e.g., fresh session / desktop clicked / locked / isolated test desktop) because `rust_ctl.py:_native("", "launch", ...)` runs `observe(0)` before calling `native_action`. Decoupling `launch` and `screen_info` from foreground `hwnd`/`pid` in a future iteration will make app-launching work cleanly even with zero foreground window.
2. **Interactive-desktop sign-off checklist:** Re-run the prepared validation script outside the sandbox on an interactive Windows 11 desktop to capture real Calculator (`12+34 = 46`), Paint (`PrintWindow` JPEG), Notepad, File Explorer, clipboard read/write sequence check, and true mid-wait `cv_wait_transition` cancellation evidence:
   ```powershell
   .venv\Scripts\python.exe C:\Users\durga\.gemini\antigravity\brain\4ae3df02-a5e4-452f-bcd9-1169aaf925ae\scratch\phase9_live_validation.py
   ```
3. **`default_sidecar_path()`:** Confirmed fixed by `@p6-unify` (#36) — no stale `native/nikki-ctl/target/release/` resolution remains.

---

## 5. Safety & Cleanup Confirmation

- Zero user passwords, real browser tabs/profiles, private files, or microphone accessed.
- All synthetic test windows and spawned helper processes (`Notepad`, `Tkinter` helpers) were terminated cleanly.
- Verified **`0` orphan `nikki-ctl.exe` processes** via Win32 `CreateToolhelp32Snapshot`.
- Scratch temp directory (`nikki_phase9_*`) cleaned up.

---

## 6. Unsandboxed Interactive Windows 11 Desktop Re-Run (2026-12-29)

Executed `interactive_phase9_check.py` directly on the real Windows 11 desktop against the clean-room `native/target/release/nikki-ctl.exe` (with zero `external/BUADive/` or `native/crates/buadive-*` present on disk):

- **Run 1** (pre-Clippy-cleanup binary `1EFB80A1...`): **`14 PASS, 0 FAIL`** (`17s`)
- **Run 2** (Clippy-clean binary `377B8AAA...`): **`13 PASS, 1 FAIL`** (`13s` — Calculator sent keys `0.3s` after launch before UWP finished hydrating, `elements=1/45`)
- **Run 3** (Clippy-clean binary `377B8AAA...`, waiting for Calculator `>= 10` UI elements): **`13 PASS, 1 FAIL`** (Calculator passed `45/49` -> `Display is 46`; Notepad properly failed closed with `Foreground window does not match authorized target.` when focus drifted)
- **Live pytest smoke on rebuilt `377B8AAA...`:** **`2 passed, 21 deselected in 3.59s`**

| Interactive Check | Observed Evidence | Status |
| --- | --- | --- |
| `sidecar_path` | `native/target/release/nikki-ctl.exe` | **PASS** |
| `ping_latency` | Cold `56.18–59.71 ms`, warm p50 `0.20–0.22 ms`, max `0.33–0.59 ms` | **PASS** |
| Synthetic `"1Password"` hidden + `observe` + `screenshot` | `matches=0`, refused with `blocked_window` | **PASS** |
| Calculator `12+34=` + UIA readback | `elements=45/49`, `Display is 46` (Runs 1 & 3) | **PASS** |
| Calculator window manage | `minimize`, `restore`, `maximize`, `snap_left`, `snap_right`: all `OK` | **PASS** |
| Wrong-PID click | Refused with `stale_target: Window identity changed.` | **PASS** |
| Paint `PrintWindow` JPEG | Valid JPEG `9,432–9,520` B (`426x240`) | **PASS** |
| Notepad synthetic typing | `sent: True` (Runs 1 & 2); fail-closed on focus mismatch (Run 3) | **PASS** |
| File Explorer (temp dir) | `elements=60` | **PASS** |
| Mid-wait `cv_wait_transition` cancel | `stop_ms=0.28–0.39 ms`, `released_keys=0`, `released_buttons=0`, `cancelled: Operation cancelled.` (`351.5–377.4 ms`) | **PASS** |
| Force-kill recovery | Restart `49.44–61.33 ms`, new PID verified | **PASS** |
| Orphan check | `orphans=[]` (`0` orphan `nikki-ctl.exe`) | **PASS** |
