# Six-Crate Source Audit: BUADive vs Nikki Baseline

> **Scope:** Read-only source audit of the six in-scope BUADive crates (`buadive-core`, `buadive-uia`, `buadive-cursor`, `buadive-agent`, `buadive-providers`, `buadive-app`) and Nikki's current architecture baseline.
> **Explicit Exclusion:** `buadive-voice` is **out of scope** and was **not** audited. Only external coupling sites where other crates reference `buadive-voice` are documented.

---

## 1. Repository Metadata & Build Baseline

| Item | BUADive (`external/BUADive`) | Nikki (`c:\Users\durga\Desktop\my-world\nikki`) |
| --- | --- | --- |
| **HEAD commit** | `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d` | `8b19adf191e0662d2a992f91cbb9dc1b70c9b977` |
| **Working tree** | Clean | Dirty with Phase 1–3 + Step 0 changes (`docs/nikki-buadive/*`, `native/nikki-ctl/*`, `nikki/agent/*`, `tests/test_rust_ctl_driver.py`, `tests/test_buadive_phase2_wiring.py`, `packaging/nikki.spec`, `THIRD_PARTY_NOTICES.md`, plus `2,804` entries under `native/nikki-ctl/target/`) |
| **Toolchain** | `rust-toolchain.toml` present (`1.99.1`, `profile = "minimal"`) | Sidecar `native/nikki-ctl/Cargo.toml`: Edition `2024`, `license = "MIT"` |
| **Workspace config** | `resolver = "3"`, `version = "4.0.0"`, `edition = "2024"`, `windows = "0.58"` (18 Win32 features), `windows-core = "0.58"` | Single-crate workspace (`native/nikki-ctl`) |
| **Workspace members** | `buadive-core`, `buadive-uia`, `buadive-cursor`, `buadive-providers`, `buadive-voice` (excluded), `buadive-agent`, `buadive-app` | `nikki-ctl` (local path deps on `buadive-core`, `buadive-uia`, `buadive-cursor`) |
| **`Cargo.lock`** | Exists | Exists (`165` packages) |
| **`target/`** | Does not exist | Release binary `native/nikki-ctl/target/release/nikki-ctl.exe`: **`1,243,648` bytes (`1.19 MiB`)**, timestamp `2026-12-28T19:32:29.8907882Z`. Debug binary: not present. |
| **Python deps** | N/A | `requirements.txt`: `31` non-comment entries |

> [!NOTE]
> `PHASE3_IMPLEMENTATION_REPORT.md` cites an older release binary size (`1,145,856` bytes) from before the Step 0.1/0.2 rebuild. The current verified size on disk is `1,243,648` bytes (`1.19 MiB`).

---

## 2. Explicit `buadive-voice` Exclusion & Coupling Boundaries

`buadive-voice` was **never audited** and is excluded from reuse. Below are the exact verified coupling sites across the six in-scope crates:

| Crate | Coupling to `buadive-voice` | Exact Reference Sites |
| --- | --- | --- |
| `buadive-core` | **None** | Unreferenced |
| `buadive-uia` | **None** | Unreferenced |
| `buadive-cursor` | **None** | Unreferenced |
| `buadive-providers` | **None** | Zero refs (only 2 comments mentioning voice redirects) |
| `buadive-agent` | **Test/bench/arena only** (`Cargo.toml:12`) | `examples/dive4_fixture_bench.rs:16`, `src/arena.rs:20`, `src/arena.rs:610`, `src/dive4_tests.rs:9` (`IncrementalWordSteerer`, `SteerDecision`, `classify_dormant_wake`, `DormantWakeDecision`) |
| `buadive-app` | **Tightly coupled** (`Cargo.toml:19`) | `src/main.rs:27, 232, 387, 424-425, 526, 532, 537, 553, 715, 733-736, 773, 863`; `src/app_control.rs:3, 13, 29, 32`; `src/companion.rs:13, 106, 206, 227, 498, 529, 558, 637, 667, 794-805, 824, 2494, 2540, 2555-2558, 2601, 3711, 3719`; `src/confirm.rs:17, 170, 186, 193, 673, 756-776, 823`; `src/install.rs:187, 191` (ignored test); `src/notch.rs:4, 62, 230, 259-260, 412, 490, 515, 602, 614, 714, 755-757` |

