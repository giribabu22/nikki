# Nikki Native Automation Integration Roadmap

> **Document Scope:** Separate roadmap under `docs/nikki-native-automation/`. Does **not** overwrite or replace [`docs/nikki-phase-7/`](../nikki-phase-7/) (release readiness, signing, and deployment).
> **Architectural Constraint:** Keep Nikki's existing Python AI, memory, voice, personality, `Gateway`, `ApprovalBroker`, and `WindowGuard` unchanged. Replace `external/BUADive` dependencies with clean-room, Nikki-owned MIT Rust implementations without copy-pasting BUADive source code.
> **Baseline Git Ref:** Branch `ci/p6-install-test`, `HEAD` `c72a5ca150f5068951ef992e9043581b6989b93a` (note: prior baseline report `NIKKI_BUADIVE_TARGET_ARCHITECTURE.md:4` cited an earlier HEAD `8b19adf191e0662d2a992f91cbb9dc1b70c9b977`).
> **Status:** v2.0 (Phases 1–10 complete — clean-room MIT workspace verified, zero `buadive-*` linked; see [`PHASE8_RELIABILITY_SECURITY_REPORT.md`](PHASE8_RELIABILITY_SECURITY_REPORT.md), [`PHASE9_LIVE_WINDOWS_REPORT.md`](PHASE9_LIVE_WINDOWS_REPORT.md), and [`PHASE10_PRODUCTION_READINESS_REPORT.md`](PHASE10_PRODUCTION_READINESS_REPORT.md)).

---

## 1. Status Legend & Prior Verified Baseline

| Symbol | Meaning |
| --- | --- |
| `VERIFIED (BUADive-backed)` | Exists and passed tests/live validation today, but currently links `external/BUADive/crates/{buadive-core,buadive-cursor,buadive-uia}` (`native/nikki-ctl/Cargo.toml:19-21`). Must be migrated to clean-room Nikki-owned Rust before Phase 7 closes. |
| `COMPLETE (Pending Verify)` | Phase 1 docs drafted and pending independent read-only `@verifier` sign-off. |
| `PENDING` | Not yet implemented clean-room. |
| `BLOCKED (Decision)` | Requires explicit user decision before destructive or licensing-sensitive changes. |

### Verified Prior Baseline (Reused as Behavioral & Security Contract)

From [`docs/nikki-buadive/NIKKI_BUADIVE_TARGET_ARCHITECTURE.md`](../nikki-buadive/NIKKI_BUADIVE_TARGET_ARCHITECTURE.md), [`docs/nikki-buadive/SECURITY_REMEDIATION_REPORT.md`](../nikki-buadive/SECURITY_REMEDIATION_REPORT.md), and [`docs/nikki-buadive/LIVE_WINDOWS_VALIDATION_REPORT.md`](../nikki-buadive/LIVE_WINDOWS_VALIDATION_REPORT.md), reconciled against the current working tree:

