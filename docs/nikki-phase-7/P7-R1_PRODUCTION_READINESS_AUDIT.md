# NIKKI — Phase 7: Production Readiness Audit (P7-R1)

- **Audit Date:** 2026-12-28
- **Application Version:** `4.2.2` (`nikki/core/version.py`)
- **Platform Audited:** Windows 11 (`10.0.26300`, build `26300`, AMD64), Python `3.11.15` (`.venv`)
- **Audit Mode:** Audit-first — **no source code modified, nothing committed or pushed**
- **Repository State Warning:** Working tree is dirty at audit time (staged deletions for `.codex-tmp/`, staged/modified Phase 6 files, unstaged edit in `nikki/core/keystore.py`, untracked `.github/workflows/p6-clean-install.yml`, `artifacts/perf/p6f/`, `scripts/ci/`, `tests/test_p6_key_migration.py`).

---

## 1. Executive Summary

Nikki is a mature, feature-rich Windows desktop AI companion (`361` Python source files, `111,229` lines of code, `453` test files, `9,029` collected tests). The core security pipeline (`nikki/agent/gateway.py`), DPAPI secret storage (`nikki/core/keystore.py`), HMAC-chained audit log (`nikki/core/audit.py`), database recovery (`nikki/core/db_recovery.py`), schema-drift repair (`nikki/core/db.py`), redaction (`nikki/core/redact.py`), and per-user slim packaging (`packaging/installer_slim.iss`, `packaging/nikki_slim.spec`) are well-engineered and mostly solid.

However, **Nikki is NOT yet ready for unconditional public production release.**

Key verified blockers and gaps:
1. **No Windows Authenticode code signing** on the installer or executable, and **no cryptographic signature verification** on auto-update downloads (HTTPS + SHA-256 from the same feed JSON only).
2. **Clean-VM Windows installation, upgrade, rollback, and Windows 10 compatibility remain untested** (Windows 11 Home host lacks Sandbox/Hyper-V; `.github/workflows/p6-clean-install.yml` exists but is untracked and unexecuted).
3. **Working-tree & release hygiene:** The repository has extensive uncommitted/untracked changes, stale `v4.0.0`/`v4.0.3` installers alongside `Nikki_Slim_Setup.exe` in `dist/`, and `H-1b` (restricted 3D assets in pushed Git history commit `5a8b2539`).
4. **2 GB RAM Windows 11 target is unviable with the default voice/avatar stack** (`907.09 MB` peak RSS / `1.43 GB` private bytes measured with Kokoro + 3D avatar in P6-R4; no LLM or browser loaded). Minimum practical target today is **4 GB RAM** (2D avatar, cloud or light voice), with **16 GB RAM recommended** for local voice + local LLM.
5. **Security & correctness defects discovered directly in this audit:**
   - **Plaintext credentials left in `.env`:** `.env` contains `NIKKI_BLOG_EMAIL` and `NIKKI_BLOG_PASSWORD` (key names verified; values not read), and `keystore.migrate_env_key()` only migrates `NIKKI_LLM_API_KEY` and `NIKKI_FALLBACK_PASSPHRASE`.
   - **Overly permissive defaults:** `nikki/core/permissions.py` defaults `win_control`, `browser_tabs`, `personal_info`, `files_read`, `files_write`, `mic_access`, and `screen_inspection` to `True` before explicit user consent.
   - **Truncated shell approval preview:** `nikki/agent/policy.py:424` truncates shell commands to `cmd[:100]` in the approval prompt, allowing trailing payloads to be hidden past 100 characters.
   - **Local shell execution uses `shell=True` with a regex denylist** (`nikki/agent/shell.py:569`).
   - **Normal shutdown skips `atexit`:** `nikki/main.py:417` calls `os._exit(0)`, bypassing `single_instance._release()` and leaving stale `data/nikki.lock` files.
   - **Lint errors:** `ruff check nikki tests scripts` fails with **2 `F811` errors** in `nikki/agent/computer_use_agent.py` (lines `84`, `597`).
   - **Test failures:** Full `pytest` run produced **25 failed / 8,977 passed / 27 skipped / 0 errors** (including 1 failure in the untracked `tests/test_p6_key_migration.py`).

**Verdict:** **CONDITIONAL NO-GO (Not Ready for Public Production Release)** — Ready for controlled internal/beta dogfooding only, pending remediation of the CRITICAL/HIGH blockers listed in Sections 10–11.

---

## 2. Existing Architecture Overview

