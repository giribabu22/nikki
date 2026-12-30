# Six-Crate File Mapping: BUADive -> Nikki

> **Scope:** Exact reuse/adaptation/exclusion mapping across all six in-scope BUADive crates (`buadive-core`, `buadive-uia`, `buadive-cursor`, `buadive-agent`, `buadive-providers`, `buadive-app`) against Nikki's current architecture (`HEAD 8b19adf191e0662d2a992f91cbb9dc1b70c9b977`).
> **Excluded:** `buadive-voice` is out of scope and never audited.

---

## 1. Side-by-Side Comparison Matrix

| Crate | Source Files (excl. tests/ex.) | Internal Deps | `buadive-voice` Coupling | Windows-Specific Surface | Currently in `nikki-ctl`? | Reuse Verdict |
| --- | ---: | --- | --- | --- | --- | --- |
| `buadive-core` | 13 | None | None | `paths.rs`, `config.rs:default_voice_paths` | Yes (local path dep) | **Selective direct reuse** (keep leaf utilities; exclude config/paths/voice defaults) |
| `buadive-uia` | 11 | `buadive-core` | None | `engine/windows.rs`, `chromium.rs`, `helper.rs`, `watcher/windows.rs` | Yes (local path dep) | **Primary direct reuse** (COM thread, snapshot, Chromium wakeup, pattern actions, watcher) |
| `buadive-cursor` | 27 | `buadive-core` (`buadive-uia` macOS) | None | `input/windows.rs`, `screenshot/windows.rs`, `panel/windows.rs`, `lens/windows.rs`, `apps/windows.rs`, `clipboard/windows.rs` | Yes (local path dep) | **High-value direct reuse** (input, emergency release, CV watch, screenshots, overlay) |
| `buadive-agent` | 29 | `core`, `cursor`, `providers`, `uia`, `voice` | Test/bench/arena only (`Cargo.toml:12`) | `sandbox/windows.rs`, DPI in `bot.rs:275` | No | **Selective pattern/logic adaptation** (do NOT embed `AgentHarness` directly; Nikki owns `gateway.py` & `approvals.py`) |
| `buadive-providers` | 13 | `buadive-core` | None | `discovery.rs:793-807` (`cmd.exe` wrapper) | No | **Optional adapted reuse** (env isolation, redaction, readiness cache, parser ideas) |
| `buadive-app` | 22 (+ `build.rs`) | All 5 + `voice` | **Tightly coupled** (`Cargo.toml:19`) | `notch/windows.rs`, `confirm.rs`, `startup.rs`, `instance/windows.rs`, `package/windows.rs` | No | **Do NOT integrate as a crate** (reference Win32 patterns like `WDA_EXCLUDEFROMCAPTURE` only) |

---

## 2. Per-Crate 10-Dimension Mapping

### 2.1 `buadive-core`

