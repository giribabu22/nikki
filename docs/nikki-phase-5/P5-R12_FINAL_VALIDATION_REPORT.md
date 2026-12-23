# P5-R12: Final Phase 5 Validation & Production Readiness Audit

**Verdict: NOT FULLY CLOSED — Conditional / Release-Gated (owner decisions and validation gaps remain).**

Phase 5's authorized engineering changes pass their focused subsystem, lifecycle, and safety checks, and three Phase 5 test issues uncovered by the full 8,276-test sweep were fixed and re-verified. However, Phase 5 **cannot be declared fully closed** because:

1. Four reserved owner decisions remain open (GPU power state, P5-R8 wake-word package, P5-R7 Lightweight SAPI default, P5-R10 disk/model cleanup).
2. Both live lightweight startup runs on the final source hit a **23.7–33.5 s stall inside `Bubble(worker)`** (between `window_init` at `5.5–5.9 s` and `window_shown` at `29.0–39.2 s`) and peaked at **845–889 MB RSS** (`1.41–1.48 GB` private bytes) during voice warm-up.
3. Real 2 GB, 8 GB, and 16 GB constrained-hardware / VM runs, an unthrottled GPU baseline, live multilingual STT/TTS WER benchmarks, and an 8-hour soak test have not been executed.
4. P5-R10's 11 newly registered settings are not yet documented in `.env.example` (expanding a pre-existing failure to 13 missing keys), and 22 pre-existing test failures plus 5 teardown HTTP-guard errors (leaked Kokoro download thread) remain in the full suite.

No packages were installed or uninstalled, no models were downloaded or deleted, no GPU/SAPI/wake-word settings were changed, no secrets/`.env`/saved settings/memories were modified, and nothing was committed or pushed.

### Integrity checks

SHA-256 hashes of `.env`, `data/secrets.json`, and `data/permissions.json` matched before and after all runs:

- `.env`: `822BA3F29739A4F09F87559FF9E1098104A77EA485CCA98C1F7035FF...` (unchanged)
- `data/secrets.json`: `9758A99AE442FD5BCED4E7F859F0B95F9659DB1D34B37BC52CC13873...` (unchanged)
- `data/permissions.json`: `BBE9F1BB9D7E7140DDDA284B89B916F70CDF60AF360720965E4291D6...` (unchanged)

Both live runs also recorded `safety.env_unchanged: true`, `safety.data_unchanged: true`, `safety.app_wrote_isolated_env: false`, and `safety.scratch: "removed"`.

---

## 1. Test execution totals

| Run | Command / Scope | Total | Passed | Failed | Errors | Skipped | Duration | Artifact |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Full suite (excluding `test_every_intent.py`) | `pytest --ignore=tests/test_every_intent.py --junitxml=artifacts/perf/p5r12-full-suite.xml -q --tb=short` | **8,276** | **8,221** | **23** | **5** | **27** | 4,603.18 s (1h 17m) | `artifacts/perf/p5r12-full-suite.xml` |
| Intent suite (separate) | `pytest tests/test_every_intent.py --junitxml=artifacts/perf/p5r12-every-intent.xml -q --tb=short` | **548** | **548** | **0** | **0** | **0** | 18.36 s | `artifacts/perf/p5r12-every-intent.xml` |
| Post-fix targeted rerun (4 files) | `test_languages.py`, `test_next_level_upgrades.py`, `test_llm.py`, `test_tts_lazy_import.py` | **104** | **104** | **0** | **0** | **0** | 33 s | inline log |
| Junction tests outside sandbox | `test_perf_baseline.py` (2 junction tests) | **2** | **2** | **0** | **0** | **0** | 3.38 s | inline log |

Baseline comparison vs. P5-R1 (`8,027` tests: `7,972` passed, `24` failed, `5` errors, `26` skipped): **+249 net tests** added since R1.

### Quality checks

