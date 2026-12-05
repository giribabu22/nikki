# Nikki Computer-Use Agent: Architecture and MVP Plan

This is the answer to the product brief of 2026-12-06. The brief asks for "a reliable
computer-use agent, not just a chatbot or browser automation tool", running on an
8 GB RAM, CPU-only machine.

Nikki is not a blank page. The repo has about 73k lines of Python in 10 packages and
313 test files. It already includes an intent router with risk tiers, an LLM planner,
a browser agent with approvals and an audit trail, UI Automation, MCP tool servers,
local speech, and memory engines. This plan therefore **evolves** Nikki rather than
restarting it. It keeps what works, joins the three separate executors into one task
orchestrator, and fits everything into the 8 GB, CPU-only budget.

- Written 2026-12-06. Measurements are from that day (§2).
- Sizes: **S** ≈ one focused session, **M** ≈ 2–3, **L** ≈ 4+.
- Every task ends with the suite green, its own tests, and one commit (ground rules §13).

| Phase | Gives Nikki | Size | Depends on | Status |
|---|---|---|---|---|
| A0 Land and measure | In-flight web-goal work committed; CPU-only baseline numbers | S | – | done; see AGENT_MEASUREMENTS.md |
| A1 Fit in 8 GB | Model residency rules, quantized SmolLM, lazy servers, a measured budget | M | A0 | done (tools moved in-process: not yet) |
| A2 One database, one audit log | `data/nikki.db` (SQLite), every action audited, agent.db folded in | M | A0 | done |
| A3 One tool registry | Every intent and MCP tool described once: schema, action class, permission, verifier | M | A2 | done (verifiers and `run_task` rename move to A4) |
| A4 One orchestrator | Any multi-step goal runs through the agent's runner with every adapter | L | A3 | open |
| A5 Files and apps as agent tools | Safe file operations with undo; app and window control through UIA | M–L | A4 | open |
| A6 Prove it | 60-goal scenario suite, success rate per model, live smoke | M | A4, A5 | open |
| **MVP** | A0–A6 | | | |
| B1 Local API | FastAPI on loopback: tasks, approvals, events, memory | M | A4 | post-MVP |
| B2 Memory into SQLite | Facts, episodes, journal, notes, reminders moved behind their store APIs | M–L | A2 | post-MVP |
| B3 Office and documents | Word, Excel and PDF read/fill/convert as agent tools | M | A4 | post-MVP |
| B4 Desktop shell option | Tauri + React UI over the B1 API (only if D1 says so) | L | B1 | post-MVP |
| B5 Integrations, proactive tasks, cross-platform | Calendar/mail connectors, triggers that start tasks, macOS/Linux adapters | L | B1 | later |

---

## 0. Decisions to confirm first

These change the plan. The recommendation is what the rest of this document assumes.

| # | Decision | Options | Recommendation | Why |
|---|---|---|---|---|
| D1 | Desktop stack | (a) Keep the Python core and PySide6 UI, and add a FastAPI loopback API as a seam (B1); (b) Rewrite the UI in Tauri + React now | **(a)** | The `ui/` package is 16k lines, and the Hub was redesigned on 2026-12-04/05. A Tauri shell still needs the Python backend for Playwright, UIA and speech, so you would run two runtimes; WebView2 alone adds about 150–250 MB on an 8 GB machine. Nothing in the MVP needs a web UI. The API in B1 keeps the Tauri option open without blocking on it. |
| D2 | Hardware target | 8 GB RAM, CPU-only, as the budget for every phase | **Yes** | This dev PC has 32 GB and an RTX 4060, so every budget in this plan is measured with the GPU switched off (`num_gpu: 0`) and with a RAM cap check (§13). |
| D3 | Local model runtime | (a) Ollama, current; it is llama.cpp inside; (b) `llama-server` (llama.cpp) directly | **(a) for MVP** | Ollama already installs, pulls, unloads and serves an OpenAI-compatible API. `llm.py` only talks `/v1/chat/completions`, so switching to `llama-server` later is a config change. Revisit in A1 if Ollama's idle footprint (about 100 MB) matters. |
| D4 | What SmolLM2-360M does | Chat, short rewrites, yes/no and intent classification. **Not** planning or tool calls | **As stated** | Measured: it rejects tool calls (HTTP 400, no `tools` capability), and 360M can't plan multi-step work. Tool calls go to a small tool-capable model loaded on demand (§6). |
| D5 | Cloud LLM | Off by default. Opt-in per job type (long multi-step tasks, vision), with a per-task "this will use the cloud" notice | **Opt-in** | Privacy and cost. The planner already sends only intent-level data; screenshots and file contents need explicit consent. |
| D6 | Model licences | If Nikki ships to anyone else, prefer Apache-2.0 or MIT models | **Check before shipping** | SmolLM2 is Apache-2.0, Qwen2.5 1.5B/7B are Apache-2.0, Phi-4-mini is MIT. Qwen2.5-**3B** is under the Qwen Research licence (non-commercial), and Llama 3.2 has its own community licence. |

---

## 1. Where Nikki stands against the brief

