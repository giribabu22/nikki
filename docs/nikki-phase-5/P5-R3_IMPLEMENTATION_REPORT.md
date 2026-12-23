# P5-R3: OCR stdin transport, context token budget, and bounded LLM fallback

P5-R3 implementation, focused validation, and scoped before/after measurements
are complete. **P5-R4 has not started** and requires the owner's explicit
approval. Phase 5 remains open.

This task addresses findings **P5-F04**, **P5-F03**, and **P5-F14** from
[the performance audit](P5-R1_PERFORMANCE_AUDIT.md) following
[the Phase 5 roadmap](PHASE_5_IMPLEMENTATION_ROADMAP.md). P5-R1 and P5-R2 were
not repeated. Unrelated uncommitted Phase 3/4 and conversation work in
`nikki/ai/llm.py` and `nikki/ai/request_router.py` was preserved. Nothing was
committed.

## Changes

| File | Finding | Result |
|---|---|---|
| `nikki/perception/ocr.py` | F04 | PowerShell fallback now passes the short `_PS_OCR_SCRIPT` via `-Command` with `-NonInteractive`, streams the base64 PNG through `input=b64` (stdin) with `[Console]::In.ReadToEnd().Trim()` and an empty-input guard, decodes stdout/stderr as UTF-8 (`errors="replace"`), and logs non-zero `returncode`. Keeps `_MAX_OCR_DIM = (1600, 1600)` so existing scaling tests and small-text legibility remain intact. No temp files written to disk. |
| `nikki/ai/request_router.py` | F03 | Added `context_tokens()` (`NIKKI_ROUTER_NUM_CTX` override ≥ 1024; otherwise `resources.pick(6144, 8192, 8192)`), conservative `_estimate_tokens()` (`ceil(chars / 4)`), and oldest-first history trimming in `_messages(..., max_ctx=None, tools=None)` preserving the system prompt and latest user message. `_ollama_chat()` sends explicit `num_ctx` and `num_predict=120` in `options`, and `_note_prompt_tokens()` logs `near_limit` (≥ 85%) or `overflow` (> `num_ctx`) from `prompt_eval_count`. |
| `nikki/ai/llm.py` | F14 | Added shared thread-local per-turn deadline (`_TURN_DEADLINE_S = 25.0`, overridable via `NIKKI_LLM_TURN_DEADLINE_S > 0`) across endpoints and retries in `_complete_message()` and `chat_stream()`. `_effective_timeout()` now returns `(connect, read)` tuples: `(0.5, 22.0)` for local chat/tools/work, `(0.5, 20.0)` for local stream, `(3.0, timeout)` for cloud chat/tools/work, `(3.0, 12.0)` for cloud stream. `_complete_message_at()` and `_open_stream()` fail over immediately on `(ReadTimeout, ConnectTimeout)` (marking local unhealthy), clamp timeouts and retry backoff sleep to the remaining deadline, and log `deadline_exceeded`. Preserved 4-arg `_complete_message_at()` and `_open_stream()` signatures. |
| `tests/test_perception_capture_ocr.py` | F04 | Added 4 regression tests covering stdin transport / short `-Command`, non-zero returncode logging, empty/whitespace/timeout handling, and large 1920×1080 stdin transport with box scaling. |
| `tests/test_request_router.py` | F03 | Added 9 regression cases (7 test functions) covering profile-aware `context_tokens()`, `NIKKI_ROUTER_NUM_CTX` validation, explicit `num_ctx`/`num_predict` options, oldest-first history trimming, `est_overflow` logging without dropping the user message, and `prompt_eval_count` warning thresholds. |
| `tests/test_llm.py` | F14 | Added 6 regression tests covering `(connect, read)` tuples and clamping, `_turn_deadline_s()` defaults/overrides, shared deadline stopping remaining endpoints, immediate failover + unhealthy marking on `ConnectTimeout`, `chat_stream()`/`_open_stream()` deadline & tuple behavior, and retry backoff sleep capping. |

`smol_brain.CONTEXT_TOKENS` remains `4096` for the tool-less 360M chat model;
the router uses its own profile-aware `num_ctx`. HTTP session reuse (P5-F15)
remains deferred to P5-R10 as scoped in the roadmap.

## Scoped before/after measurements

### F04 — Local OCR (Windows PowerShell fallback, `in_process_available=false`)

Measured outside pytest with synthetic Pillow images:

| Input | Baseline (before) | After (stdin transport) | Notes |
|---|---:|---:|---|
| Synthetic 1920×1080 text screenshot | 0.125 s, `""` (failed silently, 144,528 b64 chars in `-Command`) | **1.086 s**, all 12 drawn lines recovered (273,160 thumb b64 chars) | Eliminates WinError 206 command-line overflow |
| Synthetic noisy 1920×1080 image | Not runnable via `-Command` | **2.146 s**, `"Noisy OCR Test 999"` (5,547,604 thumb / 7,961,468 raw b64 chars) | Direct `_recognize_powershell`: 1.97 s, 4 boxes |
| Small 360×60 image | 1.453 s, `"Hello Nikki 123"` | **1.255 s**, `"Hello Nikki 123"` | Normal PowerShell startup cost (~1.1–1.5 s) |
| Empty stdin | n/a | `returncode=0`, stdout `""`, stderr `""` | Clean no-op exit |

### F03 — Router prompt & context budget

