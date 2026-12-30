# Phase 1 Architecture Adaptation — Nikki + BUADive Minimal Engine

Date: 2026-12-29  
Scope: Phase 1 foundation only (P8 paused; no browser tab switching or autonomous input ops yet).

---

## 1. Design Principle

Keep **one** execution architecture — Nikki's existing brain, planner, gateway, policy, permissions, approval broker, window guard, and verifier — and plug BUADive's native Rust capabilities in solely underneath `ComputerDriver`.

```text
User voice / text
    │
Nikki AI Brain / Local LLM (Ollama or configured model)
    │
Nikki TaskRunner
    │
Nikki Execution Gateway (nikki/agent/gateway.py::run_action)
    ├── Tool authorization & permissions
    ├── Policy classification (nikki/agent/policy.py)
    ├── Window guard (nikki/agent/window_guard.py)
    ├── ApprovalBroker (nikki/agent/approvals.py)
    │
WindowsAdapter (nikki/agent/adapters.py)
    │
ComputerDriver Interface (nikki/agent/drivers/base.py)
    ├── NIKKI_COMPUTER_BACKEND=python (default) ──▶ WindowsDriver (apps.py / ui_automation.py)
    └── NIKKI_COMPUTER_BACKEND=native           ──▶ RustControlDriver (nikki/agent/drivers/rust_ctl.py)
                                                        │  JSON-lines stdin/stdout
                                                        │  Win32 Job Object + child_env allowlist
                                                        ▼
                                                    nikki-ctl.exe (native/nikki-ctl)
                                                        ├── buadive-uia (UiaEngine, FindAllBuildCache,
                                                        │                WM_GETOBJECT wake-up)
                                                        ├── buadive-cursor (emergency_release_all_inputs,
                                                        │                   held_inputs_count)
                                                        └── buadive-core (shared types)
                                                        ▼
                                                    Windows Desktop (UI Automation / Win32)
```

---

## 2. Preserved Source & Minimal Extraction

- **`external/BUADive`** is completely untouched (verified empty `git -C external/BUADive status -s`).
- No existing Nikki files were deleted.
- Only **2** tracked Nikki files were modified with minimal surgical edits:
  1. `nikki/agent/drivers/__init__.py` — explicit `NIKKI_COMPUTER_BACKEND=python|native` selection in `make_driver()` (default remains `"python"`; invalid values raise `ValueError`).
  2. `THIRD_PARTY_NOTICES.md` — MIT attribution & missing-`LICENSE`-file note for BUADive crates.
- All new integration code lives in dedicated locations:
  - `native/nikki-ctl/` (`Cargo.toml`, `Cargo.lock`, `src/main.rs`, `src/protocol.rs`)
  - `nikki/agent/drivers/rust_ctl.py`
  - `tests/test_rust_ctl_driver.py`
  - `docs/nikki-buadive/`

---

## 3. Reused BUADive Components vs. Deferred Components