---

## 3. Detailed Audit of the Six In-Scope BUADive Crates

### 3.1 `buadive-core`

- **Role:** Leaf crate with config, steering/cancellation, traces, network diagnostics, memory, app notes, and locale helpers.
- **Internal deps:** None.
- **External deps:** `anyhow`, `chrono`, `parking_lot`, `serde`, `serde_json`, `thiserror` (2.0 declared but unused), `tokio`, `tracing`, `uuid`.
- **Source files (13 files, no `tests/` dir):**
  - `lib.rs` (36), `paths.rs` (39), `app_command.rs` (234), `app_notes.rs` (220), `config.rs` (944), `memory.rs` (694), `network.rs` (672), `steer.rs` (539), `trace.rs` (851), `arabic.rs` (487), `indonesian.rs` (121), `russian.rs` (349).
- **Key public APIs:**
  - `config.rs`: `AppConfig`, `ProviderKind`, `Dive4ExperimentsConfig`, `default_excluded_apps`.
  - `steer.rs`: `SteeringHub`, `ControlPriority`, `SteerEvent`, `SteerSignal`.
  - `trace.rs`: `TraceStore`, `RunTrace`, `RunMetrics`, `AttemptSpan`, `ImageTelemetry` (`TRACE_SCHEMA_VERSION = 2`).
  - `network.rs`: `NetworkMonitor`, `FailureDiagnosis`, `diagnose_provider_error`.
  - `memory.rs`: `MemoryStore`.
  - `app_notes.rs`: `AppNotesStore`, `sanitize_note_line` (atomic temp-write + rename, prompt-injection stripping).
  - `app_command.rs`: `AppCommand`.
  - `paths.rs`: `paths::*`.
- **Windows-specific code:** Only `paths.rs` env vars and `config.rs:default_voice_paths` (note hardcoded fallback `C:\Users\alish\AppData\Local` and `C:\AppsNew\LocalJarvis\...`).
- **Error handling / cancellation / sensitive data:**
  - `anyhow::Result`.
  - `SteeringHub::request_cancel()` bumps `cancel_epoch` + `intent_generation` and wakes `Notify` + broadcast.
  - BYOK API keys stored in **plaintext JSON** in `%APPDATA%\BUADive-Computer\config.json`.
- **Tests:** **44 unit tests** (43 runnable on Windows; 1 non-Windows in `paths.rs`).

### 3.2 `buadive-uia`

- **Role:** Windows UI Automation (and macOS AX) snapshot engine, Chromium/Electron wakeup, out-of-process UIA helper, and WinEvent focus/foreground watcher.
- **Internal deps:** `buadive-core`.
- **External deps:** `anyhow`, `chrono`, `parking_lot`, `serde`, `serde_json`, `tokio`, `tracing`; Windows: `windows`, `windows-core`.
- **Source files (11 files, no `tests/` dir):**
  - `lib.rs` (23), `ax.rs` (132, macOS), `chromium.rs` (71, Win), `engine.rs` (770), `engine/windows.rs` (1468), `engine/macos.rs` (880), `helper.rs` (255), `types.rs` (776), `watcher.rs` (169), `watcher/windows.rs` (108), `watcher/macos.rs` (46).
- **Key public APIs & architecture:**
  - `engine.rs:121` `UiaEngine`: owns a dedicated COM thread (`COINIT_MULTITHREADED`, `ComGuard` dropped last) with `oneshot` timeouts (1.0s–4.5s).
  - `FindAllBuildCache` capped at 2400 nodes with rescue passes for focused controls, editors, and doc links.
  - Modal-safe `exec_invoke` (450ms thread timeout).
  - `chromium.rs`: wakes Chromium/Electron/WebView2 via `WM_GETOBJECT` honeypot `LPARAM(1)` + `OBJID_CLIENT` (`SMTO_ABORTIFHUNG`, 40ms).
  - `helper.rs`: out-of-process stdio JSON helper (`buadive uia-helper`) bound to Win32 `KillOnCloseJob` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `UIA_HELPER_TIMEOUT = 1500ms`).
  - `watcher/windows.rs`: installs `SetWinEventHook(WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)` for `FOREGROUND`+`FOCUS` **only while `active_task` is true**; unhooks on idle/drop.