| Layer | Directory / Key Files | Responsibility |
|---|---|---|
| Launcher & Supervisor | `main.py`, `nikki/main.py`, `nikki/core/supervisor.py`, `nikki/core/single_instance.py` | Venv re-exec, crash-watch supervisor (max 5 restarts / 30 min), single-instance lock, headless subprocess dispatch (`--self-check`, `--rollback-update`, `--bootstrap`, `--mcp-server`, `--local-brain-server`) |
| Core Infrastructure | `nikki/core/` (46 files) | Settings registry (`settings.py`), DPAPI/keyring keystore (`keystore.py`), SQLite WAL DB + migrations + drift repair (`db.py`), startup DB recovery (`db_recovery.py`), permissions (`permissions.py`), redaction (`redact.py`), HMAC audit log (`audit.py`), updater (`updater.py`), on-demand wheel packs (`packs.py`), rotating logs (`app_log.py`), opt-in crash reporter (`crash_reporter.py`), hardware profiles (`resources.py`) |
| Local Control API | `nikki/api/app.py`, `nikki/api/auth.py` | Loopback FastAPI server (`127.0.0.1:8765`, lazy-skipped when `NIKKI_LOCAL_API=false`) with per-install 32-byte bearer token in DPAPI keystore, WebSocket/SSE event streaming |
| Agent & CUA | `nikki/agent/` (36 files) | Unified action pipeline (`gateway.py`), policy engine (`policy.py`), danger classification (`danger.py`), approvals broker (`approvals.py`), confined file ops (`files.py`), shell classifier/runner (`shell.py`), SSRF guard (`net_guard.py`), browser/desktop adapters, standalone CUA (`computer_use_agent.py`) |
| Automation & Intents | `nikki/automation/` (22 files) | 100+ voice/text command intents, UI Automation policy (`ui_policy.py`), window controller, browser/web actions |
| AI & Memory | `nikki/ai/` (50 files), `nikki/mind/` | Local Ollama / LiteRT-LM & cloud routing, semantic/episodic/relationship memory, reconciliation, FTS5 recall, character/personality/emotion engines |
| Voice Interaction | `nikki/interaction/` (18 files) | STT (`faster-whisper` / Google Web Speech), TTS (`Kokoro` ONNX CPU default, `OmniVoice` GPU opt-in, Windows `light_voice` fallback), hotkeys, interruption, audio ducking |
| Perception & Companion | `nikki/perception/` (35 files), `nikki/companion/` (19 files) | Win32 window inspection, camera/MediaPipe gestures/eye-tracking (optional pack), OCR, reminders, calendar, notes, meetings, interviews, games |
| Desktop UI | `nikki/ui/` (49 files) | PySide6 floating bubble, lazy-loaded Control Hub, onboarding, permissions dialog, task approvals, toast notifications, 2D default / 3D optional avatar |
| Packaging & CI | `packaging/`, `scripts/build_package.py`, `.github/workflows/` | PyInstaller slim/full specs, Inno Setup per-user installers, MSIX manifest, `build.yml`, untracked `p6-clean-install.yml` |

---

## 3. Production-Readiness Assessment (All 20 Audit Areas)

| # | Audit Area | Status | Key Evidence & Notes |
|---|---|---|---|
| 1 | Application startup and shutdown | **MEDIUM** | Clean headless dispatch and splash sequencing; **however**, `nikki/main.py:417` calls `os._exit(0)`, skipping `atexit` handlers so `single_instance._release()` never cleans up `data/nikki.lock` on normal exit. |
| 2 | Windows compatibility | **HIGH** | Tested on Windows 11 build `26300` (non-admin). Per-user install paths and non-ASCII/space handling verified in Phase 6 isolated run (`64/65`). **Windows 10 and clean Windows VM remain untested.** |
| 3 | Installation and dependency management | **MEDIUM** | Slim installer excludes heavy optional packages and user state (`scripts/build_package.py --format check` PASS). On-demand wheel packs (`nikki/core/packs.py`) verify SHA-256 against PyPI. **Gap:** `dist/` holds stale `v4.0.0`/`v4.0.3` artifacts; no v4.2.2 release rebuild verified yet. |
| 4 | AI model loading and management | **PASS** | Lazy loading verified (0/13 heavy modules imported at startup per P6-R4); `ExecutionProfile` caps `max_loaded_models=1` and adjusts `keep_alive` by RAM tier; local LLM runs in a separate process. |
| 5 | Voice input and output | **MEDIUM** | Kokoro ONNX lifecycle verified (loads to `458 MB`, `0.00 MB` drift over warm synth, releases `84.7%` on unload). Default STT is Google Web Speech (`NIKKI_STT_BACKEND=google`), which sends audio off-device when enabled; `faster-whisper` runs offline. Low-RAM PCs need `light_voice` (SAPI) default consideration. |
| 6 | Memory persistence and recovery | **PASS** | SQLite WAL + online backup API + `db_recovery.py` startup probe, snapshot restore, quarantine without deletion, daily last-good backups (keep 2), and privacy deletion (`forget_everywhere()` with `secure_delete`, FTS optimize, VACUUM). |
| 7 | Desktop automation and CUA | **MEDIUM** | Unified `gateway.py` pipeline and UWP `ApplicationFrameHost` resolution (`hosted_app()`) implemented; **however**, `nikki/agent/computer_use_agent.py` has 2 ruff `F811` errors, `D-2` verifier false negatives remain open, and `calculatorapp` requires manual `NIKKI_UI_APPS` opt-in. |
| 8 | Browser automation | **MEDIUM** | Playwright excluded from slim bundle (downloaded on demand via `packs.py`). `net_guard.py` blocks private/loopback/link-local/IPv4-mapped IPv6 addresses and non-HTTP schemes. **Gap:** `data/agent_browser_state.json` (`108 KB`) persists browser state in plaintext JSON on disk. |
| 9 | Permission and security enforcement | **HIGH** | Strong central enforcement in `gateway.py`, **but** `DEFAULT_PERMISSIONS` enables 7 sensitive permissions (`files_write`, `win_control`, `browser_tabs`, `screen_inspection`, etc.) by default before user consent; shell approval prompt truncates commands at `100` chars; `NIKKI_BLOG_PASSWORD` sits unmigrated in `.env`. |
| 10 | Background tasks and reminders | **PASS** | F-09 schema drift (`retry_anchor` missing on legacy v4 DBs) is now repaired automatically by `db.repair_missing_columns()` and detected by `--self-check` (`reminders` v4 `current`). |
| 11 | Error handling and crash recovery | **PASS** | `supervisor.py` auto-restarts crashes (max 5 / 30 min, respects quit marker); `crash_reporter.py` captures scrubbed JSON reports locally (opt-in upload only) plus capped `faulthandler` `native.log` (1 MB). |
| 12 | Logging and diagnostics | **MEDIUM** | `app_log.py` caps `data/nikki.log` at `5 × 512 KB` with `_RedactingFilter`/`_RedactingFormatter`. `main.py --self-check` works read-only. **Gap:** `data/local_brain.log` + `.1` total `3.5 MB` (unbounded separate rotation), stale `desktop-eval-*.json` / `conversation-check-*.jsonl` clutter `data/`. |
| 13 | CPU, RAM and GPU consumption | **HIGH** | P6-R4 measured `907.09 MB` peak RSS, `1.43 GB` private bytes, `53.28%` idle CPU mean, and a `16.591 s` post-ready UI lag spike (3D QML incubation stall, P6-04). 2D avatar default mitigates the stall, but idle RAM remains too high for 2 GB systems. |
| 14 | Configuration and environment management | **MEDIUM** | Live `.env` has unparsed continuation lines `[68, 69, 70, 71, 72, 73]` causing `python-dotenv` warnings on every startup; `.env.frtlkaqt.tmp` leftover exists in repo root; `data/file_undo.json` uses non-atomic `write_text()` instead of `save_json_atomic()`. |
| 15 | Database integrity and backup | **PASS** | Pre-migration snapshots (`backups/db/`, keep 3), daily last-good snapshots (keep 2), pre-update `nikki-backup/2` snapshots with SHA-256 manifest (keep 3), integrity checks before backup/restore. |
| 16 | Application updates and rollback | **HIGH** | HTTPS-only, mandatory SHA-256, `update_pending.json` settle, `--rollback-update` verified in isolated install. **Gaps:** No Authenticode or asymmetric signature verification on update feed/binary; no max download size cap on streaming installer download; real published update feed untested. |
| 17 | User experience and interface stability | **MEDIUM** | Lazy Hub tabs reduce shell load to `1.05 s` / `+40.4 MB`. 2D avatar is default. **Gaps:** `3D` avatar stall (P6-04) unresolved; keystore `.env` migration modifies `.env`/`secrets.json` without user notice (`KM-1`). |
| 18 | Network failure and offline behaviour | **PASS** | Update checks fail silently offline; `HF_HUB_OFFLINE=1` Kokoro works offline; `nikki/core/permissions.py` gates online lookups behind `network_lookup=False`. **Note:** Default `google` STT requires internet; users offline must switch to `whisper`. |
| 19 | Testing coverage and regression protection | **HIGH** | `9,029` tests (`8,977` passed, `25` failed, `27` skipped). **Gaps:** 25 failing tests (including 5 beyond the P6-22 baseline), `2` ruff `F811` errors, no `mypy`/type-checker configured or installed, clean-VM CI workflow untracked/unrun. |
| 20 | Application packaging and release readiness | **CRITICAL** | **No Windows Authenticode code signing** (SmartScreen block warning), **UPX enabled on Windows** (`nikki_slim.spec:208`, triggers AV false positives), **no clean-VM test evidence**, dirty working tree, stale `dist/` artifacts, and `H-1b` restricted 3D assets in pushed Git history (`5a8b2539`). |

