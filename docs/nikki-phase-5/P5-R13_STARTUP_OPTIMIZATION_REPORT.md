# P5-R13 — Live Startup Stall Investigation & Optimization

**Status: Implemented & Verified — Startup stall removed from `Bubble(worker)`; post-ready 3D QML incubation risk documented.**

No packages were installed or removed, no models were downloaded or deleted, no SAPI/wake-word/GPU power settings were changed, no real `.env`/secrets/memories were modified, no disk cleanup was performed, and nothing was committed or pushed.

### Integrity checks

SHA-256 hashes of protected files matched before and after all runs (and matched P5-R12 verbatim):

- `.env`: `822BA3F29739A4F09F87559FF9E1098104A77EA485CCA98C1F7035FF...` (unchanged)
- `data/secrets.json`: `9758A99AE442FD5BCED4E7F859F0B95F9659DB1D34B37BC52CC13873...` (unchanged)
- `data/permissions.json`: `BBE9F1BB9D7E7140DDDA284B89B916F70CDF60AF360720965E4291D6...` (unchanged)

---

## 1. Root Cause Analysis

### 1.1 Exact cause of the 23.7–33.5 s stall inside `Bubble(worker)`

Stage-level instrumentation of `Bubble(worker)` isolated the stall to **synchronous 3D QML scene loading on the Qt main thread**:

```text
Bubble.__init__
  └─ _apply_avatar_mode()
       └─ _show_avatar_3d("michelle")         # data/appearance.json defaults to 3d / michelle
            └─ Avatar3DView.__init__()
                 └─ set_model("michelle")
                      └─ QQuickWidget.setSource("MichelleDesktopScene.qml")   <-- BLOCKING
```

The active 3D model (`michelle`) is orders of magnitude heavier than the other bundled scenes:

| Model | Total files | Total size | `.qad` animation files | Warm `setSource` |
|---|---:|---:|---:|---:|
| `robot` | 233 | 0.64 MB | 216 | 0.200 s |
| `girl` (`mira`) | 270 | 1.17 MB | 155 | 0.429 s |
| `human` (`clonex`) | 1,388 | 5.82 MB | 1,380 | 0.858 s |
| **`michelle`** | **2,512** | **10.96 MB** | **2,504** | **2.346–2.717 s** |

`MichelleBlend.qml` is **14,701 lines (601,599 bytes)** containing **2,634 `KeyframeGroup` objects** and **39 `Timeline` objects** referencing **2,504 individual `.qad` files**.

### 1.2 Why P5-R12 reproduced 23.7–33.5 s (vs. 2.7 s in a warm repo)

Profiling `Bubble(worker)` from both the warm repository tree and a freshly copied isolated tree (matching `scripts/perf_baseline.py live`):

| Stage inside `Bubble(worker)` | Warm repo tree (before) | Fresh copied tree (before) | Warm repo tree (after) |
|---|---:|---:|---:|
| `InterviewPage.__init__` | 0.442 s | 0.373 s | **0.000 s** (lazy) |
| `QQuickWidget.setSource` | **2.717 s** | **26.335 s** | **0.047 s** (wrapper) |
| `Avatar3DView.__init__` | 2.725 s | 26.338 s | **0.052 s** |
| `Bubble._show_avatar_3d` (incl. `view.show()`) | 3.190 s | 26.702 s | **0.053 s** |
| `Bubble._build_menu` | 0.127 s | 0.127 s | 0.105 s |
| All other `Bubble.__init__` steps | < 0.06 s | < 0.06 s | < 0.06 s |
| **`Bubble(worker)` total** | **3.810 s** | **27.290 s** | **0.195 s** |
| `bubble.show()` | 0.014 s | 0.019 s | 0.022 s |

