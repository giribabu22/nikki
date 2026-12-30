# Final Windows 11 Live Verification — G-03, F-15 & End-to-End Report

**Status:** **Completed on an unlocked interactive Windows 11 desktop** (`UserInteractive=True`, `LogonUI` count `0`) outside the sandbox.  
During interactive live testing, **1 genuine product defect** was discovered (`CLIPBRDWNDCLASS` / hidden clipboard-owner HWND rejected with `target_not_found`), fixed fail-closed in `native/nikki-ctl/src/main.rs` with unit tests (`96/96` Rust tests passed), rebuilt as release `nikki-ctl.exe`, and re-verified live (**6/6** targeted interactive checks passed, **2/2** live pytest smoke passed, **0** orphan processes, clipboard restored).  
Real `main.py` HTTP `/v1/tasks` + live Ollama (`qwen2.5:7b-instruct`) E2E launched Notepad PID `29416` via `app_open` after live API approval and reported an honest `uncertain` / `requires_verification` outcome.

**Default backend:** Remains `python` (`NIKKI_COMPUTER_BACKEND=native` is opt-in only).  
**Strict boundaries verified:** No BUADive reintroduction, no `NIKKI_BUNDLE_CTL=1`, no dependency/packaging edits, no weakened assertions, no Git operations, `0` orphan `nikki-ctl.exe` processes.

---

## 1. Windows Version & Environment

| Property | Value |
| --- | --- |
| OS (`HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion`) | `ProductName=Windows 10 Home Single Language`, `DisplayVersion=26H2`, `CurrentBuild=26300`, `UBR=10253`, `ReleaseId=2009` |
| .NET OS String | `Microsoft Windows NT 10.0.26300.0`, `AMD64` |
| Interactive Desktop | `UserInteractive=True`, `LogonUI` count `0` (unlocked interactive desktop, explicit user approval for `BypassSandbox: true`) |
| Rust / Cargo | `rustc 1.99.0 (b940084d7 2026-09-28)`, `cargo 1.99.0 (5f94df478 2026-08-27)` |
| Python | `Python 3.11.15` (`.venv\Scripts\python.exe`) |
| External Ollama | **Available live** outside sandbox (`http://127.0.0.1:11434/api/tags` HTTP `200`, `20` models incl. `qwen2.5:7b-instruct`, `qwen2.5:3b`, `gemma3:4b`, `qwen3-vl:2b`) |
| Local Loopback HTTP API | **Available live** outside sandbox (`http://127.0.0.1:18771/v1/health` HTTP `200`, bearer token auth) |

---

## 2. Release Binary Build Hashes & Dependency Check

### Build Commands
```powershell
# Initial pre-fix build (verified before interactive run):
cmd.exe /c 'call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul && cargo build --manifest-path native/Cargo.toml --release --bin nikki-ctl'

# Post-fix test + rebuild after fixing hidden CLIPBRDWNDCLASS clipboard-owner defect in main.rs:
cmd.exe /c 'call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul && cargo test --manifest-path native/Cargo.toml --workspace && cargo build --manifest-path native/Cargo.toml --release --bin nikki-ctl'
```

### Release Binary Artifacts
| Build | Path | Size (B) | Modified (UTC) | SHA256 | Result |
| --- | --- | --- | --- | --- | --- |
| Initial (pre-fix, verified before `task-185`) | `native\target\release\nikki-ctl.exe` | `1,596,928` | `2026-12-29T10:08:49Z` | `06A2680326BA5CB375166CB13F6D1AB6A820CD72DC2E1610A897BBCABB7FD431` | Exit `0` (`17.62s`), `95/95` Rust tests |
| Final (post-fix, `CLIPBRDWNDCLASS` fix) | `native\target\release\nikki-ctl.exe` | `1,602,048` | `2026-12-29T11:15:33Z` | `10EC09B22CC8809835311B3925389727DD49D2E8E41EC37855DC78F471E4F033` | Exit `0` (`33.60s`), **`96/96` Rust tests** |

### Zero-BUADive / Clipboard Dependency Check
Pattern checked (case-insensitive): `buadive|arboard|clipboard-win|clipboard`
- `native\Cargo.toml`, `native\*\Cargo.toml`, `native\Cargo.lock`: **0 matches**.
- `cargo tree --manifest-path native/Cargo.toml --workspace`: **0 matches** (`69` unique crates).

---