- **Security remediation:** `APPROVED` — **14 / 14** findings (`F-01`–`F-14`, 7 High / 7 Medium) independently verified `PASS` (`SECURITY_REMEDIATION_REPORT.md:5, 169-173`). Deferred: `F-15` (Low, clipboard policy under strict approval at `nikki/agent/policy.py:792-795`), `F-16` (Low, byte-vs-char stdout limit at `nikki/agent/drivers/rust_ctl.py:691`, tracked as `G-05`), `F-17` (Info, 2,804 tracked `native/nikki-ctl/target/` files — deletions already staged).
- **Rust baseline (BUADive-backed):** `cargo test --offline` passed `40/40` in security remediation (`SECURITY_REMEDIATION_REPORT.md:14`) and `41/41` after live Bug #1 fix (`LIVE_WINDOWS_VALIDATION_REPORT.md:72`). Current on-disk `native/nikki-ctl/target/release/nikki-ctl.exe` is `1,897,472` B (`2026-12-29T05:12:14Z`, newer than the `1,886,720` B build validated in `LIVE_WINDOWS_VALIDATION_REPORT.md:16`) — must be rebuilt clean-room before packaging.
- **BUADive surface quantified:** **26 directly named symbols** (`0` `buadive_core`, `12` `buadive_uia`, `14` `buadive_cursor`) + **3 indirect types** (`UiLayer`, `InstalledApp`, `FrameDelta`) + 15 `UiaEngine` methods (`RUST_REPLACEMENT_SPEC.md:13-21`).
- **Python baseline:** `ruff check nikki tests` clean; `test_security_remediation_py.py` `34/34`; targeted security suites `748 passed, 9 failed, 2 deselected` (pre-existing `screen_inspection=False`); full applicable suite `9,478 passed, 70 failed, 25 skipped, 2 deselected, 3 xfailed` (`SECURITY_REMEDIATION_REPORT.md:17-21, 146-150`).
- **Live Windows validation (opt-in `NIKKI_COMPUTER_BACKEND=native`):** 10/10 validation bots `PASS`, `test_live_nikki_ctl_*` `2/2` `PASS` (`4.26s`), and 13/13 "Project Aurora" chained E2E workflow `PASS` (`14s`). Warm `ping`: `0.11–0.35 ms`; `list_windows`: `4.20–5.21 ms`; Calculator `observe`: `44.97–81.85 ms`; `PrintWindow` JPEG screenshot: `76.92–88.09 ms`; RSS: `12.40–12.41 MB` (`LIVE_WINDOWS_VALIDATION_REPORT.md:27-57, 99-107`).
- **Current working-tree updates (superseding older notes):**
  - Default backend remains `"python"`; `reset_driver()` exists at `nikki/agent/drivers/__init__.py:58-68`.
  - `NIKKI_COMPUTER_BACKEND` and `NIKKI_CTL_PATH` are registered at `nikki/core/settings.py:231-234`.
  - `packaging/nikki.spec:110-114` now gates bundling behind `NIKKI_BUNDLE_CTL=1` (unstaged working-tree diff).
  - `native/nikki-ctl/src/agent_bridge.rs` is no longer present in `native/nikki-ctl/src/` or `git status --short -- native/nikki-ctl/src`.
- **Known non-code blockers for public redistribution:** Missing upstream BUADive MIT `LICENSE` file; all 6 `buadive-*` crates have `license = ""`; untracked `native/crates/buadive-*` (151 files, 34 extra files, no workspace `Cargo.toml`, no `LICENSE`); 2,804 tracked `native/nikki-ctl/target/` deletions staged alongside 29 non-target staged entries while `.gitignore:65` is unstaged (`LICENSE_AND_DEPENDENCY_AUDIT.md:10-18, 267-293`).

---

## 2. Roadmap Overview (Phases 1–10)