- **`ruff check nikki tests scripts`:** exit **1** — **2 pre-existing `F811` errors** in unmodified `nikki/agent/computer_use_agent.py` (lines 84 and 597, redefining imported `config` from line 39). **0 errors in any Phase 5 file.** (`ruff check .` also hits permission errors in `.codex-tmp/` and duplicates the same 2 hits in `.codex-tmp/p5r2-eager-control/`.)
- **`ruff check` on the 3 test files edited in P5-R12:** `All checks passed!`
- **`git diff --check`:** exit **0** (LF→CRLF warnings only on previously modified files).

---

## 2. Failed, errored, and skipped tests

### 2.1 Confirmed Phase 5 test regressions / issues (fixed and re-verified)

| Exact test | Classification | Root cause | Resolution & rerun |
|---|---|---|---|
| `tests/test_languages.py::test_the_hub_saves_the_languages_she_listens_for` | **New — Phase 5 (P5-R4 / F06)** | Lazy Hub tabs: `_stt_language_combo` lives on AI Brain tab (index 2), which the test never opened. | Added `win.tabs.setCurrentIndex(2)` matching P5-R4's pattern across 11 other Hub test files. **PASSED** in rerun. |
| `tests/test_next_level_upgrades.py::test_app_window_next_level_controls` | **New — Phase 5 (P5-R4 / F06)** | Lazy Hub tabs: `_llm_backend_combo` / `_embed_status_lbl` live on tab 2 and `_user_name_input` lives on tab 3. | Added `win.tabs.setCurrentIndex(2)` and `win.tabs.setCurrentIndex(3)`. **PASSED** in rerun. |
| `tests/test_llm.py::test_chat_stream_timeout_tuple_connect_timeout_and_shared_deadline` | **New — Phase 5 (P5-R3 / F14) flaky test** | Unmocked `time.monotonic()` ticked by `9e-13 s` between deadline start and tuple clamp, producing `(0.5, 19.99999999999909) != (0.5, 20.0)` under full-suite load. | Froze `llm.time.monotonic` to `100.0` in the first assertion block (matching the second half). **PASSED** in rerun. |

### 2.2 Sandbox-only environment failures (verified passing outside sandbox)

| Exact test | Classification | Root cause | Verification |
|---|---|---|---|
| `tests/test_perf_baseline.py::test_the_tree_copy_isolates_env_and_data_and_cleans_up_safely` | Environment (sandbox) | Windows sandbox blocks `cmd /c mklink /J` (`OSError: could not link models: Access is denied.`). | **PASSED** outside sandbox (2/2 in 3.38 s). |
| `tests/test_perf_baseline.py::test_sweeping_a_stale_tree_keeps_the_linked_models` | Environment (sandbox) | Same `mklink /J` sandbox restriction. | **PASSED** outside sandbox (2/2 in 3.38 s). |

### 2.3 Phase 5 doc/test drift left untouched (strict `.env` safety boundary)

| Exact test | Classification | Root cause | Notes |
|---|---|---|---|
| `tests/test_day7_cross_cutting.py::test_env_example_documents_all_settings_and_ai_first_default` | Pre-existing **expanded by P5-R10** | Missing **13** registered keys from `.env.example`: 2 pre-existing unrelated (`NIKKI_DIALOGUE_CLASSIFIER`, `NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT`) + **11 added by P5-R10** (`NIKKI_LLM_TURN_DEADLINE_S`, `NIKKI_PLANNER_SHORTLIST`, `NIKKI_PLANNER_SHORTLIST_LIMIT`, `NIKKI_ROUTER_KEEP_ALIVE`, `NIKKI_ROUTER_NUM_CTX`, `NIKKI_ROUTER_SHORTLIST`, `NIKKI_ROUTER_SHORTLIST_LIMIT`, `NIKKI_STT_CPU_THREADS`, `NIKKI_STT_IDLE_UNLOAD_S`, `NIKKI_TTS_CPU_THREADS`, `NIKKI_TTS_IDLE_UNLOAD_S`). | Not edited during P5-R12 to respect the strictest reading of the no-env-modification rule; owner/follow-up should sync `.env.example`. |

### 2.4 Pre-existing failures (unchanged from P5-R1 / Phase 4)

