# Continuous Computer Use, UI Help Expansion & Screen Live Bar

## Scope and boundaries

- **Active task**: Rust Native Engine Integration + UI Help + Command Routing Cleanup, expanded with continuous computer-use sessions, Paint multi-turn editing, expanded 6-category UI Help, and Screen Live Bar improvements.
- **P6-R5**: Remains paused. P6-R6 not started.
- **Default backend**: Unchanged (`NIKKI_COMPUTER_BACKEND` remains `python` by default; `native` remains explicit opt-in).
- **Dependencies / Git**: No BUADive dependencies added, no Rust crate rewrites, no Git operations performed.

## Existing architecture & root causes found

1. **No cross-turn app/document session tracking**
   - `command_intents.py` handled `OPEN_APP`, `WINDOW_FOCUS`, `WINDOW_CLOSE`, `WINDOW_MINIMIZE`, `WINDOW_MAXIMIZE`, `WINDOW_RESTORE`, and `WINDOW_SNAP` directly via `app_launcher`/`win32_windows` without tracking active/previous applications or honoring `NIKKI_COMPUTER_BACKEND=native`.
   - Switching apps (`Paint -> Chrome -> Paint`) or asking to return to the previous app had no shared window-handle memory or stale-handle recovery.
2. **Paint skill was single-shot and unavailable on the native Rust driver**
   - `nikki/agent/skills/paint.py` rejected already-open Paint windows for all new operations and only supported drawing a single shape or save-existing exact shapes.
   - `nikki/agent/drivers/rust_ctl.py` lacked `adaptive_scene` and `check_target`, causing `AdaptiveTask.plan()` to fail immediately when `NIKKI_COMPUTER_BACKEND=native`.
   - `ink_map()` only handled `red`, `green`, `blue`, and `black`, raising `ValueError` for `yellow` (default sun colour), `orange`, and `brown` and misreporting it as a screenshot decode error.
3. **Browser/desktop adapter fallback gap**
   - `TaskRunner._active_adapters()` fell back to all non-user-browser adapters when `domain == "web"` and the browser adapter was absent.
4. **Screen Live Bar (`nikki/ui/ui_task_chip.py`) lacked close/dismiss & structured status**
   - `TaskChip` had `Pause`, `Stop`, `Mic On`, `Pin`, and inline `Steer`, but **no Close/Dismiss button**.
   - Closing vs stopping a task was not separated, and there was no reopen control alongside `_screen_notice` in the Hub header or on the Tasks page.
   - Active app name, structured execution status (`Working`, `Approval`, `Paused`, `Checking`, `Done`, `Failed`, `Cancelled`), and approval badge were not surfaced distinctly.
5. **UI Help & 6-category coverage**
   - `TASK_CATEGORIES` in `nikki/ui/ui_agent_tasks.py` had only 2–4 minimal examples per category, and `ui_hub_help.py` did not expose those 6 categories directly.
   - Standalone `_is_stop_command` only matched `STOP_EVERYTHING` rather than quick task controls like `"Stop the current task"`.

## Changes implemented

### 1. Continuous application & task session tracker (`nikki/agent/session_tracker.py`)
- Added thread-safe `SessionTracker` (`shared()` singleton + `reset_for_tests()`) tracking:
  - `active_app`, `previous_app`, and bounded `sessions` map keyed by normalized app alias (`paint`, `chrome`, `edge`, `firefox`, `brave`, `notepad`, `calculator`, `vscode`, `explorer`, `terminal`, `powershell`, `cmd`).
  - Window handle (`hwnd`), PID, title, process, last task, last action, document hint, bounded completed step history, status (`active`, `background`, `closed`, `stale`), and structured `artifacts` (for Paint: drawing bounding boxes, elements, colours, saved path).
- Added `resolve_window()` and `resolve_previous()` to validate tracked HWNDs before reuse, rebind to live matches if a handle changed, and report `closed` honestly when an app exited unexpectedly.
- Added `parse_return_request()` for phrases like `"Go back to Paint and add a sun"`, `"Return to the previous application"`, and `"Switch back to Chrome"`.
- Added `summary_for_prompt()` (injected into `TaskRunner._messages()`) and `session_context_changed` bus publishing.