| BUADive Capability | Phase 1 Status | Where It Lives |
| --- | --- | --- |
| Native Windows UIA (`COINIT_MULTITHREADED` worker, `FindAllBuildCache`, 19 cached props) | **Active** | `buadive-uia::UiaEngine` |
| Chromium/Electron `WM_GETOBJECT` wake-up (honeypot `LPARAM(1)`, 40 ms `SMTO_ABORTIFHUNG`) | **Active** (triggered inside `UiaEngine::snapshot_*`) | `buadive-uia::chromium` |
| 3D GPU process skip (`blender.exe`, `unity.exe`, `godot`, `unrealeditor`) | **Active** (inside `UiaEngine`) | `buadive-uia::engine` |
| Desktop observation (`observe`), window discovery (`list_windows`), control query (`query_controls`), focus detection (`query_focused`) | **Active** | `native/nikki-ctl/src/main.rs` |
| Safe input release (`emergency_release_all_inputs`, `held_inputs_count`) | **Active** (`stop_release_inputs`, EOF, shutdown) | `buadive-cursor::input` |
| Process supervision (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) | **Active** (implemented in Python parent via `ctypes` `_KillOnCloseJob`; `buadive-uia::KillOnCloseJob` available for future nested `uia-helper` isolation) | `nikki/agent/drivers/rust_ctl.py` |
| Timeouts & cancellation | **Active** (bounded line reader 64 KiB, per-request `timeout_ms` clamped `[100, 10000]`, fast-path `stop_release_inputs` + atomic `cancel_gen`) | `native/nikki-ctl/src/main.rs` & `rust_ctl.py` |
| Native input injection (`SendInput`, click, type, hotkey, drag, scroll) | **Deferred (Phase 2+)** | Not exposed in `nikki-ctl`; `RustControlDriver` raises `NotSupported` |
| Browser tab discovery / switching (`list_browser_tabs`, `activate_browser_tab`) | **Deferred (Phase 2+)** | Stripped from `SafeSnapshot` in Phase 1 |
| Visual change detection (`cv_watch`, 96×54 luma+Sobel tile diff) | **Deferred (Phase 2+)** | Already linked via `buadive-cursor`; not exposed yet |
| `UiaEventWatcher` (`SetWinEventHook` foreground/focus hooks) | **Deferred (Phase 2+)** | Available in `buadive-uia::watcher` |
| BUADive desktop UI, voice, providers, LLM harness | **Permanently excluded** | Not linked or built |

---

## 4. Security Adaptation Boundaries

1. **No LLM → sidecar path:** Only Python code calling through `ComputerDriver` (behind `gateway.run_action()` and `ApprovalBroker`) invokes `RustControlDriver`.
2. **Strict protocol allowlist:** `nikki-ctl` parses only `ping`, `observe`, `list_windows`, `query_controls`, `query_focused`, `stop_release_inputs`, and `shutdown`. Unknown ops (e.g., `shell_exec`, `switch_tab`), unknown argument keys, invalid types/bounds, invalid IDs, and lines > 64 KiB are rejected with structured errors.
3. **Defense-in-depth window blocking:** Both Nikki's `window_guard` (Python) and `nikki-ctl` (Rust) block `consent`, `logonui`, `credentialuibroker`, `lockapp`, admin tools (`taskmgr`, `regedit`, `mmc`, `secpol`, `gpedit`), password managers (`1password`, `bitwarden`, `keepass`, `keepassxc`, `lastpass`, `dashlane`, `enpass`, `nordpass`, `roboform`, `protonpass`, `keeper`, `keypass`), `Credential Dialog Xaml Host`, and excluded PIDs (`--exclude-pid <nikki_pid>`).
4. **Secret / value redaction:** All raw UI control `value` strings are suppressed in `nikki-ctl` responses (emits only `has_value: bool` and `is_protected: bool`). Nodes matching password/secret keywords (`password`, `passwd`, `pwd`, `cvv`, `cvc`, `otp`, `one-time`, `token`, `secret`, `security code`, `ssn`, `aadhaar`, `iban`, `credit card`, whole-word `pin`) are marked `is_protected: true`; UIA password nodes also have `name` replaced with `"[protected]"` and `automation_id` cleared.
5. **No secret leakage to child env:** `RustControlClient.start()` spawns `nikki-ctl.exe` using `nikki.core.child_env.child_env(nikki_settings=False)` and `CREATE_NO_WINDOW`.
6. **No stdout pollution:** `nikki-ctl` never attaches a stdout `tracing` subscriber; stdout carries strictly one JSON object per line.
7. **Explicit failure semantics:** Missing binary (`sidecar_missing`), crash (`sidecar_crashed`), timeout (`sidecar_timeout`), malformed JSON (`sidecar_protocol_error`), and blocked window (`blocked_window`) never report success and never silently fall back to Python.
8. **Future CI/packaging note:** Because `external/` is gitignored in Nikki, a later phase must either vendor `buadive-{core,uia,cursor}` (with MIT license text verified) or pin an upstream submodule/commit, and add `nikki-ctl.exe` as an optional binary in `packaging/nikki.spec`.