- **Sensitive data & safety:**
  - `is_protected` redacts password fields to `val="[PROTECTED]"` (`types.rs`, `engine/windows.rs`).
  - `verify_live_target` returns `ProtectedField` / `StaleTarget`.
  - `UiSnapshot::is_excluded_window` hides excluded privacy apps.
- **Tests:** **9+ inline unit tests** (`engine.rs`, `helper.rs`, `types.rs`, `watcher.rs`).

### 3.3 `buadive-cursor`

- **Role:** Low-level Windows input injection, screenshot capture, Set-of-Mark annotation, click-through overlay, CV transition watch, DPI/lens coordinates, app launcher, and clipboard.
- **Internal deps:** `buadive-core` (`buadive-uia` on macOS only).
- **External deps:** `anyhow`, `arboard`, `base64`, `fontdue`, `image`, `parking_lot`, `serde`, `serde_json`, `tiny-skia`, `tokio`, `tracing`; Windows: `windows`.
- **Source files (27 files + 1 integration test):**
  - `lib.rs` (54), `annotate.rs` (553), `apps.rs` (319) + `apps/windows.rs` (220), `clipboard.rs` (137) + `clipboard/windows.rs` (96), `cv_watch.rs` (516), `input.rs` (533) + `input/windows.rs` (1126), `lens.rs` (475) + `lens/windows.rs` (55), `overlay.rs` (293), `panel.rs` (10) + `panel/windows.rs` (186), `screenshot.rs` (486) + `screenshot/windows.rs` (168), `som.rs` (321), `typography.rs` (394), plus macOS counterparts (`caption.rs`, `placement.rs`, `*/macos.rs`).
  - Integration test: `tests/overlay.rs` (63, `#[ignore]` Windows smoke test).
- **Key Windows implementations:**
  - `input/windows.rs`: `SendInput` (clicks, drags, cross-window OLE drag-and-drop, `draw_paced`, wheel scroll, Unicode typing, hardware-scanned hotkeys, `hold_key`, `relative_move`, `InitializeTouchInjection`/`InjectTouchInput`). Explicit UIPI error when `SendInput == 0`. Global `HELD_KEYS`/`HELD_BUTTONS` + `ModifierReleaseGuard`/`MouseButtonReleaseGuard` + `emergency_release_all_inputs()` guarantee release on cancel/drop/focus-loss. `CONFIRM_DIALOG_HWND` blocks synthetic input to/during Confirm dialog.
  - `screenshot/windows.rs`: GDI `StretchBlt` (`COLORONCOLOR` ≤ 360p, `HALFTONE` 480p/720p) with `PrintWindow(PW_RENDERFULLCONTENT)` and `BitBlt` fallbacks; single-pass Set-of-Mark (`som.rs`).
  - `panel/windows.rs` + `overlay.rs` + `annotate.rs`: click-through topmost `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE` with `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` so overlays never contaminate screenshots; `GetAsyncKeyState(VK_ESCAPE)` polling (suppressed during synthetic Escape).
  - `cv_watch.rs`: 96×54 luma+Sobel 8×6 tile `dirty_mask` + cancellable transition wait + `CropFrameMeta` account scoping.
  - `lens/windows.rs`: `GetDpiForMonitor(MDT_EFFECTIVE_DPI)`, multi-monitor/negative coords.
  - `apps/windows.rs`: Start Menu `.lnk` + background `powershell Get-StartApps` + `ShellExecuteW` (blocks launching self).
  - `clipboard/windows.rs`: raw Win32 `CF_HDROP` UTF-16 double-NUL file copy + `arboard`.
- **Tests:** **18 inline unit tests** (+ 1 macOS-only in `typography.rs`) + **1 `#[ignore]` integration test** (`tests/overlay.rs`).

### 3.4 `buadive-agent`

