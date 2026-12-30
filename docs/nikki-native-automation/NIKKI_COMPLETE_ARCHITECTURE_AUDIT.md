# Nikki Native Automation — Complete Architecture & Capability Audit (Phase 1)

> **Status:** Phase 1 Deliverable (Stage 2 Synthesis — read-only audit; zero source, Cargo, packaging, notice, or existing doc files modified).  
> **Scope:** Separate Native Automation Integration Roadmap under `docs/nikki-native-automation/` (does **not** overwrite or replace [`docs/nikki-phase-7/`](../nikki-phase-7/)). Nikki's existing Python AI, memory, voice, personality, `Gateway`, `ApprovalBroker`, and `WindowGuard` remain unchanged.  
> **Git Baseline:** Branch `ci/p6-install-test`, `HEAD` `c72a5ca150f5068951ef992e9043581b6989b93a` (`c72a5ca1`).  
> **Companion Phase 1 Specs:**  
> - [`RUST_REPLACEMENT_SPEC.md`](RUST_REPLACEMENT_SPEC.md) — exact `buadive_*` symbol audit, `native/crates/` diff, clean-room traits & migration order  
> - [`PYTHON_INTERFACE_MAP.md`](PYTHON_INTERFACE_MAP.md) — `ComputerDriver` / `RustControlDriver`, Gateway flow, IPC v1 contract, `G-01`–`G-10` gaps  
> - [`LICENSE_AND_DEPENDENCY_AUDIT.md`](LICENSE_AND_DEPENDENCY_AUDIT.md) — `Cargo.lock` 165-package audit, BUADive provenance risks, Phase 7 removal checklist  
> - [`NIKKI_NATIVE_AUTOMATION_ROADMAP.md`](NIKKI_NATIVE_AUTOMATION_ROADMAP.md) — Phases 1–10 roadmap with entry/exit criteria, gates, and mitigations  

---

## 1. Executive Summary & Actual Baseline (Verified vs. Pending)

Nikki already has a **security-remediated, live-validated Windows native sidecar** (`native/nikki-ctl`), **still linked** to three local path crates in `external/BUADive/crates/{buadive-core,buadive-cursor,buadive-uia}` (`native/nikki-ctl/Cargo.toml:19-21`). The goal of this roadmap is to replace those BUADive crates with **clean-room, Nikki-owned MIT Rust crates** while fixing the verified Python/Rust parity, verification, and lifecycle gaps — without rewriting Nikki's Python AI, memory, voice, or gateway architecture.

### Verified Baseline vs. Pending Work

| Area | Verified Today | Pending (Clean-Room / Next Phases) |
| --- | --- | --- |
| **Security baseline (BUADive-backed)** | **14 / 14** findings (`F-01`–`F-14`) verified `PASS` in [`SECURITY_REMEDIATION_REPORT.md`](../nikki-buadive/SECURITY_REMEDIATION_REPORT.md); deferred: `F-15` (clipboard strict-approval policy), `F-16` (char-vs-byte stdout framing), `F-17` (tracked `target/`). | Re-run independent security audit on clean-room crates (Phase 8); fix `F-15`, `F-16`, `G-01`–`G-10`. |
| **Live Windows validation (BUADive-backed)** | 10/10 validation bots, 2/2 `test_live_nikki_ctl_*` (`4.26s`), and 13/13 "Project Aurora" E2E workflow (`14s`) `PASS` with `NIKKI_COMPUTER_BACKEND=native` ([`LIVE_WINDOWS_VALIDATION_REPORT.md`](../nikki-buadive/LIVE_WINDOWS_VALIDATION_REPORT.md)). | Re-run full matrix against clean-room zero-BUADive `nikki-ctl.exe` (Phase 9). |
| **Rust test & build baseline** | `41/41` Rust unit tests passed in live validation; `cargo metadata --offline` resolves **165** packages (**96** Windows-reachable, **0** git deps). | Rebuild clean-room workspace (`native/Cargo.toml`) with zero `buadive-*` crates (Phases 2–7). |
| **Python test baseline** | `test_security_remediation_py.py` `34/34`; full applicable suite `9,478 passed, 70 failed, 25 skipped, 2 deselected, 3 xfailed` (`SECURITY_REMEDIATION_REPORT.md:17-21`). | Shared contract tests for `WindowsDriver` & `RustControlDriver`, fix `G-01`–`G-10` (Phases 6 & 8). |
| **Backend selection & lifecycle** | Default backend is `"python"` (`nikki/agent/drivers/__init__.py:13-24`); `reset_driver()` exists (`__init__.py:58-68`); `NIKKI_COMPUTER_BACKEND` and `NIKKI_CTL_PATH` are registered (`nikki/core/settings.py:231-234`); `packaging/nikki.spec:110-114` gates bundling on `NIKKI_BUNDLE_CTL=1` (uncommitted). | Flip default backend only in Phase 10 after clean-room validation & licensing clearance. |
| **BUADive removal & licensing** | **0** GPL/AGPL/MPL/custom/unknown crates.io deps in `native/nikki-ctl/Cargo.lock`. | **BLOCKER:** `external/BUADive/` has no standalone `LICENSE` file; all 6 `buadive-*` crates have `license = ""`; untracked `native/crates/buadive-*` (151 files, 34 extra) has unknown provenance (Phase 7). |