| Count | Exact test(s) | Class (R1) | Likely root cause |
|---:|---|---|---|
| 8 | `test_conversation_benchmark::test_the_unseen_set_matches_its_frozen_hash`; `test_dialogue_classifier_scaffold::{test_h2_short_exact_leak_caught_only_when_context_matches, test_h4_human_approved_requires_history_and_native_role}`; `test_dialogue_classifier_shadow::test_v6_fixes_ev04_holds_out_reconfirm_and_preserves_v5`; `test_dialogue_classifier_train::{test_v5_gate_ready_and_v4_remains_locked_and_untouched, test_train_save_load_determinism_and_tamper_detection}`; `test_review_workflow::test_m5_gate_catches_reviewer_role_timestamp_and_utterance_mismatch`; `test_training_pipeline::test_duplicate_run_trigger_guard_and_delta_threshold` | Class A | `tests/fixtures/conversation_benchmark/unseen_v1.jsonl` CRLF line endings mismatch pinned SHA-256 hash (`500d204f...` vs `f8240ab5...`), locking training gates. |
| 2 | `test_review_workflow::test_v4_dataset_and_legacy_frozen_files_unchanged`; `test_training_pipeline::test_latest_dataset_detection_and_validation` | Class B | Stale assertions (expects 105 rows got 274; expects latest `v7` got `v8`). |
| 6 | `test_dashboard::test_dashboard_model_has_three_tabs_and_the_suggestion_record`; `test_preference_recall::test_short_answer_preference_shapes_the_chat_prompt[sqlite\|json]`; `test_routing_eval::{test_timer_sets_a_reminder_and_says_how_long, test_short_timer_is_spoken_in_seconds}`; `test_screen_inspector::test_screen_inspection_structured_elements_and_redaction` | Class C | Pre-existing Phase 4 baseline failures. Note: `test_suggestion_flow` (×2 in R1) passed this run. |
| 1 | `test_tts_lazy_import::test_a_voice_stack_that_fails_to_import_releases_queued_lines` | Class D | Timing flake under full-suite CPU load. **PASSED** on rerun. |

### 2.5 Teardown errors (5 — all pre-existing Class E)

All 5 errors are teardown assertions from the `conftest` HTTP guard reporting a leaked background Kokoro download request (`get https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx`):

- `tests/test_agent_follow_ups.py::test_research_something_instead_drops_the_current_task`
- `tests/test_agent_idle_close.py::test_browser_the_user_is_using_stays_open`
- `tests/test_agent_injection.py::test_page_text_cannot_fake_a_tool_call_or_close_its_wrapper`
- `tests/test_agent_injection.py::test_an_approved_send_button_still_sends`
- `tests/test_agent_research.py::test_report_prompt_numbers_the_summaries`

(Because the download runs on a background thread leaked by an earlier voice test, the exact victim tests shift from run to run — same Class E root cause documented in P5-R1 §14.1.)

### 2.6 Skipped / xfailed tests (27 total)

- **3 `pytest.xfail`:** `test_conversation_regression_v3::test_topic_single_turn_lowercase_cue_gap`, `test_conversation_regression_v3::test_verified_simple_commands_still_match_registry[ci-v3-0130]`, `test_registry_contract::test_external_server_cannot_take_over_a_trusted_tool_name` (P4-R5 MCP identity follow-up).
- **6 `test_e2e_live_skydive`:** gated on `NIKKI_LIVE_E2E=1` / `NIKKI_LIVE_LLM=1`.
- **16 `test_ui_live`:** gated on `NIKKI_UI_LIVE_TESTS=1`.
- **1 `test_listening::test_real_registration_press_and_conflict`:** `Ctrl+Alt+Shift+F24` taken by another app.
- **1 `test_office_server::test_office_allowed_folders_and_symlink_blocking`:** Windows symlink privilege / developer mode not enabled.

---

## 3. Subsystem validation results

