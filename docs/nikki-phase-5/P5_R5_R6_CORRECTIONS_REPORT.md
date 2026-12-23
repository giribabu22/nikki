# Phase 5: R5 and R6 corrections and validation

**Status: corrections built and validated; nothing committed; Phase 6 not started.**

This report covers the owner-authorized corrections to P5-R5 (router
warm-up) and P5-R6 (tool shortlisting), the 15 targeted regression tests,
the full-suite comparison on equivalent repository contents, and the
resource measurements. It supersedes the `warm_router_on_startup` row of
[P5-R5](P5-R5_IMPLEMENTATION_REPORT.md) and the prompt-size tables of
[P5-R6](P5-R6_IMPLEMENTATION_REPORT.md); those reports are kept unchanged
as history.

No packages were installed or removed, no models were downloaded, loaded
or deleted, GPU settings were not touched, and the real `.env`,
`data/secrets.json` and `data/permissions.json` were not modified (hashes
in section 7).

## 1. R5 correction: router warm-up

### What was wrong

| Problem | Effect |
|---|---|
| `warm_router_on_startup` was `False` in all three profiles | The startup calls (`main._prepare_brain`, the Bubble warm-up stage) only logged `deferred` |
| The Hub's "Load now" called `rr.warm()` without `force=True` | Clicking it did nothing: no request reached Ollama, and the row kept saying "Loading the model…" |
| `warm()` never checked Ollama's answer | A 404 (model not installed) or an error body was logged as `warmed` |
| Low profile keep-alive is `"0"` | A forced warm-up loaded the model for zero time, so it unloaded at once |
| `warm()` resolved the model (`ollama list`, `/api/ps`, `nvidia-smi`) on the caller's thread | The Hub button would have run several seconds of blocking calls on the Qt thread |

### What changed

- `nikki/core/resources.py`: `warm_router_on_startup=True` again in all
  three profiles. P5-R5 had turned it off everywhere. Startup stays light
  because of the guard below, not because the setting is off.
- `nikki/ai/request_router.py`, `warm()`:
  - Returns a `WarmJob` (a `threading.Event` with `ok`, `reason`,
    `model`, `keep_alive`) immediately. All blocking work (model choice,
    residency check, the load request) runs on the `ai-router-warm` daemon
    thread. Callers that only wait on the event still work.
  - `force=True` (Load now, or a decision that needs the model) always
    tries, whatever the startup setting.
  - A startup warm-up (`force=False`) loads only when the router fits on
    the graphics card beside what is already there:
    - `router_model()` (unchanged) picks a GPU model only when one is
      already loaded or the card has room. Any other pick, such as the
      3B CPU fallback, is skipped: "no room for the router on the
      graphics card; it loads on first use".
    - It reuses the loaded-model list that `router_model()` just read
      from `/api/ps`, so the guard makes no extra request and no extra
      `nvidia-smi` call. When another model is loaded and the profile's
      `max_loaded_models` is reached, it skips with `would unload <model>`.
      So startup never evicts the chat brain.
    - A router that is already loaded counts as success, with no request.
  - On a PC with a dedicated GPU, this restores the pre-R5 behaviour:
    the router is ready at startup. On a CPU-only PC (the 2 GB low target)
    nothing is loaded at startup, and the router waits for first use. This
    matches the audit's advice: "skip the router on low rather than
    waiting 1.5 s".
  - It loads with the profile keep-alive. When that is zero (low), it uses
    a 1-minute hold (`MIN_WARM_HOLD`); the router's own requests still
    send `"0"`.
  - Failures are reported, not hidden: `Ollama is not running`,
    `Ollama did not finish loading within 120 s`,
    `the model is not installed in Ollama`, `Ollama answered <status>`, or
    an error body. Each outcome is in `debug_log`
    (`ai_router`/`warm`, status `loaded|failed|skipped|deferred|already_loaded|no_model`).
  - Concurrent calls for the same model share one in-flight job. A forced
    request is not absorbed into a startup job that may skip.