## 3. Genuine Product Defect Found & Fixed

### Defect: Hidden/message-only clipboard owner windows (`CLIPBRDWNDCLASS`, `TkChild`) rejected with `target_not_found`
- **Observed live on Windows 11:**
  - `g03_clipboard_read_valid_owner_no_fg` (Tkinter helper `hwnd=10291902`, `class="TkChild"`, `pid=2012`) failed with `target_not_found: window hwnd 10291902 not found` (binary `06A2680326...`).
  - `g03_clipboard_read_notepad_owner_no_fg` (minimized Notepad `hwnd=2164682`, clipboard owner `hwnd=2361036`, `class="CLIPBRDWNDCLASS"`, `pid=28152`) failed with `target_not_found: window hwnd 2361036 not found` (binary `06A2680326...`).
- **Root cause:** `native/nikki-ctl/src/main.rs` called `resolve_target_window(&state, owner_hwnd)`, which searched only `state.uia.list_windows()` (`EnumWindows`, filtered by `IsWindowVisible`). Windows 11 apps commonly assign clipboard ownership to hidden/message-only helper windows belonging to the app's PID.
- **Fail-closed fix (`native/nikki-ctl/src/main.rs`):**
  - Added `evaluate_hidden_clipboard_owner(...)` and `resolve_clipboard_owner_window(...)` (used for both pre-read and post-read `ClipboardRead` owner validation).
  - When `owner_hwnd` is visible in `list_windows()`, existing validation runs identically.
  - When `owner_hwnd` is hidden/unlisted:
    1. Validates `is_valid_window(owner_hwnd)` and retrieves `owner_pid = hwnd_pid(owner_hwnd)` (fails closed on missing PID).
    2. Reads `nikki_uia::window_info_from_hwnd(owner_hwnd, false)` and checks `is_blocked_window(...)` (blocks `1password.exe`, `bitwarden.exe`, `keepassxc.exe`, `consent.exe`, `taskmgr.exe`, `tor.exe`, excluded/self PIDs).
    3. Checks **all visible windows belonging to `owner_pid`** — if any visible window triggers `is_blocked_window` (e.g., an `InPrivate` / `Incognito` browser tab), fails closed with `blocked_window:{reason}`.
    4. If `is_browser_process_exact(&owner_info.process_name)` and `owner_pid` has **no visible windows**, fails closed with `blocked_window:blocked_private_window`.
  - Added Rust unit test `hidden_clipboard_owner_allows_benign_helpers_and_blocks_sensitive_or_unverifiable` in `native/nikki-ctl/src/main.rs`.
- **Re-verification:**
  - `cargo test --manifest-path native/Cargo.toml --workspace`: **96 passed, 0 failed, 0 ignored** (`nikki_browser`: 9, `nikki_ctl`: 47, `nikki_desktop`: 12, `nikki_uia`: 14, `nikki_vision`: 14).
  - Live `g03_clipboard_read_notepad_owner_no_fg` (binary `10EC09B22CC8...`, Notepad minimized, `CLIPBRDWNDCLASS` owner `hwnd=263818`, `pid=6968`, desktop foreground on another window): **PASS** (`ok: true`, `matched_marker: true`, `verified: true`).

---

## 4. Interactive Windows 11 Live Verification Results

### A. Full 16-Check Interactive Run (Pre-fix Binary `06A2680326...`, `task-185`)
Output: `C:\Users\durga\.gemini\antigravity\brain\4f6d6e1e-99b0-4515-8a7e-66f8139c125e\scratch\live_windows_interactive_results.json`  
Summary: **12/16 checks PASS**, **5/7 security checks PASS** on initial run (all 4 remaining failures explained and re-verified below).

