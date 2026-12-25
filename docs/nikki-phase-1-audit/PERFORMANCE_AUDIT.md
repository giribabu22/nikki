# Low-Resource Performance Audit

**Date:** 2026-12-16
**Target:** Windows, 8 GB RAM, CPU only, no dedicated GPU, limited CPU.
**Measured on:** development laptop (i7-13650HX, 31.7 GB, RTX 4060 8 GB).

To avoid disturbing the owner's running instance, no model was loaded or benchmarked in this audit. Numbers are tagged:

- **[PROBE]** measured in this audit;
- **[DOC]** from an earlier measurement document;
- **UNKNOWN** not measured anywhere yet.

## 1. How Nikki adapts to a small machine today

`nikki/core/resources.py` chooses a profile from installed RAM:

- **low:** under 8.5 GB, or a step down when less than 2 GB is free;
- **balanced:** under 16.5 GB;
- **high:** above that.

A PC sold as "8 GB" reports about 7.7–7.9 GB, so it gets **low** (`resources.py:18-62`).

| Setting | Low profile | Balanced | Evidence |
|---|---|---|---|
| Speech recognition model | `base.en` (`tiny.en` under 6 GB) | `small.en` | `core/config.py:135-139` |
| Local brain context (LiteRT) | 2,048 tokens | 4,096 | `ai/local_llm_server.py:49` |
| Embedding model | **off** | auto | `mind/embed_model.py:122` |
| Embedding cache | 1,024 | 4,096 | `mind/embed_model.py:88` |
| Camera FPS | 15 | 30 | `core/config.py:162` |
| 3D anti-aliasing | 0 samples, `lowPower` | 4 samples | `avatar/avatar_3d.py:395, 451`; `main.py:180` |
| Voice | Kokoro or the light voice | Kokoro | `interaction/tts.py:582` |
| Ollama | One model resident, small tools-model share (`NIKKI_LOW_MEMORY`, automatic under 12 GB) | Normal | `ai/ollama_manager.py:514-540` |
| AI-first router | **No model** unless `NIKKI_AI_FIRST_SMALL` is set (it needs ≥ 5.5 GB free GPU memory) | Same rule | `ai/request_router.py:20-23, 137-149` |
| Chat model | SmolLM2-360M Q8 via Ollama (`smol_brain.py:26`), or LiteRT Gemma in local mode, or cloud | Same | `ai/smol_brain.py`, `ai/local_brain.py` |

Telugu and Hindi need the multilingual `small` Whisper model, which raises the low-profile STT cost (`core/language.py`; see `docs/NIKKI_LOCAL_AI_AUDIT_2026-12-16.md`).

## 2. Measured and documented numbers

| Item | Value | Source |
|---|---|---|
| Import of the command layer (`nikki.automation.commands`, 174 modules) | **0.84 s, 77 MB RSS** (3 runs: 0.83/0.85/0.84 s) | [PROBE] |
| Registered intents | 253 | [PROBE] |
| Router prompt per decision | 43 tool schemas = 13,957 chars + system prompt 2,430 chars ≈ **4,100 tokens** (chars/4 estimate) | [PROBE] |
| LiteRT `local_llm_server` (Gemma, GPU-backed) process RSS | 547 MB, observed running | [PROBE, read-only process scan] |
| Kokoro TTS | ~340 MB of files, ~0.5 GB RAM, loads in ~1 s, 1–1.7 s per line on CPU | [DOC `interaction/kokoro_voice.py:4-9`] |
| Agent browser (headless Edge + server) | ~620 MB peak; first navigation ~10 s cold, then 0.1–0.8 s per step | [DOC `AGENT_MEASUREMENTS.md:21`] |
| CPU-only tools model `qwen2.5:1.5b` | 13.3 s mean per step; Ollama peak 1,417 MB; 2,441 MB across processes; failed the 4-action fixture honestly (3/8 steps) | [DOC `AGENT_MEASUREMENTS.md:148`] |
| CPU-only `qwen2.5:3b` | 7.6 s mean; Ollama peak 5,393 MB; failed (ran out of steps) | [DOC `AGENT_MEASUREMENTS.md:150`] |
| CPU-only `phi4-mini` / `llama3.2:3b` | 18.9 s / 11.1 s mean; 4.4 / 5.2 GB peak; failed | [DOC `AGENT_MEASUREMENTS.md:149-151`] |
| Router on GPU: qwen2.5:7b / qwen2.5:3b | 97% / 83% correct; median decision 0.67 s / 0.56 s | [DOC `ROUTING_MEASUREMENTS.md:9-11`] |
| Router on **CPU** (any model): accuracy and latency | **UNKNOWN** | — |
| Chat on CPU (SmolLM2-360M): first-token latency; answer quality on Scenario C | **UNKNOWN** | — |
| Whole-app RSS on an 8 GB machine (app + STT + TTS + chat model + avatar) | **UNKNOWN** | — |
| Cold start to first spoken reply on 8 GB | **UNKNOWN** | — |