- **Role:** Full autonomous agent loop, tool executor, consent/gate/plan guards, verification tracker, local fast paths, and test arena/sandbox.
- **Internal deps:** `buadive-core`, `buadive-cursor`, `buadive-providers`, `buadive-uia`, `buadive-voice` (`Cargo.toml:12` — test/bench/arena only).
- **External deps:** `anyhow`, `chrono`, `parking_lot`, `serde`, `serde_json`, `tokio`, `tracing`, `uuid`, `cozy-chess = "0.3.4"`; Windows: `windows.workspace = true`; macOS: `objc2`, `objc2-app-kit`, `objc2-foundation`.
- **Source files (29 `src/` files + 2 examples + 4 integration tests):**
  - `Cargo.toml` (28), `src/lib.rs` (36), `src/agenda.rs` (~812), `src/arena.rs` (~731), `src/bot.rs` (~337), `src/consent.rs` (~268), `src/controller.rs` (~914), `src/dive4_tests.rs` (~740, `#[cfg(test)]`), `src/draft_stream.rs` (~223), `src/executor.rs` (~4051), `src/fixture.rs` (~602), `src/gate.rs` (~410), `src/harness.rs` (~6227), `src/lens_flow.rs` (~195), `src/local.rs` (~1552), `src/model_profile.rs` (~164), `src/numbers.rs` (~199), `src/plan_guard.rs` (~595), `src/prepare.rs` (~140), `src/prompt.rs` (~211), `src/sandbox.rs` (~324), `src/sandbox/macos.rs` (~105), `src/sandbox/windows.rs` (~227), `src/search.rs` (~163), `src/settle.rs` (~116), `src/shapes.rs` (~113), `src/task_record.rs` (~1032), `src/tictactoe.rs` (~694), `src/verify.rs` (~774).
  - Examples: `examples/dive4_check.rs` (~177), `examples/dive4_fixture_bench.rs` (~224).
  - Integration tests: `tests/canvas.rs` (~37), `tests/dive2_loopback.rs` (~778), `tests/empty_plan.rs` (~83), `tests/interruptions.rs` (~249).
- **Key public APIs (`src/lib.rs` re-exports & core modules):**
  - `harness.rs`: `AgentHarness` (`run_task` line 288, `run_with_events` line 300), `AgentRunOutcome`, `LiveStatus`, `SessionTurn`, `CompactedMemory`, `with_confirm_handler` (line 182), `with_lens_store` (line 195).
  - `executor.rs`: `ToolExecutor` (line 56), `ExecutedAction`, `execute` (line 171), `approval_label` (line 166), `focus_hwnd` (line 2334).
  - `consent.rs`: `approval_label` (line 19) for judging clicks, numbered badges, Enter/Space, and shortcuts (multi-language labels including English/Polish).
  - `gate.rs`: `ExecutionGate` (line 106), `check_and_commit` (line 174), `check_intent_generation` (line 151), `on_cancel` (line 144), `WindowBinding`.
  - `plan_guard.rs`: `verify_step_postcondition` (line 140), `WindowPinnedStreamGuard` (line 395), `has_browser_downloads_popup` (line 67), `is_safe_early_stream_action` (line 310).
  - `controller.rs`: `decide` (line 87), `decide_with_context` (line 97), `rank_candidates` (line 268), `resolve_nested_reply_editor` (line 730).
  - `agenda.rs`: `route` (line 358), `revises_plan` (line 313), `classify_route` (line 192), `strip_mid_sentence_reversal` (line 30), `is_destructive_goal` (line 220).
  - `task_record.rs`: `TaskRecord` (line 272), `SessionStateViews` (line 944), `authorize_standalone_send` (line 624).
  - `draft_stream.rs`: `GuardedDraftStreamer` (line 48).
  - `verify.rs`: `VerificationTracker` (line 569), `ImageDeduplicator` (line 255).
  - `local.rs`: `launch`, `launch_with_catalog`, `early_launch`, `playback`, `is_scroll_command`.
  - `numbers.rs`: `NumberOverlayStore` (line 134), `parse_number_command` (line 76), `NUMBER_OVERLAY_TTL` (20s).
  - `model_profile.rs`: `ModelPromptProfile` (line 20), `EscalationTracker` (line 94).
  - `prepare.rs`: `SessionPreparer` (line 26).
  - `settle.rs`: `is_clock_like_text` (line 9), `has_meaningful_ui_change` (line 66).
  - `lens_flow.rs`: `resolve_lens_selection` (line 21), `format_lens_prompt` (line 94).
  - `prompt.rs`: `system_prompt`.
  - `fixture.rs`: `Dive4Fixture` (line 43), `FIXTURE_HWND = 0x4449_5645` (line 14).
  - `arena.rs`: `run_dive_arena` (line 103), `ArenaReport` (line 39), `ArenaScenarioOutcome`.
  - `sandbox.rs` + `sandbox/windows.rs` + `sandbox/macos.rs`: `run_sandbox_deterministic_tests`, `run_sandbox_window_process`, `run_test_case`, `SandboxHandle`, `TestCaseResult`, `TestMode`.
  - Specialized helpers: `bot.rs`, `search.rs`, `tictactoe.rs`, `shapes.rs`.