Measured against the live `request_router.route_tools()` definition (43 tools,
`SYSTEM_PROMPT` = 3,486 chars, `tools` JSON = 14,441 chars, `num_predict` = 120):

| Metric | Baseline (before) | After |
|---|---:|---:|
| Explicit `num_ctx` in `_ollama_chat` options | None (Ollama default 4,096) | **8,192** (`balanced`/`high`), **6,144** (`low`), env override via `NIKKI_ROUTER_NUM_CTX` |
| Est. tokens, no history (`prompt` / `+predict`) | 4,485 (no predict margin) | 4,511 / **4,631** |
| Est. tokens, 4 history turns (`prompt` / `+predict`) | 4,737 (no predict margin) | 4,593 / **4,713** |
| Tight `max_ctx=4096` with 4 history turns | Silent truncation | All 4 turns trimmed (`trimmed=4`, `est_tokens=4631`, system + latest user message preserved) |

Note: char/4 estimation is intentionally conservative; P5-R1 measured real
Ollama `prompt_eval_count` at 3,609–3,615 tokens with no history on
`qwen2.5:7b-instruct`. Live Ollama `prompt_eval_count` vs. `num_ctx` over real
sessions was not re-run in this pass.

### F14 — Serial LLM fallback & timeouts

Modeled for 2 local + 1 cloud endpoint (`_MAX_TRANSPORT_RETRIES = 1`,
`_RETRY_BACKOFF_S = 0.4`):

| Metric | Baseline (before) | After |
|---|---:|---:|
| Local / cloud timeouts | Scalar `22.0` / `15.0` | Tuple `(0.5, 22.0)` / `(3.0, 15.0)` |
| Stream timeouts (local / cloud) | `(5.0, 20.0)` / `12` | `(0.5, 20.0)` / `(3.0, 12.0)` |
| Worst-case 2 local + 1 cloud (timeout-only math) | 59.0 s | **25.0 s** chat/tools/work, **20.0 s** stream |
| Worst-case 2 local + 1 cloud (with full transport retries + backoff) | 119.2 s | **25.0 s** chat/tools/work, **20.0 s** stream |
| 2 local `ConnectTimeout`s before reaching cloud | Wait out retry/OS timeout | **1.0 s** (`0.5 s × 2`, no retry) |
| Mocked wall-clock stalled endpoints (`NIKKI_LLM_TURN_DEADLINE_S=0.6`) | Unbounded per-endpoint wait | **0.609 s** chat (`deadline_exceeded`), **0.610 s** stream (`ConnectTimeout` chain) |

## Verification

All checks ran cleanly and exited 0:

- **Pytest (8 files):**
  `.venv\Scripts\python.exe -m pytest tests/test_perception_capture_ocr.py tests/test_request_router.py tests/test_ai_router.py tests/test_llm.py tests/test_local_brain.py tests/test_smol_brain.py tests/test_agent_escalation.py tests/test_pipeline_hardening.py -q --override-ini="addopts="`
  → **197 passed in 6.52s**
- **Ruff (6 P5-R3 files):**
  `.venv\Scripts\python.exe -m ruff check nikki/perception/ocr.py nikki/ai/request_router.py nikki/ai/llm.py tests/test_perception_capture_ocr.py tests/test_request_router.py tests/test_llm.py`
  → **All checks passed!**
- **`git diff --check` (6 P5-R3 files):** exit 0 (LF→CRLF warnings only on the 3 test files).

The full ~8,000-test repository suite was not rerun in this task; R1's
documented failures remain a Phase 5 closure gate.

## Known caveats and remaining risks

1. **`request_router._messages()` logging when all turns are trimmed:** uses
   `if trimmed:` / `elif tools is not None and est_total > ctx:`, so when
   trimming all 4 turns still overflows a tight `max_ctx` (e.g. `4096`), only
   `trimmed_history` is logged (with `est_tokens > num_ctx`) rather than an
   additional `est_overflow` event.
2. **`request_router._note_prompt_tokens()`:** checks `isinstance(raw, int)`
   without excluding `bool`.
3. **`llm.query_vision()`:** calls `_complete_message_at()` without
   `_with_turn_deadline()` (vision loop was outside chat/tools/work/stream
   scope).
4. **`llm.chat_stream()` generator deadline scope:** `yield content` executes
   inside `with _with_turn_deadline(...)`, so `_turn_state.deadline` remains
   active on that thread while the generator is paused between `next()` calls
   (or if abandoned without closing). `iter_lines()` also relies on the socket
   timeout set at open rather than re-checking remaining deadline per line.
5. **`_mark_local_unhealthy()` guard:** checks `if local:` rather than
   `local or _is_loopback_url(...)` (matches pre-existing behavior).
6. **Hardware/live limits:** OCR still incurs ~1.1–1.5 s PowerShell startup
   per call without `winrt-Windows.Media.Ocr` (optional install decision); live
   Ollama KV-cache VRAM at `num_ctx=6144`/`8192` and real router accuracy were
   not re-benchmarked here.
7. **Other Phase 5 tasks:** F02 prompt shrinking belongs to P5-R6, F15 session
   reuse belongs to P5-R10, and F06/F07/remaining F05 (`sounddevice`) belong to
   P5-R4. Real constrained-hardware validation and full-suite closure remain
   in P5-R5/P5-R11.

This task did not edit real `.env`, secrets, saved settings, models, or
memories, did not install/remove packages or download models, and did not
change GPU power settings.