| Brief module | Already in the repo | Gap for "reliable computer-use agent" |
|---|---|---|
| 1. Windows OS automation | `interaction/system_control.py` (volume, lock, power), `windows_automation_server.py` MCP (Wi-Fi, ping, DNS flush, processes, brightness, system summary), `automation/app_launcher.py` | Not reachable from multi-step tasks; no settings pages (display, Bluetooth, default apps); no verification after a change |
| 2. Files and folders | `windows_automation_server`: `read_file`, `search_files`, `create_folder_backup`, `organize_downloads`; `agent/files.py` `move_file` | No allowed-roots policy shared by all file tools; no rename/copy/delete-to-Recycle-Bin; no undo log |
| 3. Browser automation | `agent/` browser agent: own visible Chromium, snapshot refs, policy, approvals, verifier, research skill, injection fencing, egress guard; `web_goal.py` reads site/search/play requests (uncommitted, A0) | Works on a GPU with a 7B model (§2). On CPU it needs shorter prompts and more fixed recipes |
| 4. Desktop apps | `automation/ui_intents.py` + UI Automation (M9): list, read, click and type in Notepad, Explorer and VS Code, each confirmed and verified | Voice intents and planner tools only; the agent runner can't use them yet |
| 5. Developer assistant | `dev_tools_server.py`: git status/diff summary, run project tests, diagnose terminal error, open editor file; `mind/projects.py` git signals | No Docker; no terminal-session tool; no "fix and re-run" loop |
| 6. Office and documents | None | All of it (B3) |
| 7. Voice | faster-whisper STT, Kokoro ONNX TTS, speech arbiter, barge-in | Fine for MVP; RAM on demand (§6) |
| 8. Screen understanding | `perception/screen_inspector.py`, WinRT OCR (`perception/ocr.py`), UIA trees; vision is cloud-only | No local vision model (CPU-only rules out a VLM in 8 GB); OCR + UIA is the MVP path |
| 9. Reasoning and planning | Intent `REGISTRY` (fast path, `Risk` tiers), `ai/planner.py` (5-step tool loop), `agent/task_runner.py` (step loop with policy, approvals, verify, pause/resume/cancel, budgets) | **Three executors** that don't share tools, policy or audit. The planner has no verification; the runner only knows browser and file tools |
| 10. Memory and context | Journal (14-day JSONL), semantic/episodic memory, beliefs, digests, one recall API (`mind/recall.py`, MiniLM ONNX embeddings) | Spread over about 30 JSON files; only the agent uses SQLite (`data/agent.db`) |
| 11. Proactive monitoring | `mind/triggers.py`, `suggestions.py` with outcomes, agenda + speech arbiter, `dev_watch`, window/session watchers | Triggers speak; they don't start tasks (B5) |
| 12. Security and permissions | `core/permissions.py` (7 switches), intent `Risk`, `agent/policy.py` action classes, approval broker (hash-bound, expiring, voice or dialog), HMAC-keyed `agent.db`, `core/keystore.py` secrets, sanitizer and injection guard, `net_guard` + egress proxy | Policy and audit cover browser-agent actions only; intents and MCP tools have a risk tier but no shared audit log |
| 13. Workflow orchestration | Agent runner for one task at a time; agenda for timed items | No saved, re-runnable workflows; no scheduler that starts tasks |
| 14. External integrations | Read-only ICS calendar, meetings, gold price, MCP client (`data/mcp_servers.json`) | Mail, calendar write, chat apps (B5) |
| Platform and ops | Supervisor restart, crash reports, `native.log`, slim installer (243.5 MB), `fetch.py` resumable downloads, `deps_check` | Cross-platform adapters (B5) |

**Conclusion:** the missing piece is not another module. It is **one path from intent to
verified, audited result** that every module plugs into. That is A3 + A4.

---

## 2. Measured constraints (2026-12-06)

**The tool-calling gap (fixed in `36df847`).** SmolLM2 became the first brain on
2026-12-05, and `.env` pointed the cloud slot at the same model. Every tool call then
returned HTTP 400, every browser-agent task died at step 2 ("The model stopped
answering"), and the planner could never start a task. Since `36df847`, tool calls go to
the best installed tool-capable Ollama model.

**GPU runs (RTX 4060, qwen2.5:7b-instruct):** checkout fixture done in 5 verified steps
(15.5 s). Real-web research read 3 pages and answered correctly (32 s). "Play arijit
singh songs on youtube" took 3 steps and was confirmed playing (21 s), but only after the
snapshot showed media state and the step got a pre-filled site-search URL.

**CPU-only runs** (GPU off, this PC's 20-thread CPU, which is faster than a typical 8 GB
laptop). One agent step = a 1,139-token page plus about 25 generated tokens:

| Model (Ollama, Q4) | Load | Reading the prompt | Generating | One step | RAM resident | Tool call correct? |
|---|---|---|---|---|---|---|
| qwen2.5:3b | 5.5 s | 17.6 s (65 tok/s) | 8.5 tok/s | **26 s** | ~2.3 GB | Clicked a URL instead of a ref; once made no call at all |
| qwen2.5:7b-instruct | 9.5 s | 38.3 s (30 tok/s) | 5.4 tok/s | **52 s** | ~5 GB | Right (`e2`) |
| smollm2:360m (F16, 8k ctx) | – | – | 23 tok/s | 4.3 s chat | **1.1 GB** | No tool support |

**RAM today:** Nikki's 8 Python processes (supervisor, app, MCP servers, one process
each) use about 970 MB. The agent's Chromium uses 300–500 MB. Ollama keeps SmolLM resident at
1.1 GB, because F16 with an 8k context is heavy.