### Notable Deltas vs. Older Reports (Reconciled Against Current Working Tree)

- **`nikki-ctl.exe` on disk:** Current binary is **`1,897,472` bytes** (`2026-12-29T05:12:14Z`), newer than the `1,886,720`-byte binary recorded in `LIVE_WINDOWS_VALIDATION_REPORT.md:16`. Must be rebuilt clean-room before any `NIKKI_BUNDLE_CTL=1` packaging.
- **`packaging/nikki.spec:110-114`:** Already updated in the working tree (unstaged `M`) to require `NIKKI_BUNDLE_CTL=1`, replacing the older unconditional auto-bundle behavior cited in `SECURITY_REMEDIATION_REPORT.md:156`.
- **`nikki/agent/drivers/__init__.py:58-68` & `nikki/core/settings.py:231-234`:** `reset_driver()` and both env var settings (`NIKKI_COMPUTER_BACKEND`, `NIKKI_CTL_PATH`) are now present in the working tree, superseding `LIVE_WINDOWS_VALIDATION_REPORT.md:87, 92`.
- **`native/nikki-ctl/src/agent_bridge.rs`:** No longer present in `native/nikki-ctl/src/` or `git status --short -- native/nikki-ctl/src` (only `main.rs`, `native_actions.rs`, `protocol.rs`, `tabs.rs`, and `window_capture.rs` remain).

---

## 2. BUADive Integration Points & `native/crates/` Copy Findings

### 2.1 Exact Dependencies in `native/nikki-ctl/Cargo.toml:19-21`

| Crate | Path | Direct Named Symbols | Indirect Types | Key Methods Used |
| --- | --- | ---: | ---: | --- |
| `buadive-core` | `../../external/BUADive/crates/buadive-core` | **0** | 0 | None (transitive dep only — remove immediately at cutover) |
| `buadive-uia` | `../../external/BUADive/crates/buadive-uia` | **12** | 1 (`UiLayer`) | `UiaEngine` (15 methods), `TargetVerification`, `WindowInfo`, `UiaActionResult`, `engine::window_info_from_hwnd`, `BrowserTab`, `Rect`, `UiNode`, `UiSnapshot`, `UiAction`, `score_browser_tab_match`, `chromium::wake_chromium_accessibility` |
| `buadive-cursor` | `../../external/BUADive/crates/buadive-cursor` | **14** | 2 (`InstalledApp`, `FrameDelta`) | `emergency_release_all_inputs`, `held_inputs_count`, `focus_window_by_hwnd`, `type_unicode_text`, `manage_window_hwnd`, `WindowAction`, `clipboard_read`, `ClipboardContent`, `clipboard_write_text`, `AppCatalog` (4 methods), `CvTransitionReport`, `LumaFrame` (2 methods), `cv_watch::{CV_W, CV_H}` |
| **Total** | | **26 direct** | **3 indirect** | Full `file:line` table in [`RUST_REPLACEMENT_SPEC.md` §1.2](RUST_REPLACEMENT_SPEC.md) |

*(Note: `native/nikki-ctl/src/native_actions.rs:774` contains the string literal `"buadive"` in `BLOCKED_LAUNCH_STEMS` — a security denylist entry, not a dependency or import.)*

### 2.2 Findings on Untracked `native/crates/` Copies