| Task / Area | Result | Evidence |
|---|---|---|
| **Startup & shutdown (`WarmupScheduler`, `local_brain`, lazy Hub)** | **Pass (with live stall caveat below)** | `WarmupScheduler` idempotent (`True`/`False`), sequential (`["s1", "s2"]`, `s3` skipped), cancellation prevented `c2`. `local_brain.start_in_background()` returned `False` cleanly in `cloud` mode and `stop()` succeeded. `NikkiAppWindow()` built in **1,722.1 ms** with all 4 tabs (`0..3`) unbuilt `LazyPage` shells; opening tabs took **104.7 / 567.6 / 88.2 / 83.2 ms**. |
| **Voice lifecycle (`tts`, `stt`, offline Kokoro)** | **Pass** | `faster_whisper` not loaded on import; `kokoro_voice` module imported (lightweight, no ONNX model loaded; RSS `48.72 MB`). Profile matrix verified (`low`: 2 threads, 300 s unload, `prewarm=False`; `balanced`: 4 threads, 1200/900 s, `prewarm=True`; `high`: 4 threads, 0 s, `prewarm=True`). Active-use guard refused `unload_kokoro(force=True)` and `unload_whisper(force=True)`! Safe idle unload released **489.14 MB** (`572.55 → 83.41 MB`). |
| **Router & planner shortlisting (F02)** | **Pass** | Router (40 tools, 12,793 chars): 7 specific utterances reduced to **12 tools (4,205–4,577 chars, −64.2% to −67.1%)**; ambiguous/follow-up (`what time is it`, `tell me a joke`, `do it again` w/ context) fell back to all **40 tools**. Kill switch OK, byte-stable OK, dict identity OK. Planner: 7 specific queries reduced **−31.5% to −91.0%**; empty & no-match (`xyzzy qqqqqqq`) fell back to all **49 tools**. Every shortlist was strictly a subset of `_permitted()`, byte-stable. |
| **Camera discovery cache & cleanup (F16)** | **Pass** | `DEFAULT_CAMERA_CACHE_TTL_S = 60.0`. 5 concurrent threads coalesced to **1** probe; subsequent hit & narrower `max_index=1` caused **0** extra probes; caller mutation isolated; empty list `[]` cached (1 probe for 2 calls); permission revoked returned `[]`; `_safe_release()` called cleanly. |
| **HTTP connection pooling (F15 primitive)** | **Pass (not yet wired to call sites)** | Ephemeral `127.0.0.1` loopback (50 reqs): fresh `requests.get()` median **5.934 ms** (mean `9.169 ms`, p95 `21.839 ms`) vs `http_pool.get_session()` median **3.387 ms** (mean `3.455 ms`, p95 `4.812 ms`) — **1.75× faster median, 4.54× faster p95**. LRU cap (`max_sessions=3` with 4 keys) kept size `3`; 16 concurrent threads returned `0` errors; `close_all()` closed `4` and left size `0`. Note: `http_pool` currently has **0 callers** inside `nikki/`. |
| **1080p OCR stdin transport (F04)** | **Pass** | Synthetic 1920×1080 Arial-32px image (12 lines): **`1,405.7 ms`**, **626 chars**, **all 12 lines recovered** (no `WinError 206`; minor OCR glyph substitution `OK`→`0K`). Earlier 10px default bitmap font test produced garbled small glyphs as expected. |
| **Phase 5 settings registration** | **Pass** | All 11 new Phase 5 keys confirmed registered in `nikki/core/settings.py`. |

---

## 4. Performance and memory measurements

### 4.1 Fresh import stage (`artifacts/perf/p5r12_imports.json`, 3 runs, warm cache)

System state: `ram_available_gb: 8.3`, Ollama stopped, GPU idle at P3 / 1,890 MHz (`sw_power_cap` + `sw_thermal` active — `gpu_verdict: unverified / provisional`).