| # | Check | Initial Result (`06A2680326...`) | Retries | Evidence |
| --- | --- | --- | --- | --- |
| 01 | `01_sidecar_path` | **PASS** | 0 | Exact path, `1,596,928` B, SHA256 `06A2680326...`. |
| 02 | `02_ping_latency` | **PASS** | 0 | Cold `53.55 ms`; warm `n=20`: min `0.05 ms`, p50 `0.07 ms`, p95 `0.11 ms`, max `0.13 ms`; RSS `11.32 MB`. |
| 03 | `03_list_windows` | **PASS** | 0 | `count=28`, own sidecar PID excluded, blocked tokens `[]`. |
| 04 | `04_synthetic_tk_editor` | **PASS** | 0 | `hwnd=396186, pid=2800`, 9 nodes, `focus_fg_confirmed=true`, JPEG `7,172` B `[382, 240]`. |
| 05 | `05_synthetic_1password_privacy` | **PASS** | 0 | Hidden in `list_windows`; `observe` -> `blocked_window`; `screenshot` -> `blocked_window`. |
| 06 | `06_launch_blocks` | FAIL (script allowlist) | 0 | `Task Manager` -> `blocked_window`, `cmd.exe` -> `target_not_found`, `powershell.exe` -> `target_not_found` (all 3 refused). Re-verified below. |
| 07 | `07_wrong_pid_click` | **PASS** | 0 | Blocked target -> `blocked_window`; benign target -> `stale_target`. |
| 08 | `08_clipboard_safe_handling` | FAIL (script bug) | 0 | Script checked nonexistent `"sent"` key on `ClipboardWrite` (`{length, verified}`); `seq 316->321`, `wrong_owner_read_error="blocked_window"`. Fixed & re-verified below. |
| 09 | `09_calculator_12_plus_34` | FAIL (`AppCatalog` scope) | 0 | `open_app("Calculator")` returned `No exact installed application match.` (Windows 11 Calculator is UWP/Store, not Start Menu `.lnk` / `App Paths`). Re-verified via `calc.exe` below. |
| 10 | `10_calculator_window_manage` | FAIL (skipped) | 0 | Skipped due to #09. Re-verified below. |
| 11 | `11_paint_printwindow_jpeg` | **PASS** | 0 | `hwnd=658370, pid=33016`, 49 nodes, JPEG `4,513` B `[213, 240]`, `snap_left`, `drag`, `scroll`, `close` sent. |
| 12 | `12_notepad_typing` | **PASS** | 0 | `hwnd=527294, pid=36736`, 54 nodes, JPEG `6,328` B `[426, 216]`, dirty title confirmed, `close` sent. |
| 13 | `13_file_explorer` | **PASS** | 0 | `hwnd=7735690, pid=31824`, 60 nodes, `saw_sample_file=true`, `close` sent. |
| 14 | `14_stop_release_inputs_mid_wait` | **PASS** | 0 | `stop_ms=0.26 ms`, `cancel_generation=1`, `released_keys=0`, `released_buttons=0`, `cv_outcome.error="cancelled"` (`378.15 ms`). |
| 15 | `15_forced_kill_and_restart` | **PASS** | 0 | PID `4444 -> 36148`, epoch `1 -> 2`, restart ping `27.32 ms`, `list_windows` `count=10`. |
| 16 | `16_orphan_check` | **PASS** | 0 | `orphan_nikki_ctl_pids: []`, clipboard restored (`2,169` chars). |

### B. Targeted Interactive Re-Run (Post-Fix Binary `10EC09B22CC8...`, `task-221`)
Output: `C:\Users\durga\.gemini\antigravity\brain\4f6d6e1e-99b0-4515-8a7e-66f8139c125e\scratch\targeted_interactive_results.json`  
Summary: **6/6 PASS** (plus live pytest smoke: **2 passed, 21 deselected in 1.68s**).

| Check | Result | Details |
| --- | --- | --- |
| `06_launch_blocks` | **PASS** | `Task Manager` -> `blocked_window`, `Command Prompt` -> `blocked_window`, `Windows PowerShell` -> `blocked_window`, `PowerShell` -> `target_not_found`, `cmd.exe` -> `target_not_found`, `powershell.exe` -> `target_not_found` (6/6 refused). |
| `08_clipboard_safe_handling` | **PASS** | `seq 405 -> 410`, `write_result={"length": 26, "verified": false}`, `unknown_owner_read_error="blocked_window"`. |
| `09_calculator_12_plus_34` | **PASS** | Launched via `calc.exe` (`open_app("Calculator")` honestly noted as `target_not_found`), `uwp_wait_polls=2`, `45` nodes, `focus_retries=0`, `Display is 46`, JPEG `6,535` B `[424, 240]`. |
| `10_calculator_window_manage` | **PASS** | Normalized from remembered maximized state, then verified `minimize` (`verified=true`), `restore` (`verified=true`), `maximize` (`verified=true`), `snap_left` (`[0,0,768,864]`, `verified=true`), `snap_right` (`[768,0,1536,864]`, `verified=true`), `close_sent=true`, `closed_cleanly=true`. |
| `g03_launch_open_app_notepad_no_fg` | **PASS** | `driver.open_app("Notepad")` with `hwnd=0, pid=0` launched Notepad `hwnd=1115270, pid=6968` while foreground was on another window. |
| `g03_clipboard_read_notepad_owner_no_fg` | **PASS** | Notepad minimized (`notepad_minimized=true`), clipboard owner `CLIPBRDWNDCLASS` (`hwnd=263818, pid=6968`), foreground on another window -> `ok=true`, `matched_marker=true`, `verified=true`. |

