# Reminder and Background Execution Feasibility

**Date:** 2026-12-16. Main files: `nikki/companion/reminders.py` (390 lines), the reminder intents in `nikki/automation/command_intents.py:882-969`, the tick in `nikki/ui/bubble.py:961-1019`, and the agenda in `nikki/ai/agenda.py`.

## 1. Lifecycle audit

| Stage | Current implementation | Status | Evidence | Gap |
|---|---|---|---|---|
| **Request interpretation** | Keyword intents `REMIND_ONESHOT`, `REMIND_RECURRING`, `REMIND_APP`, `TIMER_SET`, `SNOOZE_REMINDER`, `CANCEL_REMINDER`, `LIST_REMINDERS`. AI router tool `set_reminder(text)` | PARTIAL | `command_intents.py:963-969`; `planner.py:32-50, 1361-1363` | Free-form `text` only; no structured time argument |
| **Date and time resolution** | `parse_duration`: sums "N seconds/minutes/hours" and word numbers. `every N day/hour/minute` for recurring | **MISSING for absolute times** | `reminders.py:56-128`; [PROBE] "tomorrow" → None, "at 5 pm" → None | No "tomorrow", "tonight", weekday, "at 5", "17:30", date, or "next Monday at 9". `mind/tasks.py:29-50` already parses tomorrow, weekdays and ISO dates for to-dos |
| **Timezone** | Naive local `datetime.now()` stored as an ISO string without an offset | PARTIAL | `reminders.py:205, 209` | Wrong after a timezone or clock change; ambiguous around DST in regions that use it |
| **Persistence** | `data/reminders.json`, atomic save, `threading.Lock` | WORKING | `reminders.py:184-240`; `core/save.py` | No status field; no source utterance; no link to people or projects |
| **Scheduler registration** | None needed: the tick scans the file every 60 s | WORKING | `bubble.py:971-972`; `orchestrator.py:27` (`TICK_MS = 60_000`) | Fires up to 60 s late (documented, `reminders.py:8-9`) |
| **Restart recovery** | Pending entries survive. Overdue one-shots fire on the first tick; recurring ones jump to the next future slot | PARTIAL | `reminders.py:242-275` | Not told "while I was off"; overdue reminders fire without context |
| **Trigger execution** | `due()` **pops the entry from the file** and logs it as fired, *then* proposes it to the agenda | PARTIAL | `reminders.py:271-275`; `bubble.py:971-972` | "Fired" is recorded before "delivered" |
| **Notification delivery** | The agenda speaks it when the user is present and not in a meeting, merges due reminders, TTL 12 h, then opens a "done or later?" thread | PARTIAL | `reminders.py:159-181`; `agenda.py:1-25, 81` | The agenda is in-memory. A restart, crash or long lock past the TTL loses the reminder; it is already off disk. No Windows notification fallback |
| **Completion tracking** | "Done" → journal action `reminder_done`; "later" → a new one-shot reminder | PARTIAL | `commands.py:978-992` | Not recorded against the reminder; the thread is in-memory (`ai/threads.py`) |
| **Rescheduling** | Snooze re-adds the last fired text as a fresh one-shot | PARTIAL | `reminders.py:319-336` | Only the most recent; cannot move "the Rahul reminder to Friday" |
| **Cancellation** | Substring match on `what` across all kinds | WORKING | `reminders.py:338-358`; `command_intents.py:938-951` | Cancels every match without confirming when several match |
| **Listing** | `pending()` sorted; "my reminders" speaks the first 5 as `HH:MM` | WORKING | `reminders.py:301-317`; `command_intents.py:953-961` | Shows the time without the day, so a reminder for tomorrow reads like today |
| **Verification** | `everyday` compares the pending count before and after | WORKING | `everyday.py:490-495` | Handler reports `ok=True` on a parse failure ([ACTION_EXECUTION_AUDIT.md A1](ACTION_EXECUTION_AUDIT.md#4-specific-defects-found)) |
| **Recall integration** | Pending reminders (next 5) in chat context | PARTIAL | `llm.py:656-680` | Not in `recall()`; fired reminders vanish from context |
| **App-triggered** | "Remind me when I open VS Code to commit"; fires on focus events | WORKING | `reminders.py:131-156, 231-240, 277-299`; `ui_reactions.py:490-491` | — |
| **Tests** | 28 tests in `tests/test_reminders.py`, all passing [TEST] | — | — | None cover absolute times, restart reconciliation or delivery loss |

## 2. Is a simple persistent DB-backed scheduler enough?

**Yes.** A dedicated workflow engine is not justified.

| Requirement | DB-backed scheduler in the app process | Temporal (durable execution engine) |
|---|---|---|
| Single user, single desktop process | Fits; `core/single_instance.py` already enforces one instance | Built for distributed, multi-worker services |
| Survive restarts | Rows with a status field; reconcile on startup | Yes, but needs a running server and a database |
| Exactly-once delivery to a human | Outbox with status `pending → due → delivering → delivered → acked`; at-least-once delivery with an idempotent "already announced" check is enough for a spoken reminder | Activities are at-least-once too; idempotency is still the app's job |
| Resource cost on 8 GB, CPU-only | ~0 MB extra (SQLite already loaded) | A Go server process plus a persistence store. The dev server is a single binary [WEB], but it is still an extra always-on service |
| Windows installer | No change | A new service to ship, start and update |
| Delivery while the app is closed | Not possible in-process. Optional: register a Windows Task Scheduler task per reminder (EXPERIMENTAL) | Also not possible without a running worker |
| Licence | — | MIT [WEB], but the licence is not the problem; operational weight is |

Temporal, LangGraph checkpointers or Celery would add a service or a framework and still leave the hard parts in Nikki: time parsing, delivery acknowledgement and recall. The useful **patterns** to copy are an outbox with explicit states, idempotency keys and reconcile-on-start.

## 3. Proposed design (for Phase 2; not implemented)

### 3.1 Data

A new `reminders` component in `data/nikki.db`, migrated with the existing `Database.ensure_schema` (`core/db.py:181-189`). `reminders.json` is imported once and renamed `.migrated`, following the precedent in `semantic_memory.py:225-277`.

```sql
CREATE TABLE reminders (
  id TEXT PRIMARY KEY,
  what TEXT NOT NULL,
  due_at REAL,
  tz TEXT NOT NULL,
  local_due TEXT,
  repeat_seconds REAL,
  app_trigger TEXT,
  status TEXT NOT NULL,
  source_text TEXT,
  entities TEXT NOT NULL DEFAULT '[]',
  dedupe_key TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL,
  delivered_at REAL, acked_at REAL, attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX ix_reminders_due ON reminders(status, due_at);
```

| Column | Meaning |
|---|---|
| `due_at` | Epoch seconds (UTC); NULL for app-triggered reminders |
| `tz` | UTC offset at creation (from `datetime.now().astimezone()`). Named zones need `tzdata`, which the Windows build does not ship |
| `local_due` | The user-confirmed local date/time, e.g. "tomorrow 9:00 AM"; do not persist a guessed time before confirmation |
| `status` | `pending`, `due`, `delivered`, `acked`, `snoozed`, `cancelled` or `missed` |
| `source_text` | The original request |
| `entities` | Lower-cased names in the request (e.g. `rahul`, `accesshub`) for recall and follow-ups |
| `dedupe_key` | Normalised `what` plus the due minute, to block double creation |

### 3.2 State machine

```mermaid
stateDiagram-v2
  [*] --> pending: created (parse ok)
  pending --> due: tick, due_at <= now
  due --> delivered: agenda spoke it / toast shown
  due --> due: not deliverable yet (away, meeting)
  delivered --> acked: "done"
  delivered --> snoozed: "later" → new pending row
  pending --> cancelled: cancel
  due --> missed: app was closed at due time → announced on start as missed
  missed --> delivered
  pending --> pending: recurring → next slot
```

Rule: a row leaves `due` **only** when the agenda reports it was spoken, which needs a small callback from `agenda.py` for proposals that carry `data["reminder_id"]`. On startup, rows still in `due`, or `pending` and past due, are re-proposed with "While I was off, …".

### 3.3 Time understanding without a new dependency

A small grammar in `companion/reminders.py` covering the phrasings people actually use. It reuses `mind/tasks.parse_due` for dates and adds clock-time parsing. **Never silently invent an exact time.** Date-only requests must ask for a time; broad dayparts may offer a suggested time but must wait for explicit confirmation before creating the reminder:

| Phrase | Resolution |
|---|---|
| in 10 minutes / in an hour and a half | relative (existing) |
| at 5 / at 5 pm / at 17:30 / at 9:15am | today if still ahead, else tomorrow; bare "5" → the next 5 o'clock ahead, and the spoken confirmation says which |
| at 5 / at 5 pm / at 17:30 / at 9:15am | resolve to the next matching future time; state the exact day and time back before claiming it is saved |
| tomorrow / tonight / this evening / on Monday / next Friday / on 2026-12-20 | resolve the date only, then **ask** "What time should I remind you?"; retain the reminder text in an open thread |
| tomorrow morning / afternoon / evening / tonight | these are approximate time windows, not exact times. Offer a clearly labelled suggested time (e.g. morning → 9:00) and **wait for confirmation before creating** the reminder |
| no date or time ("remind me to call Rahul") | **ask** "When should I remind you?" through a thread, keeping the `what` |

`dateparser` was considered and rejected for the first step. It is a large dependency and too permissive (it reads "may" as a month). The grammar above is fully testable and lightweight. Exact times are stated back; date-only requests trigger clarification; approximate dayparts require confirmation of a suggested clock time. If the grammar proves too narrow after live use, re-evaluate.

### 3.4 Delivery channels

1. The agenda (existing), spoken when present.
2. An in-app toast (`ui/ui_toast.py`), already used by `everyday._toast`.
3. Optional, EXPERIMENTAL: a Windows notification and/or a one-shot Windows Task Scheduler entry for reminders due while Nikki is closed. This needs a spike on packaging and permissions before any commitment.

### 3.5 Effort and risk

| Item | Size | Risk |
|---|---|---|
| Time grammar + tests | S–M (1–2 days) | Low; pure functions |
| SQLite store with JSON import + status machine | M (2–3 days) | Medium: the agenda callback touches a shared module; keep `ReminderStore`'s public methods unchanged for callers |
| Startup reconcile + "while I was off" | S | Low |
| Structured `when` argument on `set_reminder` | S | Medium: changes the router tool schema, so re-run `scripts/ai_route_eval.py` with 0 false actions |
| Reminders in recall and follow-ups | S | Low |
| Windows Task Scheduler for closed-app delivery | M, spike | Medium: OS permissions and installer |

## 4. Background execution beyond reminders

The same 60 s tick runs about 15 jobs (`bubble.py:961-1019`). That is acceptable for one user, but:

- The tick does file I/O every minute: prune facts, episodes and the journal, and refresh digests. On a slow disk with 8 GB RAM, measure it before adding more ([PERFORMANCE_AUDIT.md](PERFORMANCE_AUDIT.md)).
- Nothing in the tick is durable except what the stores persist. Only reminders need delivery durability today; other proposals (special days, the weekly review) can be lost harmlessly or re-derived on the next tick.