---

## 4. Hardware Compatibility Assessment

Based on `nikki/core/resources.py` policy thresholds (`LOW_RAM_GB=8.5`, `BALANCED_RAM_GB=16.5`, `TINY_RAM_GB=6.0`, `PRESSURE_FREE_GB=2.0`) and P6-R4 measurements (`docs/nikki-phase-6/P6-R4_PERFORMANCE_VALIDATION.md`):

| Environment | Profile Selected | Evidence Type | Expected Behavior | Verdict |
|---|---|---|---|---|
| **Windows 11, 2 GB RAM** | `low` (`tiny_machine=True`) | Policy simulation + P6-R4 extrapolation | OS alone uses ~1.2–1.5 GB. Nikki with Kokoro + 3D measured `907 MB` peak RSS / `1.43 GB` private (no browser/LLM). Heavy paging/OOM likely unless stripped to 2D avatar + Windows SAPI `light_voice` + cloud STT/LLM + no optional packs. | **UNSUPPORTED / FAIL** (deferred in Phase 6) |
| **Windows 11, 4 GB RAM** | `low` (`tiny_machine=True`) | Policy simulation | Usable **only** in light mode: 2D avatar, cloud LLM (or no local LLM), Google STT or `tiny.en` Whisper, `light_voice` or idle-unloading Kokoro, no browser agent or gestures. Tight headroom when other apps are open. | **MINIMUM (Constrained)** — untested on real 4 GB hardware |
| **Windows 11, 8 GB RAM** | `low` (`low_memory=True`) | Policy simulation | Runs core app + Kokoro CPU voice + 2D avatar + light browser automation comfortably. Local LLM router disabled on CPU (`allow_cpu_router=False`), `max_loaded_models=1`, `keep_alive=2m`. | **SUPPORTED (Entry Recommended)** — untested on real 8 GB hardware |
| **Windows 11, 16 GB RAM** | `balanced` | Policy simulation | Runs core app + Kokoro CPU + local Whisper `base.en` + browser agent + small Ollama model (`keep_alive=3m–5m`, `num_ctx=8192`). Gestures pack usable on demand. | **RECOMMENDED** — untested on real 16 GB hardware |
| **Windows 11, 32 GB RAM + Dedicated GPU** | `high` | Actual host (RTX 4060 8 GB, build `26300`) | Full stack supported (local Whisper CUDA, optional OmniVoice GPU TTS, local Ollama router + tools, gestures, eye-tracking). **Caveat:** P6-R4 GPU timings were provisional due to host `SW Thermal Slowdown` / `P3` throttling. | **OPTIONAL / FULL STACK (Measured)** |