| Metric | P5-R2 eager control | P5-R4 lazy MCP+audio | **P5-R12 final** |
|---|---:|---:|---:|
| Heavy modules loaded (of 13) | `mcp`, `uvicorn`, `sounddevice` | **0 / 13** | **0 / 13** |
| Imported modules (median) | 1,223 | 832 | **832** |
| Import-stage RSS (median) | 155.496 MiB | 106.402 MiB | **106.469 MiB** |
| Total import duration (median / min) | 4.862 s | 1.330 s (4.3 GB free) | **2.899 s / 2.786 s** |
| `importtime`: `mcp` / `mcp_types` / `sounddevice` | 1.897 s / 0.524 s / 0.186 s | 0.000 s | **0.0 s / 0.0 s / 0.0 s** |
| `importtime`: `numpy` (transitive via `tts.py`) | — | 0.245 s | **0.435 s** |
| `importtime`: `requests` / `tts` / `commands` | — | — | **0.575 s / 0.583 s / 0.702 s** |

### 4.2 Offline Kokoro voice lifecycle (`artifacts/perf/p5r12_voice_benchmark.json`)

Measured offline (`HF_HUB_OFFLINE=1`) against local `data/models/kokoro` (325.5 MB ONNX + 28.2 MB voices), `balanced` profile (4 CPU threads):

| Step | Time | RSS | Delta |
|---|---:|---:|---:|
| Process start | — | 19.21 MB | — |
| After `tts` + `stt` import | — | 48.72 MB | +29.51 MB |
| Load Kokoro model | **4,484.3 ms** | **458.34 MB** | **+409.36 MB** |
| Cold synthesis (`2.987 s` audio) | **2,683.8 ms** (RTF **0.898**) | — | — |
| Warm synthesis (`2.987 s` audio) | **2,880.1 ms** (RTF **0.964**) | **572.55 MB** | +114.21 MB |
| After `unload_kokoro(idle_s=0.0)` + GC | — | **83.41 MB** | **−489.14 MB (85.4% released)** |

### 4.3 Offscreen Hub lazy-tab memory (`artifacts/perf/p5r12_part2_checks.json`)

| Step | RSS | Delta |
|---|---:|---:|
| Before `NikkiAppWindow()` | 94.43 MB | — |
| After Hub shell (`tabs 0..3` unbuilt) | 133.14 MB | +38.71 MB |
| After opening tabs `0..3` | 163.16 MB | +30.02 MB |
| After `win.close()` | 163.17 MB | +0.01 MB (Qt retains allocations) |

### 4.4 Live lightweight startup runs (final source — **provisional**)

| Metric | P5-R2 earlier light median | P5-R12 Run 1 (`p5r12_live_light.json`) | P5-R12 Run 2 sampled (`p5r12_live_light_sampled.json`) |
|---|---:|---:|---:|
| `window_init_s` | — | 5.925 s | 5.490 s |
| `window_shown_s` | — | **39.163 s** | **28.990 s** |
| `ready_s` | 7.0 s | **39.211 s** | **29.045 s** |
| `first_speech_s` | — | 42.301 s | 31.231 s |
| Biggest startup UI stall (`ui_lag.spikes`) | — | **33.488 s** (at 39.662 s) | **23.713 s** (at 29.457 s) |
| Post-ready Qt lag (`p95` / `max`) | — | **0.001 s / 0.001 s** | **0.003 s / 0.003 s** |
| `mcp_loaded_by_ready` / `during_run` | (predated Hub fix) | **0 / 0** | **0 / 0** |
| `main_thread_health_probe_s` | 0.0 s | — | **0.0 s** (0 samples) |
| `sounddevice` loaded | startup | — | **t = 33.059 s** (`nikki-tts-play`) |
| Peak main RSS / private MB | 759 MB idle mean | **845.289 MB** / 1,414.9 MB | **889.305 MB** / 1,480.4 MB |
| Idle threads max | — | 52 | 58 |
| VRAM used (peak) | 0 MiB | 0.0 MiB | 0.0 MiB |
| `exit_code` | killed at end | `null` (stopped at 45 s) | **`0`** (exited cleanly at ~40 s) |