| Phase | Title | Status | Primary Goal |
| --- | --- | --- | --- |
| **Phase 1** | Architecture & Capability Audit | `PASS` | Independently verified 5/5 audit docs (#16): 26 direct + 3 indirect BUADive symbols, `G-01`–`G-10`, old 165-pkg `Cargo.lock`, `native/crates/` diff (`151` vs `142`). See [`NIKKI_COMPLETE_ARCHITECTURE_AUDIT.md`](NIKKI_COMPLETE_ARCHITECTURE_AUDIT.md). |
| **Phase 2** | Clean-Room UI Automation (`nikki-uia`) | `PASS` | Standalone MIT crate (`native/crates/nikki-uia`); `ValuePattern`-before-`SetFocus` fix, secret-token `verify_live_target`, modal-safe invoke. **`14/14` Rust tests pass** (`0` warnings; #29). |
| **Phase 3** | Clean-Room Desktop Control (`nikki-desktop`) | `PASS` | Standalone MIT crate (`native/crates/nikki-desktop`, `0` `arboard`/`clipboard-win`); unified `InputTracker`, Win32 RAII clipboard, restricted `AppCatalog`. **`12/12` Rust tests pass** (`0` warnings; #28). |
| **Phase 4** | Browser Tab & Accessibility Control (`nikki-browser`) | `PASS` | Standalone MIT crate (`native/crates/nikki-browser`); exact stem allowlist, sensitive filter, `wake_chromium_accessibility`. **`9/9` Rust tests pass** (`0` warnings; #27). |
| **Phase 5** | Visual Perception, Luma & CV (`nikki-vision`) | `PASS` | Pure-Rust MIT crate (`native/crates/nikki-vision`, `0` `windows`/`image`/`base64`); `CV_W=96`/`CV_H=54`, 48-tile `dirty_mask`, `TransitionDetector`, `CropFrameMeta`. **`14/14` Rust tests pass** (`0` warnings; #30). |
| **Phase 6** | Unified Execution & Cross-Driver Parity | `PASS` | Fixed `G-01`, `G-02`, `G-04`–`G-10` across `user_browser.py`, `task_runner.py`, `control.py`, `verifier.py`, `rust_ctl.py`, `adapters.py`, `results.py`. `ruff` clean; **`156` + `72` post-fix Python tests pass** (#31, #36). (`G-03` deferred for wire compat.) |
| **Phase 7** | BUADive Removal, Licensing & Clean Build | `PASS` | Unified MIT `native/Cargo.toml` + `native/Cargo.lock` (`61` total / `54` Windows pkgs, **`0` `buadive-*`/`arboard`/`clipboard-win`**); **`91/91` workspace tests pass**, Clippy **`0` errors / `0` code warnings**; `native/target/release/nikki-ctl.exe` **`1,594,368` B (-16.0%, SHA-256 `377B8AAA...`)**; legacy `buadive-*`, `external/BUADive/`, `native/nikki-ctl/{Cargo.lock,target}` deleted & `native/target/` added to `.gitignore`. |
| **Phase 8** | Reliability, Error Recovery & Security Hardening | `PASS` | Fixed 3 audit defects (`default_sidecar_path`, `sync_user_browser`, `nikki.spec`). **`449` initial + `111` post-fix Python tests pass** (`451` total incl. 2 new regressions); `F-01`–`F-14` & `F-16` **PASS**; `F-15` (Low) open. See [`PHASE8_RELIABILITY_SECURITY_REPORT.md`](PHASE8_RELIABILITY_SECURITY_REPORT.md). |
| **Phase 9** | Live Windows End-to-End Validation | `PASS` | Live pytest smoke **`2/2` (`3.59s`)**; warm ping p50 `0.20–0.22 ms`, peak RSS **`11.39 MB`**, **`0` orphans**. Unsandboxed interactive Windows 11 re-run verified Calc `12+34=46` + 5 window actions, Paint JPEG (`9,432–9,520` B), Notepad typing, Explorer (`60` elements), mid-wait CV cancel (`0.28–0.39 ms`), privacy blocking, and force-kill recovery (`14/14` Run 1; `13/14` Runs 2–3 on rebuilt binary). See [`PHASE9_LIVE_WINDOWS_REPORT.md`](PHASE9_LIVE_WINDOWS_REPORT.md). |
| **Phase 10** | Production Readiness Sign-Off & Docs Sync | `PASS` | **Opt-in local: GO · Public binary: CONDITIONAL NO-GO (signing/notices/commit gates) · Default flip: NO-GO (keep `"python"`).** Rollback guide, user-only actions, and evidence matrix finalized. See [`PHASE10_PRODUCTION_READINESS_REPORT.md`](PHASE10_PRODUCTION_READINESS_REPORT.md). |

---

## 3. Detailed Phase Breakdown

### Phase 1 — Architecture & Capability Audit
- **Status:** `COMPLETE (Pending Verify)`
- **Entry Criteria:** Read-only access to Nikki repo, `external/BUADive/`, `native/crates/`, and prior `docs/nikki-buadive/` reports.
- **Deliverables (all under `docs/nikki-native-automation/`):**
  1. `NIKKI_NATIVE_AUTOMATION_ROADMAP.md` (this file)
  2. `RUST_REPLACEMENT_SPEC.md` (exact 26 direct + 3 indirect symbols, 151-vs-142 `native/crates/` diff, clean-room traits)
  3. `PYTHON_INTERFACE_MAP.md` (18 `ComputerDriver` ops, Gateway flow, 19-op IPC v1 contract, `G-01`–`G-10`)
  4. `LICENSE_AND_DEPENDENCY_AUDIT.md` (BUADive license gaps, 165-package `Cargo.lock` audit, clean-room deps, Phase 7 checklist)
  5. `NIKKI_COMPLETE_ARCHITECTURE_AUDIT.md` (synthesis, harmonized architecture diagram, Phase 2 kickoff plan, open user decisions)
- **Exit Criteria:**
  - Independent read-only `@verifier` verifies all 5 documents against actual source code (`path:line` accuracy, zero unverified claims, zero edits outside `docs/nikki-native-automation/`).
  - User resolves Phase 1 open decisions listed in [`NIKKI_COMPLETE_ARCHITECTURE_AUDIT.md` §9](NIKKI_COMPLETE_ARCHITECTURE_AUDIT.md).

### Phase 2 — Clean-Room UI Automation (`nikki-uia`)
- **Status:** `PENDING` *(behavioral contract verified via BUADive-backed baseline)*
- **Entry Criteria:** Phase 1 `APPROVED`; clean-room crate layout confirmed (`native/Cargo.toml` with `license = "MIT"`, `thiserror` in libs, `anyhow` in bin).
- **File-Level Tasks:**
  - Add `native/Cargo.toml` workspace and `native/crates/nikki-uia/{Cargo.toml,src/{lib.rs,types.rs,windows.rs,stub.rs}}` (minimal `windows = "0.58"` features; no `buadive-*`).
  - Implement dedicated `COINIT_MULTITHREADED` OS worker thread with `ComGuard` (`Drop -> CoUninitialize()`) declared **last**, bounded `tokio::sync::oneshot` replies (2,500 ms default).
  - Implement `window_info_from_hwnd` (`SendMessageTimeoutW(..., SMTO_ABORTIFHUNG, 30, ...)` + `QueryFullProcessImageNameW`), `enumerate_visible_windows`, UWP `ApplicationFrameHost -> CoreWindow` unwrapping (`win32_windows.py:139-165`), `verify_live_target` with **full secret-token predicate across both `Name` and `AutomationId`**, and modal-safe `invoke` (450 ms timeout).
  - **Fix BUADive defect:** In `set_value`, acquire `IUIAutomationValuePattern` **before** calling `SetFocus()` (`RUST_REPLACEMENT_SPEC.md` §2.6.1).
  - Evaluate definite state inspection/mutation (`ToggleState`, `IsSelected`, `ExpandCollapseState`) to unblock `app_click(desired_state=...)` (`adapters.py:667-673`) and configurable `max_nodes` on `observe` (`rust_ctl.py:934`).
  - Re-wire `native/nikki-ctl/src/{main.rs,protocol.rs}` to consume `nikki_uia::*`.
- **Test Gates:**
  - Pure-Rust tests for `Rect`, `UiAction::short_tag`, `UiLayer::tag`, `verify_live_target` (offscreen, disabled, role morph, destructive label, `>64px` drift, secret `Name`/`AutomationId`).
  - Mock `set_value` proving `ValuePattern` unavailable returns `used_pattern: false` with zero `SetFocus()` calls.
  - Bounded modal `invoke` timeout test + pre/post screenshot password scan (`F-10`).
  - Windows integration test: `UiaEngine::start()` + `list_windows()` + `observe` on Notepad.
- **Exit Criteria:** `native/nikki-ctl` compiles and passes UIA tests with `nikki-uia` replacing all `buadive_uia` engine/type symbols (except `tabs.rs` helpers moved in Phase 4).
- **Risks & Mitigations:** COM deadlocks → dedicated thread + `ComGuard` last + `oneshot` timeouts + modal-safe invoke; secret leakage → default-deny redaction on `IsPassword` and secret tokens across `Name`/`AutomationId`.

### Phase 3 — Clean-Room Desktop Control (`nikki-desktop`)
- **Status:** `PENDING` *(behavioral contract verified via BUADive-backed baseline)*
- **Entry Criteria:** Phase 2 exit criteria passed (or parallelizable once trait boundaries freeze).
- **File-Level Tasks:**
  - Add `native/crates/nikki-desktop/{Cargo.toml,src/{lib.rs,input_tracker.rs,input.rs,clipboard.rs,apps.rs,stub.rs}}`.
  - Implement **unified `InputTracker`** registering **every** key-down / mouse-down (including `native_actions.rs`) so `held_inputs_count()` and `emergency_release_all_inputs()` cover 100% of synthetic inputs (`RUST_REPLACEMENT_SPEC.md` §2.6.3).
  - Implement `focus_window_by_hwnd` (review/omit `ASFW_ANY`), `manage_window_hwnd`, `type_unicode_text`, direct Win32 `CF_UNICODETEXT` RAII clipboard with owner/sequence checks (dropping `arboard`, `clipboard-win`, `error-code`, `windows-sys@0.61.2`), and restricted `AppCatalog` (no arbitrary `ShellExecute`/URI/`shell:`/`ms-`/incognito fallbacks).
  - Retain Nikki's remediated `native/nikki-ctl/src/native_actions.rs` (`F-01`, `F-02`, `F-05`, `F-07`, `action_requires_foreground()`).
  - **Fix `G-03`:** Decouple `launch`, `screen_info`, and `clipboard_*` from requiring a foreground `hwnd`/`pid` (`rust_ctl.py:1212-1248, 1368-1388, 1443-1447`, `main.rs:881-884`).
  - **Fix `G-02`:** Provide structured post-action observation/verification evidence for `DESKTOP_EFFECTS` so `Verifier._local_adapter()` (`verifier.py:319-336`, specifically `:333-336`) no longer forces `TaskRunner` (`task_runner.py:2656-2666`) to halt after one native action.
  - Add `"middle"` mouse button support (parity with `policy.py:384`, `rust_ctl.py:347-348`, `native_actions.rs:41`) and per-monitor DPI specs in `screen_info`.
  - Re-wire `native/nikki-ctl/src/{main.rs,native_actions.rs}` off `buadive_cursor` input/clipboard/apps and drop `buadive_core`.
- **Test Gates:**
  - `InputTracker` tests: nested press/release, extended flags (`VK_LWIN`/`VK_RWIN`), panic/error unwind to `(0, 0)`, LIFO `emergency_release_all_inputs()`.
  - Clipboard tests: owner mismatch, sequence race, `NonText` safety, `max_chars` truncation.
  - `AppCatalog` test rejecting arbitrary URI/`shell:`/`ms-` targets; `.lnk` parser + launch blocklist tests (`F-01`).
  - `type_unicode_text` encoding test (ASCII, `\n`, `\t`, BMP + surrogate-pair emoji).
  - Regression test verifying `G-02` multi-step `native_action` sequence completes cleanly in `TaskRunner` and `G-03` `screen_info`/`launch` work without an unblocked foreground window.
- **Exit Criteria:** Zero `buadive_cursor` input/window/app/clipboard and zero `buadive_core` imports in `native/nikki-ctl`.
- **Risks & Mitigations:** Stuck modifiers on cancel/panic/EOF → unified `InputTracker` + RAII guards + fast-path `stop_release_inputs`; mid-hotkey `VK_LWIN` release opening Start menu → mitigation tracked for Phase 8.

### Phase 4 — Browser Tab & Accessibility Control
- **Status:** `PENDING` *(security guards `F-11` already implemented in `native/nikki-ctl/src/tabs.rs`)*
- **Entry Criteria:** Phase 2 (`nikki-uia`) and Phase 3 (`nikki-desktop`) stable.
- **File-Level Tasks:**
  - Add `native/crates/nikki-uia/src/{chromium.rs,tabs.rs}` (`wake_chromium_accessibility`, `score_browser_tab_match`).
  - Re-wire `native/nikki-ctl/src/tabs.rs` completely off `buadive_uia` while keeping depth/visit/tab caps (`18`/`320`/`48`), `RuntimeId` cycle guard, exact browser stem allowlist, sensitive-tab filtering, and live activation re-checks (`F-11`).
  - **Fix `G-01`:** Update `nikki/agent/task_runner.py:2847` so `NIKKI_USER_BROWSER=uia` registers `UserBrowserAdapter` on `shared()` (currently gated on `user_browser.enabled()` which checks `mode() == "extension"` at `user_browser.py:104-106`).
  - Keep strict separation between Playwright MCP (`extension`) and UIA tabs (`uia`), with zero silent fallback.
- **Test Gates:**
  - `score_browser_tab_match` tests (exact=100, prefix/suffix=88, substr=74, all-words=60, `<2` chars=0).
  - All existing `tabs.rs` tests green (Chrome/Edge/Opera depth, cycle skip, dedup, sensitive-tab filter, activation guard).
  - Python test verifying `TaskRunner.shared()` registers `UserBrowserAdapter` under `NIKKI_USER_BROWSER=uia`.
- **Exit Criteria:** Zero `buadive_*` references in `tabs.rs`; `G-01` resolved and tested.
- **Risks & Mitigations:** Cross-browser UIA tree drift → bounded traversal + explicit error codes rather than wrong-tab clicks.

### Phase 5 — Visual Perception, Luma & CV (`nikki-vision`)
- **Status:** `PENDING` *(guarded `PrintWindow` + luma wait loop already written by Nikki in `native/nikki-ctl/src/window_capture.rs`)*
- **Entry Criteria:** Phase 3 (`nikki-desktop`) window validation primitives stable.
- **File-Level Tasks:**
  - Add pure-Rust `native/crates/nikki-vision/{Cargo.toml,src/{lib.rs,luma.rs,crop.rs}}` (**zero** `windows`/`tokio`/`image`/`base64` deps): `CV_W=96`, `CV_H=54`, `TILE_COLS=8`, `TILE_ROWS=6`, `LumaFrame`, `FrameDelta`, `CvTransitionReport`, `CropFrameMeta`.
  - Keep `PrintWindow`, `image` (PNG/JPEG), and `base64` inside `native/nikki-ctl/src/window_capture.rs` (`F-04` mid-loop guard + `F-10` pre/post password scan), re-wiring it off `buadive_cursor::{CvTransitionReport, LumaFrame, cv_watch}`.
  - Per user decision on open item #7, lift the `426x240` JPEG q65 / `48_000`-byte cap (`window_capture.rs:73-77`) and refine the `!snapshot.is_sparse && snapshot.nodes.len() < protocol::MAX_NODES_CAP` guard (`main.rs:909-911`) while keeping unbounded `UIA_IsPasswordPropertyId` pre/post scanning.
- **Test Gates:**
  - Cross-platform pure-Rust tests for `bgra_to_cv_luma`, `from_bgra_scaled`, Rec.601 accuracy, tile dirty mask, `is_visual_change()`, `is_settled()`, `dirty_bbox_screen`, and `CropFrameMeta` (negative multi-monitor coords + account scope).
  - All `window_capture.rs` guard tests green; zero `GetDC(None)` / unguarded `BitBlt`/`StretchBlt`.
- **Exit Criteria:** **Zero `buadive_*` imports across every `.rs` file in `native/`.**
- **Risks & Mitigations:** Black `PrintWindow` frames on hardware-accelerated apps → explicit `capture_failed` error (no fallback to desktop DC capture).

### Phase 6 — Unified Execution & Cross-Driver Parity
- **Status:** `PENDING`
- **Entry Criteria:** Phases 2–5 complete.
- **File-Level Tasks:**
  - **Fix `G-04`:** Remove silent re-observe fallthrough in `adapters.py:1018-1055` for `app_click`/`app_type`; remove direct `driver.client.call("set_value", ...)` bypass; pass `expected_hwnd`/`expected_pid` on all non-pointer `_native()` actions (`focus`, `hotkey`, `send_keys`, `close_app`, `manage_window`).
  - **Fix `G-10`:** Map all 15+ sidecar/driver error codes explicitly in `nikki/agent/results.py:21-60` instead of collapsing to `"execution_failure"`.
  - Implement `adaptive_scene(process)` and `check_target(window, hwnd, points)` on `RustControlDriver` (parity with `windows.py:20-61`).
  - Route legacy Gateway bypass paths (`window_controller.py`, `ui_intents.py`, `web_actions.py`) through `gateway.run_action()` + `ApprovalBroker` + `Verifier`, eliminating direct `drv.hotkey`, `pyautogui`, `webbrowser.open()`, `subprocess.Popen`, and title-only confirmation pins.
  - Isolate `tests/conftest.py` from ambient `NIKKI_COMPUTER_BACKEND`; update stale docstrings (`rust_ctl.py:22`, `protocol.rs:3-24`).
- **Test Gates:**
  - Shared contract test suite executed against both `WindowsDriver` and `RustControlDriver`.
  - `ruff check nikki tests` clean; zero new regressions in `tests/test_agent*.py`.
- **Exit Criteria:** Both drivers satisfy the unified contract with zero silent bypasses or lost error codes.
- **Risks & Mitigations:** Behavioral drift between drivers → shared contract tests asserting identical `AgentError` codes and `UNVERIFIED` semantics.

### Phase 7 — BUADive Removal, Licensing & Clean Build
- **Status:** `PENDING` *(full checklist in [`LICENSE_AND_DEPENDENCY_AUDIT.md` §6](LICENSE_AND_DEPENDENCY_AUDIT.md))*
- **Entry Criteria:** Phases 2–6 green; user confirms open decisions on `native/crates/buadive-*`, `target/` commit, and `BLOCKED_LAUNCH_STEMS` (`"buadive"` at `native_actions.rs:774`).
- **File-Level Tasks:**
  - Remove `buadive-{core,cursor,uia}` from `native/nikki-ctl/Cargo.toml:19-21`; regenerate `Cargo.lock` (single workspace `native/Cargo.lock`).
  - Delete gitignored `external/BUADive/` and untracked `native/crates/buadive-*` (151 files, 6 crates).
  - Commit the **already-staged 2,804 `native/nikki-ctl/target/` deletions (1,366.88 MiB)** together with unstaged **`.gitignore:65`** (`native/nikki-ctl/target/`). **Do NOT run `git add -A` or `git commit -a`** (index holds 29 other staged entries).
  - Rebuild clean-room `native/nikki-ctl/target/release/nikki-ctl.exe` (replacing stale `1,897,472`-byte binary).
  - Update `THIRD_PARTY_NOTICES.md:54-72` (remove BUADive attribution; document verified runtime Cargo crate notices — ideally via `cargo-about`/`cargo-license`).
  - Update stale BUADive comment in `packaging/nikki.spec:110-114` and enforce decided `NIKKI_BUNDLE_CTL` policy.
- **Test Gates:**
  - Clean offline `cargo build --release --offline`, `cargo test --workspace --offline`, `cargo clippy --workspace --offline --all-targets` with `external/BUADive/` deleted.
  - `cargo tree -p nikki-ctl` shows **0** `buadive-*`, `arboard`, `clipboard-win`, `error-code`, `tiny-skia*`, `arrayref`, `fontdue`, `foldhash`, `rune*`, `r-efi`.
  - `git ls-files native/nikki-ctl/target external/BUADive native/crates/buadive-*` returns `0`.
  - Repo-wide grep for `buadive` (excl. historical `docs/nikki-buadive/`, `docs/nikki-native-automation/`, and optional `BLOCKED_LAUNCH_STEMS` entry) returns `0` hits.
  - Optional: run `cargo-deny check licenses`.
- **Exit Criteria:** Clean-room `nikki-ctl.exe` builds and passes tests with `external/BUADive/` gone and notices verified.

### Phase 8 — Reliability, Error Recovery & Security Hardening
- **Status:** `PENDING`
- **Entry Criteria:** Phase 7 clean-room build passes.
- **File-Level Tasks:**
  - Remediate `F-15` (Low): enforce approval policy on `clipboard_read`/`clipboard_write` under `desktop_needs_approval=True` (`nikki/agent/policy.py:792-795`).
  - Remediate `F-16` / `G-05`: enforce exact **byte** length on `rust_ctl.py:691` stdout reader and fail closed on malformed JSON / missing `id`.
  - Remediate `G-06` (`name_hint` chars vs bytes at `rust_ctl.py:422-423` vs `protocol.rs:1145-1149`), `G-07` (unregister `atexit` on `close()` at `rust_ctl.py:657-659`), `G-08` (surface `_KillOnCloseJob` failures at `rust_ctl.py:190-196, 200-212`), `G-09` (redact `_stderr_tail` at `rust_ctl.py:680`).
  - Fix `rust_ctl.py:697` `proc.terminate()` race outside `_lifecycle_lock`.
  - Unify secret keyword lists (`approvals.py:85` vs `protocol.rs:125-140`) and blocked/browser stem lists (`window_guard.py:12-47` vs `protocol.rs:94-119, 369-383`) via a shared contract test fixture.
  - Address defense-in-depth notes (`SECURITY_REMEDIATION_REPORT.md:160-164`): overlapping blocked windows in `_rust_windows_at_point`, `app_type` in `needs_cached_node`, mid-hotkey `VK_LWIN` release behavior.
  - Add sidecar crash/EOF/restart/hang soak tests + IPC malformed-frame fuzz tests.
  - Run independent security re-audit across clean-room `nikki-{uia,desktop,vision,ctl}`.
- **Test Gates:** 100% security regression pass (`test_security_remediation_py.py`, Rust offline tests, IPC fuzz tests); soak test yields `0` orphan processes and `0` stuck inputs.
- **Exit Criteria:** Independent security re-audit verdict `APPROVED` for the clean-room codebase.

### Phase 9 — Live Windows End-to-End Validation
- **Status:** `PENDING` *(prior BUADive-backed validation passed; must re-run on clean-room binary)*
- **Entry Criteria:** Phase 8 security re-audit `APPROVED`.
- **File-Level Tasks:**
  - Re-run `tests/test_rust_ctl_driver.py` live smoke (`test_live_nikki_ctl_*`).
  - Re-run 10-bot live Windows matrix + 13-step "Project Aurora" chained E2E workflow against `python ./main.py` with `NIKKI_COMPUTER_BACKEND=native` and `NIKKI_USER_BROWSER=uia` (harmless test apps + synthetic data only).
  - Verify `desired_state`, `middle` click, `adaptive_scene`, `check_target`, multi-monitor mixed DPI, high-res screenshots on sparse/>200-node apps, blocked/private/password windows, Chrome/Edge/Firefox/Opera/Arc/Dia tabs, and `stop_release_inputs` under hung COM / `MouseOverrideError`.
  - Verify perf budget vs prior baseline (warm `ping` < 1 ms, `list_windows` < 10 ms, Calculator `observe` < 120 ms, `PrintWindow` JPEG < 150 ms, idle RSS < 20 MB, CPU ~0%).
  - Record clean-room binary size, SHA256, and any manual checks (real mic voice / multi-tab Notepad).
- **Test Gates:** 10/10 bots `PASS`, 2/2 pytest live smoke `PASS`, 13/13 E2E `PASS`, `0` orphan processes, `0` stuck keys/buttons.
- **Exit Criteria:** New live Windows validation report published confirming clean-room parity (zero BUADive).

### Phase 10 — Default-Backend Readiness, Packaging & Docs
- **Status:** `PENDING`
- **Entry Criteria:** Phase 9 live validation `PASS`; Phase 7 licensing checks clean.
- **File-Level Tasks:**
  - Record go/no-go decision on flipping default backend from `"python"` to `"native"` (keep `NIKKI_COMPUTER_BACKEND=python` escape hatch documented and tested).
  - Validate PyInstaller builds with `packaging/nikki.spec` both with `NIKKI_BUNDLE_CTL=0` and `NIKKI_BUNDLE_CTL=1`.
  - Document operator runbook (env vars, troubleshooting, emergency stop hotkey, audit DB verification note).
  - Hand off clean-room binary metrics and `THIRD_PARTY_NOTICES.md` to the separate [`docs/nikki-phase-7/`](../nikki-phase-7/) release signing & deployment workflow (without overwriting Phase 7 docs).
- **Test Gates:** Clean-machine install/smoke test (bundled & unbundled); full Python regression suite with zero new regressions vs baseline.
- **Exit Criteria:** Explicit go/no-go recorded for default backend flip and release handoff.

---

## 4. Revision Log

- **v0.1 (Stage 1):** Initial Phase 1–10 draft grounded in `docs/nikki-buadive/{NIKKI_BUADIVE_TARGET_ARCHITECTURE,SECURITY_REMEDIATION_REPORT,LIVE_WINDOWS_VALIDATION_REPORT}.md` and `native/nikki-ctl/Cargo.toml`.
- **v1.0 (Stage 2):** Refined with verified findings from `RUST_REPLACEMENT_SPEC.md`, `PYTHON_INTERFACE_MAP.md`, `LICENSE_AND_DEPENDENCY_AUDIT.md`, and current working-tree checks (`packaging/nikki.spec:110-114`, `reset_driver()`, `settings.py:231-234`, `agent_bridge.rs` absent, `nikki-ctl.exe` `1,897,472` B, 2,804 staged `target/` deletions + unstaged `.gitignore:65`).
- **v2.0 (Phase 10 Final Sync):** Updated Phases 1–10 table to actual verified outcomes after clean-room MIT workspace cutover (`native/target/release/nikki-ctl.exe`, `1,594,368` B, SHA-256 `1EFB80A1C0B6F193242124B5AF31AA2E6F18F89F2A2651977F1291C6E61EF5B2`), linking [`PHASE8_RELIABILITY_SECURITY_REPORT.md`](PHASE8_RELIABILITY_SECURITY_REPORT.md), [`PHASE9_LIVE_WINDOWS_REPORT.md`](PHASE9_LIVE_WINDOWS_REPORT.md), and [`PHASE10_PRODUCTION_READINESS_REPORT.md`](PHASE10_PRODUCTION_READINESS_REPORT.md).