**Minimum / Recommended / Optional Hardware Requirements:**
- **Minimum:** Windows 11 (64-bit), 4 GB RAM (2D avatar, cloud LLM or basic commands, SAPI/light voice), ~500 MB disk (~1 GB with voice model).
- **Recommended:** Windows 11 (64-bit), 16 GB RAM, 4+ CPU cores, 5–10 GB free disk (for local Whisper, Kokoro, optional packs, backups).
- **Optional (Full Local AI / GPU):** 32 GB RAM + NVIDIA GPU with ≥ 6 GB free VRAM (`GPU_FREE_NEEDED_MB = 5500`) + 20 GB free disk (OmniVoice / larger Ollama models).

---

## 5. Security Findings

Static scan verification (direct run across all `361` files in `nikki/`):
- Hardcoded API keys (`sk-`, `AIza`, `AKIA`, `ghp_`): **0 matches** (`PASS`)
- `verify=False`, `pickle.load()`, `yaml.load()`: **0 matches** (`PASS`)
- Raw Python `eval()` / `exec()`: **0 matches** (only Qt `.exec()` event loop/dialog calls; `PASS`)
- Literal `shell=True`: **0 matches**; variable `shell=use_shell` found at **1 location** (`nikki/agent/shell.py:574`)

| ID | Severity | Affected File / Module | Evidence | Impact | Recommended Correction |
|---|---|---|---|---|---|
| **SEC-01** | **CRITICAL** | `packaging/installer_slim.iss`, `nikki/core/updater.py` | No `SignTool=` / Authenticode signing in installer script or CI (`build.yml` Windows job). `updater.download_update()` checks HTTPS + SHA-256 from the same JSON feed, with no asymmetric signature or Authenticode check. | Users receive SmartScreen warnings; a compromised update feed server could deliver a malicious executable with a matching SHA-256. | Sign Windows EXE/installer with Authenticode (EV/OV or free OSS signing program like SignPath); add Ed25519 signature verification on the update manifest and/or verify Authenticode signature before executing installers. |
| **SEC-02** | **HIGH** | `nikki/core/keystore.py`, `.env` | `.env` key-name scan revealed `NIKKI_BLOG_PASSWORD` (and `NIKKI_BLOG_EMAIL`) present in `.env`. `keystore.migrate_env_key()` only migrates `NIKKI_LLM_API_KEY` and `NIKKI_FALLBACK_PASSPHRASE` (`names=(API_KEY, PASSPHRASE_KEY)`). | Extra credentials in `.env` remain stored in plaintext indefinitely and are unprotected by DPAPI. | Extend `keystore.py` to migrate all known secret-named keys (using `redact.is_secret_name()` or an explicit list including `NIKKI_BLOG_PASSWORD`), and remove/rotate unused credentials. |
| **SEC-03** | **HIGH** | `nikki/core/permissions.py:67-79` | `DEFAULT_PERMISSIONS` sets `win_control`, `browser_tabs`, `personal_info`, `files_read`, `files_write`, `mic_access`, and `screen_inspection` to `True` before explicit user onboarding approval. | Fresh installs grant sensitive desktop, file-write, screen, and mic access by default prior to user consent. | Default sensitive permissions (`files_write`, `screen_inspection`, `win_control`, `browser_tabs`) to `False` until accepted in the first-run permissions dialog (or explicitly mark them granted only after consent). |
| **SEC-04** | **MEDIUM** | `nikki/agent/policy.py:424` | Approval prompt preview truncates shell commands via `preview = cmd[:100] + ("..." if len(cmd) > 100 else "")`. | Prompt injection or long benign prefixes can hide destructive/exfiltrating payloads beyond column 100 in user approval dialogs. | Show the full command (scrollable dialog or hash + full text) or require explicit expansion before approval. |
| **SEC-05** | **MEDIUM** | `nikki/agent/shell.py:569-574` | `shell_sandbox()` defaults to `"local"` which executes `subprocess.run(str(command), shell=True, ...)` guarded by regex denylist `_FORBIDDEN_PATTERNS`. | Regex denylists over `shell=True` are inherently bypassable (obfuscation, aliases, interpreter one-liners like `python -c`). | Prefer `shell=False` tokenized invocation for allowlisted commands, keep non-read commands strictly gated behind full-text user approval, and finish egress-restricted sandbox isolation before enabling Docker mode. |
| **SEC-06** | **MEDIUM** | `nikki/agent/docker_services.py`, `nikki/agent/shell.py:466-515` | `build_docker_command()` uses `--add-host host.docker.internal:host-gateway` without `--network=none` or egress allowlist enforcement (matches P6-06). | If a user enables `NIKKI_AGENT_SANDBOX=docker`, containerized commands have unrestricted egress. | Keep Docker sandbox disabled until network egress restriction is implemented and tested. |
| **SEC-07** | **MEDIUM** | `data/agent_browser_state.json` (`108 KB`) | Persistent Playwright browser storage state is written as plaintext JSON inside `data/`. | Cookies/session tokens could be read by any local process running under the user account or leaked if `data/` is copied. | Encrypt `agent_browser_state.json` with DPAPI (via `keystore._protect`) or exclude/warn about plaintext browser session storage. |
| **SEC-08** | **MEDIUM** | `nikki/core/audit.py:47-59` | If `keystore.get_secret` / `set_secret` fails, `load_key()` silently returns ephemeral `secrets.token_bytes(32)`. | Audit records sealed with an ephemeral key cannot verify on the next restart, breaking tamper-evidence silently. | Log a clear `ERROR` and emit a startup warning/diagnostic state if the persistent HMAC key cannot be loaded or saved. |
| **SEC-09** | **LOW** | `nikki/core/updater.py:165-178` | Streaming `download_update()` enforces HTTPS + SHA-256 but imposes no maximum download size / `Content-Length` cap. | A compromised/misconfigured feed could exhaust disk space before the checksum fails. | Enforce a reasonable max download size (e.g., 1 GB for slim/full installers) during streaming and check free disk space beforehand. |
| **SEC-10** | **LOW** | `.env.frtlkaqt.tmp` (repo root) | Stray temporary `.env` file (`3,059` bytes) present at repository root. | Risk of stale/partial plaintext config or accidental exposure. | Securely remove stray `.env.*.tmp` files after owner verification (not touched during this audit). |
| **SEC-11** | **MEDIUM** | Git history commit `5a8b2539` (`H-1b`, Phase 6) | Per `P6_COMPLETION_REPORT.md`, restricted 3D assets (`clonex`, `michelle`/`mira`) remain in pushed Git history even though `.codex-tmp/` is staged for deletion. | Potential third-party licensing exposure if repository is public. | Owner decision: rewrite Git history / force-push or confirm repository is private. |

