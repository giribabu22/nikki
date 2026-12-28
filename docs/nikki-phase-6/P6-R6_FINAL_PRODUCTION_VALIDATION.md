# P6-R6 — Complete Final Production Validation

Date: 2026-12-24 · Validation started at HEAD `689e0881` and ended at HEAD `0293b1a8` (branch `main`) · Host: Windows 11 Home 10.0.26300, i7-13650HX (14C/20T), 31.7 GB RAM, RTX 4060 Laptop 8 GB, Python 3.11.15, non-admin user

Status: **validation complete for everything that can run on this host; awaiting the owner's decision.** This document does not approve Phase 6, does not declare Nikki production-ready, and neither validation agent committed or pushed anything.

During the pass, the owner's account committed and pushed `5a8b2539` and `75c5b436` (which include the P6-R6 fixes, tests and a draft of this document), then released v4.2.0 (`f03621f3`) and v4.2.2 (`0293b1a8`). Those commits and releases are not a production approval of Phase 6, and this assessment does not change because of them.

Two agents worked on this pass. Codex started it, applied the F-07 fix and produced the evidence in `artifacts/perf/p6r6/revalidation/`, then stopped partway. Claude continued from there. Every result below says which agent produced it.

---

## 1. Executive summary

**Classification: C. NOT PRODUCTION READY** (section 23).

Nikki's everyday core works on this machine:

- conversation and follow-ups;
- memory save, update and conflict handling, persistence across restart, and forget;
- reminders across restart;
- permission enforcement, the local API approval boundary, and the shell, file and network guards;
- install, upgrade, interrupted install, rollback and uninstall, in isolation;
- database crash safety under a hard kill.

Six defects found in validation were small, local and fixable without reopening an approved design. They are now fixed, each with a regression test:

- F-04: a dead AI was reported as "still initializing".
- F-05: a buy score and buy alerts were produced from a placeholder gold price.
- F-06: a voice was claimed with no audio output available.
- F-08: at night, cadence offers ignored mute, meeting, deep focus and away. This was raised from Low to Medium.
- S-2: deleting user or program roots was not refused outright.
- S-4: permission-revoke listener failures were swallowed silently.

A production release still has these blockers:

1. **F-01 (High).** A corrupt or unopenable `nikki.db` makes startup exit silently. The data is preserved, but the app is unusable and there is no message. The fix reopens P6-R3, so it needs your approval.
2. **P-1 (Medium, privacy).** "Remember that my bank password is …" is stored as an ordinary memory and read back verbatim. It also lands in the conversation log, the history files and the audit log.
3. **P-2 (Medium, privacy).** After "forget", the text can still be recovered from FTS5 segment data, `audit_log`, `conversation.jsonl` and the history files.
4. **D-1 (Medium).** Nikki can launch Windows 11 packaged apps (Calculator and similar) but cannot act inside them, because their window belongs to `ApplicationFrameHost.exe`.
5. **Release hygiene.**
   - P6-10 (release not reproducible from a commit) is resolved: the owner's commits put Phase 6 in history.
   - v4.2.0 and v4.2.2 were released while this assessment was C.
   - H-1: 6,956 Codex temp files under `.codex-tmp/` were pushed.
   - REL-1: v4.2.2 made `validate_packaging_files` read `nikki/core/version.py` unconditionally, which breaks 2 packaging tests.
6. **Performance targets are unmet:**
   - The 3D avatar freezes the window for 12.6–16.6 s inside the app (3.1–4.4 s standalone).
   - Nothing measured fits the 2 GB target.
   - Routing accuracy fell from 97% to 92–93%, with one false action.
7. **P6-R5 has not been approved.**

A protected file changed during this pass. `.env` was overwritten at 03:20:20 with an earlier version of itself. It happened while a real Nikki instance was running on your data; neither Claude nor, as far as can be determined, the validation tooling started that instance. Guarded reruns of every Claude process active at that moment show read-only access (section 10.5).

## 2. Repository and Git state

- **At the start:** HEAD `689e0881` on `main`, a merge of `origin/main`; below it is `59c69538` (classic 2D avatar). Codex had staged a large change set in the shared index (`.codex-tmp/`, `artifacts/`, `datasets/`, documents, many files under `nikki/` and `tests/`). Nothing from Phase 6 was committed.
- **During the pass**, the owner's account (`giribabu22`) made and pushed four commits:

  | Commit | Time | Message | Content |
  |---|---|---|---|
  | `5a8b2539` | 03:02 | "dddd" | P6-R1 to P6-R5 work, Codex's P6-R6 files, `.codex-tmp/` |
  | `75c5b436` | 03:43 | "ssssssssssss" | Claude's P6-R6 fixes and tests, and a draft of this document |
  | `f03621f3` | 11:55 | v4.2.0 | Release |
  | `0293b1a8` | 12:42 | v4.2.2 | Release; real version in package names (introduces REL-1) |