### Reading of the evidence

1. **Multi-step agent work does not run usefully on CPU.** Every CPU model tested failed the 4-action fixture, and only `qwen2.5:1.5b` fits 8 GB comfortably. On the target hardware, agent tasks should be positioned as opt-in, best-effort, or cloud-assisted. They should not be a core promise.
2. **Single-call routing is a different, smaller problem.** It needs one short completion, not a step loop. Its CPU cost is dominated by the ~4,100-token prompt prefill. Ollama reuses a cached identical prefix across calls while the model stays loaded, so only the first call pays the full prefill. This must be measured, not assumed.
3. **There is a context risk to check.** The earlier audit saw the router loaded with a 4,096-token context (`ollama ps`). The request sets no `num_ctx` (`request_router.py:219-224`), and the prompt estimate is about the same size. If Ollama truncates, routing quality degrades silently. In Phase 2, verify with Ollama's `prompt_eval_count`. If needed, send only the tool group that matches the utterance; `planner._PLANNER_GROUPS` (`ai/planner.py:788-`) already groups tools by keyword.
4. **Deterministic paths are the cheapest reliability on CPU.** Reminders, to-dos, notes, memory facts, time and volume can be parsed without a model in microseconds. The keyword path's 58% is a coverage problem (missing phrasings), not a speed problem.

## 3. Model suitability for 8 GB CPU-only

"Runs" is not the bar. The bar is the task-level success rate within a latency budget, with RAM headroom for Windows, the app, STT and TTS.

| Role | Candidate | Fits RAM? | Quality evidence | Verdict |
|---|---|---|---|---|
| Chat (small talk, answering from provided facts) | SmolLM2-360M Q8 (default) | Yes (~0.4–0.5 GB, estimate) | None on Nikki's cases | EXPERIMENTAL: benchmark on a fixed chat set that includes "answer from the given fact" |
| Chat | Gemma 4 E2B on LiteRT, CPU | UNKNOWN | GPU only so far (~0.9 GB process on GPU, `AGENT_MEASUREMENTS.md:24`) | EXPERIMENTAL: measure on CPU |
| Router (single tool choice) | qwen2.5:1.5b / qwen2.5:3b on CPU | 1.5b yes; 3b borderline (5.4 GB peak in the agent run, likely context-driven) | 3b scored 83% on GPU with 3 false actions; CPU UNKNOWN | EXPERIMENTAL: keep opt-in; measure with `scripts/ai_route_eval.py` on CPU |
| Router | Fine-tuned ≤ 1.5B (earlier audit B4.4) | Yes | Needs ≥ 500 reviewed examples first | FEASIBLE WITH CONDITIONS, later |
| Embeddings | all-MiniLM-L6 ONNX (CPU) | Yes (small; lazily loaded) | Works on the dev machine | FEASIBLE, but off by default on low; prefer **SQLite FTS5** for lexical recall on low |
| STT | faster-whisper `base.en` / `small` | Yes | Used live on GPU; CPU latency UNKNOWN for `small` | Measure `small` on CPU before promising Telugu/Hindi on 8 GB |
| Multi-step agent | Any ≤ 4B on CPU | Partly | 0 completions on the fixture | NOT FEASIBLE UNDER CURRENT CONSTRAINTS as a reliable feature |