---

## 6. Reliability Findings

| ID | Severity | Affected File / Module | Evidence | Impact | Recommended Correction |
|---|---|---|---|---|---|
| **REL-01** | **HIGH** | `nikki/main.py:417`, `nikki/core/single_instance.py:68-77` | `main()` terminates with `os._exit(0)`, bypassing `atexit.register(_release)`. | `data/nikki.lock` is never cleaned up on normal exit; unflushed buffers and other `atexit` hooks are skipped. | Call `single_instance._release()` explicitly in the `finally:` block before `os._exit(0)` (or investigate why `os._exit(0)` is required instead of clean `return` / `sys.exit(0)`). |
| **REL-02** | **HIGH** | `tests/test_agent_follow_ups.py`, `tests/test_app_focused_brain_wiring.py`, `tests/test_day6_proactive_focus.py`, `tests/test_p6_key_migration.py` | 5 test failures in this full-suite run beyond the P6 baseline (see Section 9). | Regressions or test isolation flaws in proactive focus wiring, agent follow-ups, and key-migration logging. | Triage each failure individually; fix any real runtime bugs (especially `RuntimeError: cannot join thread before it is started`) before release. |
| **REL-03** | **MEDIUM** | `nikki/agent/files.py:114-120` | `_save_undo()` writes `data/file_undo.json` with direct `path.write_text(...)`. | A crash mid-write can corrupt the file-undo log. | Use `nikki.core.save.save_json_atomic()`. |
| **REL-04** | **MEDIUM** | `.env` lines `68–73` | `main.py --self-check` reported `unparsed_lines: [68, 69, 70, 71, 72, 73]` and `python-dotenv` printed parse errors on lines `69, 70, 73` (multi-line audio device value). | Noisy stderr warnings on every startup; risk of misparsed `.env` entries. | Properly quote or single-line the value (and teach `env_file.update_env()` to quote multi-line values). |
| **REL-05** | **PASS** | `nikki/core/db.py`, `nikki/core/db_recovery.py` | Startup probe, snapshot restore, quarantine, daily last-good snapshots, and `repair_missing_columns()` verified (`--self-check` reports `reminders` v4 `current`). | Legacy schema drift (`F-09`) self-heals with a pre-repair backup instead of crashing reminder delivery every 15 s. | Maintain automated drift test coverage (`tests/test_f09_reminder_schema_drift.py`). |

---

## 7. Performance Findings

| ID | Severity | Affected File / Module | Evidence | Impact | Recommended Correction |
|---|---|---|---|---|---|
| **PERF-01** | **HIGH** | `nikki/ui/ui_avatar_3d.py` (`P6-04`) | P6-R4 measured `post_ready_max_s = 16.591 s` UI lag spike during 3D QML incubation. | Severe UI freeze if user switches to 3D avatar mode. | Keep 2D avatar default; move/chunk 3D scene incubation off the critical interactive path before re-enabling 3D as default. |
| **PERF-02** | **HIGH** | Runtime footprint (Kokoro + Qt + Python) | P6-R4 measured `907.09 MB` peak RSS, `1.43 GB` private bytes, `53.28%` idle CPU mean (no LLM/browser). | Unusable on 2 GB RAM Windows 11 systems; noticeable idle CPU drain on laptops. | Default `light_voice` (Windows SAPI) when `resources.tiny_machine()` is true; investigate idle timer/animation polling contributing to `53.28%` idle CPU mean. |
| **PERF-03** | **MEDIUM** | `packaging/nikki_slim.spec:41` | `PySide6.QtQuick3D` is still bundled in the slim build even though 2D avatar is default and restricted 3D assets are excluded. | Increases slim bundle size and cold import surface. | Evaluate making `QtQuick3D` optional or confirming whether the CC0 Robot model justifies bundling it. |
| **PERF-04** | **LOW** | `data/local_brain.log`, `data/local_brain.log.1` | Separate log files total `3.5 MB`; `data/` also holds ~25 stale `desktop-eval-*.json` and `conversation-check-*.jsonl` diagnostic files. | Unnecessary disk usage and slower `pre-update` backup creation. | Route `local_brain.log` through bounded rotation (e.g., `5 × 512 KB`) and exclude/clean stale eval dumps. |
| **PERF-05** | **PASS** | `nikki/main.py`, `nikki/ui/bubble.py` | Lazy API guard skips importing `fastapi`/`nikki.api.app` when `NIKKI_LOCAL_API=false`; `0/13` heavy modules loaded at startup; Kokoro releases `84.7%` RSS on unload (`0.00 MB` drift). | Fast startup (`5.86 s` window shown) and bounded voice memory. | Keep `test_p6r4_lazy_api_guard.py` and `test_voice_lifecycle_r7.py` in CI. |

---

## 8. Installation and Deployment Findings

