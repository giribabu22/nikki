# Rust Replacement Specification — Clean-Room `nikki-ctl` Architecture

> **Status:** Phase 1 Audit & Clean-Room Design Deliverable  
> **Scope:** `native/nikki-ctl/` dependencies on `external/BUADive/crates/{buadive-core,buadive-cursor,buadive-uia}` and diff audit of `native/crates/`  
> **Ownership rule:** Clean-room behavioral specification only. No BUADive source code may be copied into Nikki-owned crates. Existing Nikki Python AI, memory, voice, and gateway architecture remain unchanged.

---

## 1. Complete Audit of BUADive Imports & Usages in `native/nikki-ctl/`

### 1.1 `Cargo.toml` Dependencies

File: [Cargo.toml](file:///c:/Users/durga/Desktop/my-world/nikki/native/nikki-ctl/Cargo.toml#L19-L21)

| Line | Dependency | Path | Direct Source Usage |
|---:|---|---|---|
| 19 | `buadive-core` | `../../external/BUADive/crates/buadive-core` | **0 direct imports/references** in `native/nikki-ctl/src/*.rs` (transitive dep of `buadive-cursor` & `buadive-uia` only) |
| 20 | `buadive-cursor` | `../../external/BUADive/crates/buadive-cursor` | **14** directly named symbols + 2 indirectly accessed types (`InstalledApp`, `FrameDelta`) |
| 21 | `buadive-uia` | `../../external/BUADive/crates/buadive-uia` | **12** directly named symbols + 1 indirectly accessed type (`UiLayer`) + 15 `UiaEngine` methods |

> **Exact Direct Symbol Count:** **26 directly named BUADive symbols** (`0` `buadive-core` + `12` `buadive-uia` + `14` `buadive-cursor`), plus **3 indirectly accessed types** (`UiLayer`, `InstalledApp`, `FrameDelta`).  
> Note: `native/nikki-ctl/src/native_actions.rs:774` also contains the string literal `"buadive"` inside `BLOCKED_LAUNCH_STEMS` — keep that blocklist entry even after BUADive removal.

### 1.2 Every Exact Import & Call Site (`native/nikki-ctl/src/`)

#### A. `buadive_core` (0 symbols)
None. Remove `buadive-core` immediately when cutting over.

#### B. `buadive_uia` (12 directly named symbols, 1 indirect type, 15 `UiaEngine` methods)

| File | Line(s) | Symbol | Kind | Exact Behavior Needed by `nikki-ctl` |
|---|---:|---|---|---|
| `main.rs` | 20, 94, 1087 | `UiaEngine` | struct | Thread-safe handle to dedicated Windows UIA worker thread (`COINIT_MULTITHREADED`) with async request/reply channels and per-op timeouts. |
| `main.rs` | 20, 200–217, 424–440, 626, 1345–1356 | `TargetVerification` | enum | Variants: `Matched { center: (i32, i32) }`, `StaleTarget { reason: String }`, `ProtectedField { name: String }`, `NotCached`. Must implement `Debug, Clone, PartialEq, Eq`. |
| `main.rs`, `protocol.rs` | `main.rs:20, 161, 185, 1317`; `protocol.rs:27, 441, 458, 507` | `WindowInfo` | struct | Fields: `hwnd: isize`, `title: String`, `process_name: String`, `class_name: String`, `rect: Rect`, `is_minimized: bool`, `is_maximized: bool`, `is_foreground: bool`. Needs `Default`. |
| `main.rs` | 444, 1286, 1302 | `UiaActionResult` | struct | Fields: `used_pattern: bool`, `message: String`, `center: Option<(i32, i32)>`. Used to fail closed with `pattern_unavailable` when `used_pattern == false`. |
| `main.rs`, `tabs.rs` | `main.rs:810`; `tabs.rs:727` | `engine::window_info_from_hwnd` | fn | Non-blocking HWND → `WindowInfo` lookup (title via timeout-guarded `WM_GETTEXT`, class name, rect, iconic/zoomed, image basename from PID). |
| `protocol.rs`, `tabs.rs` | `protocol.rs:27, 522`; `tabs.rs:18, 105, 297, 315, 326, 405, 429, 710, 745` | `BrowserTab` | struct | Fields: `title: String`, `is_selected: bool`, `hwnd: isize`, `process_name: String`. Needs `Debug, Clone, Default, PartialEq, Eq`. |
| `protocol.rs` | 27, 615, 624 | `Rect` | struct | Fields: `left: i32`, `top: i32`, `right: i32`, `bottom: i32`. Needs `Default, Copy, Clone, PartialEq, Eq` + `width/height/is_empty/center`. |
| `protocol.rs` | 27, 531 | `UiNode` | struct | Fields read: `id`, `role`, `name`, `automation_id`, `value: Option<String>`, `state: Option<String>`, `rect: Rect`, `actions: Vec<UiAction>`, `has_focus`, `is_enabled`, `layer: Option<UiLayer>`, `is_protected`. Needs `Default`. |
| `protocol.rs` | 27, 562 | `UiSnapshot` | struct | Fields read: `window: WindowInfo`, `open_windows: Vec<WindowInfo>`, `nodes: Vec<UiNode>`, `captured_ms: u64`, `is_sparse: bool`. |
| `protocol.rs` | 1388 *(test import)*, 552 *(method call)* | `UiAction` | enum | `short_tag(&self) -> &'static str` mapping `Invoke→"inv"`, `Value→"val"`, `Toggle→"tog"`, `Select→"sel"`, `Expand→"exp"`, `Scroll→"scr"`. |
| `protocol.rs` | 558 *(indirect)* | `UiLayer` | enum | `tag(&self) -> &'static str` mapping `Menu→"menu"`, `Popover→"popover"`, `Sheet→"sheet"`, `Dialog→"dialog"`. |
| `tabs.rs` | 18, 265 | `score_browser_tab_match` | fn | `(tab_title: &str, queries: &[String]) -> usize`. Scores exact (`100`), prefix/suffix (`88`), substring (`74`), all-words (`60`), else `0`; ignores queries `< 2` chars. |
| `tabs.rs` | 476, 671 *(`#[cfg(windows)]`)* | `chromium::wake_chromium_accessibility` | fn | `(hwnd: HWND, class_name: &str, process_name: &str)`. Wakes Chromium/Electron/WebView2 renderer accessibility tree via bounded `WM_GETOBJECT` pings. |

**`UiaEngine` methods called in `main.rs` (15 methods):**

| Method | Call Site(s) | Behavior Required |
|---|---|---|
| `start() -> Result<Self>` | `main.rs:1087` | Spawn dedicated COM worker thread (`COINIT_MULTITHREADED`), create `CUIAutomation` + `IUIAutomationCacheRequest`, wait for init status. |
| `foreground_window_info(&self)` | `main.rs:165` | Return `WindowInfo` for `GetForegroundWindow()`. |
| `list_windows(&self)` | `main.rs:173, 489` | Enumerate visible top-level windows as `Vec<WindowInfo>`. |
| `snapshot_foreground(&self, max_nodes)` | `main.rs:510` | Capture UIA tree of foreground window, populate element ID cache, set `is_sparse`. |
| `snapshot_window(&self, hwnd, max_nodes)` | `main.rs:512, 901` | Capture UIA tree of specific HWND, populate element ID cache, set `is_sparse`. |
| `query_controls(&self, hwnd, roles, name_hint, limit)` | `main.rs:536–537` | Targeted descendant search filtered by short role tags & optional case-insensitive substring hint; caches returned elements. |
| `query_focused(&self)` | `main.rs:550, 931` | Query `GetFocusedElement()` as `Option<UiNode>`, caching it if present. |
| `verify_target(&self, id, exp_role, exp_name, exp_rect)` | `main.rs:421–422, 618–624` | Re-read live COM properties for cached element ID and check liveness, offscreen, enabled, password/secret, role, label, center drift (≤64px). |
| `invoke(&self, id)` | `main.rs:643` | Bounded modal-safe `InvokePattern` (450ms), with fallback to `SelectionItem`/`Toggle`/`LegacyIAccessible.DoDefaultAction`. |
| `set_value(&self, id, value)` | `main.rs:665` | Set string via `ValuePattern`. *(See §2.6 fix: check pattern BEFORE calling `SetFocus()`!)* |
| `toggle(&self, id)` | `main.rs:686` | `TogglePattern::Toggle()`. Return `used_pattern: false` if unavailable. |
| `select(&self, id)` | `main.rs:707` | `SelectionItemPattern::Select()`. Return `used_pattern: false` if unavailable. |
| `expand(&self, id, expand)` | `main.rs:729` | `ExpandCollapsePattern::Expand()` or `Collapse()`. Return `used_pattern: false` if unavailable. |
| `focus(&self, id)` | `main.rs:755` | `IUIAutomationElement::SetFocus()`. |
| `scroll(&self, id, direction)` | `main.rs:777` | `ScrollPattern::Scroll()` with `LargeDecrement`/`LargeIncrement` for `up`/`down`/`left`/`right`. |

#### C. `buadive_cursor` (14 directly named symbols, 2 indirect types)

| File | Line(s) | Symbol | Kind | Exact Behavior Needed by `nikki-ctl` |
|---|---:|---|---|---|
| `main.rs`, `native_actions.rs` | `main.rs:19, 150, 1217`; `native_actions.rs:1078` | `emergency_release_all_inputs` | fn | `() -> (usize, usize)`. Drains tracked held keys & mouse buttons, sends release events in reverse order, returns counts released. |
| `main.rs` | 19, 1153 | `held_inputs_count` | fn | `() -> (usize, usize)`. Returns `(held_keys, held_buttons)` for `ping` telemetry. |
| `native_actions.rs` | 3, 1083 | `focus_window_by_hwnd` | fn | `(hwnd: isize) -> Result<()>`. Restores if iconic, attaches thread input, brings to top, sets foreground (with topmost pulse fallback). |
| `native_actions.rs` | 3, 1103 | `type_unicode_text` | fn | `(text: &str) -> Result<()>`. Injects `\n` as `VK_RETURN`, `\t` as `VK_TAB`, all other chars as UTF-16 `KEYEVENTF_UNICODE` down/up pairs. |
| `native_actions.rs` | 3, 1116 | `manage_window_hwnd` | fn | `(hwnd: isize, action: WindowAction) -> Result<()>`. `Minimize`, `Maximize`, `Restore`, `Close` (`WM_CLOSE`). |
| `native_actions.rs` | 3, 1117–1120 | `WindowAction` | enum | Variants used: `Minimize`, `Maximize`, `Restore`, `Close` (plus `Focus` internally). |
| `native_actions.rs` | 3, 1127, 1144 | `clipboard_read` | fn | `(max_chars: usize) -> Result<ClipboardContent>`. Reads clipboard text capped to `max_chars` (never leaks image/file contents). |
| `native_actions.rs` | 1131, 1147 | `ClipboardContent` | enum | Variant matched: `Text(String)`; non-text treated as empty/length 0. |
| `native_actions.rs` | 3, 1137 | `clipboard_write_text` | fn | `(text: &str) -> Result<()>`. Writes UTF-8/UTF-16 text to clipboard. |
| `native_actions.rs` | 1162–1175 | `AppCatalog` | struct | Methods used: `default()`, `refresh_fast()`, `search(Some(app), 100)`, `launch_app(&found.name, None)`. |
| `native_actions.rs` | 1165, 1170, 1175 *(indirect)* | `InstalledApp` | struct | Fields read: `name: String`, `launch_target: String`. |
| `main.rs`, `protocol.rs`, `window_capture.rs` | `main.rs:840`; `protocol.rs:26, 603`; `window_capture.rs:5, 125, 144, 148, 179, 209, 225, 241` | `CvTransitionReport` | struct | Fields: `changed`, `settled`, `onset_ms`, `total_ms`, `changed_tiles`, `dirty_mask`, `global_mad`, `window_switched`, `frames_sampled`. |
| `window_capture.rs` | 5, 106, 109, 117, 128, 194–195, 264, 265, 355 | `LumaFrame` | struct | `from_luma(hwnd, bounds, luma) -> Self`, `diff(&self, other) -> FrameDelta`, field `hwnd: isize`. |
| `window_capture.rs` | 194–222 *(indirect)* | `FrameDelta` | struct | Fields/methods: `changed_tiles`, `dirty_mask`, `global_mad`, `is_visual_change()`, `is_settled()`. |
| `window_capture.rs` | 4, 88–98, 265, 350–407 | `cv_watch::CV_W` | const | `usize = 96`. |
| `window_capture.rs` | 4, 88–98, 265, 350–407 | `cv_watch::CV_H` | const | `usize = 54`. |

### 1.3 Assets Already Owned Cleanly by `native/nikki-ctl` (No BUADive Rewrite Needed)

- `main.rs` (1,435 lines): bounded line reader (64 KiB cap), fast-path dispatch (`ping`, `stop_release_inputs`, `shutdown`), cancel generation counter + weak cancel flags, `operation_lock` serialization, `last_observed_window` binding, fail-closed `window_has_password_or_secret_control` pre/post screenshot scan, `guard_verify_verdict` secret-morph guard, `format_verified_pattern_result`.
- `protocol.rs` (2,237 lines): strict JSON-lines v1 parser/validator, unknown-key rejection, `is_blocked_window`, `is_private_window`, `is_browser_process_exact`, `is_sensitive_tab_title`, `is_secret_token`, zero-raw-value redaction (`sanitize_*`).
- `tabs.rs` (983 lines): bounded (`MAX_TAB_DEPTH = 18`, `MAX_TAB_VISITED = 320`, `MAX_TABS = 48`, `MAX_CHILDREN_PER_NODE = 96`), cycle-safe (`RuntimeId`), deduplicating chrome-tree walker + sensitive-tab filter + activation guard. Only needs `BrowserTab`, `score_browser_tab_match`, `wake_chromium_accessibility`, and `window_info_from_hwnd` replaced.
- `native_actions.rs` (1,464 lines): strict `NativeRequest` schema (`deny_unknown_fields`), `validate_strict_point_target` (shell/credential/PID/focus), `dispatch_mouse_*`, `PressedKeyGuard` RAII hotkey dispatcher, pure-Rust MS-SHLLINK `.lnk` target parser, `BLOCKED_LAUNCH_STEMS`/`APPROVED_DEV_ADMIN_EXACT` policy, `snap_window_hwnd`, `screen_info`.
- `window_capture.rs` (409 lines): `PrintWindow`-only capture (never falls back to desktop `BitBlt`), 16M pixel cap, JPEG thumbnail ≤48 KiB base64, `bgra_to_cv_luma`, `wait_for_transition_guarded`.

---

## 2. Behavioral Contracts & Win32 Safety Requirements

Derived purely from behavioral inspection of `external/BUADive/crates/{buadive-uia,buadive-cursor}` (no code copied).

### 2.1 COM Threading & Lifetime
- Dedicated OS worker thread for UIA calls `CoInitializeEx(None, COINIT_MULTITHREADED)`.
- `ComGuard` implementing `Drop -> CoUninitialize()` must be declared **last** in the worker struct so every COM interface (`IUIAutomation`, `IUIAutomationCacheRequest`, `IUIAutomationElement` cache entries) drops **before** `CoUninitialize()`.
- On ad-hoc threads (such as `main.rs::window_has_password_or_secret_control`), accept `RPC_E_CHANGED_MODE` (`0x80010106` / `-2147417850i32`) without calling `CoUninitialize()`, while still calling `CoUninitialize()` for `S_OK` / `S_FALSE`.
- Every `UiaEngine` async method uses `tokio::time::timeout` (2,500 ms default) over a `tokio::sync::oneshot` reply so callers never block indefinitely.

### 2.2 Non-Blocking Window Metadata
- `window_info_from_hwnd` MUST use `SendMessageTimeoutW(hwnd, WM_GETTEXT, ..., SMTO_ABORTIFHUNG, 30, ...)` — never synchronous `GetWindowTextW` — so hung target windows cannot stall enumeration or guards.
- Query process basename via `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid)` + `QueryFullProcessImageNameW(..., PROCESS_NAME_WIN32, ...)` + `CloseHandle`. Return empty string on failure (which `nikki-ctl::is_blocked_window` fails closed as `unverified_window`).

### 2.3 Chromium / Electron / WebView2 Accessibility Wake
- Trigger once per HWND (bounded `HashSet<isize>` cleared if `> 64`).
- Match Chromium-like class (`Chrome_WidgetWin`) or process stem (`chrome`, `msedge`, `brave`, `electron`, `code`, `discord`, `slack`, `spotify`, `notion`, `obsidian`).
- Send `SendMessageTimeoutW(..., WM_GETOBJECT, 0, 1, SMTO_ABORTIFHUNG, 40, ...)` and `OBJID_CLIENT` on the top window and matching child hosts (`Chrome_RenderWidgetHostHWND`, `Intermediate D3D Window`, `WebView`).

### 2.4 UIA Cache Request & Verification
- Cache 19 properties per element (`TreeScope_Element`): `Name`, `ControlType`, `AutomationId`, `BoundingRectangle`, `IsEnabled`, `IsOffscreen`, `IsPassword`, `HelpText`, `HasKeyboardFocus`, `ValueValue`, `ToggleToggleState`, `SelectionItemIsSelected`, `ExpandCollapseExpandCollapseState`, and `Is*PatternAvailable` for Invoke, Value, Toggle, SelectionItem, ExpandCollapse, Scroll.
- `verify_target` re-reads **live** (uncached) COM properties for the cached element ID: returns `NotCached` if absent, `ProtectedField` if password/secret, `StaleTarget` if offscreen, empty rect, disabled, role changed, name changed (flagging destructive labels: delete/remove/erase/format/send/pay/buy/submit), or center drifted `> 64px`.

### 2.5 Modal-Safe Invoke
- `IUIAutomationInvokePattern::Invoke()` can block indefinitely when a button opens a synchronous modal dialog. Dispatch the `Invoke()` call on a bounded worker with `450 ms` `recv_timeout`; on timeout, return `used_pattern: true` with a dialog/async note.
- Fallback chain inside `invoke` only: `InvokePattern` → `SelectionItemPattern::Select` → `TogglePattern::Toggle` → `LegacyIAccessiblePattern::DoDefaultAction`.

### 2.6 Behavioral & Security Fixes Required in Clean-Room Implementation
These real defects were found during the audit and MUST be fixed in Nikki's clean-room crates:

1. **No side-effecting `SetFocus()` on failed `set_value`:** `external/BUADive/crates/buadive-uia/src/engine/windows.rs:789-791` calls `elem.SetFocus()` *before* checking if `ValuePattern` exists. Clean-room `nikki-uia` must acquire `IUIAutomationValuePattern` **first** and return `used_pattern: false` cleanly without changing focus when unavailable.
2. **Unified secret-token redaction in `verify_target`:** BUADive only checks `IsPassword` or `(role == "edit" && name contains "password")` (`engine/windows.rs:607`). Clean-room `nikki-uia` should accept a predicate or share the full secret-token detector (password/passwd/pwd/cvv/cvc/otp/token/secret/security code/ssn/aadhaar/iban/credit card + whole-word `pin`) and check `AutomationId` as well as `Name`.
3. **Unified `InputTracker` across all `SendInput` paths:** Currently `native_actions.rs` uses its own `PressedKeyGuard` / `MouseButtonGuard` and raw `SendInput` calls without registering into `buadive-cursor`'s global `HELD_KEYS` / `HELD_BUTTONS`. Consequently `held_inputs_count()` reports `(0, 0)` during `native_actions` mouse/hotkey calls and `emergency_release_all_inputs()` cannot release them if another thread trips Stop! Clean-room `nikki-desktop` must register **every** key-down / mouse-down in a single `InputTracker` so `held_inputs_count()` and `emergency_release_all_inputs()` cover 100% of synthetic input.
4. **No unrestricted `ShellExecute` / URL / incognito fallback in `AppCatalog`:** BUADive's `AppCatalog::launch_app` falls back to `shell_execute` on arbitrary paths, URIs (`://`, `ms-`, `shell:`), and PATH commands, and exposes `open_url` / `open_url_incognito`. Clean-room `nikki-desktop` must restrict launching to catalog-resolved entries validated by caller policy (no arbitrary URI/shell/incognito API).
5. **Direct Win32 clipboard APIs with strict owner + sequence atomicity:** Replace `arboard` with direct Win32 `OpenClipboard` / `GetClipboardData(CF_UNICODETEXT)` / `EmptyClipboard` / `SetClipboardData` / `CloseClipboard` (RAII close guard) + `GetClipboardOwner` + `GetClipboardSequenceNumber`. Drops the `arboard` dependency and ensures strict text-only reads capped at `max_chars` without touching image/file formats.
6. **Least-privilege foreground focus:** Review BUADive's `AllowSetForegroundWindow(ASFW_ANY)` inside `manage_window_hwnd(Focus)` — prefer scoping or omitting `ASFW_ANY` unless live Windows tests require it for UWP `ApplicationFrameHost`.

### 2.7 CV Frame & Transition Contract
- Fixed grid: `CV_W = 96`, `CV_H = 54`, `TILE_COLS = 8`, `TILE_ROWS = 6` (`48` tiles of `12×9` px).
- Rec.601 integer luma: `(77*R + 150*G + 29*B) >> 8`.
- Fast edge gradient map: border pixels `0`, interior `(|luma[x+1,y] - luma[x-1,y]| + |luma[x,y+1] - luma[x,y-1]|) >> 1`.
- Tile dirty iff `tile_luma_mad >= 7.0 || tile_edge_mad >= 9.0` (bit `row * 8 + col` in `dirty_mask: u64`).
- `is_visual_change()` iff `window_switched || changed_tiles >= 2 || global_mad >= 3.2 || edge_mad >= 4.0 || max_tile_mad >= 14.0`.
- `is_settled()` iff `!window_switched && changed_tiles == 0 && global_mad < 1.8 && edge_mad < 2.2`.

---

## 3. Diff Summary: `native/crates/` vs `external/BUADive/crates/`

| Metric | Count | Details |
|---|---:|---|
| Files in `native/crates/` | **151** | 6 crates: `buadive-agent`, `buadive-core`, `buadive-cursor`, `buadive-providers`, `buadive-uia`, `buadive-voice` |
| Files in `external/BUADive/crates/` | **142** | 7 crates: the 6 above + `buadive-app` |
| Only in `native/crates/` | **34** | Newer upstream BUADive snapshot files (Linux AT-SPI/Wayland backends, Python helpers, JEV/freebuff/local_reflex, agent guard modules) |
| Only in `external/BUADive/crates/` | **25** | All inside `buadive-app/` (desktop companion UI, MCP server, notch, packaging, updates) |
| Present in both, SHA-256 differs | **54** | `buadive-agent`: 13, `buadive-core`: 6, `buadive-cursor`: 12, `buadive-providers`: 15, `buadive-uia`: 3, `buadive-voice`: 5 |
| `native/crates/Cargo.toml` exists? | **No** | Every copied `Cargo.toml` uses `version.workspace = true` / `edition.workspace = true` / `*.workspace = true` — **cannot compile standalone** |
| `native/crates/LICENSE` exists? | **No** | Missing license/provenance notice (covered in detail by `LICENSE_AND_DEPENDENCY_AUDIT.md`) |

### 3.1 Notable Differences in Core / Cursor / UIA
- **`buadive-uia` (3 content-diff + 4 extra files):** Modified `src/engine.rs`, `src/lib.rs` (adds `#[cfg(target_os = "linux")]` exports), `src/watcher.rs`. Extra: `src/engine/atspi.py`, `src/engine/linux.rs`, `src/engine/navigation.py`, `src/watcher/linux.rs`.
- **`buadive-cursor` (12 content-diff + 10 extra files):** Modified `Cargo.toml` (adds Linux `wayland-client`, `wayland-protocols-wlr`, `wayland-protocols-misc`, `rustix`), `src/{apps,caption,clipboard,input,lens,lib,overlay,panel,screenshot,som,typography}.rs`. Extra: `src/{apps,clipboard,input,lens,panel,screenshot}/linux.rs`, `src/input/wayland.rs`, `src/input/touch.py`, `src/panel/panel.py`, `src/screenshot/desktop.py`.
- **`buadive-core` (6 content-diff + 2 extra files):** Modified `src/{config,lib,memory,paths,steer,trace}.rs`. Extra: `src/linux.rs`, `src/worker.py`.

### 3.2 Extra Files Only in `native/crates/` (34 total)
- `buadive-agent` (10): `jev_navigation.rs`, `linux_blocks.rs`, `linux_board.rs`, `linux_gameplay.rs`, `observer.rs`, `reflex_guard.rs`, `repeat_game.rs`, `sandbox/linux.rs`, `sandbox/sandbox.py`, `thought_spec.rs`
- `buadive-core` (2): `linux.rs`, `worker.py`
- `buadive-cursor` (10): `apps/linux.rs`, `clipboard/linux.rs`, `input/linux.rs`, `input/touch.py`, `input/wayland.rs`, `lens/linux.rs`, `panel/linux.rs`, `panel/panel.py`, `screenshot/desktop.py`, `screenshot/linux.rs`
- `buadive-providers` (7): `freebuff.cjs`, `freebuff.rs`, `jev.rs`, `jev/key.rs`, `local_reflex.rs`, `onejev.rs`, `tests/freebuff.test.cjs`
- `buadive-uia` (4): `engine/atspi.py`, `engine/linux.rs`, `engine/navigation.py`, `watcher/linux.rs`
- `buadive-voice` (1): `audience.rs`

### 3.3 Why `buadive-agent`, `buadive-providers`, `buadive-voice`, `buadive-core`, and `buadive-app` Are Excluded
- **`buadive-core`:** Zero direct imports in `nikki-ctl`. Contains BUADive-specific config, memory store, multi-language matchers (Russian/Arabic/Indonesian), steering hub, tracing, and network diagnostics — Nikki already owns all of these in Python.
- **`buadive-agent`:** BUADive's autonomous planner/executor/harness, chess/game bots (`cozy-chess`), and sandbox. Conflicts with Nikki's Python gateway, `WindowGuard`, `ApprovalBroker`, and task runner.
- **`buadive-providers`:** Rust LLM HTTP/streaming clients (`reqwest`, `rustls-tls`, ACP/BYOK/JEV/freebuff). Nikki owns provider selection and AI orchestration in Python.
- **`buadive-voice`:** Rust audio/ONNX stack (`cpal`, `ort`, `libloading`). Nikki already owns its Python voice pipeline.
- **`buadive-app`:** BUADive desktop UI shell (`rune` git deps, notch, companion UI, updater). Not needed for Nikki's headless supervised sidecar.

> **Recommendation:** Delete all 6 copied `native/crates/buadive-*` directories during Phase 7 (after extracting zero code, only referencing behavioral contracts). Do **not** build a workspace around them.

---

## 4. Clean-Room Nikki-Owned Rust Architecture

### 4.1 Recommended Crate Layout (`native/Cargo.toml` workspace)

Prefer **3 small, cohesive, MIT-licensed Nikki-owned crates** alongside `native/nikki-ctl` (better than cramming ~2,000 lines of COM/Win32/CV into `nikki-ctl/src/`):

```text
native/
├── Cargo.toml                  # Workspace: nikki-uia, nikki-desktop, nikki-vision, nikki-ctl
├── crates/
│   ├── nikki-uia/              # Windows UIA worker, types, window enumeration, Chromium wake, tab scoring
│   │   ├── Cargo.toml
│   │   └── src/{lib.rs, types.rs, windows.rs, chromium.rs, tabs.rs, stub.rs}
│   ├── nikki-desktop/          # Unified InputTracker, Win32 input/window/clipboard/safe AppCatalog
│   │   ├── Cargo.toml
│   │   └── src/{lib.rs, input_tracker.rs, input.rs, clipboard.rs, apps.rs, stub.rs}
│   └── nikki-vision/           # Pure-Rust 96x54 luma+edge CV frame, tile diff, dirty bbox, CropFrameMeta
│       ├── Cargo.toml
│       └── src/{lib.rs, luma.rs, crop.rs}
└── nikki-ctl/                  # Supervised JSON-lines IPC v1 sidecar (zero buadive-* deps)
    ├── Cargo.toml
    └── src/{main.rs, protocol.rs, tabs.rs, native_actions.rs, window_capture.rs}
```

**Why separate crates instead of modules in `nikki-ctl`:**
- `nikki-vision` has **zero** `windows` or `tokio` dependencies — pure Rust, trivially testable on Linux/macOS/Windows CI.
- `nikki-uia` and `nikki-desktop` isolate `unsafe` Win32/COM behind narrow safe traits, keeping `nikki-ctl` policy/redaction logic clean and auditable.
- Incremental compilation stays fast and future Nikki binaries can reuse any layer without pulling IPC code.

### 4.2 Exact Public Rust APIs

#### Crate 1: `nikki-uia` (`native/crates/nikki-uia`)

```rust
// types.rs
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Rect { pub left: i32, pub top: i32, pub right: i32, pub bottom: i32 }
impl Rect {
    pub fn width(&self) -> i32;
    pub fn height(&self) -> i32;
    pub fn is_empty(&self) -> bool;
    pub fn center(&self) -> (i32, i32);
    pub fn area(&self) -> i64;
    pub fn contains_point(&self, x: i32, y: i32) -> bool;
    pub fn intersects(&self, other: &Rect) -> bool;
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct WindowInfo {
    pub hwnd: isize,
    pub title: String,
    pub process_name: String,
    pub class_name: String,
    pub rect: Rect,
    pub is_minimized: bool,
    pub is_maximized: bool,
    pub is_foreground: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UiAction { Invoke, Value, Toggle, Select, Expand, Scroll }
impl UiAction { pub fn short_tag(&self) -> &'static str; }

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UiLayer { Menu, Popover, Sheet, Dialog }
impl UiLayer { pub fn tag(&self) -> &'static str; }

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct UiNode {
    pub id: String,
    pub role: String,
    pub name: String,
    pub automation_id: String,
    pub value: Option<String>,
    pub state: Option<String>,
    pub rect: Rect,
    pub actions: Vec<UiAction>,
    pub has_focus: bool,
    pub is_enabled: bool,
    pub layer: Option<UiLayer>,
    pub is_protected: bool,
    #[serde(skip)]
    pub runtime_id: Vec<i32>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct BrowserTab {
    pub title: String,
    pub is_selected: bool,
    pub hwnd: isize,
    pub process_name: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct UiSnapshot {
    pub window: WindowInfo,
    pub open_windows: Vec<WindowInfo>,
    pub nodes: Vec<UiNode>,
    pub captured_ms: u64,
    pub is_sparse: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TargetVerification {
    Matched { center: (i32, i32) },
    StaleTarget { reason: String },
    ProtectedField { name: String }, // nikki-ctl still strips `name` before IPC emission
    NotCached,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UiaActionResult {
    pub used_pattern: bool,
    pub message: String,
    pub center: Option<(i32, i32)>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ScrollDirection { Up, Down, Left, Right }

#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum UiaError {
    #[error("not_supported:UI Automation requires Windows")]
    NotSupported,
    #[error("timeout:UIA operation timed out after {0}ms")]
    Timeout(u64),
    #[error("uia_error:UIA worker disconnected")]
    Disconnected,
    #[error("stale_target:{0}")]
    StaleTarget(String),
    #[error("protected_field:Refused to access protected credential field")]
    ProtectedField,
    #[error("pattern_unavailable:{0}")]
    PatternUnavailable(String),
    #[error("uia_error:{0}")]
    Com(String),
}
// Map to IPC v1 codes:
// NotSupported -> "not_supported", Timeout -> "timeout", StaleTarget -> "stale_target",
// ProtectedField -> "protected_field", PatternUnavailable -> "pattern_unavailable",
// Com/Disconnected -> "uia_error".

// Mockable verification helper (pure Rust)
pub fn verify_live_target(
    expected_role: &str,
    expected_name: &str,
    expected_rect: Rect,
    live_role: &str,
    live_name: &str,
    live_automation_id: &str,
    live_rect: Rect,
    live_enabled: bool,
    live_offscreen: bool,
    is_protected: bool,
    is_secret_fn: impl Fn(&str) -> bool,
) -> TargetVerification;

// tabs.rs (pure Rust)
pub fn score_browser_tab_match(tab_title: &str, queries: &[String]) -> usize;

// chromium.rs (#[cfg(windows)])
pub fn wake_chromium_accessibility(hwnd: isize, class_name: &str, process_name: &str);

// windows.rs (#[cfg(windows)], stub on non-Windows)
pub fn window_info_from_hwnd(hwnd: isize, is_foreground: bool) -> WindowInfo;
pub fn enumerate_visible_windows() -> Vec<WindowInfo>;

// Public engine API (backed by dedicated COINIT_MULTITHREADED worker thread)
#[derive(Clone)]
pub struct UiaEngine { /* mpsc::Sender<UiaCommand> */ }
impl UiaEngine {
    pub fn start() -> Result<Self, UiaError>;
    pub async fn foreground_window_info(&self) -> Result<WindowInfo, UiaError>;
    pub async fn list_windows(&self) -> Result<Vec<WindowInfo>, UiaError>;
    pub async fn snapshot_foreground(&self, max_nodes: usize) -> Result<UiSnapshot, UiaError>;
    pub async fn snapshot_window(&self, hwnd: isize, max_nodes: usize) -> Result<UiSnapshot, UiaError>;
    pub async fn query_controls(&self, hwnd: isize, roles: Vec<String>, name_hint: Option<String>, limit: usize) -> Result<Vec<UiNode>, UiaError>;
    pub async fn query_focused(&self) -> Result<Option<UiNode>, UiaError>;
    pub async fn verify_target(&self, element_id: &str, expected_role: &str, expected_name: &str, expected_rect: Rect) -> Result<TargetVerification, UiaError>;
    pub async fn invoke(&self, element_id: &str) -> Result<UiaActionResult, UiaError>;
    pub async fn set_value(&self, element_id: &str, value: &str) -> Result<UiaActionResult, UiaError>; // pattern checked BEFORE SetFocus!
    pub async fn toggle(&self, element_id: &str) -> Result<UiaActionResult, UiaError>;
    pub async fn select(&self, element_id: &str) -> Result<UiaActionResult, UiaError>;
    pub async fn expand(&self, element_id: &str, expand: bool) -> Result<UiaActionResult, UiaError>;
    pub async fn focus(&self, element_id: &str) -> Result<UiaActionResult, UiaError>;
    pub async fn scroll(&self, element_id: &str, direction: ScrollDirection) -> Result<UiaActionResult, UiaError>;
}
```

#### Crate 2: `nikki-desktop` (`native/crates/nikki-desktop`)

```rust
#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum DesktopError {
    #[error("not_supported:{0}")]
    NotSupported(&'static str),
    #[error("invalid_args:{0}")]
    InvalidArgs(String),
    #[error("blocked_window:{0}")]
    Blocked(String),
    #[error("target_not_found:{0}")]
    NotFound(String),
    #[error("uia_error:{0}")]
    Win32(String),
}

// input_tracker.rs (pure Rust, thread-safe Mutex<TrackedInputs>)
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MouseButton { Left, Middle, Right }

pub fn register_key_down(vk: u16, extended: bool);
pub fn register_key_up(vk: u16);
pub fn register_button_down(btn: MouseButton);
pub fn register_button_up(btn: MouseButton);
pub fn held_inputs_count() -> (usize, usize);
pub fn emergency_release_all_inputs() -> (usize, usize);

// input.rs
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WindowAction { Focus, Minimize, Maximize, Restore, Close }

pub fn focus_window_by_hwnd(hwnd: isize) -> Result<(), DesktopError>;
pub fn manage_window_hwnd(hwnd: isize, action: WindowAction) -> Result<(), DesktopError>;
pub fn type_unicode_text(text: &str) -> Result<(), DesktopError>;
pub fn release_raw_inputs(keys: &[(u16, bool)], buttons: &[MouseButton]); // used by InputTracker

// clipboard.rs (direct Win32 CF_UNICODETEXT + RAII OpenClipboard/CloseClipboard guard)
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ClipboardContent {
    Text(String),
    NonText,
    Empty,
}
pub fn clipboard_read_text(max_chars: usize) -> Result<ClipboardContent, DesktopError>;
pub fn clipboard_write_text(text: &str) -> Result<(), DesktopError>;
pub fn clipboard_sequence_number() -> u32;
pub fn clipboard_owner_root_hwnd() -> Option<isize>;

// apps.rs (bounded catalog; NO arbitrary URI / shell: / incognito / PATH fallback!)
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InstalledApp {
    pub name: String,
    pub launch_target: String,
    pub source: AppSource, // Builtin | StartMenuShortcut
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AppSource { Builtin, StartMenuShortcut }

#[derive(Clone, Default)]
pub struct AppCatalog { /* Arc<RwLock<Vec<InstalledApp>>> */ }
impl AppCatalog {
    pub fn refresh_fast(&self);
    pub fn search(&self, query: Option<&str>, limit: usize) -> Vec<InstalledApp>;
    /// Launches ONLY an exact `InstalledApp` entry previously validated by caller policy.
    pub fn launch_validated(&self, entry: &InstalledApp) -> Result<(), DesktopError>;
}
```

#### Crate 3: `nikki-vision` (`native/crates/nikki-vision` — pure Rust, zero Win32 deps)

```rust
#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum VisionError {
    #[error("cv_error:Invalid BGRA dimensions or buffer length: {0}")]
    InvalidBuffer(String),
}

pub const CV_W: usize = 96;
pub const CV_H: usize = 54;
pub const TILE_COLS: usize = 8;
pub const TILE_ROWS: usize = 6;
pub const TOTAL_TILES: usize = TILE_COLS * TILE_ROWS; // 48

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LumaFrame {
    pub hwnd: isize,
    pub bounds: (i32, i32, i32, i32),
    pub region: Option<(i32, i32, i32, i32)>,
    pub luma: Vec<u8>,
    pub edges: Vec<u8>,
}
impl LumaFrame {
    pub fn from_bgra_scaled(hwnd: isize, bounds: (i32, i32, i32, i32), src_w: u32, src_h: u32, bgra: &[u8]) -> Result<Self, VisionError>;
    pub fn from_luma(hwnd: isize, bounds: (i32, i32, i32, i32), luma: Vec<u8>) -> Self;
    pub fn diff(&self, other: &LumaFrame) -> FrameDelta;
}

#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct FrameDelta {
    pub global_mad: f32,
    pub edge_mad: f32,
    pub changed_tiles: usize,
    pub dirty_mask: u64,
    pub max_tile_mad: f32,
    pub window_switched: bool,
}
impl FrameDelta {
    pub fn is_visual_change(&self) -> bool;
    pub fn is_widespread(&self) -> bool;
    pub fn tile_dirty(&self, col: usize, row: usize) -> bool;
    pub fn dirty_bbox_screen(&self, frame_bounds: (i32, i32, i32, i32), pad_px: i32, clip_region: Option<(i32, i32, i32, i32)>) -> Option<(i32, i32, i32, i32)>;
    pub fn is_settled(&self) -> bool;
}

#[derive(Debug, Clone, PartialEq)]
pub struct CvTransitionReport {
    pub changed: bool,
    pub settled: bool,
    pub onset_ms: Option<u64>,
    pub total_ms: u64,
    pub changed_tiles: usize,
    pub dirty_mask: u64,
    pub global_mad: f32,
    pub window_switched: bool,
    pub frames_sampled: usize,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CropFrameMeta {
    pub frame_id: u64,
    pub account_scope: String,
    pub orig_left: i32,
    pub orig_top: i32,
    pub orig_width: u32,
    pub orig_height: u32,
    pub img_width: u32,
    pub img_height: u32,
    pub dpi_scale_pct: u32,
    pub monotonic_ms: u64,
    pub image_hash: u64,
}
impl CropFrameMeta {
    pub fn image_to_screen(&self, ix: i32, iy: i32) -> (i32, i32);
    pub fn is_valid_for_account(&self, account_scope: &str) -> bool;
}
```

### 4.3 Minimal `windows = "0.58"` Feature Flags per Crate

| Crate | External Deps | `windows = "0.58"` Features |
|---|---|---|
| `nikki-vision` | `thiserror = "2.0"` | *(none — pure Rust; `PrintWindow`/`image`/`base64` stay in `nikki-ctl/src/window_capture.rs`)* |
| `nikki-uia` | `thiserror = "2.0"`, `serde`, `tokio`, `windows-core` | `Win32_Foundation`, `Win32_System_Com`, `Win32_System_Ole`, `Win32_System_Threading`, `Win32_System_Variant`, `Win32_UI_Accessibility`, `Win32_UI_WindowsAndMessaging` |
| `nikki-desktop` | `thiserror = "2.0"`, `windows` | `Win32_Foundation`, `Win32_System_DataExchange`, `Win32_System_Memory`, `Win32_System_Threading`, `Win32_UI_Input_KeyboardAndMouse`, `Win32_UI_Shell`, `Win32_UI_WindowsAndMessaging` |
| `nikki-ctl` | `anyhow = "1.0"`, `base64`, `image` (png/jpeg), `serde`, `serde_json`, `tokio`, `nikki-uia`, `nikki-desktop`, `nikki-vision` | Existing features unchanged (`Foundation`, `Graphics_Gdi`, `Storage_Xps`, `System_Com`, `System_DataExchange`, `System_Variant`, `UI_Accessibility`, `UI_WindowsAndMessaging`, plus `UI_Input_KeyboardAndMouse` if `native_actions.rs` calls `SendInput` directly — or route those through `nikki-desktop`) |

> **Error crate convention:** `thiserror = "2.0"` is intentionally kept for typed error enums (`UiaError`, `DesktopError`, `VisionError`) in the three library crates; `anyhow = "1.0"` is used at the `nikki-ctl` binary boundary.  
> **Eliminated heavy transitive deps:** `buadive-core`, `buadive-cursor`, `buadive-uia`, `arboard`, `clipboard-win`, `error-code`, `fontdue`, `tiny-skia`, `chrono`, `parking_lot`, `tracing`, `uuid`.

---

## 5. Concrete Migration Order & Test Contracts

Each phase compiles cleanly and preserves the existing IPC v1 contract with `nikki/agent/drivers/rust_ctl.py`.

| Phase | Deliverable | Exact Files Changed / Added | Test Contracts (Must Pass Before Next Phase) |
|---|---|---|---|
| **Phase 2: UIA Foundation** | Create `native/Cargo.toml` workspace + clean-room `nikki-uia` (types, `verify_live_target`, `window_info_from_hwnd`, `enumerate_visible_windows`, `UiaEngine` worker, modal-safe `invoke`, side-effect-free `set_value`). Rewire `main.rs` & `protocol.rs` off `buadive-uia` (temporarily keep `buadive-uia` only if `tabs.rs` waits for Phase 4). | Add `native/Cargo.toml`, `native/crates/nikki-uia/{Cargo.toml,src/{lib.rs,types.rs,windows.rs,stub.rs}}`; update `native/nikki-ctl/src/{main.rs,protocol.rs}`. | 1. Pure-Rust unit tests for `Rect`, `UiAction::short_tag`, `UiLayer::tag`, `verify_live_target` (offscreen, disabled, role morph, destructive label, secret token/automation_id, >64px drift).<br>2. Mock `set_value` test proving `ValuePattern` unavailable returns `used_pattern: false` without focusing.<br>3. Windows integration test: `UiaEngine::start()` + `list_windows()` + `observe` on Notepad.<br>4. Existing `protocol.rs` & `main.rs` unit tests green. |
| **Phase 3: Desktop Control** | Create clean-room `nikki-desktop` (unified `InputTracker`, `emergency_release_all_inputs`, `held_inputs_count`, `focus_window_by_hwnd`, `manage_window_hwnd`, `type_unicode_text`, Win32 RAII clipboard with owner/sequence APIs, restricted `AppCatalog`). Rewire `native_actions.rs` & `main.rs` off `buadive-cursor` input/clipboard/apps. | Add `native/crates/nikki-desktop/{Cargo.toml,src/{lib.rs,input_tracker.rs,input.rs,clipboard.rs,apps.rs,stub.rs}}`; update `native/nikki-ctl/src/{main.rs,native_actions.rs}`. | 1. `InputTracker` unit tests: nested press/release, extended key flags (`LWIN`/`RWIN`), panic/error unwind leaves `(0, 0)`, `emergency_release_all_inputs` drains LIFO.<br>2. Clipboard gate tests: owner mismatch, sequence mismatch, non-text content returns `NonText` safely, text truncated to `max_chars`.<br>3. `AppCatalog` test: rejects non-catalog/URI/`shell:`/`ms-` targets; `.lnk` target validation in `native_actions.rs` stays green.<br>4. `type_unicode_text` encoding test (ASCII, `\n`, `\t`, BMP + surrogate-pair emoji). |
| **Phase 4: Browser Tabs & Accessibility** | Move `wake_chromium_accessibility` and `score_browser_tab_match` into `nikki-uia`. Rewire `tabs.rs` completely off `buadive-uia`. | Add `native/crates/nikki-uia/src/{chromium.rs,tabs.rs}`; update `native/nikki-ctl/src/tabs.rs`. | 1. `score_browser_tab_match` tests (exact=100, prefix/suffix=88, substr=74, all-words=60, `<2` chars=0).<br>2. All existing `tabs.rs` tests green (Chrome/Edge depth 7, Opera depth 14, depth cap 18, visit cap 320, cycle skip, duplicate dedup, sensitive-tab filter, activation guard).<br>3. Live Windows smoke: `list_browser_tabs` on Edge/Chrome. |
| **Phase 5: Visual Perception / Luma / CV** | Create pure-Rust `nikki-vision` (`CV_W=96`, `CV_H=54`, `LumaFrame`, `FrameDelta`, `CvTransitionReport`, `CropFrameMeta`). Rewire `window_capture.rs`, `protocol.rs`, and `main.rs` off `buadive-cursor`. | Add `native/crates/nikki-vision/{Cargo.toml,src/{lib.rs,luma.rs,crop.rs}}`; update `native/nikki-ctl/src/{window_capture.rs,protocol.rs,main.rs}`. | 1. `bgra_to_cv_luma` + `from_bgra_scaled` bad-buffer rejection & Rec.601 accuracy tests.<br>2. Localized popup triggers `is_visual_change()` & `changed_tiles >= 2`; identical frame reports `is_settled()`.<br>3. `dirty_bbox_screen` clipping ignores out-of-region motion.<br>4. `CropFrameMeta::image_to_screen` (negative multi-monitor coords) & `is_valid_for_account`.<br>5. All existing `window_capture.rs` guard tests green. |
| **Phase 7: BUADive Removal & Final Gate** | Remove `buadive-core`, `buadive-cursor`, `buadive-uia` from `native/nikki-ctl/Cargo.toml`, regenerate `Cargo.lock`, delete `native/crates/buadive-*` and `external/BUADive/` (coordinate with `LICENSE_AND_DEPENDENCY_AUDIT.md` checklist for `packaging/nikki.spec` & `THIRD_PARTY_NOTICES.md`). | `native/nikki-ctl/Cargo.toml`, `native/nikki-ctl/Cargo.lock` (or `native/Cargo.lock`), remove `native/crates/buadive-*` & `external/BUADive/`. | 1. `cargo test --workspace` passes (zero warnings on security-critical paths).<br>2. `cargo tree -p nikki-ctl` contains **zero** `buadive-*` and **zero** `arboard`/`fontdue`/`tiny-skia`/`rune` crates.<br>3. `rg "buadive_" native/nikki-ctl/ native/crates/nikki-*` returns 0 matches.<br>4. Python `rust_ctl.py` IPC v1 test suite passes unchanged.<br>5. Live Windows validation pass (UIA observe/invoke/set_value, tab list, PrintWindow screenshot redaction, emergency Stop release). |
