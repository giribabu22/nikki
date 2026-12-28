# Phase 6 Completion Report

Date: 2026-12-26.
Base: `main` @ `0293b1a8` (v4.2.2) plus the uncommitted work listed in section 3.
Scope: the owner's approval "Complete Remaining Phase 6 Items" (fixes F-01, P-1, P-2, D-1 and REL-1; the P6-R5 rewrite; `.codex-tmp` cleanup; the `.env` investigation; validation; accepted limitations).

**Nothing has been committed or pushed. Phase 6 is not marked complete and production approval is not declared: both are the owner's decisions.**

---

## 1. Outcome

| Approved item | State |
|---|---|
| F-01 database corruption detection and recovery | Done, with tests, and verified in the installed app |
| P-1 no credentials or payment data stored or logged | Done, with tests |
| P-2 complete privacy deletion | Done, with tests; raw database bytes checked |
| D-1 Windows built-in (UWP) app interaction | Done, with tests and a live Calculator run; enforcement unchanged |
| REL-1 packaging version-check failures | Done, with tests |
| P6-R5 documentation rewrite | Done: `P6-R5_INSTALLATION_DEPLOYMENT_COMPATIBILITY.md` |
| `.codex-tmp/` out of Git tracking, in `.gitignore` | Done in the index (6,956 staged deletions, files kept on disk); not committed |
| `.env` investigation, no change | Done; `.env` not modified (section 7) |
| Full suite, `test_every_intent` separately | Run (section 4) |
| Clean Windows VM install, upgrade, rollback | **Not possible on this host.** An isolated install, upgrade and rollback was run instead (section 5) |
| Accepted limitations recorded | Section 8 |

New findings during this work, **not fixed** (outside the approved scope):
- **F-09**: a reminders schema drift that breaks reminder delivery in the owner's live database.
- **H-1b**: restricted 3D assets in pushed history.

See section 9.

---

## 2. Fix-by-fix implementation

### F-01: corrupt or unopenable database (High)
- **Before:** a damaged `nikki.db` made Nikki exit silently at start, with no message, no restore and no quarantine.
- **Now:** `nikki/core/db_recovery.py` runs in `main()` before anything opens the database.
  - **Probe:** the file is opened read-only and checked with `SELECT count(*) FROM sqlite_master` plus `PRAGMA quick_check(5)`.
    - "malformed" or "not a database" means the file is damaged.
    - Any other open error (locked, permissions, a folder in the way) means it can't be read right now. The file is left untouched, and Nikki shows "Nothing was changed. Close any other copy…" and does not start.
  - **Damaged with a snapshot:** the database is restored from the newest snapshot that passes the same probe. Candidates are `backups/db/nikki-*.db` (daily last-good and pre-migrate copies) and the `backups/pre-update-*/nikki.db` copies. The damaged file and its WAL/SHM are kept as `nikki.db.corrupt.<stamp>`. The user is told when the restored copy is from.
  - **Damaged with no snapshot:** the damaged file is set aside (quarantined) and a new database is created. The user is told that nothing was deleted and where the old file is.
  - **Snapshots:** about 60 s after a healthy start, a background thread saves `backups/db/nikki-last-good-<stamp>.db`. It saves at most one a day, only after an integrity check, and keeps 2.
  - **Notice:** shown as a message box (Qt if available, else Win32).
- **Tests:** 6 in `tests/test_p6_completion.py`:
  - healthy and missing files;
  - restore from the newest good snapshot, skipping a damaged one;
  - quarantine when there is no snapshot;
  - an unopenable file left untouched;
  - daily snapshot rules and pruning;
  - the startup notice and the start blocked when the file can't be read.
- **Installed check:** in the frozen 4.2.2 app, a corrupted DB was restored from `nikki-last-good-20261226-012645.db`. The damaged copy was kept at the same size, the seeded user rows were present and the app kept running.

### P-1: credentials and payment data (High privacy)
- **Detection:** `redact.sensitive_kind()` and `redact.redact_sensitive()` cover:
  - stated secrets ("my password is …", "PIN = …", CVV, OTP, verification codes, card, account, routing, IBAN, sort code, Aadhaar, SSN, net-banking IDs);
  - 13–19-digit card numbers that pass the Luhn check.
  - Ordinary sentences ("my password is not working", "what is my password?", phone numbers, long timestamps) are not flagged.
  - Masking is idempotent.