**Critical finding:** Both live lightweight runs reproduced a **23.7–33.5 s stall inside `Bubble(worker)`** (`nikki/ui/bubble.py:2079–2081`), starving the 0.2 s Python stack sampler to only 24 samples over 29 s (likely native C/Qt/audio/window init holding the GIL or OS contention; `sys_cpu` was 35–62%). Also, `private_mb` jumped from `59.6 MB` at `t=2 s` to `698.0 MB` at `t=3 s`, and voice warm-up pushed peak RSS to **845–889 MB** (`1.41–1.48 GB` private bytes) because the lightweight profile did not switch TTS from Kokoro to Windows SAPI. This needs profiling before declaring startup performance production-ready.

### 4.5 Read-only disk inventory (`artifacts/perf/p5r12_inventory.json`)

Matches P5-R10 verbatim (nothing deleted): `ollama_models` **30,987.40 MB** (79 files), `huggingface_hub` **3,342.84 MB** (57 files), `playwright_browsers` **3,323.17 MB** (2,575 files), `.venv` **2,375.31 MB** (41,818 files), `nikki_models` (`kokoro` included — do not double-count) **337.36 MB** (2 files).

---

## 5. Hardware compatibility assessment (2 GB, 8 GB, 16 GB)

> **Important:** Only the **31.7 GB development host** (`high` profile) was measured on real hardware. The 2 GB, 8 GB, and 16 GB rows below are **simulated `ExecutionProfile` policy evaluations** (`resources.execution_profile_for(...)`), **not** real constrained-hardware or VM measurements.

| Target RAM | Source | Policy selected | `low_memory` | `max_loaded_models` | `router_num_ctx` | `router_keep_alive` | `allow_cpu_router` | Compatibility verdict |
|---|---|---|---|---:|---:|---|---|---|
| **2 GB** (no GPU) | **Simulated** (`2.0 GB / 0.8 GB free`) | `low` | `True` | 1 | 6,144 | `"0"` | `False` | **UNPROVEN — Likely tight/exceeded with Kokoro.** Peak private bytes in our lightweight run reached **1.41–1.48 GB** (845–889 MB RSS) even without an LLM. Likely viable only with Windows SAPI TTS (~37 MB), `tiny.en`/`base.en` Whisper or cloud STT, and local AI off. **Requires real 2–4 GB VM verification.** |
| **8 GB** (no GPU / 8 GB GPU) | **Simulated** (`8.0 GB / 3.0 GB free`) | `low` | `True` | 1 | 6,144 | `"0"` | `False` | **Policy-ready, hardware unverified.** Single-model residency and CPU-router blocking protect RAM. Full app + Kokoro (~850 MB RSS) leaves headroom for OS and 1 small model, but CPU-only router (`qwen2.5:1.5b` ~2.1 GB RSS in R1) is properly skipped. |
| **10 GB** (no GPU) | **Simulated** (`10.0 GB / 5.0 GB free`) | `balanced` | `False` | 1 | 8,192 | `"3m"` | `True` | **Policy consistent** (F13 threshold conflict resolved). Hardware unverified. |
| **16 GB** (no GPU / 8 GB GPU) | **Simulated** (`16.0 GB / 8.0 GB free`) | `balanced` | `False` | 1 | 8,192 | `"3m"` | `True` | **Policy-ready, hardware unverified.** Downgrades cleanly to `low` under free-RAM pressure (`1.5 GB free` simulated → `low`, `allow_cpu_router=False`). |
| **31.7 GB + RTX 4060 8 GB** | **Actual host** (measured; `sw_power_cap`+`sw_thermal` active) | `high` | `False` | 1 | 8,192 | `"5m"` | `True` | **Measured (GPU provisional).** Idle GPU clocks 1,890 MHz / P3 at `reasons_mask: 36`. Unthrottled GPU throughput not yet verified. |

---

## 6. Known limitations & engineering follow-ups

