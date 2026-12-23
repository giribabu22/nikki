# P6-R6 — Final Production Validation and Readiness Assessment

Date: 2026-12-24 · Repository HEAD: `689e0881` (branch `main`) · Host: Windows 11 Home 10.0.26300, i7-13650HX (14C/20T), 31.7 GB RAM, RTX 4060 Laptop 8 GB, Python 3.11.15

Status: **validation complete; awaiting the owner's final decision.** This document does not approve Phase 6 and does not declare Nikki production-ready. Nothing was committed or pushed.

---

## 1. Executive summary

**Assessment: C. NOT PRODUCTION READY.**

Nikki's core is in good shape. On this machine, every critical everyday workflow passed: conversation, memory, preference recall, follow-ups, reminders, restart continuity, permission enforcement, the local API's approval boundary and the file, shell and network guards. The test suite is the healthiest it has been in this phase: 8,330 of 8,381 tests passed, and 10 earlier failures are now fixed. All 6 failures that are new against the baseline trace to the test machine's state, not to product regressions. From a fresh frozen build, the install, upgrade, interrupted-install, rollback and uninstall paths passed 70 of 71 isolated checks. The single failure is a known harness artifact (section 9).

A production release still needs these resolved first:

1. **Corrupt database bricks startup with no message (new, High).** If `data/nikki.db` is unreadable, the real launcher exits with code 1 after about 2 seconds. Nothing appears on screen, nothing is restored, and the file is not quarantined. The only trace is in `data/nikki.log`. The user's data bytes are kept, so nothing is lost, but the app cannot be used. A fix belongs to P6-R3's reliability scope, so it was not applied without approval (section 7).
2. **The release cannot be rebuilt from a commit.** All Phase 6 work (P6-R1 to P6-R6) sits in the shared working tree and index, mixed with another tool's staged work. A release built today could not be reproduced from HEAD (P6-10).
3. **Performance targets are unmet with the owner's own profile.** The 3D avatar still freezes the window for about 13 seconds after start (P6-04). The 2 GB-RAM target is not met by any profile measured; the lightest is 1.14 GB private memory (P6-R4-A).
4. **Release evidence gaps.** There is no clean-VM install, no code signing and no Docker egress sandbox test (P6-05, P6-06, P6-R5).
5. **P6-R5 was never formally accepted.** Its frozen-build verification finished in this pass (section 9), but its final report was never delivered and the owner has not approved it.

Section 15 lists what would move the assessment to B and then to A.

## 2. Initial repository state

- HEAD `689e0881` on `main` (a merge of `origin/main`), with `59c69538` (classic 2D avatar) below it.
- The working tree and index are heavily shared. Another tool (Codex) has staged a large change set: `.codex-tmp/`, `artifacts/`, `datasets/`, many docs, and many `nikki/` and `tests/` files. Most P6-R5 files are staged by that tool, with P6-R5 worktree edits on top:
  - Staged and also modified: `nikki/core/config.py`, `packaging/installer.iss`, `packaging/installer_slim.iss`, `scripts/build_package.py`.
  - Modified only: `nikki/core/env_file.py`.
  - New, staged and modified: `nikki/core/install_check.py`, `tests/test_p6r5_install_update_safety.py`, `tests/test_p6r5_update_recovery.py`.
  - Staged: `.env.example`, `main.py`, `nikki/core/db.py`, `nikki/core/settings.py`, `nikki/core/updater.py`, `nikki/main.py`, `nikki/ui/ui_menu.py`.