- **Windows-specific code:** `sandbox/windows.rs` (pure Win32 `CreateWindowExW` target window); DPI awareness in `bot.rs:275` and `tests/canvas.rs:11`.
- **Sensitive data & safety:** `executor.rs:3898` verifies action captions do not echo typed text, clipboard, or URL secrets. `gate.rs` enforces intent generation + deduplication + window binding. `draft_stream.rs` halts on focus change or user edit.
- **Tests:** 126+ unit/example/integration test markers (across `agenda.rs` 10, `arena.rs` 1, `bot.rs` 4 [2 ignored], `consent.rs` 7, `controller.rs` 3, `dive4_tests.rs` 15, `draft_stream.rs` 1, `executor.rs` 13, `fixture.rs` 2, `gate.rs` 1, `harness.rs` 24, `lens_flow.rs` 1, `local.rs` 11, `model_profile.rs` 2, `numbers.rs` 2, `plan_guard.rs` 5, `prepare.rs` 1, `prompt.rs` 1, `search.rs` 1, `settle.rs` 2, `shapes.rs` 1, `task_record.rs` 3, `tictactoe.rs` 2, `verify.rs` 5; `examples/dive4_check.rs` 3; `tests/canvas.rs` 1 [ignored], `tests/dive2_loopback.rs` 7, `tests/empty_plan.rs` 1, `tests/interruptions.rs` 1 [ignored]).

### 3.5 `buadive-providers`

- **Role:** Multi-transport LLM provider engine with env isolation, readiness caching, streaming action/RIL parsing, and API-key redaction.
- **Internal deps:** `buadive-core` (zero `buadive-voice` refs).
- **External deps:** `anyhow`, `base64`, `parking_lot`, `reqwest`, `serde`, `serde_json`, `thiserror`, `tokio`, `tracing`, `uuid`. No direct `windows` crate dep.
- **Source files (13 `src/` files + 2 integration tests):**
  - `Cargo.toml` (17), `src/lib.rs` (27), `src/acp.rs` (~822), `src/byok.rs` (~1072), `src/claude_stream.rs` (~690), `src/cli_runners.rs` (~640), `src/codex_app.rs` (~746), `src/decision.rs` (~421), `src/discovery.rs` (~903), `src/engine.rs` (~783), `src/readiness.rs` (~275), `src/ril.rs` (~340), `src/stream_parser.rs` (~826), `src/types.rs` (~108).
  - Integration tests: `tests/latency.rs` (~126), `tests/precompact_bench.rs` (~218).