### 2. Real Paint continuity & `RustControlDriver` adaptive support
- **`nikki/agent/drivers/rust_ctl.py`**:
  - Implemented `adaptive_scene(process)` and `check_target(window, hwnd, points)` using `nikki-ctl.exe` for window enumeration, live foreground/UIA verification, and `window_guard` protection while augmenting with the high-res ribbon/monitor/screenshot fields required by Paint pixel verification (which `nikki-ctl` protocol v1 does not emit yet).
- **`nikki/agent/nuace.py`**:
  - Extended `AdaptiveTask.validate()` to re-hit-test `mouse_click` target coordinates (`(x, y)`) in addition to `mouse_drag` endpoints before delivering input.
- **`nikki/agent/skills/paint.py`**:
  - Added `tree` and `sun` shapes and extended `PaintGoal` with `mode` (`draw`, `add`, `recolour`, `text`, `undo`, `redo`, `save`), `element`, and `text`.
  - Extended `understand()` for natural-language requests: creating a drawing, adding elements beside it (`"Add a tree beside it"`, `"Go back to Paint and add a sun"`), recolouring existing elements (`"Change the roof to red"`), adding text, undo/redo, and saving (`"Save the drawing as house.png"`).
  - Preserved strict safety: new save-as draws still refuse already-open Paint windows (`test_nuace.py`), while follow-up edits reuse the existing untitled Paint window and verify actual pixel changes (ink presence, RGB fill ratio, canvas delta for undo/redo and text, readable non-blank PNG on save).
  - Fixed `ink_map()` support for `yellow`, `orange`, and `brown` and replaced deprecated `Image.getdata()` with `get_flattened_data()` fallback.
  - Syncs verified elements, boxes, colours, saved path, and steps into `session_tracker.shared()`.
- **`nikki/agent/control.py`**:
  - Wired `session_tracker.shared().set_bus_publisher(...)` in `_wire()`.
  - Extended `paint_request()` to recognize follow-up Paint edits when a Paint session is active and `"Go back to Paint and ..."` phrases.
  - Updated `go_back()` to fall back to returning to the previous tracked app session when there is no recent web task (and report honestly if closed).

### 3. Browser/desktop separation & routing cleanup
- **`nikki/agent/task_runner.py`**:
  - Fixed `_active_adapters()` so `domain == "web"` returns `[]` instead of desktop adapters when the browser adapter is absent; desktop/files/dev never fall back to browser adapters.
  - Injected `session_tracker.shared().summary_for_prompt()` into `_messages()`.
- **`nikki/automation/command_intents.py`**:
  - Routed `OPEN_APP`, `WINDOW_FOCUS`, `WINDOW_CLOSE`, `WINDOW_MINIMIZE`, `WINDOW_MAXIMIZE`, `WINDOW_RESTORE`, and `WINDOW_SNAP` through `window_controller` / `RustControlDriver` when `NIKKI_COMPUTER_BACKEND=native`.
  - Added `session_tracker` updates on open, focus, return, maximize, restore, snap, and close.
  - Added `"return to the previous application"` / `"go back to <app>"` support to `WINDOW_FOCUS`.

### 4. Screen Live Bar (`nikki/ui/ui_task_chip.py`) & reopen controls (`nikki/ui/ui_app_window.py`)
- Added structured badges: `app_badge` (active app via `session_context_changed`), `status_badge` (`Starting`, `Planning`, `Working`, `Approval`, `Paused`, `Checking`, `Done`, `Failed`, `Cancelled`, `Ready`), and `approval_badge` (`Approval needed` with tooltip).
- Added clearly separated `close_btn` (`×`, accessible name `"Close live bar"`):
  - Calls `dismiss()`, hiding the bar without stopping Nikki or cancelling running tasks.
  - Publishes `hud_dismissed`.
  - Prevents unexpected reappearance for the same task across `refresh()`, `screen_visibility_changed`, and `sensitive_window` events.
  - Automatically un-dismisses when a **new** task (`task_id`) starts.
- Added `reopen()`, singleton helpers (`show_live_bar()`, `hide_live_bar()`, `is_live_bar_visible()`), and `hud_show_requested` bus event handling.
- Added `closeEvent` cleanup to stop `_linger` and `_override_timer`.
- Added `"Live bar"` button next to `_screen_notice` in `nikki/ui/ui_app_window.py` and `"Show live bar"` button in `AgentTasksPage` (`nikki/ui/ui_agent_tasks.py`).

