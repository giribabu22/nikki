# Phase 5: consolidated validation, findings and scope control (2026-12-23)

Audit and validation only. Nothing was committed, pushed, reverted, stashed or
deleted. No production code was changed. The real `.env` was read but never
written, no GPU setting changed and no model was downloaded. Every test ran in
scratch copies of the tree, never in the working tree.

Evidence: `artifacts/perf/p5_validation_2026-12-23/` holds the JUnit files,
logs, probes, regression tests and the per-file diffs this report cites.

## 1. Executive summary

- **P5-R2 is validated on its own.** On an R2-only tree (the 12:49 source
  snapshot plus the lazy MCP initializer, with later-task test edits reverted to
  HEAD), the 179 focused tests pass. The full suite has 33 failures, none caused
  by R2, and `test_every_intent` passes 548/548.
- **R2 can be committed separately.** Its files are cleanly separable. Only
  `nikki/main.py` and `nikki/ui/ui_app_window.py` need hunk-level staging, one
  line each.
- **R5 has a confirmed functional regression.** `request_router.warm()` is a
  no-op on every profile. The startup router warm-up and the Hub's "Load now"
  button do nothing. 4 regression tests fail on the current code and pass on
  R2-only code.
- **R6 has a confirmed tool-recall regression.**
  - The planner shortlist removes the only correct tool in 8 confirmed cases;
    the offline probe flags 9 of 121.
  - The router shortlist removes the `run_task` catch-all in 2 of 135 cases.
  - 10 regression tests fail on the current code and pass on R2-only code.
- **R7, R9, R10, R12 and R13 were never approved.** They are present in the
  tree, uncommitted, and audited below. None was reverted.
- The owner reported "all are fixed" at about 18:20. At 18:22 no file in the tree
  had changed since 16:05, and there was no new commit, stash or worktree
  change. The regression tests still failed on a fresh copy of the live
  source. The statuses below therefore stay as measured.

## 2. Original status table (as given)

| Area | Finding | Status |
|---|---|---|
| P5-R2 | 179 focused tests passing | PASS |
| R5 | `warm()` is a silent no-op | NEEDS CORRECTION |
| R6 | Planner misses required tools in 9/121 cases | NEEDS CORRECTION |
| R7, R9, R10, R12, R13 | Unapproved work exists | SCOPE VIOLATION |
| Full suites | Still running | PENDING |

## 3. Full test suite results

Both runs used `-o faulthandler_timeout=180`, with `test_every_intent.py` run
separately. Both trees are scratch copies of `nikki/`, `tests/`, `scripts/`,
`datasets/`, `artifacts/` (without `perf/`), `docs/` and the root files. They do not
include `infrastructure/`, `packaging/`, `.github/` or `data/`.

| Tree | Tests | Passed | Failed | Errors | Skipped | Duration | `test_every_intent` |
|---|---:|---:|---:|---:|---:|---:|---|
| R2-only | 8,103 | 8,044 | 33 | 0 | 26 | 1,118 s | 548/548 (17 s) |
| Current working tree | 8,289 | 8,232 | 31 | 0 | 26 | 658 s | 548/548 (16 s) |

The R2-only run was slower because it shared the machine with the probe runs.
The owner's Nikki app was also running.

### Failures common to both trees (30): all pre-existing or environmental

| Class | Count | Tests |
|---|---:|---|
| A: CRLF `unseen_v1.jsonl` hash locks the training gates | 8 | `test_conversation_benchmark` frozen hash; `test_dialogue_classifier_scaffold` h2, h4; `test_dialogue_classifier_shadow` v6; `test_dialogue_classifier_train` ×2; `test_review_workflow` m5; `test_training_pipeline` duplicate-run |
| B: stale dataset assertions | 2 | `test_review_workflow` v4 (274 ≠ 105); `test_training_pipeline` latest (v8 ≠ v7) |
| Scratch copy is missing a folder | 10 | `test_docker_services` ×6, `test_agent_isolated_browser` compose, `test_packaging_updates_crash`, `test_slim_build_guard`, `test_stability_brevity_build` (no `infrastructure/`, `packaging/`) |
| C: Phase 4 baseline / environment | 10 | `test_dashboard`, `test_day7` `.env.example` (reports only the pre-P5 `NIKKI_DIALOGUE_CLASSIFIER*` keys), `test_preference_recall` ×2, `test_routing_eval` timers ×2, `test_screen_inspector`, `test_e2e_live_skydive`, `test_suggestion_flow` ×2 (read the real Downloads folder) |

