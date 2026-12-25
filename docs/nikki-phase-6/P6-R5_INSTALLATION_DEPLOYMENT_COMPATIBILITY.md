# P6-R5 — Installation, Deployment, Compatibility and Update Safety

Date: 2026-12-23. Branch / HEAD: `main` @ `689e0881` (with preserved uncommitted Phase 3–6 changes).  
Status: **Implementation, regression tests, and static packaging validation complete; awaiting explicit owner review and approval before P6-R6.**

No packages were installed or removed, no models were downloaded or deleted, no GPU or system power settings were changed, no real `.env` / secrets / user memories were modified by P6-R5, and nothing was committed or pushed.

---

## 1. Objective

Audit and harden Nikki's Windows installation, deployment, dependency management, first-run configuration, compatibility, backup, update, and rollback safety so user databases, memories, settings, credentials, and `.env` are never bundled into installers, overwritten during upgrades, or silently lost on failed/interrupted updates.

---

## 2. Initial Findings & Pre-P6-R5 Verification

### 2.1 Preserved P6-R1 through P6-R4 artifacts
- Verified `P6-R4_PERFORMANCE_VALIDATION.md` and benchmark artifacts (`artifacts/perf/p6r4_benchmarks.json`, `p6r4_gpu.json`, `p6r4_imports.json`, `p6r4_live_light.json`) present and untouched.
- Protected P6-R1 through P6-R4 code and tests were preserved without modifying performance benchmarks or earlier hardening/recovery fixes.

### 2.2 Protected file SHA-256 baseline (pre- vs. post-P6-R5)

| File | Size | LastWriteTime | SHA-256 (prefix) | Status |
|---|---:|---|---|---|
| `.env` | 3,420 B | 2026-12-23 19:16:26 | `8F8A8D67720A53AC1F195D86F2ECD11178AE8D24071CAFFDD212FF39...` | **Unchanged across P6-R5** † |
| `data/secrets.json` | 1,877 B | 2026-12-22 11:29:15 | `9758A99AE442FD5BCED4E7F859F0B95F9659DB1D34B37BC52CC13873...` | **Unchanged** |
| `data/permissions.json` | 348 B | 2026-12-18 22:00:45 | `BBE9F1BB9D7E7140DDDA284B89B916F70CDF60AF360720965E4291D6...` | **Unchanged** |

† `.env` was modified externally at `19:16:26` (~2 minutes before P6-R5 began) relative to the earlier P6-R2/R3/R4 hash `49AD7BC8...`. P6-R5 did not read or modify `.env`; its hash matched the pre-P6-R5 snapshot identically at completion.

### 2.3 Defects identified during audit
1. **High — Installer user-data / secret exposure in `packaging/installer_slim.iss`:** previously excluded only `data\nikki.lock,data\*.log,data\*.jsonl,data\crashes\*` and did **not** exclude `.env`, `.env.*`, or `data\*`. A stale `dist/Nikki_Slim` directory containing local state would have risked bundling or overwriting `data\secrets.json`, `data\permissions.json`, `data\nikki.db*`, or `.env`.
2. **Medium — Missing `.env` exclusion in `packaging/installer.iss`:** excluded `data,data\*` and `.browser_profile*`, but omitted `.env,.env.*`.
3. **Medium — No packaging validator guard for Inno Setup exclusions:** `scripts/build_package.py:validate_packaging_files()` checked PyInstaller specs, MSIX XML, entitlements, and icon header, but did not verify that `installer.iss` and `installer_slim.iss` existed and excluded `.env` and `data\*`.
4. **High — Updater security & failure-handling gaps in `nikki/core/updater.py`:**
   - `check_for_update()` accepted plain `http://` feed URLs by default.
   - `download_update()` made SHA-256 verification optional when omitted, did not sanitize percent-encoded/traversal filenames in URLs, and only cleaned up `.part` files on checksum mismatch (not on mid-stream network/IO interruptions).
   - No built-in pre-update snapshot/rollback helper existed for SQLite (`nikki.db`) and user JSON/JSONL state.
