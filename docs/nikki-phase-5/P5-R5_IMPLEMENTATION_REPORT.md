# P5-R5: Unified execution profile and LLM residency policy

P5-R5 implementation, regression coverage, and focused verification are
complete. **P5-R6 has not started** and requires the owner's explicit approval.
Phase 5 remains open.

This task addresses **P5-F13** (conflicting "small machine" RAM/VRAM signals)
and **P5-F01** (concurrent LLM residency and 30-minute router pinning) from
[the performance audit](P5-R1_PERFORMANCE_AUDIT.md) following
[the Phase 5 roadmap](PHASE_5_IMPLEMENTATION_ROADMAP.md). P5-R1 through P5-R4
were not repeated. Nothing was committed.

## Unified profile policy (`ExecutionProfile`)

Defined in `nikki/core/resources.py`:

| Setting | `low` (Lightweight, <8.5 GB) | `balanced` (8.5–16.5 GB) | `high` (Performance, ≥16.5 GB) |
|---|---:|---:|---:|
| `low_memory` (default) | `True` | `False` | `False` |
| `max_loaded_models` | `1` | `1` | `1` |
| `chat_keep_alive` | `"2m"` | `"5m"` | `"15m"` |
| `tools_keep_alive` | `"1m"` | `"3m"` | `"5m"` |
| `router_keep_alive` | `"0"` | `"3m"` | `"5m"` |
| `router_num_ctx` | `6144` | `8192` | `8192` |
| `gpu_free_needed_mb` | `5500` | `5500` | `5500` |
| `warm_router_on_startup` | `False` | `False` | `False` |
| `allow_cpu_router` | `False` | `True` | `True` |

A 10 GB machine is now consistently `"balanced"` (`low_memory=False`) across
both `resources.py` and `ollama_manager.py`, eliminating the previous 12 GB
`_LOW_MEMORY_BELOW_BYTES` contradiction. Explicit `NIKKI_PERFORMANCE_PROFILE`,
`NIKKI_LOW_MEMORY`, `NIKKI_ROUTER_KEEP_ALIVE`, `NIKKI_ROUTER_NUM_CTX`, and
`OLLAMA_MAX_LOADED_MODELS` overrides continue to take precedence.

## Changes

| File | Finding | Result |
|---|---|---|
| `nikki/core/resources.py` | F13, F01 | Added `GPU_FREE_NEEDED_MB = 5500`, frozen `ExecutionProfile`, `detect_gpu_memory_mb()` (`nvidia-smi`, 2 s timeout, `CREATE_NO_WINDOW` on win32, safe `(0, 0)` fallback), `_cached_gpu_memory_mb()`, `execution_profile_for()`, and `execution_profile()`. Kept all existing helpers backwards-compatible. |
| `nikki/ai/ollama_manager.py` | F13, F01 | Removed separate 12 GB `_LOW_MEMORY_BELOW_BYTES`. `low_memory()` honors `NIKKI_LOW_MEMORY` overrides then delegates to `resources.execution_profile().low_memory`. `server_env()` always sets `OLLAMA_MAX_LOADED_MODELS` via `setdefault` (`1` default, honoring user override). Added safe `unload_model(name, *, base_url=..., timeout=3.0) -> bool` (`keep_alive: 0`). |
| `nikki/ai/router.py` | F01 | Removed hardcoded `"30m"` `_KEEP_ALIVE` dict. `one_model_limit()` honors `NIKKI_LOW_MEMORY` else `max_loaded_models == 1`; `keep_alive_for(role)` reads `chat_keep_alive` / `tools_keep_alive` from `ExecutionProfile`. |
| `nikki/ai/smol_brain.py` | F01 | Kept `DEFAULT_MODEL` and `CONTEXT_TOKENS = 4096`. Added `should_preload() -> bool` (returns `False` when `local_brain.mode() == "local"` and `local_brain.ready()`), guarding background `_recheck()` so SmolLM stays unloaded while Gemma is healthy. |
| `nikki/ai/request_router.py` | F01, F13 | Lowered `KEEP_ALIVE` default from `"30m"` to `"5m"`; added `keep_alive()` (`NIKKI_ROUTER_KEEP_ALIVE` or `ExecutionProfile.router_keep_alive`); `context_tokens()` reads `ExecutionProfile.router_num_ctx`; added safe `evict(model=None, *, timeout=3.0) -> bool`; `warm(..., force=False)` defers when `warm_router_on_startup=False` unless forced; `decide()` skips CPU LLM routing when `allow_cpu_router=False` and live `gpu_free_mb() < gpu_free_needed_mb` (mocked `chat_fn` unaffected). |
| `tests/test_execution_profile.py`, `tests/test_model_residency.py`, `tests/test_request_router_residency.py` | F13, F01 | New regression suites covering 0/2/8/10/16/32 GB RAM, pressure downgrade, CPU/GPU/missing-GPU/timeout paths, unified `low_memory()`, `OLLAMA_MAX_LOADED_MODELS`, `unload_model()`, profile `keep_alive_for()`/`keep_alive()`, `smol_brain.should_preload()`, deferred `warm()`, `evict()`, and Lightweight CPU-router guard. |
| `tests/test_ai_router.py`, `tests/test_smol_brain.py`, `tests/test_request_router.py` | F13, F01 | Minimal updates aligning 5 pre-existing assertions with the single `ExecutionProfile` contract (`chat_keep_alive`, `OLLAMA_MAX_LOADED_MODELS=1`, `resources.total_ram_gb`, `NIKKI_PERFORMANCE_PROFILE`). |

## Verification

All checks passed (exit 0):

- **Combined pytest (12 files):**
  `test_execution_profile`, `test_model_residency`,
  `test_request_router_residency`, `test_resources`, `test_smol_brain`,
  `test_ai_router`, `test_request_router`, `test_local_brain`, `test_llm`,
  `test_hub_audit_and_runtime`, `test_ollama_brain_setup`,
  `test_ollama_mac_linux`
  → **250 passed in 9.09s**
- **Ruff (all 11 touched files):** **All checks passed!**
- **`git diff --check` (all 11 touched files):** exit 0 (LF→CRLF warnings only
  on the 3 pre-existing test files).

The full ~8,000-test repository suite was not rerun here.

## Hardware limits and caveats

1. **Cached vs. live VRAM:** `resources._cached_gpu_memory_mb()` caches GPU
   memory detection for the process lifetime; free VRAM can shift under load.
   `request_router.decide()` avoids staleness by calling live `gpu_free_mb()`
   at gate time.
2. **External Ollama servers:** `ollama_manager.server_env()` only applies to
   Ollama instances spawned by Nikki; an externally started Ollama server keeps
   its own `OLLAMA_MAX_LOADED_MODELS`.
3. **`pick_model()` constant:** still references module-level
   `GPU_FREE_NEEDED_MB` (same `5500` value as
   `ExecutionProfile.gpu_free_needed_mb`).
4. **`smol_brain.ensure()`:** remains unguarded by `should_preload()` to
   preserve explicit setup behavior; `should_preload()` guards background
   `_recheck()` and is available to preload callers.
5. **Unmeasured live targets:** model load/unload timings, peak RSS/private
   memory/VRAM under concurrent real models, and operation on real 2 GB / 8 GB
   / 16 GB hardware were **not** measured in this pass. Policy tests validate
   wiring and thresholds, not real constrained-hardware fit.

This task did not edit real `.env`, secrets, saved settings, models, or
memories, did not install/remove packages or download models, and did not
change GPU power settings.
