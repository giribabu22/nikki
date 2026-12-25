# P5-R2 performance comparison

This report separates fresh import validation from earlier live artifacts.
Neither set is a repeat of the R1 audit. R1's 37.1 s full / 5.9 s lightweight
startup figures remain historical context under different measurement conditions.

## Fresh validation

The controlled import experiment uses two isolated source copies: current code
and the same code with only `nikki/core/mcp/__init__.py` restored from commit
`689e0881` (eager exports). This isolates MCP import behavior; it is not a
reconstruction of the complete pre-R2 application. Each side discards one
warm-up, measures three fresh interpreters, and takes a separate `-X importtime`
profile. No app event loop, model loading or microphone capture is started.

Commands:

```powershell
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py imports --runs 3 --source .codex-tmp/p5r2-eager-control --label r2-review-eager-control --out artifacts/perf/p5r2_review_imports_eager.json
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py imports --runs 3 --label r2-review-lazy --out artifacts/perf/p5r2_review_imports_lazy.json
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py compare artifacts/perf/p5r2_review_imports_eager.json artifacts/perf/p5r2_review_imports_lazy.json --out artifacts/perf/p5r2_review_imports_comparison.md
```

To reproduce the control, copy the current `nikki/` source into a scratch tree
and replace only its MCP initializer with `git show
689e0881:nikki/core/mcp/__init__.py`. Keep the real working tree unchanged.
`--source` points to that scratch tree. Disk cache, antivirus scanning and
other machine load can affect timings; these are warm-cache interpreter starts,
not reboot-cold application startup. Retain per-run JSON rather than just medians.

Artifact: `artifacts/perf/p5r2_review_imports_comparison.md` (from
`p5r2_review_imports_eager.json` and `p5r2_review_imports_lazy.json`). Both ran
at commit `689e0881` with 65 tracked changes and removed their scratch trees.
During measurement, free RAM was low (2.3 GB eager, 1.7 GB lazy) and Ollama held
`qwen2.5:7b-instruct` (4,528 MiB VRAM), so absolute timings reflect a loaded
development machine.

| Controlled import metric (median of 3 unless noted) | Eager control | Lazy MCP | Change |
|---|---:|---:|---:|
| Total import duration | 4.862 s | 2.528 s | -2.334 s (-48.0%) |
| `nikki.ui.bubble` import | 4.219 s | 1.956 s | -2.263 s (-53.6%) |
| `nikki.ai.local_brain` import | 0.438 s | 0.365 s | -0.073 s (-16.7%) |
| `nikki.core.config` import | 0.061 s | 0.071 s | +0.010 s (+16.4%) |
| `PySide6.QtWidgets` import | 0.130 s | 0.143 s | +0.013 s (+10.0%) |
| Imported modules | 1,223 | 837 | -386 (-31.6%) |
| Import-stage RSS | 155.496 MiB | 112.355 MiB | -43.141 MiB (-27.7%) |
| `-X importtime`: `nikki.core.mcp` | 2.000 s | 0.002 s | -1.998 s (-99.9%) |
| `-X importtime`: `mcp` / `mcp_types` | 1.897 s / 0.524 s | 0.000 s / 0.000 s | -100.0% |
| `-X importtime`: `nikki.agent.gateway` | 2.056 s | 0.042 s | -2.014 s (-98.0%) |
| `-X importtime`: `nikki.automation.commands` | 2.842 s | 0.607 s | -2.235 s (-78.6%) |
| `-X importtime`: `nikki.ui.bubble` | 4.121 s | 1.718 s | -2.403 s (-58.3%) |
| `-X importtime`: total self time | 4.972 s | 2.568 s | -2.404 s (-48.4%) |
| Loaded: `mcp`, `client`, `connection_manager`, `uvicorn` | Yes (1) | No (0) | Deferred |
| Loaded: `sounddevice` | Yes (1) | Yes (1) | Unchanged (assigned to R4) |

## Hub status path on the final source

The earlier live "after" runs found one remaining SDK import: the Hub runtime
section's background `hub-runtime` thread called `MCPClient.get_instance()` to
show the server status row, importing the MCP SDK about 21 s into startup (it
took about 7.5 s under startup contention). The final `ui_hub_runtime` reads
configuration until a client exists. This probe isolates that one change.

