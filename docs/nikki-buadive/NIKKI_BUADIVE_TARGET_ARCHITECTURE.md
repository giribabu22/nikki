# Nikki + BUADive Target Architecture

> **Status:** Read-only architecture deliverable (no code modified).  
> **Baseline:** Nikki HEAD `8b19adf191e0662d2a992f91cbb9dc1b70c9b977` (with Phase 1–3 / P3-R1 and Step 0 changes in working tree) · BUADive HEAD `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d` (`v4.0.0`, Edition 2024).  
> **Excluded crate:** `buadive-voice` is intentionally excluded (Nikki owns voice, personality, and wake/STT/TTS).

---

## 1. Integration Architecture Overview

Nikki **reuses and extends** its existing Rust sidecar `native/nikki-ctl` (`nikki-ctl.exe`) instead of spawning a second sidecar or embedding BUADive's agent loop, provider manager, or desktop app.

- **Reused BUADive crates (local path deps in `native/nikki-ctl/Cargo.toml`):**
  - `buadive-core` — shared config/types, `SteeringHub` cancellation epoch, `TraceStore`, `AppNotesStore`, `NetworkMonitor` (leaf crate; no platform deps).
  - `buadive-uia` — dedicated-thread Windows COM UIA engine (`UiaEngine`), Chromium/Electron wake (`WM_GETOBJECT`), out-of-process `helper.rs` with `KillOnCloseJob`, `SetWinEventHook` watcher (active only during `active_task`), protected-field redaction (`val="[PROTECTED]"`), `verify_live_target`.
  - `buadive-cursor` — Windows `SendInput` engine with global `HELD_KEYS`/`HELD_BUTTONS` + `emergency_release_all_inputs()` + `ModifierReleaseGuard`/`MouseButtonReleaseGuard`, `CONFIRM_DIALOG_HWND` blocking, GDI/`PrintWindow`/`BitBlt` screenshots + Set-of-Mark (`som.rs`), `WDA_EXCLUDEFROMCAPTURE` click-through overlay, `cv_watch.rs` 96×54 tile dirty-mask transitions, DPI-aware `lens/windows.rs`, `apps/windows.rs`, `clipboard/windows.rs`.
- **Explicitly NOT embedded in Nikki:**
  - `buadive-agent` — duplicate autonomous planning/execution loop (`harness.rs`, `executor.rs`, `agenda.rs`), coupled to `buadive-voice` in `arena.rs`, `dive4_tests.rs`, and `examples/dive4_fixture_bench.rs`.
  - `buadive-providers` — duplicate LLM/ACP/CLI/BYOK provider management (`ProviderEngine`, `acp.rs`, `byok.rs`, `claude_stream.rs`, `codex_app.rs`, `cli_runners.rs`).
  - `buadive-app` — duplicate desktop UI built on Rune (`rune`, `rune-kit`, `rune-theme-opencode`) + `tiny-skia` + native Win32 notch/tray/updater, tightly coupled to `buadive-voice` (`main.rs`, `app_control.rs`, `companion.rs`, `confirm.rs`, `install.rs`, `notch.rs`).
  - `buadive-voice` — excluded per scope; Nikki retains voice ownership.

---

## 2. System Boundary Diagram

```mermaid
flowchart TD
    subgraph Nikki["Nikki (Python — Authoritative Control Plane)"]
        Planner["Planner / Memory / Voice / Personality"]
        Gateway["Gateway (nikki/agent/gateway.py)<br/>Single per-action pipeline"]
        Broker["ApprovalBroker (nikki/agent/approvals.py)<br/>120s TTL · action-hash · single-use consume()"]
        Guard["Window Guard (nikki/agent/window_guard.py)<br/>UAC · Admin · Password Mgr · Private Browser"]
        Results["Results & Verification (nikki/agent/results.py)<br/>UNVERIFIED on desktop failure · redaction"]
        Driver["RustControlDriver (nikki/agent/drivers/rust_ctl.py)<br/>NIKKI_COMPUTER_BACKEND=native | python"]
    end

    subgraph IPC["Stdio JSON-lines IPC v1 (64 KiB max line)"]
        Fast["Fast-path: ping · stop_release_inputs · shutdown"]
        Ops["UIA/CV/Input ops (cancel_gen + timeouts)"]
    end

    subgraph Sidecar["native/nikki-ctl (nikki-ctl.exe · 1.19 MiB release)"]
        Main["src/main.rs · src/protocol.rs · src/tabs.rs<br/>verify_target_before_action() · zero raw value"]
        Core["buadive-core<br/>SteeringHub · types · notes"]
        UIA["buadive-uia<br/>UiaEngine (COM thread) · watcher · redaction"]
        Cursor["buadive-cursor<br/>SendInput · emergency_release_all_inputs() · cv_watch"]
    end

    subgraph Excluded["NOT Embedded (Excluded Crates)"]
        Agent["buadive-agent (duplicate loop)"]
        Providers["buadive-providers (duplicate LLM manager)"]
        App["buadive-app (Rune desktop app)"]
        Voice["buadive-voice (excluded)"]
    end

    Planner --> Gateway
    Gateway --> Guard
    Gateway --> Broker
    Gateway --> Driver
    Driver --> Results
    Driver <--> Fast
    Driver <--> Ops
    Fast <--> Main
    Ops <--> Main
    Main --> Core
    Main --> UIA
    Main --> Cursor

    style Excluded fill:#f5f5f5,stroke:#999,stroke-dasharray: 5 5
```