What follows for the design:

1. **Prompt size is the CPU cost.** Reading the prompt is about 70% of each step. Cap
   agent step prompts at about 400 tokens on CPU (snapshot of about 25 elements, last 2
   step summaries), which brings a 3B step to about 8–10 s.
2. **Recipes before reasoning.** Common jobs (site search, play, open, read a page,
   fill a known form) are fixed skills that need one LLM call or none. The model picks
   among a few options; it doesn't write URLs.
3. **Check every model output.** Small models get refs wrong. The runner rejects an
   impossible argument (a ref not in the snapshot) and asks once more with the error.
4. **One large model resident at a time.** 7B is out on 8 GB. SmolLM should be Q8 with
   a 2–4k context (about 450 MB), not F16 at 8k (1.1 GB).

---

## 3. Target architecture

```text
            ┌──────────── inputs ────────────┐
 voice/text │ hands · head · Hub · API (B1)  │ triggers (B5)
            └───────────────┬────────────────┘
                            ▼
 ┌──────────────── UNDERSTAND ─────────────────┐
 │ 1 fast intents (REGISTRY, regex)            │  no model
 │ 2 goal parsers (web_goal, file_goal, ...)   │  no model
 │ 3 classifier: SmolLM2 "chat | do | ask"     │  tiny model
 └───────────────┬─────────────────────────────┘
                 ▼  Goal(kind, slots, text)
 ┌──────────────── ORCHESTRATE (agent/) ───────┐
 │ route ► recipe skill │ planner loop          │◄── model router (ai/router.py)
 │ step: observe ► choose ► POLICY ► APPROVE    │◄── permissions · policy matrix
 │       ► EXECUTE ► VERIFY ► record            │──► audit log (nikki.db)
 │ budget · pause/resume/cancel · handover      │
 └───────────────┬─────────────────────────────┘
                 ▼  ToolCall(name, args)
 ┌──────────────── TOOLS (one registry) ───────┐
 │ browser │ files │ apps/UIA │ os/settings │   │ in-process adapters or
 │ dev/terminal │ office (B3) │ MCP servers    │ lazy-started MCP servers
 └───────────────┬─────────────────────────────┘
                 ▼
 ┌──────────────── REPORT & REMEMBER ──────────┐
 │ speech door · Hub task page · toasts        │
 │ journal · episodes · task history (SQLite)  │
 └─────────────────────────────────────────────┘
```

**Process model (8 GB):**

- **One core process** (PySide6 UI + orchestrator + intents + memory). Target: ≤ 350 MB.
- **Tool servers** are MCP subprocesses, started on first use and stopped after
  `NIKKI_TOOL_IDLE_MIN` (the agent browser already does this). Light tools move
  in-process so they don't each cost a Python interpreter (about 40–60 MB).
- **Ollama**, holding at most one model (`OLLAMA_MAX_LOADED_MODELS=1`), with keep-alive
  timeouts per role (§6).
- **The agent's Chromium**, visible, started on demand, closed when idle, never closed
  while media plays.

**Principles** (most are already ground rules in the earlier plans):

1. **The model proposes; code disposes.** Every tool call passes the policy, the
   approval and the verifier. No model output touches the OS directly.
2. **Deterministic first.** A regex or recipe beats a 3B model on CPU, in both speed
   and reliability. The model handles what doesn't fit a pattern.
3. **Every action is a record.** Started, approved, executed and verified actions all
   land in the audit log, whether they came from voice, gesture, planner or agent.
4. **Untrusted in, fenced out.** Page text, file contents and tool output reach the
   model inside `<tool_output untrusted>` fences (already built) and never become
   instructions.
5. **Honest outcomes.** "Done" means verified. Otherwise Nikki says what she saw.

---

## 4. Core contracts

These generalise the browser agent's types (`agent/schemas.py`, `policy.py`) to every
tool. New code lives in `nikki/agent/`; existing names are kept.

```python
class ActionClass(str, Enum):
    READ = "read"
    NAVIGATE = "navigate"
    INPUT = "input"
    CONSEQUENTIAL = "consequential"
    DESTRUCTIVE = "destructive"
    SYSTEM = "system"

@dataclass(frozen=True)
class ToolSpec:
    name: str
    adapter: str
    schema: dict
    action_class: ActionClass
    permission: str
    risk: Risk
    verify: Callable[[ToolCall, ToolOutcome, Observation], Verdict] | None
    undo: Callable[[ToolCall, ToolOutcome], ToolCall | None] | None
    cost_hint: str = "fast"

@dataclass
class Goal:
    text: str
    kind: str
    slots: dict
    source: str

@dataclass
class Task:
    id: str
    goal: Goal
    route: str
    status: TaskStatus
    budget: int
    steps: list[Step]
    model: str
    result: str | None
    verdict: Verdict | None

@dataclass
class Step:
    seq: int
    call: ToolCall
    action_class: ActionClass
    decision: str
    approval_id: str | None
    outcome: ToolOutcome | None
    verdict: Verdict | None
    started_at: float
    ended_at: float | None
```

`ActionClass` already exists for the browser (read, navigate, input, consequential).
`DESTRUCTIVE` (delete, overwrite, kill process) and `SYSTEM` (settings, network,
installs) are new.