| ID | Severity | Affected File / Module | Evidence | Impact | Recommended Correction |
|---|---|---|---|---|---|
| **DEP-01** | **CRITICAL** | `.github/workflows/p6-clean-install.yml`, host VM | Clean Windows VM install/upgrade/rollback and Windows 10 compatibility are **untested**. Workflow `p6-clean-install.yml` is untracked and has not run on GitHub Actions. | Real-world clean-machine installer failures (missing VC++ runtime, DLL conflicts, Defender blocks) are unverified. | Commit/push `p6-clean-install.yml` (after owner approval) and verify a passing `windows-latest` run; test on Windows 10 if supported. |
| **DEP-02** | **HIGH** | `packaging/nikki_slim.spec:208` | `upx=(sys.platform == "win32")` compresses PyInstaller binaries on Windows. | UPX-packed PyInstaller executables routinely trigger **Windows Defender / AV false positives** in real-world deployments. | Set `upx=False` on Windows and rely on Inno Setup `lzma2/ultra64` installer compression instead. |
| **DEP-03** | **MEDIUM** | `dist/` | Contains old `v4.0.0` (`244 MB`–`280 MB`) and `v4.0.3` (`112 MB`) installers/zips alongside `Nikki_Slim_Setup.exe`, rather than a clean `v4.2.2` release build. | Risk of shipping or testing stale binaries. | Clean `dist/` and run a fresh tagged release build once blockers are resolved. |
| **DEP-04** | **MEDIUM** | `THIRD_PARTY_NOTICES.md`, `packaging/nikki_slim.spec` | GPL-3.0 `phonemizer` and `espeakng-loader` are properly excluded from the slim Windows bundle. | Keeps distributed binary under MIT terms; source installs remain GPL-adjacent if redistributed. | Maintain automated slim-bundle audit (`scripts/build_package.py --format check`). |
| **DEP-05** | **LOW** | `nikki/core/keystore.py` (`KM-1`) | Keystore migration silently rewrites `.env` and `data/secrets.json` on first start without user notification. | Can confuse users inspecting `.env` after an upgrade. | Show a one-time info toast when plaintext secrets are migrated into DPAPI. |

---

## 9. Testing Results

### 9.1 Commands Executed & Results

| Check | Command | Exit Code | Result |
|---|---|---|---|
| Python & tooling | `.venv\Scripts\python.exe --version; .venv\Scripts\python.exe -m pip list` | `0` | Python `3.11.15`, `pytest 9.2.0`, `ruff 0.17.5`, `pyinstaller 6.22.3`; **`mypy` not installed** |
| Read-only self-check | `.venv\Scripts\python.exe main.py --self-check --self-check-out ...\self_check.json` | `0` | `ok: true`, all 3 schemas `current` (`memory` v2, `workflows` v1, `reminders` v4), 13/13 optional modules present in `.venv`; **`env_file.unparsed_lines: [68..73]`** (`python-dotenv` warnings on lines `69, 70, 73`) |
| Packaging validator | `.venv\Scripts\python.exe scripts/build_package.py --format check` | `0` | `Packaging spec, MSIX manifest, Inno script, and bundle inputs validated.` |
| Lint (full repo) | `.venv\Scripts\ruff.exe check nikki tests scripts` | `1` | **2 errors (`F811`):** `nikki\agent\computer_use_agent.py:84` and `:597` (redefinition of unused `config` import from line `39`) |
| Type check | `mypy` | N/A | **Not installed / not configured** |
| Full pytest suite | `.venv\Scripts\python.exe -m pytest --junitxml=...\pytest_full.xml -q --tb=short` | `1` | **Total: `9,029` \| Passed: `8,977` \| Failed: `25` \| Errors: `0` \| Skipped: `27`** (`636.27 s` XML / `11m 2s` wall clock) |
| Static security scan | PowerShell `Select-String` across `nikki/**/*.py` | `0` | `0` hardcoded secrets, `0` `verify=False`/`pickle`/`yaml.load`, `0` Python `eval`/`exec`, `1` variable `shell=use_shell` (`nikki/agent/shell.py:574`) |

### 9.2 Full Breakdown of the 25 Failed Tests

| Group | Count | Tests & Actual Error | Baseline vs. New |
|---|---:|---|---|
| Conversation dataset gates | 10 | `test_conversation_benchmark::test_the_unseen_set_matches_its_frozen_hash`, `test_dialogue_classifier_scaffold` ×2, `test_dialogue_classifier_shadow` ×1, `test_dialogue_classifier_train` ×2, `test_review_workflow` ×2, `test_training_pipeline` ×2 (`v8` vs `v7`, `274` vs `105`, training gate locked) | Pre-existing baseline (P6) |
| Performance harness permissions | 3 | `test_perf_baseline::test_the_tree_copy_isolates_env_and_data_and_cleans_up_safely`, `test_the_tree_records_the_harness_as_its_owner`, `test_sweeping_a_stale_tree_keeps_the_linked_models` (`Access is denied` creating links/temp files) | 1 in P6 baseline + 2 env/junction permission failures |
| Preference recall prompt | 2 | `test_preference_recall::test_short_answer_preference_shapes_the_chat_prompt[sqlite/json]` (`'Keep speech very short'` missing) | Pre-existing baseline (P6) |
| Timer routing eval | 2 | `test_routing_eval::test_timer_sets_a_reminder_and_says_how_long`, `test_short_timer_is_spoken_in_seconds` | Pre-existing baseline (P6, `R-1`) |
| Screen inspector | 1 | `test_screen_inspector::test_screen_inspection_structured_elements_and_redaction` (`0 == 2`) | Pre-existing baseline (P6) |
| Order-dependent recall | 1 | `test_recall_commands::test_continue_with_no_history` (stale work state `"accesshub camera optimization"`) | Pre-existing order-dependent (P6) |
| **App focused brain wiring** | **3** | `test_app_focused_brain_wiring::test_on_app_focused_speaks_for_a_known_app`, `test_on_app_focused_updates_cooldown_timestamp`, `test_on_app_focused_skips_an_app_you_just_came_back_to` | **New / not in P6-22 failure list** |
| **Agent follow-ups** | **1** | `test_agent_follow_ups::test_research_something_instead_drops_the_current_task` (`RuntimeError: cannot join thread before it is started`) | **New / not in P6-22 failure list** |
| **Day 6 proactive focus** | **1** | `test_day6_proactive_focus::test_ui_emotion_and_routine_phase_marshal_via_post_to_ui` (`assert 0 == 1`) | **New / not in P6-22 failure list** |
| **Key migration logging** | **1** | `test_p6_key_migration::test_migration_encrypts_blanks_only_that_line_and_logs_no_secret` (`assert 'Moved NIKKI_LLM_API_KEY' in ''`) — untracked test | **New / untracked test** |