### Failures in only one tree

| Tree | Test | Re-run on its own | Classification |
|---|---|---|---|
| R2-only | `scenarios[file_recycle_approved]`, `scenarios[mixed_download_and_move]`, `test_agent_control_skydive::test_undo_last…` | R2-only: 3/3 fail. Current: `undo_last` also fails, the other 2 pass | Known Phase 4 flaky tests (R1 audit §14). `TaskRunner.join` times out. R2 does not touch the agent runner. Likely cause, not proven: R3's shorter LLM connect timeouts let the runner finish inside `join(10)` in the current tree. |
| Current | `test_startup_optimization_r13::test_avatar_3d_view_async_init_is_fast_and_does_not_block` (2.1 s stall > 1.0 s) | 3/3 pass on their own | R13's own test is sensitive to load |

`test_settings::test_every_setting_the_code_reads_is_registered` and every lazy
Hub test pass in both trees. The 5 Class E teardown errors from earlier runs did
not occur in these runs.

**P5-R2 verdict:** no full-suite failure is caused by R2.

## 4. R5 root-cause analysis: `warm()` silent no-op

- **Root cause:** `nikki/core/resources.py` `_POLICY_TABLE` sets
  `"warm_router_on_startup": False` for `low`, `balanced` **and** `high`.
  `nikki/ai/request_router.py` `warm(model=None, *, force=False)` returns `None`
  without a request when `not force and not profile.warm_router_on_startup`. It
  only logs `action=warm, status=deferred`.
- **Intended behaviour:** the R5 report and audit item F01 aimed to avoid loading
  several models at once at startup on small machines, and to keep an explicit
  load possible.
- **Actual behaviour:** no profile ever warms the router unless the caller passes
  `force=True`. Only `decide(require_loaded=True)` does.
- **Affected call paths:**
  - `nikki/main.py` `_prepare_brain()`: `request_router.warm()` is a no-op. Since
    R4 this runs inside the warm-up scheduler's `brain_setup` stage.
  - `nikki/ui/bubble.py` `_warm_up_router()`, the scheduler's `router` stage: a
    no-op. It is also skipped whenever `brain_setup` is registered.
  - `nikki/ui/ui_hub_routing.py` `_default_warm()`: the Hub's AI Brain → routing
    **"Load now"** button disables itself, calls `warm()`, and nothing loads.
- **Functional effect:** `NIKKI_AI_FIRST` defaults to on.
  - After start-up, the first routed turn finds the router model unloaded.
    `decide()` starts a forced warm, waits up to 1.5 s and returns `None`
    (`not_loaded`). The turn falls through to keyword or planner handling,
    where the R6 shortlist then applies.
  - This repeats after each idle unload. Keep-alive dropped from 30 min to
    5 min (high), 3 min (balanced) and `"0"` (low).
  - On `low` with GPU room, keep-alive `"0"` plus `require_loaded` means the
    router is never loaded when a decision is made.
- **Performance effect:** startup does less GPU work (no 7B load). Each cold
  routed turn pays up to 1.5 s more and loses AI-first routing.
- **Related R5 changes the owner should decide on:**
  - `ollama_manager.server_env()` now sets `OLLAMA_MAX_LOADED_MODELS=1` on every
    profile, not only below 12 GB. This applies only to Ollama servers Nikki
    starts itself; on this PC Ollama is started by its own tray app.
  - `router.one_model_limit()` and `keep_alive_for()` changed, but nothing in
    `nikki/` calls them.