## 4. Recommendations for low-resource operation

1. **Deterministic first, model second.** Extend the keyword grammar for the top personal-assistant intents: reminders with absolute times, to-dos, facts, "what about X". These work with no model and are the scenarios the user cares most about.
2. **One resident model at a time** on low profiles. This already exists as `NIKKI_LOW_MEMORY`. Make the chat model and an optional router share one Ollama slot, and never load the agent model by default.
3. **Lazy everything.** Embeddings, vision, the agent browser and the 3D avatar load on first use. Most already do; verify with the startup trace (`core/latency.py`).
4. **Lexical recall on low.** Add SQLite FTS5 over facts, conversation turns, journal user lines and reminders. It is cheaper than vectors and needs no model.
5. **Small prompts.** Send only the relevant tool group to the router. Cap chat context lists (facts 20, tasks 25) by a token budget, not by count, on 2,048-token contexts.
6. **Bounded background work.** The 60 s tick prunes and refreshes every minute; do those hourly. Measure the tick's CPU time.

## 5. Proposed performance targets (for an 8 GB, CPU-only reference PC)

| Metric | Target | Why |
|---|---|---|
| Idle app RSS, no model loaded (Qt app + STT + TTS loaded) | ≤ 1.5 GB | Leaves ~3 GB for Windows and ~2 GB for one model |
| Peak total RSS of Nikki's processes during a chat turn | ≤ 3.5 GB | Avoid paging on 8 GB |
| Cold start to "ready" (UI visible, mic usable) | ≤ 15 s | Usable after login |
| Deterministic command (reminder, to-do, fact) from final transcript to spoken confirmation | p95 ≤ 500 ms (excluding TTS audio length) | Feels instant |
| Reminder fire jitter | ≤ 60 s (the tick) | Documented behaviour |
| Reminder delivery after restart | 100% of overdue reminders announced within 2 min of start | Durability |
| Router decision on CPU, if enabled | p50 ≤ 1.5 s, p90 ≤ 3 s after warm-up; ≥ 90% correct; **0 false actions** | Otherwise keep it off |
| Chat first token on CPU | ≤ 3 s p50 | Conversational feel |
| Background tick CPU time | ≤ 100 ms per tick p95 | Invisible |
| Memory recall query (FTS + facts) | ≤ 50 ms p95 at 10k items | Cheap enough for every turn |

## 6. Benchmark methodology

1. **Reference machine.** A real 8 GB, 4-core laptop is best. Otherwise use a Hyper-V VM with 8 GB, 4 vCPUs and no GPU passthrough.
   - Set `NIKKI_PERFORMANCE_PROFILE=low`, `NIKKI_STT_DEVICE=cpu` and `CUDA_VISIBLE_DEVICES=""`.
   - Force Ollama onto the CPU (`num_gpu: 0` in the request options, or a CPU-only Ollama install).
   - Never benchmark on the owner's live instance.
2. **Fixed case files**, committed, with a held-out split:
   - routing: the existing `tests/fixtures/ai_routing_cases.jsonl`;
   - outcomes: new end-to-end outcome cases ([TEST_STRATEGY.md](TEST_STRATEGY.md));
   - chat: a fact-grounded answer set, including Scenario C.
3. **Process-group sampling.** Reuse `scripts/measure_agent.py`'s approach: psutil every 0.5 s, summed per process group (Nikki, Ollama runner, LiteRT server, browser), reporting peak and mean RSS and mean CPU.
4. **Latency.** Use the `core/latency.py` stages (stt, turn) plus per-call model timings from Ollama's response (`prompt_eval_count`, `prompt_eval_duration`, `eval_duration`). 3 warm runs after 1 cold run; report the median and p90.
5. **Quality.** For each model: correct-rate, **false actions on chat** (must be 0), and asked-first count, the same columns as `ROUTING_MEASUREMENTS.md`.
6. **Report.** Write `docs/LOW_RESOURCE_MEASUREMENTS.md` with the machine description, the commit, and one table per role. A default only changes when the table shows the target met.
