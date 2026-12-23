# P5-R2: Harness, lazy MCP and background health checks

P5-R2 implementation and focused validation are complete. P5-R3 has not started
and requires the owner's explicit approval. Phase 5 remains open.

Two assistants worked on R2 in the same working tree. Claude Code wrote the
implementation, harness, tests and the earlier live measurements. Codex then
reviewed and hardened them (lifecycle revision checks, spawn-failure cleanup,
harness validation and private-bytes reporting) and ran a fresh import control.
Claude Code finished with harness stale-tree handling, a final-source Hub status
probe and the full regression suite. This report covers the combined result.
Unrelated uncommitted work was preserved. Nothing was committed. R1 was
reviewed, not repeated.

## Results

| Measure | Before | After | Evidence |
|---|---:|---:|---|
| Start-up import stage (fresh control, owner's app loaded) | 4.86 s | 2.53 s (−48%) | Same source, only the MCP initializer differs |
| Start-up import stage (earlier same-session A/B) | 2.55 s | 1.61 s (−37%) | `p5r2_imports_{before,after}.json` |
| Modules imported by start-up | 1,223 | 837 | Both A/Bs |
| Import-stage RSS | 155–157 MiB | 112–114 MiB (−43 MiB) | Both A/Bs |
| Main-thread health probe during start-up | 0.9–1.0 s | 0 samples | 0.1 s stack sampling |
| Hub status row (final source) | 1.88 s, +43 MiB, loads SDK | 0.15 ms, +0 MiB | Final-source probe |
| Full settings: window shown | 19.3 s | 13.8 s | Earlier live, median of 3 |
| Full settings: ready | 35.1 s | 32.9 s | Earlier live, median of 3 |
| Lightweight: ready | 11.8 s | 7.0 s (−40%) | Earlier live, median of 3 |
| Lightweight: main idle RSS / USS | 828 / 726 MiB | 759 / 660 MiB | Earlier live, median of 3 |
| Full settings: main idle RSS | 1,048 MiB | 1,056 MiB | No improvement claimed |
| Idle CPU (full / lightweight) | 4.8% / 2.6% | 5.8% / 2.1% | Within noise; no claim |
| Full settings: local brain ready † | 24.7 s | 28.2 s | Later under contention; GPU provisional |

† GPU-dependent and provisional: the GPU was throttled (P8, 210 MHz,
software power cap and thermal) or unverified in every run.

The earlier live "after" runs predate the final Hub status change, so the full
profile still loaded the SDK at about 21 s on a background thread there. The
final source no longer does (probe above), but no live run of the final source
was possible: see the comparison report.

See [the remaining roadmap](PHASE_5_IMPLEMENTATION_ROADMAP.md) and
[the measurement comparison](P5-R2_PERFORMANCE_COMPARISON.md).

## Changes

| File | Result |
|---|---|
| `scripts/perf_baseline.py` | Permanent `imports`, `gpu`, `live`, `merge`, `compare` modes and JSON artifacts. Rejects invalid sample counts/intervals, mixed-profile merges and failed import subprocesses. Cleans isolated trees after failed live launches. Reports Windows private bytes separately from USS. Records an owner for each scratch tree and sweeps trees left by a killed run without following the models link. Treats a harness-launched app as a running Nikki. |
| `nikki/core/mcp/__init__.py` | Same 12 public exports, loaded on first access. Config/security imports no longer require the SDK. Failed imports remain retryable. |
| `nikki/ui/ui_hub_runtime.py` | Status inspection uses configuration until a client exists, then live client status. Opening the status section no longer instantiates MCP. |
| `nikki/ai/local_brain.py` | One starter per generation; serialized starts, cancellation before spawn, lifecycle revision checks and failure retry. Stop clears readiness; stale health responses cannot revive a stopped generation. Failed spawn closes the log. |
| `nikki/main.py`, `nikki/ui/ui_app_window.py` | Startup and Hub start button call `start_in_background()`. Synchronous `start()` remains available to existing callers. |
| `tests/test_mcp_lazy_import.py`, `tests/test_local_brain_background_start.py`, `tests/test_perf_baseline.py` | Regression coverage for API identity, absent SDK, first use, Qt responsiveness, races, failures, profile/device wiring, isolation and measurement analysis. |

`start_in_background()` returning true means the request was accepted, not that
the model is ready. `ready()` remains nonblocking. The worker preserves the
existing probe timeout, requirement checks and backend selection. Cloud-only
mode starts no worker. Generation and lifecycle revision checks prevent a
completed probe from overwriting a stop or a newer operation.

The single health watcher remains a process-lifetime daemon; after stop it
waits without HTTP probes. Background-worker consolidation belongs to R9.

## Harness usage and boundaries

```powershell
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py imports --runs 3 --label after-r2
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py gpu
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py compare BEFORE.json AFTER.json --out comparison.md
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py merge RUN1.json RUN2.json --out merged.json
```

`live` supports `--profile user|lightweight`, duration/idle windows, optional
main-thread stack sampling and process-only settings overrides. It refuses
while Nikki or its standard ports are in use. This completion pass did not
run live models, microphones, cameras or desktop automation.

Imports run in fresh interpreters against a temporary source copy. Live runs
also copy settings with secret-looking keys removed and use scratch data and
startup markers. A boot guard checks the package, writable root, data directory
and environment-file path. The parent harness never imports Nikki, and normal
application startup has no performance instrumentation.

Measurements cover import stages, window/ready/model-ready milestones, sampled
CPU/RSS/USS/private bytes/threads, event-loop lag, GPU state, Ollama residency
and idle cost. USS means unique resident memory, not Windows private commit.
GPU timings stay provisional until unthrottled operation is observed under load.

**Live limitations:** a source copy is not an OS sandbox. Installed model
directories are linked, and Ollama/model caches remain shared. Existing app
startup may load or download models; `HF_HUB_OFFLINE=1` alone does not stop
every download mechanism. Inspect installed models and startup settings before
an authorized live run; do not use it to download models or change owner
settings. Real environment/data fingerprints detect changes but exclude models
and do not prevent writes. Cleanup kills the benchmark tree rather than testing
graceful shutdown. Concurrent Ollama clients make model-unload attribution
ambiguous. These limitations are why this pass uses isolated import probes and
mocked lifecycle tests, with earlier live measurements explicitly labelled.

Standalone OCR/model/STT/TTS/LLM benchmarks are assigned to R3/R5/R6/R7 in the
roadmap. R2 supplies the startup/resource foundation, not every Phase 5 metric.

## Validation

The expanded regression run passed **172 tests, zero failures/errors** across
the three R2 files, `test_local_brain`, existing MCP framework/security/lifecycle
files, `test_phase2_lifecycle`, `test_hub_audit_and_runtime`, `test_hub_low_ram`,
`test_hub_shell`, and `test_ui_agent_mcp_settings`.

Evidence: `artifacts/perf/p5r2-final-tests.xml`. The initial review run passed
136 tests before the added race/validation coverage. Additional final harness,
startup and resource results and Ruff verification are in the comparison.

All six `low|balanced|high` × `cpu|gpu` launch combinations are tested with a
fake process. This proves wiring, not model speed or memory fit. The Qt test
checks that a timer fires while the worker's health probe is blocked.

### Full suite

From 13:03 another tool kept changing application files in this working tree
for later tasks (see the note at the end), so the full suite was run twice:

| Run | Tests | Passed | Failed | Errors | Skipped | Time |
|---|---:|---:|---:|---:|---:|---:|
| R1 baseline (2026-12-23, before R2) | 8,027 | 7,972 | 24 | 5 | 26 | 1,372 s |
| Live working tree, 13:02–13:12, while the other edits landed | 8,103 | 8,056 | 21 | 0 | 26 | 600 s |
| R2-only snapshot (source as of 12:49), 13:34–13:56 | 7,878 | 7,824 | 23 | 5 | 26 | 1,324 s |
| `test_every_intent.py` alone, R2-only snapshot | 548 | 548 | 0 | 0 | 0 | 20 s |

The R2-only snapshot is the 12:49 source with the lazy MCP initializer, plus the
current tests. Twenty-five test files written or changed for the later tasks
were left out because they test code the snapshot does not have. All R2 files
(`local_brain`, `main`, `ui_app_window`, `ui_hub_runtime`, the MCP initializer)
match the final R2 state.

Failures on the R2-only snapshot, by R1 §14.1 class:

| Class | Count | Notes |
|---|---:|---|
| A: CRLF `unseen_v1.jsonl` hash / training gate | 8 | Same IDs as R1 |
| B: stale dataset assertions | 2 | Same IDs as R1 |
| C: failed on the Phase 4 baseline | 10 | `day7` env_example not run (file excluded) |
| D: timing | 3 | `tts_lazy_import` as in R1; two `test_nuace` adaptive-goal runs timed out under load and pass alone (34/34, twice) |
| E: leaked Kokoro download (errors) | 5 | Conftest HTTP guard; the test it hits varies |

No failure is attributable to R2. The live-tree run's 21 failures are 19 known
(A 8, B 2, C 9) plus two new ones:

- `test_settings::test_every_setting_the_code_reads_is_registered`: the later
  tasks read `NIKKI_LLM_TURN_DEADLINE_S` and `NIKKI_ROUTER_NUM_CTX` without
  registering them. It passes on the R2-only snapshot.
- `test_the_ui_event_loop_keeps_running_while_the_probe_blocks` (R2): its 20 ms
  timer never fired inside `QEventLoop.exec()`. It did not reproduce in two
  reruns in the same order with an event-loop watcher. A
  `QCoreApplication.exit()` while no loop runs makes every later `exec()` return
  −1, but nothing was found calling it. The test now pumps events directly while
  the probe is blocked. It checks the same property, passed 5 of 5 alone and
  passed in the snapshot suite.

After the later edits, `test_next_level_upgrades::test_app_window_next_level_controls`,
`test_languages` (Hub save) and `test_hub_skydive_sections` also fail in the
live tree; they pass on the R2-only snapshot. The R2-relevant set (52 files
touching MCP, the local brain, the gateway, `main` or the Hub runtime, 1,123
tests) passed apart from the first of these.

Ruff passes on every R2 file.

## Not part of P5-R2

Between 13:03 and 13:34 another tool in this tree implemented work it labelled
P5-R3 to P5-R6 (`P5-R3_IMPLEMENTATION_REPORT.md` to
`P5-R6_IMPLEMENTATION_REPORT.md`, roadmap entries marked complete). It changed
`llm.py`, `request_router.py`, `ocr.py`, `main.py`, `bubble.py`,
`ui_app_window.py`, `planner.py`, `router.py`, `resources.py`,
`ollama_manager.py`, `audio_level.py` and added `warmup_scheduler.py`. None of it
was authorized, reviewed or measured here, and nothing in this report covers
it. It is uncommitted. Its `main.py` and `ui_app_window.py` edits sit on top of
R2's.

## Remaining risks

- The remaining F05 eager sounddevice import is assigned to R4, keeping R2
  within the requested MCP/health/harness scope.
- First actual MCP use pays the deferred import cost. Missing-dependency
  behavior, tool permissions and connection policies are preserved.
- Earlier live artifacts do not certify the final source. Fresh import timing
  alone cannot establish full-app startup, GPU or idle-memory improvements.
- No real 2 GB/8 GB/16 GB hardware run, unthrottled GPU test, real model
  lifecycle benchmark or long-run leak test was performed here.
- GPU power correction, wake-word package, environment/model cleanup and the
  Lightweight SAPI default remain owner decisions.
- With the full profile, the local brain became ready about 3.5 s later in the
  earlier runs (28.2 s vs 24.7 s, consistent across all three). Window and UI
  work now overlap model loading instead of waiting behind it. Provisional
  while the GPU is throttled.
- The post-ready UI stall maximum rose from 0.05 s to 0.21 s in the earlier
  full-profile runs (p95 unchanged at 0.004 s). The cause was not found; the
  harness now records every stall over 50 ms to locate it in R4.
- The Hub (F06) is still built eagerly. R2 removed only its MCP import.
- Whatever first needs MCP (a planner tool turn, the agent, the MCP settings
  page) now pays the SDK import (about 0.8–2 s, 43 MiB) on that thread.

## Deviations from the requested scope

- `nikki/ui/ui_hub_runtime.py` changed although the request named only startup
  imports. The live runs showed the Hub status row re-importing the SDK, which
  defeated F05.
- The Hub's "start built-in brain" button also moved to
  `start_in_background()`. It ran the same 1 s probe on the UI thread.
- Audit row R2 also listed deferring `sounddevice`. The request did not, so it
  is left to R4 (see the roadmap).
- The harness measures live start-up from an isolated tree copy with a filtered
  `.env`, so absolute numbers differ from R1's in-place runs.
- `PHASE_5_IMPLEMENTATION_ROADMAP.md` was added by the review pass. It is
  planning only; no later task was started.
- `start_in_background()` carries a one-line docstring added during review,
  matching the file's existing docstring style.

This completion pass did not edit real `.env`, secrets, saved settings, models
or memories, install/remove packages, download models or change GPU settings.