- **Not stored:** "remember …" refuses and says why: "I won't save that, it looks like a PIN… A password manager is the safe place for those". The semantic store's `learn()` also refuses, so learning from conversation cannot store them either.
- **Not logged:** the conversation log and rolling summary, `history.txt` and the dated transcripts, the session journal and every audit field (`name`, `args`, `outcome`, `detail`) are masked as they are written.
- **Tests:** 17:
  - 7 detection-and-masking cases;
  - 7 ordinary-text cases;
  - the store refuses and the command refuses with nothing written;
  - transcripts, journal and audit are masked.

### P-2: complete privacy deletion (High privacy)
- **Before:** "forget about X" deleted the memory rows only. The term survived in:
  - FTS segments and free pages;
  - the conversation log, transcripts, journal and digests;
  - the audit log, which the reply even admitted.
- **Now:** `recall.forget_everywhere()`:
  1. turns on `PRAGMA secure_delete` for the memory and audit databases;
  2. deletes the matching facts, memories and guesses;
  3. removes matching lines from the conversation log, transcripts (`history.txt`, dated JSONL, word counts), session journal and digests;
  4. redacts the term in earlier audit entries (`AuditLog.redact_term`):
     - if the HMAC chain was intact, it is resealed from the first changed row, so it still verifies;
     - a chain that was already broken is not resealed, so tampering is not hidden;
     - one record is appended, "privacy/forget_redaction: N earlier audit entries redacted on request", which keeps the deletion itself auditable without the term;
  5. runs `optimize` on both FTS indexes;
  6. restores `secure_delete`;
  7. runs `VACUUM` and `wal_checkpoint(TRUNCATE)`.
  - The reply no longer repeats the topic.
  - The command is audited as `forget about [forgotten]` (`audited_text`), so forgetting doesn't write the topic again.
- **Tests:** 3, plus a check that the conversation store exposes `forget_matching`:
  - the term is gone from the raw bytes of the DB and WAL, and from every file store;
  - the chain verifies and the deletion record exists;
  - `secure_delete` is back to 0;
  - a tampered chain is not resealed;
  - the command neither echoes nor audits the topic.
  - `test_recall_commands.py` was updated: the old assertion expected the reply to say the logs still held the topic.

### D-1: Windows built-in apps (High automation)
- **Before:** Calculator, Settings and other UWP apps showed up as `ApplicationFrameHost.exe`. The policy refused with a meaningless name, and allowlisting that name would have opened every UWP app at once.
- **Now:**
  - `win32_windows.hosted_app()` resolves a frame-host window to the app that owns its `Windows.UI.Core.CoreWindow` child (for example `CalculatorApp.exe`), and `list_windows` and `window_info` use it.
  - `ui_policy.check()` always refuses the frame host itself, even when allowlisted, with "I can't tell which app owns that window right now…".
  - `calculator` is an alias for `calculatorapp`.
  - **Unchanged:** `win_control` permission, the `NIKKI_UI_APPS` allowlist (defaults the same), and destructive-name refusals.
- **Tests:** 2: frame-host resolution, and the policy using the hosted app (allowlisted, default-refused with guidance, `win_control` off refused, frame host refused).
- **Live check** (scratch data dir, `artifacts/perf/p6c/desktop_probe_d1_*.json`):
  - with `calculatorapp` allowlisted, Nikki launched Calculator, pressed 7 + 5 = and the display read 12; denied permission left the display unchanged; a missing control was reported; close was verified;
  - with the default allowlist, it refused with "Add calculatorapp to NIKKI_UI_APPS".
  - D-2 (the verifier sometimes says "couldn't see anything change" after a real click) is still open and was not in scope.

### REL-1: packaging version check (Medium release)
- **Before:** `version_errors()` raised on a missing `nikki/core/version.py`, which broke the packaging tests.
- **Now:** it returns a clear release error for a missing or unreadable file, and for a version it can't parse. It still rejects a tag that does not match `APP_VERSION`. The test fixture now writes a real `version.py`.
- **Tests:** 2 new, plus the existing packaging tests (26) passing.

---

## 3. Modified files (uncommitted)

