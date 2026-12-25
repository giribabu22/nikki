# Memory and Continuity Audit

**Date:** 2026-12-16. Evidence tags are explained in [README.md](README.md#method). The scenario results come from the probe in [TEST_STRATEGY.md, Appendix A](TEST_STRATEGY.md#appendix-a-scenario-probe). The probe drives the real parsers, intent registry, stores and `llm.build_context`, with an isolated data directory and no model call.

## 1. Memory lifecycle

```mermaid
flowchart LR
  S[User speaks or types] --> REC["_record_user_turn<br/>commands.py:2034-2042"]
  REC --> H[history.txt]
  REC --> CV["conversation.jsonl<br/>40 turns + 400-char summary"]
  REC --> J["journal/*.jsonl<br/>user_said, actions, reminders"]
  REC --> PM{"NIKKI_PASSIVE_MEMORY<br/>default off"}
  PM -->|on| RX["regex facts<br/>semantic_memory.py:95-154"]
  S --> RF["REMEMBER_FACT<br/>command_intents.py:2147-2164"]
  CHAT[Chat reply] --> REFL{"reflection.py<br/>every 3 user turns, same flag"}
  REFL -->|on| LLMX[LLM-extracted facts + episode]
  RX --> M[(memories<br/>status always 'confirmed')]
  RF --> M
  LLMX --> M
  LLMX --> E[(episodic_memories)]
  M --> CTX["llm.build_context<br/>llm.py:490"]
  E --> CTX
  J --> DG[digests] --> CTX
  CV --> CTX
  CTX --> MODEL[Chat model]
```

## 2. Store inventory

| Store | Persistence | Written by | Read by | Retention | Evidence |
|---|---|---|---|---|---|
| Facts (`memories`, kind fact/decision/lesson) | SQLite | `REMEMBER_FACT`; passive regex (off by default); LLM reflection (off by default) | `build_context` (facts); `recall()`; "what do you know about me" | Low-importance facts unused for 180 days are pruned | [CODE] `semantic_memory.py:48, 302-381, 563-590`; `reflection.py:158` |
| Vectors (`memory_vectors`) | SQLite | On every fact write | `recall.search_vectors` | With the fact | [DATA] all 20 vectors are `hashed`/512; MiniLM never backfilled |
| Episodes (`episodic_memories`) | SQLite | Reflection ("conversation"), meetings, interviews, games | `build_context` (talked about, recent episodes), `recall()` | Age-based | [CODE] `llm.py:625-646`; [DATA] 43 episodes, all kind `conversation` |
| Conversation | `data/conversation.jsonl` | Every user turn and reply | Chat history (`build_history`) | Last 40 turns plus a rolling summary of dropped **user** lines, at most 400 chars | [CODE] `conversation.py:41-57, 193-304` |
| Session journal | `data/journal/*.jsonl` | Bus events: user said, Nikki said, actions, reminder fired | `recall()` (14 days), digests, day recap | Pruned by age | [CODE] `session_journal.py:112-130`; `recall.py:241-244` |
| Daily digests | `data/digests/` | `digests.refresh` on the tick | "continue", yesterday line in context | Until deleted | [CODE] `bubble.py:989-1002`, `recall.py:333-363` |
| Beliefs | `data/beliefs.jsonl` | Situation guesses and confirmations | `recall()` | — | [CODE] `mind/beliefs.py` |
| To-dos and notes | `data/notes.json` | `TODO_ADD`, `NOTE_ADD` | `recall()`, context `ongoing_tasks`, day plan | Until done or deleted | [CODE] `recall.py:269-276`; `llm.py:761-771` |
| Reminders | `data/reminders.json` | `REMIND_*` | Context `pending_reminders` (next 5 only) | Removed when fired | [CODE] `reminders.py:184-358`; `llm.py:656-680` |
| Profile | `data/profile.json` | Onboarding, CV import | Context `profile` | — | [CODE] `llm.py:576-584` |

## 3. Each lifecycle stage

| Stage | What exists | Gap |
|---|---|---|
| **Conversation storage** | Persisted across restarts. History keeps the last 40 turns and 8,000 chars. Turns from earlier sessions (after a 3-hour gap) keep only user lines, prefixed with "[N hours ago]" | Nothing indexes it for search. Once a turn leaves the 40-turn window only a 400-char summary remains. Not searchable by `recall()` |
| **Long-term memory** | SQLite facts with source, confidence, importance, status, timestamps and expiry (`core/db.py:21-38`) | `status` is never anything but `confirmed` (`semantic_memory.py:339`); `expires_at` is never set by any writer |
| **User preferences** | `prefers`, `likes` and `dislikes` predicates from "remember that I …" (`semantic_memory.py:50-83`) | No conflict handling (§5, Scenario C). Change words such as "now" or "instead" are not understood and end up inside the stored value |
| **Task state** | To-dos with due date, priority, estimate, slips (`mind/tasks.py`) | No "work in progress" state: nothing records "we paused X at step Y" |
| **Reminder persistence** | JSON file, survives restarts | See [REMINDER_FEASIBILITY.md](REMINDER_FEASIBILITY.md): removed before delivery; relative times only |
| **Memory extraction** | Explicit command (always). Regex and LLM extraction share `NIKKI_PASSIVE_MEMORY` (default **off**, `settings.py:90`) | Extracted facts are stored as `confirmed`, with no review step [PROBE] |
| **Memory retrieval** | `build_context` adds:<br>• the last 20 facts (or 6 recent + 6 relevant when the query has keywords);<br>• recent journal **actions and episodes** (`journal_recent`: last 25, narrowed to 5 recent + 3 relevant, `llm.py:590-601, 644`);<br>• recall hits from **episode, digest, belief, task and note** (limit 3);<br>• pending reminders (5), open tasks (5) and goals | The recall step in chat context excludes facts, the journal and reminders (`llm.py:610-613`). **The user's own past words** (`user_said`) reach the model only through the 40-turn chat history. `recall()` requires keyword overlap unless embeddings are on (`recall.py:284-313`), and embeddings are off on the low profile |
| **Follow-up resolution** | The router sends history only when the text contains a pronoun (`request_router.py:27, 198-200`). Contextual-action regexes are pronoun-based (`commands.py:1852-1896`). The thread store handles answers to Nikki's own questions | No entity tracking. "What about Rahul?" contains no pronoun, so it is plain chat [PROBE] |
| **Conflicting memories** | Exact duplicates are de-duplicated (`semantic_memory.py:323-332`) | Contradictions accumulate. [DATA] the live DB already holds repeated predicates: `interest`×4, `note`×5, `works_on`×3, `decision`×2 |
| **Memory updates** | "That's wrong, it's X" replaces the **most recent** fact only (`semantic_memory.py:461-498`) | Cannot update an older fact by name |
| **Cross-session access** | Facts, conversation, journal and digests all persist | Open questions (`threads.py`) and the agenda are in-memory, so "done or later?" is lost on restart |
| **Forgetting** | Forget this / today / about X / everything (`command_intents.py:2170-2345`) | "Forget about X" leaves the journal and digests, and says so honestly (`:2330`) |

## 4. Scenarios run against the code

### Scenario A: "Remind me to call Rahul tomorrow about AccessHub." Later: "What about Rahul?"

| Step | Result [PROBE] | Evidence |
|---|---|---|
| Intent match | `REMIND_ONESHOT` | `command_intents.py:966` |
| Parse | `parse_reminder(...)` → **None**. "Tomorrow" is not a duration | `reminders.py:62-103` |
| Through the AI router | `set_reminder(text='call Rahul tomorrow about AccessHub')` → command `remind me to call Rahul tomorrow about AccessHub` → parse **None** | `planner.py:1361-1363` |
| What Nikki says | "Say it like 'remind me in 10 minutes to stretch'." | `command_intents.py:907` |
| Stored | **Nothing**. Pending reminders: `[]` | — |
| Handler result | `ActionResult(intent='set_reminder', ok=True, detail='')`, reported as success | `command_intents.py:913` |
| With `NIKKI_ACTION_CHECKS` on (default) | The checker sees the reminder count unchanged and adds "That didn't work: nothing was added to your reminders." | `everyday.py:490-495, 643-644` |
| Same request with "at 5 pm" | Also **None** | [PROBE] |
| Control: "in 10 minutes" | Stored correctly | [PROBE] |
| "What about Rahul?" | No intent; classified as conversation; not a contextual action (no pronoun) | `commands.py:1899-1926` |
| Recall over all stores (had a relative reminder been set) | Finds only the journal line `set_reminder: call Rahul about AccessHub` | `recall.py:241-244` |
| Recall stores used in chat context | **Empty**: the journal is not among them | `llm.py:610-613` |
| Other context lines the chat model sees | `pending_reminders: ['call Rahul about AccessHub at 3:30 PM']`; `journal_recent: ['set_reminder: call Rahul about AccessHub (just now)']`; both only because the relative-form reminder was stored | `llm.py:590-601, 656-680` |

**Verdict: FAILS.** The reminder is never created. The parser handles relative durations only, and the structured tool call is flattened back into the same string.

Had it been created, "What about Rahul?" would be answered only if the chat model connects the name with the pending-reminder or recent-action line in its context. No deterministic path exists. Once the reminder fires it leaves the pending list, and the action line drops out of `journal_recent` after 25 newer actions.

**Fix direction:** R1, R2 and R6 in [FILE_LEVEL_ROADMAP.md](FILE_LEVEL_ROADMAP.md). The date parser that already handles "tomorrow" and weekdays for to-dos (`mind/tasks.py:29-50`) should be shared, and a time-of-day grammar added.

### Scenario B: "We stopped working on the Nikki memory implementation." Later: "Continue where we stopped."

| Step | Result [PROBE] | Evidence |
|---|---|---|
| First sentence: intent | None; classified as conversation → chat reply | `commands.py:2266` |
| Passive extraction | `[]`. No pattern covers stopping or pausing work (and it is off by default anyway) | `semantic_memory.py:95-111` |
| Stored | User turn in `conversation.jsonl` and the journal (`user_said`) | `commands.py:2034-2042` |
| After a restart | The statement is still in chat history; 4 hours later it appears as `[4 hours ago] …` | `conversation.py:241-304` |
| Second sentence: intent | **None.** The closest command at cutoff 0.65 is "continue from yesterday", but the handler phrases do not include "continue where we stopped" | `command_intents.py:2336` |
| Flow | Conversation → chat model with history | `commands.py:2266-2270` |
| If the "continue" intent were reached | `continue_from()` returns nothing ("I don't have anything from earlier to pick up from yet."). It looks only 1–7 days back, **never today**, and reads activity digests and open to-dos, not what was said | `recall.py:333-387` |
| `recall("nikki memory implementation")` | `[]`. User utterances are journal `user_said` entries, and recall searches only the journal kinds action, episode, goal and event | `recall.py:24, 241-244` |
| Chat context for the second sentence | `journal_recent` holds only the earlier reminder action; `recalled` is empty. The statement reaches the model **only** through chat history | [PROBE]; `llm.py:590-601` |

**Verdict: PARTIAL; depends on the chat model.** The only path that can work is the chat model reading its history and inferring the topic. That works on a capable model while the turn is still in the 40-turn window. On the 8 GB CPU target the chat model is SmolLM2-360M, and the answer would be at best a sentence about the topic, with no state to resume. Nikki has no record of "work item X: paused".

**Fix direction:** R7 (work-state memory), with the "continue" intent extended to read today's work state.

### Scenario C: "Remember that I prefer PostgreSQL." Later: "Which database do I prefer?"

| Step | Result [PROBE] | Evidence |
|---|---|---|
| Intent | `REMEMBER_FACT` (needs `personal_info`, granted by default) | `command_intents.py:2147-2164, 2252`; `permissions.py:69-80` |
| Parse | `('prefers', 'PostgreSQL')` | `semantic_memory.py:60-83` |
| Stored | Row `prefers / PostgreSQL / confirmed / voice / 1.0`; reply "Got it, I'll remember that." | `semantic_memory.py:318-357` |
| Question: intent | None; conversation → chat | — |
| Chat context | `semantic_facts: ['prefers: PostgreSQL']` | `llm.py:561-575` |
| `recall(question)` | `fact: prefers: PostgreSQL`, journal `remember_fact: prefers PostgreSQL` | `recall.py:280-319` |
| Then "remember that I prefer MySQL now" | **Both** stored: `['PostgreSQL', 'MySQL now']`, both `confirmed`; the word "now" ends up in the value | `semantic_memory.py:323-355` |
| A passive-style fact | Stored as `status='confirmed', source='inferred', confidence=0.7` | `commands.py:830-831`, `semantic_memory.py:339` |

**Verdict: WORKS in the base case, FAILS on update.** The fact reaches the model's context, so a competent chat model answers correctly. No deterministic answer exists, so on a 360M CPU model the quality is UNKNOWN (not measured). After a change of preference the model sees two contradictory "prefers" lines with no order or status.

**Fix direction:** R4 (supersede and conflict rules) and R5 (deterministic fact answers that need no model).

## 5. Root causes in the memory design

1. **Append-only facts with no reconcile step.** Mem0 (open-source SDK before April 2026) reconciled new facts with ADD/UPDATE/DELETE/NOOP. Letta keeps a small, editable core block. Nikki only appends (see [OPEN_SOURCE_RESEARCH.md](OPEN_SOURCE_RESEARCH.md)).
2. **Status is decorative.** The schema has `status`, `confidence` and `expires_at`. No writer sets a status other than `confirmed` or any `expires_at` value, and neither the context builder nor `recall()` filters or ranks facts by status or confidence. Retention uses `importance` only (`memory_record.py:62-72`).
3. **Recall is split by store, and chat context uses a subset.** Recent actions and pending reminders are listed, but nothing retrieves by topic across reminders, facts and the user's own past words. What the user said more than 40 turns ago is effectively gone.
4. **Continuity is modelled as activity time, not as work state.** "Continue" means "yesterday's app minutes", not "the thing we paused".
5. **Follow-ups are keyed on pronouns, not entities.** A named person or project is never linked back to the item that mentioned it.
6. **Semantic recall is off on the target hardware.** The low profile disables the embedding model (`embed_model.py:122`), and the live DB holds only hashed vectors. Keyword overlap is all that remains, so retrieval needs either exact words or a better lexical index. SQLite FTS5 is available (`docs/NIKKI_LOCAL_AI_AUDIT_2026-12-16.md` §4.1).