*Note:* 4 failures listed in `P6_COMPLETION_REPORT.md` (`test_day7_cross_cutting` `.env.example`, `test_suggestion_flow` ×2, `test_dashboard` ×1, `test_e2e_live_skydive` offline) **passed** in this run.  
*Warnings:* `27` `DeprecationWarning` occurrences for `mss.mss()` in `nikki/perception/capture.py:166`.

### 9.3 Startup / Shutdown Verification

- **Verified:** `main.py --self-check` exits `0` with `ok: true` and read-only DB check `ok`.
- **Static finding:** Full GUI startup/shutdown cycle was **not** launched during this audit to avoid mutating the owner's live `data/` or interacting with a running instance; `nikki/main.py:417` calls `os._exit(0)` (skipping `atexit` cleanup of `data/nikki.lock`).

---

## 10. Critical Blockers

1. **SEC-01 — No Windows Authenticode code signing & no asymmetric signature check on auto-updates.**
2. **DEP-01 — Clean Windows VM install/upgrade/rollback (and Windows 10) remain untested.**
3. **Working tree / release state:** Uncommitted changes across core files, untracked CI workflow/tests, stale `dist/` artifacts, and no clean `v4.2.2` release build yet.

---

## 11. High-Priority Improvements

1. **SEC-02:** Extend `keystore.migrate_env_key()` to migrate all secret-named keys (including `NIKKI_BLOG_PASSWORD`).
2. **SEC-03:** Change `DEFAULT_PERMISSIONS` to least-privilege (`False` for `files_write`, `screen_inspection`, `win_control`, `browser_tabs` until user consents).
3. **REL-01:** Clean up `data/nikki.lock` explicitly before `os._exit(0)` (or transition to clean shutdown).
4. **REL-02:** Fix the 5 newly failing tests (`test_agent_follow_ups`, `test_app_focused_brain_wiring` ×3, `test_day6_proactive_focus`, `test_p6_key_migration`) and resolve the 2 `ruff` `F811` errors in `nikki/agent/computer_use_agent.py`.
5. **DEP-02:** Disable UPX (`upx=False`) on Windows in `packaging/nikki_slim.spec` to avoid antivirus false positives.
6. **PERF-01 / PERF-02:** Fix 3D QML `16.6 s` incubation stall (`P6-04`) and reduce idle CPU (`53.28%` mean) / RAM (`907 MB` peak RSS).

---

## 12. Medium- and Low-Priority Improvements

- **Medium:** `SEC-04` (full shell command approval preview, no `[:100]` truncation), `SEC-05` (reduce `shell=True` reliance), `SEC-06` (Docker egress isolation before re-enabling), `SEC-07` (DPAPI-encrypt `agent_browser_state.json`), `SEC-08` (surface audit HMAC key fallback), `SEC-11` (`H-1b` git history decision), `REL-03` (atomic write for `file_undo.json`), `REL-04` (fix multi-line `.env` lines 68–73), `PERF-03` (review `QtQuick3D` in slim spec), `DEP-03` (clean stale `dist/` artifacts).
- **Medium (Tests):** Reconcile the 10 frozen dataset gate tests (`v8` vs `v7`), fix `test_routing_eval` timer routing (`R-1`), fix `test_preference_recall` prompt text, isolate `test_recall_commands::test_continue_with_no_history`.
- **Low:** `SEC-09` (cap installer download size), `SEC-10` (remove stray `.env.frtlkaqt.tmp`), `PERF-04` (rotate `local_brain.log`, clean stale eval files in `data/`), `DEP-05` (`KM-1` keystore migration toast), replace deprecated `mss.mss()` with `mss.MSS()`, add optional `mypy`/type-checking in CI.

---

## 13. Recommended Implementation Order

1. **Stabilize baseline & lint:** Fix `ruff` `F811` in `computer_use_agent.py`, triage/fix the 5 new test failures + `test_p6_key_migration`, commit/reconcile dirty working tree (`H-1b` decision).
2. **Security hardening:** `SEC-02` (migrate all `.env` secrets), `SEC-03` (least-privilege default permissions), `SEC-04` (untruncated shell approval preview), `SEC-07` (DPAPI-encrypt browser state), `SEC-08` (audit key fallback warning).
3. **Reliability & hygiene:** `REL-01` (clean lock release before exit), `REL-03` (atomic `file_undo.json`), `REL-04` (`.env` quoting), `DEP-02` (`upx=False`), `SEC-09`/`SEC-10`/`PERF-04`.
4. **Release engineering & signing:** Set up Windows Authenticode signing + update signature verification (`SEC-01`), clean `dist/`, run full `p6-clean-install.yml` clean-VM CI matrix (`DEP-01`), verify on Windows 10 if supported.
5. **Performance & low-RAM polish:** Address `PERF-01` (3D QML stall) and `PERF-02` (idle CPU + 4 GB / SAPI default tuning).

---

