# Current Architecture (as built, 2026-12-16)

This document describes what the code does, not what the plans intended. Every claim cites `path:line`. The process and package inventory is in `docs/NIKKI_LOCAL_AI_AUDIT_2026-12-16.md` §1 and is not repeated here.

## 1. One spoken turn: the real branch order

`nikki/automation/commands.py:2108-2292` (`handle`) tries these branches **in order**. The first branch that claims the turn ends it.

| # | Branch | Lines | Uses a model? |
|---|---|---|---|
| 1 | Empty text; may finalise a streaming task | 2117-2125 | no |
| 2 | Muted: only a wake phrase gets through | 2129-2145 | no |
| 3 | Crisis-level distress: fixed supportive reply | 2147-2162 | no |
| 4 | Low-confidence STT or stray noise: "say that again" | 2164-2179 | no |
| 5 | Record the user turn (history, passive memory, conversation, bus) | 2181, 2034-2042 | no |
| 6 | Silent-mode toggles | 2184 | no |
| 7 | Mute or "quiet for N minutes" | 2187-2204 | no |
| 8 | **Answer to an open question** (threads) | 2208 | no |
| 9 | Quick agent controls (stop, pause, resume a task) | 2211-2216 | no |
| 10 | Intents allowed to run immediately | 2218-2225 | no |
| 11 | Streaming early start of an agent task | 2227-2234 | no |
| 12 | Distress: gentle reply | 2236-2248 | chat model |
| 13 | "Go on" after an interrupted reply | 2250 | chat model |
| 14 | **Contextual action** (pronoun patterns) → LLM planner with tools | 2253-2257 | tools model |
| 15 | **AI-first request router** | 2259-2263 | Ollama router model |
| 16 | Conversation → chat reply | 2266-2270 | chat model |
| 17 | **Keyword intent dispatch** | 2272-2275 | no |
| 18 | "Did you mean …?" | 2277-2285 | no |
| 19 | AI reply as fallback, with tools if the text looks like an action | 2287-2290 | chat or tools model |
| 20 | Offline report | 2292 | no |

Consequences:

- **Three different model-driven decision points** (14, 15 and 19) can each pick tools, with different prompts, tool lists and safety rules.
- **What happens depends on which branch fires first**, and that in turn depends on machine state. Branch 15 is skipped silently when no router model is available (`nikki/ai/request_router.py:258-260`), which is always the case on a CPU-only PC (§5).
- Every branch is reasonable on its own. Together they make behaviour hard to predict, and nothing records *which* branch handled a turn apart from the trace text.

```mermaid
flowchart TD
  U[Utterance] --> G{Guards 1-7}
  G -->|claimed| END[Done]
  G --> T{Open question? 8}
  T -->|yes| ANS[Thread answer handlers<br/>commands.py:933-1490]
  T --> Q{Quick control / live intent 9-11}
  Q --> C{Pronoun-shaped contextual action? 14}
  C -->|yes| PL[AIPlanner tool loop<br/>ai/planner.py:1146]
  C --> R{AI-first router available? 15}
  R -->|GPU model| RR[request_router.decide<br/>tool call → English command]
  RR --> EV[everyday.run_steps<br/>REGISTRY + verify]
  R -->|no model| CH{Conversation? 16}
  CH -->|yes| LLM[Chat reply]
  CH --> KW[REGISTRY.dispatch 17]
  KW -->|no match| FB[Did you mean / AI fallback / offline 18-20]
```

## 2. Four tool-calling front ends

| Front end | Where | Input it understands | How it executes |
|---|---|---|---|
| Keyword intents | `nikki/core/intents.py:151-192` (`REGISTRY.match`, highest priority first, substring or regex) and `:206-273` (`dispatch`) | Fixed phrases and regexes; 253 registered intents once `commands` is imported [PROBE] | Handler with the raw text |
| AI-first router | `nikki/ai/request_router.py:249-289` (`decide`), `:443-581` (`plan`, `plan_all`) | Free language via Ollama tool calling, up to 3 calls | **Turns the structured call back into an English command** (`command_for`, `:370-373` → `ai/planner.py:1359-1363`), then re-matches it with the keyword `REGISTRY` |
| LLM planner | `nikki/ai/planner.py:1146` (`AIPlanner`), `nikki/automation/commands.py:1535` (`_plan_with_tools`) | Free language via the chat endpoint's tool calling | Maps tools to the same English commands |
| Computer-use agent | `nikki/agent/task_runner.py` (2,621 lines), `nikki/agent/control.py` | A goal, run step by step | Adapters (browser, windows, files, shell, user browser, MCP) under `agent/policy.py` |