**Code:**
- `nikki/core/db_recovery.py` (new)
- `nikki/main.py`
- `nikki/core/redact.py`
- `nikki/core/audit.py`
- `nikki/core/memory_fts.py`
- `nikki/core/intents.py`
- `nikki/mind/recall.py`
- `nikki/mind/digests.py`
- `nikki/ai/history.py`
- `nikki/ai/conversation.py`
- `nikki/ai/session_journal.py`
- `nikki/ai/semantic_memory.py`
- `nikki/automation/command_intents.py`
- `nikki/automation/commands.py`
- `nikki/automation/ui_policy.py`
- `nikki/perception/win32_windows.py`
- `scripts/build_package.py`

**Tests:**
- `tests/test_p6_completion.py` (new, 31 tests)
- `tests/test_p6r5_install_update_safety.py` (fixture writes `version.py`)
- `tests/test_recall_commands.py` (forget reply)

**Repository:**
- `.gitignore` (`.codex-tmp/`)
- the index: 6,956 staged deletions under `.codex-tmp/`, files still on disk.

**Docs:**
- `docs/nikki-phase-6/P6-R5_INSTALLATION_DEPLOYMENT_COMPATIBILITY.md` (rewritten)
- `docs/nikki-phase-6/P6-R6_FINAL_PRODUCTION_VALIDATION.md` (updated earlier today)
- this report.

**Evidence:**
- `artifacts/perf/p6c/` (`full.xml`, `every_intent.xml`, `install/`, `desktop_probe_d1_*.json`).

Not modified: `.env`, `data/secrets.json` and `data/permissions.json`. Their hashes are the same as at the start (`49AD7BC8`, `9758A99A`, `BBE9F1BB`).

---

## 4. Test results

| Run | Tests | Passed | Failed | Errors | Skipped | Time | Evidence |
|---|---:|---:|---:|---:|---:|---:|---|
| Full suite (2026-12-26) | 9,017 | 8,969 | **22** | 0 | 26 | 461 s | `artifacts/perf/p6c/full.xml` |
| `test_every_intent`, run separately | 548 | 548 | 0 | 0 | 0 | 13 s | `artifacts/perf/p6c/every_intent.xml` |
| `tests/test_p6_completion.py` (new) | 31 | 31 | 0 | 0 | 0 | | |
| Packaging tests (P6-R5 safety, slim guard, build version, release hardening) | 26 | 26 | 0 | 0 | 0 | | |
| Ruff on every changed file | | | | | | | "All checks passed!" |

Baseline: `artifacts/perf/p6r6/full_after_fix_2.xml`, 8,438 tests, 24 failed.

**No new failure was introduced.** All 22 failures are pre-existing. 21 also fail in the baseline. The 22nd, `test_recall_commands::test_continue_with_no_history`, is order-dependent:
- it fails with the same assertion in the P6-R6 revalidation run (`artifacts/perf/p6r6/revalidation/full.log:214`) and in the 2026-12-23 P5 runs;
- it passes alone, and it passed in the baseline only because the tests ran in a different order;
- an earlier test leaves work state ("accesshub camera optimization", a sample phrase from `intent_examples.py`) that "where was I" then reads.

**Three baseline failures now pass:** `test_validate_packaging_files_requires_env_and_data_exclusions` and `test_slim_spec_must_exclude_heavy_packages` (both REL-1), and `test_avatar_3d_view_async_init_is_fast_and_does_not_block`.

**The 22 pre-existing failures, all outside the approved scope and untouched:**

| Area | Tests | Cause |
|---|---|---|
| Conversation dataset gates (`test_dialogue_classifier_*` ×5, `test_review_workflow` ×2, `test_training_pipeline` ×2, `test_conversation_benchmark` ×1) | 10 | v8 dataset became canonical after the tests froze v4–v7 hashes and counts (training gate locked, 274 vs 105 rows, `v8` vs `v7`) |
| `test_suggestion_flow` ×2, `test_dashboard` ×1 | 3 | A real Downloads-folder count (40 items) leaks into the suggestion checks |
| `test_routing_eval` timer ×2 | 2 | Timer phrases not routed (part of R-1) |
| `test_preference_recall` short-answer [sqlite/json] | 2 | The prompt no longer contains "Keep speech very short" |
| `test_day7_cross_cutting` `.env.example` | 1 | 13 keys missing from `.env.example` (P6-R5-B) |
| `test_screen_inspector` structured elements | 1 | 0 of 2 elements found by the screen inspector |
| `test_e2e_live_skydive` offline | 1 | Task runner did not finish in 10 s |
| `test_perf_baseline` harness owner | 1 | Windows `Access is denied` on a temp file |
| `test_recall_commands::test_continue_with_no_history` | 1 | Order-dependent, explained above |

