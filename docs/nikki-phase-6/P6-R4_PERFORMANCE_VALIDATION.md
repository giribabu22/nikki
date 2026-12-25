# P6-R4 Performance Validation and Optimization

Date: 2026-12-23. Status: **Benchmarks reproducible, targeted lazy-API optimization applied and verified; production approval withheld (P6-R5/R6, 2 GB hardware proof, GPU unthrottled baseline, and residual QML incubation spike remain open).**

No models or packages were downloaded/installed, no GPU or system power settings were changed, no real `.env` / secrets / memories were modified, and nothing was committed or pushed.

### Integrity checks

Protected file SHA-256 hashes matched P6-R2 / P6-R3 verbatim:

- `.env`: `49AD7BC82657AB339012A4C708E87759CDCA4C93A850E27F7DAEA8FE...` (unchanged)
- `data/secrets.json`: `9758A99AE442FD5BCED4E7F859F0B95F9659DB1D34B37BC52CC13873...` (unchanged)
- `data/permissions.json`: `BBE9F1BB9D7E7140DDDA284B89B916F70CDF60AF360720965E4291D6...` (unchanged)

Live run safety block (`p6r4_live_light.json`): `env_unchanged: true`, `data_unchanged: true`, `app_wrote_isolated_env: false`, `scratch: "removed"`.

---

## 1. Prior Phase 6 Status Verification (before P6-R4)

- **P6-R1 (`P6-R1_PRODUCTION_AUDIT.md`):** Verified present (11,531 B).
- **P6-R2 (`P6-R2_SECURITY_VALIDATION.md`):** Verified present (8,844 B); all hardening diffs confirmed in `nikki/agent/{approvals,gateway,adapters,store}.py`, `nikki/api/app.py`, `nikki/core/permissions.py`.
- **P6-R3 (`P6-R3_RELIABILITY_AND_RECOVERY.md`):** Verified present (6,237 B); all diffs preserved untouched in `nikki/core/{save,db}.py`, `nikki/ui/{ui_app_window,ui_hub_shell,ui_permissions_dialog}.py`, `nikki/companion/reminders.py`.

---

## 2. Optimization Implemented

1. **Skip importing `nikki.api.app` / `fastapi` when `NIKKI_LOCAL_API=false`** ([main.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/main.py), [bubble.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/bubble.py)):
   - Checked `NIKKI_LOCAL_API` in `_start_local_api()` (`main.py`) and `start_local_api()` (`bubble.py`) before importing `nikki.api.app`.
   - Regression test: [test_p6r4_lazy_api_guard.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_p6r4_lazy_api_guard.py) verifies neither `nikki.api.app` nor `fastapi` is loaded when disabled.
   - Confirmed live: `fastapi` no longer appears in `p6r4_live_light.json` `imports` (was `t = 1.05–1.73 s` on `MainThread` in P5-R12/R13).
2. **Reproducible offline benchmark script** ([p6r4_benchmarks.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/p6r4_benchmarks.py)):
   - Runs Kokoro TTS load/cold/warm/leak/unload, offscreen Hub lazy-tab timings/RSS, and `ExecutionProfile` matrix in isolated temp dirs with `HF_HUB_OFFLINE=1` (no downloads).

---

## 3. Benchmark Results

### 3.1 Fresh startup imports ([p6r4_imports.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p6r4_imports.json))

| Metric | P5-R12 | **P6-R4** |
|---|---:|---:|
| Heavy modules loaded (of 13) | 0 / 13 | **0 / 13** |
| Imported modules (median) | 832 | **832** |
| Import-stage RSS (median) | 106.469 MiB | **106.648 MiB** |
| Total import duration (median / min) | 2.899 s / 2.786 s | **2.707 s / 2.138 s** |
| `importtime`: `mcp` / `mcp_types` / `sounddevice` | 0.0 / 0.0 / 0.0 s | **0.0 / 0.0 / 0.0 s** |
| `importtime`: `numpy` / `tts` / `commands` | 0.435 / 0.583 / 0.702 s | **0.476 / 0.636 / 0.912 s** |

### 3.2 Offline Kokoro voice lifecycle & leak check ([p6r4_benchmarks.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p6r4_benchmarks.json))

`HF_HUB_OFFLINE=1`, `balanced` profile (4 CPU threads), local `data/models/kokoro`:

| Step | Time | Audio / RTF | RSS | Delta |
|---|---:|---|---:|---:|
| Process start | — | — | 18.88 MB | — |
| After `tts` + `stt` import (`faster_whisper` not loaded) | — | — | 48.50 MB | +29.62 MB |
| Load Kokoro model | **3,160.2 ms** | — | 458.14 MB | +409.64 MB |
| Cold synth | **1,377.0 ms** | 2.752 s / **0.500** | 499.54 MB | +41.40 MB |
| Warm synth 1 / 2 / 3 | **1,455.3 / 1,284.1 / 1,463.5 ms** | 2.752 s / **0.467–0.532** | **545.60 / 545.60 / 545.60 MB** | **0.00 MB drift** |
| After `unload_kokoro(idle_s=0.0)` + `gc.collect()` | — | — | **83.42 MB** | **−462.18 MB (84.7% released)** |

### 3.3 Offscreen Hub lazy tabs ([p6r4_benchmarks.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p6r4_benchmarks.json))

- Shell creation: **1,050.4 ms** (`94.11 → 134.51 MB`, `+40.40 MB`), all 4 tabs initially unbuilt `LazyPage` shells.
- Opening tabs `0..3`: **30.4 / 375.7 / 426.9 / 113.4 ms** (`134.51 → 167.47 MB`, `+32.96 MB`).
- After `win.close()` + GC: `168.34 MB` (Qt retains widget allocations as expected).

### 3.4 Live lightweight startup benchmark ([p6r4_live_light.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p6r4_live_light.json))

Host state ([p6r4_gpu.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p6r4_gpu.json)): Windows 11 (`10.0.26300`), Python `3.11.15`, 31.7 GB RAM (`4.9 GB` free at snapshot), Ollama stopped, RTX 4060 Laptop GPU idle at **P3 / 1,890 MHz** with **`SW Power Cap` + `SW Thermal Slowdown` (`reasons_mask: 36`) — GPU timings remain provisional**.

| Metric | P5-R12 Run 2 | P5-R13 Clean | **P6-R4** | vs. P5-R12 | vs. P5-R13 |
|---|---:|---:|---:|---:|---:|
| `window_init_s` | 5.490 s | 5.614 s | **5.440 s** | −0.9% | −3.1% |
| `window_shown_s` | 28.990 s | 6.036 s | **5.856 s** | **−79.8%** | −3.0% |
| `ready_s` | 29.045 s | 6.069 s | **5.916 s** | **−79.6%** | −2.5% |
| `first_speech_s` † | 31.231 s | 9.642 s | **12.144 s** | **−61.1%** | +25.9% |
| `ui_lag.startup_max_s` | 3.932 s | 4.038 s | **3.451 s** | **−12.2%** | **−14.5%** |
| `ui_lag.post_ready_p95_s` | 0.003 s | 0.003 s | **0.002 s** | −33.3% | −33.3% |
| `ui_lag.post_ready_max_s` | 0.003 s | 15.631 s | **16.591 s** | see §5 | +6.1% |
| `main_cpu_pct.idle_mean` | 66.70% | 59.63% | **53.28%** | **−20.1%** | **−10.7%** |
| `main_cpu_pct.idle_p95` | 225.06% | 171.79% | **100.05%** | **−55.5%** | **−41.8%** |
| `main_cpu_pct.idle_max` | 225.06% | 207.90% | **103.07%** | **−54.2%** | **−50.4%** |
| `main_rss_mb.idle_mean` | 566.55 MB | 858.67 MB | **837.27 MB** | (kokoro loaded) | −2.5% |
| `main_uss_mb.idle_mean` | 397.74 MB | 729.26 MB | **699.43 MB** | (kokoro loaded) | −4.1% |
| `main_private_mb.idle_mean` | 1,140.84 MB | 1,449.70 MB | **1,428.74 MB** | (kokoro loaded) | −1.4% |
| `main_rss_mb.peak` | 889.31 MB | 893.12 MB | **907.09 MB** | +2.0% | +1.6% |
| `main_threads.startup_max` | 45 | 34 | **27** | **−40.0%** | **−20.6%** |
| `main_threads.idle_max` | 58 | 55 | **58** | 0.0% | +5.5% |
| `fastapi` imported at startup | yes (`t=1.44s`) | yes (`t=1.3s`) | **NO** | **eliminated** | **eliminated** |
| `mcp_loaded_by_ready` | 0 | 0 | **0** | unchanged | unchanged |
| `mcp_loaded_during_run` | 0 | 0 | **1 (`t=54.77s`, bg thread)** | see §5 | see §5 |