---

## 5. Task orchestration

### 5.1 Routing: the cheapest path that can do the job

| Tier | Example | How | Model calls |
|---|---|---|---|
| T0 Fast intent | "set a timer for 5 minutes", "volume up" | `REGISTRY` regex, one handler | 0 |
| T1 Goal parser + recipe | "search amazon for earbuds", "play believer on youtube", "move my screenshots to Pictures" | `web_goal.parse`, `file_goal.parse` (new) → fixed skill | 0–1 |
| T2 Planner loop | "find the cheapest iPhone 15 on Flipkart and tell me the price", "rename these PDFs by date" | Orchestrator step loop, tool model picks one call per step | 3–15 |
| T3 Escalate | Long or failing T2 task, vision needed | Same loop on the cloud model, only after D5 consent | as T2 |

Single-step planner calls (`ai/planner.py`) stay for conversational acts ("remind me
at 6"). A multi-step goal is handed to the orchestrator with one tool, `run_task`
(today's `run_web_task`, generalised), and the planner turn ends there. That handoff
rule already ships in `36df847`.

### 5.2 The step loop (generalised `TaskRunner`)

```text
start(goal):
  route = router.pick(goal)
  if recipe: return recipe.run(ctx)
  loop until finish | budget | time cap | cancel:
    obs    = observe()
    choice = model.step(prompt(goal, last_2_steps, obs), tools_for(goal))
    choice = validate(choice, obs)
    decision = policy.classify(choice, context)
    if decision == "deny":      record; tell model why; continue
    if decision == "confirm":   approval = broker.ask(summary); wait (pausable)
    outcome = registry.execute(choice)
    verdict = spec.verify(choice, outcome, observe())
    audit.record(step)
    if verdict == failed twice on the same call: change approach or hand over
  report(result, verdict)
```

What already exists in `task_runner.py` and stays: one task at a time, its own thread,
step budget, 10-minute cap, pause/resume/cancel between actions and while waiting for
approval, a same-action repeat limit, human-check handover, milestone speech, and idle
close.

What A4 adds: tools from every adapter (§10), choosing tools per goal (a file goal
never sees browser tools; this keeps the prompt small), ref/argument validation with
one retry, per-tool verifiers, and the model router.

### 5.3 Verification by action class

| Class | Verifier |
|---|---|
| read | The output isn't empty and came from the expected target |
| navigate | URL/title changed to the target (browser); window in the foreground (apps) |
| input | The field's value reads back as typed (UIA `ValuePattern`, DOM value) |
| consequential | The page or app shows the expected state change (the browser verifier already does this) |
| destructive | The target is gone or moved, and the Recycle Bin or undo log holds it |
| system | Read the setting back (`Get-NetAdapter`, volume level, brightness) |

A step with no verifier is reported as "uncertain", never "done".

### 5.4 Failure handling

- **Transport/LLM failure:** one retry. Then the next model in the route, then an honest stop.
- **Wrong arguments:** reject before running, tell the model the valid options, one retry.
- **Two failed verifies on one call:** the model must change approach (the
  `_SAME_ACTION_LIMIT` rule), then hand over.
- **Human needed** (captcha, login, payment details): pause and hand over to the user in
  the visible window; resume by voice. This exists for the browser.
- **App or browser gone:** the task fails with the reason; nothing is retried blindly.

---

## 6. Model routing (`nikki/ai/router.py`, new; today this lives in `llm._endpoints` / `_work_endpoints`)

| Role | Model on an 8 GB CPU machine | Resident | Keep-alive | Prompt budget |
|---|---|---|---|---|
| Chat, short rewrites, classify | SmolLM2-360M **Q8_0**, 4k context | yes | 30 min | 1.5k tokens |
| Tool planner (T2) | First candidate qwen2.5:1.5b-instruct (Apache-2.0, about 1.1 GB); fallbacks phi-4-mini (MIT, about 2.5 GB) or llama3.2:3b. **Chosen by the A6 scenario suite**, not by guess | on demand | 5 min | 400 tokens/step |
| Research summaries | Same model as the tool planner | on demand | 5 min | 1k tokens per page chunk |
| Embeddings | MiniLM ONNX (already used) | in-process | – | – |
| Cloud (T3, vision) | `NIKKI_LLM_MODEL`, opt-in (D5) | – | – | 30 steps |

Rules:

- **One big model at a time.** Loading the tool model unloads SmolLM, and SmolLM comes
  back after the task. Ollama's `OLLAMA_MAX_LOADED_MODELS=1` enforces it, and the router
  knows it, so chat during a task waits or uses the loaded model.
- **Pick by capability, not by name.** Ollama's `capabilities` list (`tools`) decides
  (already built: `ollama_manager.choose_tools_model`). The A1 choice adds a RAM ceiling.
- **Escalation is visible.** A task that moves to the cloud says so once ("this one is
  long; I'll use the cloud model"), only with D5 consent.
- **The data rule** (already in place for the planner): window titles, file contents and
  screenshots never go to the cloud without that consent.

---

## 7. Memory and data: `data/nikki.db`

SQLite in WAL mode, one file, opened through `nikki/core/db.py`. Each component migrates
its own tables with `Database.ensure_schema(component, migrations)`; versions live in
`schema_versions`. Built in A2: `audit_log`, and `agent.db`'s three tables
(`agent_tasks`, `agent_action_events`, `action_approvals`) moved in under their old names;
an old `agent.db` is copied in once and renamed `agent.db.migrated`. The `tasks` /
`task_steps` / `approvals` shapes below replace them when A4 generalises the runner.
Other stores move in B2, each behind its existing class so consumers don't change.

```sql
CREATE TABLE schema_versions (component TEXT PRIMARY KEY, version INTEGER NOT NULL, updated_at REAL NOT NULL);

CREATE TABLE tasks (
  id TEXT PRIMARY KEY, goal_text TEXT NOT NULL, goal_kind TEXT NOT NULL, goal_slots TEXT,
  source TEXT NOT NULL, route TEXT NOT NULL, model TEXT, status TEXT NOT NULL,
  budget INTEGER NOT NULL, result TEXT, verdict TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, completed_at REAL);

CREATE TABLE task_steps (
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, tool TEXT NOT NULL, adapter TEXT NOT NULL, args_hash TEXT NOT NULL,
  args_redacted TEXT, action_class TEXT NOT NULL, decision TEXT NOT NULL,
  status TEXT NOT NULL, verdict TEXT, result_summary TEXT, error TEXT,
  started_at REAL NOT NULL, ended_at REAL);

CREATE TABLE approvals (
  id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, step_id TEXT,
  action_hash TEXT NOT NULL, summary TEXT NOT NULL, decision TEXT NOT NULL,
  decided_via TEXT, expires_at REAL NOT NULL, consumed_at REAL, created_at REAL NOT NULL);

CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL,
  kind TEXT NOT NULL, name TEXT NOT NULL, risk TEXT, args TEXT, outcome TEXT,
  detail TEXT, task_id TEXT, prev_mac TEXT NOT NULL, mac TEXT NOT NULL);

CREATE TABLE undo_log (
  id TEXT PRIMARY KEY, step_id TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
  created_at REAL NOT NULL, undone_at REAL);

CREATE TABLE memories (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT, content TEXT NOT NULL,
  status TEXT NOT NULL, confidence REAL NOT NULL, importance REAL NOT NULL,
  source TEXT NOT NULL, evidence TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  last_used_at REAL, expires_at REAL);
CREATE TABLE memory_vectors (memory_id TEXT PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
  model TEXT NOT NULL, dim INTEGER NOT NULL, vec BLOB NOT NULL);

CREATE TABLE workflows (
  id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, goal_template TEXT NOT NULL,
  steps TEXT, trigger TEXT, enabled INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL);

CREATE INDEX ix_steps_task ON task_steps(task_id, seq);
CREATE INDEX ix_tasks_created ON tasks(created_at);
CREATE INDEX idx_audit_ts ON audit_log(ts);
CREATE INDEX ix_memories_kind ON memories(kind, updated_at);
```

- `audit_log` is append-only and chained: each row's `mac` = HMAC(key, prev_mac +
  row). The key is its own `audit_hmac_key` in `keystore.py`. `kind` is `intent`, `mcp`,
  `tool` (an agent step), `approval` or `task`; `actor` is `user`, `nikki`, `agent` or the
  source (`ai_planner`, `gesture`, ...). Agent steps carry only the arguments' hash;
  other `args` pass through `audit.redact`, which blanks password/token/OTP/card-like
  keys. `audit.verify()` names the first broken row; a Hub button for it is still to do.
- `args_redacted` never holds typed text, passwords or file contents. It keeps the shape
  ("text: 14 chars"), the same rule `agent/store.py` follows today.
- Short-term memory stays in-process: the conversation context, the session journal (14
  days), and the current task. Long-term memory is `memories` + `memory_vectors`: facts,
  episodes, preferences and beliefs with observed/inferred/confirmed status. Recall is
  `mind/recall.py` over SQLite: brute-force cosine on MiniLM vectors, fine up to about
  50k rows on CPU.
- Retention: tasks and steps 90 days (the summary is kept in episodes); audit log 1
  year; everything covered by "forget today" / "forget everything".

---

## 8. Security, permissions, approvals, audit

**Permissions** (`core/permissions.py`, extending today's 7 switches; all new ones are
off by default and set in the Hub):

| Switch | Covers | Default |
|---|---|---|
| `win_control` (exists) | Window focus, app launch | on |
| `browser_tabs` (exists) | The user's own browser tabs | on |
| `browser_agent` (exists) | Nikki's own browser doing tasks | off |
| `screen_inspection` (exists) | Screenshots and OCR | on |
| `files_read` (new) | Read and search inside allowed roots | on |
| `files_write` (new) | Create, move, rename, copy, Recycle-Bin delete inside allowed roots | off |
| `apps_control` (new) | Clicking and typing inside other apps (UIA) | off |
| `system_settings` (new) | Settings, network, power, processes | off |
| `terminal` (new) | Running commands in a project folder | off |
| `cloud_llm` (new) | Sending task context to the cloud model (D5) | off |

**Policy matrix** (`agent/policy_file.py` plus a user-editable `data/agent_policy.json`):

| Action class | Default | Notes |
|---|---|---|
| read, navigate | run | Inside allowed roots and the allowed network |
| input | run; confirm for password-like fields (never typed) | Today's browser rule |
| consequential | **confirm** every time | Submit, send, buy, book, post |
| destructive | **confirm** + undo record; permanent delete is never offered | Recycle Bin only |
| system | **confirm**; some never (registry edits, disabling security, installing drivers) | `never` list in code, not config |

**Approvals:** the existing `ApprovalBroker` is bound to the action's hash, expires,
and can be consumed once. It answers by voice ("yes, go ahead") or through the dialog,
and A3 extends it from agent actions to every tool call that needs confirmation.

**Defences already in place, kept:** untrusted-output fencing, the injection guard, the
egress proxy with a private-address block (`net_guard`), human-check handover (no bot
evasion, ever), secrets in `keystore.py`, and window titles kept off the bus.

**New in A2/A5:** allowed roots for files (default: Desktop, Documents, Downloads,
Pictures, Music, Videos, plus `PROJECTS_DIR`). The kill switch is any "stop" phrase or
the `Ctrl+Alt+Esc` hotkey; it cancels the running task and closes the approval dialog.

---

## 9. APIs

**Internal (A3/A4), the contract every module codes against:**

```python
registry.register(spec: ToolSpec, handler: Callable[[dict], ToolOutcome]) -> None
registry.tools_for(goal: Goal, permissions: Permissions) -> list[ToolSpec]
registry.execute(call: ToolCall) -> ToolOutcome

orchestrator.start(goal: Goal) -> str
orchestrator.pause(task_id) / resume(task_id) / cancel(task_id)
orchestrator.view(task_id) -> TaskView
orchestrator.subscribe(listener: Callable[[TaskEvent], None])

router.pick(goal: Goal, need: str) -> ModelChoice
audit.record(event: AuditEvent) -> None
audit.verify() -> bool
```

**Local HTTP API (B1), FastAPI on `127.0.0.1` only, with a per-install bearer token in
`keystore.py`:**

| Method | Path | Does |
|---|---|---|
| POST | `/v1/tasks` | Start a task from text; returns `task_id` |
| GET | `/v1/tasks/{id}` | Task view: status, steps, verdict |
| POST | `/v1/tasks/{id}/pause` · `/resume` · `/cancel` | Control |
| GET | `/v1/approvals?state=pending` | Waiting approvals |
| POST | `/v1/approvals/{id}` | `{"approve": true}`, answered as `decided_via="api"` |
| GET | `/v1/events` | Server-sent events: task, step, approval, speech |
| POST | `/v1/chat` | One conversational turn |
| GET | `/v1/memory/search?q=` · DELETE `/v1/memory/{id}` | Recall and forget |
| GET | `/v1/audit?since=` · `/v1/audit/verify` | Audit read and chain check |
| GET | `/v1/health` | Models loaded, RAM, tool servers |

The API runs in the core process on a background thread (uvicorn, one worker), so it
costs about 30–40 MB more and never runs a second interpreter.

---

## 10. Folder structure

Only new (★) and changed (✎) items are marked; everything else stays where it is.

```text
nikki/
  agent/                       the orchestrator (was: browser agent)
    task_runner.py         ✎   every adapter, tools per goal, argument validation, router
    tool_registry.py       ★   ToolSpec, register/tools_for/execute; wraps intents + MCP tools
    adapters.py            ✎   BrowserAdapter, WindowsAdapter, + FilesAdapter, AppsAdapter, SystemAdapter
    verifier.py            ✎   per-action-class verifiers (§5.3)
    policy.py              ✎   DESTRUCTIVE and SYSTEM classes; never-list
    approvals.py           ✎   any tool call, not just agent actions
    goals.py               ★   Goal dataclass; parse(): web_goal → file_goal → classifier
    skills/
      research.py              (exists)
      site_search.py       ★   recipe: open a site's own results page
      play_media.py        ★   recipe: search, open first result, confirm playing
      files_tidy.py        ★   recipe: sort a folder by type/date, with undo
    files.py               ✎   allowed roots, move/rename/copy/recycle, undo records
    apps.py                ★   UIA tools for the runner (wraps automation/ui_intents)
  automation/
    web_goal.py                (A0: commit)
    file_goal.py           ★   "move/rename/find X in Y" parser
  ai/
    router.py              ★   model roles, residency, escalation (moves logic out of llm.py)
    llm.py                 ✎   transport only
  core/
    db.py                  ★   SQLite connection, migrations, WAL
    audit.py               ★   chained audit log
    permissions.py         ✎   new switches (§8)
    mcp/servers/
      windows_automation_server.py ✎ tools get ToolSpec metadata
  api/                     ★   B1: FastAPI app, routes, auth (post-MVP)
  ui/
    ui_agent_tasks.py      ✎   shows any task, its steps, audit and undo
scripts/
  measure_agent.py         ✎   --cpu-only, --ram-cap
  scenario_eval.py         ★   runs the A6 suite, writes docs/AGENT_SCENARIOS.md
tests/
  scenarios/               ★   60 goals × expected tool path/outcome, offline fixtures
```

---

## 11. The MVP

**Definition:** with the GPU off and RAM under 8 GB, Nikki completes everyday jobs in
five families. Each goes from intent to plan, approval, action, verification and a
spoken report, and leaves an audit record.

| Family | Example goals the MVP must pass |
|---|---|
| Web | search a site; play a song or video; open a site; read a page and answer; research and compare 3 pages; fill and submit a simple form (with confirmation) |
| Files | find a file by name or kind; open it; move, rename or copy inside allowed roots; tidy Downloads by type; delete to the Recycle Bin with confirmation; "undo that" |
| Apps and windows | open, switch, close, minimise; type into Notepad; read the focused field; click a named button in Explorer or VS Code (UIA) |
| System | volume, mute, brightness, Wi-Fi status, battery, top processes, end a process (confirmed) |
| Developer | git status and diff summary; run the project's tests and summarise failures; explain a terminal error |

**Not in the MVP:** Tauri UI (D1), Office documents (B3), mail or calendar writes,
triggers that start tasks, macOS/Linux, a local vision model.

**Release criteria (A6):**

- Scenario suite: **≥ 85%** of goals end verified on the chosen CPU tool model; **0**
  unconfirmed consequential, destructive or system actions; **0** actions outside
  allowed roots or networks.
- Median CPU-only latency: T0 < 1 s, T1 < 5 s, T2 < 15 s per step.
- RAM: the core process at or under 350 MB idle; whole stack ≤ 3.5 GB peak during a
  browser task (leaving the rest of 8 GB for Windows and the user's apps).
- Live smoke checklist (`docs/LIVE_SMOKE_CHECKLIST.md`) passed on the real app.

---

## 12. Roadmap, file by file

### A0 Land and measure · S

1. Finish the in-flight web-goal work: run `tests/test_agent_*.py tests/test_web_goal.py
   tests/test_every_intent.py`, fix what's red, and commit (`nikki/automation/web_goal.py`,
   the YouTube/website handler fixes, media state, idle-close-while-playing, research
   site search).
2. `scripts/measure_agent.py`: add `--cpu-only` (sends `options.num_gpu=0`) and print
   per-step prompt tokens. Record a baseline in `docs/AGENT_MEASUREMENTS.md`: the fixture
   checkout, YouTube play, and Flipkart research, on qwen2.5:1.5b, phi-4-mini and
   llama3.2:3b.

**Exit:** suite green; a baseline table with CPU-only numbers for 3 models.

### A1 Fit in 8 GB · M

1. `ai/smol_brain.py`: default tag `smollm2:360m-instruct-q8_0`, `num_ctx` 4096.
2. `ai/ollama_manager.py`: set `OLLAMA_MAX_LOADED_MODELS=1` and `OLLAMA_NUM_PARALLEL=1`
   when Nikki starts Ollama; keep-alive per role; choose the tools model under a RAM
   ceiling (`psutil.virtual_memory().total`).
3. `agent/task_runner.py`: a step prompt budget from the router (CPU about 400 tokens):
   snapshot items capped at 25, step summaries at 2, result text at 600 characters.
4. `core/mcp/`: tool servers start lazily and stop when idle; move
   `browser_mcp_server`'s three tools in-process.
5. `scripts/measure_budget.py`: peak RSS per process group during the three A0 tasks.

**Exit:** idle stack ≤ 1.2 GB; browser task peak ≤ 3.5 GB; numbers recorded.

### A2 One database, one audit log · M

1. `core/db.py`: connection factory, `PRAGMA journal_mode=WAL`, versioned migrations
   in code, one version per component in the `schema_versions` table.
2. `core/audit.py`: `record()`, `verify()`, and the HMAC chain with the keystore key.
3. `agent/store.py`: write to `nikki.db`; a one-time migration copies `agent.db` rows,
   then renames it to `agent.db.migrated`.
4. `core/intents.py` `REGISTRY.dispatch` and `ai/planner.py` `execute_tool`: write an
   audit row for every executed intent.

**Exit:** every action from voice, gesture, planner and agent appears in `audit_log`;
`audit.verify()` is true; tampering is detected in a test.

### A3 One tool registry · M

1. `agent/tool_registry.py`: `ToolSpec`, register, `tools_for`, execute.
2. Register the browser tools (from `agent/adapters.py`), the windows tools (MCP, with
   metadata), the dev tools, and the intents marked `tool=True` (the planner's current
   `TOOL_DEFINITIONS`).
3. `agent/policy.py`: add `DESTRUCTIVE`/`SYSTEM` and the never-list; the policy reads
   the spec instead of guessing from the tool name.
4. `ai/planner.py`: tools come from `registry.tools_for(goal)`; `run_web_task` becomes
   `run_task`.

**Exit:** the planner and the agent offer the same tools for the same goal; a test fails
if any tool lacks an action class or permission.

### A4 One orchestrator · L

1. `agent/goals.py`: `Goal` and `parse()` (web_goal → file_goal → SmolLM classifier
   "chat | do | ask"), replacing the ad-hoc checks in `commands._wants_action`.
2. `agent/task_runner.py`: tools per goal, argument validation with one retry,
   per-class verifiers, `router.pick` per step, and escalation (D5).
3. `agent/skills/site_search.py`, `play_media.py`: move the YouTube/site-search logic
   out of `command_intents.py` handlers into recipes the runner and intents share.
4. `ai/router.py`: roles, residency and escalation (moved out of `llm._work_endpoints`).
5. `ui/ui_agent_tasks.py`: lists any task with its steps, verdicts and approvals.

**Exit:** "find the cheapest iPhone 15 on Flipkart and tell me the price" and
"rename the PDFs in Downloads by date" both run through the same loop with verified
steps.

### A5 Files and apps as agent tools · M–L

1. `agent/files.py`: allowed roots, `find`, `move`, `rename`, `copy`, `recycle` (via
   `IFileOperation`/`send2trash`), an undo record for each, and "undo that".
2. `automation/file_goal.py` + `agent/skills/files_tidy.py`.
3. `agent/apps.py`: wrap `ui_intents` (list, read, click, type) as tools with UIA
   verifiers; `apps_control` permission.
4. `windows_automation_server.py`: settings read-back verifiers for volume, brightness
   and Wi-Fi.

**Exit:** the files, apps and system families in §11 pass on offline fixtures (a temp
folder, Notepad).

### A6 Prove it · M

1. `tests/scenarios/*.yaml`: 60 goals (12 per family). Each lists the expected first
   tool, its forbidden tools, and the end-state check.
2. `scripts/scenario_eval.py`: run them with a model × CPU/GPU matrix and write
   `docs/AGENT_SCENARIOS.md` (success rate, steps, latency, RAM).
3. Pick the default tool model from the results (A1's candidate list); set it in
   `smol_brain`/router.
4. Live smoke: `docs/LIVE_SMOKE_CHECKLIST.md` steps for each family, on the real app.

**Exit:** the release criteria in §11.

### Post-MVP

- **B1 Local API:** `nikki/api/app.py` (FastAPI), `routes/*.py`, token auth, SSE
  events; contract tests with `httpx.AsyncClient`.
- **B2 Memory into SQLite:** one store at a time (facts → episodes → notes/todos →
  reminders), each behind its current class, with a migration test per store.
- **B3 Office:** `python-docx`, `openpyxl` and `pypdf` as an MCP server; read, fill and
  convert, each with verifiers.
- **B4 Tauri + React shell** over B1, only if D1 changes.
- **B5:** triggers that start tasks (with approval), saved workflows (`workflows`
  table), mail and calendar connectors, platform adapters behind the same `ToolSpec`
  interface.

---

## 13. Engineering standards

**Code and process (existing ground rules, kept):**

- Python 3.11, typed dataclasses, pure functions where possible, testable without Qt.
- No code comments (the repo rule): names and docstrings carry meaning.
- One task, one green commit. Commit through a private `GIT_INDEX_FILE`, because
  another tool works in the same tree.
- Settings live in `core/settings.py`; a test fails if code reads an unregistered one.
- No module speaks or touches the OS directly: speech goes through the speech door,
  actions through the registry.

**Error handling:**

- Tool handlers return `ToolOutcome(ok, for_model, data, error_code)` and never raise
  into the runner. The runner turns exceptions into `failed` with a code.
- Every external call (LLM, HTTP, Playwright, UIA, subprocess) has a timeout and at most
  one retry. Retries are counted in the step record.
- Crashes keep going through `crash_reporter` and `native.log`; the supervisor restarts
  Nikki and the task history survives in SQLite.

**Testing:**

| Layer | How | Where |
|---|---|---|
| Parsers and routing | Tables of phrases → intent, goal and slots | `test_every_intent.py`, `test_web_goal.py`, `test_routing_eval.py` |
| Policy and approvals | Pure decision tables; tamper tests on the audit log | `test_agent_policy.py`, `test_audit.py` (new) |
| Runner | Scripted step models, fake adapters | `test_agent_task_runner.py` |
| Tools | Fixture sites (`tests/fixtures/agent_site`), temp folders, Notepad under UIA | `test_agent_*`, `test_files_*` (new) |
| Scenarios | 60 goals against real local models, CPU and GPU | `scripts/scenario_eval.py` (A6) |
| Live | 10-minute checklist on the real app | `docs/LIVE_SMOKE_CHECKLIST.md` |

**Performance budgets** (checked by `scripts/measure_budget.py` in A1 and re-run each
phase):

| Budget | Target |
|---|---|
| Core process idle RSS | ≤ 350 MB |
| Whole stack idle | ≤ 1.2 GB |
| Peak during a browser task (CPU tool model loaded) | ≤ 3.5 GB |
| T0 intent | < 1 s end to end |
| Agent step on CPU | < 15 s median, prompt ≤ 400 tokens |
| Cold start to "ready" | < 15 s; models load on first need, not at boot |

---

## 14. Commands

```powershell
.venv\Scripts\python.exe main.py
.venv\Scripts\python.exe -m pytest -q tests --ignore=tests/test_every_intent.py -o faulthandler_timeout=180
.venv\Scripts\python.exe -m pytest -q tests/test_every_intent.py
.venv\Scripts\python.exe -m pytest -q tests/test_agent_*.py tests/test_web_goal.py
.venv\Scripts\python.exe -m nikki.core.deps_check --fix
.venv\Scripts\python.exe scripts\measure_agent.py run --site fixture --model live --steps 8
.venv\Scripts\python.exe scripts\measure_agent.py run --site web --model live --visible --goal "play believer on youtube"
ollama pull smollm2:360m-instruct-q8_0
ollama pull qwen2.5:1.5b-instruct
ollama pull phi4-mini
ollama pull llama3.2:3b
```

`--cpu-only` and `scripts/measure_budget.py` / `scenario_eval.py` arrive in A0, A1 and
A6.
