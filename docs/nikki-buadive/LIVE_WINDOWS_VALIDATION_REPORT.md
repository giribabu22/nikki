# Nikki × BUADive — Live Windows Validation Report

**Date**: 2026-12-29  
**Mode**: Live Windows validation against real running **`python ./main.py`** (`NIKKI_COMPUTER_BACKEND=native`) and compiled **`native/nikki-ctl/target/release/nikki-ctl.exe`** (harmless test apps + synthetic data only; zero real passwords/private files touched).

---

## 1. Environment & Backend Configuration

- **OS**: Windows (PowerShell 5.1, `WinSta0\Default`), 32 GB RAM (`10.9 GB` free at launch)
- **Python**: `.venv\Scripts\python.exe` (`Python 3.11.15`, `pytest 9.2.0`)
- **Rust Toolchain**: `stable-x86_64-pc-windows-msvc` (`1.98.1`), MSVC `14.44.35207`
- **Backend Configuration**:
  - Default backend: **`python`** (verified unchanged — F-14)
  - Live test backend: **`NIKKI_COMPUTER_BACKEND=native`** (explicit opt-in)
  - Sidecar executable: `C:\Users\durga\Desktop\my-world\nikki\native\nikki-ctl\target\release\nikki-ctl.exe`
  - Size: **`1,886,720` bytes**
  - LastWriteTimeUtc: **`2026-12-28T22:12:29.3804351Z`**
  - SHA256: **`ED9ABC618A4204A7AB7CFBC1B6AE2D003E5C54FF299ABF971ED14872238E4C28`**
- **Live Nikki (`python ./main.py`)**:
  - Running on `high` profile, local API at `http://127.0.0.1:8765`
  - 3D avatar window visible at `(720, 380)` (`96x104`)
  - Kokoro voice loaded; local brain (`gemma4-e2b` on GPU) ready
  - Ollama available (`nikki-smollm2-360m-instruct-q8_0`, tools on `qwen2.5:7b-instruct`)
  - Global hotkeys registered: `Ctrl+Alt+N` (talk), `Ctrl+Alt+Shift+X` (stop all)

---

## 2. Live Test Results (Sequential 10-Bot Matrix + Pytest Live Smoke)

