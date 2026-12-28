# P6-R5: Installation, Deployment, Compatibility and Update Safety

Rewritten 2026-12-26 to match the code as it stands at `0293b1a8` plus the uncommitted Phase 6 completion changes.
The first version of this document (2026-12-23) described an earlier design (`nikki-backup/1`, a fixed file list, no update marker, no rollback command). That text has been replaced.

Status: **accepted by the owner (2026-12-26). Every capability below is labelled with how it was checked.**

| Label | Meaning |
|---|---|
| **Verified (installed)** | Ran against a real compiled installer and frozen `Nikki.exe` on this machine, in an isolated test install |
| **Verified (tests)** | Covered by automated tests that pass |
| **Static** | Checked by reading the script or manifest, or by the packaging validator |
| **Untested** | Not run. No claim is made |

---

## 1. Summary

| Capability | Status |
|---|---|
| Per-user install without admin rights, path with spaces, `&` and non-ASCII characters | Verified (installed) |
| Installer never ships or overwrites `.env`, `data\`, browser profiles, `portable.txt` | Verified (installed) + Static (validator) |
| Upgrade from an older build keeps user data, `.env`, secrets and the browser profile byte for byte | Verified (installed) |
| In-app update: verified backup, pending marker, real installer, then "applied" on the next start | Verified (installed) |
| Interrupted or cancelled update detected on the next start ("not_applied"), nothing lost | Verified (installed, P6-R5 run) |
| Rollback command: refused while running, optional data restore, previous installer reinstall | Verified (installed) |
| Uninstall removes program files and keeps all user data | Verified (installed) |
| Corrupted database detected at start, restored from a snapshot, damaged copy kept (F-01) | Verified (installed) + Verified (tests) |
| `Nikki.exe --self-check` read-only health report | Verified (installed) |
| HTTPS-only update feed and download, mandatory SHA-256 | Verified (tests) |
| Clean Windows VM install | **Untested**: no VM is possible on this host (Section 7) |
| Windows 10 | **Untested** |
| Code signing (Authenticode) of the installer | **Untested / not implemented** |
| Behaviour across a reboot during install | **Untested** |
| Real update feed end to end (download from a published release) | **Untested**: the feed URL was a placeholder; the installer was supplied locally |

---

## 2. Where things live

| Item | Frozen install | Source run |
|---|---|---|
| Program files | `%LOCALAPPDATA%\Programs\Nikki\` (per user, `PrivilegesRequired=lowest`) | the repository |
| User root (writable) | `%LOCALAPPDATA%\Nikki\` | the repository |
| Settings | `%LOCALAPPDATA%\Nikki\.env` | `.env` |
| Data | `%LOCALAPPDATA%\Nikki\data\` (`nikki.db`, JSON state, journal, memory) | `data\` |
| Secrets | `data\secrets.json`, encrypted with Windows DPAPI for the current user | same |
| Single-instance lock | `data\nikki.lock` (one per data folder) | same |

The program folder holds no user state. An `.env` or `data\` folder found beside `Nikki.exe` from an older layout is left alone by the installer. In the P6-R5 run, a planted legacy `.env` and `data\legacy.json` beside the exe were unchanged after upgrade.

---

## 3. Installer (`packaging/installer_slim.iss`, `packaging/installer.iss`)

- **Per-user install, no elevation.** `PrivilegesRequired=lowest`, `DefaultDirName={localappdata}\Programs\{#MyAppName}`, registration under `HKCU` only. Verified (installed): `runner-not-elevated`, `per-user-registration(HKCU)` and `no-machine-registration(HKLM)` passed.
- **Never ships user state.** The `Excludes:` list is `.env,.env.local,.env.*.local,.env.*.tmp,.env.bak,\.browser_profile-agent,\.browser_profile-agent\*,\portable.txt,\data,\data\*,\.browser_profile,\.browser_profile\*`.
  - Leading `\` anchors a pattern to the bundle root, so the bundled template `_internal\.env.example` and package folders named `data` inside `_internal` still install.
  - Verified (installed, P6-R5 run): decoys planted in the bundle (`data\sub\planted_user.json`, `.env.local`, `.browser_profile\Cookies`) were not installed, and nested package data was.
- **Stale runtime removed on upgrade.** `[InstallDelete]` clears `{app}\_internal` before copying. Verified (installed): `stale-runtime-file-removed` passed in both runs.
- **Running app closed.** `CloseApplications=yes`.
- **Validator.** `scripts/build_package.py` fails the build if either `.iss` stops excluding `.env` or `data\*`, and `audit_slim_bundle` fails the slim build if a heavy package slips in or the bundle exceeds its budget (450 MB on Windows). The 2026-12-26 bundle measured **396 MB**.
- **Version check (REL-1).** `version_errors()` reports a missing or unreadable `nikki/core/version.py` as a release error instead of crashing, and still rejects a tag that does not match `APP_VERSION`. Verified (tests).

---

## 4. Updates

### 4.1 Download (`updater.check_for_update`, `updater.download_update`)
- The feed URL and the installer URL must be `https://`. Plain HTTP is refused unless a caller passes `allow_http=True`; the app never does.
- A 64-hex SHA-256 is required (`require_sha256=True`), and a mismatch deletes the download.
- File names taken from the URL are sanitised: percent-decoded, path parts dropped, `..` removed.
- The `.part` file is deleted on any interruption.
- Verified (tests).
- The installer is **not** checked for an Authenticode signature (see Section 9).

### 4.2 Starting an update (`updater.start_update`)
1. Re-verify the installer's SHA-256.
2. Run `backup_user_data()`, which writes a **`nikki-backup/2`** snapshot to `data\backups\pre-update-<stamp>\`:
   - It contains everything under `data\` except models, earlier backups, downloaded updates, crash dumps, benchmarks, face templates, packages, caches, `secrets.json`, the lock, `updater.json`, the pending marker, and logs, temp, WAL, SHM and journal files.
   - Files over 256 MB are skipped.
   - SQLite files are copied with the online backup API.
   - Every file's SHA-256 goes into `manifest.json`.
   - The free disk space is checked first.
   - The newest **3** snapshots are kept (`NIKKI_UPDATE_BACKUPS_KEEP`).
3. Write `data\update_pending.json` (`nikki-update/1`: from/to version, installer, SHA-256, backup folder).
4. Launch the installer. If launching fails, the marker is removed. If the hash check or the backup fails, nothing is launched.

Verified (installed, 2026-12-26):
- the backup verified with 9 files, including `nikki.db` and excluding `secrets.json`;
- the marker was written before the installer ran;
- the real installer moved the registration from 4.1.2 to 4.2.2.

### 4.3 Next start (`updater.reconcile_pending_update`)
- Running the new version gives **applied**. The previous version and its backup are recorded as the rollback point, and installers other than current and previous are pruned.
- Still running the old version gives **not_applied**. The installer was cancelled, failed or interrupted; the backup and the rollback point are kept.
- An unreadable marker is set aside as `update_pending.json.invalid.<stamp>`.

Verified (installed):
- *applied*: 2026-12-26 run, `previous=4.1.1`;
- *not_applied*: P6-R5 run, 2026-12-24.

### 4.4 Database migrations
- Before any schema migration, `nikki.db` is copied to `data\backups\db\nikki-pre-migrate-<versions>-<stamp>.db`, and the newest 3 are kept.
- If that copy fails, the migration still runs and the failure is logged (fail-open).
- A database whose schema is newer than the app is left untouched and logged.
- Verified (tests). In the 2026-12-26 run, the old and new builds had the same schema versions, so no migration and no pre-migrate copy happened. That is expected, and it means this path was not exercised by the install run.

---

## 5. Rollback

`Nikki.exe --rollback-update [--restore-data] [--installer PATH --sha256 HEX] [--no-launch]`

| Behaviour | Status |
|---|---|
| Refused (exit 1) while Nikki is running | Verified (installed) |
| Uses the previous version and installer recorded at the last applied update, re-checking its SHA-256. Without a record it needs `--installer` (and `--sha256`) | Verified (tests); recorded path verified (installed) |
| `--restore-data` restores the pre-update snapshot after verifying every manifest hash. Current files are kept beside the restored ones as `*.pre_rollback.<stamp>`, and the current DB as `*.corrupt.*` | Verified (installed): a `permissions.json` changed after the update came back to its pre-update content; the newer copy was kept |
| Writes a `kind: rollback` marker; the next start of the old version settles it | Verified (installed) |
| Reinstalling the previous installer over the newer version (downgrade) | Verified (installed): 4.2.2 → 4.1.2, the old app ran 75 s on the rolled-back data |

What rollback does not do:
- `secrets.json` and `.env` are not in the snapshot (by design, so secrets are never copied into unencrypted backups). They stay as they are.
- Rollback without `--restore-data` leaves data as the newer version wrote it. That is safe while the schema versions match, and it is what happened here. It has **not** been tested across a real schema change.

---

## 6. Startup checks

- **Database check (F-01, new).** Before the app starts, `nikki.db` is opened read-only and checked (`quick_check`).
  - A damaged file is restored from the newest snapshot that passes the same check: the daily `nikki-last-good-*`, the pre-migrate copies, or the pre-update backups.
  - The damaged file is renamed `nikki.db.corrupt.<stamp>`, never deleted.
  - With no usable snapshot, the damaged file is set aside and a new empty database starts. The user is told what happened.
  - A file that cannot be opened for another reason (locked, permissions) is left untouched, and Nikki refuses to start with a message saying so.
  - A last-good snapshot is written about 60 s after a healthy start, at most once a day, and the newest 2 are kept.
  - Verified (installed): a corrupted `nikki.db` was restored from `nikki-last-good-20261226-012645.db`, the damaged copy was kept at the same size, seeded user rows were present, the app kept running and the self-check was green.
- **`Nikki.exe --self-check [--self-check-out FILE]`.** A read-only report (`nikki-self-check/1`) covering:
  - frozen or not, elevation, paths;
  - required modules, database health and schema state;
  - `.env` parse (key count only, never values), template presence, pending update.
  - Verified (installed); the self-check never printed the test API key.

**Known gap (F-09, found during this work).** The self-check reports schema "current" from `schema_versions` only. A database that recorded a migration whose text later changed can pass while missing a column. See the completion report.

---

## 7. Test evidence

### 7.1 Isolated install runs on this machine (not a clean VM)
- **Host:** Windows 11 Home 10.0.26300, non-elevated user.
- **Why no VM:** Windows Sandbox and Hyper-V are not available on Home, no VirtualBox or VMware is installed, and the account is not an administrator. A VM image is a large download and needs separate approval.
- **Isolation:**
  - a separate test AppId `{0F6E5D4C-…-6C5B4A3F2E1D}`, so the real Nikki registration is never touched;
  - `LOCALAPPDATA` redirected to a scratch folder;
  - install path `…\Install Root (P6 C) ü & co\Nikki Test`;
  - offscreen Qt, no network services;
  - dummy `.env`, secrets and permissions.

**Run 2026-12-26 (P6 completion): 64 of 65 checks pass.** The old build is the 2026-12-24 bundle (installer 4.1.2, app version 4.1.1). The new build is the current tree (installer and app version 4.2.2), built with the same transforms as the release script except a test name, test AppId and fast compression.

| Phase | Checks | Result |
|---|---:|---|
| 1. Clean install of the old build, first start, seed user data and DB rows | 15 | 15 pass |
| 2. In-app update to 4.2.2, first start of the new version | 22 | 21 pass, 1 fail (explained below) |
| 3. Corrupt the DB, start 4.2.2 (F-01 in the frozen app) | 7 | 7 pass (one is the explanation row for phase 2) |
| 4. Rollback: refused while running, `--restore-data`, downgrade reinstall, start old version | 13 | 13 pass |
| 5. Manual upgrade with the new installer, then uninstall | 9 | 9 pass |

**The one FAIL:** `user-files-byte-identical-after-new-version-ran`.
- The installer itself left every user file byte-identical; that check passed.
- When 4.2.2 then **ran**, it changed `.env`, `secrets.json` and the session journal:
  - the existing keystore migration (`keystore.migrate_env_key`, since `3da1a417`, 2026-12-15) moved the plaintext `NIKKI_LLM_API_KEY` out of `.env` into DPAPI-encrypted `secrets.json`, blanking the line in `.env`;
  - the key decrypts to the original value, before and after rollback;
  - the journal file is the app's own session journal.
- This is designed behaviour, not data loss. The check is left as FAIL because the file did change and the user is not told.

**Run 2026-12-24 (P6-R5): 70 of 71 checks pass.**
- It covered a clean install of 4.1.1, upgrade to 4.1.2, an installer killed partway through followed by a repair install, the in-app update with both "applied" and "not_applied" starts, rollback, and uninstall.
- The single FAIL (`runtime-complete-after-repair`, 4282 of 4283) is the planted `_internal\.env` decoy, which the installer is meant to exclude. The check counted it as missing.

Evidence: `artifacts/perf/p6c/install/` (results log, self-check reports, DB row counts, the scripts used).

### 7.2 Automated tests
- `tests/test_p6r5_install_update_safety.py`, `test_packaging_updates_crash.py`, `test_slim_build_guard.py`, `test_build_version.py`, `test_public_release_hardening.py` pass.
- `tests/test_p6_completion.py` (31 tests, F-01/P-1/P-2/D-1/REL-1) passes.
- Full-suite results are in the Phase 6 completion report.

---

## 8. Hardware and compatibility

| | Minimum (2D avatar, cloud or small local model, typed or Google speech) | Recommended (local voice, local brain, 3D avatar) |
|---|---|---|
| OS | Windows 11, 64-bit (Windows 10 19041+ is targeted by the manifest but **untested**) | Windows 11, 64-bit |
| RAM | 4 GB | 16 GB (8 GB works without a local brain) |
| Disk | 1 GB free (about 400 MB app + data) | 8 GB free (voice, speech and local model packs) |
| CPU | 4 cores, x64 | 6+ cores |
| GPU | not needed | NVIDIA with 6 GB+ VRAM for a local model on GPU |

These figures come from measurements on one machine (RTX 4060 Laptop 8 GB, 32 GB RAM) and are **estimates for other machines**. Measured:
- about 907 MB peak working set and about 1.0–1.43 GB private bytes with the Kokoro voice and the 3D avatar on;
- the Kokoro voice is about 465 MB;
- Whisper small speech recognition on CPU is about 3 GB private;
- a local model through Ollama is extra on top of these figures.

The **2 GB RAM target is deferred**. It is not met with voice on, and it has not been measured with everything off.

---

## 9. Known limitations and open risks

| ID | Severity | Item |
|---|---|---|
| P6-R5-A | Medium | No clean-VM install, no Windows 10 run, no reboot-during-install test. The isolated runs above share this machine's runtime libraries (VC++ runtime, fonts, GPU driver) |
| P6-R5-C | Medium | Installer and app are not code-signed; the updater checks SHA-256, not Authenticode. SmartScreen will warn on first run |
| F-09 | High | Reminders schema drift in an existing database (the user's live DB) is not detected by the self-check or repaired by migrations. Found 2026-12-26, not fixed, awaiting approval |
| KM-1 | Low | The keystore migration rewrites `.env` and `secrets.json` on first start without telling the user; the key is kept |
| P6-R5-B | Low | `.env.example` misses some keys; the owner's `.env` has a multi-line value (lines 68–73) that `python-dotenv` warns about |
| P6-07 | Low | Heavy packages (`opencv-contrib-python`, `playwright`, `mcp`, `fastapi`, `uvicorn`) are still core dependencies in `pyproject.toml` |
| — | Accepted | 2D avatar is the default until the 3D freeze (P6-04) is fixed; 2 GB RAM deferred; Docker sandbox disabled |
