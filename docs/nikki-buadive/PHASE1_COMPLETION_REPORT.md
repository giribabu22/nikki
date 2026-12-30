# Phase 1 Completion Report — Nikki + BUADive Native Computer Control

Date: 2026-12-29  
Scope: Phase 1 — Minimal Rust sidecar foundation and POC (P8 paused).

## Overall Status: **PARTIALLY APPROVED**

Reason: The minimal Rust sidecar (`nikki-ctl.exe`), Python `RustControlDriver` bridge, security boundaries, unit tests, regression tests, live sidecar smoke test, crash recovery, and resource benchmarks all succeeded. Live **interactive desktop** validation of `observe` / `query_controls` / `list_windows` against real open user windows remains outstanding because this execution ran inside an isolated non-interactive Windows sandbox desktop (`list_windows` returned `0` windows and `observe` hit `ElementFromHandle failed` on null foreground HWND). In addition, one pre-existing unrelated syntax error was present in the working tree (`nikki/automation/command_intents.py` line 1 stray `4`, not touched by Phase 1).

---

## 1. Architecture & Dependency Findings

- Detailed audits saved at:
  - [PHASE1_ARCHITECTURE_AUDIT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/PHASE1_ARCHITECTURE_AUDIT.md)
  - [PHASE1_DEPENDENCY_AUDIT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/PHASE1_DEPENDENCY_AUDIT.md)
  - [PHASE1_ARCHITECTURE_ADAPTATION.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-buadive/PHASE1_ARCHITECTURE_ADAPTATION.md)
- Dependency footprint cut from **423** `Cargo.lock` entries (full BUADive) to **165** `Cargo.lock` entries (**-61.0%**) and **81 active unique Windows crates**.
- Zero `rune`/GUI, zero voice/ONNX, zero `reqwest`/cloud, zero LLM provider dependencies compiled.
- `external/BUADive` remains completely untouched (`git -C external/BUADive status -s` returned empty).

## 2. Files Created

- `native/nikki-ctl/Cargo.toml`
- `native/nikki-ctl/Cargo.lock`
- `native/nikki-ctl/src/protocol.rs`
- `native/nikki-ctl/src/main.rs`
- `nikki/agent/drivers/rust_ctl.py`
- `tests/test_rust_ctl_driver.py`
- `docs/nikki-buadive/PHASE1_ARCHITECTURE_AUDIT.md`
- `docs/nikki-buadive/PHASE1_DEPENDENCY_AUDIT.md`
- `docs/nikki-buadive/PHASE1_ARCHITECTURE_ADAPTATION.md`
- `docs/nikki-buadive/PHASE1_COMPLETION_REPORT.md`

## 3. Files Modified (Minimal)

- `nikki/agent/drivers/__init__.py` (+28 / -2 lines): added explicit `NIKKI_COMPUTER_BACKEND=python|native` selection in `make_driver()` and `selected_backend()`. Default remains `"python"`.
- `THIRD_PARTY_NOTICES.md` (+12 lines): added BUADive MIT metadata attribution and missing standalone `LICENSE` file note.

Pre-existing uncommitted edits in the working tree (including P8 files and `nikki/automation/command_intents.py`) were left untouched.

## 4. BUADive Components Reused vs. Excluded

- **Reused (via path dependency on untouched `external/BUADive`):**
  - `buadive-uia`: `UiaEngine`, `FindAllBuildCache`, Chromium `WM_GETOBJECT` wake-up, 3D GPU skip, `Rect`, `UiNode`, `UiSnapshot`, `WindowInfo`
  - `buadive-cursor`: `emergency_release_all_inputs()`, `held_inputs_count()`
  - `buadive-core`: transitive shared types
- **Excluded:**
  - `buadive-app`, `rune`, `rune-kit`, `rune-theme-opencode` (desktop UI / updater)
  - `buadive-voice`, `cpal`, `ort`, `libloading` (voice / STT)
  - `buadive-providers`, `reqwest` (LLM / cloud clients)
  - `buadive-agent`, `cozy-chess` (duplicate agent loop)

## 5. Rust Build Results