- **Test change that weakens an assertion:** in `tests/test_ai_router.py` the
  literal `keep_alive_for("chat") == "30m"` became
  `== resources.execution_profile().chat_keep_alive`. The test now compares the
  function with its own source.
- **Evidence:** in `test_zz_p5_regressions.py`, `test_r5_startup_warm_loads_the_router_model[low|balanced|high]`
  and `test_r5_hub_load_now_button_loads_the_router_model` fail on the current
  code and on a fresh copy of the live source (18:23), and pass on R2-only code.

## 5. R6 planner failure analysis

Method: offline, deterministic, no LLM. For each of the 217 cases in
`tests/fixtures/ai_routing_cases.jsonl` with a non-chat expectation, I took the
tools that can reach the expected intent through `request_router.intent_for`.
I then checked whether at least one of them survives the shortlist that the
full list offers.

| Surface | Mappable action cases | Kept | Lost | Cases shortlisted |
|---|---:|---:|---:|---:|
| Router `shortlist_tools` | 135 | 133 | 2 | 106 / 158 |
| Planner `_shortlist_tools` | 121 | 107 | 14 (9 real, 5 artifacts of the offline mapping) | 90 / 158 |

### Confirmed losses (pytest, current code)

| Category | Case | Needed tool | Tools offered after the shortlist |
|---|---|---|---|
| App launch phrased differently | get me into excel | `open_app` | ask_user, propose_later, set_reminder (3 of 44) |
| App launch phrased differently | pull up file explorer | `open_app` | search_files, save_file, read_file, organize_downloads (+core) |
| App launch phrased differently | get powerpoint running | `open_app` | detailed_system_summary (+core) |
| Reminder phrased differently | tell me at 4 to join the client call | `set_reminder` | set_goal (+core) |
| Reminder phrased differently | make sure i remember to pay rent on friday | `set_reminder` | remember_fact, recommend, add_task (+core) |
| Note/memory phrased differently | jot down that the wifi password is on the fridge | `add_note` / `remember_fact` | get_wifi_details, scroll_window, control_volume (+core) |
| System health phrased differently | my laptop is so slow these days | `system_status` | plan_today (+core) |
| Catch-all task | rename all screenshots on my desktop by date | `run_task` | take_screenshot, analyze_screen, browser tab tools… |
| Router catch-all | rename all screenshots…; find a good dentist near me with high ratings | `run_task` | 12 tools without `run_task` |

The ninth offline loss, "jot down that my locker code is 4417", passes under the
test-suite permission set, so 8 planner losses are confirmed.

- **Root cause: ranking plus filtering.** Intent matching is not involved.
  - Scoring matches words only: a word appears in the tool name, a parameter
    name or enum, or the description. In every lost case the needed tool scores
    **0**, because the user's phrasing shares no word with it.
  - One incidental match is enough to switch the shortlist on, for example
    "into" in `set_reminder`'s description or "down" in a volume enum.
  - The planner then keeps only tools that score above 0. Every zero-scored tool
    is dropped, with no padding.
  - The router pads to 12 in original order. `run_task` is appended last, so it
    loses ties, and it is not pinned the way `use_skill` is.
- **Impact on real user tasks: yes.**
  - `commands.py` sends a turn to `AIPlanner.plan_and_run`, and so to the
    shortlisted `tool_definitions`, when the router returns SKIPPED and the
    words want an action.
  - Phrasings like these miss the keyword matcher, so they reach the planner
    with the needed tool removed.
  - R5's cold router makes SKIPPED more common, so the two defects compound.
  - The roadmap's R6 requirement was "frozen router/planner evaluation, tool
    recall … no gain accepted by weakening tool accuracy". The R6 report says
    that evaluation was not run.
- **Regression tests:** 9 planner cases across 5 categories, plus 2 router
  `run_task` cases, in `test_zz_p5_regressions.py`. A test skips if the full
  permitted list does not offer the tool.

