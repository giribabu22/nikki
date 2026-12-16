# Phase 1 Final Report

- **Date:** 2026-12-16
- **Code audited:** `main` at `d3893cc8`
- **Status:** Phase 1 complete. **Phase 2 has not started**; it waits for explicit approval.

## The short answer

Nikki is not missing a framework or a bigger model. It is missing **five small, reliable links** between parts that already exist:

1. **Time understanding for reminders.**
2. **A delivery record for what is due.**
3. **An honest result for every action.**
4. **Memory that updates instead of piling up.**
5. **A way back to "what we were doing".**

All five run without a model, on an 8 GB CPU-only PC, with no new dependency.

## 1. Why does Nikki feel disconnected?

Because a request's fate depends on which of about 20 ordered branches catches it, and the branches do not share state. Evidence: [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md).

- The same request "remind me…" can be caught by:
  - a regex intent;
  - a GPU-only AI router, which converts its structured call back into English and re-parses it;
  - a planner;
  - the agent.

  Each has its own tool list and its own confirmation rule.
- What one part learns, the next does not see:
  - reminders are not in recall;
  - a named person is not linked to anything;
  - "continue" reads yesterday's app minutes, not the conversation;
  - preferences accumulate without replacing each other.
- When an action fails, the handler often reports success (`ok=True`), so the system around it cannot react.
- On the target hardware the component that makes Nikki feel intelligent, the AI-first router, is switched off (`request_router.py:137-149`).

## 2. What are the root causes?

| # | Root cause | Evidence |
|---|---|---|
| RC1 | **Reminder time parsing covers relative durations only**, and the model's structured call is flattened back to the same string | [PROBE]; `companion/reminders.py:62-103`; `ai/planner.py:1361-1363` |
| RC2 | **Delivery is not durable**: due reminders leave disk before they are spoken; the agenda is in memory with a 12-hour TTL | `companion/reminders.py:271-275`; `ai/agenda.py:139-146` |
| RC3 | **Results are optimistic**: handlers default to `ok=True`; unverifiable intents count as `ok` | `core/intents.py:60`; `agent/everyday.py:506` |
| RC4 | **Memory is append-only**: no supersede, no conflict check, inferred facts become `confirmed` | `ai/semantic_memory.py:302-381, 339` |
| RC5 | **Retrieval is split**: chat context lists recent actions and pending reminders, but nothing retrieves by topic across reminders, facts and the user's own earlier words | `ai/llm.py:590-613`; `mind/recall.py:194-277` |
| RC6 | **No work-state concept**: "continue" means yesterday's activity digest | `mind/recall.py:333-387` |
| RC7 | **Parallel execution tracks**: 4 front ends, 2 registries, 6 permission layers, a lossy string round trip | [CURRENT_ARCHITECTURE.md §2-4](CURRENT_ARCHITECTURE.md) |
| RC8 | **The CPU target was never measured end to end**: the router is disabled on CPU, and CPU agent runs fail | `docs/AGENT_MEASUREMENTS.md:142-156`; `request_router.py:137-149` |

## 3. What already works?

These are proven by tests, probes or data, and are worth protecting:

- **Explicit memory:** "remember that…", "what do you know about me", forget commands, SQLite storage with provenance fields [PROBE, TEST].
- **Relative, recurring and app-triggered reminders**, timers and to-dos with due dates [TEST `test_reminders.py` 28/28].
- **Conversation persistence across restarts**, with time-gap awareness [PROBE].
- **Proactive delivery etiquette:** presence and meeting gating, merging, daily limits [TEST `test_agenda*.py`].
- **Everyday action checks**, with real state checks for reminders, notes, to-dos, windows, music, volume, clipboard and tidy [CODE `everyday.py:453-506`].
- **Agent safety:**
  - an ALLOW/ASK/NEVER policy;
  - hash-bound single-use approvals;
  - untrusted-content framing and sanitiser;
  - card-number and human-check handling [TEST: policy, approvals, injection guards].