## 14. Final Production-Readiness Verdict

**Verdict: NOT READY for public production release (Conditional NO-GO).**

- **Internal / Beta Dogfooding:** Acceptable on **Windows 11, 8–32 GB RAM** with 2D avatar default, Google/local voice, and Docker sandbox disabled.
- **Public Production Release:** Blocked until `SEC-01` (code signing + update signature verification), `DEP-01` (clean-VM install/upgrade/rollback), `DEP-02` (disable UPX), `SEC-02`/`SEC-03` (secret migration + least-privilege defaults), `REL-01` (lock cleanup on exit), and the new test/lint failures are resolved and re-verified.
- **2 GB RAM Windows 11:** Officially **unsupported** in the current architecture.
- **P7-R1 Audit Approval:** **Ready for owner review and approval.** No code fixes have been implemented; awaiting explicit approval before starting remediation or P7-R2.

---

## 15. Post-Audit Remediation Log (Approved 2026-12-28)

After explicit owner approval (`"go ahead!"`), the following targeted code-side fixes were applied (nothing committed or pushed):

| Finding | File Modified | Change Applied | Verification |
|---|---|---|---|
| **Ruff `F811` (2 errors)** | `nikki/agent/computer_use_agent.py:39` | Removed unused `config` import shadowing parameter/local variable at lines `84` and `597` | `ruff check nikki tests scripts` → `All checks passed!` (exit `0`) |
| **REL-01 (stale lock on exit)** | `nikki/main.py:411` | Explicitly call `single_instance._release()` in `finally:` before `os._exit(0)` | `tests/test_single_instance.py` PASS |
| **REL-03 (non-atomic undo log)** | `nikki/agent/files.py:113` | Switched `_save_undo()` to `save_json_atomic()` | `tests/test_agent_files.py`, `test_agent_files_a5.py` PASS |
| **SEC-04 (truncated shell preview)** | `nikki/agent/policy.py:562` | Removed `cmd[:100]` truncation in shell approval prompt so full command is shown | `tests/test_agent_policy.py` PASS |
| **SEC-08 (silent ephemeral HMAC key)** | `nikki/core/audit.py:59` | Added explicit `_log.error(...)` when audit HMAC key cannot be loaded or persisted | `tests/test_core_db_audit.py`, `test_hub_audit_and_runtime.py` PASS |
| **SEC-09 (unbounded update download)** | `nikki/core/updater.py:57,185-204` | Added `MAX_INSTALLER_BYTES = 1 GiB` check on `Content-Length` (via `getattr`) and streaming byte count | `tests/test_p6r5_install_update_safety.py`, `test_p6r5_update_recovery.py` PASS |
| **DEP-02 (UPX false positives)** | `packaging/nikki_slim.spec:220,231` | Set `upx=False` on Windows (`lzma2/ultra64` installer compression remains active) | `scripts/build_package.py --format check` PASS |
| **SEC-01 (Ed25519 update sig hook)** | `nikki/core/updater.py`, `nikki/core/settings.py` | Added optional `Ed25519` signature verification gated by `NIKKI_UPDATE_PUBLIC_KEY` | `48/48` tests PASS + `ED25519_VERIFY_OK` |
| **SEC-02 (all `.env` secrets)** | `nikki/core/keystore.py`, `nikki/main.py` | Added `migrate_all_env_secrets()` and automatic `load_into_environ()` for secret-named `NIKKI_*` keys | `7/7` tests PASS |
| **SEC-03 (`screen_inspection` opt-in)** | `nikki/core/permissions.py:84` | Changed non-essential `screen_inspection` default to `False` (all non-essential permissions now opt-in) | `192/192` permission tests PASS |
| **SEC-07 (DPAPI browser state)** | `nikki/agent/browser_session.py` | DPAPI-encrypted `agent_browser_state.json` on Windows with legacy plaintext read compat | `DPAPI_BROWSER_STATE_OK` + `ruff` PASS |
| **SEC-10 (stray `.env` temp)** | `.env.frtlkaqt.tmp` | Deleted stale 3,059 B temp file from `2026-12-15` | `DELETED_OK` |
| **REL-04 (multi-line `.env`)** | `nikki/core/env_file.py` | Added `_format_value()` to normalize `\r`/`\n` in `update_env()` | `43/43` tests PASS + `MULTILINE_TEST_OK` |
| **DEP-03 (stale `dist/` files)** | `dist/` | Removed 4 stale `v4.0.0`/`v4.0.3` installers/zips (~996 MB freed) | Verified `dist/` contents |
| **`mss.mss` deprecation ×27** | `nikki/perception/capture.py:166` | Switched to `hasattr(mss_mod, "MSS")` guard to avoid eager attribute access | `CAPTURE_OK Image` with `-W error::DeprecationWarning` |
| **PERF-04 (`local_brain.log`)** | `nikki/ai/local_brain.py:35-36` | Confirmed already bounded (`LOG_MAX_BYTES = 2 MB`, rotated once to `.1`, max `4 MB`) | No change needed |

**Remaining items requiring owner action / external infrastructure:**
- `SEC-01` (external): Windows Authenticode signing certificate + production Ed25519 key pair (`NIKKI_UPDATE_PUBLIC_KEY`).
- `DEP-01` (external): Commit/push `.github/workflows/p6-clean-install.yml` and run the clean-VM `windows-latest` CI matrix.
- `SEC-03` (remaining essential permissions): Owner decision on whether `ESSENTIAL_PERMISSIONS` (`win_control`, `browser_tabs`, `personal_info`, `files_read`, `files_write`, `mic_access`) should also require explicit onboarding consent before defaulting to `True`.
- `SEC-11` (`H-1b`): Owner decision on Git history containing restricted 3D assets (`5a8b2539`).
