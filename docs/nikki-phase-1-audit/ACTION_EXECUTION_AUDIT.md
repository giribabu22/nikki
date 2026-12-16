# Action and Orchestration Audit

**Date:** 2026-12-16. This audit traces *User instruction → Intent → Context retrieval → Planning → Tool selection → Permission → Execution → Verification → Persistent result* through the code.

## 1. The pipeline, stage by stage

| Stage | Where it happens today | Works | Gap |
|---|---|---|---|
| **Instruction** | STT (`interaction/stt.py`) or typed text → `commands.handle` (`automation/commands.py:2108`) | Noise and low-confidence guard (`:2164-2179`); distress handling | About 20 ordered branches decide ownership ([CURRENT_ARCHITECTURE.md §1](CURRENT_ARCHITECTURE.md#1-one-spoken-turn-the-real-branch-order)) |
| **Intent** | Keyword `REGISTRY.match` (`core/intents.py:151-192`), the AI router (`ai/request_router.py:249-289`), the LLM planner (`ai/planner.py:1146`) | GPU router 183/189 (97%), 0 false actions; keyword path 109/189 (58%) [DOC `ROUTING_MEASUREMENTS.md`] | On CPU-only machines the router returns no model (`request_router.py:137-149`), so the keyword path is all there is |
| **Context retrieval** | Router: history **only if a pronoun appears** (`request_router.py:198-215`). Chat: `llm.build_context` (`ai/llm.py:490`) | Pronoun follow-ups resolved on GPU ("open notepad and put **it** on the right") | Named-entity follow-ups and stored facts are not offered to the router; reminders are not in `recall()` |
| **Planning** | Router: up to 3 tool calls (`request_router.py:549-581`); `everyday.run_steps` (`agent/everyday.py:764-814`). Agent: `TaskRunner` step loop | 23/24 multi-step cases on GPU [DOC `NIKKI_AI_FIRST_ROUTING_PLAN.md:211`] | No CPU model completed the 4-action agent fixture [DOC `AGENT_MEASUREMENTS.md:142-156`] |
| **Tool selection** | Model tool calls → `command_for` → English command → `REGISTRY.match` again (`request_router.py:370-381`, `planner.py:1359`) | Reuses every keyword handler | **Lossy:** typed arguments such as a time are flattened to text and re-parsed by regex |
| **Permission** | 6 layers ([CURRENT_ARCHITECTURE.md §4](CURRENT_ARCHITECTURE.md#4-permission-and-confirmation-six-layers)) | Agent approvals are hash-bound, single-use and time-limited (`agent/store.py:279-319`); MCP gate (`core/mcp/tool_executor.py:65-109`) | Rules differ per layer; the same action can be gated differently depending on which front end picked it |
| **Execution** | Intent handlers; agent adapters (`agent/adapters.py`, `apps.py`, `files.py`, `shell.py`, `browser_session.py`, `user_browser.py`); MCP servers (6) | Broad coverage: Windows UIA, Playwright browser, files with allowed write roots (`agent/policy.py:426-483`), Office documents | Intent handlers report success by default (§4) |
| **Verification** | `everyday.verify` (`agent/everyday.py:453-506`); agent `verifier.py` | Real state checks for reminders, notes, to-dos, windows, music, volume, clipboard, terminal and file tidy; one retry; rescue to the agent | Intents with no check are reported **`ok`** (`everyday.py:506`), not "unchecked" |
| **Persistent result** | `audit_log` (HMAC chain), `agent_tasks`, `agent_action_events`, journal `action` entries | 597 audit rows; 119 agent action events (92 verified, 27 failed) [DATA] | Everyday intents have no outcome record apart from the audit row and journal summary; the router's decisions live in memory only (`request_router.py:86`) |

## 2. Agent architecture (computer use)

- **Runner:** `agent/task_runner.py`. Step loop with a per-domain system prompt that marks page, window, file and tool text as untrusted (`:78-128`). A repeat guard stops loops (`:2194-2200`). The "stated intention is not a result" guard is described in `docs/AGENT_MEASUREMENTS.md`.
- **Control surface:** `agent/control.py`: start, stop, pause, resume, take control, steer.
- **Policy:** `agent/policy.py:772` (`classify`) returns ALLOW, ASK or NEVER per action:
  - card numbers are detected with a Luhn check (`:63-81`);
  - settings changes and cross-origin activations ask first (`:137-160`);
  - shell commands are tiered (`:486-561`);
  - file writes are limited to allowed roots (`:426-483`);
  - a human check (CAPTCHA) hands control back to the user (`:797-813`).
- **Approvals:** `agent/approvals.py` together with `store.create_approval`, `decide_approval` and `consume_approval`. A decision applies to one action hash, expires, and is consumed once (`store.py:279-319`).
- **Persistence:** `agent_tasks` (request, type, plan JSON, status, verdict) and `agent_action_events` (tool, HMAC of arguments, class, status, verdict) (`store.py:29-47`).

### Real outcomes [DATA]

30 tasks between 2026-12-09 and 2026-12-16:

| Type | Completed | Failed | Cancelled |
|---|---|---|---|
| research | 7 | 12 | 1 |
| interactive | **0** | 8 | 2 |

Failure categories among the 23 tasks that did not complete:

| Cause | Count | Kind |
|---|---|---|
| Search back end: SearXNG not configured (3) or unreachable (2), search site returned HTTP 403 (3) | 8 | Setup / infrastructure |
| "I couldn't read any of the pages" | 4 | Browser or network |
| "The model stopped answering" | 3 | Model availability |
| Model described the action instead of doing it | 2 | Model capability |
| Repeat guard stopped a loop | 2 | Model capability (guard worked) |
| Invalid tool arguments | 1 | Model capability |
| User stopped the task | 3 | — |

Most failures are **setup** (8) and **infrastructure** (7), not reasoning. A task that cannot search should fail before it starts, with "web search isn't set up", not after several steps.

## 3. Tool registry and contracts

- `agent/tool_registry.py` holds the most complete contract: adapter, action class (READ, NAVIGATE, INPUT, CONSEQUENTIAL, DESTRUCTIVE, SYSTEM), permission, risk and cost. Unknown tools default to DESTRUCTIVE (`:241-242`). This is good.
- The contract lacks **typed arguments** (the JSON schemas live separately in `ai/planner.py:28` and `agent/schemas.py`), a **verifier binding** (which check proves success) and an **idempotency flag** (is it safe to run twice?).
- Keyword intents (`core/intents.py:70-80`) carry name, risk, priority, matcher and handler, and take **raw text** only.

## 4. Specific defects found

| # | Defect | Evidence | Impact |
|---|---|---|---|
| A1 | Reminder, timer and other handlers return `ok=True` when nothing was done | `command_intents.py:891, 902, 913` (`ActionResult(..., detail="")`, `ok` defaults to `True`, `core/intents.py:60`) [PROBE: `('set_reminder', True, '')`] | The intent audit row records "ok" for a reminder that was never set. Only the everyday checker catches it |
| A2 | Unverifiable intents count as `ok` | `agent/everyday.py:506` | "All steps done" toasts and outcome counts overstate success |
| A3 | Structured tool arguments are flattened to English and re-parsed | `ai/planner.py:1359-1363`, `request_router.py:370-381` | Routing accuracy (97%) does not carry through to execution. Example: `tell me at 4 to join the client call` is routed to `REMIND_ONESHOT` (`ROUTING_MEASUREMENTS.md:15`), whose parser cannot read "at 4" |
| A4 | No duplicate-action guard for everyday actions | `ReminderStore.add` has no de-duplication (`reminders.py:201-211`); plan de-duplication only applies within one router decision (`request_router.py:560-563`) | A repeated STT final or a re-sent typed command creates two reminders or notes |
| A5 | Agent tasks interrupted by a crash stay in their last status, and resume is manual only | `store.get_resumable_task` is only called from `control.resume_task` (`control.py:434-460`) and the API (`api/app.py:563`); nothing runs at startup | After a crash Nikki never mentions the interrupted task; the user must remember to say "resume" |
| A6 | Saved workflows are not wired | `agent/workflow_store.py` (346 lines) is imported by no other module; `workflows` and `workflow_runs` hold 0 rows [DATA] | Repeating a verified sequence is not possible |
| A7 | Open questions are lost on restart | `ai/threads.py` has no persistence | A reminder's "done or later?" or a pending confirm disappears |
| A8 | Search setup is checked mid-task | Failure summaries [DATA] | Tasks fail after starting; the user hears a failure for what is really a missing setting |

## 5. Duplicate prevention, retries, verification, logging

| Mechanism | Present | Evidence |
|---|---|---|
| Plan-level de-duplication | Yes | `request_router.py:554-564` |
| Agent repeat guard | Yes | `task_runner.py:2194-2200` |
| Approval replay protection | Yes (single-use, hash-bound) | `store.py:312-319` |
| Idempotency keys for user actions | **No** | — |
| Retry | Once for window and music intents (`everyday.py:16-17, 633-640`); rescue to the agent (`:641`) | — |
| Verification | Per-intent checks (`everyday.py:453-506`); agent `verifier.py` | — |
| Audit log | HMAC-chained rows with `verify()` (`core/audit.py:77-78, 113-114, 133`) | 597 rows [DATA] |
| Debug and journal | `core/debug_log.py`, `ai/session_journal.py` | — |

## 6. Disconnected capabilities and the exact gap

| Capability A | Capability B | Missing link |
|---|---|---|
| To-do due-date parser (`mind/tasks.py:29-50`) | Reminder parser (`companion/reminders.py:62-103`) | Reminders do not reuse the date grammar, and neither has time of day |
| AI router's structured tool call | Keyword handler | Typed argument passing; today the call is converted to a string (A3) |
| Reminders (`reminders.json`) | Recall (`mind/recall.py:194-277`) and chat recall (`llm.py:610-613`) | Reminders are not a recall store; the journal is excluded from chat recall |
| Agent task store (`agent_tasks`) | Startup and agenda | No "interrupted task" proposal at startup (A5) |
| `WorkflowStore` | Task runner / router | Not imported anywhere (A6) |
| `memories.status`, `expires_at` | Every writer and reader | Never set and never filtered |
| Everyday verification | Intent handler results | Handlers do not report failure (A1) |
| Agenda (spoken delivery) | Reminder store | No delivery acknowledgement back to the store ([REMINDER_FEASIBILITY.md](REMINDER_FEASIBILITY.md)) |
| Research skill | Search provider setup | No pre-flight check (A8) |
| Request router | CPU-only machines | `pick_model` returns "" without a GPU; no measured CPU path ([PERFORMANCE_AUDIT.md](PERFORMANCE_AUDIT.md)) |

## 7. MCP integration

- 6 in-repo servers (`core/mcp/servers/`): agent browser, browser inspection, comms (off by default), dev tools, office, Windows automation.
- The executor checks permission, then risk (reversible or destructive actions ask first; destructive ones need UI approval), then applies a timeout and audits the result (`tool_executor.py:65-109`).
- Output is sanitised: MAC addresses and secret-like strings are redacted, tool-call markup is neutralised, and the result is wrapped in `<tool_output untrusted="true">` (`core/mcp/security/sanitizer.py:15-41`).
- The current MCP specification (latest schema `2026-07-28`) moves Tasks into an opt-in extension with durable handles [WEB]. Nikki's in-repo servers do not need it. Keep MCP as the boundary for out-of-process tools and do not rebuild it.