- **151 files** across 6 copied crates (`buadive-agent`, `buadive-core`, `buadive-cursor`, `buadive-providers`, `buadive-uia`, `buadive-voice`) vs **142 files** in `external/BUADive/crates/` (**117** excl. `buadive-app`, which accounts for the 25 files only in `external/`).
- **34 extra files** exist **only** in `native/crates/` (Linux AT-SPI/Wayland backends, Python helpers, JEV/freebuff/local_reflex, agent guards), and **54 shared files have different SHA-256 hashes** (`agent:13`, `core:6`, `cursor:12`, `providers:15`, `uia:3`, `voice:5`).
- **`native/crates/` cannot compile standalone:** No root workspace `Cargo.toml` exists, yet every copied `Cargo.toml` uses `version.workspace = true` / `edition.workspace = true` / `*.workspace = true`.
- **Missing provenance/licensing:** Zero `LICENSE`, `COPYING`, `NOTICE`, or `SPDX-License` / copyright headers across the copied trees. `native/crates/buadive-cursor/Cargo.toml:36-42` also adds Linux Wayland/`rustix` dependencies.
- **Excluded crates:** `buadive-core` (0 direct imports; BUADive config/memory/steering/notes), `buadive-agent` (duplicate autonomous planner/chess/sandbox), `buadive-providers` (duplicate LLM clients), `buadive-voice` (duplicate audio/ONNX stack), and `buadive-app` (Rune desktop UI, git deps) are all explicitly excluded.
- **Verdict:** Do **not** build a workspace around or commit `native/crates/buadive-*`. Delete all 6 copied directories in Phase 7 after user confirms none of the 34 extra files are needed elsewhere.

---

## 3. Reusable Nikki-Owned Rust & Python Assets

### 3.1 Nikki-Owned Rust (`native/nikki-ctl/src/`) — Keep & Re-Wire

| File | Lines | Reusable Ownership |
| --- | ---: | --- |
| `main.rs` | 1,435 | Bounded 64 KiB reader, fast-path ops (`ping`, `stop_release_inputs`, `shutdown`), cancel generation + weak flags, `operation_lock`, `last_observed_window`, pre/post screenshot password/secret scan (`F-10`), `guard_verify_verdict` (`F-12`), `format_verified_pattern_result`. |
| `protocol.rs` | 2,237 | Strict IPC v1 validator, `is_blocked_window`, `is_private_window`, `is_browser_process_exact` (`F-11`), `is_sensitive_tab_title`, `is_secret_token`, zero-raw-value redaction (`F-06`). |
| `tabs.rs` | 983 | Bounded chrome-tree walker (`MAX_TAB_DEPTH=18`, `MAX_TAB_VISITED=320`, `MAX_TABS=48`, `MAX_CHILDREN_PER_NODE=96`), `RuntimeId` cycle guard, dedup, sensitive-tab filter, live activation guard (`F-11`). |
| `native_actions.rs` | 1,464 | Strict `NativeRequest` schema (`deny_unknown_fields`), `validate_strict_point_target` (`F-05`), `PressedKeyGuard` RAII hotkey dispatcher (`F-02`), pure-Rust MS-SHLLINK `.lnk` parser (`F-01`), `BLOCKED_LAUNCH_STEMS`/`APPROVED_DEV_ADMIN_EXACT`, `action_requires_foreground()`, `snap_window_hwnd`, `screen_info`. |
| `window_capture.rs` | 409 | `PrintWindow`-only guarded capture (`F-04`, zero desktop `BitBlt`), 16M pixel cap, JPEG thumbnail (`426x240` q65, ≤48 KiB b64), `bgra_to_cv_luma`, `wait_for_transition_guarded`. |

### 3.2 Nikki-Owned Python — Keep vs. Legacy Duplicates / Bypass Paths

| Category | Modules | Action |
| --- | --- | --- |
| **Authoritative Core (KEEP unchanged)** | `nikki/agent/{gateway,approvals,policy,policy_file,results,verifier,window_guard}.py`, `nikki/automation/ui_policy.py`, `nikki/agent/drivers/{base,__init__,rust_ctl,windows,stubs}.py` | Retain as Nikki's single control plane, policy, approval, receipt, and driver seam. |
| **Reusable Orchestration / Helpers (KEEP)** | `nikki/perception/proactive_vision.py` (`_protected_visible()`, ambient OCR/LLM orchestration), `nikki/agent/apps.py` (`package_install` allowlisted installer) | Keep orchestration in Python; coordinate/capture primitives stay cleanly layered. |
| **Legacy Backend Duplicate (KEEP as fallback only)** | `nikki/perception/win32_windows.py`, `nikki/automation/ui_automation.py`, desktop portions of `nikki/agent/apps.py` | Retain behind `WindowsDriver` (`NIKKI_COMPUTER_BACKEND=python`). Replicate proven heuristics in clean-room `nikki-uia`: UWP `ApplicationFrameHost -> CoreWindow` unwrapping (`win32_windows.py:139-165`), Chromium warmup retry, Explorer nested-duplicate filter, window-chrome click refusal, menu-bar search excluding System menu, modal detection, `EM_GETSEL` fallback. |
| **Gateway Bypass Paths (FIX in Phase 6)** | `nikki/automation/window_controller.py` (direct `_rust_driver()`, `uiautomation` tab walks, `pyautogui`, `webbrowser.open()`, `subprocess.Popen`), `nikki/automation/ui_intents.py` (`confirm_voice`, title-only `(hwnd, title)` pin, hardcoded `not_supported` on Rust `UI_READ_CONTROL`), `nikki/automation/web_actions.py` (direct `drv.hotkey` / `pyautogui.scroll` in `browse_scroll()`) | Route through `gateway.run_action()` + `ApprovalBroker` + `Verifier` and remove silent `pyautogui` / `webbrowser.open()` fallbacks. |

