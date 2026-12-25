# File-Level Implementation Roadmap

- **Date:** 2026-12-16.
- **Status** reflects the original Phase 2 plan with implementation notes under individual items. See the [Phase 3 memory roadmap](PHASE_3_ROADMAP.md) for R14.
- **Approach:** minimum change, strangler-style, one green commit per item. Each item keeps the public behaviour that existing tests rely on.

**Rank columns:**
- **Impact:** user-visible benefit; High / Med / Low.
- **Complexity:** S / M / L (see [TECHNOLOGY_FEASIBILITY.md](TECHNOLOGY_FEASIBILITY.md)).
- **Risk:** chance of regressions.
- **Resource:** extra CPU or RAM on the 8 GB target.

## Ranked list

| Rank | ID | Item | Impact | Complexity | Risk | Resource | Priority |
|---|---|---|---|---|---|---|---|
| 1 | R1 | Absolute-time reminder parsing | High | S–M | Low | None | **P0** |
| 2 | R2 | Durable reminder lifecycle (SQLite outbox, delivery ack, startup reconcile) | High | M | Med | None | **P0** |
| 3 | R3a | Honest results for reminder/timer handlers | High | S | Low | None | **P0** |
| 4 | R13a | Secret-free child environments + `env:` classed as system | High (security) | S | Low | None | **P0** |
| 5 | R4 | Fact reconcile: supersede, conflicts, `proposed` status | High | M | Med | None | P1 |
| 6 | R5 | Deterministic answers for stored facts and preferences | Med–High | S | Low | None | P1 |
| 7 | R6 | Reminders and user turns in recall; named-entity follow-ups | High | M | Low | None | P1 |
| 8 | R7 | Work-state continuity ("continue where we stopped") | High | M | Low | None | P1 |
| 9 | R14 | FTS5 recall over SQLite facts and episodes, integrated with other recall sources | Med | M | Low | Low (disk) | P1 |
| 10 | R3b | "Unchecked" verdict instead of default `ok`; outcome eval | Med | S | Low | None | P2 |
| 11 | R9 | Agent step checkpoints + startup reconcile | Med | M | Med | None | P2 |
| 12 | R10 | Research pre-flight: search provider health | Med | S | Low | None | P2 |
| 13 | R11 | CPU routing benchmark → decision on a CPU router | Med | M (measurement) | Low | Measured | P2 |
| 14 | R8 | Idempotency keys for create-type actions | Low–Med | S | Low | None | P3 |
| 15 | R12 | Typed tool → handler binding; one policy entry point | Med (long-term) | L | Med–High | None | P3 |
| 16 | R13b | WS header token; required update checksum | Low–Med | S | Low | None | P3 |
| 17 | R15 | Test isolation for the Downloads-dependent tests | Low | S | Low | None | P3 |

## P0: Reliable reminders (proposed first Phase 2 slice) + mandatory security release gate

**Release gate:** R13a is P0 security work. Do not expose shell/MCP execution to ordinary users or ship a production build while S1/S2 remain open. The reminder slice may be developed first in a controlled development environment, but R13a must be closed before production/user rollout.

### R1. Absolute-time reminder parsing

