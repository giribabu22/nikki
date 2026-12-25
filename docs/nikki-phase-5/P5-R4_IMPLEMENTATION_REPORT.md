# P5-R4: Lazy Hub pages, staged warm-up scheduler, and lazy audio imports

P5-R4 implementation, Hub test updates, focused validation, and fresh import
measurements are complete. **P5-R5 has not started** and requires the owner's
explicit approval. Phase 5 remains open.

This task addresses **P5-F06** (eager Hub construction), **P5-F07**
(simultaneous warm-ups), and the remaining **P5-F05** item (eager `sounddevice`
import) from [the performance audit](P5-R1_PERFORMANCE_AUDIT.md) following
[the Phase 5 roadmap](PHASE_5_IMPLEMENTATION_ROADMAP.md). P5-R1, P5-R2, and
P5-R3 were not repeated. Unrelated uncommitted work in `nikki/ui/bubble.py` and
`nikki/main.py` was preserved. Nothing was committed.

## Changes

| File | Finding | Result |
|---|---|---|
| `nikki/perception/audio_level.py` | F05 | Removed top-level `sounddevice` and `numpy` imports. Added a `_LazySoundDevice` proxy (matching `nikki/interaction/tts.py`) keeping existing `audio_level.sd` test seams working, and cached `numpy` on `self._np` inside `start()` (with lazy fallback for direct `_callback()` calls). Missing `sounddevice`/`numpy` fails gracefully in `start()`. |
| `nikki/core/warmup_scheduler.py` | F07 | New stdlib-only, thread-safe, cancellable `WarmupScheduler` and `WarmupStage(name, fn, skip_if=None)`. Idempotent `start()` spawns one `nikki-warmup` daemon thread running stages sequentially; `cancel()` stops pending stages cleanly; `snapshot()` records status, `duration_ms`, and exception class name only (no secret messages). Includes atomic brain-prep hook handoff between `main.py` and `bubble.py`. |
| `nikki/ui/bubble.py` | F06, F07 | Removed eager `NikkiAppWindow.get_instance(...)` before `worker.start()`; `if open_hub: QTimer.singleShot(0, bubble.open_app_window)` now runs after `worker.start()`, both hotkeys, and `bubble.start_live_controls()`. Replaced eager `QTimer.singleShot(400, _warm_up_speech)` with `QTimer.singleShot(400, warmup.start)` running `speech` → optional `brain_setup` → `router` (deduplicated when `brain_setup` is registered). Cancels scheduler on `app.aboutToQuit` and in `finally:`. |
| `nikki/main.py` | F07 | Removed eager `nikki-brain-setup` thread spawn and registered `_prepare_brain` with `warmup_scheduler.set_brain_prep_hook()` (cleared in `finally:`). Kept `local_brain.start_in_background()` untouched. |
| `nikki/ui/ui_app_window.py` | F06 | Wrapped Hub tabs 0–3 (`Chat`, `Devices`, `AI Brain`, `Settings`) in `ui_hub_shell.LazyPage(..., tighten=True)`, preserving fixed indices `0..4` (`Help` stays index 4). Synced cached `_last_model_statuses` and deferred camera probing until `Devices` opens. Guarded lazy-widget accesses across refresh/sync/download/close methods, initialized `_last_speech_status = "idle"` above the unbuilt-label guard, and parked/re-parented `"More settings"` rows inserted by `ui_hub_shell._add_menu_pages()` into the Settings scroll body on load. |
| `tests/test_audio_level_lazy.py`, `tests/test_hub_lazy_tabs.py`, `tests/test_startup_warmup_scheduler.py` | F05–F07 | New regression suites (7 + 6 + 10 = **23 new tests**) covering fresh-process lazy imports, missing dependencies, Hub lazy tab construction/error recovery/menu re-parenting, sequential warm-up ordering, idempotent `start()`, `cancel()`, exception isolation, `skip_if`, and `bubble`/`main` wiring. |
| 11 existing Hub UI test files | F06 | Minimal 1-line tab materialization updates (`26 insertions(+), 1 deletion(-)`), no assertions weakened: `test_app_window.py`, `test_day3_turn_taking.py`, `test_day7_cross_cutting.py`, `test_hub_menu_pages.py`, `test_hub_polish.py`, `test_hub_skydive_sections.py`, `test_public_release_hardening.py`, `test_settings_persist.py`, `test_ui_day2_integration.py`, `test_ui_live_hud.py`, `test_windows_privacy.py`. |