- **Key public APIs & transports:**
  - `engine.rs`: `ProviderEngine` (line 20) — `ensure_ready` (line 255), `send_turn` (line 419), `compact_context` (line 394), `cancel_inflight` (line 648), `shutdown_all` (line 681).
  - `types.rs`: `ModelInfo`, `ProviderStatus`, `ChatImage`, `TurnRequest`, `TurnDelta`, `TurnResponse`, `ProviderCapabilities`.
  - **5 transports** (`discovery.rs:65-111`, `types.rs:81-106`):
    1. **ACP** (`acp.rs` — `WarmAcpClient`): `Antigravity` (`agy`), `Cursor` (`cursor-agent`), `Kiro` (`kiro-cli`), `OpenCode` (`opencode`).
    2. **Codex app-server** (`codex_app.rs` — `WarmCodexClient`): `Codex` (`codex`).
    3. **Claude stream-json** (`claude_stream.rs` — `WarmClaudeClient`): `Claude` (`claude`).
    4. **CLI runners** (`cli_runners.rs`): `Grok` (`grok`), `Pi` (`pi`). Non-streaming, no persistent session, no sidecar compaction.
    5. **BYOK HTTP SSE** (`byok.rs` — `WarmByokClient`): `OpenAiByok`, `AnthropicByok`, `GeminiByok`.
  - `discovery.rs:13-63`: `clean_provider_env()`, `account_env(kind, id)`.
  - `decision.rs`: `AgentDecision`, `PlannedStep`, `extract_decision(raw)`.
  - `stream_parser.rs`: `StreamingActionParser` (`MAX_STREAM_RECORD_BYTES = 64 * 1024`), `is_allowed_tool`, `validate_tool_schema`, `is_navigation_tool`, `is_reversible_early_stream_tool`, `is_consequential_label`, `is_message_field`, `is_consequential_step`.
  - `ril.rs`: `RilStreamParser` (`MAX_RIL_BUFFER_BYTES = 16 * 1024`, `MAX_RIL_STEPS = 16`).
  - `readiness.rs`: `ReadinessKey`, `ReadinessCache` (`check_coalesced` never caches failed probes).
- **Windows-specific code:** `discovery.rs:793-807` uses `cmd.exe` wrapper for CLI launchers on Windows.
- **Sensitive data & safety:** API-key redaction in error bodies tested in `byok.rs:924`, `byok.rs:1059`, and `cli_runners.rs:657`.
- **Tests:** 39 test markers (`byok.rs` 9, `claude_stream.rs` 3, `cli_runners.rs` 2, `codex_app.rs` 2, `decision.rs` 3, `discovery.rs` 6, `engine.rs` 1, `readiness.rs` 2, `ril.rs` 1, `stream_parser.rs` 7; `tests/latency.rs` 2 [ignored], `tests/precompact_bench.rs` 1 [ignored]).

### 3.6 `buadive-app`

- **Role:** Pure Rust desktop application built with **Rune** (`rune`, `rune-kit`, `rune-theme-opencode`) + `tiny-skia` + `fontdue` + `keyframe` + native Win32 (NO Tauri, NO WebView2, NO egui).
- **Internal deps:** `buadive-agent`, `buadive-core`, `buadive-cursor`, `buadive-providers`, `buadive-uia`, `buadive-voice` (`Cargo.toml:19` — tightly coupled).
- **External deps:** `anyhow`, `arboard`, `base64`, `chrono`, `clap`, `fontdue`, `parking_lot`, `rune`, `rune-kit`, `rune-theme-opencode`, `serde`, `serde_json`, `tiny-skia`, `keyframe`, `tokio`, `tracing`, `tracing-subscriber`, `reqwest`, `ring = "0.17"`, `semver = "1"`, `sha2 = "0.10"`, `zip = { version = "6", default-features = false, features = ["deflate"] }`. Windows: `windows.workspace = true`; build deps: `image = "0.25"`, `winresource = "0.1"`.
- **Source files (22 `src/` files + `build.rs` + 2 integration tests):**
  - `Cargo.toml` (53), `build.rs` (22), `src/main.rs` (~947), `src/app_control.rs` (~80), `src/art.rs` (~62), `src/companion.rs` (~3760), `src/companion/accounts.rs` (~335), `src/confirm.rs` (~858), `src/connect.rs` (~156), `src/dependencies.rs` (~305), `src/install.rs` (~199), `src/instance.rs` (~40), `src/instance/macos.rs` (~54), `src/instance/windows.rs` (~60), `src/mcp.rs` (~457), `src/notch.rs` (~2026), `src/notch/macos.rs` (~392), `src/notch/windows.rs` (~704), `src/package.rs` (~8), `src/package/macos.rs` (~76), `src/package/windows.rs` (~125), `src/startup.rs` (~129), `src/updates.rs` (~612).
  - Integration tests: `tests/accounts.rs` (~93), `tests/readiness.rs` (~46).
