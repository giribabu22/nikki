# Phase 5 completion report

Phase 5 implementation tasks authorized without reserved owner decisions are
complete and verified with focused regression suites, Ruff, and `git diff --check`.
Items requiring owner choices, live hardware validation, or the full ~8,000-test
regression suite are recorded explicitly below rather than assumed complete.

Nothing was committed. Real `.env`, secrets, saved settings, memories, models,
installed packages, and GPU power settings were not modified.

## Task status

| Task | Scope | Status | Report |
|---|---|---|---|
| P5-R1 | Performance audit and baseline | Complete | [P5-R1_PERFORMANCE_AUDIT.md](P5-R1_PERFORMANCE_AUDIT.md), [P5-R1_PERFORMANCE_BASELINE.md](P5-R1_PERFORMANCE_BASELINE.md) |
| P5-R2 | Harness, lazy MCP (F05), background brain health (F08) | Complete | [P5-R2_IMPLEMENTATION_REPORT.md](P5-R2_IMPLEMENTATION_REPORT.md), [P5-R2_PERFORMANCE_COMPARISON.md](P5-R2_PERFORMANCE_COMPARISON.md) |
| P5-R3 | OCR stdin (F04), context budget (F03), turn deadline/timeouts (F14) | Complete | [P5-R3_IMPLEMENTATION_REPORT.md](P5-R3_IMPLEMENTATION_REPORT.md) |
| P5-R4 | Lazy `sounddevice` (F05), lazy Hub & deferred build (F06), staged warm-up (F07) | Complete | [P5-R4_IMPLEMENTATION_REPORT.md](P5-R4_IMPLEMENTATION_REPORT.md) |
| P5-R5 | Unified `ExecutionProfile` (F13), LLM residency & eviction (F01) | Complete | [P5-R5_IMPLEMENTATION_REPORT.md](P5-R5_IMPLEMENTATION_REPORT.md) |
| P5-R6 | Router & planner byte-stable tool shortlisting (F02) | Complete | [P5-R6_IMPLEMENTATION_REPORT.md](P5-R6_IMPLEMENTATION_REPORT.md) |
| P5-R7 | Kokoro/Whisper bounded threads, prewarm skip, safe idle unload (F10/F11) | Complete (SAPI default reserved) | [P5-R7_IMPLEMENTATION_REPORT.md](P5-R7_IMPLEMENTATION_REPORT.md) |
| P5-R8 | Ambient wake-word gate (F09) | Deferred — owner decision | Package/model selection required (`openWakeWord`, `sherpa-onnx`, or interim Whisper gate) |
| P5-R9 | Camera TTL cache, coalescing & release (F16); polling (F12) | Complete (F16); F12 follow-up | [P5-R9_IMPLEMENTATION_REPORT.md](P5-R9_IMPLEMENTATION_REPORT.md) |
| P5-R10 | Bounded HTTP pool (F15), read-only inventory (F18), settings registration | Complete (F15/F18 primitives); F17 optional extras follow-up | [P5-R10_IMPLEMENTATION_REPORT.md](P5-R10_IMPLEMENTATION_REPORT.md) |
| P5-R11 | Closure summary & verification roll-up | Documented (closure gates below) | This report |

## Key measured wins

| Area | Before | After | Source |
|---|---:|---:|---|
| Startup imports (all 13 heavy modules) | `mcp`, `uvicorn`, `sounddevice` loaded | **0 / 13 loaded** | P5-R2, P5-R4 (`p5r4_imports_audio.json`) |
| Import duration (warm interpreter median) | 4.862 s (eager control) | **1.330 s** (lazy MCP + lazy audio; note free RAM shifted 1.7–2.3 GB → 4.3 GB) | P5-R2, P5-R4 |
| Import-stage RSS (median) | 155.496 MiB | **106.402 MiB** | P5-R2, P5-R4 |
| Full-screen 1920×1080 local OCR | 0.125 s, `""` (WinError 206) | **1.086 s**, 12/12 lines recovered | P5-R3 |
| Router prompt (specific queries, 43 tools) | 14,441 tool chars (~4,482 est. tokens total) | **3,996–5,351 tool chars (−62.9% to −72.3%)** | P5-R6 |
| Planner prompt (8 measured queries) | 20–53 tools (7,633–18,217 chars) | **−34.0% to −91.8%** chars, strictly after `_permitted()` | P5-R6 |
| LLM fallback worst case (2 local + 1 cloud) | 59.0 s timeout-only / 119.2 s w/ retries | **25.0 s** chat/tools/work, **20.0 s** stream | P5-R3 |
| Hardware threshold consistency (10 GB RAM) | `balanced` vs. `low_memory=True` conflict | Single `ExecutionProfile` (`balanced`, `low_memory=False`, `max_loaded_models=1`) | P5-R5 |
| Disk visibility | No inventory tool | Read-only `scripts/resource_inventory.py` (~31.0 GB Ollama, ~3.3 GB HF, ~3.3 GB Playwright, ~2.4 GB venv, ~0.34 GB Nikki models) | P5-R10 |

## Focused verification totals

All Phase 5 batches passed Ruff and `git diff --check` cleanly:

- **P5-R2:** 185 distinct tests passed (`p5r2-final-tests.xml` + `p5r2-harness-final-tests.xml`).
- **P5-R3:** **197 passed** (8 test files).
- **P5-R4:** **70 passed** core (10 files) + **113 passed, 1 pre-existing unrelated failure** across 12 older Hub UI files + `test_hub_lazy_tabs` (`test_day7_cross_cutting.py::test_env_example_documents_all_settings_and_ai_first_default`, missing `NIKKI_DIALOGUE_CLASSIFIER*` in `.env.example`).
- **P5-R5:** **250 passed** (12 files).
- **P5-R6:** **194 passed, 2 pre-existing unrelated failures** (10 files; `tests/test_routing_eval.py` timer dispatch tests unrelated to router/planner).
- **P5-R7/R9/R10:** **212 passed** (18 files, including `tests/test_settings.py` green with all 11 new Phase 5 settings registered).

## Remaining owner decisions and closure gates

1. **GPU power state** — keep existing system settings and label GPU timings provisional, or adjust power state and re-benchmark.
2. **Wake-word package (P5-R8 / F09)** — choose `openWakeWord`, `sherpa-onnx`, or an interim Whisper gate before adding dependencies/models.
3. **Lightweight TTS default (P5-R7)** — keep current selection or default `low` profile to installed Windows SAPI.
4. **Disk/model cleanup (P5-R10 / F18)** — review the read-only inventory snapshot above and explicitly approve any removal list.
5. **Engineering follow-ups not executed in this session:**
   - Full ~8,000-test repository suite + separate `test_every_intent.py` run.
   - Live end-to-end startup, first-tab, first-voice, OCR, model load/unload, multilingual STT/TTS accuracy, and soak benchmarks via `scripts/perf_baseline.py live`.
   - Real 2 GB / 8 GB / 16 GB constrained-hardware validation.
   - Optional code follow-ups: wiring `http_pool.get_session()` into individual HTTP call sites, `pyproject.toml` optional extras split (F17), `ui_hub_shell._add_menu_pages()` lazy deferral, `llm.chat_stream()` generator thread-local deadline scoping, `kokoro_voice.py` direct thread-cap support, and F12 hook/repaint consolidation.