MCP tools run through a separate executor (`nikki/core/mcp/tool_executor.py:65-109`) with its own permission, risk and confirmation checks.

**The round trip from structure to string is lossy.** The router may produce `set_reminder(text='the report at 5 pm')` (`request_router.py:49`). That becomes `"remind me to the report at 5 pm"` (`planner.py:1363`), and the keyword handler then parses it with a parser that only knows relative durations (`companion/reminders.py:62-103`). The structured understanding is discarded before execution. Scenario A in [MEMORY_AUDIT.md](MEMORY_AUDIT.md) shows the result.

## 3. Tool metadata: two registries and two schemas

| Registry | File | Contents |
|---|---|---|
| Agent tool specs | `nikki/agent/tool_registry.py:19-262` | `ToolSpec(name, adapter, action_class, permission, risk, cost)` for planner, browser, windows, user-browser, MCP and overlay tools. An unknown name defaults to `DESTRUCTIVE`/`MEDIUM` (`:241-242`), which is a safe default. |
| MCP tool registry | `nikki/core/mcp/tool_registry.py` (372 lines) | Tools discovered from MCP servers |
| Planner tool schemas | `nikki/ai/planner.py:28` (`TOOL_DEFINITIONS`) | JSON-schema tools offered to models (filtered by `_permitted`, `:888`) |
| Intent registry | `nikki/core/intents.py:301` (`REGISTRY`) | Name, risk, priority, matcher, handler |

There is no single contract that says "tool X takes these typed arguments, needs this permission, is verified this way, and is idempotent or not". The pieces of that contract exist, but in four places.

## 4. Permission and confirmation: six layers

| Layer | File | What it decides |
|---|---|---|
| Consent grants | `nikki/core/permissions.py:69-80` (`DEFAULT_PERMISSIONS`), `:163` (`is_granted`) | Feature-level on/off, e.g. `personal_info` on, `browser_agent` off, `comms_send` off |
| Intent risk + confirm thread | `nikki/core/intents.py:227` | MEDIUM/HIGH from a non-voice source, or `confirm_voice` intents, ask first |
| Router ask-first | `nikki/ai/request_router.py:347-351, 408-440` | Some intents ask unless the wording clearly asks for the action |
| Agent policy + approvals | `nikki/agent/policy.py:772` (`classify`), `nikki/agent/approvals.py`, `nikki/agent/store.py:279-319` | ALLOW / ASK / NEVER per action. Approvals are bound to the action hash, expire and are consumed once |
| MCP security | `nikki/core/mcp/security/{permission_manager,risk_engine,confirmation_manager}.py` | Per-tool validation, a reversible/destructive gate, a UI dialog for destructive actions |
| UI automation policy | `nikki/automation/ui_policy.py` | Which apps may be clicked or typed into |

The strongest controls are in the agent layer. The intent layer, which handles everyday reminders, notes and memory, relies on risk labels and the source of the request.

## 5. Model availability decides behaviour

| Component | Requires | On an 8 GB CPU-only PC | Evidence |
|---|---|---|---|
| AI-first router | `qwen2.5:7b` loaded, or ≥ 5,500 MB free GPU memory. CPU models only with `NIKKI_AI_FIRST_SMALL` | **No model**, so branch 15 never runs | `request_router.py:20-23, 137-149, 258-260` |
| Chat | LiteRT Gemma (local mode) or SmolLM2-360M Q8 via Ollama, or cloud | SmolLM2-360M on CPU | `ai/smol_brain.py:26`, `ai/local_brain.py` |
| Embeddings | MiniLM ONNX | **Off** on the low profile. Local FTS5 and keyword recall need no model. | `nikki/mind/embed_model.py`, `nikki/mind/recall.py` |
| Context window (LiteRT) | — | 2,048 tokens on the low profile | `nikki/ai/local_llm_server.py:49` |