- Toolchain: `rustc 1.99.0`, `cargo 1.99.0`, MSVC 2022 Build Tools (`vcvars64.bat`, `x86_64-pc-windows-msvc`).
- `cargo fetch --manifest-path native/nikki-ctl/Cargo.toml`: **PASSED** (35s).
- `cargo test --offline --manifest-path native/nikki-ctl/Cargo.toml`: **PASSED** (9/9 tests in 0.06s).
- `cargo build --release --offline --manifest-path native/nikki-ctl/Cargo.toml`: **PASSED** (38.61s).
- Output binary: `native/nikki-ctl/target/release/nikki-ctl.exe` (**995,840 bytes / 0.95 MiB**).
- Note: initial `cargo test` failed without `vcvars64.bat` (`link.exe` not in PATH) and caught Rust 2024 reserved keyword `gen` in `src/main.rs` (renamed to `generation`).

## 6. Rust Test Results (9/9 Passed)

```text
test tests::cancel_generation_increments_on_stop ... ok
test tests::emergency_release_handles_idle_state_safely ... ok
test tests::read_bounded_line_rejects_oversized_lines_without_unbounded_alloc ... ok
test protocol::tests::parses_valid_requests_and_defaults ... ok
test protocol::tests::serializes_response_envelopes ... ok
test protocol::tests::sanitizes_nodes_and_never_emits_raw_values ... ok
test protocol::tests::blocks_sensitive_and_excluded_windows ... ok
test protocol::tests::rejects_invalid_json_ids_ops_and_args ... ok
test tests::timeout_returns_structured_error ... ok
```

## 7. Python Test Results

- `pytest --noconftest tests/test_rust_ctl_driver.py tests/test_driver_contract.py -vv`: **22 passed in 5.83s**, including:
  - Explicit backend selection (`python`, `native`, invalid raises `ValueError`)
  - Missing binary fails loudly (`sidecar_missing`, no silent fallback)
  - Startup, multi-request, `observe`, `list_windows`, `query_controls`, `query_focused`, `stop_release_inputs`, clean shutdown
  - 4-thread concurrent calls (20 requests, zero protocol corruption)
  - Malformed JSON & bad protocol version (`sidecar_protocol_error`)
  - Unknown response ID ignored safely
  - Process crash (`sidecar_crashed`)
  - Timeout (`sidecar_timeout`)
  - Structured error propagation (`blocked_window`)
  - Pre-spawn invalid op/arg rejection
  - Explicit `NotSupported` on all 16 unimplemented Phase 1 mutating ops and `observe(screenshot=True)`
  - Execution Gateway permission denial blocks `RustControlDriver` without even spawning `nikki-ctl.exe`
  - **Live `nikki-ctl.exe` read-only smoke test (`test_live_nikki_ctl_read_only_smoke`): PASSED**

## 8. Existing Regression Results

- First batch run (before an external edit introduced a stray `4` on line 1 of `nikki/automation/command_intents.py`):
  `tests/test_rust_ctl_driver.py tests/test_driver_contract.py tests/test_agent_adapters.py tests/test_gateway.py tests/test_agent_policy.py tests/test_agent_approvals.py tests/test_ui_policy.py` → **275 passed**, 1 skipped (`nikki-ctl.exe` not yet built at that moment), 2 failed (our new test missing `source` arg on `ActionRequest`, later fixed and passing; and pre-existing `tests/test_gateway.py::test_low_risk_read_runs_and_leaves_one_finished_event`).