---

## 5. Windows installation, upgrade and rollback

**A clean VM was not run.** This machine is Windows 11 Home (no Windows Sandbox, no Hyper-V), has no VirtualBox or VMware, and the account is not an administrator. Getting a VM image means a multi-GB download, which needs the owner's approval. A GitHub Actions Windows runner is the other option, and needs a push.

**What was run instead:** an isolated install on this machine.
- Separate test AppId; `LOCALAPPDATA` redirected to a scratch folder.
- Install path with spaces, `ü` and `&`; non-elevated.
- Dummy `.env`, secrets and permissions; seeded memory and episodic rows in `nikki.db`.
- Old build: the 2026-12-24 installer 4.1.2 (app 4.1.1). New build: the current tree compiled to 4.2.2 (bundle 396 MB, audit clean; setup 144.5 MB with fast compression).

**Result: 64 of 65 checks pass** (`artifacts/perf/p6c/install/results.log`).

| Phase | Result |
|---|---|
| Clean install of the old build, first start, data seeded | 15/15 |
| In-app update to 4.2.2: verified backup (9 files, DB included, `secrets.json` excluded), marker, real installer, start settles "applied", rollback point recorded, last-good DB snapshot written, DB rows intact, no crash, no background failures | 21/22 |
| F-01 in the frozen app: corrupt DB restored, damaged copy kept | 7/7 |
| Rollback: refused while running; `--restore-data` brings back pre-update data and keeps the newer copy beside it; downgrade reinstall to 4.1.2; the old app runs on the data; DB rows intact; files match the seeded state; API key recoverable | 13/13 |
| Manual upgrade with the new installer (user files byte-identical), uninstall (program removed, all 14 user files and the DB kept) | 9/9 |

**The one FAIL:** after the new version ran, `.env` and `secrets.json` had changed.
- This was the existing keystore migration (since 2026-12-15), which moves a plaintext API key out of `.env` into DPAPI-encrypted `secrets.json`.
- The key decrypts to the original value, after the upgrade and after the rollback. The installer itself changed no user file.
- Recorded as KM-1: the user is not told about this change.

The earlier P6-R5 run (2026-12-24) passed 70 of 71. It also covered an installer killed partway through, a repair install, and the "not_applied" start.

---

## 6. P6-R5 documentation

Rewritten: `docs/nikki-phase-6/P6-R5_INSTALLATION_DEPLOYMENT_COMPATIBILITY.md`.
- Every capability is labelled Verified (installed), Verified (tests), Static or Untested.
- Clean VM, Windows 10, code signing, reboot during install and a real published feed are marked **Untested**.
- It documents:
  - the real backup format (`nikki-backup/2`, whole data folder minus the skip list, 256 MB per-file cap, 3 kept);
  - the update marker and the next-start settle;
  - the rollback command and its limits;
  - pre-migration snapshots;
  - the startup DB check and the self-check;
  - hardware requirements.

---

## 7. `.env` investigation (no change made)

- **Timeline (SHA-256 prefix, size, time):**
  - `49AD7BC8` (3,421 B), 2026-12-23 17:35;
  - `8F8A8D67` (3,420 B), 19:16 on 12-23, while the owner's Nikki was running (from 19:12);
  - back to `49AD7BC8`, 03:20 on 12-24, while the owner's Nikki was running (from 02:58);
  - rewritten with identical bytes at 2026-12-26 00:14 by the instance running now.
- **Difference:** the older version is exactly 1 byte shorter.
  - It is not an encoding difference: BOM and CRLF variants were tried and none produced `8F8A8D67`.
  - No copy of `8F8A8D67` survives anywhere, so a line-by-line comparison is not possible.
  - A 1-byte change that later went back exactly matches one setting switched `true`→`false` and back from Nikki's own Settings or a voice command (`env_file.update_env` rewrites the whole file).
  - Candidates are the keys that are `false` now: `NIKKI_AUTH_REQUIRED`, `NIKKI_AGENT_CLOUD_ESCALATE`, `NIKKI_LOW_MEMORY`, `NIKKI_HUD_PINNED`, `NIKKI_SILENT_MODE`.