- **Security basics:** loopback-only token API, DPAPI keystore, HMAC-chained audit log [CODE, TEST].
- **Office and file operations** within allowed roots [TEST].
- **GPU routing quality:** 97% with 0 false actions [DOC].
- **Test discipline:** 1,013 of 1,015 audited tests pass; the two failures are a known test-isolation issue [TEST].

## 4. What can be improved?

Ranked by **impact first**, then **low complexity, low risk and low resource use**. Details in [FILE_LEVEL_ROADMAP.md](FILE_LEVEL_ROADMAP.md).

| Rank | Improvement | Impact | Complexity | Risk | Resource | Fixes |
|---|---|---|---|---|---|---|
| 1 | **R1** Absolute-time reminders ("tomorrow", "at 5", weekdays) + ask for a missing time | High | S–M | Low | None | RC1, Scenario A |
| 2 | **R2** Durable reminder lifecycle: SQLite rows with status, delivery acknowledgement, "while I was off" | High | M | Medium | None | RC2 |
| 3 | **R3a** Honest `ok=False` for reminder and timer failures | High | S | Low | None | RC3 |
| 4 | **R13a** Keep secrets out of shell and MCP child processes; `env:` asks first | High (security) | S | Low | None | S1, S2 |
| 5 | **R4** Supersede and conflict rules for facts; inferred facts as `proposed` | High | M | Medium | None | RC4, Scenario C, S3 |
| 6 | **R6** Reminders and user turns in recall; "what about \<name\>" answers | High | M | Low | None | RC5, Scenario A follow-up |
| 7 | **R7** Work-state memory; "continue where we stopped" | High | M | Low | None | RC6, Scenario B |
| 8 | **R5** Deterministic answers to "which X do I prefer" | Medium–High | S | Low | None | Scenario C on small models |
| 9 | **R14** SQLite FTS5 lexical recall | Medium | M | Low | Low (disk) | RC5 on low-RAM PCs |
| 10 | **R3b** "Unchecked" verdict + outcome evaluation | Medium | S | Low | None | RC3 |
| 11 | **R9** Agent step checkpoints + startup reconcile | Medium | M | Medium | None | Restart recovery |
| 12 | **R10** Research pre-flight for the search provider | Medium | S | Low | None | 8/23 agent failures |
| 13 | **R11** CPU-only benchmark → decide on a CPU router | Medium | M | Low | Measured | RC8 |
| 14 | **R8** Idempotency keys for create actions | Low–Medium | S | Low | None | Duplicate prevention |
| 15 | **R12** Typed tool binding + one policy entry point | Medium (long-term) | L | Medium–High | None | RC7 |
| 16 | **R13b** WS header token; mandatory update checksum | Low–Medium | S | Low | None | S4, S5 |
| 17 | **R15** Test isolation for the Downloads-dependent tests | Low | S | Low | None | CI reliability |

## 5. Which technologies should be adopted?