## Measurements

Fresh import run (`artifacts/perf/p5r4_imports_audio.json`, 3 runs) compared
against P5-R2 lazy MCP baseline (`artifacts/perf/p5r2_review_imports_lazy.json`):

| Metric | P5-R2 (lazy MCP) | P5-R4 (lazy MCP + lazy audio) | Change |
|---|---:|---:|---:|
| `imports.loaded.sounddevice` | 1 | **0** | Deferred (all 13 tracked heavy modules now 0) |
| `-X importtime`: `sounddevice` | 0.186 s | **0.000 s** | -100.0% |
| `-X importtime`: `numpy` | 0.270 s | 0.245 s | Still loaded transitively by `nikki.interaction.tts` |
| `-X importtime`: `nikki.ui.bubble` | 1.718 s | 1.042 s | -0.676 s |
| `imports.bubble_s.median` (min) | 1.956 s (1.889 s) | **0.942 s** (0.908 s) | -1.014 s |
| `imports.total_s.median` (min) | 2.528 s (2.507 s) | **1.330 s** (1.304 s) | -1.198 s |
| `imports.rss_mb.median` | 112.355 MiB | **106.402 MiB** | -5.953 MiB |
| `imports.modules.median` | 837 | **832** | -5 |

**Measurement caveat:** during the P5-R2 baseline run Ollama was running and
free RAM was 1.7 GB; during the P5-R4 run Ollama was stopped and free RAM was
4.3 GB. The module-load deferral (`sounddevice`: 1 → 0) is exact, while the
wall-time delta reflects both removing `sounddevice` and lower background load.
Full live startup benchmarks comparing Hub-ready, first-tab, and first-voice
latency with the R2 harness were **not** run in this pass.

## Verification

- **Core P5-R4 pytest (10 files):**
  `test_audio_level_lazy`, `test_hub_lazy_tabs`, `test_hub_shell`,
  `test_hub_low_ram`, `test_hub_audit_and_runtime`,
  `test_ui_agent_mcp_settings`, `test_startup_warmup_scheduler`,
  `test_main_startup`, `test_local_brain_background_start`,
  `test_phase2_lifecycle`
  → **70 passed in 27.92s** (exit 0)
- **Hub UI follow-up pytest (12 older files + `test_hub_lazy_tabs.py`):**
  → **113 passed, 1 failed in 130.01s**
  - Only failure: pre-existing unrelated
    `tests/test_day7_cross_cutting.py::test_env_example_documents_all_settings_and_ai_first_default`
    (missing `NIKKI_DIALOGUE_CLASSIFIER` and
    `NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT` in `.env.example` from unrelated
    uncommitted conversation work).
  - All 19 lazy-tab failures found on the first sweep are resolved.
- **Ruff** on all P5-R4 source files, new tests, and 11 edited Hub test files:
  → **All checks passed!** (exit 0)
- **`git diff --check`** on all touched files: exit 0 (LF→CRLF warnings only on
  the 11 pre-existing test files).

The full ~8,000-test repository suite was not rerun here.

## Remaining caveats and follow-ups

1. `nikki/ui/ui_hub_shell.py:412-420` (`_add_menu_pages`) still eagerly inserts
   `"More settings"` into the outer Settings `LazyPage` wrapper; it is safely
   parked and re-parented by `_detach_pending_settings_menu()` in
   `ui_app_window.py`, and skipping/deferring it inside `ui_hub_shell.py` can
   clean that up later.
2. `numpy` remains imported transitively on startup through
   `nikki/interaction/tts.py` (~0.245 s).
3. Live startup, first-tab interaction, first-voice latency, and real
   constrained-hardware runs (2 GB / 8 GB / 16 GB) were not executed in this
   pass.
4. `test_env_example_documents_all_settings_and_ai_first_default` remains red
   due to unrelated uncommitted `.env.example` additions.

This task did not edit real `.env`, secrets, saved settings, models, or
memories, did not install/remove packages or download models, and did not
change GPU power settings.