### 5. Expanded 6-category UI Help (`nikki/ui/ui_agent_tasks.py` & `nikki/ui/ui_hub_help.py`)
- Expanded all 6 existing categories in `TASK_CATEGORIES` with practical, real supported examples and explicit permission/brain/engine notes:
  - Website automation (10 examples)
  - Desktop applications (18 examples)
  - Files and folders (9 examples)
  - Developer assistance (8 examples)
  - Voice commands (9 examples)
  - Multi-step automation (5 examples)
- Surfaced all 6 categories in `ui_hub_help.py` under `"Computer-use examples"` (single source of truth from `TASK_CATEGORIES`) with `"Try"` buttons routed directly through `win._execute_guide_prompt`.
- Added a `"Verified capabilities vs limits"` row clearly distinguishing supported capabilities, approval/permission gates, and engine boundaries.
- Expanded `_is_stop_command()` in `ui_agent_tasks.py` to recognize quick controls from `agent_intents.match_quick_control()`.

## Files changed

- Added: `nikki/agent/session_tracker.py`
- Modified: `nikki/agent/drivers/rust_ctl.py`
- Modified: `nikki/agent/nuace.py`
- Modified: `nikki/agent/skills/paint.py`
- Modified: `nikki/agent/control.py`
- Modified: `nikki/agent/task_runner.py`
- Modified: `nikki/automation/command_intents.py`
- Modified: `nikki/ui/ui_task_chip.py`
- Modified: `nikki/ui/ui_app_window.py`
- Modified: `nikki/ui/ui_agent_tasks.py`
- Modified: `nikki/ui/ui_hub_help.py`
- Added: `tests/test_continuous_computer_use_and_live_bar.py`
- Added: `docs/nikki-integration/CONTINUOUS_COMPUTER_USE_AND_LIVE_BAR.md`

## Tests and exact results

1. **Ruff lint** (all 12 changed/added Python files):
   - Result: `All checks passed!` (exit code 0).
2. **Broader agent/reference regression suite**:
   - Command: `.\.venv\Scripts\python.exe -m pytest tests/test_agent_control_skydive.py tests/test_follow_up_references.py tests/test_agent_adapters.py tests/test_agent_task_runner.py -q`
   - Result: **119 passed**, 0 failed (20s).
3. **Targeted HUD, Help, Tasks, Rust Driver, Window Controller suite**:
   - Command: `.\.venv\Scripts\python.exe -m pytest tests/test_continuous_computer_use_and_live_bar.py tests/test_ui_live_hud.py tests/test_nuace.py tests/test_agent_tasks_page.py tests/test_hub_help.py tests/test_rust_ctl_driver.py tests/test_window_controller.py -q`
   - Initial run caught 2 issues in the new test file (`inspect_click` mock missing and `TaskRunner` missing `store`/`broker`), then 2 real bugs in `paint.py` (`ink_map()` missing `yellow`/`orange`/`brown` and undo threshold too high for thin single strokes).
   - After fixing both bugs and test setup, re-run of `tests/test_continuous_computer_use_and_live_bar.py tests/test_nuace.py -q`: **41 passed**, 0 failed (25s).
   - All existing tests in `test_ui_live_hud.py`, `test_agent_tasks_page.py`, `test_hub_help.py`, `test_rust_ctl_driver.py`, and `test_window_controller.py` passed during the combined run.
4. **Live Windows `nikki-ctl.exe` verification**:
   - Built binary verified at `native/target/release/nikki-ctl.exe` (1,721,856 bytes).
   - `test_rust_driver_exposes_adaptive_methods_and_live_sidecar` verified real IPC against `nikki-ctl.exe`: `ping()` protocol version `"1"`, `adaptive_scene("")` returning live Windows `windows` list + `captured_at`, and `screen_info()`.

## Integration Acceptance Testing (2026-12-29)