---

## 4. Missing Clean-Room Capabilities & Verified Bugs

### 4.1 Clean-Room Rust Defects to Fix During Rewrite ([`RUST_REPLACEMENT_SPEC.md` §2.6](RUST_REPLACEMENT_SPEC.md))

1. **No side-effecting `SetFocus()` on failed `set_value`:** Acquire `IUIAutomationValuePattern` *before* focusing; return `used_pattern: false` cleanly when unavailable.
2. **Unified secret-token redaction in `verify_target`:** Check the full secret-token predicate against both `Name` and `AutomationId` (not just `IsPassword` or `role == "edit" && name contains "password"`).
3. **Unified `InputTracker` across all `SendInput` paths:** Every key-down/mouse-down (including `native_actions.rs`) must register into one global tracker so `held_inputs_count()` and `emergency_release_all_inputs()` cover 100% of synthetic inputs.
4. **No unrestricted `ShellExecute` / URI / incognito fallback in `AppCatalog`:** Restrict launching to catalog-resolved entries validated by caller policy.
5. **Direct Win32 clipboard APIs (`CF_UNICODETEXT` + RAII guard):** Drop `arboard` (`clipboard-win`/`error-code` `BSL-1.0` + `windows-sys@0.61.2`).
6. **Least-privilege foreground focus:** Review/omit `AllowSetForegroundWindow(ASFW_ANY)` unless live UWP tests prove it necessary.

### 4.2 Verified Python / IPC / Integration Gaps (`G-01`–`G-10`, [`PYTHON_INTERFACE_MAP.md` §5](PYTHON_INTERFACE_MAP.md))

| ID | Severity | Phase | Location | Summary |
| --- | --- | --- | --- | --- |
| **G-01** | **High** | P4 | `nikki/agent/task_runner.py:2847`, `nikki/agent/user_browser.py:104-106` | `user_browser.enabled()` checks `mode() == "extension"`, so `NIKKI_USER_BROWSER=uia` **never** registers `UserBrowserAdapter` on `shared()`. |
| **G-02** | **High** | P3/P6 | `native_actions.rs:1179-1180`, `verifier.py:319-336`, `task_runner.py:2656-2666` | Most `native_action` responses return `{"sent": true, "verified": false}`, which `Verifier._local_adapter()` (`verifier.py:333-336`) marks `Verdict.UNCERTAIN` and `TaskRunner` halts immediately as `FAILED`. |
| **G-03** | **High** | P3 | `rust_ctl.py:1212-1248, 1368-1388, 1443-1447`, `main.rs:881-884`, `native_actions.rs:1174` | `open_app`, `screen_info`, `clipboard_read`, and `clipboard_write` route through `_native("", ...)` requiring a non-blocked foreground `hwnd`/`pid`. |
| **G-04** | **High** | P6/P8 | `adapters.py:1018-1055`, `rust_ctl.py:1250-1288, 1373-1385` | `app_click`/`app_type` silently fall through to fresh `observe` on cache miss (and `app_type` calls `client.call("set_value")` directly); non-pointer `_native()` actions omit `expected_hwnd`/`expected_pid`. |
| **G-05** | Medium | P8 | `rust_ctl.py:691` | `stream.readline(MAX_LINE_BYTES + 1)` counts **chars**, not bytes (multi-byte UTF-8 overshoot; same item as `F-16`). |
| **G-06** | Medium | P8 | `rust_ctl.py:422-423` vs `protocol.rs:1145-1149` | `name_hint` cap checked in Python chars vs Rust UTF-8 bytes. |
| **G-07** | Medium | P8 | `rust_ctl.py:657-659` | `atexit.register(self.close)` never unregistered on `close()`, leaking short-lived client instances. |
| **G-08** | Medium | P8 | `rust_ctl.py:190-196, 200-212` | `_KillOnCloseJob` creation/assignment failures silently swallowed (`return` / `log.debug` at `:195, 211`). |
| **G-09** | Medium | P8 | `rust_ctl.py:680` | `_stderr_tail` stores raw sidecar stderr lines without `redact_text()`. |
| **G-10** | Medium | P6 | `results.py:21-60` | 15+ sidecar/driver error codes collapse into generic `"execution_failure"`. |