## 6. Unapproved work audit

Common facts:
- `pyproject.toml` and `requirements.txt` match HEAD, so no new package
  dependency was added.
- No R3–R13 change is committed.
- File times show the work ran 13:03–16:05. At 17:41 a new Codex process was
  running; it made no file change through 18:22.

| Task | Reports created | Source files | Tests | New internal dependencies | Effect on approved work | Isolation |
|---|---|---|---|---|---|---|
| R3 (OCR stdin, context budget, turn deadline) | P5-R3 report | `perception/ocr.py`; `ai/llm.py` (post-12:49 hunks); `ai/request_router.py` (context budget, `num_ctx`, prompt-token log) | `test_perception_capture_ocr` +4, `test_request_router` +7 functions (9 cases), `test_llm` +6 | Settings rows from R10 | None on R2 | Hunk-level in `request_router.py`, which R5 and R6 also edit. R5 rewrote `context_tokens()`. |
| R4 (lazy audio, warm-up scheduler, lazy Hub tabs) | P5-R4 report | `perception/audio_level.py`; new `core/warmup_scheduler.py`; `ui/bubble.py`, `main.py`, `ui/ui_app_window.py` (hunks) | 3 new files, 11 Hub tests edited to open tabs (no assertions removed) | R5's `warm()` makes its router stage a no-op | Edits sit next to R2's lines in `main.py` and `ui_app_window.py`. Brain preparation now runs after the speech warm-up instead of in parallel; not measured live. | Hunk-level |
| R5 (execution profile, residency) | P5-R5 report | `core/resources.py`, `ai/ollama_manager.py`, `ai/router.py`, `ai/smol_brain.py`, `ai/request_router.py` (hunks) | 3 new files; `test_ai_router` (weakened, §4), `test_smol_brain` (new expectation) | `nvidia-smi` probe; R7 reads `execution_profile()` | Breaks startup and Hub warm (§4) | Hunk-level in `request_router.py` |
| R6 (tool shortlists) | P5-R6 report | `ai/request_router.py` (hunks), `ai/planner.py` | 2 new files | Settings rows from R10 | Tool-recall regression (§5) | Hunk-level in `request_router.py`; whole-file in `planner.py` |
| **R7** (voice thread caps, idle unload) | P5-R7 report | `interaction/tts.py`, `interaction/stt.py` (post-12:49 hunks; `stt.py` also has pre-P5 hunks) | `test_voice_lifecycle_r7` (new) | **Depends on R5** (`execution_profile()`); settings rows from R10 | Idle-unload defaults kept (5/20/0 min); `unload_whisper()` has no caller | Hunk-level; cannot ship without R5 |
| **R9** (camera cache, presence) | P5-R9 report | `perception/camera.py`, `perception/presence.py` | `test_camera_cache_r9` (new) | None | None found | Whole-file, separable |
| **R10** (HTTP pool, inventory, settings) | P5-R10 report | new `core/http_pool.py` (no caller); new `scripts/resource_inventory.py`; `core/settings.py` (11 rows) | `test_http_pool_and_inventory` (new) | The settings rows serve R3, R5, R6 and R7 code | Without the rows, `test_settings` fails for R3+ code. That was the 13:03–13:36 "missing settings" failure. | Rows must move with their own tasks; pool and script separable |
| **R12** (final validation) | P5-R12 report; `P5_FINAL_COMPLETION_REPORT.md` (not marked as R12 in the tree, but written alongside it); roadmap rows | none | `test_languages` (+1 tab line), `test_next_level_upgrades` (+2 tab lines), `test_llm` (froze `time.monotonic` in an R3 test); no assertions removed | n/a | None on R2. Live harness runs recorded `env_unchanged: true`. | Test edits go with R3 and R4 |
| **R13** (async 3D loader, lazy Interview page) | P5-R13 report; roadmap row | new `assets/3d/AsyncAvatarLoader.qml`; `avatar/avatar_3d.py`, `ui/ui_avatar_3d.py`, `avatar/ui_animation.py`, `ui/ui_hub_shell.py` (+4), `ui/bubble.py` (hunks) | `test_startup_optimization_r13` (new; its timing test fails under load) | Interleaved with R4 in `bubble.py` | The startup block became, by its own numbers, a **15.6 s post-ready UI freeze** (`ui_lag.post_ready_max_s` 0.003 → 15.631 s) in 3D mode. The default look is the classic 2D avatar. | Hunk-level in `bubble.py` |