When QML loads `MichelleBlend.qml` from a new/cold path (such as a fresh install, update, or `perf_baseline.py`'s isolated temp tree), reading 2,504 newly created `.qad` files synchronously on the Qt main thread incurs OS cold-FS and real-time AV scan latency across every file, turning a 2.7 s warm load into **26.3 s** — directly matching P5-R12's **23.7–33.5 s** stall.

`sounddevice` was **not** the cause of the `Bubble(worker)` stall; in both P5-R12 and P5-R13 it loads later on the `nikki-tts-play` thread (`t = 33.059 s` in P5-R12; `t = 8.968–14.310 s` in P5-R13).

### 1.3 Secondary observations

- `InterviewPage.__init__` eagerly constructed the Hub's Interview page (`0.373–0.442 s`) inside `Bubble.__init__` even when the Hub was closed and no interview was active.
- `Avatar3DView._on_status_changed` fired twice per synchronous `setSource` load.
- `fastapi` (`t = 1.05–1.73 s`), `torch` (`t = 1.61–2.97 s`), and `onnxruntime` (`t = 1.64–3.04 s`) are still imported on `MainThread` before `window_init` (not part of the `Bubble(worker)` stall; `mcp` remains `0 / 0`).

---

## 2. Optimizations Implemented

1. **Asynchronous 3D scene loader wrapper ([AsyncAvatarLoader.qml](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/assets/3d/AsyncAvatarLoader.qml))**
   - Tiny QML wrapper (loaded in ~0.047–0.123 s) hosting `Loader { asynchronous: true }` with `sceneReady()` and `sceneError(string)` signals.
   - None of the 4 model scene files or `.qad` animations were altered or removed.

2. **Non-blocking, bounded `Avatar3DView` lifecycle ([avatar_3d.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/avatar/avatar_3d.py))**
   - Defaults to `async_load=True`, deferring scene loading to the next event-loop tick via an owned single-shot `QTimer` (`_start_timer`).
   - Added `prefetch_model_assets()` on a daemon thread (`nikki-3d-prefetch`, bounded to 8 workers and 15 s timeout, reading files in 64 KiB chunks so memory overhead stays tiny) to warm OS file cache / AV scan state off the UI thread before handing `sceneSource` to the QML `Loader`.
   - Added bounded `load_timeout_s` (default `60.0 s`) timer covering prefetch + async scene load.
   - Added `scene_ready` / `is_scene_ready()`, `load_error`, `on_error` fallback callback, `cancel_load()`, per-load generation counter (prevents stale callbacks and duplicate ready events), and full cleanup in `closeEvent()` (cancels timers, sets prefetch cancel event, clears `sceneSource`, disconnects `frameSwapped`).
   - Queues `apply()`, `set_action()`, `set_status()`, and `set_facing()` while loading and replays them onto the inner `sceneRoot` (`loader.item`) as soon as `sceneReady` fires.

3. **2D fallback during async 3D load & safe shutdown ([ui_avatar_3d.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/ui_avatar_3d.py), [ui_animation.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/avatar/ui_animation.py), [bubble.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/bubble.py))**
   - Keeps `self._avatar_3d` and `self._avatar_driver` assigned immediately so window geometry, timing skin, and TTS voice match the configured 3D model from frame 0.
   - Displays the existing 2D sprite/face while `scene_ready` is `False` (no blank transparent window), then shows/raises the 3D overlay and repaints once `sceneReady` fires.
   - Backwards-compatible via `getattr(self._avatar_3d, "scene_ready", True)` for tests/fakes that omit `scene_ready`.
   - Adds `_on_avatar_3d_error()` to fall back cleanly to 2D sprites on load error or timeout.
   - Calls `notify_ui_ready()` in `Bubble.showEvent()` so greeting/worker startup does not wait unnecessarily on 3D compilation.
   - Cancels and closes `_avatar_3d_view` cleanly in `Bubble.closeEvent()`, `aboutToQuit`, and `_run_application()`'s `finally:` block.
   - `_sync_avatar_3d()` skips ticks until `scene_ready` is `True`.

4. **Lazy `InterviewPage` construction ([bubble.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/bubble.py), [ui_hub_shell.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/ui_hub_shell.py))**
   - Replaced eager `self._interview_dashboard = InterviewPage()` in `Bubble.__init__` with lazy `_ensure_interview_dashboard()`, invoked on first interview bus event or when the Hub Interview tab is opened.
   - Preserves all callbacks, shortcuts, and bus subscriptions identically.

---

## 3. Before / After Measurements

### 3.1 Live lightweight startup benchmark (`scripts/perf_baseline.py live`)

Baseline: [p5r12_live_light_sampled.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p5r12_live_light_sampled.json)
After (async 3D only, no prefetch): [p5r13_live_light.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p5r13_live_light.json)
After (async 3D + prefetch, clean uncontended run): [p5r13_live_light_clean.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p5r13_live_light_clean.json)
(Additional contended run during pytest: [p5r13_live_light_prefetch.json](file:///c:/Users/durga/Desktop/my-world/nikki/artifacts/perf/p5r13_live_light_prefetch.json))

| Metric | P5-R12 Run 1 | P5-R12 Run 2 (baseline) | P5-R13 Async Only | **P5-R13 Final (clean)** | Change vs R12 Run 2 |
|---|---:|---:|---:|---:|---:|
| `window_init_s` | 5.925 s | 5.490 s | 3.326 s | **5.614 s** | +2.3% |
| `Bubble(worker)` (`window_shown - window_init`) | 33.238 s | 23.500 s | **0.175 s** | **0.422 s** | **−98.2%** |
| **`window_shown_s`** | 39.163 s | 28.990 s | **3.501 s** | **6.036 s** | **−79.2%** |
| **`ready_s`** | 39.211 s | 29.045 s | **3.529 s** | **6.069 s** | **−79.1%** |
| `brain_status_s` | 39.715 s | 29.502 s | 4.341 s | **6.828 s** | −76.9% |
| `voice_prewarm_s` | 39.713 s | 29.501 s | 4.340 s | **6.827 s** | −76.9% |
| `mic_calibrated_s` | 41.714 s | 30.280 s | 4.880 s | **7.868 s** | −74.0% |
| **`first_speech_s` †** | 42.301 s | 31.231 s | **6.631 s** | **9.642 s** | **−69.1%** |
| `ui_lag.startup_max_s` | 4.375 s | 3.932 s | 2.186 s | **4.038 s** | +2.7% |
| `ui_lag.post_ready_p95_s` | 0.001 s | 0.003 s | 0.002 s | **0.003 s** | 0.0% |
| `ui_lag.post_ready_max_s` (single QML spike) | 0.001 s | 0.003 s | 27.166 s | **15.631 s** | see §5 |
| `main_rss_mb.peak` | 845.289 MB | 889.305 MB | 880.992 MB | **893.117 MB** | **+0.4%** |
| `main_threads.startup_max` | 36 | 45 | 27 | **34** | −24.4% |
| `main_threads.idle_max` | 52 | 58 | 57 | **55** | −5.2% |
| `mcp_loaded_by_ready` / `during_run` | 0 / 0 | 0 / 0 | 0 / 0 | **0 / 0** | unchanged |
| `main_thread_health_probe_s` | — | 0.0 s | 0.0 s | **0.0 s** | unchanged |

† GPU-dependent and provisional (GPU remains at P3 / SW Power Cap + SW Thermal Slowdown).

> **Note on `main_rss_mb.idle_mean` (`566.5 → 858.7 MB`):** In P5-R12, `idle_from_s=20 s` occurred *before* `ready_s=29.0 s`, so the idle window included ~10 s before Kokoro loaded. In P5-R13, `ready_s=6.07 s` and `first_speech_s=9.64 s`, so Kokoro is loaded across the entire 20–60 s idle window. **Peak RSS is unchanged (+0.4%: 889.3 → 893.1 MB).**

### 3.2 Isolated cold-copy prefetch experiment

In a standalone freshly copied 3D assets directory (`task-164`, no concurrent Kokoro/Python worker contention):

- Prefetching 2,512 `michelle` files (11.5 MB) across 8 threads took **2.92 s** off the UI thread.
- Loading `MichelleDesktopScene.qml` via `AsyncAvatarLoader.qml` then completed in **4.717 s** with **144 UI ticks** and **`max_ui_gap = 0.022 s` (22 ms)**.

---

## 4. Changed Files & Verification

### Changed files

- [AsyncAvatarLoader.qml](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/assets/3d/AsyncAvatarLoader.qml) *(new)*
- [avatar_3d.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/avatar/avatar_3d.py)
- [ui_avatar_3d.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/ui_avatar_3d.py)
- [ui_animation.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/avatar/ui_animation.py)
- [bubble.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/bubble.py)
- [ui_hub_shell.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/ui/ui_hub_shell.py)
- [test_startup_optimization_r13.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_startup_optimization_r13.py) *(new — 13 regression tests)*

### Tests & quality checks

- **Combined 10-file regression batch** (`test_startup_optimization_r13.py`, `test_avatar_3d.py`, `test_startup_warmup_scheduler.py`, `test_main_startup.py`, `test_hub_lazy_tabs.py`, `test_interview_dashboard.py`, `test_props_3d.py`, `test_stay_on_top.py`, `test_classic_avatar_actions.py`, `test_avatar_proactive_sync.py`): **187 passed in 39 s** (0 failed, 0 errors).
  - Note: Real `Bubble(worker)` tests in `test_startup_optimization_r13.py` run in isolated subprocesses with `NIKKI_DATA_DIR=tmp_path` so Qt `QApplication`/`QQuickWidget` event filters and timers never leak into subsequent Hub tests in the same process.
- **`ruff check` on all changed/new Python files:** `All checks passed!`
- **`git diff --check`:** exit `0` (LF→CRLF warnings only).
- **Keep-scratch cleanup:** `C:\Users\durga\AppData\Local\Temp\nikki-perf-urju23nc` was removed after inspecting `stdout.log`.

---

## 5. Remaining Risks & Follow-Ups

1. **Residual post-ready QML incubation spike (`15.631 s` on cold copied tree, down from `27.166 s` without prefetch and `23.7–33.5 s` blocking startup in P5-R12):**
   - `stdout.log` confirmed `Nikki 3D: Scene 'michelle' compiled & Ready for rendering` fired at `t = 28.354 s`, immediately before the single post-ready spike ended at `t = 28.674 s`.
   - Even with `Loader { asynchronous: true }` and background asset prefetch, Qt still instantiates `MichelleBlend.qml`'s 2,634 `KeyframeGroup` / 39 `Timeline` objects inside the live app when Kokoro/PyTorch threads are also active.
   - Fully eliminating this post-ready spike would require optimizing/splitting `MichelleBlend.qml` (e.g., lazy-loading non-idle animation clips or converting `.qad` timelines into a smaller runtime format) — left out of P5-R13 to avoid modifying 3D model assets or removing animations.
2. **Pre-`window_init` imports on `MainThread`:** `fastapi` (imported even with `NIKKI_LOCAL_API=false` in `nikki/main.py:371`), `torch`, and `onnxruntime` still import in ~1.6–3.0 s before `Bubble(worker)`. Separate lazy-import follow-up.
3. **Existing Phase 5 open items unchanged:** GPU throttling (provisional timings), 4 reserved owner decisions (GPU power state, wake-word package, lightweight SAPI default, disk cleanup), `.env.example` sync (11 P5-R10 keys), and real 2 GB / 8 GB / 16 GB hardware validation.

**Stopping after P5-R13. Phase 6 has not been started.**