Method: fresh offscreen interpreters, temporary `NIKKI_DATA_DIR`, source copies
without `.env`. Each run imports `nikki.ui.bubble` (the startup path), then
times `ui_hub_runtime._default_servers()`. "Intermediate" is the final tree with
only `nikki/ui/ui_hub_runtime.py` restored from `HEAD`. Six interleaved pairs
ran while the full test suite ran at below-normal priority and the owner's Nikki
was running, so intermediate timings are noisy. The probe was a one-off script,
not kept in the repository; its result is
`artifacts/perf/p5r2_hub_status_probe.json`.

| Hub status call | Intermediate | Final |
|---|---:|---:|
| Call time, median of 6 (range) | 1.88 s (0.77–2.23 s) | 0.15 ms (0.1–0.6 ms) |
| RSS added by the call | 43.0 MiB | 0 MiB |
| Modules added by the call | 386 | 0 |
| Loads the `mcp` SDK | Yes | No |
| Result | 3 servers, `idle`/`disabled` | Same |

The status values match because a fresh `ConnectionManager` reports `idle` for
enabled servers and `disabled` otherwise; once a client exists, the live
client's status is shown (both covered by `tests/test_mcp_lazy_import.py`).

## Final-source live run: not performed

A live `user`/`lightweight` A/B of the final source was not run. An earlier
three-run attempt was interrupted by a reboot before it produced results. After
that, the owner's own Nikki (with its local brain on port 9379) has been running
since 12:46. The harness correctly refuses to start while Nikki or its ports are
in use, and stopping the owner's app was not authorized. To produce the
final-source live figures later, with Nikki closed:

```powershell
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py live --profile user --runs 3 --label final-user
rtk proxy .venv/Scripts/python.exe scripts/perf_baseline.py live --profile lightweight --runs 3 --label final-light
```

Expected difference from the earlier "after" runs: no MCP SDK import during
startup (`live.mcp_loaded_during_run` 0) and about 43 MiB less main-process
memory until MCP is first used.

## GPU state

Read-only snapshot at the end of this pass (`artifacts/perf/p5r2_gpu_final.json`):
P8, 210 MHz of 3,105 MHz, 0% utilization, 6,395 / 8,188 MiB VRAM used, Ollama
holding `qwen2.5:7b-instruct` (4,528 MiB), Balanced power plan, on AC. Verdict:
`unverified` (no busy samples). During the earlier live runs the GPU was seen
busy at P8 / 210 MHz with `sw_power_cap` and `sw_thermal` active, so it was
`throttled`. Every GPU-dependent figure (local brain ready, first speech, VRAM,
model-process memory) stays provisional. GPU power settings were not touched.

## Measurements that could not be reproduced

| R1 figure | Today | Note |
|---|---|---|
| Import stage 5.87–9.6 s; `mcp` 2.57 s of 7.09 s importtime | 2.5 s (earlier "before", 03:46) and 4.9 s (fresh eager control, 12:53) | Same pre-R2 import graph, different machine state: imports ran about 2.5× faster than R1 early in the day and about 2× slower than that with the owner's app loaded. Only same-session A/B deltas are reported |
| Lightweight ready 5.87 s | 8.97–12.0 s (before), 4.83–8.06 s (after) | Source changed since R1, runs use an isolated tree copy and probes; cause not isolated |
| Full ready 37.1 s; window 20.7 s | Before 32.5–35.9 s; window 18.9–21.9 s | Close to R1 but not identical; GPU throttled in both |
| Main-thread 1.01 s `_healthy` block | 0.9–1.0 s sampled before; 0 samples after | Reproduced. Sampling is at 0.1 s, so it approximates time |
| Idle CPU 3.3–5.5 % (full) | 4.8 % before / 5.8 % after; one before run spiked to 62.9 % | Within noise; no CPU claim either way |
| GPU-dependent timings | Throttled or unverified | Not reproducible until the power-state issue is fixed |

## Earlier live artifacts, not final-source certification

These files were already in the workspace when this completion pass began:

- `artifacts/perf/p5r2_imports_{before,after}.json`
- `artifacts/perf/p5r2_live_user_{before,after}_n3.json`
- `artifacts/perf/p5r2_live_light_{before,after}_n3.json`
- `artifacts/perf/p5r2_live_user_{before,after}_sampled.json`