## 6. Where state lives

**SQLite `data/nikki.db`** (`nikki/core/db.py:19-116`, `nikki/agent/store.py:29-47`, `nikki/core/audit.py`): `memories`, `memory_vectors`, `episodic_memories`, `habits`, `habit_events`, `workflows`, `workflow_runs`, `agent_tasks`, `agent_action_events`, `action_approvals`, `audit_log`. WAL mode, one shared connection behind an `RLock` (`core/db.py:125-140`).

**JSON and JSONL files** in `data/` [DATA: directory listing]. About 40 files, including:

| File | Owner | What it holds |
|---|---|---|
| `reminders.json`, `reminders_fired.json` | `companion/reminders.py:39-40` | Pending reminders; a 2-day fired log |
| `notes.json` | `companion/notes.py` + `mind/tasks.py` | Notes, to-dos and tasks (due date, priority, estimate) |
| `conversation.jsonl` | `ai/conversation.py` | Last 40 turns plus a rolling summary |
| `journal/*.jsonl` | `ai/session_journal.py` | Event log (user said, Nikki said, actions, reminders) |
| `digests/` | `mind/digests.py` | Daily summaries |
| `beliefs.jsonl` | `mind/beliefs.py` | Guesses and confirmations |
| `suggestions.jsonl`, `proposed_tasks.json` | `mind/suggestions.py`, `mind/projects.py` | Proactive log; suggested tasks |
| `profile.json`, `permissions.json`, `interviews.json`, … | various | Profile, consent, Interview Buddy |

**In memory only:** the agenda (`nikki/ai/agenda.py:81`), open questions (`nikki/ai/threads.py`, which has no persistence), the router's recent decisions (`request_router.py:86`) and the turn trace (`core/orchestrator.py`).

### R14 memory retrieval

`nikki/mind/recall.py` supplies both the topic inspector and LLM context. It searches SQLite facts (including decisions and lessons) and episodes through `nikki/core/memory_fts.py`. The existing adapters still read reminders, journal entries, digests, notes, tasks, projects and beliefs. User utterances require an explicit `said` store request. A conversation saved as an episode is searchable. Raw turns and journal files are never copied to the index.

#### Storage and upgrade

`Database` uses WAL where available, a reentrant lock, a ten-second busy timeout and `BEGIN IMMEDIATE` for writes. After the normal memory migrations, `ensure_memory_schema` probes FTS5 and checks a separate `schema_versions` entry, `memory_fts` v2. The memory schema stays at v2. The first install, including an upgrade from the draft v1 index, builds both indexes and records the version in one transaction. A rollback preserves the source rows and previous derived state.

| Source | FTS5 table | Indexed columns in BM25 weight order |
|---|---|---|
| `memories` | `memories_fts` | predicate (1), value (2), content (0.5) |
| `episodic_memories` | `episodic_fts` | kind (0.5), content (1) |

The source IDs are text primary keys. FTS rowids join to SQLite rowids, with text IDs retained for identity. Each source has insert, indexed-column/rowid update and delete triggers. They append only a source tag and rowid to `memory_fts_queue(seq, tbl, rid)` in the same transaction as the change. Direct triggers on virtual tables could block saves and forget operations when FTS is broken. An external-content delete also needs the original tokens. Keeping old text in the queue would retain forgotten content.

On engines supporting `contentless_delete`, the index stores postings without a second text copy. A sync deletes affected postings, reindexes any surviving source rows and clears the queue atomically. Older FTS5 engines use external content and rebuild the affected table on sync. Native stores sync immediately after commit. Search and startup drain pending changes from interrupted syncs and direct SQL writes. A search pins a read snapshot across both sources and falls back if another commit arrived between sync and that snapshot. Metadata such as status, importance, expiry and conflict links comes from live rows.

#### Search, privacy and recovery