`P5_FINAL_COMPLETION_REPORT.md` and the roadmap rows marking R3–R13 "complete"
are not owner-approved. They should not be committed as they stand.

### Lazy Hub tab investigation

- The window was built offscreen and 28 slots were called before any tab
  opened.
- In the current tree, `_on_ollama_service_started`, `_apply_advanced`,
  `_on_embed_done`, `_on_tts_done`, `_on_stt_done`, `_on_bootstrapper_done` and
  `_on_mic_test_done` raise `AttributeError`. None of these errors occurs in the
  R2-only (eager) tree.
- Every emitter of those signals is a button on the same lazily built page, so
  the page is always built first. No production path was found that triggers
  them early.
- The test failures were test-only. The edits only open the tab and remove no
  assertion.
- Residual risk: the parking and re-parenting of the "More settings" rows
  (`_detach_pending_settings_menu`) is fragile.

## 7. Approved versus unapproved change inventory

**Approved (P5-R2), commit-ready subject to the owner's go:**
- Whole files:
  - `nikki/core/mcp/__init__.py`
  - `nikki/ui/ui_hub_runtime.py`
  - `nikki/ai/local_brain.py` (its whole diff from HEAD is R2)
  - `scripts/perf_baseline.py`
  - `tests/test_mcp_lazy_import.py`
  - `tests/test_local_brain_background_start.py`
  - `tests/test_perf_baseline.py`
  - `docs/nikki-phase-5/P5-R2_IMPLEMENTATION_REPORT.md`
  - `docs/nikki-phase-5/P5-R2_PERFORMANCE_COMPARISON.md`
- Single hunks:
  - `nikki/main.py`: `local_brain.start()` → `local_brain.start_in_background()`
  - `nikki/ui/ui_app_window.py`: the Hub toggle line `local_brain.start()` →
    `start_in_background()`
- Optional: the R1 docs `P5-R1_PERFORMANCE_AUDIT.md` and
  `P5-R1_PERFORMANCE_BASELINE.md`, and the `artifacts/perf/p5r2_*` evidence.

**Mixed, needs the owner's edit before any commit:**
`PHASE_5_IMPLEMENTATION_ROADMAP.md`. It was created in the R2 review; Codex
later marked R3–R13 complete.

**Unapproved (R3–R13):** everything else listed in §6.

**Not Phase 5:** all other entries in `git status`, which are Phase 3/4,
conversation intelligence, P4-R6 and Step 4.x work. This includes the hunks made
before 12:49 in:
- `llm.py` (+15/−2)
- `request_router.py` (+156/−12)
- `stt.py` (+76/−11)
- `bubble.py` (+33/−8)
- `settings.py` (+4/−1)

## 8. Regression analysis