*Cleanup:* `orphan_nikki_ctl_pids: []`, clipboard restored (`mode: "unicode_text"`, `restored_len: 15`).  
*Intermediate retry note:* First run of `task-192` passed 3/6 (identifying `CLIPBRDWNDCLASS`, Calculator's remembered maximized state, and `"Windows PowerShell"` display name); first run of rebuilt binary hit a transient stale Calculator `hwnd=132792` during UWP startup, fixed in the test harness with re-discovery.

---

## 5. Security Verification Results

### A. Live Native Binary Security (`task-185` + `task-221`)
| Check | Result | Details |
| --- | --- | --- |
| `target_required_rejects_invalid_hwnd_pid` | **PASS (36/36)** | `focus`, `click`, `type`, `hotkey`, `manage`, `screenshot` × `(0,0),(123,0),(0,123),(-1,123),(-5,0),(123,-1)` -> all `invalid_args`. |
| `target_optional_rejects_partial_negative_hwnd_pid` | **PASS (16/16)** | `launch`, `screen_info`, `clipboard_read`, `clipboard_write` × `(123,0),(0,123),(-1,0),(-1,123)` -> all `invalid_args`. |
| `g03_screen_info_no_fg` | **PASS** | `hwnd=0, pid=0` -> `ok=true`, `1536x864`, `verified=true`. |
| `g03_clipboard_read_unknown_owner_no_fg` | **PASS** | `hwnd=0, pid=0`, empty/unknown owner -> `blocked_window: Unknown clipboard owner.`. |
| `g03_clipboard_write_no_fg` | **PASS** | `hwnd=0, pid=0`, `seq 327 -> 332`, `ok=true`, `length=19`, `verified=false`. |
| `g03_launch_open_app_notepad_no_fg` | **PASS** | `hwnd=0, pid=0` -> launched Notepad `pid=6968`. |
| `g03_clipboard_read_notepad_owner_no_fg` | **PASS** (post-fix) | Minimized Notepad `CLIPBRDWNDCLASS` owner -> `ok=true`, `matched_marker=true`, `verified=true`. |

### B. Python / Gateway F-15 Security (from earlier verified run)
- `.venv\Scripts\python.exe -m pytest -vv tests/test_security_remediation_py.py -k f15`: **5 passed, 35 deselected in 3.93s**.
- Real `gateway` + `ApprovalBroker` + `WindowsAdapter` + `RustControlDriver` -> real `nikki-ctl.exe`: **4/4 passed** (approved `clipboard_read` reached real sidecar; denied `clipboard_write` masked card digits & made `0` native calls; `personal_info=False` refused before approval; denied `app_open("Notepad")` made `0` native calls).

---

## 6. Full Real `main.py` End-to-End Verification (Live HTTP API + Live Ollama)

Command: `.venv\Scripts\python.exe C:\Users\durga\.gemini\antigravity\brain\4f6d6e1e-99b0-4515-8a7e-66f8139c125e\scratch\run_real_e2e.py`  
Environment: `NIKKI_COMPUTER_BACKEND=native`, `NIKKI_CTL_PATH=...\native\target\release\nikki-ctl.exe` (`10EC09B22CC8...`), `NIKKI_LOCAL_API=true`, `NIKKI_LOCAL_API_PORT=18771`, `QT_QPA_PLATFORM=offscreen`.  
Live runtime reported by `GET /v1/health`: HTTP `200`, `external_ollama: true`, `ram_gb: 32`, `tools on qwen2.5:7b-instruct`. **Zero mocking.**

| Run | Goal Submitted to `POST /v1/tasks` | Observed Pipeline Transcript | Outcome & Cleanup |
| --- | --- | --- | --- |
| `task-226` | `"List the currently open desktop windows and tell me how many there are."` (`kind="desktop"`) | Routed to web research (`"On it. I'll look that up in my browser..."`), ran 9 web steps, completed with generic Windows shortcut advice. | **Finding:** `control.py` routed the phrase to research rather than native `list_windows`. `0` orphans. |
| `task-233` | `"Open Notepad"` | Routed to `domain="apps"`. Small-brain warning emitted. Ollama called `open_editor_file(file_path="notepad.exe", line_number=1)` twice (`dev_tools_server.py` raised `ValueError: 'notepad.exe' is an app, not a file`, stripped by MCP as `UnexpectedToolError` and marked `verified` by verifier). Loop detector stopped truthfully (`status="failed"`). | **Finding:** Tool-choice & MCP error-surface gap (out of scope for G-03/F-15). `0` orphans. |
| `task-246` | `"Launch Notepad using the app_open tool, then tell me what happened."` | `planning` -> `running` -> `waiting_approval` (`9fbc9042...`: `"Open notepad.exe?"`) -> `POST /v1/approvals/...` (`approved: true, decided_via: "api"`) -> `nikki-ctl.exe` returned `target_not_found` (`30 ms`, because `AppCatalog` stores `"Notepad"`, not `"notepad.exe"`) -> truthful `verdict: "failed"`. | **Full pipeline verified** (incl. real approval + native refusal). `0` orphans. |
| `task-254` | `"Call app_open with app='Notepad' (do not include .exe) to open Notepad, then tell me what happened."` | `planning` -> `running` -> `waiting_approval` (`2ac046b1...`: `"Open Notepad?"`, `tier="low"`) -> `POST /v1/approvals/2ac046b1...` (`200 OK`, `decided_via="api"`) -> real `RustControlDriver` -> real `nikki-ctl.exe` (`G-03`, `hwnd=0, pid=0`) **launched real Notepad PID `29416`** -> `verifier.py` kept verdict strictly honest (`"uncertain"`, `status="requires_verification"`, `delivered=true`, summary `"I attempted the action but couldn't verify the result. Check the app before trying again."`). | **Full real E2E verified** (intent, planning, permissions, approval, native G-03 launch, honest G-02 verification). Closed Notepad PID `29416`, `0` orphans. |

---

## 7. Remaining Limitations & Out-of-Scope Findings

1. **`AppCatalog` scope for UWP/Store apps:** `open_app("Calculator")` returns `target_not_found` because `AppCatalog` intentionally restricts discovery to Start Menu `.lnk` and Registry `App Paths` (no unrestricted `shell:AppsFolder` / PATH fallback). Classic desktop apps in `App Paths` / Start Menu (e.g., `Notepad`) launch cleanly via `open_app`.
2. **Exact name match in `app_open`:** `native_actions.rs` matches `AppCatalog` display names (`"Notepad"`), not executable names with `.exe` (`"notepad.exe"`).
3. **`app_open` post-launch verification:** `nikki-ctl.exe` truthfully returns `{"sent": true, "verified": false, "hwnd": 0}`, so `verifier.py` keeps the verdict `uncertain` (`requires_verification`) and the task runner reports `failed` / `"check the app"` rather than claiming unverified success (G-02).
4. **LLM routing / MCP error surfacing (out of scope):**
   - `control.py` routed `"List the currently open desktop windows..."` to web research even with `kind="desktop"`.
   - `qwen2.5:7b-instruct` initially chose `open_editor_file("notepad.exe")` for `"Open Notepad"`, and MCP wrapped the `ValueError` hint as `UnexpectedToolError` (which `verifier.py` logged as `verified`).
5. **Python-side foreground defense-in-depth:** `nikki/agent/apps.py` and `adapters.py:windows_in_reach` still retain foreground-window inspection (documented in `G03_F15_FINAL_FIXES.md`).
6. **Non-digit secret masking in F-15 prompts:** `mask_value(args.get("text"), "clipboard")` redacts digit/card runs (`>= 6` digits), not arbitrary non-digit secrets.
7. **Binary hash note:** Initial pre-fix hash `06A2680326...` was verified prior to `task-185`; final post-fix hash after resolving the live `CLIPBRDWNDCLASS` defect is `10EC09B22CC8809835311B3925389727DD49D2E8E41EC37855DC78F471E4F033`.
8. **Out of scope:** Git cleanup/commits, `NIKKI_BUNDLE_CTL=1`, installer/packaging changes, Authenticode signing, and flipping the default backend from `python` to `native`.