They were recorded on December 23 local time (December 22 UTC), at commit
`689e0881` with uncommitted changes. Their metadata does not fingerprint the
entire source snapshot. The user-profile after runs still imported MCP from
`hub-runtime`; the current status implementation no longer does that, as
fresh-process regression tests verify. Do not present these old live numbers
as measurements of the final code.

| Earlier metric, median of three runs unless noted | Before | After | Interpretation |
|---|---:|---:|---|
| Import duration | 2.549 s | 1.608 s | Earlier measured import improvement; compare fresh control separately |
| Imported modules | 1,223 | 837 | SDK and dependent modules deferred |
| Import-stage RSS | 157.156 MiB | 114.020 MiB | Earlier import-stage footprint, not whole-app memory |
| Full settings: window shown | 19.324 s | 13.808 s | Earlier startup improvement |
| Full settings: ready | 35.116 s | 32.875 s | Earlier 6.4% improvement, final snapshot not remeasured live |
| Lightweight settings: ready | 11.819 s | 7.047 s | Earlier 40.4% improvement; not comparable directly with R1's 5.9 s |
| Full settings: main idle CPU, one core = 100% | 4.777% | 5.789% | Increased; no idle-CPU improvement claim |
| Full settings: main idle RSS | 1,047.860 MiB | 1,055.743 MiB | Increased slightly; no full-profile main-memory improvement claim |
| Lightweight: main idle RSS | 827.571 MiB | 759.235 MiB | Earlier measured reduction |
| Lightweight: main idle USS | 726 MiB | 660 MiB | Same direction as RSS |
| Lightweight: main idle CPU | 2.6% | 2.1% | Small; within noise |
| Lightweight: longest UI stall before ready | 9.3 s | 5.1 s | Qt ping/pong probe, 0.25 s interval |
| Lightweight: first speech | 16.5 s | 12.5 s | Lightweight uses no GPU model |
| Full settings: local API listening | 11.8 s | 4.8 s | Earlier main-thread work moved off the path |
| Full settings: longest UI stall before ready | 15.3 s | 9.8 s | Qt ping/pong probe |
| Full settings: first speech | 39.6 s | 37.6 s | Provisional (GPU) |
| Full settings: main threads, idle maximum | 97 | 94 | Probe threads excluded |
| MCP first import | 5.3 s, main thread | 21.5 s, `hub-runtime` thread | Removed by the final Hub status change above |
| Full settings: local brain ready | 24.681 s | 28.193 s | Slower; provisional GPU/contending-startup figure |
| Full settings: VRAM idle | 6,337 MiB | 6,337 MiB | No residency improvement in this task |
| Full settings: post-ready lag maximum | 0.051 s | 0.210 s | Worse tail; p95 remained 0.004 s |

All twelve merged live runs record unchanged real environment/data fingerprints
and removed scratch trees. This is artifact evidence, not a filesystem audit
performed retrospectively. GPU results remain provisional. The earlier
single stack-sampled experiment reported 1.0 s of startup health-probe samples
on the main thread before and 0.0 s after; stack intervals approximate time,
and zero observed samples is not proof of zero cost.

## Current tests and quality checks

| Run | Result | Artifact |
|---|---|---|
| Initial review of existing R2 work | 136 passed | `artifacts/perf/p5r2-review-tests.xml` |
| Expanded R2/MCP/brain/lifecycle/Hub tests | 172 passed, no failures/errors/skips | `artifacts/perf/p5r2-final-tests.xml` |
| Final harness plus main-startup and resource tests | 49 passed, no failures/errors/skips | `artifacts/perf/p5r2-harness-final-tests.xml` |
| Distinct cases across the final two runs | **185 passed** | Deduplicated by test class/name; not 221 distinct cases |
| Ruff on nine implementation/test files | Passed | Project rules E9, F821, F811 |
| `git diff --check` on affected tracked app files | Passed | No whitespace errors |

No new failure appeared in these relevant test files. The full suite was later
run on the live tree and on an R2-only snapshot; results and failure classes
are in the implementation report's "Full suite" section.
Profile/device tests use fakes; real constrained-hardware validation, GPU
rebenchmarking, model/voice/OCR timings and soak tests remain in the roadmap.