**Additional capability gaps:** `desired_state` (`ToggleState`/`IsSelected`/`ExpandCollapseState`) refused on Rust (`adapters.py:667-673`); `adaptive_scene` and `check_target` missing on `RustControlDriver` (`windows.py:20-61`); `"middle"` mouse button allowed by `policy.py:384` but rejected at `rust_ctl.py:347-348`; `426x240` JPEG q65 / `48_000`-byte screenshot cap (`window_capture.rs:73-77`) and `!snapshot.is_sparse && snapshot.nodes.len() < protocol::MAX_NODES_CAP` guard (`main.rs:909-911`) limit OCR/VLM perception; duplicated/drifting secret keyword lists (`approvals.py:85` vs `protocol.rs:125-140`) and browser stem lists (`window_guard.py:45-47` vs `protocol.rs:369-383`); stale docstrings (`rust_ctl.py:22`, `protocol.rs:3-24`); deferred `F-15` (clipboard strict-approval policy, `policy.py:792-795`).

---

## 5. Complete API / IPC v1 / Gateway Interface Map

Full per-method and per-field tables live in [`PYTHON_INTERFACE_MAP.md`](PYTHON_INTERFACE_MAP.md). Summary:

- **`ComputerDriver` contract (`base.py:34-100`):** 18 abstract methods (`DRIVER_OPERATIONS`), **all 18 implemented** by both `WindowsDriver` and `RustControlDriver` (asserted at `rust_ctl.py:1455`). `RustControlDriver` adds 19 extra/helper methods (`query_controls`, `query_focused`, `list_browser_tabs`, `activate_browser_tab`, `verify_target`, pattern actions, `cv_wait_transition`, `stop_release_inputs`, `shutdown`/`close`, `wait_for_control`, `diff_observations`, `screenshot`, `ping`), while missing `WindowsDriver`'s `adaptive_scene` and `check_target`.
- **Gateway pipeline (`gateway.py:run_action`, L178-439):** `resolve()` -> `authorize(spec)` -> `window_guard.first_blocked(block_private=True)` -> `inspect`/`inspect_click`/`inspect_state` -> `policy.classify()` + `_raise_only()` -> preflight -> `ApprovalBroker` (120s TTL, `action_hash`, `high` tier `via in ("voice", "dialog")`) -> **re-authorize + re-guard + re-inspect + `verify_control_target` + `consume()`** -> `results.execute()` -> adapter -> `driver` -> `verifier.step()` + `results.complete()`.
- **IPC v1 transport (`PROTOCOL_VERSION = "1"`, 64 KiB max JSON-line):**
  - **3 fast-path ops** (never blocked behind `operation_lock`): `ping`, `stop_release_inputs`, `shutdown`.
  - **16 serialized ops** (`operation_lock`): `observe`, `list_windows`, `query_controls`, `query_focused`, `list_browser_tabs`, `activate_browser_tab`, `verify_target`, `invoke_control`, `set_value`, `toggle`, `select`, `expand`, `focus`, `scroll`, `cv_wait_transition`, and `native_action` (13 kinds: `focus`, `click`, `move`, `scroll`, `drag`, `type`, `hotkey`, `manage`, `clipboard_read`, `clipboard_write`, `screenshot`, `screen_info`, `launch`).
  - **Redaction guarantees:** Zero raw `value` fields on stdout (`SafeNode` emits `has_value: bool`); `name` -> `"[protected]"` and `automation_id` cleared on protected/secret nodes; `verify_target` strips secret names; `set_value` emits static confirmation; `_native()` strips `text`/`keys` from return dicts.
  - **Sidecar lifecycle:** Single `nikki-ctl.exe` per client bound to `_KillOnCloseJob` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), `restart_epoch` invalidation on restart, `stop_release_inputs` on pause/cancel/timeout/`CancelledError`.

---

## 6. Licensing & Dependency Risk Summary

Full 165-package breakdown in [`LICENSE_AND_DEPENDENCY_AUDIT.md`](LICENSE_AND_DEPENDENCY_AUDIT.md).