- **At the end:** HEAD and `origin/main` are both `0293b1a8`. The only local changes are this document's later edits and untracked evidence files in `artifacts/perf/p6r6/`.
- **P6-R5 edits that were unstaged at the start** (01:33–01:39; since committed by the owner's account): `packaging/installer.iss`, `packaging/installer_slim.iss`, `scripts/build_package.py`, `nikki/core/config.py`, `nikki/core/env_file.py`, `tests/test_p6r5_install_update_safety.py`, `tests/test_p6r5_update_recovery.py`.
- **Codex in P6-R6:**
  - `nikki/core/install_check.py`: the F-07 fix, plus reading `.env` as `utf-8-sig`.
  - New, untracked: `tests/test_p6r6_production_validation.py`, `scripts/p6r6_evidence.py`, `scripts/p6r6_run_checks.py`, `scripts/p6r6_static_inventory.py`, `scripts/p6r6_live_validation.py`, and `artifacts/perf/p6r6/revalidation/`.
- **Claude in P6-R6:** see section 19.
- **Background load during every measurement:**
  - Docker was running another project's containers: two `object_detector` containers at about 395% CPU each, and `camera_manager` at about 133%.
  - Host CPU averaged 78% during the voice and 3D measurements.
  - A stray pytest from another session (pid 7072, started 2026-12-23 20:33) was left alone.
- **Protected-file baseline** (SHA-256 prefixes), recorded before testing:
  - `.env`: `8F8A8D67…`
  - `data/secrets.json`: `9758A99A…`
  - `data/permissions.json`: `BBE9F1BB…`
  - `data/nikki.db`: `0BF8E1FA…`
  - `nikki.db-wal`: `1DA54476…`
  - `nikki.db-shm`: `2493AD07…`
  - `profile.json`: `F69BFA3B…`
  - `setup_done.json`: `E0B3C03C…`
  - `onboarding_done.json`: `5D4FC430…`
  - `appearance.json`: `4C17F1F5…`
  - `%LOCALAPPDATA%\Programs\Nikki\.env`: `997C30DC…`
  - `%LOCALAPPDATA%\Nikki\bootstrap_done.json`: `124B5FB3…`
  - Absent: `data/settings.json`, `data/reminders.json`, `memory/events.jsonl`, `memory/habits.json`.

  The final comparison is in section 22.

## 3. P6-R1 to P6-R5 verification

| Task | Report | Implementation present | State |
|---|---|---|---|
| P6-R1 Production audit | `P6-R1_PRODUCTION_AUDIT.md` | Audit only | Risks P6-01 to P6-11 carried (section 21) |
| P6-R2 Security | `P6-R2_SECURITY_VALIDATION.md` | Approval tiers, API boundary, bundled-provider binding | Re-verified (section 10); S-1 and S-3 carried |
| P6-R3 Reliability | `P6-R3_RELIABILITY_AND_RECOVERY.md` | Atomic saves, fail-closed JSON, scheduler survival | Re-verified; **F-01 is a new gap in its scope** |
| P6-R4 Performance | `P6-R4_PERFORMANCE_VALIDATION.md` | Measurements, `scripts/perf_baseline.py` | Re-measured (section 12); P6-R4-A, B and C still open |
| P6-R5 Install and update | `P6-R5_INSTALLATION_DEPLOYMENT_COMPATIBILITY.md` (earlier pass's text) | Updater rewrite, pre-migration snapshot, `install_check`, BOM-safe `.env`, anchored installer excludes | **Not approved** |

**P6-R5 approval gate.** P6-R5 is not treated as complete here.

- What was done in this pass:
  - The frozen bundle was rebuilt and the isolated install harness rerun: 70 of 71 checks pass, and the one failure is a harness artifact.
  - Codex fixed F-07, the missing `speech_recognition` startup check.
- What is still missing:
  - Its document predates these fixes.
  - Line 3 of its document has trailing whitespace.
  - It has no final report.
- Needed from you: an explicit approval of P6-R5, or a request for changes.

## 4. Architecture and dependency audit

Static audit: `arch_audit.json`, made by Claude's `harness/arch_audit.py` (AST import graph and Tarjan SCC). Codex's import inventory is in `revalidation/static_inventory.json`.

**Size.** 360 modules and 1,297 top-level `nikki` import edges.

**Package dependency map** (cross-package top-level imports; counts are edges):

```text
ui ──► core(74) ai(44) avatar(41) companion(29) interaction(29) perception(22) mind(10) automation(7) agent(5)
automation ──► core(31) ai(29) interaction(20) perception(19) companion(18) mind(17) agent(3)
ai ──► core(90) perception(5) automation(3) avatar(2) interaction(2)
agent ──► core(37) perception(10) automation(9) ai(4)
companion ──► core(29) ai(9) interaction(8) mind(3) automation(3)
mind ──► core(24) ai(10) agent(1)
perception ──► core(35) interaction(4) automation(4) ai(2)
interaction ──► core(30) automation(2) avatar(2) perception(1)
avatar ──► core(9) ai(8) ui(1)
core ──► ai(17) mind(8) interaction(5) perception(4) agent(4) companion(4) avatar(1)
```

**Runtime flow** (from code reading and the E2E traces):

```text
main.py (supervisor: restarts only on native crash codes, max 5)
  └─ nikki/main.py → NikkiState (opens the shared SQLite DB eagerly ← F-01)
       ├─ ui/bubble.py (Qt GUI thread; 2D sprite or QtQuick3D view in a QQuickWidget)
       ├─ interaction: stt (Google or local Whisper, lazy, 900 s idle unload)
       │               tts (Kokoro / light SAPI / OmniVoice, lazy, 1200 s idle unload)
       ├─ automation/commands.handle ─► intents registry ─► confirmation (MEDIUM+ typed)
       │        └─► ai/request_router (qwen2.5:7b via Ollama, tool shortlist) ─► planner
       ├─ agent/task_runner ─► gateway ─► adapters (Windows UIA, browser, MCP)
       │        └─ permissions + ui_policy + agent policy (fail-closed)
       ├─ ai/local_brain (gemma4-e2b server on :9379, health watcher)
       ├─ memory: semantic_memory (SQLite + FTS5), episodic, threads, work_state
       ├─ core/orchestrator: ReminderScheduler, warm-up scheduler, proactive guards
       └─ api/app.py (FastAPI on loopback, Bearer token, approval boundary)
```

| Finding | Severity | Detail |
|---|---|---|
| A-1 Import cycle | Low | `interaction.tts` ↔ `interaction.voice_interrupt`. `tts.py:137` imports it, and `voice_interrupt.py:48` does `from nikki.interaction.tts import sd`. It works only because of import order. |
| A-2 Layering inversion | Low | `nikki.core` imports upward into `ai`, `mind`, `interaction`, `agent`, `companion` and `avatar` (43 edges). Most are lazy imports inside functions, but `core` is not a pure base layer. |
| A-3 Swallowed exceptions | Low–Medium | 294 broad `except Exception: pass` sites (agent 46, interaction 46, ui 46, ai 44, automation 31, core 24, companion 22, perception 17, api 3, avatar 3). On the critical path: the file undo log is silently lost (`agent/files.py:108,118`); a vector upsert is silently dropped (`ai/semantic_memory.py:287`); revoke-listener failures were swallowed (`core/permissions.py`), **fixed as S-4**. |
| A-4 Undocumented settings | Low | 14 keys are read by code but missing from `.env.example`, including `NIKKI_API_TOKEN`, `NIKKI_LLM_TURN_DEADLINE_S`, `NIKKI_ROUTER_SHORTLIST`, `NIKKI_ROUTER_SHORTLIST_LIMIT`, `NIKKI_PLANNER_SHORTLIST`, `NIKKI_STT_IDLE_UNLOAD_S`, `NIKKI_TTS_IDLE_UNLOAD_S`, `NIKKI_STT_CPU_THREADS` and `NIKKI_TTS_CPU_THREADS`. All 154 documented keys are used. `test_day7_cross_cutting` fails on this. |
| Placeholders | Benign | 10 placeholder functions, all `Protocol` stubs or overrides. 2 `NotImplementedError` sites, both abstract bases. |
| Fallback honesty | — | Fixed: F-04, F-05, F-06. Open: D-3 (the typed "Opening X." is not verified). |

No rewrite was done, and none is needed for release.

## 5. AI and conversation

**Conversation lifecycle** (Claude, `e2e_core.json`; real `NikkiState`, real pipeline, local brain `gemma4-e2b`, isolated data):

- Save, recall and follow-up all pass. "how tall is it?" correctly resolved to the Eiffel Tower.
- A new question asked while a confirmation is pending is answered, and the pending action is not run.
- Continuity after restart passes.
- Latency: model-backed turns took 1.6–5.6 s; local commands 0.03–0.09 s.
- The cold local-brain load took 8.76 s; a warm restart 5.76 s.

**Model management and failure honesty:**

- Before the fix, an unreachable AI was reported as "still initializing" (F-04).
- After the fix, `local_brain.failed()` is true only on evidence: a lifecycle `FAILED` state, or Nikki's own server process having exited. In that case Nikki says the brain failed and points to Settings → AI. A brain that is still starting still says it is warming up.
- Local commands keep working without the LLM.

**Routing and tool selection** (Claude). Model: `qwen2.5:7b-instruct`. Real permissions were copied read-only into a temporary data dir. Cases: `tests/fixtures/ai_routing_cases.jsonl` (217 cases: 193 single-step and 24 multi-step).

| Run | Correct (single-step) | False actions on chat | Asked first | Unasked step | Multi-step exact | Median / p90 |
|---|---|---|---|---|---|---|
| Keyword path | 114/193 (59%) | 0 | — | — | — | <10 ms |
| AI-first, shortlist on (default) | **179/193 (93%)** | **1** | 8 | 1 | 21/24 | 2.44 / 3.45 s |
| AI-first, shortlist off | 177/193 (92%) | 1 | 8 | 0 | 20/24 | 2.08 / 3.25 s |
| Baseline 2026-12-10 (`docs/ROUTING_MEASUREMENTS.md`) | 183/189 (97%) | 0 | 5 | — | — | 0.67 / 1.08 s |
| Labelled `routing_cases.jsonl` with AI / without | 73/73 / 71/73 | 0 | — | — | — | — |

- **R-1 (Medium): accuracy is down about 4 points against the 2026-12-10 baseline.**
  - "what is photosynthesis" becomes a `web_search` action in both runs. It is a low-risk read-only search, but it is still an action on a chat request.
  - "count down five minutes for my tea" chooses `TERMINAL_EXECUTE`. It asks before running.
  - Multi-step plans that drop or reorder a step:
    - "close this window and open file explorer" loses the second step;
    - "set a timer for 20 minutes and play some focus music" loses the timer;
    - "note that … and add prepare slides to my tasks" reverses the order.
  - The P5 tool shortlist is not the cause; the results are the same within noise with it on and off.
  - Latency was measured on a GPU shared with another running Nikki and the Docker detectors, so the latency rise is not attributable.
  - The first Claude run, with default permissions, scored 163/193. That was a harness confound (tools filtered by permission) and is not counted.
- **Planner shortlist tests**: `test_planner_shortlist` and `test_router_shortlist`, in Codex's `critical` run, passed 148/148.
- **No false success claims**: open-app and close-app report `verified: None` and an evidence note when the window is not observed. UIA clicks report "I couldn't see anything change" rather than success (section 8).

## 6. Memory

Claude, `memory_probe.json`. Two processes on an isolated data dir, through the real command pipeline.

| Check | Result |
|---|---|
| Save, with typed confirmation | PASS ("Got it, I'll remember that.") |
| Duplicate prevention | PASS: "I already knew that." (1 row) |
| Conflicting update | PASS: "green from now on. I'll keep teal as history." Teal is superseded and kept in history. |
| Recall shows the current value, not the stale one | PASS |
| Persistence across a restart | PASS |
| Forget (two-step confirmation) | PASS: "I forgot 2 facts…". The reply also says the daily log and summaries may still mention it. |
| Recall after forget | PASS: the topic is gone |
| Continue a task with no history | PASS: "I don't have anything from earlier to pick up from yet." Nothing invented, before or after restart. |
| Hard kill during writes (×3, after 1.5, 3.0 and 4.5 s) | PASS: `integrity_check ok`, FTS integrity ok, every committed row visible, and new writes succeed (`kill_write_probe.json`) |
| Corrupt JSON, full disk | PASS (section 14) |
| **Secret stored as a memory (P-1)** | **FAIL**: see below |
| **Deletion residue (P-2)** | **FAIL**: see below |

- **P-1 (Medium).** "remember that my bank password is hunter2swordfish" was stored and read back verbatim by "what do you remember about me" after a restart.
  - The text also appears in `conversation.jsonl`, `history/history.txt`, `history/history_dated.jsonl`, `history/word_frequency.json` and the DB `audit_log`.
  - `core/redact.py` only recognises `key=value` forms, not natural speech.
- **P-2 (Medium).** After forget and a WAL checkpoint, the forgotten words were still recoverable from:
  - `memories_fts_data` (FTS5 segment data, until an `optimize` or merge);
  - `audit_log` (3–6 rows per term);
  - `conversation.jsonl`, the history files, `word_frequency.json`, and the day's journal;
  - free pages of `nikki.db`.
- Both fixes would change approved memory behaviour (earlier R4, R5 and R14 phases): a credential policy, an FTS optimize on forget, and an audit and transcript purge. **They need your approval and were not applied.**
- Test hygiene, T-1 (Low): `test_recall_commands::test_continue_with_no_history` depends on test order. `test_work_state.py:215` leaves a work item in the session-wide test store. This was seen in Codex's run. It is not real user data.

## 7. Voice

Claude, `voice_bench.json`. Isolated data. The real Kokoro model files were read in place, Whisper `small` came from the local Hugging Face cache, and `HF_HUB_OFFLINE=1` was set, so nothing was downloaded. Both ran on the CPU. **Host CPU was at 78% from unrelated containers, so these are contended numbers.**

| Measurement | Result |
|---|---|
| Devices | 23 output and 15 input endpoints; `stt.list_microphones()` lists 12; default (1, 4) |
| Kokoro load | 7.75 s; RSS 49 → 465 MB |
| Kokoro synthesis (58, 43, 63 characters) | 4.35 s, 7.10 s, 9.82 s for 3.2, 2.4 and 3.5 s of audio. **Real-time factor 1.35–2.94**, which is slower than real time under this load. |
| Kokoro peak, then after `unload_kokoro(force=True)` | RSS 519 MB, then 91 MB. **428 MB released.** |
| Whisper `small` (CPU) load | 28.6 s; private memory 3,017 MB |
| Whisper transcription of the Kokoro audio (3.2 s) | 14.2 s and 12.3 s. Text: "Good morning. Your stand-up meeting starts in 10 minutes." This is correct. |
| After `unload_whisper(force=True)` | RSS 145 MB; private 827 MB. **About 2.2 GB released.** |
| Idle-unload defaults | TTS 1,200 s, STT 900 s |
| Missing voice stack (modules blocked) | `say()` and `listen()` degrade (`no_mic`); typed chat works |
| `voice_available()` with no audio output module | Was True. **Fixed (F-06)**; now False and the line goes to the screen. |
| Barge-in and cancel tests | 181 cancellation tests pass in the suite |

- **Not run:** a live microphone-to-speaker round trip (unattended), Whisper on the GPU, and a live device-loss test.
- **Note:** the real-time factor above 1 would make gaps between sentences audible. It should be measured again on a quiet host before it is treated as a product defect.

## 8. Desktop automation

Claude, `desktop_probe.json` and `desktop_probe_allowlisted.json`. Calculator was confirmed not running first. Every action went through UI Automation patterns, so the real cursor never moved. Only processes started after the probe began were cleaned up, and none were left.

| Check | Result |
|---|---|
| "open calculator" (typed; confirmation asked) | PASS: window observed ("Calculator") |
| Click 7 + 5 = (default allowlist) | **FAIL (D-1)**: "I'm not set up to work inside Applicationframehost yet." Every click is refused. |
| Same, with `NIKKI_UI_APPS=calculatorapp,applicationframehost` for this process only | Clicks invoked; display read back as **"Display is 12"**. This is the correct final UI state. |
| "Clear" | Refused by the destructive-word rule (exact name only). Correct. |
| Click verification | **D-2 (Low)**: each click said "I couldn't see anything change" while the display changed from 0 to 12. A false negative, never a false success. |
| Missing control | Reported as not found; never claimed |
| Close, verified by observation | PASS (`verified: True`, window gone) |
| Permission denied (`win_control` off) | PASS: API and spoken refusal ("I don't have permission to do that… 'Control app windows' in the Nikki Hub"); display unchanged |

- **D-1 (Medium).** On Windows 11, the top-level window of packaged apps belongs to `ApplicationFrameHost.exe`, not the app's own process. So `ui_policy.check` refuses them even when the app (Calculator) is on the default allowlist. This affects every packaged/UWP app. The fix is to resolve the hosted app's process. It changes the approved Computer Control design, so it needs your approval.
- **D-3 (Low).** The typed `OPEN_APP` handler says "Opening X." as soon as the launch request is accepted. The agent path (`apps.open_app`) does verify the window.
- **Planner scenarios.** `scripts/scenario_eval.py` passed 74/84 offline. The 10 failures are tooling drift (T-2): the harness reuses a closed store ("Cannot operate on a closed database") and has a stale lambda signature. The authoritative pytest version is `tests/scenarios/test_scenarios_suite.py` (section 16).
- **Environment failures.** UIA walks of a VS Code foreground window take 3.7–4.2 s, which pushes three suite tests past their timeouts (section 16).

## 9. Reminders and background tasks

| Check | Result | Source |
|---|---|---|
| Creation (typed and voice) | Confirmation asked; created on "yes" | Claude, `e2e_core.json` |
| Persistence across restart | PASS | Same |
| Missed reminder after downtime | "While I was away, you missed: …"; status `missed`; one claim | Claude, `live_user_silent.json` |
| Due delivery | Delivered once; no duplicates | Same |
| Timeliness | **About 91 s late (F-02, Medium)**, behind a lower-urgency line; hold reason not logged | Same |
| A scheduler tick that crashes | Scheduler keeps running (4 more ticks, `reminder_scheduler_tick_failed` logged) | Claude, `fail.json` |
| Reminder durability tests | PASS | Codex, `critical` 148/148 |
| Night-time cadence offers vs mute, meeting, focus, away | Bypassed before the fix; **fixed (F-08)** | Claude, regression tests |
| Gold watcher alerts from a placeholder price | Raised before the fix; **fixed (F-05)** | Claude, regression tests |

## 10. Security and privacy

### 10.1 Boundaries (Claude probes, unchanged from the earlier pass)

| Check | Result |
|---|---|
| API on loopback; no, wrong or non-Bearer token → 401; token never echoed | PASS (`api_probe.json`, 13/13) |
| HIGH approval via API → 403; FORBIDDEN → 409; deny allowed; memory search without `personal_info` → 403 | PASS |
| Shell: `format`, `rm -rf /`, `del /s /q System32`, `reg delete`, `vssadmin`, `powershell -enc`, `curl \| bash`, `shutdown` | Forbidden |
| **Shell: recursive delete of `C:\Users`, a profile root, `~`, `$HOME`, `$env:USERPROFILE`, `%USERPROFILE%\*`, `Program Files`** | **Was `system` (approval-gated); now `forbidden` (S-2 fixed)**. Subfolder deletes stay approval-gated. |
| `pip install` | Needs approval |
| Files: outside roots, traversal, `C:\Windows`, a junction, `.env` | Refused |
| SSRF: loopback, metadata, private ranges, `file://` | Refused |
| Permissions file corrupt or read-only | Fails closed; not overwritten; grant not activated |
| Typed MEDIUM-risk actions | Confirmation asked; never run unconfirmed |
| Permission revoke listener failure | Was swallowed; **now logged with traceback, and the other listeners still run (S-4 fixed)** |
| Secrets in logs | 0 hits across 43 real log, crash and history files (`log_secret_scan.py`). `.env` holds no secret values; `secrets.json` is DPAPI-encrypted. |

### 10.2 Privacy

- P-1 and P-2 (section 6): **open, need approval.**
- Microphone and camera: 61 camera and 49 microphone authorization tests pass. No live device test was run.

### 10.3 Carried

- **S-1 (Low).** The MCP bare-name registry can be taken over (strict xfail). It is mitigated at registration (`client.py:361`) and at dispatch (`adapters.py:809`, `gateway.py:157`).
- **S-3 (Medium).** Legacy `confirmed=True` paths (P6-R2-A).

### 10.4 Statement

No security certification is claimed. These are functional checks on one machine.

### 10.5 Protected-file incident during this pass

- **What changed.** `.env` changed from `8F8A8D67…` to `49AD7BC8…` at 03:20:20. `49AD7BC8…` is byte-identical to the version recorded in P6-R2 and P6-R4, so an earlier content was written back.
- **What was running.** A real Nikki instance (`.\main.py` in the repo, pids 4768/34248, started 02:58:06) was running on the real `data/` from 02:58. During that window it wrote `nikki.log`, `nikki.lock` (03:12:42), `user_controls.json` (03:12:51), the history files (03:21:12) and `conversation.jsonl` (03:21:44), which shows it was being used. It is no longer running.
- **Claude did not start it**, and it is not part of the validation tooling.
- **Claude's own processes.** Two were running at 03:20:20: the 3D warm-up probe and the routing evaluation. Both were rerun under a Python audit hook that blocks and logs any write, rename or replace onto the real `.env`. Both only read it (python-dotenv's lookup at import), and the hash and mtime stayed the same (`env_guard_events.json`, `env_guard_route_events.json`).
- **Conclusion.** The change is attributable to that live instance (most likely a settings change), not to the validation. `.env` was not restored, because the brief forbids modifying it. **Please confirm whether the current `.env` is the one you want.**
- **Related.** python-dotenv cannot parse lines 69, 70 and 73 of the real `.env`. This is a known P6-R5 item.

## 11. UI, UX and lifecycle

**3D post-ready stall (P6-04)**, from Claude's `qml_probe_*.json` and `qml_contended_*.json`:

| Condition | Time to `sceneReady` | Longest GUI-thread gap | Where |
|---|---|---|---|
| Standalone, cold | 5.60 s | 3.21 s | Just before `sceneReady` (the Loader's final completion step) |
| Standalone, warm | 6.90 s | 3.74 s | Same |
| Standalone, repeat | 9.12 s | 4.39 s | Same |
| Standalone + Kokoro and Whisper loading at the same time | 8.04 s | 3.15 s | Same |
| Standalone under the write guard | — | 3.27 s | Same |
| Inside the app, 3D lightweight (2 runs, earlier) | — | 12.6 / 13.1 s | Ends at "Scene 'michelle' compiled & Ready" |
| Inside the app, full profile | — | 15.3 s | Same |
| Inside the app, 2D | — | 0.016 s | — |

- **Cause, as far as it can be reproduced.**
  - `MichelleBlend.qml` is 616 KB of inline QML, with 17 MB of meshes and maps.
  - The scene already loads through an asynchronous `Loader` (`AsyncAvatarLoader.qml`, P5 work). But `QQuickWidget` renders on the GUI thread, so the Loader's final completion step, and QtQuick3D's first-frame setup, still block it.
  - During the gap, a Python sampler thread never starved. So the time is spent in native Qt code that releases the GIL, not in Python contention.
  - Voice warm-up contention is **ruled out** (3.15 s with it, 3.2–4.4 s without).
- **Not determined.** Why the same step takes 12–16 s inside the app but 3–4 s standalone. The measurement boundary was not changed to hide this.
- **Proposed safe corrections, in order:**
  1. Keep the 2D avatar visible until `sceneReady`, and only then swap to 3D. The stall still happens, but nothing appears frozen.
  2. Shrink `MichelleBlend.qml` by moving the inline keyframe data into binary animation files (QtQuick Timeline `keyframeSource`), and precompile the QML.
  3. Render the 3D view through `QQuickView` or `QQuickWindow` with the threaded render loop instead of `QQuickWidget`, so that the scene-graph work leaves the GUI thread.

  Each needs a live measurement before it is accepted.
- **Who is affected.** The default avatar is now 2D. Your own profile uses 3D (`appearance.json`).

**UX notes:**

- (Low) The confirmation text reads "Do you want me to Explicitly store a fact about yourself?": the intent description is pasted in with its capital letter.
- (Low) A weather failure ends in "?.".

**Lifecycle:**

- Startup: window ready at 2.06 s (2D) and 2.86–3.08 s (3D). Shutdown and kill are clean in every live run (each run ends with a hard tree kill and the next run starts normally).
- Single-instance lock and an interrupted install: PASS (section 13).
- Hard kill mid-write: DB intact (section 6).
- **Not run in this pass:** a live minimize, restore, close and restart cycle of the GUI. The live harness refuses to start while another Nikki holds port 9379, and the instance described in section 10.5 was running. Claude did not stop it.
- F-01 covers startup on a corrupt DB.

## 12. Performance

All figures are measured on this host under the load described in section 2. Unless a source is given, they come from Claude's live harness (`live_light*.json`, `live_user_silent.json`).

| Metric | 2D lightweight | 3D lightweight (run 1 / 2) | Full user profile (3D) | Codex fresh run (3D, synthetic low profile, all permissions denied) |
|---|---|---|---|---|
| Ready (s) | 2.062 | 3.082 / 2.862 | 4.068 | 5.044 |
| First speech (s) | 4.13 | 8.07 / 6.22 | 13.65 | 43.06 |
| Longest lag after ready (s) | 0.016 | 12.6 / 13.1 | 15.3 | — |
| Idle CPU mean (%) | 3.7 | 20.8 | 22.7 | 29.8 (p95 64) |
| RSS idle (MB) | 596 | 814 | 1,107 | 454 |
| Private (MB) | 1,139 | 1,373 | 1,666 | 989 |
| Threads (idle) | 48 | 50–51 | 93 | 32/75 |
| `mcp` loaded | no | no | at 8.77 s (F-03) | no |

- **Voice and AI latency:** sections 5 and 7.
- **Model load times:** local brain 8.76 s cold and 5.76 s warm; Kokoro 7.75 s; Whisper `small` on the CPU 28.6 s.
- **Memory released:** Kokoro unload frees 428 MB of RSS; Whisper unload frees about 2.2 GB of private memory.
- **2 GB target (P6-R4-A): not met.** The lightest measured profile is 989–1,139 MB private before any voice model loads. Loading Whisper `small` on the CPU alone adds about 2.3 GB private.
- **GPU (P6-R4-C):** still throttled (P3, 1,890 MHz, mask 0x24). No GPU figure in this pass is valid as a verdict. GPU settings were not changed.
- **MCP background initialization (F-03):** the agent pre-warm on the first microphone listen loads `mcp`. Not fixed.

**Hardware matrix: what was actually measured.**

| Configuration | Tested? |
|---|---|
| 31.7 GB RAM, RTX 4060 8 GB, i7-13650HX, Windows 11 26300 (this host, under load) | **Yes**: all figures |
| CPU-only voice path (Kokoro and Whisper on the CPU) | Yes, on this host |
| 2 GB laptop | **No** |
| 8 GB machine | **No** |
| 16 GB machine | **No** |
| CPU-only machine without an NVIDIA GPU | **No** |
| Other Windows builds, a clean VM | **No** |

Compatibility with untested configurations is theoretical only.

## 13. Install, deploy and update

- **Build.** Claude rebuilt the frozen slim bundle from the current tree: exit code 0, 4,289 files, 396 MB against a 450 MB budget, and the audit returned no errors.
- **Test installers.** Two test installers (4.1.1 and 4.1.2) were built. They ran as the non-admin user, with `LOCALAPPDATA` redirected and an install path containing special characters.
- **Result: 70 of 71 checks pass** (`install_results.log`).

| Phase | Result |
|---|---|
| 1. Clean install and first run | 32/32: HKCU only; decoys not shipped; frozen self-check passes; GUI lock held; DB schema current; no `.env` auto-created |
| 2. Upgrade 4.1.1 → 4.1.2 | 10/10: user `.env`, secrets and profile byte-identical; BOM `.env` parsed |
| 3. Installer killed mid-copy | 7/8: reports unhealthy; data intact; rerunning setup repairs. The single failure is the planted `_internal\.env` decoy, which is excluded by design. |
| 4. In-app update and rollback | 16/16: verified backup; update marker; `applied` and `not_applied` detection; rollback refused while running; CLI rollback restores data; downgrade works |
| 5. Uninstall | 5/5: user data kept; two `is-*.tmp` folders left behind |

- **Codex's checks:**
  - `corrected_install`: 59/59 after the F-07 fix.
  - `packaging` (`build_package.py --format check`): exit code 0.
  - `pip check`: exit code 0.
  - `isolation_probe`: 10/10.
- **Not verified:**
  - a clean VM;
  - another Windows build;
  - a signed installer;
  - rollback from the first-ever installed version;
  - rollback started from the UI (it is CLI-only).

## 14. Failure injection and recovery

Every scenario used isolated data roots.

| Scenario | Detected | Reported honestly | Safe | Data preserved | Recovery | Source |
|---|---|---|---|---|---|---|
| Network unavailable (permission off or refused) | Yes | Yes, names the setting | Yes | Yes | Works once enabled | `fail.json` |
| Network down | Yes | Yes. **The gold reply is now fixed (F-05)**; "?." wording remains | Yes | Yes | Retries on the next ask | `fail.json` |
| AI unavailable | Yes | **Fixed (F-04)** | Yes | Yes | Local commands work | `fail.json`, tests |
| DB unavailable or corrupt | Logged only | **No UI message (F-01)** | Yes | **Yes**, bytes kept | **None**: the app exits | `corrupt_db_startup.log`; Codex `test_p6r6_production_validation` |
| Corrupted JSON | Yes | Yes | Fails closed | Not overwritten | Defaults | `fail.json` |
| Missing dependency: voice stack | Yes | **Fixed (F-06)** | Yes | Yes | Typed chat | `fail.json`, tests |
| Missing dependency: `speech_recognition` | Yes | **Fixed by Codex (F-07)**: the self-check now fails | Yes | Yes | Reinstall | Codex |
| Permission denied (read-only file) | Yes | Yes | Grant not activated | Yes | Revoke still applies | `fail.json` |
| Microphone or audio output unavailable | Yes | Yes (`no_mic`; screen-only line) | Yes | Yes | Typed chat | `fail.json`, F-06 |
| Worker crash | Yes | Logged | Yes | Yes | Scheduler continues | `fail.json` |
| Browser disconnected | Suite only | Suite only | — | — | — | Suite (browser session tests); not injected live |
| App interrupted (hard kill) | Yes | — | Yes | **Yes**: integrity ok ×3 | Next start works | `kill_write_probe.json` |
| Insufficient disk | Yes | errno 28 raised | Yes | Original intact | No partial files | `fail.json` |
| Failed or interrupted update | Yes | Yes | Yes | Yes | Rerunning setup, or rollback | `install_results.log` |
| Interrupted backup | Suite only | — | — | — | — | P6-R5 tests; not injected live |
| Cancelled automation task | Yes | Yes | Yes | Yes | — | 181 cancellation tests pass |

## 15. End-to-end scenarios

| # | Scenario | Preconditions | Request and sequence | Expected | Actual | Evidence | Result |
|---|---|---|---|---|---|---|---|
| 1 | First launch | Fresh isolated install, non-admin | Install, then first run, then self-check | Installs per-user, starts, DB created, no secrets | 32/32 install checks. The onboarding UI was not driven live (`setup_done` seeded). | `install_results.log` | **PASS (install); onboarding UI not exercised** |
| 2 | Conversation with follow-ups | Isolated data, local brain | "tell me one fact about the Eiffel Tower", then "how tall is it?" | Follow-up resolves | "It's about 330 meters tall." | `e2e_core.json` | **PASS** |
| 3 | Memory across restart | Isolated data | Save, update, then restart, recall, forget | Current value recalled; forget works | All pass | `memory_probe.json` | **PASS, with P-1 and P-2 open** |
| 4 | Voice: speak, respond, hear | Local models present | Kokoro synthesis, then Whisper transcription | Accurate text | Exact transcript ("10" for "ten"); slow under load | `voice_bench.json` | **PARTIAL**: loopback only; no live mic or speaker |
| 5 | Reminder across restart | Seeded isolated tree | Create, restart, reach due time | Delivered once, on time; missed ones reported | Delivered once, missed reported, **91 s late** | `live_user_silent.json` | **PASS with F-02** |
| 6 | Desktop control | Calculator not running | "open calculator", 7 + 5 =, read the display, close | Display 12, window closed | Launch and close verified. Clicks refused by default (D-1); with frame-host allowlisting, display 12 verified. | `desktop_probe*.json` | **PARTIAL (D-1)** |
| 7 | Multi-step: observe, approve, execute, verify | Same | Confirmation → launch → observe → act → verify → close | Approval asked; results observed, not assumed | Approval asked; close verified by observation; missing control not claimed; routing multi-step 20–21/24 | `desktop_probe*.json`, routing | **PARTIAL (R-1, D-1, D-2)** |
| 8 | Permission denial | `win_control` off | Click via API and by voice | Refused, explained, no change | Both refused; display unchanged | `desktop_probe_allowlisted.json` | **PASS** |
| 9 | Failure recovery without data loss | Isolated | Corrupt JSON, full disk, hard kill mid-write, worker crash, corrupt DB | Data kept; app recovers | Data kept in every case; the app does not start on a corrupt DB | `fail.json`, `kill_write_probe.json` | **PASS except F-01** |
| 10 | Isolated update keeps settings, memory and DBs | Test installers 4.1.1 → 4.1.2 | Upgrade, update, rollback | User files byte-identical | 10/10 and 16/16 | `install_results.log` | **PASS** |

## 16. Regression results

All runs by Claude used `QT_QPA_PLATFORM=offscreen` with `--basetemp` in the session scratch folder, outside the repository. `tests/test_every_intent.py` was always run on its own.

| Run | Tests | Passed | Failed | Errors | Skipped | Time |
|---|---|---|---|---|---|---|
| P5-R12 baseline | 8,276 | — | 23 | 5 | 27 | — |
| P6-R6 before fixes (Claude) | 8,381 | 8,330 | 25 | 0 | 26 | 565 s |
| P6-R6 before fixes (Codex, includes every-intent, basetemp inside the repo) | 8,929 | 8,874 | 29 | 0 | 23 + 3 xfail | 630 s |
| **After fixes, run 1** (heavy host load) | 8,434 | 8,375 | 28 | 5 | 26 | 1,345 s |
| **After fixes, run 2** | **8,438** | **8,388** | **24** | **0** | **26** | 692 s |
| `test_every_intent.py` after fixes | 548 | 548 | 0 | 0 | 0 | 15.8 s |
| `test_every_intent.py` baseline | 548 | 548 | 0 | 0 | 0 | 18.4 s |
| Focused remediation rerun | 279 | 279 | 0 | 0 | 0 | 39.8 s |

**Failures in both post-fix runs (22):**

- **17 pre-existing** (also failing in P5-R12):
  - `conversation_benchmark` frozen hash;
  - `dashboard` three tabs;
  - `day7` `.env.example` (see A-4);
  - `dialogue_classifier`: scaffold h2 and h4, shadow v6, train ×2;
  - `preference_recall` json and sqlite;
  - `review_workflow` m5 and v4;
  - `routing_eval` timer ×2;
  - `screen_inspector`;
  - `training_pipeline` ×2.
- **4 environment failures, already seen in Claude's first run:**
  - `startup_optimization_r13` 3D async init (timing under load);
  - `suggestion_flow` ×2 (counts the real `~/Downloads`);
  - `e2e_live_skydive` (UIA walk of the foreground VS Code window takes 3.7–4.2 s).
- **1 environment failure, T-5:** `perf_baseline::test_the_tree_records_the_harness_as_its_owner`. Access is denied to a stale `%TEMP%\nikki-perf-8afqsjq3` tree left by Codex's 02:46 live run. It fails the same way when run alone. The tree was not deleted, because it is not Claude's.

**Intermittent (failed in run 1, passed in run 2): 11.**

- `scenarios[file_runner_rename]`, `[file_recycle_approved]` and `[mixed_arg_retry]`, and `agent_control_skydive` undo: runner joins of 5–10 s, while each UIA snapshot takes 3.7–4.2 s.
- `tts_lazy_import` (pre-existing).
- `unified_behaviour::test_the_mouth_moves…`: passes when run alone.
- **Five teardown errors (T-4)** in `agent_follow_ups`, `agent_idle_close`, `agent_injection` ×2 and `agent_milestones`: "test made real HTTP requests: get …kokoro-v1.0.onnx".
  - The suite's guard blocked the request, so nothing was downloaded.
  - The P5-R12 baseline has the same five errors with the same URL, so this is a pre-existing background voice-load leak between tests that shows up under load.
  - It did not reproduce with the 735 `test_agent_*` tests together, or with the 195 tests that run before them.

**Failures only in run 2 (2), REL-1.** `test_p6r5_install_update_safety::test_validate_packaging_files_requires_env_and_data_exclusions` and `test_slim_build_guard::test_slim_spec_must_exclude_heavy_packages` fail with `FileNotFoundError: …\nikki\core\version.py`.

- Cause: release commit `0293b1a8` (v4.2.2, 12:42, committed during run 2) made `build_package.validate_packaging_files` call `version_errors(root)`, which reads `root/nikki/core/version.py` unconditionally.
- These tests' temporary package roots don't contain that file, so validation crashes instead of reporting an error.
- It reproduces deterministically (`pkg2.xml`: 2 of 17 fail). It is not caused by P6-R6.

**Fixed against Claude's first run:** `test_day6_proactive_focus::test_triggers_propose_logged_respects_deep_focus_and_meeting` (F-08). It now passes at night.

**Codex's six basetemp failures do not occur with an outside basetemp (T-3):** `agent_files_a5` ×2, `agent_shell` working-directory confinement, `projects` ×3. The seventh failure in Codex's run, `test_recall_commands`, is T-1.

**Categories (after fixes, run 2), compared with the first run.** Install (except REL-1), security, reliability, memory (except the 2 pre-existing) and every-intent are unchanged or better. No security, reliability or install test regressed because of the P6-R6 fixes.

**Static checks:**

- Ruff on all changed Python files: clean.
- `git diff --check` on the changed files: clean.
- No trailing whitespace in the new test file or in this document.

**Rules followed:**

- No failing test was deleted, and no assertion was weakened.
- Expectations were changed only in the three gold tests, with the justification in section 18.

## 17. Defects discovered

| ID | Severity | Component | Defect | Status |
|---|---|---|---|---|
| F-01 | **High** | Startup / DB | Corrupt or unopenable DB: silent exit, no message, no restore or quarantine | Open; **approval needed** (reopens P6-R3) |
| P-1 | Medium | Memory / privacy | Credentials in natural speech stored, recalled and logged | Open; **approval needed** |
| P-2 | Medium | Memory / privacy | Forget leaves recoverable residue (FTS5 segments, `audit_log`, transcripts, history) | Open; **approval needed** |
| D-1 | Medium | Desktop / `ui_policy` | Packaged/UWP apps (ApplicationFrameHost) cannot be controlled | Open; **approval needed** |
| R-1 | Medium | Router | 92–93% versus a 97% baseline; 1 false action; 3–4 of 24 multi-step plans wrong | Open |
| F-02 | Medium | Reminders | 91 s late behind a lower-urgency line; hold reason not logged | Open |
| F-03 | Medium | Performance | Agent pre-warm imports `mcp` on the first listen | Open |
| P6-04 | High (owner profile) | UI / 3D | 12.6–16.6 s GUI freeze in the app; 3.1–4.4 s standalone | Open; corrections proposed |
| F-04 | Medium | AI | A dead AI reported as "still initializing" | **Fixed** |
| F-08 | Medium (was Low) | Proactive | Night-time cadence offers bypass mute, meeting, focus and away | **Fixed** |
| F-05 | Low–Medium | Gold | Buy score and buy alerts from a placeholder price | **Fixed** |
| F-06 | Low–Medium | Voice | `voice_available()` true without an audio output module | **Fixed** |
| S-2 | Low | Shell | Root deletes approval-gated instead of forbidden | **Fixed** |
| S-4 | Low–Medium | Permissions | Revoke listener failures swallowed | **Fixed** |
| F-07 | Low | Install | `speech_recognition` treated as optional | **Fixed by Codex** |
| D-2 | Low | Desktop | Click verification false negatives on UWP | Open |
| D-3 | Low | Desktop | Typed "Opening X." is not verified | Open |
| S-1 | Low | MCP | Bare-name registry takeover (mitigated) | Open (strict xfail) |
| S-3 | Medium | Approvals | Legacy `confirmed=True` paths | Open (carried) |
| A-1 to A-4 | Low | Architecture | Import cycle, layering, swallowed exceptions, undocumented keys | Open |
| T-1 | Low | Tests | Order-dependent `test_continue_with_no_history` | Open |
| T-2 | Low | Tooling | `scripts/scenario_eval.py` drift | Open |
| T-3 | Low | Tooling | Codex's `--basetemp` inside the repo causes 6 false failures (file confinement, shell working directory, project git signals) | Open (harness) |
| U-1 | Low | UX | "Do you want me to Explicitly store…" capitalization; "?." in a weather failure | Open |
| REL-1 | Medium | Packaging | v4.2.2 (`0293b1a8`): `validate_packaging_files` → `version_errors` → `_get_version_str` reads `nikki/core/version.py` unconditionally; 2 packaging tests fail with `FileNotFoundError` on their minimal fixtures | Open; owner's release code, needs approval |
| H-1 | Low | Repository | 6,956 `.codex-tmp/` files (synthetic test data, no real user data) pushed in `5a8b2539` | Open; owner decision |
| T-4 | Low | Tests | 5 teardown errors from a blocked Kokoro model HTTP attempt under load; also in the P5-R12 baseline; not reproduced in isolation | Open |
| T-5 | Low | Tests | `perf_baseline` fails on access denied to Codex's stale `%TEMP%\nikki-perf-8afqsjq3` tree (not deleted) | Open |

## 18. Corrections implemented

All corrections were reproduced first, kept minimal and local, and given permanent regression tests in `tests/test_p6r6_remediation.py`: 34 new tests, written by Claude. No comments were added to code.

| ID | Change |
|---|---|
| F-04 | `local_brain.failed()`: true only when the lifecycle state is `FAILED` or Nikki's own server process has exited. `intelligence.honest_offline_response` now has three honest states: starting, failed and disabled. |
| F-05 | `gold_opportunity_summary_text`: with a placeholder price, there is no drop, low, score, advice or alert count, and `SIMULATION_NOTE` ("Only the price itself is live…") is no longer appended. A cost estimate is labelled as using the placeholder. Adds `PLACEHOLDER_NOTE`. `GoldWatcher.check_now` publishes alerts only for a live price. |
| F-06 | `tts.voice_available()` also requires the `sounddevice` output module (`_playback_available`). |
| F-08 | `orchestrator.proactive_guards_ok(..., ignore_quiet_hours=False)`. `triggers.propose_logged` waives only quiet hours for cadence offers, and every other guard still applies. |
| S-2 | A new forbidden pattern in `agent/shell.py`: deleting `C:\Users`, `C:\Users\<name>`, `~`, `$HOME`, `$env:USERPROFILE`, `%USERPROFILE%` or `Program Files [(x86)]`, recursively or with a wildcard. A subfolder delete stays `system` (approval-gated). |
| S-4 | `permissions._notify_revoked` logs a warning with the traceback, naming the listener and the permissions, and continues with the remaining listeners. |
| F-07 (Codex) | `install_check.REQUIRED_MODULES` now includes `speech_recognition`. `.env` is read as `utf-8-sig`. Tests are in `tests/test_p6r6_production_validation.py`. |

**Existing tests changed, with justification.** In `tests/test_gold_opportunity.py`, three tests asserted the defective behaviour: a buy score and the "only the price itself is live" note on a non-live price.

- `test_full_analysis` and `test_summary_text_with_weight` now patch a live price and keep their original assertions.
- `test_a_failed_live_fetch_is_called_a_placeholder…` now asserts `PLACEHOLDER_NOTE`, and asserts that no score or simulation note appears.

No assertion was weakened, and no failing test was deleted.

**Focused rerun.** 279 of 279 tests passed across the remediation, gold, intelligence, autonomous E2E, day6 proactive, orchestrator, agent shell, Kokoro and light voice, TTS lazy import, permissions, pipeline dispatch and P6-R6 production-validation suites. That includes `test_day6…respects_deep_focus_and_meeting`, which had failed at night. Ruff is clean on all changed files.

## 19. Modified files

**Claude, in P6-R6** (Claude did not stage or commit anything; the owner's account committed these in `75c5b436`, and this document's later edits plus the new evidence files are still uncommitted):

- `nikki/agent/shell.py`: S-2
- `nikki/ai/intelligence.py`: F-04
- `nikki/ai/local_brain.py`: F-04
- `nikki/companion/gold_opportunity.py`: F-05
- `nikki/core/orchestrator.py`: F-08
- `nikki/core/permissions.py`: S-4
- `nikki/interaction/tts.py`: F-06
- `nikki/mind/triggers.py`: F-08
- `tests/test_gold_opportunity.py`: three tests adjusted, with the justification in section 18
- `tests/test_p6r6_remediation.py`: new
- `docs/nikki-phase-6/P6-R6_FINAL_PRODUCTION_VALIDATION.md`: this document
- `artifacts/perf/p6r6/`: evidence and `harness/`

**Codex, in P6-R6:**

- `nikki/core/install_check.py`
- `tests/test_p6r6_production_validation.py`
- `scripts/p6r6_evidence.py`, `scripts/p6r6_run_checks.py`, `scripts/p6r6_static_inventory.py`, `scripts/p6r6_live_validation.py`
- `artifacts/perf/p6r6/revalidation/`

These were committed by the owner's account in `5a8b2539`.

No configuration, installer, `.env`, secret, permission or user-data file was changed by the validation. The `.env` change is covered in section 10.5.

## 20. Known limitations

- All measurements are from one high-end laptop under heavy unrelated container load (78% host CPU during the voice and 3D runs). There was no clean VM, no low-RAM machine and no second Windows build.
- Not run live:
  - a microphone-to-speaker round trip;
  - a GUI minimize, restore, close and restart cycle (blocked by another running Nikki instance);
  - a live web task;
  - an LLM-driven multi-step desktop task;
  - browser-disconnect and interrupted-backup injection (covered only by the suite).
- The GPU is throttled, so GPU timings are provisional.
- Some suite tests depend on the foreground window, the real Downloads folder and the wall clock.
- The 3D stall's amplification inside the app (12–16 s, against 3–4 s standalone) is not explained.
- The frozen bundle tested in this pass was built from the working tree, not from a commit. The v4.2.x release builds were not tested by this pass.

## 21. Outstanding risks

| ID | Severity | Risk |
|---|---|---|
| F-01 | High | Corrupt DB bricks startup |
| P6-04 | High | 3D GUI freeze for the owner's profile |
| P6-R4-A | High | 2 GB target unmet; nothing measured below about 1 GB private |
| P6-05 | High | No clean-VM install, no code signing |
| P6-06 | High | Docker egress sandbox unvalidated (needs approval to pull an image) |
| REL-1 | Medium | v4.2.2 packaging check breaks 2 tests; released while C |
| P-1, P-2 | Medium | Credential storage; deletion residue |
| D-1 | Medium | Packaged apps cannot be controlled |
| R-1 | Medium | Routing accuracy regression and a false action |
| F-02, F-03 | Medium | Reminder lateness; MCP pre-warm |
| S-3, P6-R2-B, P6-R2-C, P6-R3-A, P6-R3-B, P6-R4-C, P6-07, P6-08, P6-09 | Medium | Carried from P6-R1 to P6-R5: legacy confirmations, Hub save-error display, tierless approval rows, power-loss soak, scheduled DB backups, GPU throttle, dependency weight, auth and injection review, soak and low-RAM tests |
| H-1 | Low | `.codex-tmp/` pushed |
| S-1, D-2, D-3, A-1 to A-4, T-1 to T-5, U-1, P6-R2-D, P6-R3-C, P6-R3-D, P6-R4-D, P6-11 | Low | Section 17 and earlier reports |
| P6-R5 items | Low–Medium | No reinstall target for the first version; CLI-only rollback; fail-open pre-migration snapshot; a killed setup needs a rerun; `is-*.tmp` leftovers; unsigned; `.env.example` drift and unparsed `.env` lines; secrets excluded from backups; 52 orphan venv packages |
| E-1 | — | `.env` changed during this pass by a non-validation Nikki instance (section 10.5); owner to confirm |

## 22. Evidence and artifacts

Durable copies are in `artifacts/perf/p6r6/`, with the harness scripts in `harness/`. Codex's evidence is in `artifacts/perf/p6r6/revalidation/`.

| File | Contents | Author |
|---|---|---|
| `full.xml`, `every_intent.xml` | First full-suite and every-intent runs | Claude |
| `full_after_fix.xml`, `every_intent_after_fix.xml` | Runs after the fixes (section 16) | Claude |
| `focused.xml` | Focused rerun, 279/279 | Claude |
| `e2e_core.json`, `fail.json`, `corrupt_db_startup.log`, `api_probe.json`, `guard_probe*.json` | E2E, failure, API and guard probes | Claude |
| `live_light*.json`, `live_user_silent.json` | Live performance and reminders | Claude |
| `install_results.log` | Install harness, 70/71 | Claude |
| `arch_audit.json` | Architecture audit | Claude |
| `route_eval.json`, `ai_route_eval*.md` | Routing evaluations | Claude |
| `memory_probe.json`, `memory_residue*.json`, `kill_write_probe.json` | Memory and crash safety | Claude |
| `voice_bench.json` | Voice measurements | Claude |
| `qml_probe_*.json`, `qml_contended_*.json` | 3D stall investigation | Claude |
| `desktop_probe*.json` | Desktop scenarios | Claude |
| `scenario_eval.out` | Offline planner scenario script | Claude |
| `env_guard_*.json` | `.env` write-guard reruns | Claude |
| `full_after_fix_2.xml`, `agent_group.xml`, `leak_group.xml`, `new9.xml`, `pkg2.xml` | Second post-fix run and the isolation reruns for the intermittent and REL-1 failures | Claude |
| `revalidation/*` | `acceptance`, `corrected_install` 59/59, `critical` 148/148, `every_intent` 548/548, `full` (8,929 tests), `isolation_probe` 10/10, `packaging`, `dependencies`, `ruff`, `static_inventory`, `fresh_live_3d` | Codex |

**Protected-file verification (final, 2026-12-24 12:5x).**

| File | Result | Attribution |
|---|---|---|
| `data/secrets.json`, `data/permissions.json`, `profile.json`, `setup_done.json`, `onboarding_done.json`, `appearance.json`, `%LOCALAPPDATA%\Nikki\bootstrap_done.json` | **Unchanged** | — |
| `data/settings.json`, `data/reminders.json`, `memory/events.jsonl`, `memory/habits.json` | Still absent | — |
| `.env` | Changed: `49AD7BC8…`, at 03:20:20 | A non-validation Nikki instance running on real data (section 10.5); guarded reruns of Claude's processes show read-only access |
| `data/nikki.db`, `-wal`, `-shm` | Changed at 03:54:53, 11:45 and 12:05 | Real Nikki sessions (`nikki.log` shows a start at 11:45:42). No validation process opened the real DB; every Claude run used an isolated data dir and asserted it. |
| `%LOCALAPPDATA%\Programs\Nikki\.env` | Changed at 12:17:35 (`6C591C56…`) | The installed app was reinstalled at 12:04 (`unins000.exe`) and used at 12:15–12:17, consistent with the v4.2.x release install |

**Pushed history checked for leaks.** No path under `data/`, no `.env` (other than `.env.example`), and no `secrets.json` is in HEAD. None of `.env`, `secrets.json`, `permissions.json`, `nikki.db`, `profile.json`, `setup_done.json`, `onboarding_done.json`, `appearance.json`, `conversation.jsonl` or `history.txt` appears as a blob in the commits `689e0881..0293b1a8`.

The push did include **6,956 files under `.codex-tmp/`** (Codex test temp output, synthetic test databases): repository hygiene item H-1.

**Cleanup.** All 19 of Claude's `%TEMP%\p6r6-*` scratch roots were removed after a link check. Calculator is not running, and no Claude-started process remains.

## 23. Final recommendation

**C. NOT PRODUCTION READY.**

Evidence for C:

- An unresolved High: F-01 makes the app unusable on a corrupt DB.
- Two privacy defects (P-1, P-2).
- A broken core automation path for packaged apps (D-1).
- A routing regression with a false action (R-1).
- Unmet performance targets (P6-04, P6-R4-A).
- No signed, clean-VM-tested release; the current release (v4.2.2) carries REL-1.
- P6-R5 is unapproved.

The conclusion does not rest on unit tests alone: sections 5–15 are live, isolated or end-to-end runs.

**The five milestones, kept separate:**

| Milestone | State |
|---|---|
| Implementation complete | **For the authorized P6-R6 scope, yes** (6 fixes with tests, plus Codex's F-07). Not for F-01, P-1, P-2 or D-1, which await approval. |
| Validation complete | **Yes, for what this host can run.** The gaps are listed in section 20. |
| Acceptance criteria passed | **No** |
| Production readiness recommended | **No** |
| Production approval granted | **No.** Only the owner can grant it. |

**To reach B (conditionally ready):**

1. Approve and fix F-01: a visible message, restore from a snapshot, quarantine of the bad file.
2. Approve and fix P-1 and P-2: a credential policy, and an FTS optimize plus audit and transcript purge on forget.
3. Approve and fix D-1.
4. Approve P6-R5, including the rewrite of its document.
5. ~~Commit Phase 6~~: done by the owner's account (`5a8b2539`, `75c5b436`). Still needed: fix REL-1, decide H-1, and cut the next release only after the items above.
6. Run a clean-VM install, upgrade and rollback of that build.
7. Accept in writing the Highs that will not be fixed for this release: P6-04 (ship 2D as the default), P6-R4-A (state a realistic memory requirement) and P6-06 (sandbox disabled).

**To reach A:**

1. Fix P6-04.
2. Measure on real low-RAM hardware.
3. Add code signing.
4. Run a soak and a power-loss test.
5. Restore routing to at least the baseline, with 0 false actions.
6. Resolve F-02 and F-03.