---

## 3. Architecture Requirements Verification

| Requirement | How Target Architecture Satisfies It |
| --- | --- |
| **Nikki remains planner** | All planning, memory, voice, and personality stay in Python (`nikki/agent/`, `nikki/mind/`, `nikki/interaction/`, `nikki/companion/`). `buadive-agent` is not embedded. |
| **Gateway security boundary** | `gateway.py:run_action()` remains the single per-action path: `resolve()` → `authorize()` → `inspect_target()` → `policy.classify()` → `_raise_only()` → `window_guard` preflight → `ApprovalBroker` → `results.execute()` → `results.complete()`. |
| **ApprovalBroker authoritative** | `approvals.py` enforces 120s TTL (`APPROVAL_TTL_S`), action-hash binding (`adapter`, `tool`, `args`, `origin`, `element_fingerprint`), single-use `consume()`, `high`-tier `via in ("voice", "dialog")`, and revoke hooks. No Rust confirmation popup (`buadive-app/src/confirm.rs`) is used. |
| **Window Guard protects every action** | `window_guard.py` runs in Gateway preflight for every action. **Prerequisite fix:** `window_guard.py:190` (`hasattr(target, "title")`) must be fixed before any P3-R2 action runs so string targets cannot fail open. |
| **Cancellation / timeout propagation** | Python passes cancellation via fast-path `stop_release_inputs` and `cancel_gen` epoch matching `SteeringHub::request_cancel()`. UIA calls use bounded `oneshot` timeouts (1.0s–4.5s; modal-safe invoke 450ms); `UiaHelper` uses `UIA_HELPER_TIMEOUT = 1500ms`. |
| **Accurate action outcomes** | `results.py` marks `DESKTOP_EFFECTS` execution failures as `UNVERIFIED` / `unknown_delivery`. `RustControlDriver` fails loudly on missing binary, crash, timeout, or malformed JSON — never silently falling back to Python. `format_verified_pattern_result()` fails closed with `pattern_unavailable`. |
| **No duplicate execution loops** | `buadive-agent` is not linked into `nikki-ctl`. |
| **No duplicate provider management** | `buadive-providers` is not linked into `nikki-ctl`. |
| **No duplicate desktop apps** | `buadive-app` (Rune UI/notch/tray/updater) is not linked into `nikki-ctl`. |
| **No duplicate background processes** | Only one `nikki-ctl.exe` sidecar per Nikki session, owned by `RustControlClient` and bound to Win32 `_KillOnCloseJob` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`). `buadive-uia` `SetWinEventHook` runs only while `active_task` is true. |

---

## 4. Python-to-Rust IPC Protocol Design (v1 Extension)

`native/nikki-ctl` uses strict **JSON-lines over stdio** (`PROTOCOL_VERSION = "1"`, 64 KiB max line length), managed by `RustControlClient` in `nikki/agent/drivers/rust_ctl.py`.

### Channel & Dispatch Rules
- **Fast-path commands** (never blocked behind UIA COM work):
  - `ping` — health/version probe.
  - `stop_release_inputs` — bumps cancellation epoch (`cancel_gen`), invokes `emergency_release_all_inputs()`, aborts in-flight work.
  - `shutdown` — releases all held inputs, unhooks watchers, exits cleanly.
- **Standard commands (P3-R1, implemented):**
  - Observation/discovery: `observe`, `list_windows`, `query_controls`, `query_focused`, `list_browser_tabs`, `activate_browser_tab`, `verify_target`, `cv_wait_transition`.
  - Pre-action verified UIA patterns: `invoke_control`, `set_value`, `toggle`, `select`, `expand`, `focus`, `scroll` (all gated by `verify_target_before_action()`).
- **Planned P3-R2..R4 commands (NOT yet implemented; currently raise `NotSupported` in `RustControlDriver`):**
  - P3-R2 native input: `click_control`, `click_point`, `send_keys`, `hotkey`, `drag`, `move`, `scroll` (wheel).
  - P3-R3/R4 desktop helpers: `open_app`, `close_app`, `manage_window`, `screen_info`, `clipboard_read`, `clipboard_write`, `wait`, screenshot (`observe(screenshot=True)`).
- **Cancellation epoch & timeouts:**
  - Every cancellable request carries `cancel_gen`; stale responses or queued commands from an earlier epoch are rejected.
  - Per-request timeouts are enforced both in Python (`RustControlClient`) and in Rust (`UiaEngine` `oneshot` timeouts).
- **Structured error codes:**
  - Existing fail-closed codes include `pattern_unavailable`, `ProtectedField`, `StaleTarget`, and explicit UIPI errors when `SendInput == 0`.
  - Any malformed JSON, non-zero exit, or timeout surfaces as a structured error — never silent fallback to `WindowsDriver`.

---

## 5. Security Architecture (10 Required Checks)

| # | Check | Mechanism & Current Gap |
| --- | --- | --- |
| 1 | **No Gateway bypass** | All native driver calls originate from `gateway.py:run_action()`. `RustControlDriver` exposes no alternate public server/HTTP endpoint (`buadive-app/src/mcp.rs` is excluded). |
| 2 | **No ApprovalBroker bypass** | `ApprovalBroker` validates TTL (120s), action hash, single-use `consume()`, and `high`-tier confirmation (`via in ("voice", "dialog")`) before calling `results.execute()`. |
| 3 | **No Window Guard bypass** | **CRITICAL BUG (must fix first):** `nikki/agent/window_guard.py:190` uses `hasattr(target, "title")`, which is always `True` for Python `str` (`str.title`). Any string target passed from `gateway.py:249` fails open (`sensitive=False, blocked=False`). Fix by removing the `hasattr(target, "title")` branch or checking `WindowInfo`/non-`str` explicitly, plus unit tests. |
| 4 | **Private browser protection** | `window_guard.py` blocks private browsing when `block_private=True`. `buadive-uia` also supports `UiSnapshot::is_excluded_window`. |
| 5 | **Password manager protection** | `window_guard.py` blocks `1password`, `bitwarden`, `keepass`, etc. |
| 6 | **UAC / credential-dialog protection** | `window_guard.py` blocks UAC/lock screen/security processes and admin tools (`taskmgr`, `regedit`, `mmc`, `secpol`, `gpedit`). `buadive-cursor` also surfaces explicit UIPI errors when `SendInput == 0`. |
| 7 | **Safe input release** | `buadive-cursor/src/input/windows.rs` maintains global `HELD_KEYS`/`HELD_BUTTONS`, `ModifierReleaseGuard`, `MouseButtonReleaseGuard`, and `emergency_release_all_inputs()` — called on `stop_release_inputs`, `shutdown`, cancel, drop, focus loss, and stdin EOF. |
| 8 | **Process lifecycle safety** | `RustControlClient` attaches `nikki-ctl.exe` to `_KillOnCloseJob` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`). `buadive-uia/src/helper.rs` likewise attaches `UiaHelper` to a `KillOnCloseJob`. Stdin EOF triggers `emergency_release_all_inputs()` and clean exit. |
| 9 | **No sensitive UI value exposure** | `buadive-uia` redacts password fields to `val="[PROTECTED]"` (`types.rs`, `engine/windows.rs`). `native/nikki-ctl` emits **zero raw `value` keys** on stdout. `results.py` redacts evidence, and `approvals.py` uses `mask_value()` / `mask_details()`. |
| 10 | **No unsafe execution of untrusted provider output** | Nikki's Python Gateway/policy validates every `ActionRequest` before dispatch. `buadive-providers` (and its `StreamingActionParser`/`RilStreamParser`) are not embedded; `buadive-core` `app_notes.rs` strips prompt-injection lines via `sanitize_note_line`. |

