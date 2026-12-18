# Capability Matrix

- **Date:** 2026-12-16
- **Target:** Windows, 8 GB RAM, CPU only.
- **Allowed statuses:** WORKING, PARTIAL, DISCONNECTED, MISSING, UNKNOWN.
- **Evidence:** every status cites source code, an executed probe or test, or a read-only data query (tags in [README.md](README.md#method)).
- **Status means behaviour on the target machine** unless the row says otherwise.

**Columns:**
- **Feasibility** points to the class in [TECHNOLOGY_FEASIBILITY.md](TECHNOLOGY_FEASIBILITY.md).
- **Priority** and **Roadmap** point to [FILE_LEVEL_ROADMAP.md](FILE_LEVEL_ROADMAP.md).

## Summary

| # | Capability | Status | Priority | Roadmap |
|---|---|---|---|---|
| 1 | Natural language understanding | PARTIAL | P0 / P2 | R1, R11 |
| 2 | Conversation continuity across sessions | PARTIAL | P1 | R7, R14 |
| 3 | Persistent user memory | WORKING | P1 | R4 |
| 4 | Preference memory | PARTIAL | P1 | R4, R5 |
| 5 | Follow-up references | PARTIAL | P1 | R6 |
| 6 | Tasks and reminders | PARTIAL | **P0** | R1, R2, R3a |
| 7 | Background scheduling | PARTIAL | **P0** | R2 |
| 8 | Restart recovery | PARTIAL | **P0** / P2 | R2, R9 |
| 9 | Multi-step planning | PARTIAL | P2 | R11 |
| 10 | Browser research and automation | PARTIAL | P2 | R10 |
| 11 | Windows app automation with approval | PARTIAL | P2 / P3 | R3b, R12 |
| 12 | File and document operations | WORKING | — | — |
| 13 | Unified tool execution | DISCONNECTED | P3 | R12 |
| 14 | Action verification | PARTIAL | **P0** / P2 | R3a, R3b |
| 15 | Failure recovery | PARTIAL | P2 | R3b, R9, R10 |
| 16 | Proactive assistance | WORKING | P0 (durability via R2) | R2 |
| 17 | Local AI execution | PARTIAL | P2 | R11 |
| 18 | CPU/RAM optimisation | PARTIAL | P2 | R11 |

**Totals:**
- WORKING: 3
- PARTIAL: 14
- DISCONNECTED: 1
- MISSING: 0 as whole capabilities (sub-parts below are MISSING)
- UNKNOWN: 0 as whole capabilities (several measurements are UNKNOWN)

## Details

### 1. Natural language understanding: PARTIAL

**Evidence:**
- 253 registered intents matched by phrase or regex in priority order (`core/intents.py:151-192`) [PROBE].
- The AI-first router scores 97% (183/189, 0 false actions) **on the GPU** [DOC `ROUTING_MEASUREMENTS.md`].
- On the CPU-only target, `pick_model` returns no model (`ai/request_router.py:137-149`), so routing is the keyword path: 58% (109/189) [DOC].
- "Tomorrow", "at 5 pm" and weekdays are not parsed for reminders [PROBE].

**Gap:**
- Time expressions in reminders: **MISSING**.
- Named-entity follow-ups: **MISSING**.
- CPU router accuracy and latency: **UNKNOWN**.

**Feasibility:**
- Deterministic grammar (C1, C4): FEASIBLE.
- CPU router (C5): EXPERIMENTAL.
- Fine-tuned small router (C6): FEASIBLE WITH CONDITIONS.

### 2. Conversation continuity across sessions: PARTIAL

**Evidence:**
- `data/conversation.jsonl` survives a restart [PROBE].
- The last 40 turns are kept. Turns from an earlier session (gap ≥ 3 h) keep user lines only, prefixed "[N hours ago]" [PROBE]; dropped turns become a 400-char summary (`ai/conversation.py:41-57, 241-304`).
- Open questions (`ai/threads.py`) and the agenda (`ai/agenda.py:81`) are in memory only.

**Gap:**
- No search over older turns; no work-state record.
- "Continue where we stopped" matches no command, and `continue_from` ignores today (`mind/recall.py:333-363`) [PROBE].

**Feasibility:** FEASIBLE (C8, C10).

### 3. Persistent user memory: WORKING

**Evidence:**
- SQLite `memories` with provenance fields (`core/db.py:21-38`).
- `REMEMBER_FACT` stores and confirms [PROBE].
- Forget commands work.
- `test_semantic_memory.py`, `test_memory.py`, `test_memory_record.py` and `test_memory_sqlite_migration.py` pass [TEST].
- 20 facts in the live DB [DATA].

**Gap:**
- `status` is always `confirmed` and `expires_at` is never set (`ai/semantic_memory.py:339`).
- Passive extraction is off by default (`core/settings.py:90`).

**Feasibility:** FEASIBLE (C7).

### 4. Preference memory: PARTIAL

**Evidence:**
- "Remember that I prefer PostgreSQL" → `prefers: PostgreSQL` in chat context [PROBE].
- A later "prefer MySQL now" keeps both, with "now" stored in the value [PROBE].

**Gap:**
- No supersede or conflict handling.
- No deterministic answer, so the answer depends on the chat model. On the 360M CPU model the quality is **UNKNOWN**.

**Feasibility:** FEASIBLE (C7, C13, C14).

### 5. Follow-up references: PARTIAL

**Evidence:**
- Pronoun follow-ups: the router sends recent turns when a pronoun is present (`ai/request_router.py:27, 198-215`), but only on the GPU.
- Contextual-action regexes cover "it/that/this" (`automation/commands.py:1867-1926`).
- Threads answer Nikki's own questions (`ai/threads.py`).

**Gap:**
- "What about Rahul?" is not contextual and goes to chat [PROBE].
- Reminders are not in `recall()` (`mind/recall.py:194-277`).

**Feasibility:** FEASIBLE (C11).

### 6. Tasks and reminders: PARTIAL

**Evidence:**
- Relative reminders work [PROBE]; app-triggered and recurring reminders work [TEST `test_reminders.py`, 28 pass].
- To-dos with due dates work (`mind/tasks.py:29-50`).

**Gap:**
- Absolute-time reminders: **MISSING** [PROBE].
- The handler reports `ok=True` when nothing is created (`automation/command_intents.py:913`) [PROBE].
- Listing shows `HH:MM` without the day.

**Feasibility:** FEASIBLE (C1, C2, C15).

### 7. Background scheduling: PARTIAL

**Evidence:**
- A 60-second tick in the UI process (`ui/bubble.py:961-1019`; `core/orchestrator.py:27`) fires reminders (`:971-972`), digests, pruning and proactive checks.

**Gap:**
- Due reminders are popped before delivery (`companion/reminders.py:271-275`).
- The agenda is in memory with a 12-hour TTL (`companion/reminders.py:160`; `ai/agenda.py:139-146`).
- No delivery while the app is closed: **MISSING**.

**Feasibility:**
- In-process durable outbox (C2): FEASIBLE.
- Closed-app delivery (C3): EXPERIMENTAL.

### 8. Restart recovery: PARTIAL

**Evidence:**
- Reminders, facts, conversation and agent tasks persist.
- Overdue one-shot reminders fire on the first tick (`companion/reminders.py:242-275`).
- Agent resume exists but is manual (`agent/control.py:434-460`).

**Gap:**
- No startup reconcile for agent tasks left `running`.
- Threads and agenda are lost.
- Nothing says "while I was off".

**Feasibility:** FEASIBLE (C2, C18).

### 9. Multi-step planning: PARTIAL

**Evidence:**
- On the GPU the router plans up to 3 steps: 23/24 multi-step cases [DOC `NIKKI_AI_FIRST_ROUTING_PLAN.md:211`].
- `everyday.run_steps` (`agent/everyday.py:764-814`).
- Agent `TaskRunner` step loop.
- On CPU no model completed the 4-action fixture [DOC `AGENT_MEASUREMENTS.md:142-156`].

**Gap:** a reliable CPU multi-step agent is NOT FEASIBLE UNDER CURRENT CONSTRAINTS (C20). Cloud-assisted is FEASIBLE WITH CONDITIONS (C21).

**Feasibility:** C20, C21.

### 10. Browser research and automation: PARTIAL

**Evidence:**
- Playwright agent browser and the user's browser over CDP (`agent/browser_session.py`, `agent/user_browser.py`); research tests pass [TEST].
- Live tasks [DATA]: research 7 completed / 12 failed / 1 cancelled; interactive 0 completed / 8 failed / 2 cancelled.
- The main failure causes are search setup or availability (8) and unreadable pages (4).

**Gap:**
- No pre-flight check for the search provider.
- No failure trace for "couldn't read any of the pages".

**Feasibility:** FEASIBLE (C22).

### 11. Windows app automation with approval: PARTIAL

**Evidence:**
- UIA adapters and MCP Windows server.
- The policy asks before consequential actions (`agent/policy.py:772`).
- Approvals are hash-bound and single-use (`agent/store.py:279-319`).
- Window intents are verified and retried once (`agent/everyday.py:16-17, 453-506`).
- `test_ui_automation.py`, `test_agent_apps.py` and `test_agent_approvals.py` pass [TEST].

**Gap:**
- Live completion rate of multi-step interactive tasks is 0/10 [DATA]; that type includes browser forms.
- The approval rules differ by front end.
- On CPU, step latency is 7.6–18.9 s [DOC].

**Feasibility:**
- Single-step everyday actions: FEASIBLE (exists).
- Multi-step on CPU: C20.

### 12. File and document operations: WORKING

**Evidence:**
- File tools with allowed write roots and recycle-bin deletes (`agent/policy.py:426-483`).
- Office MCP server.
- `test_agent_files.py`, `test_agent_files_a5.py`, `test_file_goal.py` and `test_office_server.py` pass [TEST].

**Gap:**
- Live success rate **UNKNOWN** (not separated in task data).
- Read output is sanitised; writes stay inside allowed roots.

**Feasibility:** exists.

### 13. Unified tool execution: DISCONNECTED

**Evidence:** these pieces each have their own contract, and the router-to-handler path converts typed arguments to English and back:

- 4 front ends: keyword intents, AI router, planner, agent runner;
- 2 tool registries (`agent/tool_registry.py`, `core/mcp/tool_registry.py`);
- the planner's `TOOL_DEFINITIONS` (`ai/planner.py:28`);
- 6 permission layers.

Conversion sites: `ai/request_router.py:370-381`, `ai/planner.py:1359-1363` ([CURRENT_ARCHITECTURE.md §2-4](CURRENT_ARCHITECTURE.md)).

**Gap:** typed binding; a single policy decision point.

**Feasibility:** FEASIBLE WITH CONDITIONS (C16, C17).

### 14. Action verification: PARTIAL

**Evidence:**
- Real checks for reminders, notes, to-dos, windows, music, volume, clipboard and file tidy (`agent/everyday.py:453-506`).
- Agent verifier; 92 verified and 27 failed action events [DATA].

**Gap:**
- Intents with no check count as `ok` (`agent/everyday.py:506`).
- Handlers report `ok=True` on failure (`automation/command_intents.py:891, 902, 913`).
- Routing eval does not check outcomes.

**Feasibility:** FEASIBLE (C15).

### 15. Failure recovery: PARTIAL

**Evidence:**
- One retry for window and music intents, then rescue to the agent (`agent/everyday.py:633-641`).
- Agent repeat guard (`agent/task_runner.py:2194-2200`).
- "That didn't work" message (`agent/everyday.py:643-644`).

**Gap:**
- No pre-flight for research.
- No step checkpoint.
- Interrupted tasks are not offered for resume.

**Feasibility:** FEASIBLE (C18, C22).

### 16. Proactive assistance: WORKING

**Evidence:**
- Agenda gating (presence, meetings, merge, TTL), suggestions and triggers, special days, day recap.
- `test_agenda*.py`, `test_suggestions.py`, `test_triggers.py` and `test_digests.py` pass.
- `test_suggestion_flow.py`: 2 environment-dependent failures (Downloads folder) [TEST].

**Gap:**
- Not durable: proposals are lost on restart.
- For reminders this is a correctness problem (capability 7).
- Test isolation (R15).

**Feasibility:** FEASIBLE (C2).

### 17. Local AI execution: PARTIAL

**Evidence:**
- On the GPU dev machine: router 97%; LiteRT Gemma process 547 MB RSS observed [PROBE].
- On the low profile: SmolLM2-360M chat (`ai/smol_brain.py:26`); no router (`ai/request_router.py:137-149`); embeddings off (`mind/embed_model.py:122`).
- CPU agent runs failed the fixture [DOC].

**Gap:**
- CPU chat quality and first-token latency: **UNKNOWN**.
- LiteRT on CPU: **UNKNOWN**.

**Feasibility:** EXPERIMENTAL for routing and chat on CPU (C5); NOT FEASIBLE for the multi-step agent (C20).

### 18. CPU/RAM optimisation: PARTIAL

**Evidence:**
- Low/balanced/high profiles (`core/resources.py:18-62`) adjust STT, embeddings, context length, camera FPS and 3D anti-aliasing.
- One resident Ollama model under 12 GB (`ai/ollama_manager.py:514-540`).
- Command layer import: 0.84 s, 77 MB [PROBE].

**Gap:**
- Whole-app RSS on 8 GB and cold start: **UNKNOWN**.
- No budgets or targets in CI.
- The 60-second tick does pruning every minute.

**Feasibility:** FEASIBLE (measurement R11; targets in [PERFORMANCE_AUDIT.md §5](PERFORMANCE_AUDIT.md#5-proposed-performance-targets-for-an-8-gb-cpu-only-reference-pc)).

## Sub-components with their own status

| Component | Status | Evidence |
|---|---|---|
| Saved workflows (`agent/workflow_store.py`, 346 lines) | DISCONNECTED | Imported by no module; `workflows` and `workflow_runs` have 0 rows [DATA] |
| Memory `status` / `expires_at` fields | DISCONNECTED | Schema only (`core/db.py:29, 37`); never set or read for facts |
| To-do date parser ↔ reminder parser | DISCONNECTED | `mind/tasks.py:29-50` vs `companion/reminders.py:62-103` |
| Agent task resume ↔ startup | DISCONNECTED | `store.get_resumable_task` used only by manual resume and the API |
| Reminder delivery acknowledgement | MISSING | `due()` pops before delivery (`companion/reminders.py:271-275`) |
| Work-state memory | MISSING | No writer or reader exists |
| Named-entity tracking | MISSING | No entity fields on reminders, facts or turns |
| Persistent open questions (threads) | MISSING | `ai/threads.py` has no save or load |
| Lexical full-text recall | MISSING | SQLite FTS5 available [PROBE] but unused |
| Semantic recall on the low profile | DISCONNECTED | Embedding model off on low (`mind/embed_model.py:122`); live vectors are all `hashed`/512 [DATA] |
| Research pre-flight | MISSING | 8 of 23 non-completed tasks were search setup or availability [DATA] |
| Router on CPU | UNKNOWN | Never measured |
| Secret-free tool environments | MISSING | `agent/shell.py:549`; `core/mcp/connection_manager.py:96` |