- **Key public APIs & CLI (`main.rs`):**
  - Subcommands: `Gui { background }`, `Run`, `UiaDump`, `Providers`, `TestStt`, `TestMic`, `TestSuite`, `Arena`, `NetCheck`, `UiaHelper`, `SandboxWindow`, `Mcp { http }` (protocol `2024-11-05`, default `127.0.0.1:8787`), `Connect`, `ReleaseKeygen`, `SignRelease`, `Snap`.
  - `companion.rs`: `run_rune_companion`, settings tabs (`Model`, `Voice`, `Controls`, `Providers`, `Updates`), account picker (`companion/accounts.rs`).
  - `confirm.rs`: `request_human_confirmation`, `request_human_confirmation_live`, `classify_voice_approval` (Indonesian refusals win over English "yes" in `confirm.rs:873`).
  - `mcp.rs`: `run_stdio_server`, `run_http_server`.
  - `updates.rs`: Ed25519 signing/verification (`ring`), SHA-256 digest check, atomic swap & rollback.
  - `install.rs`: pinned voice pack download & staging verification.
- **Windows-specific code:**
  - `SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)` (`main.rs:179`); `GetDpiForWindow` (`confirm.rs:814`).
  - `FreeConsole` / `GetConsoleProcessList` (`main.rs:198-200`).
  - `notch/windows.rs`: `CreateWindowExW` (145), `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` (163), `RegisterHotKey`/`UnregisterHotKey` with `MOD_NOREPEAT` (170, 179, 306-329), `Shell_NotifyIconW` (243, 291), `RegisterWindowMessageW("TaskbarCreated")` (250), popup menu.
  - `confirm.rs`: native Win32 layered/custom GDI window (`CreateWindowExW`, `GetAsyncKeyState(VK_ESCAPE)`).
  - `startup.rs`: `RegSetValueExW` / `RegDeleteValueW`.
  - `instance/windows.rs`: named Win32 handle/event.
  - `package/windows.rs`: self-installer / `BUA-Dive-Setup.exe` replacement & relaunch.
- **Tests:** 43 test markers (`app_control.rs` 2 [1 ignored], `companion.rs` 2, `confirm.rs` 4, `connect.rs` 1, `dependencies.rs` 5, `install.rs` 3 [2 ignored], `instance.rs` 2, `mcp.rs` 1, `notch.rs` 6, `notch/macos.rs` 4, `notch/windows.rs` 2, `package/macos.rs` 1, `package/windows.rs` 1, `startup.rs` 1, `updates.rs` 5; `tests/accounts.rs` 2, `tests/readiness.rs` 1).

---

## 4. Nikki Current Architecture Baseline

### 4.1 Drivers (`nikki/agent/drivers/`)

| File | Size | Key Symbols & Role |
| --- | ---: | --- |
| `__init__.py` | 1,670 B | `BACKEND_ENV = "NIKKI_COMPUTER_BACKEND"`, `selected_backend()` (`"python"` default / `"native"`), `make_driver()`, `get_driver()`, `set_driver()`. |
| `base.py` | 2,842 B | `NotSupported(AgentError)`, `Observation`, `ComputerDriver(ABC)` with 18 `DRIVER_OPERATIONS`. |
| `windows.py` | 5,434 B | `WindowsDriver(ComputerDriver)` delegates to `nikki.agent.apps`, plus `adaptive_scene()` and `check_target()`. |
| `stubs.py` | 712 B | `LinuxDriver`, `MacOSDriver` (`available=False`). |
| `rust_ctl.py` | 46,223 B (1,180 lines) | `PROTOCOL_VERSION = "1"`, `PATH_ENV = "NIKKI_CTL_PATH"`, `default_sidecar_path()`, `_KillOnCloseJob`, `RustControlClient`, `RustControlDriver(ComputerDriver)`. Fails loudly — never silently falls back to Python. |

- **`RustControlDriver` implemented (P3-R1):** `ping`, `observe` (`screenshot=True` raises `NotSupported`), `list_windows`, `query_controls`, `query_focused`, `list_browser_tabs`, `activate_browser_tab`, `verify_target`, `invoke_control`, `toggle_control`, `select_control`, `expand_control`, `focus_control`, `scroll_control`, `type_into`, `cv_wait_transition`, `stop_release_inputs`, `shutdown`, `close`.
- **`RustControlDriver` explicitly `NotSupported`:** `focus`, `click_control`, `click_point`, `send_keys`, `hotkey`, `scroll`, `drag`, `move`, `wait`, `open_app`, `close_app`, `manage_window`, `screen_info`, `clipboard_read`, `clipboard_write`.