- `nikki/ui/ui_hub_routing.py`, Load now:
  - It calls `rr.warm(force=True)` on a `hub-routing-warm` thread and
    waits up to 150 s off the UI thread. The result comes back through a
    Qt signal: "<model> is loaded…", "still loading…", or
    "Couldn't load <model>: <reason>. Keywords decide meanwhile." On
    failure the button is re-enabled.
  - Repeated clicks while loading are ignored, and the 10 s status
    refresh no longer overwrites "Loading the model…".

### Profile behaviour after the fix

| Profile | Startup warm-up | Load now / decision-time warm-up | Hold after a warm-up |
|---|---|---|---|
| low | loads if the router fits on the GPU; on a CPU-only PC, skipped (loads on first use) | loads | 1 min (profile keep-alive is 0) |
| balanced | loads if it fits beside what is loaded | loads | 3 min |
| high | loads if it fits beside what is loaded | loads | 5 min |

On this PC (high profile, Gemma on the GPU, about 450 MB of VRAM spare
when it is loaded), a startup warm-up skips with `would unload gemma3:4b`
while Gemma is loaded. That is the intended outcome. Tests force
`NIKKI_AI_FIRST=false`, so no test triggers a real startup warm-up.

## 2. R6 correction: planner and router reliability

### Root causes (not phrase-specific)