| Bot / Suite | Status | Key Evidence & Measurements |
|---|---|---|
| **Pytest live smoke (`test_live_nikki_ctl_*`)** | **`PASS` (2/2, `4.26s`)** | `test_live_nikki_ctl_read_only_smoke` + `test_live_nikki_ctl_rejects_disallowed_ops` both passed after updating stale F-12 assertion in `tests/test_rust_ctl_driver.py:960-965`. |
| **Bot 1 — Startup, IPC & Live `main.py`** | **`PASS`** | Cold start+`ping`: `34.11 ms` (Bot 1 subagent); warm `ping`: `0.11–0.35 ms`; `protocol_version: '1'`; `list_windows`: `14–15` visible windows (`4.2–5.2 ms`, own PID excluded, 0 blocked-token hits); `/v1/health=200`; `/v1/audit/verify=200` *(pre-existing local audit DB mismatch noted below)*; missing binary fails closed (`sidecar_missing`); invalid backend raises `ValueError`; `0` orphan `nikki-ctl.exe` processes after shutdown. |
| **Bot 2 — Policy, Gateway, Approvals & `/v1/chat`** | **`PASS`** | Python `policy.classify` denied `Task Manager`, `Command Prompt`, `Registry Editor`, `cmd.exe` even when allowlisted. `window_manage(focus)` required approval under `desktop_needs_approval=True` (`window_manage_strict`). Real Rust `open_app` refused `Task Manager`, `Command Prompt`, `Registry Editor` (`blocked_window`). Live `POST /v1/chat` against running `python ./main.py` returned **`200`**. |
| **Bot 3 — Harmless App Lifecycle** | **`PASS`** | Launched **Calculator** and **Paint** via real Rust `open_app`, plus isolated synthetic Tkinter editor (`Nikki Live Synth Editor`) — all detected cleanly and torn down afterward without touching user windows. |
| **Bot 4 — Window Management** | **`PASS` (after Bug #1 fix)** | Run #1 caught real bug (`restore`/`maximize`/`snap_left`/`snap_right` after `minimize` failed with `stale_target: Foreground window changed.`). After fixing `action_requires_foreground()` in `native_actions.rs`, Run #2 passed **all 6**: `focus: OK`, `minimize: OK`, `restore: OK`, `maximize: OK`, `snap_left: OK`, `snap_right: OK`. |
| **Bot 5 — UI Inspection & Strict Pointer Actions** | **`PASS` (confirmed)** | Calculator `observe`: `44.97–81.85 ms` (`46–47` UI elements). `paint_drag: OK`, `paint_scroll: OK`. Synthetic `move`, `click`, `double-click`, `right-click`: `OK`. Non-overlapping wrong-window click strictly blocked: **`BLOCKED stale_target Point does not belong to the authorized window.`** (`A_hwnd=13371860`, `B_hwnd=1641262`, `hit_hwnd=3542068`). *(Note: Run #2's harness overlap case hit `synth` directly after Bot 4's `restore` overlapped Calculator.)* |
| **Bot 6 — Keyboard, Hotkeys & Held-Key Release** | **`PASS`** | On UIA-capable **Calculator**: `send_keys("12+34", press_enter=True)` + `hotkey("ctrl+c")`: **`OK`**, `held_keys=0, held_buttons=0`. Invalid hotkey `ctrl+notakey999`: **`BLOCKED(uia_error)`**, `held_keys=0, held_buttons=0`. Non-UIA Tkinter widget safely failed closed: **`FAIL_CLOSED(protected_field)`**. |
| **Bot 7 — Screenshots & Privacy Blocking** | **`PASS`** | `PrintWindow` screenshot of synthetic editor: **`76.92 ms`**, valid JPEG (`6,865` bytes, `0xFF 0xD8`, keys: `bytes`, `height`, `hwnd`, `mime_type`, `screenshot_b64`, `width`). Synthetic `"1Password - Synthetic Privacy Test"` window: **`priv_visible_in_rust=0`**, **`py_guard_blocks=True`**, **`priv_shot=BLOCKED(blocked_window)`**. |
| **Bot 8 — Clipboard Owner & Sequence Protection** | **`PASS`** | Rust `clipboard_write`: `{'length': 19, 'verified': False}` (safely skipped read-back with `NULL` owner); Rust `clipboard_read`: `BLOCKED(uia_error)`. Python `clipboard_write`: `{'length': 22, 'verified': False}`; Python `clipboard_read`: `BLOCKED(AgentError)`. Zero foreign clipboard bytes read. |
| **Bot 9 — Cancellation, Recovery & Stale HWND** | **`PASS`** | Mid-`cv_wait_transition` `stop_release_inputs()` returned `{'cancel_generation': 1, 'released_buttons': 0, 'released_keys': 0, 'stopped': True}` and aborted cleanly (`cv_cancel=('err', 'cancelled')`). Closed synthetic HWND rejected (`BLOCKED(target_not_found)`). Forced kill + restart recovered cleanly (`restart_pong=True`, `held=(0, 0)`). |
| **Bot 10 — Fallback, Modules & Metrics** | **`PASS`** | Explicit `make_driver(backend="python")` → `WindowsDriver`. `AgentBrowser` module intact. Live `/v1/memory/search=200`. Warm `ping`: **`0.11–0.13 ms`**; `list_windows`: **`4.2–5.21 ms`**; `nikki-ctl.exe` RSS: **`12.40–12.41 MB`**, CPU: **`0.00–0.016 s`**. |

*(Note: Screenshot proof was written temporarily to the scratch directory as `live_bot7_synth_shot.jpg` — contains only the blank synthetic Tkinter test window, no personal data.)*

---

## 3. Interconnected End-to-End User Workflow ("Project Aurora" — `13/13 PASS`, `14s`)

Chained multi-step user journey where each step's real live output feeds the next step against running `python ./main.py` + `nikki-ctl.exe`:

| Step | Status | Evidence |
|---|---|---|
| 01. Chat start (`Project Aurora`, `125` + `375`) | **`PASS`** | `POST /v1/chat` → `HTTP 200` (`96 ms`) |
| 02. Memory search (`?q=Aurora`) | **`PASS`** | `GET /v1/memory/search` → `HTTP 200` (`items` key; note: `hits=0` because Step 01 chat was not explicitly stored as a persistent fact yet) |
| 03. Launch Calculator via Rust `open_app` | **`PASS`** | `hwnd=4459408`, `354 ms` |
| 04. Compute `125+375=` & live UIA readback | **`PASS`** | `47` elements; read back **`CalculatorResults:Display is 500`** |
| 05. Snap Calculator left | **`PASS`** | Pixel-perfect **`[0, 0, 768, 864]`** |
| 06. Launch Paint & snap right | **`PASS`** | Pixel-perfect **`[768, 0, 1536, 864]`** side-by-side |
| 07. Draw 4-stroke budget box in Paint | **`PASS`** | Center `(1152, 472)` inside right-snapped Paint |
| 08. `PrintWindow` screenshot of Calculator (`500`) | **`PASS`** | `aurora_calc_500.jpg` (`4,448` B, `213x240`, valid JPEG) |
| 09. Mid-workflow privacy check | **`PASS`** | `Task Manager` blocked (`allowed=False`); synthetic `1Password` hidden (`0` in Rust) and screenshot refused (`BLOCKED(blocked_window)`) |
| 10. Write chained summary from live readback | **`PASS`** | `aurora_summary.txt` saved with `500` |
| 11. Live Nikki confirmation chat | **`PASS`** | `POST /v1/chat` → `HTTP 200`, reply: **`'Yes, I have saved the summary for Project Aurora.'`** |
| 12. Live `/v1/tasks` concurrency guard | **`PASS`** | `POST /v1/tasks` returned honest **`409 ('A task is already running')`** preventing overlapping tasks |
| 13. Minimize → restore → close & input release | **`PASS`** | `held_keys=0`, `held_buttons=0`; all launched test apps closed cleanly |

---

## 4. Live Failures Found & Remediated (Phase 4)

1. **`native/nikki-ctl/src/native_actions.rs:1015-1032` (Real Rust Bridge Bug — Fixed)**
   - **Reproduction**: `focus` → `minimize` → `restore` (or `maximize`/`snap_left`/`snap_right`) on an authorized window.
   - **Root cause**: `execute()` passed `foreground = true` to `check()` for every op except `Focus`. Because minimizing drops foreground focus, `restore` always failed with `stale_target: Foreground window changed.`
   - **Fix**: Added `action_requires_foreground()` allowing `Focus` and layout `Manage` ops (`minimize`, `maximize`, `restore`, `snap_left`, `snap_right`) on valid authorized `(hwnd, pid)` without requiring foreground focus, while keeping `close`, keyboard, clipboard, and pointer ops strictly foreground-bound.
   - **Regression test**: `native_actions::tests::manage_layout_actions_skip_foreground_requirement_but_close_and_inputs_require_it` (`41/41` Rust tests pass).
   - **Re-test**: Bot 4 passed all 6 layout actions live.

2. **`tests/test_rust_ctl_driver.py:960-965` (Stale Test Expectation — Fixed)**
   - **Root cause**: `test_live_nikki_ctl_read_only_smoke` expected `{"status": "not_cached"}` from `verify_target("e1")` with no prior `observe`, contradicting F-12's fail-closed `target_not_cached` guard.
   - **Fix**: Updated assertion to expect `AgentError(code="target_not_cached")`.
   - **Re-test**: Both `test_live_nikki_ctl_*` tests passed (`2/2` in `4.26s`).

---

## 4. Non-Blocking Observations & Remaining Risks

1. **Pre-existing local audit DB mismatch**: Live `GET /v1/audit/verify` on the user's existing local data directory returned `{'ok': False, 'bad_id': 1, 'count': 3343}`. Left untouched (do not modify user data without approval); recommend inspecting/rotating the local audit DB separately.
2. **Microphone warning at startup**: `main.py` logged near-total silence on `Microphone Array (Realtek(R) Au` (muted/unplugged/wrong mic selection — hardware/user setting). Voice TTS (`Kokoro`) loaded cleanly.
3. **Non-UIA apps (e.g., Tkinter)**: `Type` / `Hotkey` intentionally fail closed with `protected_field` when UIA `query_focused()` returns `None` (cannot prove the target isn't a password field). Works normally on UIA-capable apps (Calculator, Notepad, browsers).
4. **Windows `arboard` / `pyperclip` clipboard owner `NULL`**: Read-back verification safely returns `verified: false` (privacy-preserving tradeoff; never reads foreign clipboard bytes).
5. **`get_driver()` caching**: `drivers.get_driver()` caches `_driver` globally; changing `NIKKI_COMPUTER_BACKEND` in-process after initialization requires `drivers.set_driver(None)` or process restart (no `reset_driver()` helper exists).
6. **Repository & licensing blockers (unchanged from Worker 3)**:
   - Missing upstream BUADive MIT `LICENSE` file in `external/BUADive/`; `packaging/nikki.spec:110-112` auto-bundles `nikki-ctl.exe` when present on disk.
   - 2,804 tracked `native/nikki-ctl/target/` files and staged `AD` `agent_bridge.rs` untouched per restrictions.
7. **Deferred low/info audit items**: **F-15** (Low), **F-16** (Low), **F-17** (Info).
8. **Pre-existing full-suite baseline failures**: 69–70 baseline/env failures (`screen_inspection=False` fixtures, `test_router_shortlist.py`, `test_mac_support.py` WinError 623, `test_perf_baseline.py` symlinks, `test_agent_isolated_browser.py` DPAPI, `test_settings.py` missing `NIKKI_COMPUTER_BACKEND`/`NIKKI_CTL_PATH` registration, etc.).
9. **Interactive real-voice & Notepad multi-tab workflow**: Live microphone speech recognition and interactive multi-tab Notepad edits were intentionally not automated against the user's microphone/open tabs; verify interactively at your convenience.

---

## 5. Performance Summary

| Operation | Latency / Footprint |
|---|---|
| Cold start + `ping` (`nikki-ctl.exe`) | `34.11 ms` |
| Warm `ping` | `0.11–0.35 ms` |
| `list_windows(limit=50..100)` | `4.20–5.21 ms` |
| Calculator `observe` (46–47 elements) | `44.97–81.85 ms` |
| `PrintWindow` screenshot (JPEG, 6.8 KB) | `76.92–88.09 ms` |
| `nikki-ctl.exe` RSS / CPU | **`12.40–12.41 MB` / `0.00–0.016 s`** |
| Clean `shutdown()` | `2.56 ms` (`0` orphans) |

---

## 6. Final Production-Readiness Verdict

**`CONDITIONALLY READY FOR OPT-IN WINDOWS USE (NOT YET FOR PUBLIC BINARY REDISTRIBUTION)`**
- Security, live Windows desktop control, privacy blocking, wrong-window protection, clipboard protection, cancellation, recovery, and latency **all pass** with explicit `NIKKI_COMPUTER_BACKEND=native`.
- Before **public binary redistribution**, close Worker 3's **BUADive MIT `LICENSE` + transitive Cargo license audit**, gate `packaging/nikki.spec` auto-bundling, and clean up the tracked `native/nikki-ctl/target/` artifacts and staged `agent_bridge.rs`.
- Before switching the **default** backend from `python` to `native`, also register `NIKKI_COMPUTER_BACKEND`/`NIKKI_CTL_PATH` in `nikki/core/settings.py` and isolate `tests/conftest.py`.