Only what is already present or in the standard library ([TECHNOLOGY_FEASIBILITY.md §2](TECHNOLOGY_FEASIBILITY.md#2-adopt--avoid-summary)):

| Technology | Use in Nikki |
|---|---|
| **SQLite** (already the main store, WAL) | Reminder rows with status, fact status and supersede, work state, agent checkpoints |
| **SQLite FTS5** (verified available) | Lexical recall without embeddings |
| **Stdlib `datetime`** with UTC epochs and the local offset | Time handling. `zoneinfo` would need `tzdata`, which the Windows build does not ship |
| **Ollama, one resident model** | Optional chat or router |
| **Playwright** 1.65.2 | Keep, and add failure traces |
| **MCP SDK** 2.3.0 | Keep |

**Patterns adopted, not runtimes:**
- Mem0's reconcile step;
- Letta's core block;
- Hermes' FTS5 session search;
- Temporal's outbox, idempotency and reconcile-on-start;
- LangGraph's per-step checkpoint;
- MindRoom's secret-free tool workers.

## 6. Which technologies should be avoided?

| Technology | Reason |
|---|---|
| Temporal | An always-on server for one user's timers |
| LangGraph runtime | A rewrite of a working runner (2,621 lines) |
| Letta server | Retired V1 server; needs Postgres/Redis and capable models |
| Mem0 runtime | An LLM + embedder call per memory write on CPU; LLM-led deletes are a documented failure mode |
| MindRoom | Needs a Matrix homeserver |
| OpenClaw / Hermes as a base | Different product shape and runtime |
| Separate vector databases (Chroma, Qdrant) | Unnecessary at single-user scale |
| Multi-agent orchestration | Multiplies model calls on a CPU that struggles with one |
| Celery / Redis / APScheduler | The existing tick plus an indexed due-time query is enough |
| `dateparser` for now | Large and permissive; revisit only if real phrasings escape the grammar |

## 7. What runs on low-resource hardware?

| Runs well on 8 GB CPU-only | Evidence |
|---|---|
| Every deterministic feature: intents, reminders (after R1/R2), to-dos, notes, facts and preferences (after R4/R5), follow-ups (after R6), continuity (after R7), FTS recall (R14) | Microsecond-to-millisecond functions; command-layer import 0.84 s / 77 MB [PROBE] |
| STT `base.en`, Kokoro or the light voice | Low-profile defaults; Kokoro ~0.5 GB, 1–1.7 s per line on CPU [DOC] |
| SmolLM2-360M chat | Fits; **quality UNKNOWN**, so measure it before relying on it |

| Needs measurement before any promise | Why |
|---|---|
| A CPU router (`qwen2.5:1.5b`, trimmed tool groups) | ~4,100-token prompt [PROBE]; accuracy and latency UNKNOWN |
| LiteRT Gemma on CPU; whole-app RSS; cold start | UNKNOWN |
| Whisper `small` (Telugu/Hindi) on CPU | UNKNOWN |

| Not feasible on this hardware as a reliable feature | Evidence |
|---|---|
| Multi-step computer-use agent with a local model | 0 fixture completions; 7.6–18.9 s per step [DOC] |

## 8. What is the minimum architecture for reliability?

No new layers. Four rules applied to the existing modules:

```mermaid
flowchart TB
  U[Utterance] --> D{Deterministic<br/>intent + grammar}
  D -->|matched| H[Handler]
  D -->|no match| M{Model available?}
  M -->|yes| R[Router / chat]
  M -->|no| C[Small chat or honest fallback]
  R --> H
  H --> P[Policy check]
  P --> X[Execute]
  X --> V{Verify against state}
  V -->|ok / failed / unchecked| L[(SQLite: rows with status<br/>reminders, facts, work state,<br/>agent checkpoints, FTS)]
  L --> T[60 s tick: due rows → agenda]
  T --> A[Agenda speaks] -->|delivered callback| L
  S[Startup] -->|reconcile: overdue, interrupted| L
  L --> CTX[Context and recall<br/>reads confirmed, unsuperseded rows]
```

1. **The core assistant never needs a model.** Reminders, to-dos, facts, preferences, follow-ups and "continue" have deterministic paths. Models improve phrasing and coverage, but correctness never depends on them.
2. **One store of record with explicit status.** Anything that must survive a restart is a SQLite row whose status changes only when the matching event happens (created, due, delivered, acknowledged; proposed, confirmed, superseded; running, interrupted).
3. **Every action reports a verified result:** `ok`, `failed` or `unchecked`, never an optimistic default. Spoken confirmations follow the verified result.
4. **Reconcile on start:** overdue reminders and interrupted tasks are announced once, never lost and never duplicated.

The longer-term cleanup (typed tool binding and one policy entry point, R12) fits inside this picture without changing it.

## 9. Which exact files should change?

For the P0 and P1 items:

| File | Items | Change |
|---|---|---|
| `nikki/companion/reminders.py` | R1, R2, R8 | Time grammar; DB-backed store with status; delivery ack; reconcile; dedupe key |
| `nikki/automation/command_intents.py` (882-969, 2147-2348) | R1, R3a, R4, R5, R7 | Reminder confirmations with day and time, ask for a missing time, honest `ok`; preference answers; "continue where we stopped" |
| `nikki/core/db.py` | R2, R4, R14 | `reminders` table; `superseded_by` / `superseded_at` on memories; FTS5 tables |
| `nikki/core/state.py:68` | R2 | `ReminderStore(db=…)` |
| `nikki/ui/ui_agenda.py:102`, `nikki/ai/agenda.py:160` | R2 | Mark delivered reminders |
| `nikki/ui/bubble.py:971-972` | R2 | Re-propose undelivered due rows (call shape unchanged) |
| `nikki/automation/commands.py` (820-831, 978-992, 1867-1926) | R2, R4, R6 | Ack and snooze rows; passive facts proposed; "what about \<name\>" |
| `nikki/ai/planner.py` (32-50, 1361-1363), `nikki/ai/request_router.py:49` | R1 | Optional `when` on `set_reminder` |
| `nikki/ai/semantic_memory.py` (302-381) | R4, R7 | Supersede, conflict, proposed status; work-state kind |
| `nikki/ai/reflection.py:158` | R4 | Proposed status |
| `nikki/ai/llm.py` (561-575, 612) | R4, R6 | Read confirmed, unsuperseded facts; include fact, reminder and journal stores in recall |
| `nikki/mind/recall.py` (194-277, 333-387) | R6, R7, R14 | Reminder and user-turn items; today's work state; FTS query |
| `nikki/mind/tasks.py` (29-50) | R1 | Shared date helpers (reused, not changed in behaviour) |
| `nikki/agent/shell.py:549`, `nikki/core/mcp/connection_manager.py:96`, `nikki/core/mcp/server_config.py:150`, `nikki/agent/policy.py:486-520`, `nikki/core/mcp/security/sanitizer.py` | R13a | Allowlisted child environment; `env:` asks; secret-value redaction |

**New test files:**
- `tests/test_reminder_time_parsing.py`
- `tests/test_reminder_lifecycle.py`
- scenario acceptance tests for A, B and C
- `tests/fixtures/outcome_cases.jsonl`

## 10. What is the first Phase 2 task?

**"Reliable reminders": a vertical slice of R1 + R2 + R3a, proven by the Scenario A acceptance tests.**

| Criterion | Why this first |
|---|---|
| Impact | Reminders are the most basic promise of a personal assistant, and today the most natural phrasing ("tomorrow", "at 5") silently fails |
| Evidence | Reproduced by the probe; the root cause is in 3 functions |
| Risk | Low to medium: pure-function parser, plus a store that keeps its public methods; existing 28 reminder tests remain the regression net |
| Resources | Zero: no model, no dependency, one indexed query per minute |
| Unlocks | R6 (reminders in recall, "what about Rahul?") and the outcome-evaluation pattern used by everything after it |

**Done when:**
1. "Remind me to call Rahul tomorrow about AccessHub" creates a reminder for tomorrow and says so.
2. A missing time triggers a question instead of a failure.
3. A failed parse reports `ok=False`.
4. Killing and restarting Nikki at any point loses no reminder, and one that came due while Nikki was off is announced once on start.
5. `ruff`, the reminder and intent tests, and the routing eval (0 false actions) are green.

**Recommended second task:** R13a, keeping secrets out of shell and MCP child processes. It is small, separate from the reminder slice, and closes the most important security finding.

## Requested decisions

Recommended defaults are in brackets.

1. **Approve Phase 2 starting with "Reliable reminders" (R1 + R2 + R3a)?** [yes]
2. **Default hours for vague times:** morning 9:00, afternoon 14:00, evening 18:00, tonight 20:00. Always say the resolved time back. [accept]
3. **Delivery while Nikki is closed** (Windows Task Scheduler / native toast) stays an EXPERIMENTAL spike, not part of the first slice. [agree]
4. **"Memo"** was interpreted as jagoff/memo; say if a different project was meant ([OPEN_SOURCE_RESEARCH.md §6](OPEN_SOURCE_RESEARCH.md#6-memo)).
5. **An 8 GB CPU-only reference machine** (real laptop or Hyper-V VM) for the measurements marked UNKNOWN: is one available?

Phase 1 ends here. No implementation has begun.