- **Conclusion:** the "older version" on 12-24 03:20 was the owner's running app writing a setting back, not an install, update or rollback. The current file is that same earlier version.
- **Other findings, for the owner to decide:**
  - lines 68–73 are the continuation of a multi-line value (audio device names), which causes the `python-dotenv` warnings on lines 69, 70 and 73;
  - `NIKKI_UI_APPS` is not set, so the default allowlist applies.
- **Nothing changed.**

---

## 8. Known limitations (accepted for the B release, not features)

- **2D avatar is the default** until the 3D freeze (P6-04, a 16.6 s QML incubation stall) is fixed.
- **2 GB RAM is deferred.** Measured with voice and the 3D avatar on: about 907 MB peak working set and 1.0–1.43 GB private. Whisper small on CPU adds about 3 GB.
  - Documented requirement: **minimum 4 GB RAM** (2D, cloud or small local model) and **recommended 16 GB** (local voice, brain and 3D).
  - These are estimates from one machine (P6-R5 section 8).
- **Docker sandbox stays disabled** (P6-06, egress not restricted).
- **Not covered by tests or fixes:**
  - no clean-VM, Windows 10 or reboot-during-install test;
  - no code signing;
  - routing accuracy 92–93% against a 97% baseline with 1 false action (R-1);
  - D-2 verifier false negatives;
  - F-02, F-03 and P6-07 as listed in P6-R6.

---

## 9. New findings that need a decision

| ID | Severity | Finding | Proposed action |
|---|---|---|---|
| F-09 | High | The owner's running Nikki has logged `background_step_failed` every 15 s since 2026-12-26 00:30 (`KeyError: 'retry_anchor'`, `companion/reminders.py:1468`). The owner's `nikki.db` records reminders schema 4, but its `reminders` table has no `retry_anchor` column: the v4 migration text was changed after this database had applied it. One due reminder cannot be delivered. The self-check reports the schema as "current". Not caused by this work (`reminders.py` and `db.py` are untouched). It did not reproduce in the install run, because the 4.1.2 database already had the column | Approve a repair: add a missing-column check to the reminders migrations, with a test. Back up the DB first |
| H-1b | Medium (licensing) | Pushed commit `5a8b2539` contains `.codex-tmp/` copies of restricted 3D assets the main tree deliberately excludes: clonex (1,388 files) and michelle/mira (2,782 files). Untracking stops it going forward but does not remove it from history | Owner decision: rewrite history and force-push (needs separate approval), or accept if the repository is private. Visibility could not be checked: `gh` is not signed in |
| KM-1 | Low | The keystore migration changes `.env` and `secrets.json` on first start without a notice | Optional: tell the user once |
| — | Optional | `calculatorapp` is not in the default UI allowlist, so Calculator needs `NIKKI_UI_APPS` | Owner decision |

---

## 10. Rating

**Recommendation: B (conditionally ready), with one B condition not met.** The conditions are the "To reach B" list in P6-R6 section 23.

| B condition | State | Evidence |
|---|---|---|
| 1. F-01 fixed | Met | Section 2; 6 tests; frozen-app restore in the install run |
| 2. P-1 and P-2 fixed | Met | Section 2; 20 tests; raw DB/WAL bytes free of the term |
| 3. D-1 fixed | Met | Section 2; 2 tests; live Calculator 7+5=12 and refusal with defaults |
| 4. P6-R5 approved, doc rewritten | Met | Owner approval 2026-12-26; section 6 |
| 5. REL-1 fixed, H-1 decided, next release after the above | Partly | REL-1 fixed; `.codex-tmp` untracked; history decision (H-1b) open; nothing committed or released |
| 6. Clean-VM install, upgrade and rollback | **Not met** | Not possible on this host. Isolated install, upgrade and rollback: 64/65, with the one FAIL explained (section 5) |
| 7. Highs not fixed accepted in writing | Met | Owner approval: 2D default, 2 GB deferred, Docker disabled (section 8) |

**Also open, and weighing against B:**
- **F-09** (High, found today) breaks reminders on the owner's existing database. It does not affect a fresh install or the upgrade path tested, but it shows that schema drift in an existing database goes undetected.
- **R-1** (Medium) remains open.

**Plainly:** the code-side B conditions are met and tested. The release is not B until (a) a clean-VM or CI-runner install, upgrade and rollback passes, (b) F-09 is fixed or accepted, and (c) the work is committed and released. Only the owner can approve Phase 6 completion or production.