### 4.2 Core Control & Security Boundary (`nikki/agent/`)

- **`gateway.py` (383 lines):** Single per-action pipeline `run_action()` -> `resolve()` -> `authorize()` -> `inspect_target()` -> `policy.classify()` -> `_raise_only()` -> `window_guard` preflight -> `ApprovalBroker` -> `results.execute()` -> `results.complete()`.
- **`window_guard.py` (213 lines):** Blocks UAC/lock screen/security processes, admin tools, password managers, and private browsing (when `block_private=True`).
  > [!CAUTION]
  > **Verified critical bug at `nikki/agent/window_guard.py:190`:**
  > `if isinstance(target, Mapping) or hasattr(target, "title"):`
  > Because Python `str` has a `.title` method, ANY string target passed to `inspect_target_window()` (including from `gateway.py:249`) bypasses `WindowInfo` resolution and fails open (`SensitiveStatus(sensitive=False, blocked=False)`).
- **`approvals.py` (470 lines):** `ApprovalBroker` with 120s TTL (`APPROVAL_TTL_S`), action-hash binding, `mask_value()` / `mask_details()`, single-use `consume()`, `high`-tier requires `via in ("voice", "dialog")`, auto-revoke listener.
- **`danger.py` (39 lines):** `is_clickable()`, `danger_reasons()`, `is_danger()`.
- **`results.py` (184 lines):** `Status`, `Receipt`, `execute()`, `complete()`, marks `DESKTOP_EFFECTS` failures as `UNVERIFIED` / `unknown_delivery`.
- **`schemas.py` (155 lines):** `TaskStatus` state machine + `TRANSITIONS`, `ActionClass`, `COMMITTING`, `DESKTOP_EFFECTS`, `Verdict`, `ActionRequest`, `AgentAction`, `PlanStep`, `DesktopObservation`, `PolicyDecision`, `ToolOutcome`, `Verification`.

### 4.3 Existing Native Sidecar (`native/nikki-ctl/`)

- **`Cargo.toml` (38 lines):** Edition `2024`, `license = "MIT"`, local path deps on `buadive-core`, `buadive-uia`, `buadive-cursor`; `windows = "0.58"`, `windows-core = "0.58"`, `tokio = "1.43"`, `serde`, `serde_json`, `anyhow`. Release profile: `opt-level = 3`, `lto = "thin"`, `codegen-units = 1`, `strip = "symbols"`.
- **Source files:** `src/main.rs` (963 lines), `src/protocol.rs` (2,114 lines), `src/tabs.rs` (30,048 B).
- **Protocol:** Strict JSON-lines v1 over stdin/stdout (64 KiB max line). Fast-path ops: `ping`, `stop_release_inputs`, `shutdown`. UIA/CV ops with `cancel_gen` + timeouts. Pre-action `verify_target_before_action()` before all 6 P3-R1 pattern actions. Zero raw UI `value` keys emitted. `emergency_release_all_inputs()` called on `stop_release_inputs`, `shutdown`, and stdin EOF.
- **Packaging (`packaging/nikki.spec:110-112`):** Bundles `native/nikki-ctl/target/release/nikki-ctl.exe` only if the file exists.

### 4.4 Prior Phase 1–3 & Step 0 Status vs Actual Source

- **Completed:** Phase 1 (sidecar POC), Phase 2 (driver/adapter/gateway/browser wiring), **P3-R1** (6 UIA pattern actions).
- **NOT started:** **P3-R2** (native mouse/keyboard), P3-R3..R7.
- **Step 0.2 live desktop validation:** **INCOMPLETE** — Tests B, D, F pass; Test A fails (`RustControlDriver.focus()` raises `NotSupported`, `query_focused()` returned `null`); Tests C & E hit the still-present `window_guard.py:190` `str.title` bug.
- **Nikki top-level packages:** `agent`, `ai`, `api`, `assets`, `automation`, `avatar`, `companion`, `core`, `interaction`, `mind`, `perception`, `ui`.