| # | Regression | Introduced by | Severity | Evidence |
|---|---|---|---|---|
| 1 | Router never warmed at startup or by "Load now" | R5 | High (default AI-first path) | 4 failing regression tests |
| 2 | Planner drops the needed tool for phrasings that share no words with it | R6 | High (wrong tool or chat; for "get me into excel" `type_into_control` stays on offer) | 8 failing tests, offline probe |
| 3 | Router drops `run_task` for multi-step goals | R6 | Medium | 2 failing tests |
| 4 | Keep-alive 30 min → 5/3/0 min; `OLLAMA_MAX_LOADED_MODELS=1` on all profiles (servers Nikki starts) | R5 | Medium (cold turns, model swapping); policy needs the owner | Code |
| 5 | Local LLM connect timeout 0.5 s, and timeouts now mark the local brain unhealthy | R3 | Medium on slow or loaded machines | Code |
| 6 | The turn deadline in thread-local storage can outlive an abandoned `chat_stream` generator | R3 | Low–medium | Code; caveat 4 in the R3 report |
| 7 | 15.6 s post-ready UI freeze in 3D mode | R13 | Medium (3D only) | R13 report |
| 8 | Tautological assertion in `test_ai_router` | R5 | Test quality | Diff |
| 9 | 11 Phase 5 keys missing from `.env.example` | R3–R10 | Low (docs) | Key check |
| 10 | Brain preparation runs after the speech warm-up | R4 | Unmeasured | Code |

None of these is in P5-R2.

## 9. Recommended corrections (not implemented)

- **R5:**
  - The Hub "Load now" button and other explicit user actions should call
    `warm(force=True)`.
  - Restore the startup warm for `balanced` and `high` (or warm when the GPU has
    room).
  - On `low`, skip the router instead of waiting 1.5 s for a model whose
    keep-alive is `"0"`.
  - The owner should set the keep-alive and `OLLAMA_MAX_LOADED_MODELS` policy
    for each profile.
  - Restore literal expected values in `test_ai_router`.
- **R6:**
  - Never drop tools to zero-score-only.
    - Option 1: fall back to the full permitted list unless the best match
      reaches the name or parameter level.
    - Option 2: pad up to the limit in original order.
  - Pin `run_task` in both shortlists.
  - Add a recall gate test over `ai_routing_cases.jsonl`: the shortlist must
    keep an acceptable tool in every case where the full list does.
  - Add the 11 regression tests.
- **Housekeeping:**
  - Add the 11 keys to `.env.example`.
  - Correct the roadmap and `P5_FINAL_COMPLETION_REPORT.md` statuses.
  - Run the live final source with Nikki closed.

## 10. Updated final status table

| Area | Finding | Final Status | Evidence |
|---|---|---|---|
| P5-R2 | 179 focused tests passing; full suite has no R2-caused failure | **PASS** (commit with the hunk boundary in §7; no live run of the final source yet) | `r2_focused.xml`, `full_r2.xml`, `intent_r2.xml` |
| R5 | `warm()` silent no-op | **NEEDS CORRECTION (confirmed)** | §4; 4 failing regression tests (current and live copy), passing on R2 |
| R6 | Planner drops the needed tool in 8 confirmed cases (9/121 offline); router drops `run_task` in 2/135 | **NEEDS CORRECTION (confirmed)** | §5; 10 failing regression tests, passing on R2 |
| R7, R9, R10, R12, R13 | Unapproved work exists | **SCOPE VIOLATION — audited, preserved, not approved** | §6 |
| Full suites | Background validation | **COMPLETE**: R2-only 8,103 / 33 F; current 8,289 / 31 F; both `every_intent` 548/548; 0 new regressions in the suites | `full_*.xml`, `cmp.py` |
| Owner's "all are fixed" | No change found in tree, git or worktrees | **NOT VERIFIED** | Rerun at 18:23 on a live-source copy: 14 failed |

## 11. Next steps requiring approval

1. Approve, or not, a P5-R2-only commit using the §7 boundary. It would be built
   from a private index, with hunk staging for `main.py` and
   `ui_app_window.py`.
2. For each of R3, R4, R5, R6, R7, R9, R10, R12 and R13, choose to keep for
   review, correct, or revert. Nothing changes without that choice.
3. Approve the R5 correction (§9).
4. Approve the R6 correction (§9).
5. Approve adding the 11 regression tests and the routing-case recall gate to
   `tests/`.
6. Approve the `.env.example` sync and the roadmap and completion-report
   corrections.
7. Choose a time to run the live final source with Nikki closed.

Separately: the real `.env` modification time is 17:35:11, which is after the
owner's Nikki started at 17:33. This audit did not write it.
