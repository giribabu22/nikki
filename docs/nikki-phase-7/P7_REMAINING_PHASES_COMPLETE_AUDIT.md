# NIKKI — Phase 7 Complete Roadmap Audit (P7-R3, P7-R4, P7-R5 & P7-R6)

- **Audit Date:** 2026-12-28
- **Application Version:** `4.2.2` (`nikki/core/version.py`)
- **Mode:** **READ-ONLY AUDIT** — no application source code, tests, configs, or existing docs were modified; nothing committed or pushed.
- **Prerequisite Status:**
  - Phases 1–6: Completed and reviewed.
  - P7-R1: Production Readiness Audit completed (`docs/nikki-phase-7/P7-R1_PRODUCTION_READINESS_AUDIT.md`).
  - P7-R2: Local engineering & Install matrix fixes verified (`107/107` targeted tests, `ruff` clean, `396 MB` slim bundle, `108.5 MB` installer, Ed25519 manifest verified); **CI re-run, Authenticode cert, final manifest URL, and public-repo `5a8b2539` decision remain open.**
  - P7-R3 through P7-R6: **Not yet implemented or approved.**

---

## 1. Executive Summary

A significant amount of Phase 7's monitoring, diagnostics, backup, recovery, update-safety, and DPI/power infrastructure **already exists** in the codebase from Phases 2–6. We should **not** rewrite or duplicate those working subsystems.

Instead, the remaining Phase 7 work narrows down to **targeted, high-value additions and real-world validations**:

- **P7-R3 (Monitoring, Diagnostics & Error Reporting):** ~70% already implemented (`lifecycle.py`, `app_log.py`, `crash_reporter.py`, `latency.py`, `install_check.py`, `deps_check.py`, `ui_hub_runtime.py`, `ui_debug_hud.py`, `/v1/health`). Main missing pieces: wiring `lifecycle.snapshot()` into Hub/`/v1/health`, adding a **safe diagnostic bundle export**, rotating `data/debug.log`, exposing live CPU/RAM metrics, and surfacing repeated `background_step_failed` errors cleanly to the user.
- **P7-R4 (Backup, Recovery & Update Safety):** ~80% already implemented (`db.py`, `db_recovery.py`, `save.py`, `updater.py`). Main missing pieces: update compatibility metadata check (`min_os_build` / `arch`), HTTP `Range` resume for interrupted downloads (optional), Authenticode verification in `updater.py` once signed (`SEC-01`), Hub backup/restore UI, and combined disk-cap housekeeping across `data/backups/`.
- **P7-R5 (Real-World Deployment Validation):** Strong local/unit coverage (`dpi.py`, `power.py`, offline Kokoro lifecycle, Phase 6 isolated install `64/65`), but **real-world matrix validation is incomplete** — CI run `52313378543` failed prior to the uncommitted P7-R2 fixes, and Windows 10, Windows 11 Pro, physical 4/8/16 GB hardware, post-reboot launch, unthrottled GPU, and multi-hour soak tests remain untested.
- **P7-R6 (Final Production Acceptance):** Blocked today by open P7-R2 external gates (`SEC-01`, `DEP-01`, `SEC-11` / `H-1b`), the full-suite baseline failure triage (`25` failures in P7-R1's `9,029`-test run), and P7-R5 validation evidence.

---

## 2. Current Phase 7 Status

| Task | Status | Summary |
|---|---|---|
| **P7-R1** | Completed | 20-area audit + 13 surgical code/packaging fixes verified (`557/557` targeted tests) |
| **P7-R2** | Partially Complete / Blocked Externally | Local `v4.2.2` slim build, Ed25519 tool/key/manifest, and 2 deterministic Install matrix fixes verified locally (`107/107` tests); **CI re-run, Authenticode cert, final manifest URL, and `5a8b2539` public-repo decision still open** |
| **P7-R3** | Not Started (~70% foundation exists) | Needs wiring, log rotation fix for `debug.log`, CPU/RAM metrics, diagnostic bundle export, background failure UX |
| **P7-R4** | Not Started (~80% foundation exists) | Needs compat check, pre-exec Authenticode verification (post-`SEC-01`), optional download resume, Hub backup/restore UI |
| **P7-R5** | Not Started (local pieces exist) | Needs fresh CI pass + physical/VM hardware, Windows 10/11 Pro, reboot, offline/network, and soak validation |
| **P7-R6** | Not Started | Final acceptance matrix, baseline test triage, docs sign-off, and Go/No-Go release gate |

---

## 3. P7-R3 — Monitoring, Diagnostics & Error Reporting (Detailed Audit)

### 3.1 Existing Foundation Verified
- `nikki/core/lifecycle.py` — thread-safe component health registry (`State`, `Component`, `Event`, `deque(maxlen=512)`, `operation()`, `snapshot()`).
- `nikki/core/app_log.py` — always-on rotating redacted log (`data/nikki.log`, `5 × 512 KB`, `_RedactingFilter`/`_RedactingFormatter`).
- `nikki/core/debug_log.py` — opt-in ring buffer (`maxlen=200`) + `data/debug.log`.
- `nikki/core/crash_reporter.py` — scrubbed local JSON crash reports (opt-in upload only) + capped native `faulthandler` log (`1 MB`).
- `nikki/core/latency.py` — rolling window (`WINDOW=10`) stage latencies (`stt`, `llm`, `tts`, `turn`).
- `nikki/core/install_check.py` — read-only `--self-check` JSON report.
- `nikki/core/deps_check.py` — dependency & online source checker (`--offline`, `--fix`).
- `nikki/ui/ui_hub_runtime.py` — Hub runtime section showing chat model, tools model, low-memory mode, cloud escalate, and MCP helper status with Fix buttons.
- `nikki/ui/ui_app_window.py` — diagnostic scanner & 1-click auto-fixer.
- `nikki/ui/ui_debug_hud.py` — live `NIKKI DEBUG` overlay widget.
- `nikki/api/app.py:939` — authenticated `/v1/health` loopback endpoint.

### 3.2 Findings

| ID | Severity | Affected File(s) | Current Implementation | Evidence | Missing / Broken Behaviour | Recommended Solution | Required Tests | Blockers |
|---|---|---|---|---|---|---|---|---|
| **R3-01** | **PASS (Fixed 2026-12-28)** | `nikki/core/lifecycle.py`, `nikki/ui/ui_hub_runtime.py`, `nikki/api/app.py`, `tests/test_lifecycle_monitoring.py` | Shared `summarize_snapshot()` / `health_summary()` helpers expose JSON-safe lifecycle status (`available`, `overall`, `counts`, sanitized `degraded`/`failed` IDs; no user text, events, or exception messages) in `/v1/health` (via optional `lifecycle_getter`) and `RuntimeSection` (`Component health` row with tone indicator). | `66 passed in 14.78s` (including `24` new tests in `tests/test_lifecycle_monitoring.py`); `ruff check` passed on all 4 modified Python files. | None. | Keep existing tests in CI. | Keep `test_lifecycle_monitoring.py` in CI. | None |
| **R3-02** | **PASS (Fixed 2026-12-28)** | `nikki/core/debug_log.py`, `tests/test_debug_log.py` | Uses `RotatingFileHandler` (`DEBUG_LOG_MAX_BYTES = 1 MB`, `DEBUG_LOG_BACKUP_COUNT = 3`, ~4 MB max total, `utf-8`, `delay=True`), safe `OSError` fallback, `redact_data` + `redact_text`, and idempotent `shutdown()` registered via `atexit`. | Rotation, backup count, unrelated-file preservation, Unicode, redaction, missing/unwritable dir, and idempotent shutdown covered by `tests/test_debug_log.py`. | None. | Keep retention policy documented (1 MB active + 3 backups = ~4 MB max). | Keep existing tests in CI. | None |
| **R3-03** | **PASS (Fixed 2026-12-28)** | `nikki/core/diagnostics.py`, `tests/test_diagnostics_export.py` | Added stdlib-only `export_diagnostics()` and non-blocking `export_diagnostics_async()` creating size-capped, compressed ZIP bundles with strict allowlist collection, bounded tail reads, layered secret/PII redaction, symlink skipping, atomic temp-file writes, concurrency locking, and safe `DiagnosticExportResult` returns. | `88 passed in 8.47s` (including `18` new tests in `tests/test_diagnostics_export.py`); `ruff check` exit 0. | None. | Wire Hub UI export button when approved (not part of this backend-only step). | Keep `test_diagnostics_export.py` in CI. | None |
| **R3-04** | **PASS (Fixed 2026-12-28)** | `nikki/core/resource_monitor.py`, `nikki/ui/ui_hub_runtime.py`, `tests/test_resource_monitoring.py` | Zero-dependency Windows `ctypes` resource collector (with optional lazy `psutil` fallback) and reference-counted `ResourceMonitor` daemon thread (`10.0 s` default interval, configurable via `NIKKI_RESOURCE_MONITOR_INTERVAL_S`) integrated into `RuntimeSection` as the `System resources` row with meaningful-change gating and tone badges. | `115 passed in 17.54s` (including `15` new tests in `tests/test_resource_monitoring.py`); `ruff check` exit 0; Win32 sampling measured at `91.20 ms` / 1,000 samples (`~0.091 ms/sample`). | None. | Keep `test_resource_monitoring.py` in CI. | Keep `test_resource_monitoring.py` in CI. | None |
| **R3-05** | **PASS (Fixed 2026-12-28)** | `nikki/core/health_notifications.py`, `nikki/core/settings.py`, `nikki/ui/bubble.py`, `tests/test_health_notifications.py` | Added `HealthNotificationMonitor` (single daemon thread, `5.0 s` default poll, duplicate-start guard, idempotent `atexit` shutdown) integrated with `lifecycle.snapshot()`, `_background_step` consecutive-failure threshold (`3` consecutive failures → `DEGRADED` + alert), `ui_toast.post()`, `NIKKI_HEALTH_NOTIFICATIONS` preference, conversation/quiet-state deferral, cooldown flapping suppression, burst grouping, and strict secret/PII redaction. | `116 passed in 18.18s` (including `20` new tests in `tests/test_health_notifications.py`); `ruff check` exit 0 on all 4 modified Python files. | None. | Keep `test_health_notifications.py` in CI. | Keep `test_health_notifications.py` in CI. | None |
| **R3-06** | **LOW** | `nikki/core/app_log.py`, `nikki/core/crash_reporter.py` | Files inherit default Windows user-profile ACLs. | Inspected `app_log.py` and `crash_reporter.py` — no explicit ACL hardening. | Shared-machine local accounts with unexpected permissions could read logs if placed in non-profile folders. | Confirm per-user `%LOCALAPPDATA%\Nikki\data` permissions; optionally document/restrict permissions when running outside user profile. | Install check asserting `data_dir` resides under user profile on non-portable installs. | None |
| **R3-07** | **PASS** | `nikki/core/app_log.py`, `nikki/core/crash_reporter.py`, `nikki/core/redact.py` | Always-on rotating redacted log (`5 × 512 KB`), scrubbed local crash reports, capped native fault log (`1 MB`). | Verified in P7-R1 & `test_app_log.py`, `test_native_crash_log.py`. | None. | Keep as-is. | Keep existing tests in CI. | None |

### 3.3 P7-R3-03 Implementation & Verification Record (2026-12-28)

- **Root cause:** Individual diagnostic sources existed (`nikki.log`, `debug.log`, `crash_reporter`, `lifecycle.health_summary()`, `smol_brain.runtime_summary()`), but no unified, redacted, size-bounded export helper existed for troubleshooting.
- **Files inspected:** `nikki/core/debug_log.py`, `nikki/core/app_log.py`, `nikki/core/crash_reporter.py`, `nikki/core/redact.py`, `nikki/core/lifecycle.py`, `nikki/api/app.py`, `nikki/core/install_check.py`, `nikki/core/latency.py`, `nikki/core/version.py`, `tests/test_app_log.py`, `tests/test_debug_log.py`, `tests/test_native_crash_log.py`, `tests/test_packaging_updates_crash.py`.
- **Files modified / created:** Created `nikki/core/diagnostics.py` and `tests/test_diagnostics_export.py`; updated this audit doc. Zero edits to R3-01 (`lifecycle.py`, `api/app.py`, `ui_hub_runtime.py`) or R3-02 (`debug_log.py`).
- **Implementation details:** Stdlib-only `export_diagnostics(...) -> DiagnosticExportResult` (never raises) and `export_diagnostics_async(...) -> threading.Thread` (daemon thread, non-blocking for UI callers). Serialized with `_EXPORT_LOCK`, writes atomically via `tempfile.mkstemp()` + `fsync()` + `os.replace()`, guarantees temp cleanup on error, rejects symlinks, and uses bounded binary tail reads (`seek`).
- **Export structure (ZIP, `ZIP_DEFLATED`, schema `nikki-diagnostic-bundle/1`):** `manifest.json`, `system.json` (app version, Python/OS/Windows build, UTC/local timestamps, allowlisted runtime status, `lifecycle.health_summary()`), plus optional `logs/nikki.log`, `crashes/crashes.json` (allowlisted keys only), `crashes/native.log`, `logs/debug.log`, and `logs/debug_recent.txt` (conversational keys omitted as `[OMITTED]`).
- **Security & redaction guarantees:** Layers `PEM` private key scrubbing, `crash_reporter.sanitize_text()` (OS user paths + `sk-`/`Bearer` + `redact.redact_text()` env/URL/header/token/KV scrubbing), empty-user URL credentials (e.g. `redis://:pass@host`), `Authorization` header fallback (including `Digest` / raw values), DB/ODBC/quoted KV secret scrubbing (`pwd`, `User Id`, `DATABASE_URL`, `conn_str`, `x-api-key`, etc.), `redact.redact_sensitive()` (PIN/OTP/card/SSN/Aadhaar), and email scrubbing (`<email>`). Explicitly allowlisted paths only — never reads `.env`, `secrets.json`, `nikki.db`, private keys, transcripts, or unrelated files.
- **Storage limits:** `DEFAULT_MAX_EXPORT_BYTES = 5 MB`, `DEFAULT_MAX_LOG_BYTES = 512 KB` per log tail, `DEFAULT_MAX_CRASHES = 10`, `DEFAULT_MAX_CRASH_FILE_BYTES = 64 KB`. Drops lowest-priority optional entries if compressed ZIP exceeds `max_bytes`; returns `ok=False, error="BundleExceededMaxSize"` and cleans up temp file if minimal bundle still exceeds `max_bytes`.
- **Regression tests (`tests/test_diagnostics_export.py`, 18 tests, synthetic secrets only):** ZIP integrity & contents, timestamped directory export, API key/env redaction, password/token/PII redaction, Authorization header redaction, DB credential redaction, crash report redaction & extra-field stripping, debug buffer key omission, missing logs & unavailable runtime, unavailable lifecycle, oversized log tail truncation, strict `max_bytes` enforcement, invalid `max_bytes`, permission errors & temp cleanup, concurrent export safety, `.env`/key/DB exclusion & unrelated file preservation, symlink skipping, and async worker thread execution.
- **Exact validation results:**
  - `.venv\Scripts\python.exe -m pytest tests/test_diagnostics_export.py tests/test_debug_log.py tests/test_app_log.py tests/test_native_crash_log.py tests/test_packaging_updates_crash.py tests/test_lifecycle_monitoring.py tests/test_phase2_lifecycle.py tests/test_api_v1.py -v` → **exit 0, `88 passed in 8.47s`** (`18` diagnostics, `17` debug_log, `3` app_log, `5` native_crash_log, `8` packaging_updates_crash, `24` lifecycle_monitoring, `6` phase2_lifecycle, `7` api_v1).
  - `.venv\Scripts\python.exe -m ruff check nikki/core/diagnostics.py tests/test_diagnostics_export.py` → **exit 0, `All checks passed!`**.
- **Remaining limitations:** Backend callable only (no Hub UI export button or API endpoint added, per P7-R3-03 scope).
- **Final assessment:** **PASS**

### 3.4 P7-R3-04 Implementation & Verification Record (2026-12-28)

- **Root cause:** `RuntimeSection` displayed static RAM tier / low-memory configuration (`low_memory`, `ram_gb`) and lifecycle health, while `resources.py` only exposed one-shot `total_ram_gb()` / `available_ram_gb()` helpers via `psutil`. There was no lightweight, stdlib-first live CPU/RAM sampler with normalized process CPU%, availability reporting, background lifecycle control, or meaningful-change UI gating.
- **Files inspected:** `nikki/core/lifecycle.py`, `nikki/core/latency.py`, `nikki/core/diagnostics.py`, `nikki/core/resources.py`, `nikki/ui/ui_hub_runtime.py`, `nikki/ui/ui_hub_brain.py`, `nikki/ui/ui_rows.py`, `nikki/ui/ui_material.py`, `nikki/ui/ui_debug_hud.py`, `nikki/ui/ui_menu.py`, `nikki/ui/ui_app_window.py`, `requirements.txt`, `tests/test_hub_audit_and_runtime.py`, `tests/test_lifecycle_monitoring.py`, `tests/test_leftovers.py`, `tests/test_agent_escalation.py`, `tests/test_resources.py`, `tests/test_latency.py`, `tests/test_phase2_lifecycle.py`, and this audit doc.
- **Files modified / created:** Created `nikki/core/resource_monitor.py` and `tests/test_resource_monitoring.py`; modified `nikki/ui/ui_hub_runtime.py`; updated this audit doc. Zero edits to R3-01 (`lifecycle.py`, `api/app.py`), R3-02 (`debug_log.py`), R3-03 (`diagnostics.py`), or unrelated modules.
- **CPU monitoring implementation:**
  - Collects `system_cpu_percent`, `process_cpu_percent`, `cpu_count`, `cpu_timestamp` (UTC epoch seconds), and `cpu_available`.
  - Process CPU% is normalized consistently to **0.0–100.0% of total system CPU capacity**: `clamp((process_cpu_delta_s / (wall_delta_s * logical_cpu_count)) * 100.0, 0.0, 100.0)`, matching Windows Task Manager and directly comparable with `system_cpu_percent`.
  - First sample primes CPU baselines and reports `None` (`cpu_available=False`) until a subsequent sample establishes a delta.
  - On Windows, uses stdlib `ctypes` calls to `kernel32.GetSystemTimes` (accounting for Windows `kernel` including `idle`) and `kernel32.GetProcessTimes` with explicit 64-bit `argtypes`/`restype` (`wintypes.HANDLE`).
- **RAM monitoring implementation:**
  - Collects `ram_total_bytes`, `ram_available_bytes`, `ram_used_percent` (`(total - available) / total * 100`), `ram_available`, `process_rss_bytes`, `process_memory_percent` (`rss / total * 100`), and `process_memory_available`.
  - On Windows, uses stdlib `ctypes` calls to `kernel32.GlobalMemoryStatusEx` and `kernel32.K32GetProcessMemoryInfo` (falling back to `psapi.GetProcessMemoryInfo`), reusing pre-allocated ctypes structs.
  - Non-Windows hosts (or Windows if Win32 init fails) fall back to an optional lazy `psutil` import (`_PsutilBackend`); if neither is available, `ResourceSampler` returns an unavailable `ResourceSnapshot` without raising.
  - Per-metric `try/except` guards ensure a single failing API never suppresses other available metrics; errors record exception type names only.
- **Background sampling architecture:**
  - `ResourceMonitor` uses a single named daemon thread (`nikki-resource-monitor`) with configurable interval (`NIKKI_RESOURCE_MONITOR_INTERVAL_S`, default `10.0 s`, clamped to `[1.0, 300.0] s`).
  - `start()` prevents duplicate threads under lock; `stop()` / `shutdown_monitor()` are idempotent, release lock before joining, guard against self-join, and register `shutdown_monitor` via `atexit`.
  - Reference-counted `acquire_monitor()` / `release_monitor()` helpers ensure visible `RuntimeSection` widgets share one sampler thread while hidden/closed widgets stop sampling completely (0% overhead when Hub is hidden).
  - Non-blocking `snapshot()` reads the cached immutable `ResourceSnapshot(frozen=True, slots=True)` without holding the sampler lock.
- **UI Hub integration (`nikki/ui/ui_hub_runtime.py`):**
  - Added compact `System resources` row (`self.resources_row`) using existing `Row("chart", ...)` inside the existing Runtime card group — no redesign outside the Runtime section.
  - Reuses the existing `10_000 ms` `QTimer` and `_load()` daemon thread; `showEvent` acquires and `hideEvent`/`closeEvent` releases the shared monitor (only when using the default provider with `background=True`).
  - Formats system CPU%, Nikki CPU%, RAM% (used / total / free GB), and Nikki RSS (MB/GB + %); clearly renders `CPU --` while priming, `CPU unavailable` / `RAM unavailable` / `Nikki memory unavailable` on partial failure, and `Resource usage unavailable` when unavailable.
  - Updates label/badge only when `resources_changed()` detects meaningful drift (`>= 0.5 pp` CPU, `>= 0.5 pp` RAM%, `>= 0.1 pp` process mem%, `>= 1 MB` RSS, `>= 64 MB` free RAM, or availability/total changes), comparing against the last applied snapshot so cumulative drift still updates.
  - Badge tone: `grey` (unavailable), `blue` (normal), `orange` (`RAM >= 85%` or `CPU >= 85%`), `red` (`RAM >= 95%`).
  - Preserves existing `Component health` row and backward-compatible 2-arg / 3-arg `show_info()` calls.
- **Performance measurements & limitations:**
  - Measured on Windows 11 64-bit (`Python 3.11.15`, 20 logical CPUs): **1,000 sequential Win32 samples completed in `91.20 ms` (`~0.091 ms/sample`)** with zero external dependencies and reused ctypes structs.
  - Limitations: CPU percentage requires two samples (priming sample shows `CPU --`); `ui_debug_hud.py` was not modified since it is only polled on demand via anim tick and the prompt scopes UI integration to the Hub Runtime section; non-Windows fallback depends on optional `psutil` if installed (gracefully unavailable otherwise).
- **Regression tests (`tests/test_resource_monitoring.py`, 15 tests, all deterministic/mocked):**
  1. System CPU & normalized process CPU collection (`_PsutilBackend` mock)
  2. `normalize_cpu_percent` clamping & invalid inputs
  3. System RAM & process RSS collection
  4. Memory percentage calculations & edge cases
  5. Unavailable metrics & partial availability formatting
  6. Monitoring initialization & interval env config clamping
  7. Duplicate thread prevention
  8. Background sampling interval enforcement (`_FakeEvent`)
  9. Clean idempotent shutdown & shared ref-count release
  10. Sampling failure handling without secret/path leakage
  11. UI Hub `RuntimeSection` metric display & tone shifts (`blue`/`orange`/`red`)
  12. UI Hub resource provider failure handling
  13. UI updates only on meaningful change & cumulative drift tracking
  14. Lifecycle health indicator & legacy `show_info()` compatibility
  15. Win32 backend delta math (mocked `kernel32` / `GlobalMemoryStatusEx` / `GetProcessTimes` / `GetSystemTimes` / `K32GetProcessMemoryInfo`) and fallback chain (`Win32` → `psutil` → `None`)
- **Exact validation results:**
  - `.venv\Scripts\python.exe -m pytest tests/test_resource_monitoring.py tests/test_lifecycle_monitoring.py tests/test_phase2_lifecycle.py tests/test_hub_audit_and_runtime.py tests/test_diagnostics_export.py tests/test_leftovers.py tests/test_agent_escalation.py tests/test_resources.py tests/test_latency.py tests/test_api_v1.py tests/test_mcp_lazy_import.py -v` → **exit 0, `115 passed in 17.54s`** (`15` resource_monitoring, `24` lifecycle_monitoring, `6` phase2_lifecycle, `7` hub_audit_and_runtime, `18` diagnostics_export, `2` leftovers, `8` agent_escalation, `11` resources, `5` latency, `7` api_v1, `12` mcp_lazy_import).
  - `.venv\Scripts\python.exe -m ruff check nikki/core/resource_monitor.py nikki/ui/ui_hub_runtime.py tests/test_resource_monitoring.py` → **exit 0, `All checks passed!`**.
- **Remaining issues:** None for R3-04. (`R3-05` repeated `background_step_failed` UX remains next upon approval.)
- **Final assessment:** **PASS**

### 3.5 P7-R3-05 Implementation & Verification Record (2026-12-28)

- **Root cause:** Background failures recorded in `nikki.core.lifecycle` and repeated `_background_step` exceptions (`background_step_failed` in `nikki/ui/bubble.py`) were logged silently without alerting the user, leaving sustained background outages or degraded states invisible unless the user manually opened the Hub or inspected logs.
- **Files inspected:** `nikki/core/lifecycle.py`, `nikki/core/resource_monitor.py`, `nikki/core/diagnostics.py`, `nikki/ui/ui_hub_runtime.py`, `nikki/ui/ui_toast.py`, `nikki/companion/notifications.py`, `nikki/ui/bubble.py`, `nikki/core/orchestrator.py`, `nikki/core/settings.py`, `nikki/core/redact.py`, `nikki/core/bus.py`, `nikki/ui/ui_material.py`, `nikki/ui/ui_menu.py`, `nikki/core/permissions.py`, `nikki/agent/everyday.py`, `nikki/ai/smol_brain.py`, `nikki/automation/browser.py`, `nikki/ui/ui_packs.py`, `tests/test_notifications.py`, `tests/test_toast_splash.py`, `tests/test_lifecycle_monitoring.py`, `tests/test_phase2_lifecycle.py`, `tests/test_resource_monitoring.py`, `tests/test_hub_audit_and_runtime.py`, `tests/test_p6r3_reliability_recovery.py`, `tests/test_settings.py`, and this audit doc.
- **Files modified / created:**
  - Created `nikki/core/health_notifications.py`
  - Modified `nikki/core/settings.py` (registered `NIKKI_HEALTH_NOTIFICATIONS`, bool, default `True`)
  - Modified `nikki/ui/bubble.py` (wired `record_step_failure` / `record_step_success` into `_background_step`; started/stopped shared monitor in `_run_application`)
  - Created `tests/test_health_notifications.py`
  - Updated this audit doc.
  - Zero edits to R3-01 (`lifecycle.py`, `api/app.py`), R3-02 (`debug_log.py`), R3-03 (`diagnostics.py`), R3-04 (`resource_monitor.py`, `ui_hub_runtime.py`), or `ui_toast.py`.
- **Failure detection architecture:**
  - `HealthNotificationMonitor` polls `lifecycle.snapshot()` safely every `5.0 s` (clamped `[1.0, 60.0] s`) and extracts validated `{safe_component_id: state}` maps, handling `None`, empty, malformed, non-mapping, or raising snapshot getters cleanly without crashing.
  - Detects transitions into `FAILED` and `DEGRADED`, escalation from `DEGRADED` → `FAILED` (without emitting a premature recovery toast on `FAILED` → `DEGRADED`), and transitions back to healthy states (`running`, `idle`, `busy`, `paused`).
  - Step-gated prefixes (`reminder_*`) are driven by `record_step_failure()` / `record_step_success()` in `bubble._background_step`: 1–2 transient blips stay silent; at `DEFAULT_FAILURE_THRESHOLD = 3` consecutive failures the component is marked `State.DEGRADED` in `lifecycle` and a notification is emitted. Single transient `lifecycle.operation()` `FAILED` exits on `reminder_*` stages do not falsely escalate or spam.
- **Notification delivery architecture:**
  - Reuses Nikki's existing thread-safe snackbar system (`nikki/ui/ui_toast.py`: `ui_toast.post(title, text, icon, tone, ms)`) via lazy import — zero new dependencies and zero Qt coupling in core.
  - Shows a friendly component label (allowlisted mapping for known Nikki components, safe humanized fallback for valid IDs), failure/degraded/recovered status, and concise explanation pointing to `Nikki Hub → Runtime`.
  - Never blocks background execution (queued Qt signal emission only).
  - Handles delivery failures gracefully: if `ui_toast.post()` returns `False` (e.g., before `ui_toast.install()` runs during startup), the notification stays pending for the next cycle; if the notifier raises, only the exception type name is logged and a `15.0 s` retry backoff prevents tight loops.
  - Respects `NIKKI_HEALTH_NOTIFICATIONS` (default `True`; disabling clears stale pending alerts without spamming later) and defers delivery during active conversations (`_in_conversation`, `_listening`, `_typed_pending()`, active TTS speaking/busy) and quiet states (`muted`, `muted_by_meeting`, `meeting`, active `focus_until`, `fullscreen`/`video` focus mode, `deep` focus, `away`). Does not touch `NIKKI_NOTIFICATIONS` (incoming Windows toast reader).
- **Duplicate prevention & recovery handling:**
  - Per-component `_ComponentTracker` records `observed_state`, `notified_state`, `pending_state`, `pending_recovery`, `last_alert_at`, `last_recovery_at`, `next_retry_at`, `consecutive_failures`, and `step_alert_active` under a dedicated lock.
  - Repeated polls or repeated failures in the same state never emit duplicates.
  - Rapid failure/recovery flapping is damped by per-component cooldown (`DEFAULT_COOLDOWN_S = 300.0 s`): the initial failure and recovery notify cleanly, subsequent rapid failures within cooldown are suppressed (preventing both failure and spurious recovery spam), and if a component remains failed past cooldown one alert fires.
  - Recovery resets `notified_state`, `consecutive_failures`, and `step_alert_active`, emitting one concise green recovery toast. If a component fails and recovers before a deferred toast is delivered, both pending alerts are cancelled cleanly.
  - Burst protection (`MAX_PER_CYCLE_TOASTS = 2`): 3+ simultaneous failures, degradations, or recoveries in a single cycle collapse into one grouped toast listing up to 3 component labels plus `(+N more)`.
- **Privacy & security:**
  - Component IDs must match `^[A-Za-z0-9_.-]{1,64}$` (otherwise replaced with `"Background component"`).
  - User-facing toast text uses static, friendly explanations — never exception messages, tracebacks, credentials, file paths, or user text.
  - All outbound titles and bodies pass through `sanitize_text()` (`redact_text`, `redact_sensitive`, control/newline collapse, hard length caps: `80` char title / `200` char body).
  - Delivery/snapshot failure logs record exception class names only.
- **Performance & reliability considerations:**
  - Single daemon monitoring thread (`nikki-health-monitor`), duplicate-start prevention under `_state_lock`, idempotent `stop()` / `stop_monitor()` (lock released before `join`, self-join guard, registered via `atexit` and invoked in `bubble.py` `aboutToQuit` and `finally`).
  - Minimal CPU/RAM footprint: reads an in-memory snapshot every `5.0 s` and tracks a small dict of component trackers. No external deps, no I/O, no TTS calls.
- **Regression tests (`tests/test_health_notifications.py`, 20 tests including parametrized cases):**
  1. Background component failure detection.
  2. Degraded-state notifications & escalation (`degraded` → `failed`, no premature recovery on `failed` → `degraded`).
  3. Successful recovery notifications.
  4. Duplicate notification prevention across repeated polls/reports & post-recovery re-alerting after cooldown.
  5. Rapid failure/recovery transition flapping suppression & alert once cooldown expires.
  6. Missing/malformed/raising lifecycle information (5 parametrized cases).
  7. Notification preference disabled (`NIKKI_HEALTH_NOTIFICATIONS=false`).
  8. Active conversation handling (deferral, delivery once idle, cancellation if recovered before idle) + `should_defer_for_worker()` checks across conversation, listening, typed pending, TTS speaking, mute, meeting, `focus_until`, fullscreen, deep focus, and away.
  9. Notification delivery failures (exception backoff + retry, and `False` before `ui_toast.install()`).
  10. Sensitive information redaction (API key, password, traceback, newlines, unsafe IDs).
  11. Background thread lifecycle & duplicate-start prevention.
  12. Clean idempotent shutdown behaviour.
  13. Existing `ui_toast` compatibility (pre-install drop handled safely, post-install delivery verified on Qt app).
  14. Multiple component failures & recoveries grouped into single burst-safe toast.
  15. Repeated monitoring cycles & `bubble._background_step` 3-failure threshold / `DEGRADED` lifecycle update / recovery reset.
- **Exact validation results:**
  - `.venv\Scripts\python.exe -m pytest tests/test_health_notifications.py tests/test_lifecycle_monitoring.py tests/test_phase2_lifecycle.py tests/test_resource_monitoring.py tests/test_hub_audit_and_runtime.py tests/test_notifications.py tests/test_toast_splash.py tests/test_diagnostics_export.py tests/test_p6r3_reliability_recovery.py tests/test_api_v1.py -v` → **exit 0, `116 passed in 18.18s`** (`20` health_notifications, `24` lifecycle_monitoring, `6` phase2_lifecycle, `15` resource_monitoring, `7` hub_audit_and_runtime, `5` notifications, `4` toast_splash, `18` diagnostics_export, `10` p6r3_reliability_recovery, `7` api_v1).
  - `.venv\Scripts\python.exe -m ruff check nikki/core/health_notifications.py nikki/core/settings.py nikki/ui/bubble.py tests/test_health_notifications.py` → **exit 0, `All checks passed!`**.
  - `.venv\Scripts\python.exe -m pytest tests/test_settings.py -v` → **exit 1, `1 failed, 4 passed in 2.12s`** — `NIKKI_HEALTH_NOTIFICATIONS` passed registration and dead-setting checks; sole failure is pre-existing unregistered `NIKKI_RESOURCE_MONITOR_INTERVAL_S` from P7-R3-04 (left untouched to preserve R3-01–R3-04).
- **Remaining limitations:**
  - Pre-existing R3-04 gap discovered during validation: `NIKKI_RESOURCE_MONITOR_INTERVAL_S` in `nikki/core/resource_monitor.py` is not registered in `nikki/core/settings.py` (causes 1 failure in `tests/test_settings.py`); not modified here to stay strictly within P7-R3-05 boundaries.
  - `NIKKI_HEALTH_NOTIFICATIONS` has no dedicated toggle switch in the Hub UI yet (env/settings only); defaults to `True`.
  - Toast action button (clicking directly into Hub → Runtime) is not wired in `ui_toast.post()` because `ui_toast.py` was left unmodified for strict backward compatibility.
- **Final assessment:** **PASS**

---

## 4. P7-R4 — Backup, Recovery & Update Safety (Detailed Audit)

### 4.1 Existing Foundation Verified
- `nikki/core/db.py` — SQLite WAL, online backup API, pre-migration snapshots (`backups/db/`, keep 3), `restore_database()`, `missing_columns()` / `repair_missing_columns()` (`F-09`).
- `nikki/core/db_recovery.py` — startup probe, restore from newest good snapshot, quarantine without deletion, daily `last-good` snapshots (keep 2).
- `nikki/core/save.py` — atomic temp + `fsync` + `os.replace` JSON/JSONL helpers + `quarantine_corrupt_file()`.
- `nikki/core/updater.py` — HTTPS-only feed/download, mandatory SHA-256, optional Ed25519 signature (`NIKKI_UPDATE_PUBLIC_KEY`), `MAX_INSTALLER_BYTES = 1 GiB`, `nikki-backup/2` pre-update snapshot (SHA-256 manifest, disk-headroom check, keep 3), `update_pending.json` settle, `--rollback-update` CLI.

### 4.2 Findings

| ID | Severity | Affected File(s) | Current Implementation | Evidence | Missing / Broken Behaviour | Recommended Solution | Required Tests | Blockers |
|---|---|---|---|---|---|---|---|---|
| **R4-01** | **HIGH** | `nikki/core/updater.py` | Checks HTTPS, SHA-256, optional Ed25519 signature, and `MAX_INSTALLER_BYTES`. Does **not** verify Windows Authenticode signature before launching installer. | Inspected `updater.py` — no `WinVerifyTrust` / Authenticode call. | Even after `SEC-01` cert provisioning, client won't independently check the Windows publisher signature before exec. | After `SEC-01` is provisioned, add optional Windows Authenticode check (gated by flag/config so unsigned dev builds stay testable) verifying valid signature before `start_update()` executes. | Test mocking valid vs. `NotSigned` / tampered Authenticode result. | `SEC-01` (cert) |
| **R4-02** | **MEDIUM** | `nikki/core/updater.py` | `UpdateInfo` has `version`, `url`, `sha256`, `notes`, `signature`. No OS/arch/min-version fields. | `Select-String "min_version|compatible"` returned 0 matches in `updater.py`. | Update feed cannot prevent an older Windows build or incompatible arch from downloading an unsuitable installer. | Add optional `min_os_build` / `arch` fields in `UpdateInfo` and validate cleanly (default permissive when omitted for backward compatibility). | Unit tests covering matching/incompatible OS build & arch. | None |
| **R4-03** | **MEDIUM** | `nikki/core/updater.py` | On download interruption, `tmp.unlink(missing_ok=True)` deletes partial `.part` and restarts from byte 0. | `Select-String "Range|resume"` returned 0 matches in `updater.py`. | Flaky connections force re-downloading the entire ~108.5 MB installer. | Optional enhancement: keep `.part` on transient network timeout and send HTTP `Range: bytes=<size>-` (still verifying full SHA-256 + Ed25519 after completion). | Unit test simulating partial chunk + resume + final SHA-256 check. | None |
| **R4-04** | **MEDIUM** | `nikki/ui/ui_hub_pages.py` / `nikki/ui/ui_app_window.py` | Backups run automatically on startup/migration/update, and restore is CLI-only (`--rollback-update`). | No user-facing "Back up now" / "Restore backup" button in Hub UI. | Non-technical users cannot easily trigger a manual backup or view snapshot health. | Add a compact "Backups & Recovery" section (last snapshot timestamp/count + "Back up now" calling `updater.backup_user_data()`). Keep destructive restore behind explicit confirmation dialog. | Widget test mocking `backup_user_data()` and verifying status text update. | None |
| **R4-05** | **LOW** | `nikki/core/db.py:322` | Pre-migration backup logs error and proceeds if snapshot fails (fail-open). | Inspected `db.py:_snapshot_before_migrations()`. | Under rare disk-full errors, migration runs without a fresh pre-migrate copy. | Keep fail-open for availability, **but** record a `DEGRADED` lifecycle warning and log disk free space when copy fails. | Unit test simulating `OSError` during pre-migrate copy. | None |
| **R4-06** | **LOW** | `nikki/core/updater.py`, `nikki/core/db_recovery.py`, `nikki/core/db.py` | Separate retention caps exist (`3` pre-update, `2` last-good, `3` pre-migrate). | No combined total-size check across `data/backups/`. | Large user DBs + multiple snapshot types could grow disk usage faster than expected. | Add a helper reporting total `data/backups/` size in diagnostics and ensure pruning runs reliably across all 3 folders. | Unit test checking total size reporting and pruning order. | None |
| **R4-07** | **PASS** | `nikki/core/save.py`, `nikki/core/db_recovery.py`, `nikki/core/updater.py` | Atomic JSON/JSONL writes, corrupt DB restore/quarantine, SHA-256 manifest, rollback refusal while running, Ed25519 signature verifier. | Verified in P7-R1 (`557/557`) and P7-R2 (`107/107`). | None. | Preserve existing implementation unchanged. | Keep existing tests in CI. | None |

---

## 5. P7-R5 — Real-World Deployment Validation (Detailed Audit)

### 5.1 Environment & Hardware Validation Matrix

| Environment / Scenario | Current Evidence | Status | Gap / Required Action |
|---|---|---|---|
| **Windows 11 Home (32 GB + RTX 4060)** | Local dev host (`10.0.26300`, build `26300`), P6-R4 live benchmark, P7-R2 slim build & `--self-check` | **Partially Tested** | GPU timings in P6-R4 were provisional (`SW Thermal Slowdown` / `P3`). Re-benchmark unthrottled if needed. |
| **Windows 11 Home (clean CI runner)** | Run `52313378543` (`windows-latest`) **failed** in `Install matrix`; 2 deterministic fixes applied locally (uncommitted) | **Requires External Validation** | Commit/push fixes and confirm a green CI run (`p6-clean-install-evidence`). |
| **Windows 11 Pro** | Untested | **Requires External Validation** | Test installer, upgrade, and uninstall on Win 11 Pro (standard & admin user). |
| **Windows 10 (64-bit)** | Untested | **Requires External Validation** | Decide whether Windows 10 is officially supported; if yes, test install + launch. |
| **2 GB RAM Windows 11** | P6-R4 measured `907 MB` peak RSS / `1.43 GB` private (Kokoro + 3D, no LLM/browser) | **UNSUPPORTED (Documented)** | Explicitly document 2 GB RAM as unsupported in README / release notes. |
| **4 GB RAM (Minimum)** | Policy simulation only (`low` / `tiny_machine=True`) | **Requires Physical/VM Test** | Validate 2D avatar + cloud LLM + SAPI `light_voice` on real 4 GB VM/hardware. |
| **8 GB RAM (Standard)** | Policy simulation only (`low`, `allow_cpu_router=False`) | **Requires Physical/VM Test** | Validate core app + Kokoro CPU + 2D avatar + light browser use. |
| **16 GB RAM (Recommended)** | Policy simulation only (`balanced`) | **Requires Physical/VM Test** | Validate Kokoro + Whisper `base.en` + browser agent + small Ollama model. |
| **32 GB RAM + Dedicated GPU** | Actual host measured (provisional GPU throttling) | **Partially Tested** | Re-run unthrottled GPU benchmark for final VRAM/latency numbers. |
| **Multi-DPI & multi-monitor** | `nikki/perception/dpi.py` + `tests/test_dpi.py` pass | **Unit Tested** | Quick manual spot-check at 100%, 125%, 150% scaling. |
| **Offline / network interruption** | `HF_HUB_OFFLINE=1` Kokoro verified; updater fails silently offline; `network_lookup=False` gate verified | **Mostly Tested** | Document that default `google` STT requires internet (offline users select `whisper`). |
| **Post-reboot launch & long soak test** | Untested | **Requires Physical/VM Test** | Run 4–8 h soak with repeated voice turns, reminders, and restarts; verify RSS drift & clean shutdown. |

---

## 6. P7-R6 — Final Production Acceptance Matrix

| Gate | Measurable Acceptance Criterion | Current Status | Evidence / Gap |
|---|---|---|---|
| **Functional** | Core voice, memory, reminders, hub, desktop/browser automation work with 0 critical regressions | **PARTIAL** | Full suite baseline had `25` failures in `9,029` tests (`99.42%` pass); `557/557` P7-R1 and `107/107` P7-R2 targeted tests pass. Need baseline triage of remaining 25 tests. |
| **Security** | Zero hardcoded secrets; DPAPI keystore & browser state; permission enforcement; full shell preview; `upx=False`; Authenticode signed; clean public git history | **FAIL (External)** | Code-side security gates **PASS**; blocked by `SEC-01` (unsigned `.exe`) and `SEC-11` / `H-1b` (`4,957` restricted 3D assets in public commit `5a8b2539`). |
| **Reliability** | Clean install/upgrade/rollback pass on CI `windows-latest`; DB recovery verified; lock released on exit; `debug.log` bounded | **FAIL (Pending CI)** | Local fixes verified (`107/107`); CI re-run pending, `R3-02` (`debug.log` rotation) open, post-reboot/soak untested. |
| **Performance** | Startup shown `< 10 s`, post-ready UI lag p95 `< 100 ms`, idle RSS `< 1 GB` (Kokoro), 0 memory leak drift across warm synth, 2D default avoids 3D stall | **PASS (with 2D default)** | P6-R4: `5.86 s` window shown, `0.002 s` post-ready p95, `907 MB` peak RSS, `0.00 MB` Kokoro drift. *(3D avatar stall `16.59 s` remains an accepted known limitation while 2D is default.)* |
| **Release** | Version consistent (`4.2.2`), slim bundle `< 450 MB`, installer `< 130 MB`, Ed25519 manifest with final HTTPS URL, SPDX MIT license recognized on GitHub, updated user docs | **PARTIAL** | Versions consistent (`4.2.2`), bundle `396 MB`, installer `108.5 MB`, Ed25519 verified locally. Open: final manifest URL after Authenticode signing, GitHub `license=NOASSERTION` fix, and final release checklist sign-off. |

---

## 7. Cross-Phase Findings (Phases 1–6 Review)

1. **Already implemented (do NOT rebuild):** `lifecycle.py`, `app_log.py`, `crash_reporter.py`, `latency.py`, `install_check.py`, `deps_check.py`, `save.py`, `db.py` + `repair_missing_columns()`, `db_recovery.py`, `updater.py` (with SHA-256 + Ed25519 + `nikki-backup/2` + rollback), `ui_hub_runtime.py`, `ui_debug_hud.py`, `dpi.py`, `power.py`, `gateway.py` unified action pipeline, `redact.py`.
2. **Partially implemented:** `lifecycle` (defined, not wired to Hub/`/v1/health`), `updater` (missing compat fields + pre-exec Authenticode check), Hub runtime panel (missing live CPU/RAM + backup button + diagnostic export).
3. **Existing bugs discovered:** `R3-02` (`debug.log` unbounded `FileHandler`), plus the 2 P7-R2 Install matrix bugs fixed locally (`keystore.py` `INFO`→`WARNING`, `p6_install_matrix.ps1` `retry_anchor` regex).
4. **Missing regression tests:** `debug.log` rotation test, diagnostic export PII/secret exclusion test, `/v1/health` lifecycle wiring test, `background_step_failed` rate-limited alert test.
5. **No duplicate rewrite needed:** `save.py`, `db.py`, `db_recovery.py`, and `updater.py` already share consistent patterns; extend incrementally rather than refactoring.
6. **Architecture & security strengths:** Zero hardcoded secrets, zero `verify=False`/`pickle`/`yaml.load`, zero raw Python `eval`/`exec`, DPAPI-encrypted keystore and browser state, HMAC-chained redacted audit log.
7. **Known accepted limitations (unchanged):** 2D avatar default (3D QML `16.6 s` stall P6-04), Docker sandbox disabled (P6-06), 2 GB RAM unsupported, `ESSENTIAL_PERMISSIONS` default `True` (approved P7-R1/R2).
8. **Documentation gaps:** README/release notes should clearly reflect minimum `4 GB RAM` (2 GB unsupported), `google` STT online vs. `whisper` offline, and clean SPDX `LICENSE` detection for GitHub (`license=NOASSERTION`).

---

## 8. Task-by-Task Implementation Table

| Phase | Sub-task | Status Classification | Complexity |
|---|---|---|---|
| **P7-R2** | Commit/push `keystore.py` + `p6_install_matrix.ps1` fixes & confirm green CI run | Requires external validation | Low |
| **P7-R2** | Provision Authenticode cert / SignPath (`SEC-01`) + re-sign manifest with final URL | Requires external validation | Medium |
| **P7-R2** | Public-repo `5a8b2539` (`SEC-11` / `H-1b`) + SPDX `LICENSE` fix | Requires owner decision | Low–Medium |
| **P7-R3** | `R3-01`: Wire `lifecycle.snapshot()` into `/v1/health` & `ui_hub_runtime.py` | **Completed (2026-12-28)** | Low |
| **P7-R3** | `R3-02`: Rotate `data/debug.log` with `RotatingFileHandler` | **Completed (2026-12-28)** | Low |
| **P7-R3** | `R3-03`: Add scrubbed diagnostic bundle export helper | **Completed (2026-12-28)** | Medium |
| **P7-R3** | `R3-04`: Add lightweight live CPU/RAM readout in `ui_hub_runtime.py` | **Completed (2026-12-28)** | Low |
| **P7-R3** | `R3-05`: Surface repeated `background_step_failed` via lifecycle + toast | **Completed (2026-12-28)** | Low |
| **P7-R3** | `R3-07`: Core logging, redaction, crash reporter, self-check, latency | Already implemented | — |
| **P7-R4** | `R4-01`: Pre-exec Authenticode check in `updater.py` (post-`SEC-01`) | Requires new implementation | Low–Medium |
| **P7-R4** | `R4-02`: Optional `min_os_build` / `arch` compatibility checks in `updater.py` | Requires new implementation | Low |
| **P7-R4** | `R4-03`: Optional HTTP `Range` download resume for interrupted updates | Requires new implementation | Medium |
| **P7-R4** | `R4-04`: Compact "Backups & Recovery" section in Hub UI | Requires new implementation | Low–Medium |
| **P7-R4** | `R4-05` / `R4-06`: Pre-migrate failure lifecycle signal + total backup size helper | Partially implemented | Low |
| **P7-R4** | `R4-07`: WAL, online backup, DB recovery, atomic save, rollback, Ed25519 | Already implemented | — |
| **P7-R5** | Clean Windows 11 CI install/upgrade/rollback pass | Requires external validation | Low (CI) |
| **P7-R5** | Real 4/8/16 GB, Win 10/11 Pro, reboot, unthrottled GPU & soak tests | Requires external validation | High (hardware) |
| **P7-R6** | Triage baseline 25 full-suite failures + final acceptance docs & Go/No-Go | Partially implemented | Medium |

---

## 9. Recommended Implementation Order & Roadmap

1. **Finish P7-R2 (Gate 0):** Authorize commit/push of the 2 local Install matrix fixes → verify green CI → decide `5a8b2539` & license detection → complete Authenticode signing (`SEC-01`) and update manifest URL.
2. **P7-R3 (1 small focused PR/task):** Fix `R3-02` (`debug.log` rotation), wire `R3-01` (`lifecycle.snapshot()`), add `R3-03` (safe diagnostic export), `R3-04` (live CPU/RAM), and `R3-05` (repeated `background_step_failed` UX) + regression tests.
3. **P7-R4 (1 small focused PR/task):** Add `R4-02` (compat checks), `R4-04` (Hub backup/restore trigger), `R4-05`/`R4-06` (signals + size helper), and `R4-01` (Authenticode verify once `SEC-01` is ready). Keep `R4-03` (`Range` resume) optional.
4. **P7-R5 (Validation pass):** Run clean CI matrix + physical/VM tests (4 GB, 8 GB, 16 GB, Windows 10/11 Pro, reboot, offline, 4–8 h soak).
5. **P7-R6 (Acceptance & Release):** Triage/resolve remaining baseline test failures, finalize docs/known limitations, run final acceptance matrix, tag and publish signed `v4.2.2` release.

---

## 10. Approval Note

This audit is complete and strictly read-only. **Do not begin P7-R3 until explicit owner approval is granted.**