1. **Actual source files (13):** `lib.rs` (36), `paths.rs` (39), `app_command.rs` (234), `app_notes.rs` (220), `config.rs` (944), `memory.rs` (694), `network.rs` (672), `steer.rs` (539), `trace.rs` (851), `arabic.rs` (487), `indonesian.rs` (121), `russian.rs` (349).
2. **Main functionality:** Leaf config, `SteeringHub` cancellation/epochs, structured run traces (`TRACE_SCHEMA_VERSION = 2`), network failure diagnosis, memory store, atomic sanitized app notes, and locale helpers.
3. **Public APIs:** `AppConfig`, `ProviderKind`, `Dive4ExperimentsConfig`, `default_excluded_apps`, `SteeringHub`, `ControlPriority`, `SteerEvent`, `SteerSignal`, `TraceStore`, `RunTrace`, `RunMetrics`, `AttemptSpan`, `ImageTelemetry`, `NetworkMonitor`, `FailureDiagnosis`, `diagnose_provider_error`, `MemoryStore`, `AppNotesStore`, `sanitize_note_line`, `AppCommand`, `paths::*`.
4. **Internal dependencies:** None.
5. **Windows-specific dependencies:** Only `paths.rs` env vars and `config.rs:default_voice_paths` (hardcoded `C:\Users\alish\AppData\Local` and `C:\AppsNew\LocalJarvis\...` fallbacks).
6. **Functions Nikki already implements:** Config/paths, Python task cancellation, structured `Receipt` results (`results.py`), `window_guard.py` app exclusions.
7. **Missing functionality in Nikki:** Native `SteeringHub` atomic `cancel_epoch` / `intent_generation` primitives inside the Rust sidecar; `sanitize_note_line` prompt-injection stripping.
8. **Functions that can be reused directly:** `SteeringHub` (`steer.rs`), `sanitize_note_line` (`app_notes.rs`), `TraceStore` / `RunMetrics` types (`trace.rs`) if needed in `nikki-ctl`.
9. **Functions requiring adapters:** `default_excluded_apps` (must stay synchronized with Nikki's `window_guard.py` policy); `NetworkMonitor` / `diagnose_provider_error` if exposed to Python.
10. **Functions that should NOT be integrated:** `paths.rs` (BUADive-specific dirs), `config.rs` (stores BYOK API keys in plaintext JSON in `%APPDATA%\BUADive-Computer\config.json` and contains hardcoded author paths), `memory.rs` (Nikki has its own memory/mind packages), `app_command.rs`, `arabic.rs`/`indonesian.rs`/`russian.rs`.

### 2.2 `buadive-uia`

1. **Actual source files (11):** `lib.rs` (23), `ax.rs` (132, macOS), `chromium.rs` (71, Win), `engine.rs` (770), `engine/windows.rs` (1468), `engine/macos.rs` (880), `helper.rs` (255), `types.rs` (776), `watcher.rs` (169), `watcher/windows.rs` (108), `watcher/macos.rs` (46).
2. **Main functionality:** Dedicated-COM-thread Windows UIA snapshot engine (`FindAllBuildCache`, 2400 cap + rescue passes), modal-safe `exec_invoke` (450ms timeout), Chromium/Electron/WebView2 wakeup, out-of-process stdio JSON helper with `KillOnCloseJob`, and active-task-scoped WinEvent focus/foreground watcher.
3. **Public APIs:** `UiaEngine` (`engine.rs:121`), `verify_live_target`, `UiSnapshot::is_excluded_window`, `is_protected` redaction (`val="[PROTECTED]"`), `helper.rs` (`KillOnCloseJob`, `UIA_HELPER_TIMEOUT = 1500ms`), `watcher/windows.rs`.
4. **Internal dependencies:** `buadive-core`.
5. **Windows-specific dependencies:** `windows`, `windows-core` (`COINIT_MULTITHREADED`, `WM_GETOBJECT`/`SMTO_ABORTIFHUNG`, `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `SetWinEventHook(WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)`).
6. **Functions Nikki already implements:** Python `WindowsDriver` via `nikki.agent.apps`, plus P3-R1 in `native/nikki-ctl` (`observe`, `list_windows`, `query_controls`, `query_focused`, `verify_target`, `invoke_control`, `set_value`, `toggle`, `select`, `expand`, `focus`, `scroll`).
7. **Missing functionality in Nikki:** `RustControlDriver.focus()` (window focus) is `NotSupported`; `query_focused()` returned `null` in Step 0.2 Test A; WinEvent focus/foreground watcher not yet exposed over IPC.
8. **Functions that can be reused directly:** `UiaEngine` COM thread, `chromium.rs` wakeup, `engine/windows.rs` pattern actions & `verify_live_target`, `is_protected` password redaction, `watcher/windows.rs`.
9. **Functions requiring adapters:** JSON-lines IPC projection in `native/nikki-ctl/src/protocol.rs` (zero raw `value` emission, `verify_target_before_action()` pre-check, `format_verified_pattern_result()` fail-closed).
10. **Functions that should NOT be integrated:** `ax.rs`, `engine/macos.rs`, `watcher/macos.rs` (macOS-only); `helper.rs` nested spawning inside `nikki-ctl` (Nikki already isolates `nikki-ctl.exe` via `_KillOnCloseJob` in `rust_ctl.py`).

### 2.3 `buadive-cursor`

1. **Actual source files (27 + 1 test):** `lib.rs` (54), `annotate.rs` (553), `apps.rs` (319) + `apps/windows.rs` (220), `clipboard.rs` (137) + `clipboard/windows.rs` (96), `cv_watch.rs` (516), `input.rs` (533) + `input/windows.rs` (1126), `lens.rs` (475) + `lens/windows.rs` (55), `overlay.rs` (293), `panel.rs` (10) + `panel/windows.rs` (186), `screenshot.rs` (486) + `screenshot/windows.rs` (168), `som.rs` (321), `typography.rs` (394), plus macOS counterparts (`caption.rs`, `placement.rs`, `*/macos.rs`); `tests/overlay.rs` (63, `#[ignore]`).
2. **Main functionality:** `SendInput` mouse/keyboard/touch/OLE drag-and-drop with emergency release guards, GDI screenshots + Set-of-Mark annotation, click-through `WDA_EXCLUDEFROMCAPTURE` overlay, 96×54 luma+Sobel CV transition watch, per-monitor DPI coordinates, Start Menu app launcher, and `CF_HDROP` clipboard.
3. **Public APIs:** `emergency_release_all_inputs()`, `ModifierReleaseGuard`, `MouseButtonReleaseGuard`, `CONFIRM_DIALOG_HWND`, `cv_watch.rs` (`dirty_mask`, `CropFrameMeta`), `screenshot/windows.rs`, `som.rs`, `lens/windows.rs`, `apps/windows.rs`, `clipboard/windows.rs`, `panel/windows.rs`, `overlay.rs`, `annotate.rs`.
4. **Internal dependencies:** `buadive-core` (`buadive-uia` on macOS only).
5. **Windows-specific dependencies:** `windows` (`SendInput`, `InitializeTouchInjection`, `InjectTouchInput`, `StretchBlt`, `PrintWindow`, `BitBlt`, `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`, `GetAsyncKeyState(VK_ESCAPE)`, `GetDpiForMonitor`, `ShellExecuteW`, `CF_HDROP`).
6. **Functions Nikki already implements:** Python `WindowsDriver` mouse/keyboard/scroll/drag/open_app/clipboard; `native/nikki-ctl` already calls `cv_wait_transition` and `emergency_release_all_inputs()`.
7. **Missing functionality in Nikki:** P3-R2 native mouse/keyboard (`click_point`, `send_keys`, `hotkey`, `drag`, `move`, `scroll`), native `screenshot=True` in `RustControlDriver.observe()`, native `open_app`, native `clipboard_read`/`clipboard_write`, DPI-aware `screen_info`.
8. **Functions that can be reused directly:** `input/windows.rs` (`SendInput` + UIPI error + release guards + `emergency_release_all_inputs()`), `cv_watch.rs`, `screenshot/windows.rs`, `lens/windows.rs`, `som.rs`.
9. **Functions requiring adapters:** Expose P3-R2 ops in `native/nikki-ctl/src/protocol.rs` behind `gateway.py` + `window_guard.py` + `ApprovalBroker`; `apps/windows.rs` (block self-launch with Nikki's exe name); `clipboard/windows.rs` (redact secrets before IPC).
10. **Functions that should NOT be integrated:** `caption.rs`, `placement.rs`, `*/macos.rs` (macOS-only); `overlay.rs`/`panel/windows.rs` until Nikki explicitly wants native Rust overlays replacing its existing UI overlays.

### 2.4 `buadive-agent`

1. **Actual source files (29 + 2 examples + 4 integration tests):** `lib.rs` (36), `agenda.rs` (~812), `arena.rs` (~731), `bot.rs` (~337), `consent.rs` (~268), `controller.rs` (~914), `dive4_tests.rs` (~740), `draft_stream.rs` (~223), `executor.rs` (~4051), `fixture.rs` (~602), `gate.rs` (~410), `harness.rs` (~6227), `lens_flow.rs` (~195), `local.rs` (~1552), `model_profile.rs` (~164), `numbers.rs` (~199), `plan_guard.rs` (~595), `prepare.rs` (~140), `prompt.rs` (~211), `sandbox.rs` (~324), `sandbox/macos.rs` (~105), `sandbox/windows.rs` (~227), `search.rs` (~163), `settle.rs` (~116), `shapes.rs` (~113), `task_record.rs` (~1032), `tictactoe.rs` (~694), `verify.rs` (~774).
2. **Main functionality:** Autonomous agent loop (`AgentHarness`), `ToolExecutor`, multi-language consent classification, `ExecutionGate`, `WindowPinnedStreamGuard`, `GuardedDraftStreamer`, `VerificationTracker`, zero-LLM local fast paths, and Win32 test sandbox.
3. **Public APIs:** `AgentHarness`, `ToolExecutor`, `ExecutedAction`, `ExecutionGate`, `WindowBinding`, `GuardedDraftStreamer`, `VerificationTracker`, `ImageDeduplicator`, `TaskRecord`, `SessionStateViews`, `NumberOverlayStore`, `ModelPromptProfile`, `SessionPreparer`, `run_dive_arena`, `SandboxHandle`.
4. **Internal dependencies:** `buadive-core`, `buadive-cursor`, `buadive-providers`, `buadive-uia`, `buadive-voice` (`Cargo.toml:12` — test/bench/arena only).
5. **Windows-specific dependencies:** `sandbox/windows.rs` (pure Win32 `CreateWindowExW` target window); DPI awareness in `bot.rs:275` and `tests/canvas.rs:11`.
6. **Functions Nikki already implements:** Python `gateway.py` pipeline, `approvals.py` (`ApprovalBroker`), `window_guard.py`, `danger.py`, `results.py` (`Receipt`), `schemas.py` (`TaskStatus`).
7. **Missing functionality in Nikki:** `WindowPinnedStreamGuard` & browser downloads popup guard (`plan_guard.rs`); `has_meaningful_ui_change` clock-text filtering (`settle.rs`); `GuardedDraftStreamer` focus/edit halt checks (`draft_stream.rs`); isolated Win32 `sandbox/windows.rs` for live automated testing.
8. **Functions that can be reused directly:** None as a full crate dependency (would pull `buadive-voice` and duplicate Nikki's Python security boundary).
9. **Functions requiring adapters:** Port/adapt `plan_guard.rs` postcondition & downloads-popup checks, `settle.rs` clock-text filtering, `draft_stream.rs` halt guards, and `consent.rs` multi-language labels into Nikki's Python `gateway.py` / `danger.py`; optionally build `sandbox/windows.rs` standalone for Step 0.2/P3-R2 tests.
10. **Functions that should NOT be integrated:** `harness.rs` (~6.2k lines), `executor.rs` (~4.0k lines), `arena.rs`, `dive4_tests.rs`, `examples/dive4_fixture_bench.rs` (`buadive-voice` coupled), `bot.rs`, `search.rs`, `tictactoe.rs`, `shapes.rs`.

### 2.5 `buadive-providers`

1. **Actual source files (13 + 2 integration tests):** `lib.rs` (27), `acp.rs` (~822), `byok.rs` (~1072), `claude_stream.rs` (~690), `cli_runners.rs` (~640), `codex_app.rs` (~746), `decision.rs` (~421), `discovery.rs` (~903), `engine.rs` (~783), `readiness.rs` (~275), `ril.rs` (~340), `stream_parser.rs` (~826), `types.rs` (~108); `tests/latency.rs`, `tests/precompact_bench.rs`.
2. **Main functionality:** Five-transport `ProviderEngine` (ACP, `codex app-server`, `claude stream-json`, CLI runners, BYOK HTTP SSE), env/account isolation, readiness cache, streaming action/RIL parsers, and API-key redaction.
3. **Public APIs:** `ProviderEngine` (`ensure_ready`, `send_turn`, `compact_context`, `cancel_inflight`, `shutdown_all`), `clean_provider_env()`, `account_env(kind, id)`, `ReadinessCache`, `StreamingActionParser`, `RilStreamParser`, `AgentDecision`, `extract_decision`.
4. **Internal dependencies:** `buadive-core` (zero `buadive-voice` refs).
5. **Windows-specific dependencies:** `discovery.rs:793-807` (`cmd.exe` wrapper for CLI launchers). No direct `windows` crate dep.
6. **Functions Nikki already implements:** Python provider layer under `nikki/ai/` and `nikki/core/`.
7. **Missing functionality in Nikki:** Standardized `clean_provider_env()` / `account_env()` isolation, `ReadinessCache` (never caching failed probes), bounded `StreamingActionParser` (`MAX_STREAM_RECORD_BYTES = 64 KiB`), and `RilStreamParser`.
8. **Functions that can be reused directly:** Pure parsing/redaction modules (`stream_parser.rs`, `ril.rs`, `decision.rs`, `readiness.rs`) if Nikki ever adds a Rust LLM runner.
9. **Functions requiring adapters:** Port `clean_provider_env()`, `account_env()`, and API-key error redaction rules to Nikki's Python provider layer.
10. **Functions that should NOT be integrated:** Full `ProviderEngine` inside `nikki-ctl` (keeps sidecar strictly a low-level desktop control primitive, not an LLM host).

### 2.6 `buadive-app`

1. **Actual source files (22 + `build.rs` + 2 tests):** `main.rs` (~947), `app_control.rs` (~80), `art.rs` (~62), `companion.rs` (~3760), `companion/accounts.rs` (~335), `confirm.rs` (~858), `connect.rs` (~156), `dependencies.rs` (~305), `install.rs` (~199), `instance.rs` (~40) + `windows.rs` (60) + `macos.rs` (54), `mcp.rs` (~457), `notch.rs` (~2026) + `windows.rs` (704) + `macos.rs` (392), `package.rs` (~8) + `windows.rs` (125) + `macos.rs` (76), `startup.rs` (~129), `updates.rs` (~612).
2. **Main functionality:** Standalone Rune desktop app with Dynamic Notch overlay, system tray, global hotkeys, human confirmation card, MCP server (`2024-11-05`), Ed25519 self-updater, and single-instance/installer helpers.
3. **Public APIs:** CLI (`gui`, `run`, `uia-dump`, `providers`, `test-stt`, `test-mic`, `test-suite`, `arena`, `net-check`, `uia-helper`, `sandbox-window`, `mcp [--http]`, `connect`, `release-keygen`, `sign-release`, `snap`), `run_rune_companion`, `request_human_confirmation`, `run_stdio_server`, `run_http_server`.
4. **Internal dependencies:** `buadive-agent`, `buadive-core`, `buadive-cursor`, `buadive-providers`, `buadive-uia`, `buadive-voice` (`Cargo.toml:19` — tightly coupled).
5. **Windows-specific dependencies:** `SetProcessDpiAwarenessContext`, `FreeConsole`, `notch/windows.rs` (`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`, `RegisterHotKey`, `Shell_NotifyIconW`, `TaskbarCreated`), `confirm.rs` (`GetDpiForWindow`, `GetAsyncKeyState(VK_ESCAPE)`), `startup.rs` (`RegSetValueExW`), `instance/windows.rs`, `package/windows.rs`.
6. **Functions Nikki already implements:** Desktop UI (`nikki/ui/`), companion/avatar (`nikki/companion/`, `nikki/avatar/`), approval dialog (`approvals.py`), packaging (`packaging/nikki.spec`).
7. **Missing functionality in Nikki:** `WDA_EXCLUDEFROMCAPTURE` on Nikki's floating overlays so screenshots stay clean; optional MCP server exposure; Ed25519 signed update verification.
8. **Functions that can be reused directly:** None (tightly coupled to `buadive-voice` and Rune UI stack).
9. **Functions requiring adapters:** Apply Win32 `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` pattern to Nikki's own floating windows; optionally port `updates.rs` Ed25519 + SHA-256 verification flow.
10. **Functions that should NOT be integrated:** `companion.rs`, `notch.rs`, `confirm.rs` (voice-coupled), `main.rs`, `app_control.rs`, `install.rs`, `package/*`, `startup.rs`, `instance/*`, `art.rs`, `dependencies.rs`, `connect.rs`.

---

## 3. Exact BUADive Files to Reuse (Direct vs Adapted vs Excluded)

| Status | BUADive Files |
| --- | --- |
| **Direct reuse (already wired in `native/nikki-ctl`)** | `buadive-core/src/{steer.rs, app_notes.rs}`, `buadive-uia/src/{engine.rs, engine/windows.rs, chromium.rs, types.rs, watcher.rs, watcher/windows.rs}`, `buadive-cursor/src/{input.rs, input/windows.rs, cv_watch.rs, screenshot.rs, screenshot/windows.rs, som.rs, lens.rs, lens/windows.rs}` |
| **Adapted / ported patterns (do NOT link crate)** | `buadive-agent/src/{plan_guard.rs, settle.rs, draft_stream.rs, consent.rs, sandbox/windows.rs}`, `buadive-providers/src/{discovery.rs, readiness.rs, stream_parser.rs, ril.rs, byok.rs}` (env isolation & key redaction), `buadive-app/src/{notch/windows.rs (WDA_EXCLUDEFROMCAPTURE pattern only), updates.rs (Ed25519 pattern only)}` |
| **Excluded (do NOT integrate)** | All of `buadive-voice/*`; `buadive-core/src/{config.rs, paths.rs, memory.rs, arabic.rs, indonesian.rs, russian.rs}`; `buadive-uia/src/{ax.rs, engine/macos.rs, watcher/macos.rs, helper.rs}`; `buadive-cursor/src/{caption.rs, placement.rs, */macos.rs}`; `buadive-agent/src/{harness.rs, executor.rs, arena.rs, dive4_tests.rs, bot.rs, search.rs, tictactoe.rs, shapes.rs}`; `buadive-providers` full `ProviderEngine` in `nikki-ctl`; `buadive-app` crate (`main.rs`, `companion.rs`, `notch.rs`, `confirm.rs`, `app_control.rs`, `install.rs`, etc.) |