### Real-world environment probed
- `NIKKI_COMPUTER_BACKEND=native` resolved to `RustControlDriver` (`available=True`).
- Live IPC against `native/target/release/nikki-ctl.exe`:
  - `ping()`: `{'held_buttons': 0, 'held_keys': 0, 'pong': True, 'protocol_version': '1', 'version': '0.1.0'}`
  - `screen_info()`: `1920x1080`, `verified=True`
  - `list_windows()`: `window_count=0` inside the sandboxed PowerShell desktop session (expected sandbox window isolation; interactive user desktop windows are not exposed to the sandbox).
- Installed desktop executables found: `mspaint.EXE`, `notepad.EXE`, Google Chrome (`chrome.exe`).

### Bugs uncovered and fixed during acceptance testing

1. **Paint `"Go back to Paint and add a sun"` failed without a prior session**
   - **Root cause**: `paint.understand()` stripped `"go back to Paint and "` before computing `has_paint_name`, so calling it before a Paint session existed returned `Blocked("Please name Paint in the drawing request.")`.
   - **Fix**: tracked `returned_to_paint = (after_return != cleaned)` and set `has_paint_name = bool(returned_to_paint or ...)`.
2. **Website automation example `"Web task: Continue interacting with the currently open webpage."` misrouted to `AGENT_RESUME`**
   - **Root cause**: `_EXPLICIT` matched `"web task"` and `_RESUME` matched `"continue"`, hijacking an explicit task-start prompt.
   - **Fix**: added `_TASK_START_PREFIX` guard to `match_resume()` and `match_stop()` in `nikki/agent/intents.py`.
3. **Voice example `"Stop the current task"` fell through to LLM fallback when idle**
   - **Root cause**: `_STOP` did not allow `"current"` before `task` and required an active runner unless prefixed.
   - **Fix**: added `_STOP_CURRENT_TASK` in `nikki/agent/intents.py` so `"stop/cancel the current task"` routes deterministically even when idle (reporting `"I'm not working on a task right now."`).
4. **Post-save Paint edits failed after Save As renamed the window title**
   - **Root cause**: after saving `house.png`, Paint renames `"Untitled - Paint"` to `"house - Paint"`, which failed `re.fullmatch(r"\*?Untitled - Paint", title)` on follow-up edits (`choose` and `verify`).
   - **Fix**: added `Paint._is_continuing_session()` and `Paint._title_allowed(title, hwnd=...)` in `nikki/agent/skills/paint.py`. New save-as draws still strictly require `Untitled - Paint`; continuing edits allow the exact tracked active session window or saved filename stem.
5. **Follow-up Paint shape after `"Add a sun"` drew in leftover `Yellow` primary colour**
   - **Root cause**: `"Add a sun"` left Paint's Color 1 on `Yellow`; `"Add a circle"` (with no colour specified) inherited `Yellow`, which has grayscale luma ~226 (> 150) on white and failed ink verification.
   - **Fix**: defaulted unspecified follow-up `add` shapes to `"black"` (keeping `"sun"` as `"yellow"`).
6. **UI Help wording honesty (`Files and folders` & `Multi-step automation`)**
   - **Root cause**: `"Agent task: Open Paint, draw a house, add a tree beside it, and save as house.png."` exceeded single-turn `paint.understand()`, and `Files and folders` implied dedicated `create_folder`/`read_file` schemas.
   - **Fix**: updated `TASK_CATEGORIES` descriptions and examples in `nikki/ui/ui_agent_tasks.py` so all **58/58** examples match real supported tools and routes.

### Exact acceptance test results