- **Project license:** Nikki is MIT (`LICENSE:1-26`, `Copyright (c) 2026 giribabu22`).
- **BUADive risks (High/Critical):**
  1. `external/BUADive/` (commit `3df1764b86529edcefb3578f8d1cdc4c6f3d5d8d`) declares `license = "MIT"` only in workspace `Cargo.toml:17` — **no standalone `LICENSE`/`COPYING`/`NOTICE` file** exists (only `assets/fonts/Inter-LICENSE.txt`, SIL OFL 1.1).
  2. All 6 `buadive-*` crates omit `license.workspace = true` / `license`, so `cargo metadata` reports `license = ""`.
  3. Untracked `native/crates/buadive-*` (151 files, 34 extra files) has no workspace `Cargo.toml`, no `LICENSE`, and zero SPDX/copyright headers — unverified provenance.
- **`native/nikki-ctl/Cargo.lock` (verified via `cargo metadata --offline` + 161/161 cached crates.io tarballs):**
  - **165 total** (4 local + 161 crates.io, **0 git deps** — `rune*` git deps exist only in `external/BUADive/Cargo.lock`).
  - **96 Windows `x86_64-pc-windows-msvc` reachable** (4 local + 92 crates.io); 69 non-Windows-only.
  - **0** GPL/AGPL/SSPL/MPL/CDDL/EPL/custom/unknown licenses.
  - **1 non-Windows disjunctive LGPL mention:** `r-efi@7.2.0` (`MIT OR Apache-2.0 OR LGPL-2.1-or-later`, via `buadive-core -> uuid -> getrandom -> r-efi`, UEFI only).
  - **Permissive Windows deps needing notices or eliminated at cutover:** `BSL-1.0` (`clipboard-win@5.5.1` [no `LICENSE` in tarball], `error-code@3.4.1`), `BSD-3-Clause` (`tiny-skia@0.11.4`, `tiny-skia-path@0.11.4`), `BSD-2-Clause` (`arrayref@0.3.9`), `Zlib` (`foldhash@0.1.5`, `zlib-rs@0.6.10`), `BSD-3-Clause OR Apache-2.0` (`moxcms@0.8.2`, `pxfm@0.2.5`), `Unicode-3.0` (`unicode-ident@1.0.27`, build proc-macro), `Unlicense OR MIT` (`byteorder-lite@0.1.0`, `memchr@2.8.4`), `0BSD OR MIT OR Apache-2.0` (`adler2@2.0.1`).
  - **Unverified / tooling note:** `cargo-license`, `cargo-deny`, `cargo-about`, `cargo-audit` are not installed; 15 extra deps in excluded `native/crates/` / `external/BUADive/` crates are not cached locally (listed in [`LICENSE_AND_DEPENDENCY_AUDIT.md` §4.6](LICENSE_AND_DEPENDENCY_AUDIT.md)).
- **Git hygiene hazard:** `HEAD` tracks **2,804** `native/nikki-ctl/target/` files (**1,366.88 MiB**). All 2,804 deletions are already staged alongside 29 non-target staged entries (`2,833` total), while `.gitignore:65` (`native/nikki-ctl/target/`) is unstaged. **Never run `git add -A` or `git commit -a`.**

---

## 7. Final Clean-Room Target Architecture

### 7.1 Design Decision Harmonizing Auditor Recommendations

- **Pure-Rust `nikki-vision` (adopted from [`RUST_REPLACEMENT_SPEC.md` §4.1](RUST_REPLACEMENT_SPEC.md)):** Keep `nikki-vision` free of `windows`, `tokio`, `image`, and `base64` dependencies (`CV_W=96`, `CV_H=54`, `LumaFrame`, `FrameDelta`, `CvTransitionReport`, `CropFrameMeta`) so CV math compiles and unit-tests cleanly on every OS. Keep `PrintWindow` + `image` (PNG/JPEG) + `base64` inside `native/nikki-ctl/src/window_capture.rs` (can be extracted later only if another Rust binary needs it).
- **Error-type convention:** Use `thiserror = "2.0"` (`MIT OR Apache-2.0`) for typed domain errors in library crates (`nikki-uia`, `nikki-desktop`, `nikki-vision`) and `anyhow = "1.0"` at the `nikki-ctl` binary boundary.
- **Single Nikki Workspace:** `native/Cargo.toml` defines `[workspace.package] license = "MIT"` and `edition = "2024"`, inherited via `license.workspace = true` on all 4 members (`nikki-uia`, `nikki-desktop`, `nikki-vision`, `nikki-ctl`). Keep `windows = "0.58"` / `windows-core = "0.58"` pinned identically across members.

### 7.2 System Boundary Diagram (Zero BUADive)