- Native stores finish lazy JSON migration before the first lookup. Ordinary searches take up to 200 candidates by default, increasing the bound for larger requested result counts. More than 200 similar matches can hide a useful lower-ranked row. Explicit history and opt-in fuzzy modes retain the scan to match rendered replacement names or vector-only hits.
- Input is limited to 512 characters, 16 unquoted terms and four quoted phrases. Unicode tokens become bound MATCH values. Terms use OR and prefix matches with light plural normalization. Quoted phrases require ordered adjacent tokens. With mixed input, phrases are mandatory and other words contribute to ranking. Prefixes can overmatch. There is no general synonym model. Topic requests handle a few common question forms, and optional embeddings still support paraphrases.
- FTS relevance combines visible token coverage (80%) with relative BM25 strength (20% of the coverage score). Final scoring takes the strongest of exact overlap, 0.9 times lexical relevance and 0.6 times optional cosine similarity, then applies importance and a 30-day recency half-life with a floor. The best result per store and rendered text survives.
- Only the user's facts qualify. The semantic path labels superseded, expired, disputed and inferred rows and reduces their ordinary importance. Direct and vector searches exclude expired, superseded and proposed rows. Episode recall retains its 90-day window. Existing preference, follow-up and work-state logic remains authoritative. The last implementation task lookup checks up to 50 recent R7 tasks without resuming them.
- No evidence, credentials from configuration, vectors or approval records are added as search fields. Postings can reveal words. Protect the database, WAL and backups as private data. FTS secure deletion is requested where available. A failed sync can leave postings until recovery. Live joins exclude missing rows. This does not provide forensic erasure.
- Opening checks object presence, FTS integrity and source consistency. A missing object triggers a rebuild. A failed search due to database corruption gets one rebuild attempt. Operational failures, unavailable FTS, JSON stores and unsupported store combinations retain the safe scan. Only exception types are logged. A silent change to otherwise valid postings may require an explicit rebuild. Source database corruption requires normal backup recovery.
- For repair, call `memory_fts.rebuild(db)` on an open healthy source database. For rollback, stop other clients, make a SQLite backup, run `memory_fts.disable(db)` on an FTS-capable connection, close it and deploy the previous code. This removes derived objects and resets their version. A later R14 open reinstalls them. A runtime missing the module can leave inaccessible virtual tables until a capable runtime returns.

See [Phase 3 results and benchmark method](PHASE_3_ROADMAP.md).

## 7. Background work

One 60-second tick, `_lightweight_tick` (`nikki/ui/bubble.py:961-1019`), runs inside the Qt app process. It:

- publishes `background_tick`;
- decays affection;
- **fires due reminders** (`:971-972`);
- ends focus mode;
- greets on special days;
- polls the battery;
- analyses habits;
- prunes facts, episodes and the journal;
- refreshes digests and the situation;
- rolls the day plan over;
- proposes the weekly review;
- runs proactive suggestions (`mind/triggers.py:517`);
- checks the routine phase;
- checks the daily announcer.

Nothing runs while the app is closed. Spoken output goes through the in-memory agenda, which waits for a good moment (user present, not in a meeting).

## 8. Orchestrator status

`nikki/core/orchestrator.py:1-10` describes a strangler-fig migration. Today the orchestrator owns the **trace** and the `say` door. Turn ownership is still in `BrowserWorker` (`nikki/ui/bubble.py`) and `commands.handle`. The single pipeline the orchestrator is meant to become does not exist yet.

## 9. What is solid

- **Persistence primitives:** a SQLite schema with versioned migrations (`core/db.py:181-189`), legacy JSON import (`semantic_memory.py:225-277`), and an agent store with HMAC-hashed arguments (`agent/store.py:1-5, 119-120`).
- **Verification after actions:** `agent/everyday.py:453-506` checks reminders, notes, to-dos, windows, music, volume, clipboard, terminal and file tidy, retries once, and hands off to the agent.
- **Thread model for follow-ups:** open questions with expiry; the next tap is read as the answer (`ai/threads.py:1-20`, `commands.py:1490`).
- **Restraint in proactive suggestions:** `mind/suggestions.py:200`, with `mind/triggers.py`.
- **Test suite:** 385 files. 1,013 of the 1,015 tests run in this audit passed.