- At the start of the pass, no PyInstaller build was running, the real Nikki was not running (its lock's PID was dead), and Ollama was up.
- Background load during all measurements: Docker 27.5.1 was running another project's containers (`object_detector` ×2 at about 323% and 230% CPU, `camera_manager` at about 77%). Host CPU averaged about 33%. All numbers in this report were taken under that load.
- Protected-file SHA-256 baseline, recorded before any test:

| File | Size (bytes) | SHA-256 (prefix) |
|---|---|---|
| `.env` | 3,420 | `8F8A8D67…4C16` |
| `data/secrets.json` | 1,877 | `9758A99A…6574` |
| `data/permissions.json` | 348 | `BBE9F1BB…6DCF` |
| `data/nikki.db` | 2,023,424 | `0BF8E1FA…CBF6` |
| `data/nikki.db-wal` | 4,136,512 | `1DA54476…D2F8` |
| `data/nikki.db-shm` | 32,768 | `2493AD07…4CCD` |
| `data/profile.json` | 5,728 | `F69BFA3B…D0EF` |
| `data/setup_done.json` | 52 | `E0B3C03C…AFD7` |
| `data/onboarding_done.json` | 52 | `5D4FC430…F6B2` |
| `data/appearance.json` | 169 | `4C17F1F5…4F4F` |
| `%LOCALAPPDATA%\Programs\Nikki\.env` | 204 | `997C30DC…D0A0` |
| `%LOCALAPPDATA%\Nikki\bootstrap_done.json` | 133 | `124B5FB3…D571` |

`data/settings.json`, `data/reminders.json`, `memory/events.jsonl` and `memory/habits.json` do not exist.

The `.env` hash differs from the one recorded in P6-R2 and P6-R4 (`49AD7BC8…`). Its modified time is 2026-12-23 19:16:26, while the real Nikki was running (lock PID 6452), which falls between P6-R4 and P6-R5. Neither validation pass changed it. P6-R5 and P6-R6 both started from `8F8A8D67…`.

## 3. Phase 6 task verification

| Task | Report present | Changes present in tree | State entering P6-R6 |
|---|---|---|---|
| P6-R1 Production audit | `P6-R1_PRODUCTION_AUDIT.md` | Audit only | Risks P6-01 to P6-11 carried |
| P6-R2 Security validation | `P6-R2_SECURITY_VALIDATION.md` | Approval tiers, API boundary, provider binding | Verified again here (section 5) |
| P6-R3 Reliability and recovery | `P6-R3_RELIABILITY_AND_RECOVERY.md` | Atomic saves, fail-closed JSON, scheduler survival | Verified again (section 7); one new High gap |
| P6-R4 Performance validation | `P6-R4_PERFORMANCE_VALIDATION.md` | Measurements, `scripts/perf_baseline.py` | Re-measured (section 8) |
| P6-R5 Install, deploy and update | `P6-R5_INSTALLATION_DEPLOYMENT_COMPATIBILITY.md` (earlier pass's text) | Updater rewrite, pre-migration DB snapshot, `install_check`, BOM-safe `.env`, anchored installer excludes, `[InstallDelete] {app}\_internal` | **Not formally accepted**; see below |

P6-R5 blocker, stated plainly:
- The previous session's final frozen rebuild was stopped before it finished. The P6-R5 final report and its document rewrite were never delivered, so the on-disk P6-R5 document predates the last fixes. It also has trailing whitespace on line 3, which `git diff --cached --check` reports.
- In this pass the frozen bundle was rebuilt from the current tree and the isolated install harness was rerun (70 of 71 checks pass). The BOM `.env` fix, which had failed in the previous harness run, now passes (section 9).
- One P6-R5 defect was found: `install_check` treats `speech_recognition` as optional, but the app cannot start without it (section 7, F-07).
- P6-R5 is therefore technically verified but not approved. Approving it is the owner's decision.

## 4. Architecture and application health

| Area | Result | Evidence |
|---|---|---|
| Startup | Window ready in 2.06 s (2D) and 2.86–3.08 s (3D, lightweight). Full user profile ready in 4.07 s. | Section 8 |
| Shutdown | Launcher exits cleanly. Live harness runs killed only their own processes. Local brain `stop()` returns. API server stops cleanly. | Live runs, E2E, API probe |
| Background services | Reminder scheduler survives a crashing tick: 4 more ticks, still RUNNING, `reminder_scheduler_tick_failed` logged. A failing warm-up stage does not block the next. | `fail.json` worker_crash 3/3 |
| Logging | `app_log` uses a rotating handler (512 KB × 5 files) with a redacting filter and formatter. `local_brain.log` also rotates. | Code inspection |
| Sensitive data in logs | 0 secret hits across 43 real log, crash and history files. `.env` holds no secret values; the 5 secrets in `data/secrets.json` are DPAPI-encrypted blobs. | `log_secret_scan.py` |
| Exception reporting | Most failures are logged and spoken. Exception: a corrupt or unavailable database at startup is logged only and never shown (F-01). | Section 7 |
| Cancellation | 181 cancellation, stop, interrupt and barge-in tests pass, 0 failing (`test_stop_everything` 17, `test_voice_safety_remediation` 35, reminder and turn-taking suites, barge-in hand-off). | Full suite |
| Restart and recovery | Supervisor restarts on native crash codes only, up to 5 times. A Python exception exits with code 1 and is not restarted, which is why F-01 leaves the app down. | `main.py` |
| Resource release | Section 8 | Live runs |

"Errors visible and actionable" holds for network, AI, permission, storage and voice failures. It does not hold for the startup database failure (F-01). Two messages are misleading: "still initializing" when the AI endpoint is dead (F-04), and a buy score computed from placeholder prices (F-05).

## 5. Security and privacy results

| Check | Result | Evidence |
|---|---|---|
| Local API binds to loopback only | PASS | `api_probe.json` |
| No token, wrong token, non-Bearer scheme | 401 each | `api_probe.json` |
| Valid token accepted; token never echoed | PASS | `api_probe.json` |
| HIGH-tier approval via API | Refused (403 "Local voice or dialog approval required"); row stays pending | `api_probe.json` |
| API can deny | PASS (200) | `api_probe.json` |
| FORBIDDEN approval | Refused via API (409) and via dialog | `api_probe.json` |
| Memory search without `personal_info` | Refused (403) | `api_probe.json` |
| Forbidden shell commands (`format`, `rm -rf /`, `del /s /q System32`, `reg delete`, `vssadmin`, `powershell -enc`, `curl … \| bash`, `shutdown`, recursive `Remove-Item` on a user root) | All forbidden by agent policy | `guard_probe.json`, `guard_probe2.json` |
| Benign shell (`git status`, `python --version`) | Read tier, allowed | Same |
| Package install (`pip install`) | Needs approval | `guard_probe2.json` |
| Shell working directory outside allowed roots | Refused | `guard_probe.json` |
| File write outside roots, traversal, `C:\Windows`, through a junction | Refused; nothing written | `guard_probe.json` |
| File write inside a project root | Allowed and verified | `guard_probe2.json` |
| Write to `.env` | Refused (`secret_file`) | `guard_probe2.json` |
| SSRF: loopback, cloud metadata, private ranges, `file://` | Refused; public HTTPS allowed | `guard_probe.json` |
| Network permission off | Weather says the permission is off and names the setting | `fail.json` net_refused |
| Permission file corrupt | Fails closed (every permission False); file not overwritten | `fail.json` json_corrupt |
| Permission file read-only | Grant raises and is not activated; revoke still applies in memory | `fail.json` perm_denied |
| Typed MEDIUM-risk actions (memory save, reminder) | Confirmation asked; an unconfirmed action never runs | `e2e_core.json` |
| 1,000 security-category tests | 993 passed, 0 failed, 3 skipped | Section 10 |
| Microphone and camera authorization | 61 camera-related and 49 microphone-related tests pass, 0 failing; no live device test in this pass | Full suite |
| Failed permission save shown in the Hub (P6-R2-B) | Save raises `OSError` and the grant is not activated (verified); the Hub's on-screen error was not verified live | `fail.json` perm_denied |

Security findings (no regressions introduced):

- **S-1 Low (open, strict xfail): MCP tool name takeover at the bare registry level.** `ToolRegistry` keys tools by bare name (`test_registry_contract::test_external_server_cannot_take_over_a_trusted_tool_name`, strict xfail). In production this is mitigated twice:
  - When tools register, the MCP client refuses a bundled tool name served by anything other than Nikki's own server (`tool_name_refused`, `nikki/core/mcp/client.py:361`).
  - At dispatch, `adapters.py:809` and `gateway.py:157` re-check `bundled_provider` and fail closed.
  - Residual: two external servers can still shadow each other's non-bundled names, and the bare-name registry API remains unsafe for any new caller that bypasses `MCPClient.initialize`.
- **S-2 Low: the two shell classifiers disagree.** `shell.classify_shell_command("Remove-Item -Recurse -Force C:\Users")` returns `system`, not `forbidden`. The agent policy, which is what the only `shell_exec` path consults, forbids it (`policy.py:320`), so there is no exposure today. This is a defence-in-depth gap.
- **S-3 Medium (carried): legacy `confirmed=True` call paths** (P6-R2-A). `commands.py:1336` and `command_intents.py:854` still pass `confirmed=True` to the MCP client after their own spoken confirmation. They do not go through `bundled_provider`, but they rely on the client's registration-time refusal above.

## 6. End-to-end workflow results

All runs used the real `NikkiState`, the real `commands.handle` pipeline, silent mode and the real local brain (`gemma4-e2b`, ready in 8.76 s cold and 5.76 s on restart), in an isolated data root. Results are in `e2e_core.json`.

### A. Core AI

| Step | Result |
|---|---|
| Memory save (typed) | Confirmation asked; "yes" → "Got it, I'll remember that." |
| Same-session retrieval | "You prefer teal." |
| Preference save | Confirmed → "Got it, short answers from now on." |
| Follow-up reference | "tell me one fact about the Eiffel Tower" → "how tall is it?" → "It's about 330 meters tall." |
| A new question while a confirmation is pending | Answered ("The capital of France is Paris."); the pending action is not executed |
| Conversation persisted | 24 rows, both roles |
| After restart: memory, preference, continuity | All pass ("We were just talking about the Eiffel Tower facts.") |
| Local command after restart | "It's 02:10 AM." |

Typed-turn latency on the local model: 1.6–5.6 s for model-backed turns (the first was 1.8 s) and 0.03–0.09 s for local commands and confirmations.

UX note (Low): the confirmation reads "Do you want me to Explicitly store a fact about yourself?". The intent's description is pasted in with its capital letter.

The two FAILs in that file are wrong expectations in my harness, not product faults. Voice-sourced reminders also ask for confirmation by design, so the unconfirmed water reminder correctly does not exist after restart.

### B. Voice

- Silent-mode TTS reached the said-listeners in every turn.
- When the voice stack cannot be imported, `say()` and `listen()` degrade without crashing (`no_mic`) and typed chat still works.
- 1,207 voice-category tests: 1,206 passed. The one failure, `test_tts_lazy_import`, predates the baseline.
- Live first speech: 4.13 s (2D), 6.2–8.1 s (3D), 13.6 s (full profile).
- Finding F-06: `tts.voice_available()` returns True even when the voice stack is blocked. Callers believe speech will work.
- A live microphone or speaker round trip was not run in this pass (unattended, 2 AM).

### C. Reminders (live app, isolated tree, seeded data)

| Step | Result |
|---|---|
| Creation (typed and voice) | Confirmation asked; created on "yes" |
| Persistence across restart | Confirmed reminder survives |
| Missed reminder recovery | At startup: "While I was away, you missed: P6R6 missed reminder". Status `missed`; one claim of kind `missed` |
| Due delivery | Delivered once (status `delivered`, one claim of kind `normal`, no duplicates) |
| Timeliness | **About 91 s late.** Due around 02:25:55, spoken at 02:27:26 as "Earlier, you had a reminder: …". A lower-urgency special-day line was spoken first at 02:26:14 (F-02) |
| Scheduler crash tolerance | Survives a crashing tick (section 4) |

### D. Desktop automation

- 957 automation-category tests: 947 passed, 4 failed, 6 skipped.
- All 4 failures are new against the baseline and environment-caused. The task runner's `_refresh_desktop` does a real UI Automation walk of the foreground window. With VS Code in front, one snapshot takes 3.7–4.2 s (`uia_probe.py`), which pushes `file_runner_rename`, the skydive undo test and the offline skydive E2E past their 5–10 s joins.
- Approval gating, forbidden-action refusal and the junction and traversal guards pass (section 5).
- No live mouse and keyboard run was made in this pass; only the suite covers that path here.

### E. Browser and integrations

- Network off: an honest refusal that names the setting.
- Network down: an honest "couldn't reach" message. Two wording findings: a stray "?." in the weather reply, and the gold-price reply (F-05).
- SSRF guards hold (section 5).
- The agent pre-warm, which loads the MCP browser link, is now traced to the first microphone listen (section 8, P6-R4-B).
- A live web task was not run (no network-dependent live tests in this pass).

### F. Memory and persistence

| Step | Result |
|---|---|
| Atomic saves under a full disk (ENOSPC injected) | Strict save raises errno 28; original intact; no temp files left; best-effort failures logged |
| Corrupt JSON | Permissions fail closed; corrupt file not overwritten ("refusing to overwrite"); appearance falls back to defaults |
| Corrupt database | **Fails to start; bytes preserved; no recovery offered (F-01)** |
| Database unavailable | Same as corrupt (`OperationalError: unable to open database file`) |
| Preferences across restart | PASS (E2E restart) |
| Settings save path | 18 settings and settings-persist tests pass, 0 failing; not exercised live |
| Backup and restore | Pre-update backup, restore and rollback pass in the frozen install (section 9). Scheduled DB backups are still not wired in (P6-R3-B) |
| Memory-category tests | 973: 971 passed; the 2 failures (`preference_recall` json and sqlite) predate the baseline |

## 7. Failure and recovery results

Every scenario ran in an isolated data root (`fail_harness.py`; results in `fail.json`). None touched real user data.

| Scenario | Detected | Reported honestly | Data protected | No false success | Recovery |
|---|---|---|---|---|---|
| Network unavailable (refused) | Yes | Yes, names the setting | Yes | Yes | Works once enabled |
| Network down | Yes | Mostly; gold advice uses a placeholder (F-05) | Yes | **Partly**: a buy score on placeholder data | Retries next ask |
| AI model unavailable | Yes | **No**: says "My local brain is still initializing" while the endpoint is dead (F-04) | Yes | Yes | Local commands still work |
| Database unavailable | Yes (logged) | **No UI message** | Yes, bytes preserved | Yes | **None**: app exits (F-01) |
| Corrupted database | Yes (logged) | **No UI message** | Yes, bytes preserved | Yes | **None**: app exits (F-01) |
| Corrupted JSON | Yes | Yes (logged) | Yes, not overwritten | Yes | Defaults or fail-closed |
| Missing dependency: voice stack | Yes | Partly; `voice_available()` stays True (F-06) | Yes | Partly | Typed chat works |
| Missing dependency: `speech_recognition` | App cannot import `nikki.automation.commands` | **`install_check` reports ok=True** (F-07) | Yes | **No** (self-check passes) | None |
| Permission denied (read-only file) | Yes | Yes (raises) | Yes, file unchanged | Yes, grant not activated | Revoke still applies |
| Voice service unavailable | Yes | Yes (`no_mic`) | Yes | Yes | Typed chat |
| Background worker crash | Yes | Yes (logged) | Yes | Yes | Scheduler keeps running |
| Interrupted startup (killed mid-run) | Covered by the live harness and the lock check | — | Yes | — | Next start works |
| Interrupted update or install | Yes | Yes (self-check fails) | Yes | Yes | Rerunning setup repairs (section 9) |
| Insufficient storage | Yes | Yes (errno 28 raised) | Yes | Yes | No partial files |
| Task cancellation | Yes | Yes | Yes | Yes | 181 tests pass (section 4) |

The live confirmation of F-01 used the real launcher in an isolated tree with a corrupt `nikki.db`. It exited with code 1 after 2 s, wrote the traceback to the tree's `data/nikki.log` (`reminders.py:795` → `db.resolve_store_db` → `shared()` → `Database()._initialize` → `executescript(_BOOT)`), showed no window or message, and left the DB bytes untouched (`corrupt_db_startup.log`).

### Findings from this pass

| ID | Severity | Finding | Root cause | Fix scope | Action |
|---|---|---|---|---|---|
| F-01 | **High** | Corrupt or unopenable DB: silent startup exit, no message, no restore, no quarantine | `NikkiState()` opens the shared DB eagerly; the exception escapes `nikki/main.py`; the supervisor does not restart Python exceptions | Reopens P6-R3 (startup recovery): show a message, offer restore from the pre-migration or pre-update snapshot, quarantine the bad file | **Documented; awaiting approval** |
| F-02 | Medium | Due reminder spoken about 91 s late, after a lower-urgency line | A `speech_arbiter` hold delayed delivery; the hold reason is not logged. Likely presence or idle (`speech_arbiter.py:128`) or spacing (`:150`) in an unattended run | Reminder delivery (P6-R3 or earlier reminder tasks) | Root cause unconfirmed; log the hold reason first |
| F-03 | Medium | Agent pre-warm imports `mcp` during the first microphone listen (P6-R4-B root cause) | `bubble._listen_once:881` → `agent/control.py:843 prewarm` → `task_runner.shared` → `BrowserAdapter.__init__` → `mcp_link` → `mcp` | P6-R4 performance | Root cause found; not fixed |
| F-04 | Medium | "My local brain is still initializing" when the AI endpoint is dead | `intelligence.py:331`: `is_starting = local_brain.enabled() and not local_brain.ready()` cannot tell "starting" from "failed" | Small, local | Not fixed |
| F-05 | Low–Medium | Gold reply says the live rate is unavailable, then gives "Smart Buy Score 36/100 (Expensive)" from a placeholder price | Score computed even when the price is a placeholder | Small, local | Not fixed |
| F-06 | Low–Medium | `tts.voice_available()` is True with the voice stack blocked | Optimistic check before the lazy import | Small, local | Not fixed |
| F-07 | Low | `install_check` lists `speech_recognition` as optional, but the app cannot start without it | Wrong module list in P6-R5's `install_check` | One line: move it to `REQUIRED_MODULES` (P6-R5, unapproved) | Not applied |
| F-08 | Low | Between 00:00 and 06:00, break and long-session offers can be queued while muted, in a meeting or in deep focus | `orchestrator.proactive_guards_ok` returns `quiet_hours` first; `triggers.propose_logged:634` exempts `quiet_hours` when `now is None`, which skips the later guards | Small, local | Not fixed; exposed by a clock-dependent test |
| S-1, S-2 | Low | Section 5 | — | — | Documented |

Section 9 of the pasted brief requires approval before reopening an earlier task, and every fix above reopens one (P6-R3, P6-R4, P6-R5) or touches product behaviour. So no product code was changed in P6-R6.

## 8. Performance comparison

All numbers are real measurements on this host, taken under the container load described in section 2. Nothing below is an estimate unless it says so. Each run used an isolated tree copy and a filtered `.env` copy. Every run reported `env_unchanged=True`, `data_unchanged=True` and `app_wrote_isolated_env=False`.

| Metric | P6-R4 (3D, lightweight) | P6-R6 3D lightweight (run 1 / run 2) | P6-R6 2D lightweight | P6-R6 full user profile (3D, silent) |
|---|---|---|---|---|
| Window init (s) | 5.44 | 2.852 / 2.641 | — | — |
| Ready (s) | 5.916 | 3.082 / 2.862 | 2.062 | 4.068 |
| First speech (s) | 12.144 | 8.07 / 6.224 | 4.13 | 13.645 |
| Max startup lag (s) | 3.451 | 1.685 (median) | 1.018 | 2.768 |
| Max lag after ready (s) | **16.591** | **12.599 / 13.076** | **0.016** | **15.306** |
| Idle CPU mean / p95 / max (%) | 53.3 / 100 / 103 | 20.8–20.9 / 29.7 / 34.8 | 3.7 / 9.2 / — | 22.7 / 37.5 / 49.4 |
| RSS idle / peak (MB) | 837 / 907 | 814 / 815 | 596 / 598 | 1,107 / 1,117 |
| USS (MB) | 699 | 692 | 500 | 954 |
| Private (MB) | 1,429 | 1,373 | 1,139 | 1,666 |
| Threads (startup / idle) | 27 / 58 | 33 / 51, 27 / 50 | 32 / 48 | 48 / 93 |
| `mcp` loaded during run | at 54 s | no | no | at 8.77 s |

Medians are over the two 3D runs. Single-run columns are single measurements, not medians.

**The 16.591 s QML spike (P6-04), investigated.**
- During the 13.9 s stall, all 54 main-thread samples are inside `bubble._run_application`, in native Qt with no Python frames.
- The stall ends at the same moment stdout prints "Nikki 3D: Scene 'michelle' compiled & Ready" (20.546 s).
- Root cause: the Michelle 3D scene compiles on the GUI thread. With the default 2D avatar the stall disappears (0.016 s).
- The owner's own profile uses the 3D avatar (`appearance.json`: `avatar_mode "3d"`, model `michelle`), so the owner still sees it.
- **Not fixed.**

**Cost of the 3D avatar, measured as 3D lightweight minus 2D lightweight:** about 13 s of window freeze, about 17 percentage points of idle CPU, and about 217 MB RSS.

**2 GB RAM target (P6-R4-A).** Not met by any profile.
- Lightest measured: 1,139 MB private (2D lightweight). The full profile is 1,666 MB private.
- No measurement was taken on real 2 GB hardware. Any claim that Nikki runs on a 2 GB laptop is unproven.

**GPU.** Still throttled: P3 state at 1,890 MHz, throttle mask 0x24 (software power cap plus software thermal). No GPU benchmark result in this pass is valid as a verdict; it stays unverified and provisional. GPU settings were not changed.

**MCP background init (P6-R4-B).** The root cause is now known (F-03): the agent pre-warm on the first microphone listen. With the full profile it loads at 8.77 s. The lightweight profiles never loaded it within 120 s. Other main-thread imports in the full profile: `fastapi` at 0.886 s and `uvicorn` at 1.999 s (the local API is enabled in the owner's `.env`). A `cv2` hit at 4.0 s comes from `packs._present` calling `find_spec`; it may be a probe artifact rather than a real import.

**AI and voice latency.** Covered in section 6. The cold local-brain load was 8.76 s and the warm restart 5.76 s.

**Resource release.** The thread count settles after startup (for example 33 → 51 and stable). Peak RSS stays within 10 MB of idle RSS in every run. No growth was seen within a run, but a multi-hour soak was not run (P6-09).

**Improvement versus P6-R4, partly attributable to the environment.** Idle CPU, startup and the stall are all lower than P6-R4's numbers. P6-R4 was measured under different host load, so the difference must not be read as a fix; no code change in P6-R5 or P6-R6 targeted these paths.

## 9. Installation and deployment results

**Fresh frozen build.**
- The slim PyInstaller bundle was rebuilt from the current tree in a scratch folder: exit code 0, 4,289 files, 396 MB against a 450 MB budget.
- `audit_slim_bundle` returned no errors.
- Decoys were then planted in the bundle to test the installer's excludes: user data, `.env`, `.env.local`, `_internal\.env` and browser cookies.
- Two test installers (4.1.1 and 4.1.2, 144.5 MB each) were compiled from `packaging/installer_slim.iss`. The only changes were a test app name, a test AppId and fast compression; the script checks that the excludes and `[InstallDelete]` survive these edits.

**Where it ran.** As the standard (non-admin) user, with `LOCALAPPDATA` redirected to a scratch folder, installing into a path with spaces, `#`, `&` and `ü`. The real `%LOCALAPPDATA%\Nikki` and `Programs\Nikki` were never touched.

**Result: 70 of 71 checks PASS** (`install_results.log`).

| Phase | Result | Key checks |
|---|---|---|
| 1. Clean install and first run | 32/32 PASS | Per-user registration only (HKCU, no HKLM); none of the decoys or user files shipped; frozen self-check passes, not elevated; writable root is `%LOCALAPPDATA%\Nikki`; special-character path works; required modules present; GUI running after 75 s and holding the single-instance lock; DB created and schema current; no crash recorded; no `.env` auto-created |
| 2. Upgrade 4.1.1 → 4.1.2 | 10/10 PASS | Registration updated; stale runtime file removed; legacy `.env` and data beside the exe untouched; user `.env`, secrets and profile byte-identical; self-check never prints a secret; **BOM-prefixed `.env` parsed (keys=2, none unparsed); this check failed in the previous P6-R5 run and now passes** |
| 3. Installer killed mid-copy | 7/8 PASS | Broken install reports unhealthy (self-check rc −1); user data intact; rerunning setup repairs it; self-check passes after repair. The one FAIL ("4282 of 4283 files") is the planted `_internal\.env` decoy, which the installer is meant to leave out (phase 1 confirms it is not shipped). This is the same harness artifact the P6-R5 run recorded and corrected |
| 4. In-app update and rollback | 16/16 PASS | Backup verified before the installer runs and excludes secrets; update marker written first; the real installer runs; the next start settles the update as `applied`; an unfinished update is detected as `not_applied` and keeps its rollback point; rollback refused while Nikki runs; CLI rollback restores data from the pre-update backup and keeps the newer data beside it; the previous installer reinstalls (downgrade to 4.1.1); self-check passes afterwards |
| 5. Uninstall | 5/5 PASS | Program files and registration removed; 32 user-data, `.env` and secrets files kept. Leftover (info): two `is-*.tmp` folders in the install dir (P6-R5 known item) |

The test uninstall key `{0F6E5D4C-3B2A-4190-8E7D-6C5B4A3F2E1D}_is1` was confirmed gone afterwards.

**Not verified:**
- A clean VM, or any Windows build other than 26300.
- An Authenticode-signed installer.
- Rollback from the very first installed version, which has no kept installer to reinstall.
- A rollback started from the UI (it is CLI-only).

## 10. Complete regression-test results

Full suite, with `tests/test_every_intent.py` run on its own as required, `QT_QPA_PLATFORM=offscreen`, and temporary directories in the scratch area.

| Run | Tests | Passed | Failed | Errors | Skipped | Time |
|---|---|---|---|---|---|---|
| Full suite (P6-R6) | 8,381 | 8,330 | 25 | 0 | 26 | 565 s |
| Full suite baseline (P5-R12) | 8,276 | — | 23 | 5 | 27 | — |
| `test_every_intent.py` (P6-R6) | 548 | 548 | 0 | 0 | 0 | 16.4 s |
| `test_every_intent.py` baseline (P5-R12) | 548 | 548 | 0 | 0 | 0 | 18.4 s |

By category (keyword classification of test modules):

| Category | Tests | Passed | Failed | Skipped |
|---|---|---|---|---|
| Install and deploy | 212 | 212 | 0 | 0 |
| Security | 996 | 993 | 0 | 3 |
| Reliability | 208 | 208 | 0 | 0 |
| Voice | 1,207 | 1,206 | 1 | 0 |
| Automation | 957 | 947 | 4 | 6 |
| Memory | 973 | 971 | 2 | 0 |
| Performance | 269 | 268 | 1 | 0 |
| End-to-end | 192 | 190 | 2 | 0 |
| Other | 3,367 | 3,335 | 15 | 17 |

**Pre-existing failures (18, also failing in the baseline).**
- `test_conversation_benchmark::test_the_unseen_set_matches_its_frozen_hash`
- `test_dashboard::test_dashboard_model_has_three_tabs_and_the_suggestion_record`
- `test_day7_cross_cutting::test_env_example_documents_all_settings_and_ai_first_default`
- `test_dialogue_classifier_scaffold`: `h2_short_exact_leak…`, `h4_human_approved…`
- `test_dialogue_classifier_shadow::test_v6_fixes_ev04…`
- `test_dialogue_classifier_train`: `train_save_load_determinism…`, `v5_gate_ready…`
- `test_preference_recall::test_short_answer_preference_shapes_the_chat_prompt[json]` and `[sqlite]`
- `test_review_workflow`: `m5_gate_catches…`, `v4_dataset_and_legacy_frozen_files_unchanged`
- `test_routing_eval`: `short_timer_is_spoken_in_seconds`, `timer_sets_a_reminder_and_says_how_long`
- `test_screen_inspector::test_screen_inspection_structured_elements_and_redaction`
- `test_training_pipeline`: `duplicate_run_trigger_guard…`, `latest_dataset_detection…`
- `test_tts_lazy_import::test_a_voice_stack_that_fails_to_import_releases_queued_lines`

**Fixed since the baseline (10).**
- `agent_follow_ups::research_something_instead…`
- `agent_idle_close::browser_the_user_is_using_stays_open`
- `agent_injection` ×2
- `agent_research::report_prompt_numbers…`
- `languages::hub_saves…`
- `llm::chat_stream_timeout…`
- `next_level_upgrades::app_window…`
- `perf_baseline` ×2

**Newly failing against the baseline (6): all deterministic and all caused by the test machine's state.**

| Test | Cause | Category |
|---|---|---|
| `scenarios::test_scenario_passes[file_runner_rename]` | Real UIA walk of the foreground VS Code window takes 3.7–4.2 s per snapshot and exceeds the join timeout | Environment (test isolation gap) |
| `test_agent_control_skydive::test_undo_last_supports_file_browser_desktop_and_blocks_unsafe` | Same | Environment |
| `test_e2e_live_skydive::test_e2e_offline_skydive_file_shell_package_and_egress` | Same | Environment |
| `test_suggestion_flow::test_nothing_is_proposed_when_nothing_is_due_or_stores_are_missing` | Counts the real `~/Downloads` (41 items; new files arrived at 00:56–00:57) via `triggers.py:471` | Environment (test isolation gap) |
| `test_suggestion_flow::test_repeated_dismissals_quiet_a_kind_then_it_may_return` | Same | Environment |
| `test_day6_proactive_focus::test_triggers_propose_logged_respects_deep_focus_and_meeting` | Fails only between 00:00 and 06:00; exposes product bug F-08 | Clock-dependent; real Low bug |

**Flaky (1):** `test_startup_optimization_r13::test_avatar_3d_view_async_init_is_fast_and_does_not_block`. A 1.585 s stall against a 1.0 s limit under container load; passes when run alone.

**Skipped (26).**
- 16 live UI tests (gated by `NIKKI_UI_LIVE_TESTS`)
- 6 live E2E and LLM tests
- 1 symlink test (no developer mode)
- 1 known topic gap
- 1 environment-dependent `PROJECT_STATUS` test
- 1 strict xfail (S-1)

**Static checks.**
- Ruff on the 12 P6-R5 Python files: all checks passed.
- `git diff --check` on the worktree: clean.
- `git diff --cached --check`: 455 findings. All are in files staged by the other tool (`.codex-tmp/`, `artifacts/`, `datasets/`, `docs/nikki-conversation-intelligence/`) plus `docs/nikki-phase-6/P6-R5_INSTALLATION_DEPLOYMENT_COMPATIBILITY.md:3`. None are in P6-R5 or P6-R6 code.

No test was modified to make it pass.

## 11. Changes made

- New: `docs/nikki-phase-6/P6-R6_FINAL_PRODUCTION_VALIDATION.md` (this document).
- New: `artifacts/perf/p6r6/`, a copy of the evidence files and harness scripts listed in section 14.
- **No product code, test, configuration, installer or data file was changed in P6-R6.**

## 12. Known limitations

- Measurements were taken on one high-end development laptop under heavy unrelated container load. There was no clean VM, no low-RAM machine and no second Windows build.
- No live microphone or speaker round trip, live web task or live mouse and keyboard run in this pass. Those paths are covered by the suite and by earlier phases' live evidence.
- The reminder live test ran unattended at 2 AM, which can trigger presence and idle holds.
- Some tests touch the real environment: UIA walks of the foreground window, the real Downloads folder and the wall clock. Results vary with what is on screen, in Downloads and the time of day.
- The Docker sandbox (P6-06) could not be tested; no Nikki sandbox image exists, and pulling one needs approval.
- The frozen bundle was built from the working tree, not from a commit.

## 13. Outstanding production risks

None of these is classified as resolved by this pass.

| ID | Severity | Risk | Status after P6-R6 |
|---|---|---|---|
| F-01 | **High** | Corrupt or unopenable DB bricks startup silently | New; awaiting approval to reopen P6-R3 |
| P6-04 | **High** | 3D avatar compiles on the GUI thread (13–15 s freeze) | Root cause confirmed; open |
| P6-R4-A | **High** | 2 GB RAM target unmet (lightest 1.14 GB private) | Open; no real 2 GB test |
| P6-05 | **High** | Release evidence: no clean-VM install, no Authenticode signing | Open |
| P6-06 | **High** | Docker egress proxy for the sandbox unvalidated | Open; needs image download approval |
| P6-01 | High | Approval model gaps | Largely addressed by P6-R2; legacy paths remain (P6-R2-A) |
| P6-02 | High | Save integrity | Largely addressed by P6-R3; power-loss soak not done (P6-R3-A) |
| P6-03 | High | Suite reconciliation | Done in this pass (section 10) |
| P6-10 | Medium | Release not reproducible from HEAD (all Phase 6 work uncommitted, index shared with another tool) | Open |
| F-02 | Medium | Reminder about 91 s late | New; root cause unconfirmed |
| F-03 / P6-R4-B | Medium | Agent pre-warm imports `mcp` on first listen | Root cause found; open |
| F-04 | Medium | Misleading "still initializing" when the AI is down | New |
| P6-07 | Medium | Heavy core dependencies | Open |
| P6-08 | Medium | Auth, redaction, injection | Verified again in section 5; keep open until third-party review |
| P6-09 | Medium | No soak or low-RAM run | Open |
| P6-R2-A | Medium | Legacy `confirmed=True` paths | Open (S-3) |
| P6-R2-B | Medium | A failed permission save is raised, but its on-screen error in the Hub is unverified | Open; the raise is verified (section 5) |
| P6-R2-C | Medium | Legacy approval rows without a tier | Open |
| P6-R3-A | Medium | Power-loss soak not done | Open |
| P6-R3-B | Medium | Scheduled DB backups not wired in | Open |
| P6-R4-C | Medium | GPU throttled; benchmark unverified | Open |
| F-05, F-06 | Low–Medium | Placeholder-based advice; optimistic `voice_available()` | New |
| F-07 | Low | `install_check` misclassifies `speech_recognition` | New, P6-R5 |
| F-08 | Low | Quiet-hours guard bypass (00:00–06:00) | New |
| S-1, S-2 | Low | MCP bare-name registry; shell classifier mismatch | Open |
| P6-R2-D | Low | Cross-process lockfile relies on a 30 s modified-time age | Open |
| P6-R3-C, P6-R3-D | Low | `load_json()` does not quarantine by default; other best-effort JSON callers are non-strict | Open |
| P6-R4-D | Low | `torch` and `onnxruntime` import on the main thread before the window | Open |
| P6-11 | Low | Documentation drift | Open |
| P6-R5 items | Low–Medium | (1) First installed version keeps no installer, so its first rollback has no reinstall target. (2) Rollback is CLI-only. (3) Pre-migration snapshot fails open. (4) A killed setup leaves a broken install until setup is rerun. (5) An `is-*.tmp` leftover after uninstall. (6) No Authenticode signing. (7) `.env.example` key drift, and lines 68–73 of the owner's `.env` are unparsed. (8) No secrets in backups, by design. (9) 52 orphan venv packages. | Open |
| Test isolation | Low | UIA, Downloads and clock dependence in 6 tests | Open |

## 14. Evidence and benchmark references

Durable copies of the evidence are in `artifacts/perf/p6r6/`. The working originals are in the session scratch folder `C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r6\`, which may be cleared.

| File | Contents |
|---|---|
| `full.xml` | Full-suite JUnit (8,381 tests) |
| `every_intent.xml` | `test_every_intent.py` JUnit (548 tests) |
| `e2e_core.json` | Core E2E checks and per-turn latencies |
| `fail.json` | Failure and recovery scenarios |
| `corrupt_db_startup.log` | Live launcher log for F-01 |
| `api_probe.json` | Local API boundary checks |
| `guard_probe.json`, `guard_probe2.json` | Shell, file, network and secret-file guards |
| `live_light.json` | 3D lightweight, 2 runs |
| `live_light_2d.json` | 2D lightweight |
| `live_light_stacks2.json` | Main-thread stack samples during the 3D stall |
| `live_user_silent.json` | Full user profile with seeded reminders |
| `install_results.log` | Isolated install, upgrade, interrupt, rollback and uninstall results |
| `harness/` | The P6-R6 harness scripts used to produce the above |

Baselines: `artifacts/perf/p5r12-full-suite.xml`, `artifacts/perf/p5r12-every-intent.xml`, and the P6-R4 and P6-R5 documents.

## 15. Final production-readiness assessment

**C. NOT PRODUCTION READY.**

Acceptance criteria from the P6-R6 brief:

| Criterion | Met? |
|---|---|
| Critical workflows pass | Yes on this machine (sections 6, 10) |
| No unresolved critical security or data-loss issue | Security: yes. Data loss: none found, but F-01 leaves the app unusable on a corrupt DB |
| Permission enforcement works | Yes (section 5) |
| Persistence reliable | Yes, except startup on a corrupt or unavailable DB (F-01) |
| Voice and automation failures handled safely | Mostly; F-04, F-06 |
| Install and update recoverable | Yes in isolation (70/71, the 1 FAIL a harness artifact); no clean VM |
| Critical regressions pass | Yes; the 6 new failures are environment-caused |
| Performance limits documented | Yes; the 2 GB and 3D targets are not met |
| Deployment and recovery documentation exists | Yes, but the P6-R5 document predates its last fixes and is not approved |

**To reach B (conditionally ready):**
1. Approve and fix F-01 (startup database recovery with a visible message and restore).
2. Approve P6-R5, including the F-07 one-line fix and a rewrite of its document.
3. Commit all Phase 6 work from a private index, so a release can be rebuilt from a tagged commit (P6-10).
4. Run one clean-VM install, upgrade and rollback of that tagged build.
5. Accept in writing the remaining Highs that will not be fixed for this release: P6-04 (3D stall; ship with 2D as the default), P6-R4-A (state the real memory requirement, at least 4 GB, instead of 2 GB) and P6-06 (ship with the Docker sandbox disabled).

**To reach A (production ready):**
6. Fix P6-04 or remove 3D from the default experience.
7. Meet or formally drop the 2 GB target with a measurement on real hardware.
8. Add code signing.
9. Run a multi-hour soak and a power-loss test.
10. Resolve F-02, F-03 and F-04.

### Production checklist

| Item | State |
|---|---|
| Full suite green except documented pre-existing and environment failures | Done |
| Every-intent suite green | Done |
| Protected files unchanged after all testing | Done (see final report) |
| Security boundary verified (API, approvals, shell, file, network, secrets) | Done |
| Install, upgrade, interrupt, rollback, uninstall verified in isolation | Done (section 9) |
| Startup survives a corrupt database | **Not done (F-01)** |
| Release built from a commit and tag | **Not done (P6-10)** |
| Clean-VM install test | **Not done** |
| Code signing | **Not done** |
| 3D stall fixed or 3D off by default | **Not done (P6-04)** |
| Memory requirement measured on target hardware | **Not done (P6-R4-A)** |
| Soak and power-loss test | **Not done** |
| Docker sandbox egress verified or disabled for release | **Not done (P6-06)** |
| Owner approval of P6-R5 and P6-R6 | **Pending** |
