# P5-R6: Task-specific tool shortlisting and smaller prompts

P5-R6 implementation, focused verification, and before/after prompt-size
measurements are complete.

This task addresses **P5-F02** (oversized tool-calling prompts) from
[the performance audit](P5-R1_PERFORMANCE_AUDIT.md) following
[the Phase 5 roadmap](PHASE_5_IMPLEMENTATION_ROADMAP.md). Tool schemas,
descriptions, permission gates, approval flows, and `verify_choice()` were left
unchanged. Nothing was committed.

## Changes

| File | Result |
|---|---|
| `nikki/ai/request_router.py` | Added deterministic, byte-stable `shortlist_tools(text, tools, *, context="", limit=None)` (`NIKKI_ROUTER_SHORTLIST` default `true`, `NIKKI_ROUTER_SHORTLIST_LIMIT` default `12`, min `4`). Scores lexically over function names, descriptions, parameter names/enums; reuses `capabilities.scored()` only when `capabilities.semantic_ready()` is already `True` (never triggers embedding load). Pins `use_skill` when present; preserves exact original dicts in original index order; falls back to full list on empty text, `len <= limit`, pronoun+context follow-up, or zero non-pinned score. Wired into `decide()` with `debug_log` `action="shortlist"`. |
| `nikki/ai/planner.py` | Added deterministic, byte-stable `_shortlist_tools(user_query, tools, *, limit=None)` (`NIKKI_PLANNER_SHORTLIST` default `true`, `NIKKI_PLANNER_SHORTLIST_LIMIT` default `16`, min `6`). Runs strictly **after** `_permitted(tools)` inside `tool_definitions()`. Preserves core helpers (`ask_user`, `propose_later`) only when already permitted; preserves exact original dicts in original index order; falls back to full permitted list on empty query, `len <= limit`, or zero non-core score. |
| `tests/test_router_shortlist.py` | New regression suite covering 10 specific utterances, byte-stable ordering, identical schemas, `use_skill` pinning, recall-safe fallbacks, kill switch, limit validation, lazy embedding guard, and `decide()` wiring. |
| `tests/test_planner_shortlist.py` | New regression suite covering narrow-query recall, strict `_permitted()` enforcement, byte-stable ordering, identical schemas, empty/no-match fallbacks, kill switch, limit floor, core helper retention, and hyphenated/enum matching. |

## Prompt-size measurements

### Router (`request_router.py` — full: 43 tools, 14,441 JSON chars + 3,486 `SYSTEM_PROMPT` chars ≈ 4,482 est. tokens)

| Utterance | Tools | Tool JSON chars | Reduction | Est. total tokens |
|---|---:|---:|---:|---:|
| `open spotify` | 12 | 3,996 | **72.3%** | 1,871 |
| `set a timer for 5 minutes` | 12 | 5,132 | **64.5%** | 2,155 |
| `volume up` | 12 | 5,001 | **65.4%** | 2,122 |
| `turn on dark mode` | 12 | 4,954 | **65.7%** | 2,110 |
| `take a screenshot` | 12 | 4,921 | **65.9%** | 2,102 |
| `remember I like tea` | 12 | 4,954 | **65.7%** | 2,110 |
| `search the web for python` | 12 | 5,351 | **62.9%** | 2,210 |
| `what time is it` | 43 | 14,441 | 0.0% (fallback) | 4,482 |
| `tell me a joke` | 43 | 14,441 | 0.0% (fallback) | 4,482 |
| `do it again` | 43 | 14,441 | 0.0% (fallback) | 4,482 |

### Planner (`planner.py` — `NIKKI_PLANNER_SHORTLIST=false` vs `true`)

| Query | Tools | JSON chars | Est. tokens | Reduction |
|---|---:|---:|---:|---:|
| `remind me to call Alex tomorrow at 9 am` | 22 → 6 | 8,560 → 2,945 | 2,140 → 736 | **65.6%** |
| `open notepad and save the file` | 33 → 14 | 12,235 → 5,470 | 3,059 → 1,368 | **55.3%** |
| `switch to the github tab in chrome` | 32 → 16 | 11,298 → 5,299 | 2,824 → 1,325 | **53.1%** |
| `start a senior system design mock interview` | 20 → 7 | 7,886 → 2,530 | 1,972 → 632 | **67.9%** |
| `what is my cpu and battery status` | 20 → 4 | 7,633 → 1,299 | 1,908 → 325 | **83.0%** |
| `help me plan today and list my tasks` | 22 → 15 | 8,582 → 5,662 | 2,146 → 1,416 | **34.0%** |
| `compare laptop prices online` | 53 → 3 | 18,217 → 1,496 | 4,554 → 374 | **91.8%** |
| `open notepad, save a note, and add a todo` | 42 → 16 | 14,640 → 5,394 | 3,660 → 1,348 | **63.2%** |

## Verification

- **Combined pytest (10 files):** **194 passed, 2 failed in 16.62s**
  - All tests in `test_router_shortlist`, `test_planner_shortlist`,
    `test_request_router`, `test_request_router_residency`, `test_ai_router`,
    `test_planner`, `test_planner_ui`, `test_mcp_registry_scoping`, and
    `test_mcp_framework` passed.
  - Only failures: pre-existing unrelated `tests/test_routing_eval.py` timer
    tests (`test_timer_sets_a_reminder_and_says_how_long`,
    `test_short_timer_is_spoken_in_seconds`).
- **Ruff (all 4 P5-R6 files):** **All checks passed!**
- **`git diff --check` (all 4 P5-R6 files):** exit 0 (clean).

## Caveats and follow-ups

1. Register `NIKKI_ROUTER_SHORTLIST`, `NIKKI_ROUTER_SHORTLIST_LIMIT`,
   `NIKKI_PLANNER_SHORTLIST`, and `NIKKI_PLANNER_SHORTLIST_LIMIT` in
   `nikki/core/settings.py` (handled in the P5-R10 batch so
   `tests/test_settings.py::test_every_setting_the_code_reads_is_registered`
   stays green).
2. Minor safe asymmetry: router pads shortlisted results up to `limit` (12)
   with 0-score tools in original order; planner keeps only core helpers plus
   score > 0 tools (3–16 tools).
3. Live cold/warm CPU Ollama latency and full `scripts/router_eval.py` were not
   re-run in this pass.