- **Problem:** Scenario A fails. "Tomorrow", "at 5 pm" and weekdays are not understood ([MEMORY_AUDIT.md §4](MEMORY_AUDIT.md#scenario-a-remind-me-to-call-rahul-tomorrow-about-accesshub-later-what-about-rahul)).
- **Files:**

  | File | Change |
  |---|---|
  | `nikki/companion/reminders.py:56-103` | Add `parse_when(text, now)`, returning `(due_at, spoken_when)` or a "needs time" signal. Support time of day ("at 5", "5 pm", "17:30", "9:15am"), parts of day (morning, afternoon, evening, tonight) and dates. Reuse `mind/tasks.parse_due` (`tasks.py:41`) and `_next_weekday` (`:36`) for "tomorrow" and weekdays. `parse_reminder` tries the relative form first (unchanged), then the new one |
  | `nikki/companion/reminders.py:201-211` | `add()` accepts an absolute `due_at`. Keep `add(what, seconds)` working for current callers |
  | `nikki/automation/command_intents.py:904-913` | Use the new parser. Confirm with the resolved day and time ("Okay, tomorrow at 9 AM I'll remind you to call Rahul about AccessHub"). If no exact clock time is given, ask "What time should I remind you?" through a thread and retain the date and `what`; approximate dayparts may suggest a time but must wait for explicit confirmation before saving |
  | `nikki/ai/planner.py:32-50` and `:1361-1363` | Add an optional `when` string to the `set_reminder` tool, and map it to `remind me {when} to {what}`. This keeps the existing string route working. Making it typed is R12 |
  | `nikki/ai/request_router.py:49` | Update the system-prompt example to show `when` |

- **Tests (new):** `tests/test_reminder_time_parsing.py`, table-driven with a frozen `now`. Cases:
  - before and after the named hour ("at 5" at 16:00 vs 18:00);
  - midnight rollover;
  - date-only "tomorrow" asks for a clock time and creates no row until answered;
  - weekdays;
  - invalid input;
  - Scenario A end to end.

  Extend `tests/test_reminders.py` and re-run `tests/test_every_intent.py` on its own.
- **Acceptance:** A date-only Scenario A request asks for an exact time and creates no row until the user answers. A request with an explicit date and clock time creates one reminder. Approximate dayparts only create a reminder after the user confirms the suggested time. The spoken confirmation includes the resolved day and time. `scripts/ai_route_eval.py` on GPU shows no regression (0 false actions).

### R2. Durable reminder lifecycle

- **Problem:** `due()` removes the reminder before delivery (`reminders.py:271-275`). The agenda is in memory and drops proposals after 12 h without telling anyone (`agenda.py:139-146`). A restart, crash or long absence loses it.
- **Files:**

  | File | Change |
  |---|---|
  | `nikki/core/db.py:19-116` | Add a `reminders` table (schema in [REMINDER_FEASIBILITY.md §3.1](REMINDER_FEASIBILITY.md#31-data)) and a schema-version bump |
  | `nikki/companion/reminders.py:184-358` | `ReminderStore` is backed by the DB when one is given, with a one-time import of `reminders.json` (precedent: `semantic_memory.py:225-277`). `due()` marks rows `due` and returns ids. `mark_delivered(id)`, `ack(id)`, `snooze(id)` and `reconcile_on_start()` are new. The JSON path stays for tests that pass a file |
  | `nikki/companion/reminders.py:159-181` | `propose()` passes `data={"reminder_id": …}` |
  | `nikki/ui/ui_agenda.py:102` (calls `ai/agenda.py:160`) | After `agenda.delivered(...)`, mark any `reminder_id` in the delivered proposals as delivered |
  | `nikki/ui/bubble.py:971-972` | Unchanged call shape; reminders still in `due` and not deliverable are re-proposed on the next tick instead of being lost |
  | `nikki/automation/commands.py:978-992` | "Done" and "later" update the row (ack or snooze), not only the journal |
  | `nikki/core/state.py:68` | Construct `ReminderStore(db=self.db)` |
  | Startup (where `state` is built, `main.py` / `core/state.py`) | Call `reconcile_on_start()`. Overdue rows are proposed once as "While I was off: …" |

- **Tests (new):** `tests/test_reminder_lifecycle.py`:
  - create → restart (new store on the same DB) → still pending;
  - due → not delivered → restart → re-proposed;
  - delivered → not re-proposed;
  - recurring next slot;
  - JSON import idempotent;
  - concurrent tick and command (lock).
- **Acceptance:** no path removes a reminder before `delivered`. Killing the process at any point loses no reminder.

### R3a. Honest results for reminder and timer handlers

- **Files:** `nikki/automation/command_intents.py:882-913` (also `:891, :902` for timers). Return `ok=False` with a reason when nothing was created; `core/intents.py:56-61` already supports `ok`.
- **Tests:** extend `tests/test_reminders.py` so that a parse failure yields `ok=False` and an audit row reading not-ok.

### R13a. Keep secrets out of child processes

- **Problem:** S1 and S2 in [SECURITY_AUDIT.md](SECURITY_AUDIT.md#2-findings).
- **Files:**
  - `nikki/agent/shell.py:549`: allowlisted environment without `NIKKI_*` secrets;
  - `nikki/core/mcp/connection_manager.py:96`, `server_config.py:150`: the same;
  - `nikki/agent/policy.py:486-520`: any `env:` drive or `set`/`printenv`/`Get-ChildItem env:` goes to the system tier (ask);
  - `nikki/core/mcp/security/sanitizer.py`: redact the current values of known secrets wherever they appear.
- **Tests:** extend `tests/test_agent_policy.py` and `tests/test_agent_shell.py`; add a sanitiser test with fake values.

## P1: Memory that behaves like memory

### R4. Fact reconcile (supersede and conflicts)

**Files:**

| File | Change |
|---|---|
| `nikki/ai/semantic_memory.py:302-381` | Before insert:<br>(a) **single-valued predicates** (name, city, employer, works_at, prefers-within-a-category) supersede the older row;<br>(b) **change cues** ("now", "instead", "switched to", "no longer", "anymore") supersede and are **stripped from the value**;<br>(c) otherwise, when the same predicate has a different value, keep both and ask once ("You told me PostgreSQL before. Both, or just MySQL now?").<br>Inferred and reflection facts land as `status='proposed'` |
| `nikki/core/db.py` | Migration: `superseded_by TEXT`, `superseded_at REAL` on `memories`; nothing is deleted |
| `nikki/ai/llm.py:561-575`, `nikki/mind/recall.py:194-277` | Read only `status='confirmed'` and `superseded_by IS NULL`; show proposed facts only in the memory inspector |
| `nikki/ai/reflection.py:158`, `nikki/automation/commands.py:820-831` | Pass `status='proposed'` |
| `nikki/automation/command_intents.py:2147-2348` | "Yes, that's right" confirms a proposed fact; "what do you know about me" lists proposed facts separately |

**Tests:** extend `tests/test_semantic_memory.py` and `tests/test_memory_sqlite_migration.py`; add Scenario C update tests.

### R5. Deterministic answers for stored facts

- **Files:** `nikki/automation/command_intents.py`: a `RECALL_PREFERENCE` intent ("which/what X do I prefer/like/use", "what's my X"). It looks up confirmed facts by predicate and a category word, answers from the store, and passes the result to the chat model only for phrasing when a model is available.
- **Tests:** Scenario C passes with no model.

### R6. Recall that includes reminders and the user's own words; entity follow-ups

**Files:**

| File | Change |
|---|---|
| `nikki/mind/recall.py:194-277` | Add `reminder` items (pending + recently delivered) and journal `user_said` lines |
| `nikki/ai/llm.py:612` | Include `fact`, `reminder` and `journal` in chat recall stores, capped by tokens |
| `nikki/automation/commands.py:1867-1926` | A "what about / any news on / and \<Name\>?" pattern resolves a known entity (from reminders' `entities`, facts and to-dos) and answers deterministically ("You have a reminder tomorrow at 9 to call Rahul about AccessHub") |

**Tests:** Scenario A second sentence, before and after the reminder fires.

### R7. Work-state continuity

**Files:**

| File | Change |
|---|---|
| `nikki/ai/semantic_memory.py` or a small `nikki/mind/work_state.py` | `kind='work_state'` facts: topic, status (active/paused/done), last step, timestamp. Written by explicit phrases ("we stopped / paused / let's continue X later", "I'm working on X") |
| `nikki/automation/command_intents.py:2336` | Add "continue where we stopped / left off", "where were we" |
| `nikki/mind/recall.py:333-387` | `continue_from` includes **today** and the latest paused work state before digests |

**Tests:** Scenario B across a simulated restart.

**Status (2026-12-17):** implemented. Work states are rows in `agent_tasks` (schema v2 adds `project`, `session_id`, `checkpoint_json`, `interrupted_reason`, `last_activity_at`), not `kind='work_state'` facts, so agent runs and declared work share one model. `nikki/mind/work_state.py` holds steps, verified checkpoints, the status history and the parsers. New statuses: `waiting_user`, `interrupted`, `recoverable`. R7 also covers R9's startup reconcile: at startup, live tasks become `interrupted`, open approvals are voided, and a task becomes `recoverable` only when no action was left half-done. R9's remaining scope is per-step resume inside the runner. Tests: `tests/test_work_state.py`.

### R14. FTS5 lexical index

**Implemented on 2026-12-17, awaiting review.** The [Phase 3 report](PHASE_3_ROADMAP.md) records verification and limits. The original proposal also mentioned turns, journal and reminders. Those retain their existing access and retention rules through the recall adapters. FTS stores postings only for SQLite facts and episodes.

- `nikki/core/db.py` and `nikki/core/memory_fts.py` install, synchronize and repair the optional index.
- `nikki/ai/semantic_memory.py` and `nikki/ai/episodic_memory.py` prepare lazy imports and synchronize after writes.
- `nikki/mind/recall.py` ranks candidates alongside the other stores. `nikki/automation/command_intents.py` handles read-only topic requests.
- `tests/test_memory_fts.py` exercises migration, ranking, visibility, failure recovery, concurrency and spoken requests. `scripts/benchmark_memory_fts.py` compares the scan and FTS paths.

## P2: Honest automation and measured CPU behaviour

| ID | Files | Change | Tests |
|---|---|---|---|
| R3b | `nikki/agent/everyday.py:506`, `:600-648` | An "unchecked" verdict instead of "ok" when an intent has no check. Toasts say "done (not verified)". Outcome counters distinguish the two | `tests/test_everyday_steps.py` |
| R9 | `nikki/agent/store.py:29-47`, `nikki/agent/task_runner.py`, `nikki/agent/control.py:434-460`, startup | A `checkpoint_json` column per task (last verified step, pending approval). At startup, `running`/`planning` tasks become `interrupted`, and the agenda offers "I was in the middle of X. Resume?" | Kill-and-restart test with a scripted model |
| R10 | `nikki/agent/skills/` (research), `nikki/agent/task_runner.py` | Pre-flight: if no search provider is configured or it is unreachable, say so before planning | Fake provider tests |
| R11 | `scripts/ai_route_eval.py`, `scripts/measure_agent.py`, new `docs/LOW_RESOURCE_MEASUREMENTS.md` | CPU-only runs per [PERFORMANCE_AUDIT.md §6](PERFORMANCE_AUDIT.md#6-benchmark-methodology); then decide whether `request_router.pick_model` (`:137-149`) offers a CPU path | The benchmark itself |

## P3: Structural, after the above are stable

| ID | Files | Change |
|---|---|---|
| R8 | `nikki/companion/reminders.py`, `nikki/mind/tasks.py`, notes store | `dedupe_key` (normalised text + minute) rejects an identical create within 60 s |
| R12 | `nikki/ai/request_router.py:370-381`, `nikki/ai/planner.py:1359`, `nikki/core/intents.py:70-80`, `nikki/agent/tool_registry.py` | Intents may declare a typed `handle_args(state, **args)`. The router calls it directly when present, otherwise falls back to the string. Migrate the top 10 intents one at a time. All front ends then pass through one `policy.decide(tool, args, source)` |
| R13b | `nikki/api/app.py:307-317`, `nikki/core/updater.py:83-100` | Header-only WS token (with a deprecation period); require `sha256` |
| R15 | `tests/test_suggestion_flow.py`, the `tidy_offer` source | Inject the Downloads path |

## What is deliberately not on this list

- No new framework, server or vector database ([TECHNOLOGY_FEASIBILITY.md §2](TECHNOLOGY_FEASIBILITY.md#2-adopt--avoid-summary)).
- No multi-step agent promises on CPU-only machines.
- No wiring of `WorkflowStore` until action results are honest (R3) and verified.
- No change to the 20-branch turn order beyond the new intents. The order is tested and tuned (`tests/test_ai_router.py`, `test_every_intent.py`).