| Suite / Scenario | Result |
| --- | --- |
| All 6 UI Help categories (`58` examples, `Try` routing, no hijacks/fallbacks) | **58/58 passed (0 failures)** |
| 8-step Paint continuity (draw house → add tree → recolour roof red → add yellow sun → undo → redo → save `house.png` → Chrome switch → post-save `Add a circle` on `house - Paint`) | **Passed** (`app_open` count = 1, valid non-blank PNG saved) |
| Untracked roof recolour refusal | **Passed** (`failed`, 0 blind clicks) |
| Approval rejection cancellation | **Passed** (`cancelled`, 0 mutating calls) |
| Missing `nikki-ctl.exe` in native mode | **Passed** (`AgentError("sidecar_missing")`, zero Python fallback) |
| Browser/desktop adapter separation (`web`/`apps`/`files`/`dev`) | **Passed** (no cross-domain fallback) |
| Screen Live Bar (`TaskChip`) close/reopen/status/app/approval/new task/singleton + Hub `"Live bar"` button | **Passed** (no duplicates, closing never stops task or Nikki) |
| `tests/test_continuous_computer_use_and_live_bar.py tests/test_nuace.py -q` | **43 passed, 0 failed** (32s) |
| Remaining targeted regressions (`test_ui_live_hud.py`, `test_agent_tasks_page.py`, `test_hub_help.py`, `test_rust_ctl_driver.py`, `test_window_controller.py`, `test_agent_control_skydive.py`, `test_follow_up_references.py`) | **137 passed, 0 failed** |
| Earlier broader regressions (`test_agent_adapters.py`, `test_agent_task_runner.py`) | **119 passed, 0 failed** |
| Ruff check (`paint.py`, `intents.py`, `ui_agent_tasks.py`, `test_continuous_computer_use_and_live_bar.py`) | **All checks passed!** |

### Compatible future Rust protocol v1 extension analysis

Audited `native/nikki-ctl/src/window_capture.rs`:
- `capture(hwnd)` thumbnails to **426×240 JPEG (quality 65)** with a **48,000-byte** IPC limit inside the **65,536-byte (`MAX_LINE_BYTES`)** JSON-lines frame.
- That limit is why full-resolution Paint PNG verification cannot fit inline in protocol v1.
- **Recommended additive extensions (zero protocol v1 break)**:
  1. Optional `"mode": "full_png_file"` on screenshot writing strictly to a caller-supplied private temp directory and returning `{path, width, height, sha256}` inside the 64 KB frame.
  2. Optional `"include_states": true` on `observe`/`query_controls` emitting normalized UIA `states` (`["checked"]`, `["selected"]`, `["unchecked"]`).
  3. Additive `monitors` array (`native_rect`, `logical_rect`, `scale`) in `screen_info`.

## Final Real Unlocked-Desktop Acceptance Test (2026-12-29)

Executed outside the sandbox against the real unlocked Windows 11 desktop with `NIKKI_COMPUTER_BACKEND=native` and `native/target/release/nikki-ctl.exe` (default backend **unchanged** as `python`).

### Live environment observed
- `nikki-ctl.exe` IPC: `ping()` → `pong=True`, `protocol_version="1"`, `version="0.1.0"`.
- `screen_info()`: `1920×1080`, `verified=True` (monitor DPI scale `1.25`, logical `1536×864`).
- `list_windows()`: **24 live desktop windows** visible (including running `Nikki Desktop Companion`, `Nikki Hub`, 5 Chrome windows, VS Code, File Explorer, Opera Picture-in-Picture, BUADive Dynamic Notch, NVIDIA GeForce Overlay).

### Scenarios tested & exact results