```mermaid
flowchart TD
    subgraph Python["Nikki Python Control Plane (Unchanged Architecture)"]
        AI["AI / Planner / Memory / Voice / Personality"]
        TR["TaskRunner (task_runner.py)"]
        GW["Gateway (gateway.py:run_action)<br/>Single per-action pipeline"]
        WG["WindowGuard + Policy + ApprovalBroker<br/>(120s TTL · action_hash · single-use)"]
        ADP["Adapters (WindowsAdapter · UserBrowserAdapter · BrowserAdapter)"]
        VER["Verifier + Results (receipts · UNCERTAIN/UNVERIFIED · redaction)"]
        RDRV["RustControlDriver (rust_ctl.py)<br/>default: python | opt-in: native"]
        PDRV["WindowsDriver (windows.py)<br/>fallback backend"]
    end

    subgraph IPC["Stdio JSON-lines IPC v1 (64 KiB max bytes · _KillOnCloseJob)"]
        FAST["Fast-path: ping · stop_release_inputs · shutdown"]
        STD["16 serialized ops (cancel_gen · bounded timeouts)"]
    end

    subgraph Workspace["native/Cargo.toml — Clean-Room MIT Rust Workspace (Zero BUADive)"]
        CTL["nikki-ctl (bin)<br/>main.rs · protocol.rs · tabs.rs · native_actions.rs · window_capture.rs"]
        UIA["nikki-uia (lib)<br/>COM worker + ComGuard last · verify_live_target<br/>window_info_from_hwnd · chromium wake · tab scoring"]
        DSK["nikki-desktop (lib)<br/>Unified InputTracker · emergency_release_all_inputs<br/>Win32 input/window/clipboard (RAII) · restricted AppCatalog"]
        VIS["nikki-vision (pure-Rust lib)<br/>CV_W=96 · CV_H=54 · LumaFrame · FrameDelta<br/>CvTransitionReport · CropFrameMeta"]
    end

    AI --> TR --> GW
    GW --> WG --> ADP
    ADP --> RDRV
    ADP --> PDRV
    RDRV --> VER
    PDRV --> VER
    RDRV <--> FAST
    RDRV <--> STD
    FAST <--> CTL
    STD <--> CTL
    CTL --> UIA
    CTL --> DSK
    CTL --> VIS
```

### 7.3 Dependencies Eliminated at Cutover
`buadive-core`, `buadive-cursor`, `buadive-uia`, `arboard`, `clipboard-win` (`BSL-1.0`), `error-code` (`BSL-1.0`), `tiny-skia` (`BSD-3-Clause`), `tiny-skia-path` (`BSD-3-Clause`), `arrayref` (`BSD-2-Clause`), `fontdue`, `foldhash` (`Zlib`), `windows-sys@0.61.2`, `x11rb`, `gethostname` (`Apache-2.0`), `uuid`, `r-efi` (non-Windows disjunctive `LGPL-2.1-or-later`), `chrono`, `windows-link@0.2.1`, `parking_lot`, `tracing`.

---

## 8. Actionable Phase 2 Kickoff Plan (`nikki-uia`)

Once the user approves Phase 1 open decisions (§9), start Phase 2 with these exact files, traits, and tests (no code copied from BUADive):

1. **Create workspace manifest:** `native/Cargo.toml`
   - Members: `["crates/nikki-uia", "crates/nikki-desktop", "crates/nikki-vision", "nikki-ctl"]` (add members progressively or create minimal `lib.rs` stubs for `nikki-desktop` and `nikki-vision`).
   - `[workspace.package]`: `edition = "2024"`, `license = "MIT"`.
2. **Create `native/crates/nikki-uia/Cargo.toml`**
   - Deps: `thiserror = "2.0"`, `serde = { version = "1.0", features = ["derive"] }`, `tokio = { version = "1.43", features = ["sync", "time"] }`, `windows-core = "0.58"`, `#[target.'cfg(windows)'.dependencies] windows = "0.58"` (`Win32_Foundation`, `Win32_System_Com`, `Win32_System_Ole`, `Win32_System_Threading`, `Win32_System_Variant`, `Win32_UI_Accessibility`, `Win32_UI_WindowsAndMessaging`).