1. **Live `Bubble(worker)` 23.7–33.5 s startup stall** (new live observation in P5-R12; needs native/C-level or Defender/Qt profiling to isolate).
2. **GPU throttling persists:** `nvidia-smi` reports `SW Power Cap` + `SW Thermal Slowdown` (`reasons_mask: 36`, P3 / 1,890 MHz idle). All GPU timings remain **provisional**.
3. **`.env.example` drift:** 11 P5-R10 settings + 2 unrelated `NIKKI_DIALOGUE_CLASSIFIER*` settings are undocumented in `.env.example`.
4. **Unwired HTTP pool (F15):** `nikki/core/http_pool.py` is tested and delivers `1.75×` median loopback speedup, but has `0` callers in `nikki/` yet (`llm.py`, `local_brain.py`, `request_router.py`, `ollama_manager.py`).
5. **Direct `kokoro_voice.load()` thread cap:** `nikki/interaction/kokoro_voice.py` lacks `intra_op_num_threads` capping outside `tts._load_kokoro()`.
6. **Optional extras split (F17):** `pyproject.toml` core dependencies still bundle heavy packages (`opencv-contrib-python`, `playwright`, `mcp`, `fastapi`, `uvicorn`, etc.).
7. **Other deferred code follow-ups:** `ui_hub_shell._add_menu_pages()` eager insert (safely re-parented today), `llm.chat_stream()` generator thread-local deadline scoping, `request_router._note_prompt_tokens()` `bool` check, and F12 hook/repaint consolidation.
8. **Pre-existing codebase debt:** 2 Ruff `F811` errors in `nikki/agent/computer_use_agent.py`; 5 Class E teardown errors from leaked Kokoro download thread; 16 pre-existing test failures (Classes A/B/C); historical native faults noted in R1 (`0xC0000005`, `0x8001010d`, `0xC0000374`).
9. **Unexecuted live checks:** 8-hour memory/thread soak test, live multilingual STT/TTS accuracy (Telugu/Hindi/English WER & first-audio), live `scripts/router_eval.py` with Ollama, and real 2 GB / 8 GB / 16 GB hardware runs.

---

## 7. Outstanding owner decisions

1. **GPU power state** — keep Balanced plan / current settings (all GPU timings remain provisional) or adjust power/thermal state and re-benchmark under load.
2. **Wake-word package (P5-R8 / F09)** — choose `openWakeWord`, `sherpa-onnx`, or an interim existing Whisper gate before adding dependencies or models.
3. **Lightweight TTS default (P5-R7)** — keep Kokoro or switch `low` profile default to Windows SAPI (~37 MB vs. ~409–573 MB RSS measured here).
4. **Disk/model cleanup (P5-R10 / F18)** — review the read-only inventory (~31.0 GB Ollama, ~3.3 GB HF, ~3.3 GB Playwright, ~2.4 GB venv, ~0.34 GB Nikki models) and explicitly approve any deletion list.

---

## 8. Final Phase 5 readiness verdict

**Phase 5 status: NOT FULLY CLOSED (Implementation Complete / Validation & Owner-Decision Gated).**

- **Core engineering quality:** **Strong.** All 13 tracked heavy imports stay `0` at startup, MCP stays `0` through the entire live lightweight run, `sounddevice` defers to first playback thread, `local_brain` health probe never touches the main thread, router/planner shortlisting cuts prompt sizes 31–91% with safe fallbacks and strict `_permitted()` enforcement, camera cache coalesces and releases cleanly, 1080p OCR stdin recovers 12/12 lines, HTTP pool gives `1.75×` median / `4.54×` p95 speedup, and offline Kokoro unload releases **489.14 MB (85.4%)** safely without mid-synthesis interruption.
- **Closure blockers before marking Phase 5 closed:**
  1. Investigate the reproducible **23.7–33.5 s `Bubble(worker)` startup stall** observed in both final-source live lightweight runs.
  2. Resolve the **4 reserved owner decisions** above.
  3. Complete **real constrained-hardware validation** (especially 2 GB / 4 GB VM with SAPI if approved) and an **unthrottled GPU baseline**.
  4. Sync `.env.example` with the 11 registered P5-R10 settings (and resolve or explicitly waive pre-existing Class A/B/C/E failures and the F15/F17/F12 follow-ups).

**Stopping after P5-R12 as instructed. Phase 6 has not been started.**