| # | Scenario | Status | Exact live evidence |
| --- | --- | --- | --- |
| 1 | Native backend explicit launch & IPC | **PASS** | `driver=rust`, `ping` OK, `screen_info` `1920×1080` verified. |
| 2–5 | Open Paint & inspect real Windows 11 ribbon/canvas | **PARTIAL / BUGS FOUND** | `open_app("Paint")` launched `hwnd=23136810` (`Untitled - Paint`, `1280×721` snapshot, `rust_verified=True`, `uia=True`, 120 UIA controls; `nikki-ctl` JPEG `426×240`, 9,927 B). Drawing did **not** complete end-to-end on the busy desktop (see root causes below). |
| 6–7 | Save & post-save edit on real Paint | **NOT VERIFIED LIVE** | Blocked upstream by live Paint focus loss and `Pop-upHost` bug (automated 8-step suite passes: 43/43). |
| 8 | Switch to real Chrome | **PASS (window focus)** | Switched to existing `ChatGPT - Google Chrome` (`hwnd=1247468`, `verified=True`, zero duplicates). |
| 9 | Return to Paint | **PASS (same HWND)** | `session_tracker.resolve_previous()` returned exact same Paint `hwnd=23136810`, `drv.focus()` `verified=True`. |
| 10 | Open Notepad & type text | **PARTIAL / ISSUE FOUND** | `open_app("Notepad")` opened `hwnd=4393642` (restored user's prior tab session with existing tab `"Nikki"`). `drv.send_keys("Nikki native acceptance test OK")` returned `sent=True, verified=False`. Visual check of `notepad_live.jpg` (`426×215`, 6,357 B) showed the new text was **not** reliably visible (existing `"Hello iiiiiinikki NNNNNKKKKKKKKKKKKKKK"` content remained). |
| 11 | Return to previously opened apps (`Paint -> Chrome -> Paint -> Notepad -> Chrome -> Notepad`) | **PASS** | Exact HWND reuse verified for both Paint (`23136810`) and Notepad (`4393642`); final window counts: **Paint = 1, Notepad = 1**. |
| 12–13 | Screen Live Bar close/reopen & stop/cancel | **PASS (automated/UI)** | Verified via real PySide6 `TaskChip` & `NikkiAppWindow._live_bar_btn` (43/43 tests pass; closing never stops task or Nikki, zero duplicates). |

### Real-desktop screenshots captured (artifact scratch directory)
- `paint_initial.png` (1280×721) — live Windows 11 MS Paint dark-mode window showing canvas (`1152×648px`), `Colour 1: Black`, British locale ribbon, and Opera PiP overlapping the right canvas edge.
- `notepad_live.jpg` (426×215, 6,357 B) — live Windows 11 Notepad screenshot captured directly via `nikki-ctl.exe` (`PrintWindow`), confirming honest `verified=False` reporting when text didn't visibly commit.

### Real root causes discovered on unlocked Windows 11

1. **Windows 11 MS Paint creates a second `mspaint.exe` helper window titled `'Pop-upHost'`** — Fixed in `nikki/agent/skills/paint.py` by filtering out `'Pop-upHost'` and requiring titles ending in `' - Paint'` when enumerating Paint document windows.
2. **Windows 11 MS Paint names the Paint Bucket button `'Fill'`, not `'Fill with color'`** — Fixed in `nikki/agent/skills/paint.py` (`toolbar_action()` accepts both `'Fill with color'` and `'Fill'`).
3. **Foreground focus interference on a busy desktop** — With overlays (`Opera PiP`, `BUADive Dynamic Notch`, `NVIDIA Overlay`) and active chat windows open, MS Paint lost foreground mid-action (`The requested application is not in front.` / `The Paint window changed during focus.`). Nikki honestly refused to send blind input.
4. **Windows 11 Notepad session-restore & typing verification** — `open_app("Notepad")` restored the user's prior tabs rather than focusing a clean blank editor; `nikki-desktop/src/input.rs` dispatches `KEYEVENTF_UNICODE` down/up with zero inter-key delay and no UIA edit-surface focus check, so `verified=False` was returned honestly.
   - **Smallest proposed correction (not applied yet)**: for `send_keys` in native mode on WinUI/XAML apps like Windows 11 Notepad, focus/verify an editable text control (or pace events slightly + read back UIA/OCR delta before reporting success) and avoid disturbing restored tabs by using a new blank tab (`Ctrl+N`) when asked to write a new note.

### Re-verification after the 2 Paint fixes
- `.\.venv\Scripts\python.exe -m pytest tests/test_continuous_computer_use_and_live_bar.py tests/test_nuace.py -q`: **43 passed, 0 failed** (40s).
- `.\.venv\Scripts\python.exe -m ruff check nikki/agent/skills/paint.py`: **All checks passed!**

### Honest final recommendation

**HOLD — do NOT switch `NIKKI_COMPUTER_BACKEND` default from `python` to `native` yet.**
- Session tracking, cross-app HWND reuse, `nikki-ctl.exe` IPC, Paint/Notepad launch & focus, Screen Live Bar controls, 58/58 UI Help routing, and 180/180 automated tests all pass.
- However, real end-to-end MS Paint drawing/save/re-edit and reliable Notepad typing on the unlocked Windows 11 desktop were **not** completed cleanly due to (a) foreground focus competition on Paint, and (b) Notepad XAML tab focus/typing not visually confirming the sent text.
- P6-R5 remains paused, default backend remains `python`, P6-R6 not started, no BUADive dependencies added, no Git operations performed.

**STOP**: Awaiting explicit approval before applying the Notepad typing/focus correction, re-running live desktop Paint on a distraction-free screen, switching backend defaults, resuming P6-R5, or starting another phase.