---

## 6. Performance & Footprint Analysis

> Values marked **Measured** come directly from the read-only audit; values marked **Estimated** require post-implementation benchmarking.

| Metric | Value | Status |
| --- | --- | --- |
| **Rust release binary size** | `1,243,648` B (`1.19 MiB`) for `native/nikki-ctl/target/release/nikki-ctl.exe` (2026-12-28; note `PHASE3_IMPLEMENTATION_REPORT.md` cited an older `1,145,856` B build) | **Measured** |
| **Debug binary** | Not present | **Measured** |
| **Rust dependency graph** | `165` packages in `native/nikki-ctl/Cargo.lock` | **Measured** |
| **Python dependencies** | `31` non-comment entries in `requirements.txt` (0 added for native sidecar) | **Measured** |
| **Additional RAM** | ~5–15 MiB baseline RSS for `nikki-ctl.exe` (COM UIA thread + tokio runtime; higher briefly during GDI screenshot/CV capture) | **Estimated** |
| **Additional CPU** | Near 0% idle (`SetWinEventHook` active only during `active_task`; no polling loop when idle) | **Estimated** |
| **Cold build time** | Clean release build of `nikki-ctl` with `lto = "thin"`, `codegen-units = 1` (exact duration not measured in read-only audit) | **Estimated** |
| **Startup overhead** | Single Win32 process spawn + `ping` handshake (< 50–150 ms typical) | **Estimated** |
| **IPC latency** | Local stdio JSON-lines round-trip (< 1–2 ms typical; UIA ops bounded by 1.0s–4.5s `oneshot` timeouts) | **Estimated** |
| **Background process count** | `1` (`nikki-ctl.exe`), plus optional transient `UiaHelper` only if invoked; `0` extra daemons or servers | **Measured** |
| **Duplicate functionality avoided** | No `buadive-agent` loop, no `buadive-providers` LLM stack, no `buadive-app` Rune UI/notch/updater, no `buadive-voice` stack | **Measured** |
| **Optional deps / Docker** | **Zero Docker requirement**; `packaging/nikki.spec:110-112` bundles `nikki-ctl.exe` only if the release binary exists | **Measured** |
