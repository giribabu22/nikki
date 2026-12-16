# Nikki Phase 1: Evidence-Based Audit, Feasibility Research and Production Readiness

- **Date of audit and research:** 2026-12-16
- **Code audited:** `main` at `d3893cc8` (clean working tree at the start)
- **Phase:** 1 only. Research, investigation, verification, documentation and planning.
- **Changed:** nothing in the application. No dependency was installed, nothing was deployed, and no setting or data file was modified. The only new files are the documents in this folder.

## Documents

| # | Document | What it answers |
|---|---|---|
| 1 | [README.md](README.md) | Scope, method, evidence rules, headline findings |
| 2 | [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md) | How a request really flows today: branches, tool front ends, permission layers, state stores, background work |
| 3 | [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md) | The 18 required capabilities: status, evidence, feasibility, gap, priority |
| 4 | [MEMORY_AUDIT.md](MEMORY_AUDIT.md) | The memory lifecycle, and Scenarios A, B and C run against the real code |
| 5 | [ACTION_EXECUTION_AUDIT.md](ACTION_EXECUTION_AUDIT.md) | Instruction → intent → plan → tool → permission → execution → verification → result |
| 6 | [REMINDER_FEASIBILITY.md](REMINDER_FEASIBILITY.md) | The reminder lifecycle, and whether a DB-backed scheduler is enough (it is) |
| 7 | [PERFORMANCE_AUDIT.md](PERFORMANCE_AUDIT.md) | 8 GB CPU-only feasibility, measured numbers, targets, benchmark method |
| 8 | [SECURITY_AUDIT.md](SECURITY_AUDIT.md) | Controls present, gaps, prototype vs production readiness |
| 9 | [OPEN_SOURCE_RESEARCH.md](OPEN_SOURCE_RESEARCH.md) | OpenClaw, Hermes Agent, Letta, MindRoom, Mem0, Memo, LangGraph, Temporal, Playwright, MCP |
| 10 | [TECHNOLOGY_FEASIBILITY.md](TECHNOLOGY_FEASIBILITY.md) | A feasibility class per capability; technologies to adopt or avoid |
| 11 | [FILE_LEVEL_ROADMAP.md](FILE_LEVEL_ROADMAP.md) | Exact files, changes, DB/API changes, tests and risks per improvement |
| 12 | [TEST_STRATEGY.md](TEST_STRATEGY.md) | How Phase 2 proves each improvement; the reproducible scenario probe |
| 13 | [PHASE_1_FINAL_REPORT.md](PHASE_1_FINAL_REPORT.md) | Answers to the 10 final questions, ranked recommendations, first Phase 2 task |

## Method

Every status in these documents rests on one of these evidence types:

| Tag | Meaning |
|---|---|
| **[CODE]** | Read in the source, cited as `path:line` (relative to the repo root) |
| **[PROBE]** | Executed by the scenario probe against the real modules, with an isolated `NIKKI_DATA_DIR`, no model calls and no audio. The source and output are in [TEST_STRATEGY.md](TEST_STRATEGY.md#appendix-a-scenario-probe) |
| **[TEST]** | An existing pytest file executed during this audit (see below) |
| **[DATA]** | A read-only query (`mode=ro`) against the owner's `data/nikki.db`. Only counts and categories are reported, never personal content |
| **[DOC]** | An earlier measurement document in `docs/`, named where used |
| **[WEB]** | Public documentation, read on 2026-12-16 and linked in [OPEN_SOURCE_RESEARCH.md](OPEN_SOURCE_RESEARCH.md) |

### Tests executed in this audit

| Batch | Files | Tests | Result |
|---|---|---|---|
| Memory, reminders, conversation, threads, agenda, digests, tasks, routing, planner, everyday checks, agent store, policy, approvals, injection guards, audit, keystore, permissions, API, resume, follow-ups | 35 | 712 | **712 passed** |
| Agent apps, files, research, shell, task runner, verifier, file goal, office server, suggestions, triggers, UI automation | 14 | 303 | **301 passed, 2 failed** |

The two failures are `tests/test_suggestion_flow.py::test_nothing_is_proposed_when_nothing_is_due_or_stores_are_missing` and `::test_repeated_dismissals_quiet_a_kind_then_it_may_return`. Both are environment-dependent: the `tidy_offer` trigger reads the real Downloads folder (239 items on this machine). This failure was already recorded on 2026-12-16, before this audit. It is a test-isolation defect, not a product bug.

The full suite (over 10 minutes) and `tests/test_every_intent.py` were not run.

### Hardware note

The requirement targets an **8 GB RAM, CPU-only Windows PC**. This audit ran on the development laptop: i7-13650HX, 31.7 GB RAM and an RTX 4060 Laptop GPU with 8 GB. CPU-only numbers come from `docs/AGENT_MEASUREMENTS.md` (measured 2026-12-06 with `--cpu-only`). Nothing was re-benchmarked here: no models were loaded, so the owner's running instance was not disturbed. Where a CPU-only number does not exist, the status is **UNKNOWN** and [PERFORMANCE_AUDIT.md](PERFORMANCE_AUDIT.md) says how to measure it.

## Headline findings

1. **Scenario A fails at the first step.** "Remind me to call Rahul tomorrow about AccessHub" sets no reminder. The reminder parser understands only relative durations ("in 10 minutes"). It does not understand "tomorrow", "at 5 pm" or weekdays, and the AI router's structured call is turned back into the same English string [PROBE]. A date parser for "tomorrow" and weekdays already exists, but only for to-dos (`nikki/mind/tasks.py:29-50`).
2. **Scenario C works in its basic form, but conflicts are not handled.** The preference is stored and reaches the chat model's context. Saying "I prefer MySQL now" afterwards stores a second preference beside the first, and both stay `confirmed` [PROBE].
3. **Scenario B depends entirely on the chat model.** "Continue where we stopped" matches no command. The "continue" feature reads yesterday's activity digest and never looks at today or at what was said [PROBE].
4. **On the target hardware the intelligent routing turns itself off.** The AI-first router needs a GPU with 5.5 GB free (`nikki/ai/request_router.py:137-149`). On an 8 GB CPU-only PC it returns no model, and routing falls back to the keyword path, which scored 58% (109/189) in `docs/ROUTING_MEASUREMENTS.md`. The 97% result applies only to the GPU machine.
5. **Routing is evaluated, but outcomes are not.** The routing eval counts "tell me at 4 to join the client call" as routed to `REMIND_ONESHOT`, but that handler cannot parse "at 4". When it fails, it still returns `ok=True` [PROBE].
6. **Capabilities exist but run on parallel tracks.** The pieces are:
   - 4 tool-calling front ends;
   - 2 tool registries;
   - 6 permission layers;
   - about 20 routing branches in `commands.handle`;
   - state split across SQLite and about 40 JSON/JSONL files.

   This structure, more than any missing model, is why Nikki feels disconnected ([CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md)).
7. **Proactive delivery is not durable.** Due reminders are removed from disk *before* they are spoken, and the agenda that holds them is in-memory only. A restart or a long screen lock can lose a reminder silently.
8. **Agent tasks fail mostly for setup reasons, not reasoning.** 30 tasks were recorded between 2026-12-09 and 2026-12-16; 20 failed and 3 were cancelled [DATA]. The largest cause is the search back end: SearXNG not configured or unreachable, or HTTP 403 from the search site.
9. **The security posture is good for a prototype.** It includes:
   - an API bound to loopback only, with a bearer token;
   - a DPAPI keystore;
   - an HMAC-chained audit log;
   - approvals bound to a hash, single-use and time-limited;
   - untrusted-content tagging.

   It is not yet production-grade ([SECURITY_AUDIT.md](SECURITY_AUDIT.md)). The most important gap: agent shell commands inherit Nikki's environment, including the LLM API key and fallback passphrase. `Get-ChildItem env:` is classed as a read-only command that needs no approval, and the output sanitiser misses PowerShell's table format [PROBE, fake values only].

## Relation to earlier documents

- `docs/NIKKI_LOCAL_AI_AUDIT_2026-12-16.md` (same day) covers models, the Project Brain, LoRA and the GPU budget. This audit does not repeat that material.
- That audit left one item open: whether passive facts are stored as `proposed`. **They are not.** Every fact is written as `confirmed`, including facts inferred from conversation (`nikki/ai/semantic_memory.py:339`) [PROBE].

## Privacy of this folder

These documents contain no content from the owner's memory, conversations, tasks or settings, only counts and failure categories. The scenario names (Rahul, AccessHub, PostgreSQL) come from the Phase 1 brief.