5. **Low/Medium — Dependency weight (`P6-07`):** Core `pyproject.toml` dependencies still include heavy packages (`opencv-contrib-python`, `playwright`, `mcp`, `fastapi`, `uvicorn`). Optional extras (`hq-voice`, `vision-controls`, `gestures`, `local-brain`) remain properly optional.

---

## 3. Files Inspected

- [pyproject.toml](file:///c:/Users/durga/Desktop/my-world/nikki/pyproject.toml)
- [requirements.txt](file:///c:/Users/durga/Desktop/my-world/nikki/requirements.txt)
- [packaging/installer.iss](file:///c:/Users/durga/Desktop/my-world/nikki/packaging/installer.iss)
- [packaging/installer_slim.iss](file:///c:/Users/durga/Desktop/my-world/nikki/packaging/installer_slim.iss)
- [packaging/Package.appxmanifest](file:///c:/Users/durga/Desktop/my-world/nikki/packaging/Package.appxmanifest)
- [scripts/build_package.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/build_package.py)
- [nikki/core/updater.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/updater.py)
- [nikki/core/config.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/config.py)
- [nikki/core/deps_check.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/deps_check.py)
- [nikki/core/db.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/db.py)
- [tests/test_packaging_updates_crash.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_packaging_updates_crash.py)
- [docs/nikki-phase-6/P6-R4_PERFORMANCE_VALIDATION.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-phase-6/P6-R4_PERFORMANCE_VALIDATION.md)

---

## 4. Files Modified / Added

| File | Diff | Summary |
|---|---|---|
| [packaging/installer.iss](file:///c:/Users/durga/Desktop/my-world/nikki/packaging/installer.iss#L35) | 1 line | Added `.env,.env.*` to `Excludes:` alongside existing `data,data\*` and `.browser_profile*`. |
| [packaging/installer_slim.iss](file:///c:/Users/durga/Desktop/my-world/nikki/packaging/installer_slim.iss#L35) | 1 line | Replaced partial exclusions with `.env,.env.*,.browser_profile-agent,.browser_profile-agent\*,portable.txt,data,data\*,.browser_profile,.browser_profile\*`. |
| [scripts/build_package.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/build_package.py#L187-L195) | +9 lines | Enforced in `validate_packaging_files()` that both `installer.iss` and `installer_slim.iss` exist and contain `.env` and `data\*` exclusions. |
| [nikki/core/updater.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/updater.py) | +200 / −18 lines (incl. docstring & cleanup) | Hardened HTTPS/SHA-256 enforcement, URL filename sanitization (including percent-decoded traversal and `..` stripping), guaranteed `.part` cleanup on interruption, and added `backup_user_data()` + `rollback_user_data()` with integrity verification and non-destructive preservation. |
| [tests/test_p6r5_install_update_safety.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_p6r5_install_update_safety.py) | New (12,002 B, 8 tests) | Regression coverage for Inno exclusion checks, HTTPS/SHA-256/cleanup/traversal hardening, backup/rollback integrity, non-admin paths-with-spaces `writable_root()`, and `populate_bundle_extras()` stale-data stripping. |

---

## 5. Technical Implementation

### 5.1 Installer & Packaging Exclusions
- Both Inno Setup scripts install per-user (`PrivilegesRequired=lowest`, `DefaultDirName={localappdata}\Programs\{#MyAppName}`, `CloseApplications=yes`) and now uniformly exclude `.env`, `.env.*`, `data`, `data\*`, `.browser_profile`, and `.browser_profile\*`.
- `validate_packaging_files()` now fails fast if either `.iss` file is missing or stops excluding `.env` or `data\*`.
- `populate_bundle_extras()` continues stripping any stale `data` or `.browser_profile` directory before packaging.

### 5.2 Hardened Updater (`nikki/core/updater.py`)
- `check_for_update(..., allow_http: bool = False)` rejects plain `http://` feed URLs by default unless explicitly opted in.
- `download_update(..., allow_http: bool = False, require_sha256: bool = True, timeout: float = 30.0)`:
  - Rejects non-HTTPS URLs unless `allow_http=True`.
  - Requires a valid 64-character hex SHA-256 checksum by default (`require_sha256=True`).
  - Sanitizes installer filenames via `_safe_installer_name()`, calling `urllib.parse.unquote()`, normalizing `\` → `/`, extracting `Path(...).name`, replacing disallowed characters, and collapsing any remaining `..` sequences (tested against `..%2F..%2Fevil.exe?token=1#frag` → `evil.exe`).
  - Wraps streaming download + checksum check + atomic `tmp.replace(dest)` in `try ... except BaseException:` so `.part` temporary files are always deleted on dropped connections, interrupts, or checksum mismatches.
  - Persists the verified `sha256` digest in `updater.json`.

### 5.3 Safe Backup & Rollback (`nikki/core/updater.py`)
- `backup_user_data(data_dir=None, backup_root=None, *, app_version=version.APP_VERSION) -> Path`:
  - Creates a unique timestamped `pre-update-YYYYMMDD-HHMMSS[-N]` directory under `data/backups/` (or caller-specified `backup_root`).
  - For `nikki.db`, calls `Database.integrity_check()` and refuses to snapshot a corrupt DB; copies using SQLite's online `Database.backup_to()`.
  - Copies user JSON/JSONL files (`permissions.json`, `appearance.json`, `setup_done.json`, `onboarding_done.json`, `settings.json`, `reminders.json`, `notes.json`, `meetings.json`, `projects.json`, `profile.json`, `memory/events.jsonl`, `memory/habits.json`) when present.
  - Writes `manifest.json` (`schema: "nikki-backup/1"`, `app_version`, `created_at`, per-file SHA-256/size/kind) strictly via `save_json_atomic(..., strict=True)`.
  - Cleans up the partial snapshot directory (`shutil.rmtree(..., ignore_errors=True)`) if any step fails.
- `rollback_user_data(backup_dir, data_dir=None) -> dict[str, list[str]]`:
  - Validates `manifest.json` exists and parses cleanly.
  - Verifies **every** manifest entry before modifying `target_dir`: rejects absolute paths and `..` traversal components, checks file existence, and verifies SHA-256 digests.
  - Restores `nikki.db` via `restore_database()` (which verifies backup DB integrity and preserves the existing DB + WAL/SHM sidecars as `*.corrupt.*`).
  - Preserves existing replaced JSON/JSONL files as `*.pre_rollback.<stamp>[.N]` and copies verified files atomically via a temp file + `os.replace()`.

---

## 6. Dependency Audit & Offline Check

- **`pip check`:** `No broken requirements found.`
- **`python -m nikki.core.deps_check --offline`** (exit 1 solely because Ollama was not running during the check):
  - Python packages: **OK** (`every package in pyproject.toml is installed`)
  - Speech recognition model (`faster-whisper-small`): **OK**
  - Voice model (`Kokoro`, `data\models\kokoro`): **OK**
  - Memory recall model (`sentence-transformers/all-MiniLM-L6-v2`): **OK**
  - Default brain (`SmolLM`): **MISSING** (`Ollama isn't running` — expected when Ollama daemon is stopped)
  - Browser: **OK** (`msedge won't start, so Nikki uses Playwright's Chromium; Chromium 159.0.8154.6`)
- **`pyproject.toml` vs. `requirements.txt`:**
  - Core install excludes `torch`, `torchaudio`, `omnivoice`, `mediapipe`, `ultralytics`, and `litert-lm-api` (all opt-in extras).
  - Slim PyInstaller bundle excludes 16 heavy packages (`SLIM_EXCLUDED_PACKAGES`, budgets: `450 MB` win32 bundle / `130 MB` setup).
  - Open tech debt (`P6-07`): `opencv-contrib-python`, `playwright`, `mcp`, `fastapi`, and `uvicorn` remain in core `pyproject.toml` dependencies.
  - Licensing note: `phonemizer` and `espeakng-loader` are GPL-3.0; `validate_packaging_files()` verifies both PyInstaller specs exclude them from distributed bundles.

---

## 7. Windows Compatibility Matrix

| Scenario | Evidence type | Result |
|---|---|---|
| Windows 11 (`10.0.26300`), Python `3.11.15`, non-elevated user | **Actual host** | Verified (`pip check`, `deps_check --offline`, `build_package.py --format check`, pytest suites). |
| Non-admin writable root (`%LOCALAPPDATA%\Nikki`) with spaces in path (`Program Files\Nikki App`, `Users\Test User\AppData\Local`) | **Automated test** | Verified via `test_non_admin_writable_root_handles_spaces_and_readonly_exe_dir`. |
| Inno Setup `PrivilegesRequired=lowest` & per-user install dir `{localappdata}\Programs\Nikki` | **Static audit** | Verified in both `installer.iss` and `installer_slim.iss`. |
| MSIX `TargetDeviceFamily` (`MinVersion="10.0.19041.0"`, `MaxVersionTested="10.0.26100.0"`) | **Static XML check** | Valid XML; `build_package.py --format check` passed. |
| Windows 10 runtime execution | **Untested** | Manifest targets 10.0.19041+, but no Windows 10 VM/host was tested. |
| Clean-machine PyInstaller build + compiled Inno Setup `.exe` install/upgrade/uninstall/reboot | **Untested** | Not executed in P6-R5 (no packages installed, no release artifact compiled). |
| Restricted/corporate network & offline first-run wizard | **Partially tested** | `deps_check --offline` passed for local assets; full clean-machine offline wizard untested. |

---

## 8. Installation, Upgrade, Backup & Rollback Instructions

### Clean install (from source, Windows)
1. Install Python 3.11+ and create `.venv`: `python -m venv .venv`
2. Install pinned light dependencies: `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and review settings (never commit `.env`).
4. Check local models and dependencies: `.\.venv\Scripts\python.exe -m nikki.core.deps_check` (add `--fix` only when ready to download missing models).
5. Launch: `.\.venv\Scripts\python.exe main.py`

### Safe upgrade & rollback (programmatic / operational)
1. Before updating, create a verified snapshot:
   ```python
   from nikki.core import updater
   snap = updater.backup_user_data()  # writes data/backups/pre-update-<stamp>/manifest.json
   ```
2. Verify installer via HTTPS + SHA-256 (`updater.download_update(info, ...)`).
3. Install update (Inno Setup preserves existing `.env`, `data\*`, and `.browser_profile\*`).
4. If the update fails or corrupts state, restore without deleting existing files:
   ```python
   updater.rollback_user_data(snap)  # preserves current DB as *.corrupt.* and JSONs as *.pre_rollback.*
   ```

---

## 9. Tests Performed & Actual Results

1. **First run (`task-550`):**
   - Caught two issues: (a) `_safe_installer_name()` left `..` in percent-encoded `..%2F..%2Fevil.exe` → fixed via `unquote()` + backslash normalization + `..` stripping; (b) test helper called nonexistent `db.commit()` on autocommit `Database` → fixed in test.
   - Also added partial-snapshot cleanup (`shutil.rmtree(dest, ignore_errors=True)`) on `backup_user_data()` failure.
2. **Final verification run (`task-572`):**
   - **Pytest (6 files):** `test_p6r5_install_update_safety.py`, `test_packaging_updates_crash.py`, `test_slim_build_guard.py`, `test_stability_brevity_build.py`, `test_settings.py`, `test_settings_persist.py` → **54 passed, 0 failed** (`PYTEST_RC=0`, 34 s).
   - **Packaging validator:** `python scripts/build_package.py --format check` → `Packaging spec, MSIX manifest, Inno script, and bundle inputs validated.` (`PKG_RC=0`).
   - **Ruff:** `ruff check nikki\core\updater.py scripts\build_package.py tests\test_p6r5_install_update_safety.py` → `All checks passed!` (`RUFF_RC=0`).
   - **`git diff --check`:** exited `0` (LF/CRLF warnings only on unrelated pre-existing modified files).
3. **Diff summary (P6-R5 tracked edits):** `4 files changed, 195 insertions(+), 18 deletions(-)` + new `tests/test_p6r5_install_update_safety.py` (12,002 B).

---

## 10. Known Limitations, Security Implications & Remaining Risks

### Security implications (P6-R5 improvements)
- Prevents accidental bundling or overwrite of `.env`, `secrets.json`, `permissions.json`, `nikki.db`, and browser profiles in both full and slim Inno Setup installers.
- Enforces HTTPS + valid 64-hex SHA-256 verification on updater feeds/downloads by default and blocks URL path traversal (including percent-encoded `..%2F`).
- Prevents tampered or traversal-crafted backup manifests from modifying user data during rollback.

### Outstanding risks (do NOT claim resolved)

| ID | Severity | Area | Notes |
|---|---|---|---|
| **P6-04** | **High** | Performance (P6-R4) | **Residual `16.591 s` post-ready QML incubation spike** (`MichelleBlend.qml`: 2,634 `KeyframeGroup`s / 2,504 `.qad` files) remains unresolved. |
| **P6-R4-A** | **High** | Performance (P6-R4) | **2 GB RAM compatibility is unproven** (`907.09 MB` peak RSS / `1.43 GB` private bytes measured with Kokoro + 3D avatar enabled; SAPI default decision reserved for owner). |
| **P6-R4-C** | **Medium** | Performance (P6-R4) | **GPU performance measurements remain provisional** (RTX 4060 Laptop GPU throttled at P3 / 1,890 MHz, `SW Power Cap` + `SW Thermal Slowdown`, `reasons_mask: 36`). |
| **P6-06** | **Medium** | Security (P6-R2) | Docker sandbox egress restriction remains open. |
| **P6-R5-A** | **Medium** | Installation / QA | Clean-machine compiled PyInstaller + Inno Setup `.exe` install, upgrade, uninstall, and Windows 10 runtime test have not been executed yet. |
| **P6-R5-B** | **Medium** | Config drift | 11 P5-R10 keys (plus 2 pre-existing `NIKKI_DIALOGUE_CLASSIFIER*` keys) remain missing from `.env.example`; real `.env` shows pre-existing `python-dotenv` parse warnings on lines 69, 70, 73 (untouched). |
| **P6-07** | **Low/Med** | Packaging | Heavy packages (`opencv-contrib-python`, `playwright`, `mcp`, `fastapi`, `uvicorn`) remain in core `pyproject.toml` dependencies. |
| **P6-R5-C** | **Low** | Update signing | `updater.py` validates SHA-256 checksums, not Authenticode / detached cryptographic signatures on installer binaries. |
| **P6-R5-D** | **Low** | Rollback note | `backup_user_data()` intentionally backs up user settings/memories/DB (`_BACKUP_JSON_FILES`) and does **not** copy `secrets.json` or `.env` into unencrypted backup folders. Restore docs must note keeping `.env`/`secrets.json` intact in place. |

---

## 11. Approval Recommendation

**P6-R5 acceptance status: PASS for repository-level installation, exclusion, dependency, compatibility, and update/rollback hardening** (`54 passed`, `build_package.py --format check` green, Ruff clean, `git diff --check` clean, protected hashes unchanged across P6-R5).

**Production approval remains withheld** until P6-R6 completes and High/Medium blockers above (especially **P6-04**, **P6-R4-A**, **P6-R5-A** clean-VM installer test, and **P6-06**) are resolved or explicitly accepted by the owner.

**Stopping after P6-R5. Awaiting explicit owner approval before starting P6-R6 (Monitoring, End-to-End Validation and Final Production Approval).**