- Subsequent run with `--noconftest` (to bypass `tests/conftest.py`'s import of the externally broken `command_intents.py`):
  `tests/test_agent_adapters.py tests/test_agent_policy.py tests/test_ui_policy.py` → **165 passed** in 11s.
- **Note:** `tests/test_agent_approvals.py` and `tests/test_gateway.py` could not re-collect at the end of the session due to the pre-existing/external `SyntaxError` on line 1 of `nikki/automation/command_intents.py`. That file was not edited by Phase 1.

## 9. Security Verification

- Live CLI check: piping `{"id":"bad1","op":"shell_exec","args":{"command":"whoami"}}` into `nikki-ctl.exe` returned:
  `{"id":"bad1","ok":false,"protocol_version":"1","error":{"code":"unknown_op","message":"Operation 'shell_exec' is not supported in Phase 1."}}`
- `nikki-ctl.exe --version` printed `0.1.0`.
- Gateway permission test verified `gateway.run_action()` refuses `list_windows` with `permission_denied` before `RustControlDriver` even starts the sidecar.
- Rust protocol unit tests verified password/secret redaction, suppression of all raw control `value` strings, blocked system/admin/password-manager/excluded-PID windows, and bounded 64 KiB line reader.
- `RustControlClient` passes `child_env(nikki_settings=False)` (no secrets leaked) and supervises child lifetime with a Win32 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` Job Object.

## 10. Real Performance Measurements (Windows, Release Binary)

Measured directly against `native/nikki-ctl/target/release/nikki-ctl.exe` on this machine:

| Metric | Measured Value |
| --- | --- |
| Binary size | **995,840 bytes (0.95 MiB)** |
| Process spawn (3 runs) | `133.56 ms` (cold), `9.91 ms`, `6.93 ms` |
| Spawn → first `pong` (3 runs) | `211.07 ms` (cold), `71.97 ms`, `63.31 ms` |
| Warm `ping` RTT (20 calls) | min `0.12 ms`, median **`0.13 ms`**, p95 `0.17 ms`, max `0.23 ms` |
| `list_windows` RTT (5 calls) | `0.87 – 1.77 ms` |
| `stop_release_inputs` RTT (5 calls) | **`0.13 – 0.17 ms`** |
| `query_focused` RTT (3 calls) | `27.86 ms` (first), `4.61 ms`, `5.90 ms` |
| `observe` RTT (5 calls, null fg HWND in sandbox) | `21.80 ms` (first), `1.46 – 2.20 ms` |
| `query_controls` RTT (3 calls, null fg HWND in sandbox) | `0.41 – 0.49 ms` |
| Memory RSS (idle before / after 1s) | **`10.23 MiB` / `10.79 MiB`** |
| Memory RSS (after operations) | **`12.59 MiB`** |
| CPU usage (1s idle) | **`0.0%`** |
| Crash detection (`auto_start=False` after `kill()`) | `sidecar_crashed` |
| Crash → restart to `pong` | **`77.63 ms`** (`pid 35496` → `40016`) |
| Orphan process after `shutdown()` | **`false`** |

## 11. Live Windows Validation Results

- **Validated live:** `nikki-ctl.exe` spawn, `--version`, `ping`, `list_windows`, `query_focused`, `stop_release_inputs`, `unknown_op` rejection, hard-kill crash detection, clean restart recovery, Job Object/clean shutdown with zero orphans, RAM/CPU footprint.
- **Not yet validated on an interactive user desktop:** `observe` and `query_controls` returning real window nodes/controls from apps like Notepad/Explorer/Chrome (the sandbox desktop has no foreground HWND, returning `list_windows: count=0`, `query_focused: focused=None`, and structured `uia_error: ElementFromHandle failed` for `observe`/`query_controls`).

## 12. Known Limitations

1. **Indirect deps from `buadive-cursor`:** `image`, `fontdue`, `tiny-skia`, and `arboard` are compiled into `nikki-ctl.exe` because `external/BUADive` is kept untouched (still only 0.95 MiB release / ~11 MiB RSS).
2. **External reference path:** `native/nikki-ctl/Cargo.toml` references `../../external/BUADive/crates/...`, which is gitignored. CI/public builds require vendoring those 3 crates or pinning a submodule in a later phase.
3. **Standalone `LICENSE` file missing in `external/BUADive`:** `Cargo.toml` declares `license = "MIT"`, noted in `THIRD_PARTY_NOTICES.md`. Verify upstream license text prior to public binary redistribution.
4. **No nested `uia-helper` isolation yet:** Phase 1 runs `nikki-ctl` as a single Job-Object-supervised process. A truly hung COM provider inside a target app is mitigated by Python-side timeout + kill/restart; nested `buadive-uia::SupervisedUiaHelper` can be added if needed.
5. **Phase 1 read-only scope:** `observe` (no screenshot), `list_windows`, `query_controls`, `query_focused`, and `stop_release_inputs` only. No mutating actions or browser tab switching.
6. **Packaging:** `packaging/nikki.spec` does not yet bundle `nikki-ctl.exe`; Python continues working when absent.

## 13. Remaining Work (Before Closing Phase 1 Fully / Moving to Phase 2)

1. Run a quick manual interactive-desktop check of `nikki-ctl.exe` (e.g. with Notepad open) confirming live `list_windows`, `observe`, `query_controls`, and `query_focused` return real sanitized controls with password values redacted.
2. Fix the unrelated external `SyntaxError` on line 1 of `nikki/automation/command_intents.py` (stray `4`) and re-run `tests/test_gateway.py` and `tests/test_agent_approvals.py`.
3. Confirm upstream MIT license text for BUADive before any public redistribution.
4. Decide whether to proceed to Phase 2 (browser accessibility/tab discovery, `cv_watch`, mutating actions with `verify_live_target`, and optional vendoring/PyInstaller packaging).

**Stopping here per Phase 1 instructions. Waiting for explicit approval before starting Phase 2.**