3. **First source files in `native/crates/nikki-uia/src/`:**
   - `types.rs`: `Rect`, `WindowInfo`, `UiAction` (`short_tag`), `UiLayer` (`tag`), `UiNode`, `BrowserTab`, `UiSnapshot`, `TargetVerification`, `UiaActionResult`, `ScrollDirection`, `UiaError`, and pure-Rust `verify_live_target(..., is_secret_fn)` (checking both `Name` and `AutomationId`).
   - `stub.rs`: Non-Windows stub returning `UiaError::NotSupported`.
   - `windows.rs`:
     - `ComGuard` implementing `Drop -> CoUninitialize()` declared **last** in the worker struct.
     - Dedicated `COINIT_MULTITHREADED` OS worker thread + bounded `tokio::sync::oneshot` reply channels (2,500 ms default timeout).
     - `window_info_from_hwnd` using `SendMessageTimeoutW(..., SMTO_ABORTIFHUNG, 30, ...)` and `QueryFullProcessImageNameW` (empty string on failure).
     - `enumerate_visible_windows`, `snapshot_foreground`, `snapshot_window`, `query_controls`, `query_focused`, `verify_target`.
     - Pattern ops (`invoke` with 450 ms modal-safe timeout, `set_value` checking `ValuePattern` **before** `SetFocus()`, `toggle`, `select`, `expand`, `focus`, `scroll`).
     - Replicate `ApplicationFrameHost -> CoreWindow` unwrapping contract (`win32_windows.py:139-165`).
   - `lib.rs`: Re-export public API (`UiaEngine` and types).
4. **First tests to write (`nikki-uia` offline unit tests):**
   - `rect_geometry_and_center` (`width`, `height`, `is_empty`, `center`, `contains_point`, `intersects`).
   - `action_and_layer_tags` (`UiAction::short_tag`, `UiLayer::tag`).
   - `verify_live_target_blocks_stale_destructive_and_secret_controls` (offscreen, empty rect, disabled, role morph, destructive label change, `>64px` center drift, `is_protected`, secret token in `Name` and `AutomationId`).
   - `set_value_does_not_focus_when_value_pattern_missing` (mock trait proving `SetFocus` call count = 0 and `used_pattern = false`).
   - `invoke_times_out_safely_without_deadlocking_worker` (simulated blocking modal invoke returns within bounded timeout).
5. **Cutover verification step:**
   - Re-wire `native/nikki-ctl/src/{main.rs,protocol.rs}` to import `nikki_uia::*`.
   - Run offline: `cargo test -p nikki-uia --offline` and `cargo test -p nikki-ctl --offline`.

---

## 9. Open Decisions Requiring User Confirmation

1. **`native/crates/buadive-*` untracked copies (151 files, 34 extra files):** Confirm deleting all 6 copied directories during Phase 7 (or identify if any of the 34 extra files belong in a separate repository).
2. **Staged `native/nikki-ctl/target/` deletions + `.gitignore:65`:** Confirm whether to commit the 2,804 already-staged `target/` deletions (**1,366.88 MiB**) together with unstaged `.gitignore:65` as a standalone cleanup commit (without `git add -A`, preserving the other 29 staged files untouched), and confirm whether git history rewriting (`git filter-repo`) is **not** wanted.
3. **Provenance & `LICENSE` policy for `external/BUADive/`:** Confirm that `external/BUADive/` stays strictly as a temporary, gitignored behavioral reference until Phase 7 deletes it (no redistribution of BUADive-linked binaries).
4. **`packaging/nikki.spec` `NIKKI_BUNDLE_CTL=1` policy after Phase 7:** Confirm whether clean-room `nikki-ctl.exe` should stay opt-in or default-enabled in Windows installers once Phase 9 validation, signing, and generated `THIRD_PARTY_NOTICES.md` Cargo notices are complete.
5. **`native_actions.rs:774` `"buadive"` denylist entry:** Confirm retaining `"buadive"` in `BLOCKED_LAUNCH_STEMS` strictly as a launch-block safeguard after BUADive code is removed.
6. **`UI_READ_CONTROL` on Rust (`ui_intents.py:288-293`):** Confirm whether raw control text reads should remain permanently forbidden on `nikki-ctl` (privacy-first) or gain a non-password gated IPC op in Phase 2/6.
7. **Screenshot ceiling (`window_capture.rs:73-77`, `main.rs:909-911`):** Confirm whether Phase 5 should raise the `426x240` JPEG q65 / `48_000`-byte cap (e.g., via a bounded binary frame) and refine the `!snapshot.is_sparse && snapshot.nodes.len() < protocol::MAX_NODES_CAP` guard while keeping the unbounded `UIA_IsPasswordPropertyId` pre/post scan.
8. **Optional Phase 7 tooling:** Confirm whether to install `cargo-deny` / `cargo-license` / `cargo-about` for automated CI license policy checks and `THIRD_PARTY_NOTICES.md` generation.