1. **Planner narrowed on incidental description words.** One shared word
   anywhere in any description (for example "into", "running",
   "remember", "file") was enough to cut 44–49 tools down to 3–7. It then
   kept only the tools that scored. Paraphrases with no tool vocabulary
   ("get me into excel", "tell me at 4 to join the client call", "pull up
   file explorer", "get powerpoint running") lost the right tool.
2. **Multi-part requests were scored as one bag of words.** A strong match
   for one part ("bring up notepad") narrowed the list and dropped the
   tool for the other part ("hide spotify" → `minimize_window`).
3. **The router appends `run_task` last and padded in list order.**
   `run_task` was the first tool cut for multi-step jobs ("rename all
   screenshots on my desktop by date", "find a good dentist near me…").
4. **`decide()` validated the model's calls against the shortlist, not
   the permitted list.** A permitted step the model chose but the
   shortlist had left out was dropped with no log, and the rest of the
   plan ran.

### What changed

- `request_router.request_clauses()` splits a message into its asks
  (`,`, `;`, `and`, `then`, `and then`, `after that`, `also`, `plus`).
- **Evidence gate (router and planner):** a list is narrowed only when
  every clause has real evidence:
  - a tool's name word,
  - a parameter or enum word,
  - a word that appears in no more than 2 tool descriptions (a
    distinctive word such as "cpu"), or
  - any match on an always-kept catch-all tool.

  Otherwise the full permitted list is offered. Description-only words
  shared by many tools no longer narrow anything.
- **Catch-all tools are always kept:** `run_task`, `run_web_task`,
  `use_skill` (router `_SHORTLIST_PINNED`, planner `_SHORTLIST_CATCH_ALLS`).
  Their scores still count as evidence that a narrowed list is safe.
- **The planner fills a narrowed list up to its limit (16)** in the tools'
  curated order, as the router already did (12). This way a weak but real
  name match (for example "remember" → `remember_fact`) cannot remove
  `set_reminder`, `add_note` or `open_app`.
- **`decide()`** accepts any permitted tool the model calls, even one the
  shortlist left out. Invented tool names are still dropped
  (`test_invented_tools_are_dropped_and_steps_are_capped_at_three`), but
  each drop is now logged (`unknown_steps`), as is the existing 3-step cap
  (`steps_capped`).
- Order: shortlists keep the original tool order (byte-stable), and
  `decide()` keeps the model's call order; plan ordering and merging
  (`plan_all`, `_consolidate_runnable`) are unchanged.

No example phrase appears in the code. The phrases are only in tests.

### Recall and prompt size (equivalent copies, no `.env`)

Two copies of `nikki/` were built the same way. They differ only in the
four changed source files, and the full tool counts were asserted equal
for every sample.

Shortlist-caused drops (the expected tool is in the unshortlisted list but
missing from the shortlist):

| Set | Cases checked | Router before → after | Planner before → after |
|---|---:|---:|---:|
| `tests/fixtures/ai_routing_cases.jsonl` (all splits) | 139 | 5 → **0** | 12 → **0** |
| `nikki/core/intent_examples.py` (held out, verified phrases) | 47 | 0 → **0** | 1 (`top processes`) → **0** |

Mean tool-JSON reduction over the 217 fixture cases:

| | Before (R6) | After |
|---|---:|---:|
| Router: cases narrowed | 141 / 217 | 132 / 217 |
| Router: mean reduction | 42.9% | **39.1%** |
| Planner: cases narrowed | 92 / 217 | 86 / 217 |
| Planner: mean reduction | 32.3% | **18.9%** |

The planner gave back about 13 points of its savings. Most of that is
narrowed lists now filled to 16 tools; the rest is paraphrases now
offered the full list. This is the cost of no longer losing the right
tool. The original R6 report claimed its savings "without weakening tool
accuracy", but it did not measure recall on paraphrases.

| Utterance | Router tools / chars (before → after) | Planner tools / chars (before → after) |
|---|---|---|
| open spotify | 12 / 4,233 → 12 / 4,298 | 7 / 2,482 → 16 / 5,883 |
| turn on dark mode | 12 / 4,416 → 12 / 4,641 | 3 / 1,093 → 16 / 5,695 |
| remember I like tea | 12 / 4,416 → 12 / 4,641 | 3 / 1,157 → 16 / 5,695 |
| what time is it | 40 (full) → 40 (full) | 4 / 2,097 → 16 / 5,695 |
| compare laptop prices online | 12 / 4,641 → 12 / 4,641 | 3 / 1,496 → 16 / 6,131 |
| open notepad, save a note, and add a todo | 12 / 3,527 → 12 / 3,893 | 14 / 4,815 → 16 / 5,828 |
| what is my cpu and battery status | 12 / 4,416 → 12 / 4,641 | 12 → 12 (pre-narrowed) |
| tell me a joke / do it again | full → full | full → full |

Full lists: router 40 tools / 12,793 chars; planner 44–45 tools /
14,051–14,434 chars for these queries.

## 3. Targeted regression tests (15)

`tests/test_phase5_r5_r6_corrections.py`. No earlier list of "the 15
tests" exists in the repository, so this set was rebuilt from the
acceptance criteria. The extra test covers the "required actions silently
dropped" requirement.

| Group | Test | Pre-fix source | Corrected live source |
|---|---|---|---|
| R5 | low: startup deferred; Load now loads with a 1 min hold | FAIL | PASS |
| R5 | balanced: loads on request; connection, timeout and 404 reported honestly | FAIL | PASS |
| R5 | high: startup loads only when it fits (skips on residency or VRAM; already loaded counts as done); forced load always tries | FAIL | PASS |
| R5 | Hub Load now: forced real load, result shown, failure shown and button re-enabled, click returns in < 0.5 s while loading, double-click ignored | FAIL (0 requests sent) | PASS |
| R6 planner | get me into excel → `open_app` | FAIL | PASS |
| R6 planner | tell me at 4 to join the client call → `set_reminder` | FAIL | PASS |
| R6 planner | make sure i remember to pay rent on friday → `set_reminder` | FAIL | PASS |
| R6 planner | pull up file explorer → `open_app` | FAIL | PASS |
| R6 planner | get powerpoint running → `open_app` | FAIL | PASS |
| R6 planner | jot down that the wifi password is on the fridge → `add_note` | FAIL | PASS |
| R6 planner | my laptop is so slow these days → `system_status` | FAIL | PASS |
| R6 planner | hide spotify and bring up notepad → `minimize_window` + `open_app` | FAIL | PASS |
| R6 router | multi-step file job keeps `run_task` (and still narrows) | FAIL | PASS |
| R6 router | multi-step web jobs keep `run_task`; every clause's tool kept in original order | FAIL | PASS |
| Remaining | `decide()` keeps a permitted step the shortlist left out, in the model's order; drops only the invented one | FAIL | PASS |

Totals: R5 **4/4**, R6 planner **8/8**, R6 router **2/2**, remaining
**1/1**: **15/15 on the corrected live source, and 15 of 15 fail on the pre-fix
snapshot (standalone and in full-suite order).** Three of the pre-fix R5 failures are partly API-level (the new
`ok` and `reason` fields). The behavioural failures are the Hub sending
0 requests and the low profile sending `keep_alive: "0"`.

## 4. Full-suite comparison

Method. One `tar` snapshot of the whole working tree was taken at
18:46–18:50, excluding `.git`, `.venv`, `data/`, `.codex-tmp/`, browser
profiles, caches and `.env`. It was extracted twice:

- **A (pre-fix):** the 5 edited files restored from pre-edit copies.
- **B (corrected).**

`diff -r` showed exactly those 5 files differ. Everything else is
identical, including Docker, packaging, slim-build, `datasets/`,
`artifacts/`, `dist/` and `build/`. Two unreadable folders
(`out/windows-cua-dec19/repro`, `/suite`) are missing from both. Both
runs used the same interpreter and the same command:
`pytest --ignore=tests/test_every_intent.py -p no:cacheprovider -o faulthandler_timeout=180 -q --tb=short`.
`nikki` was confirmed to import from each snapshot, not the live tree.
The suite ran 3 times on each side. The regression-test fixture was
tightened between runs (see the note below); the final run is reported.

| Run (final) | Total | Passed | Failed | Errors | Skipped | Time |
|---|---:|---:|---:|---:|---:|---:|
| A: pre-fix | 8,327 | 8,263 | 38 | 0 | 26 | 729 s |
| **B: corrected** | **8,327** | **8,280** | **21** | **0** | **26** | 516 s |
| `test_every_intent.py`, A / B | 548 / 548 | 548 / 548 | 0 / 0 | 0 | 0 | 28.5 / 28.0 s |

| Comparison | Count | Tests |
|---|---:|---|
| Fail in A, pass in B | 17 | the 15 targeted tests, plus 2 `TaskRunner.join` timeouts (see below) |
| **Fail in B, pass in A (new)** | **0** | — |
| Fail in both | 21 | section 5 |

Across the three paired runs, B never failed a test that A passed,
except `test_e2e_live_skydive::test_e2e_offline_skydive_file_shell_package_and_egress`
once (run 2). Rerun alone 5 times each: A failed 1 of 5, B 0 of 5. It
times out on `runner.join(10)` in the file/shell task runner and does not
reach the router or planner. The two extra A-only failures in the final
run are the same flake class: `test_agent_control_skydive::test_undo_last_supports_file_browser_desktop_and_blocks_unsafe`
(`runner.join(5)`) and the same skydive test.

**Against the P5-R12 baseline** (live tree with `.env`; 8,276 tests,
23 failed + 5 errors):

- All 16 Class A/B/C failures are still present.
- The `.env.example` drift test is still present.
- Not present here:
  - the 3 R12-fixed tests;
  - the 2 sandbox junction tests;
  - the Class D TTS flake;
  - the 5 Class E Kokoro teardown errors (the snapshot has no
    `data/models`, so no background download starts).
- New against R12, all present on both A and B: see section 5, items
  5–7.

R12 baseline runs and these runs differ in `.env` and `data/`, so only
A vs B is a like-for-like comparison.

**Note on the regression fixture.** In the first two paired runs,
"get powerpoint running" passed on A in full-suite order. Its pre-fix
drop depends on the MCP tool schemas (`detailed_system_summary` matches
"running"), and an earlier test leaves the MCP singleton without them.
The fixture now gives the planner a fresh, never-started `MCPClient()`
(its real built-in registry), default permissions, and UI automation on
(the owner's configuration). With that, A fails 15/15 in both standalone
and full-suite order, and B passes 15/15.

## 5. Remaining known failures

All 21 fail identically on A and B, so none is caused by this work.

| # | Test(s) | Class | Cause |
|---|---|---|---|
| 1 | `test_conversation_benchmark::test_the_unseen_set_matches_its_frozen_hash` + 7 dialogue-classifier / review / training gate tests | R1 Class A | `unseen_v1.jsonl` CRLF line endings vs pinned SHA-256 |
| 2 | `test_review_workflow::test_v4_dataset_and_legacy_frozen_files_unchanged`, `test_training_pipeline::test_latest_dataset_detection_and_validation` | Class B | Stale expectations (105 rows, latest `v7`; now 274 / `v8`) |
| 3 | `test_dashboard`, `test_preference_recall` ×2, `test_routing_eval` timer ×2, `test_screen_inspector` | Class C | Pre-existing Phase 4 failures |
| 4 | `test_day7_cross_cutting::test_env_example_documents_all_settings_and_ai_first_default` | P5-R10 drift | 13 registered keys missing from `.env.example` (this work adds no setting) |
| 5 | `test_suggestion_flow::{test_nothing_is_proposed_when_nothing_is_due_or_stores_are_missing, test_repeated_dismissals_quiet_a_kind_then_it_may_return}` | Environment | Reads the real `~/Downloads` (39 items now), which triggers a `tidy_offer`. It was in the R1 failures and passed in R12 |
| 6 | `test_network_lookup_permission::test_revoking_drops_the_cached_reading_too` | Snapshot timing | The other tool fixed this test's fixture at 18:49, during the snapshot; the snapshot has the old version. Passes in the live tree |
| 7 | `test_startup_optimization_r13::test_avatar_3d_view_async_init_is_fast_and_does_not_block` | Load-sensitive timing (R13) | 1.6 s Qt stall against a 1.0 s limit under full-suite load; passes when rerun alone |
| — | `test_e2e_live_skydive` offline, `test_agent_control_skydive` undo | Flaky (both sides) | `TaskRunner.join` timeout under load (section 4) |

## 6. Performance and resource measurements

Measured while the full suite was running on the same PC (CPU contention;
treat the timings as upper bounds).

| Measurement | Result |
|---|---|
| `warm(force=True)` return time (load in progress) | **1.1 ms**; the caller never waits |
| 50 concurrent `warm(force=True)` for one model | **1** load request, **1** shared job; +3 threads while loading, **0** after |
| Real Ollama, `/api/ps` (read-only) | 200, no model loaded |
| Real Ollama, warm-up of a model that does not exist | `ok=False`, "the model is not installed in Ollama", 41 ms; nothing loaded or downloaded |
| No Ollama (unused port) | `ok=False`, "Ollama is not running", 2.0 s (Windows connection-refused delay), off the UI thread |
| Router `shortlist_tools`, 217 cases | median 0.74 → 1.49 ms, p95 1.36 → 2.33 ms |
| Planner `tool_definitions`, 217 cases | median 1.02 → 1.54 ms, p95 2.03 → 3.47 ms |
| Startup | No new imports or threads at import time. With AI-first on, every profile starts one background thread. It reads `ollama list` and `/api/ps` (as `router_model()` always did) and loads only if the router fits on the GPU beside what is loaded; otherwise it ends with no load |
| Model downloads | None possible: `/api/generate` loads only installed models |
| GPU settings | Unchanged; startup warm-up reads free VRAM and never changes power or clock settings |

Prompt-size effects are in section 2. The extra shortlist cost (under
1 ms) is small next to a router decision (about 1 s on the GPU).

## 7. Git changes and commit status

Nothing committed or pushed. The tree has a large amount of other
uncommitted work (Phase 3/4/5, conversation, R13 avatar files) that was
not touched. Another tool edited `nikki/api/app.py` during this work; it
was left alone.

| File | Change | Why |
|---|---|---|
| `nikki/core/resources.py` | `warm_router_on_startup = True` for low, balanced and high (3 values) | R5: startup warm-up restored, guarded |
| `nikki/ai/request_router.py` | `WarmJob`, `warm()` rewrite, `warm_hold()`, startup GPU-fit/residency guard (reuses `router_model()`'s `/api/ps` reading), failure reasons; `request_clauses()`, clause evidence gate, pinned catch-alls, pinned scores count; `decide()` validates against permitted tools, logs dropped and capped steps | R5 + R6 |
| `nikki/ai/planner.py` | Catch-all and helper sets, clause evidence gate, rare-word evidence, fill to limit | R6 |
| `nikki/ui/ui_hub_routing.py` | Load now forces the load on a background thread, shows the result, guards repeat clicks and refresh | R5 |
| `tests/test_execution_profile.py` | Policy table expects `warm_router_on_startup is True` (1 line) | Policy change |
| `tests/test_phase5_r5_r6_corrections.py` (new) | The 15 regression tests | Validation |
| `docs/nikki-phase-5/P5_R5_R6_CORRECTIONS_REPORT.md` (new), `PHASE_5_IMPLEMENTATION_ROADMAP.md` (one row) | This report | Deliverable |

Protected files (SHA-256 prefix):

| File | Start (18:30) | End (20:30) |
|---|---|---|
| `.env` | `49ad7bc82657ab339012` | **`8f8a8d67720a53ac1f19`** (modified 19:16:26) |
| `data/secrets.json` | `9758a99ae442fd5bced4` | unchanged |
| `data/permissions.json` | `bbe9f1bb9d7e7140ddda` | unchanged |

**`.env` changed during this work, and not by it.**

- No step of this work writes `.env`. At 19:16 the only thing running
  was the pre-fix suite inside the snapshot, and that snapshot has no
  `.env`: a non-frozen checkout resolves `WRITABLE_ROOT` to its own
  folder.
- Live-tree pytest runs skip `load_dotenv`, and conftest redirects the
  keystore path.
- A Nikki instance took `data/nikki.lock` at 19:12:50 (PID 6452, no
  longer running), and the other tool (Codex) was active.
- The `.env` hash had also already changed from the R12/R13 value
  (`822ba3f2…`) before this work began.

The writer is not identified; please check that `.env` holds what you
expect.

## 8. Outstanding risks

1. **Planner prompt savings fell from 32.3% to 18.9%.** Recall was chosen
   over size. If the planner model's latency on CPU matters, a later task
   could add semantic shortlisting once the MiniLM ability vectors are
   warm (`capabilities.semantic_ready()`), measured against the same
   recall probe.
2. **The evidence gate is lexical.** Recall is 0 misses on 139 fixture
   and 47 held-out phrases, but paraphrases outside both sets can still
   narrow on a weak name match. Filling to the limit in curated order is
   the safety net for common actions; uncommon tools listed late can
   still be cut.
3. **Startup warm-up is on again in every profile (owner may revert).**
   It fires only with AI-first on, and loads only a GPU-picked router
   that does not unload another model. The residency check uses the
   `/api/ps` reading `router_model()` took moments earlier. A model
   loaded in the gap could still be evicted when Ollama is at its
   `OLLAMA_MAX_LOADED_MODELS` limit. The keep-alive and
   `OLLAMA_MAX_LOADED_MODELS` policy is still the owner's decision (audit
   recommendation).
4. **No live model load was measured.** Loading `qwen2.5:7b-instruct`
   on this PC would evict the owner's Gemma and needs approval. Load time
   and VRAM for the router remain unmeasured here.
5. **In-flight warm-ups are not cancelled** by the warm-up scheduler's
   cancel or by app exit (daemon thread, bounded by the 120 s request
   timeout); Ollama then keeps the model for the hold (1–5 min). Same as
   before.
6. **Steps beyond 3 are still capped** in `decide()`; it is now logged,
   not told to the user.
7. Unchanged Phase 5 gates from P5-R12/R13: GPU throttling (timings
   provisional), 4 owner decisions, `.env.example` missing 13 keys, real
   2 / 8 / 16 GB hardware runs, 8-hour soak, post-ready QML spike.

**Phase 5 is not declared complete by this report.** The targeted
regressions pass, every full-suite failure is classified, and no new
regression remains (0 B-only failures on equivalent snapshots). The
P5-R12/R13 gates in risk 7 and the owner decisions are still open. Stopping here; Phase 6 waits
for the owner's explicit approval.