† GPU-dependent and provisional.

### 3.5 Hardware compatibility matrix (explicitly labeled)

| Configuration | Evidence type | Profile selected | Key limits | Verdict |
|---|---|---|---|---|
| **2 GB RAM / 0.8 GB free (no GPU)** | **Simulated policy** | `low` | `low_memory=True`, `keep_alive="0"`, `allow_cpu_router=False`, `warm_router_on_startup=False` | **UNPROVEN — exceeds budget with Kokoro + 3D avatar** (`907 MB` RSS / `1.43 GB` private bytes measured without browser or LLM). Needs real 2–4 GB VM run and owner SAPI default decision. |
| **8 GB RAM / 3.0 GB free (no GPU)** | **Simulated policy** | `low` | `low_memory=True`, `max_loaded_models=1`, `allow_cpu_router=False` | Policy-ready; **hardware untested**. |
| **10 GB RAM / 5.0 GB free (no GPU)** | **Simulated policy** | `balanced` | `low_memory=False`, `keep_alive="3m"`, `allow_cpu_router=True`, `warm_router_on_startup=False` | Policy-ready; **hardware untested**. |
| **16 GB RAM / 8.0 GB free (no GPU)** | **Simulated policy** | `balanced` | `low_memory=False`, `keep_alive="3m"`, `allow_cpu_router=True` | Policy-ready; **hardware untested**. |
| **16 GB RAM / 1.5 GB free pressure** | **Simulated policy** | `low` | Downgrades cleanly under pressure | Policy-ready; **hardware untested**. |
| **31.7 GB RAM + RTX 4060 8 GB** | **Actual host** | `high` | `keep_alive="5m"`, `warm_router_on_startup=True` | **Measured (GPU provisional — throttled at P3)**. |

---

## 4. Verification & Quality Checks

- **Targeted perf & lifecycle suite** (`test_p6r4_lazy_api_guard.py`, `test_startup_optimization_r13.py`, `test_voice_lifecycle_r7.py`, `test_execution_profile.py`, `test_model_residency.py`, `test_request_router_residency.py`): **86 passed, 0 failed**.
- **Ruff** (`nikki/main.py`, `nikki/ui/bubble.py`, `scripts/p6r4_benchmarks.py`, `tests/test_p6r4_lazy_api_guard.py`): `All checks passed!`

---

## 5. Remaining Bottlenecks & Risks

| ID | Severity | Notes |
|---|---|---|
| P6-04 | High | **Residual 16.591 s post-ready QML incubation spike** when `MichelleBlend.qml` (14,701 lines, 2,634 `KeyframeGroup`s, 2,504 `.qad` files) finishes loading on a cold copied tree. Fixing completely requires splitting/optimizing the 3D model asset. |
| P6-R4-A | High | **2 GB RAM target unproven:** current lightweight live run reaches `907 MB` RSS / `1.43 GB` private bytes because Kokoro TTS + 3D avatar remain enabled (SAPI default decision reserved for owner). |
| P6-R4-B | Medium | **Background `mcp` / `uvicorn` import at `t = 54.77 s`** on `Thread-1 (_run)` (`mcp_loaded_by_ready = 0`, `mcp_first_import_on_main = 0`). Trace which periodic background check triggers `MCPClient` initialization during P6-R6. |
| P6-R4-C | Medium | **GPU throttling persists** (`SW Power Cap` + `SW Thermal Slowdown`); unthrottled LLM first-token/generation latency and multilingual STT/TTS WER remain unverified. |
| P6-R4-D | Low | **`torch` and `onnxruntime`** still import on `MainThread` at `t = 2.38–2.48 s` (before `window_init`). |

**Acceptance criteria status:** Benchmarks reproducible (`p6r4_imports.json`, `p6r4_gpu.json`, `p6r4_benchmarks.json`, `p6r4_live_light.json`); **0.00 MB** warm Kokoro leak drift and **84.7% (462.18 MB)** unload release verified; `fastapi` startup import eliminated; **no unexplained regression** vs. P5-R13. Remaining High items (`P6-04`, `P6-R4-A`) withhold production approval.

**Stopping after P6-R4. Awaiting explicit approval before starting P6-R5 (Installation, Deployment, Compatibility & Update Safety).**
