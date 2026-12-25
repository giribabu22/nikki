# P6-R3 Reliability and Recovery Validation

Date: 2026-12-23. Status: **Core P6-R3 reliability and recovery hardening implemented and verified; production approval withheld (P6-R4–R6 remain open).**

No commits, pushes, model downloads, package installs, GPU changes, or modifications to real `.env` / secrets / live user databases were performed. All corruption and recovery tests used isolated disposable temporary directories.

---

## 1. Corrections Implemented

1. **Corrupt JSON quarantine & persistence diagnostics ([save.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/save.py))** *(addresses P6-02)*:
   - Added `quarantine_corrupt_file(path)` to move corrupt files aside under unique timestamped `*.corrupt.<stamp>` names without deleting or overwriting existing backups.
   - Updated `load_json(path, default, *, quarantine=False)` to log warnings (filename + exception class only, never contents) on corrupt JSON / UTF-8 decode / I/O errors and optionally quarantine corrupt originals (leaving missing files untouched).
   - Added `strict: bool = False` to `save_jsonl_atomic()` (matching `save_json_atomic()`), and logged warnings on `OSError` in both atomic writers. Best-effort callers retain their existing non-raising default contract.
2. **SQLite integrity check, online atomic backup & verified restore ([db.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/db.py))**:
   - Added `Database.integrity_check(max_errors=10)` running `PRAGMA integrity_check(N)`.
   - Added `Database.backup_to(dest)` using SQLite's online `Connection.backup()` API into a sibling temporary file followed by atomic `os.replace()` (cleans up temp file on failure).
   - Added `restore_database(backup_path, target_path)` which verifies the backup passes `PRAGMA integrity_check` before touching `target_path`, preserves any existing target and its `-wal`/`-shm` sidecars under a unique `*.corrupt.*` name (never silently deleting user data), and atomically moves the verified backup into place.
3. **UI permission-save failure surfacing ([ui_app_window.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/ui_app_window.py), [ui_hub_shell.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/ui_hub_shell.py), [ui_permissions_dialog.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/ui_permissions_dialog.py))** *(closes P6-R2-B)*:
   - `NikkiAppWindow._on_permission_toggled()`: catches `OSError`, reverts the switch cleanly with `QSignalBlocker` (no re-entrant toggle), refreshes lookup status, and displays a `QMessageBox.warning`.
   - `ui_hub_shell._run_action()`: catches `OSError` on Home-card mic/camera enable and warns the user instead of crashing the slot.
   - `WindowsPermissionsDialog._on_confirm()`: catches `OSError`, warns the user, keeps the dialog open (does not call `accept()`), and removes the redundant `mark_prompted()` call after `save_permissions()` (which already persists `"prompted": True`).
4. **Documentation drift reconciliation ([reminders.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/companion/reminders.py))** *(addresses P6-11)*:
   - Updated the stale module docstring that described JSON-only storage to reflect SQLite (`data/nikki.db`) with durable delivery-attempt claims and legacy JSON migration/backup.

---

## 2. Existing Reliability Coverage Verified

| Area | Suite(s) | Status |
|---|---|---|
| Atomic writes & crash-before-rename | `test_save.py`, `test_p6r3_reliability_recovery.py` | **Pass** |
| Corrupt JSON quarantine & strict JSON/JSONL errors | `test_p6r3_reliability_recovery.py` | **Pass** |
| SQLite integrity check, online backup, temp cleanup, verified restore w/ WAL/SHM preservation | `test_p6r3_reliability_recovery.py` | **Pass** |
| SQLite memory migration & WAL transactions | `test_memory_sqlite_migration.py` | **Pass** |
| Task/agent crash recovery & duplicate-action claiming | `test_agent_recovery.py` | **Pass** |
| Reminder durability & restart behavior | `test_reminder_durability.py`, `test_reminders.py` | **Pass** |
| TTS worker failure resilience | `test_tts_worker_resilience.py` | **Pass** |
| Local brain background startup failure isolation | `test_local_brain_background_start.py` | **Pass** |
| LLM timeout, connect-error & fallback handling | `test_llm.py` | **Pass** |
| UI permission-save failure handling & Hub lazy tabs | `test_p6r3_reliability_recovery.py`, `test_hub_lazy_tabs.py`, `test_permissions.py` | **Pass** |

### Test & Quality Totals

- **10-file reliability & recovery batch:** `180` tests (`179` passed initially; `1` test-double issue in `test_hub_permission_toggle_reverts_and_warns_on_save_failure` fixed to use a real `QCheckBox` for `QSignalBlocker`, then **16/16 passed** together with `test_hub_lazy_tabs.py` in `11 s`).
- **Total verified green:** **186 passed, 0 failed, 0 errors**.
- **`ruff check` on all edited/new Python files:** `All checks passed!`
- **`git diff --check`:** exit `0` (LF→CRLF warnings only).

---

## 3. Remaining Reliability Gaps & Next Gates

| ID | Severity | Notes |
|---|---|---|
| P6-R3-A | Medium | **Live unexpected termination / power-loss soak** has not been executed against a running desktop companion + browser + Ollama session. |
| P6-R3-B | Medium | **Automatic scheduled backups** of `data/nikki.db` are not yet wired into housekeeping; the safe `Database.backup_to()` and `restore_database()` primitives are now ready and tested. |
| P6-R3-C | Low | **Default `quarantine=False` on `load_json()`** preserves existing caller contracts; critical config callers should opt in to `quarantine=True` when reviewed individually. |
| P6-R3-D | Low | **Other best-effort JSON callers** still use `strict=False` by default (non-security state/telemetry files); warnings are now logged on failure rather than silently dropped. |

Pending Phase 6 stages (not started — awaiting explicit approval):
- **P6-R4:** Performance validation (including P5-R13 residual 15.6 s post-ready QML spike and constrained RAM tiers)
- **P6-R5:** Installation and deployment
- **P6-R6:** End-to-end validation & full repository test sweep
- **P6-FINAL:** Final production readiness report

**Stopping after P6-R3. Production approval remains withheld.**
