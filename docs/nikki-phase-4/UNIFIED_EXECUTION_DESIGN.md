# Unified Execution Design (proposal)

- **Date:** 2026-12-17.
- **Status:** proposal for review. Nothing here is implemented.
- **Covers:** deliverables 14–18:
  - the proposed architecture;
  - the lifecycle diagram;
  - the integration diagram;
  - database changes;
  - interface changes.

The audit this design rests on is [PHASE_4_ARCHITECTURE_AUDIT.md](PHASE_4_ARCHITECTURE_AUDIT.md).

## 1. Design principle: one gate, one receipt, two engines

Nikki does not need a new execution engine. It has two engines that fit two kinds of work:

| Engine | Kind of work | Why it stays |
|---|---|---|
| `everyday.run_steps` (`agent/everyday.py:764`) | Known, deterministic actions: up to 3 steps, keyword or router chosen, sub-second | Works on CPU-only machines without a model; most voice requests |
| `TaskRunner` (`agent/task_runner.py:778`) | Open-ended goals, step by step, chosen by a model | The only path for unknown UIs and web pages |

What is missing is **one per-action pipeline** that both engines, the planner, MCP calls and proactive actions use for every single action. The agent runner already contains that pipeline inline (`task_runner.py:2296-2440`), and `agent/results.py` holds the first extracted part of it. Phase 4 finishes the extraction and makes every front end use it.

```
           many front ends                 one pipeline per action                many executors
  keyword ─┐                    ┌──────────────────────────────────────┐    ┌─ intent handler
  router ──┤                    │ 1 resolve ToolSpec (registry)        │    ├─ windows adapter
  planner ─┼─► ActionRequest ──►│ 2 policy.decide  → tier + ALLOW/ASK/NEVER├──►├─ browser adapters
  agent ───┤                    │ 3 ApprovalBroker (hash, TTL, once)   │    ├─ files / shell
  proactive┤                    │ 4 reserve (idempotency)              │    └─ MCP executor
  API ─────┘                    │ 5 execute  6 verify  7 receipt       │
                                └──────────────────────────────────────┘
```

## 2. Components

For each of the 11 requested components, the table says what already exists and what should change. "New code" is kept to the smallest amount needed. Where an equivalent exists, the recommendation is **consolidate**, not create.

### 2.1 Summary

| # | Component | Existing implementation (reuse) | Verdict |
|---|---|---|---|
| 1 | Request Understanding | `commands.handle` turn order (`automation/commands.py:2415`); R6 references (`ai/references.py`, `commands.py:1698`); STT guards; distress | **Reuse unchanged.** Add only a `turn_id` |
| 2 | Intent Classification | `core/intents.REGISTRY` (264 intents); `ai/request_router.decide`; `agent/goals.parse` | **Reuse.** No new classifier |
| 3 | Planning and Reasoning | `request_router.plan_all` (≤ 3 calls); `TaskRunner._build_initial_plan`, replan (`task_runner.py:1402-1533`); `mind/decide.decide_action` | **Reuse.** Add typed arguments (R12) |
| 4 | Unified Action Registry | `agent/tool_registry.ToolSpec` (157) | **Extend** `ToolSpec`; derive specs for all intents |
| 5 | Tool Selection and Orchestration | Domain tool offer (`task_runner.py:1151-1183`); `run_steps`; escalation (`everyday.py:725`) | **Reuse.** Selection reads the registry |
| 6 | Permission and Approval Manager | `policy.classify` + `ApprovalBroker` + `core/permissions` | **Consolidate** five gates into `policy.decide` + one broker |
| 7 | Execution Engine | `everyday` + `TaskRunner` + MCP executor | **Keep both engines.** Extract the shared per-action pipeline into `agent/gateway.py` |
| 8 | Result Verification | `agent/verifier.Verifier`; `everyday.verify` | **Consolidate** under one verdict set; add expectations for shell and MCP |
| 9 | Failure Recovery | Replan, escalate, repeat guard, coordinate fallback, everyday retry and rescue, R7 reconcile | **Reuse.** Add per-step resume (R9) and process-tree kill |
| 10 | Execution History and Memory | `agent_tasks`, `agent_action_events`, `action_approvals`, `audit_log`, `mind/work_state` | **Extend** (schema v3). Everyday and MCP write tasks too |
| 11 | User Interaction and Notification | Task chip, Tasks page, toasts, agenda, `AgentApprovalDialog`, voice presenter, SSE/WS | **Reuse.** One approval card for every tier ≥ medium |

### 2.2 Detail per component

#### C1. Request Understanding

- **Existing:**
  - `commands.handle` with guards (mute, crisis, low-confidence STT);
  - open-thread answers (`:2515`);
  - quick controls (`:2518`);
  - R6 references (`:2525`);
  - R7 continue (`:2568`).
- **Missing:** a turn identity that follows the request through execution.
- **Reuse:** all of it.
- **Integration:**
  - `BrowserWorker` creates a `turn_id` (uuid4 hex) per job (`ui/bubble.py:445`);
  - `orchestrator.Trace.begin` already starts a turn (`core/orchestrator.py:94`), so the id is taken from there.
- **Improvement:** pass `turn_id` into `ActionRequest`. It also becomes the default idempotency `request_id` for create-type intents (U8).
- **Security:**
  - the turn id is not secret;
  - the user's text is never stored in receipts beyond what `audit` already redacts.

#### C2. Intent Classification

- **Existing:**
  - `REGISTRY.match` (priority + matcher);
  - `request_router.decide` (GPU-only by default, `request_router.py:140-163`);
  - `goals.parse` for agent domains.
- **Missing:** nothing structural. On CPU-only machines classification is keyword-only (P2).
- **Improvement:** none in Phase 4. R11 (CPU routing benchmark) stays the decision point for a CPU router.
- **Security:**
  - classification never grants permission;
  - the tier comes from the registry, not from the classifier.

#### C3. Planning and Reasoning

- **Existing:**
  - router multi-call plans (`plan_all`, `request_router.py:557-620`);
  - `TaskRunner` upfront plan and replans;
  - proactive `decide_action`.
- **Missing:** typed arguments. The plan's arguments are flattened to English (`request_router.py:378-381`) and re-parsed.
- **Improvement (U7 = R12):**
  - intents may declare `handle_args(state, args, **kw)`;
  - `plan` keeps the arguments, and the pipeline calls the typed handler when it exists, falling back to the text command.
- **Security:** typed arguments are validated against the `ToolSpec` schema before policy (the agent already does this, `task_runner.py:472, 2202`).

#### C4. Unified Action Registry

- **Existing:**
  - `ToolSpec(name, adapter, action_class, permission, risk, cost_hint)`;
  - unknown tools fall back to DESTRUCTIVE.
- **Missing:**
  - schema reference;
  - verifier binding;
  - idempotency flag;
  - undo kind;
  - a tier;
  - **specs for the 215 intents that have none** [PROBE].
- **Improvement (U1):**
  - add optional fields to `ToolSpec`, with defaults so all 157 rows stay valid (§5.1);
  - add `intent_spec(intent)` to derive a `ToolSpec` for any `Intent` (adapter `intent`, class from `Risk`, permission from a small category map);
  - a consistency test asserts that every offered tool has one spec and one schema.
- **Security:** missing data defaults to safe values:
  - tier HIGH;
  - not idempotent;
  - not verifiable.

#### C5. Tool Selection and Orchestration

- **Existing:**
  - domain-scoped tool offers;
  - router tool list (43);
  - `run_steps` sequencing with wait-for-window between `OPEN_APP` and window steps (`everyday.py:787`);
  - escalation of the remaining steps to the agent (`everyday.py:725-761`).
- **Improvement:** none beyond reading tool lists from the registry (U1).
- **Security:**
  - an escalated workflow keeps the original turn's approvals **unused**;
  - the agent asks again per action (as today).

#### C6. Permission and Approval Manager

- **Existing gates:**
  - consent grants;
  - intent confirm threads;
  - router ask-first;
  - agent policy + broker;
  - MCP confirmation.
- **Missing:**
  - one decision function;
  - one approval record format;
  - hash binding and expiry for intent and MCP confirmations.
- **Improvement (U2, U3):**
  - `policy.decide(request, element=None, context=None) -> PolicyDecision` becomes the only gate. It:
    - calls `classify` for adapter tools (unchanged);
    - applies the tier policy from [EXECUTION_SECURITY_MODEL.md §2](EXECUTION_SECURITY_MODEL.md#2-approval-policy) for intents and MCP tools;
    - always checks consent grants.
  - every ASK goes through `ApprovalBroker.request`;
  - presenters show it as today: the voice thread for intents, `AgentApprovalDialog`, or `InteractiveConfirmationDialog`;
  - `ToolExecutor.execute(confirmed=...)` is replaced by an `approval_id` that the executor consumes.
- **Security:**
  - removes source-dependent rules (G8);
  - binds every approval to a hash;
  - closes G1, G2 and G4.

#### C7. Execution Engine (pipeline)

- **Existing:**
  - the per-action sequence inline in `TaskRunner._run` (`task_runner.py:2296-2440`);
  - `results.execute` and `results.complete` (`agent/results.py:92-141`).
- **Improvement (U4):** move the sequence into `agent/gateway.py:run_action(request, executor, *, broker, store, verifier, cancel)`. The steps:
  1. resolve the spec;
  2. `policy.decide`;
  3. approve, re-inspect and `consume`;
  4. `reserve_event`;
  5. execute with a timeout;
  6. verify;
  7. `Receipt.finish` and `finish_event`.

  `TaskRunner` calls `run_action` (a behaviour-preserving refactor guarded by the 631 agent tests). `everyday.dispatch_checked` calls it with an intent executor (U5).
- **Not new:** this is the agent's own code moved, not a second engine. No new thread, queue or process.
- **Security:** one place to audit. Policy cannot be skipped by a front end because the executors are only reachable through `run_action` (enforced by a test that greps for direct `REGISTRY.dispatch` and `call_tool_sync(confirmed=True)` callers).

#### C8. Result Verification Engine

- **Existing:**
  - `Verifier.step` (browser, user browser, windows, files, shell, package, overlay, download);
  - `Verifier.task`;
  - `everyday.verify` (11 intent families).
- **Missing:**
  - an "unchecked" verdict for intents (R3b);
  - shell postconditions;
  - MCP structured verification;
  - `window_manage` and NAVIGATE verified from adapter-returned names (`verifier.py:438-454`) rather than by observing the foreground window.
- **Improvement (U6):**
  - one verdict set: `verified`, `uncertain` (shown as "done, not checked"), `failed`;
  - `everyday` maps `ok`, `unknown` and `unchecked` onto it;
  - `ToolSpec.verifier` names the check. Without one, the verdict is `uncertain`, never `verified`;
  - shell: `verified` only for the read tier with exit code 0. Mutating tiers need an `expect` (path exists or changed, output regex, process listening) or end `uncertain`.
- **Security:** evidence strings are redacted (as `Receipt.finish` already does, `results.py:56`).

#### C9. Failure Recovery Manager

- **Existing:**
  - replan ×2;
  - escalation to a larger model;
  - repeat guard;
  - coordinate fallback;
  - mouse-override pause;
  - CAPTCHA/login takeover;
  - everyday retry ×1 and rescue;
  - R7 startup reconcile.
- **Missing:**
  - per-step resume (R9);
  - process-tree kill;
  - a precise error taxonomy (the substring mapping mislabels errors, `results.py:59`).
- **Improvement (U9):**
  - checkpoint the last verified action id after each `finish_event`;
  - on resume, skip actions that are already verified;
  - never re-run a guarded action whose event is `running` (unknown outcome). Ask instead;
  - run shell children in a Windows Job Object so a timeout kills the tree;
  - map error codes by exact code, not substring.
- **Security:** recovery never re-uses an approval; a resumed task re-asks.

#### C10. Execution History and Memory

- **Existing:**
  - `agent_tasks`;
  - `agent_action_events`;
  - `action_approvals`;
  - `audit_log` (HMAC);
  - `work_state` checkpoints;
  - journal.
- **Missing:**
  - everyday and MCP runs as tasks;
  - receipt evidence persisted;
  - links between turn, task and event.
- **Improvement (U5, U10):**
  - everyday runs create an `agent_tasks` row with `task_type='everyday'`;
  - each step is an event;
  - schema v3 adds columns (§4);
  - the Tasks page lists every task type.
- **Security:**
  - keep the HMAC-only argument storage;
  - evidence is redacted and capped at 300 chars (as today).

#### C11. User Interaction and Notification

- **Existing:**
  - task chip;
  - Tasks page;
  - toasts;
  - agenda;
  - approval dialogs;
  - voice presenter;
  - SSE/WS events;
  - double-Esc kill.
- **Missing:**
  - a visual card for intent confirmations;
  - progress for long intents;
  - one approval card instead of two for agent → MCP destructive calls.
- **Improvement:**
  - presenters subscribe to the one broker, so every ASK gets the voice question **and** the card;
  - the task chip shows everyday runs of 2+ steps.
- **Security:** HIGH tier approvals require a local decision (voice or on-device dialog), not the API (G7, decision D2 in the implementation plan).

## 3. Execution lifecycle

### 3.1 Lifecycle diagram

```mermaid
flowchart TD
  U[User request<br/>voice / typed / API / proactive] --> UND[C1 Understand<br/>commands.handle guards, threads, references]
  UND --> CLS[C2 Classify<br/>REGISTRY / router / goals.parse]
  CLS --> PLAN[C3 Plan<br/>1 step, run_steps ≤3, or TaskRunner goal]
  PLAN --> REQ[ActionRequest<br/>tool, typed args, source, turn_id, task_id]
  REQ --> SPEC[C4 Resolve ToolSpec<br/>tier, permission, schema, verifier, idempotent]
  SPEC --> VAL{Args valid?}
  VAL -->|no| FAILV[Receipt: validation_error] --> REC
  VAL -->|yes| POL{C6 policy.decide}
  POL -->|NEVER| REF[Receipt: refused + reason] --> REC
  POL -->|ASK| APR[ApprovalBroker.request<br/>hash-bound, TTL, single-use]
  APR -->|rejected / expired| REJ[Receipt: rejected] --> REC
  APR -->|approved| REINS[Re-inspect target<br/>consume approval]
  REINS -->|changed| CHG[Receipt: changed, ask again] --> REC
  REINS -->|same| RES
  POL -->|ALLOW| RES{Reserve<br/>idempotency key}
  RES -->|duplicate| DUP[Receipt: duplicate] --> REC
  RES -->|new| EXE[C7 Execute with timeout<br/>cancel checked]
  EXE --> VER[C8 Verify with evidence]
  VER --> REC[C10 Record receipt<br/>event, audit, checkpoint]
  REC --> NEXT{More steps?}
  NEXT -->|yes, step ok| REQ
  NEXT -->|step failed| RECOV[C9 Recover<br/>retry once if safe, replan, escalate, or stop]
  RECOV --> REQ
  NEXT -->|no| DONE[Task verdict<br/>Verifier.task]
  DONE --> TELL[C11 Report<br/>speech_for, toast, chip, agenda]
```

### 3.2 How each required case runs

| Case | Path | Key rule |
|---|---|---|
| Simple single action ("open Notepad") | Keyword → `dispatch_checked` → `run_action` (LOW, ALLOW) → verify window appeared | One receipt, one event row with `task_type='everyday'` |
| Multi-step ("open Notepad and snap it left") | Router or keyword split → `run_steps` → `run_action` per step | Stop on the first failed step; escalate the remainder to the agent only for rescuable domains (today's rule) |
| Multiple applications | `run_steps` (≤ 3) or `TaskRunner` with mixed domain (`task_runner.py:500`) | Each action is gated on its own; approval for app A never covers app B (hash binding) |
| Long-running operation | `TaskRunner` thread; shell with a timeout; MCP per-tool timeouts | Progress via events; nothing long on `BrowserWorker` (move MCP calls above 10 s to a worker; U10) |
| Interrupted (crash, restart) | R7 reconcile → `interrupted` → `recoverable` only if no action is half-done | Resume re-asks approvals; skips verified actions; asks about any action left `running` (U9) |
| Failed action | Receipt `failed` with a precise code | Retry only if `ToolSpec.idempotent` and the error is transient (timeout, stale ref); otherwise replan or stop |
| Safe retry | `reserve_event` refuses a second attempt of a guarded action | A retry of a non-idempotent action needs a new approval |
| User cancellation | Spoken "stop", double-Esc, `/v1/stop`, Hub button → `control.stop_everything` + `everyday.cancel()` | Cancel is checked before execute and during approval waits (as today); receipt `cancelled` |
| Approval-required | `policy.decide` → ASK → broker → presenters | Voice + card together; HIGH needs a local decision; TTL 120 s |

## 4. Database changes (schema v3, additive only)

All changes are `ALTER TABLE … ADD COLUMN` with NULL defaults through `Database.ensure_schema` (the agent component goes from version 2 to 3, `agent/store.py:24, 127-131`). There are no drops, renames or rewrites. Old rows stay valid, and older code that selects explicit columns keeps working.

| Table | New column | Type | Purpose |
|---|---|---|---|
| `agent_tasks` | `source` | TEXT | voice / typed / ai_planner / router / proactive:* / api |
| `agent_tasks` | `turn_id` | TEXT | Links a task to the conversational turn |
| `agent_action_events` | `tier` | TEXT | low / medium / high / forbidden at decision time |
| `agent_action_events` | `idempotency_key` | TEXT | Turn id + tool + argument hash for create-type actions |
| `agent_action_events` | `evidence` | TEXT | Redacted receipt evidence (≤ 300 chars) |
| `agent_action_events` | `attempt` | INTEGER | From `Receipt.attempt` |
| `agent_action_events` | `retry_of` | TEXT | From `Receipt.retry_of` |
| `action_approvals` | `kind` | TEXT | agent / intent / mcp |
| `action_approvals` | `tier` | TEXT | Tier at request time |

Plus an index: `CREATE UNIQUE INDEX ix_events_idem ON agent_action_events(idempotency_key) WHERE idempotency_key IS NOT NULL`.

`task_type` is already free text, so `everyday` and `mcp` need no schema change. `reminder_requests` (`core/db.py:240`) stays as it is. Its `request_id` becomes the turn id for reminder intents.

Retention is unchanged: `prune(keep=200, days=30)` (`store.py:27-28, 430`). Everyday tasks will add rows faster. Measure the row count after a week before changing the limits.

## 5. Interface changes

### 5.1 `ToolSpec` (extended, backward compatible)

```python
@dataclass(frozen=True)
class ToolSpec:
    name: str
    adapter: str
    action_class: ActionClass
    permission: str
    risk: Risk
    cost_hint: str = "fast"
    schema: str = ""
    verifier: str = ""
    idempotent: bool = False
    undo: str = ""
    tier_override: str = ""
```

- `schema`: the key into the schema tables, e.g. `"local:write_file"`;
- `verifier`: names a check in `Verifier`. Empty means `uncertain`;
- `idempotent`: safe to repeat without a new approval;
- `undo`: `"files"`, `"browser"`, `"window"` or `""`;
- `tier_override`: optional, for edge cases.

The existing positional constructor calls in `_specs()` keep working.

### 5.2 `ActionRequest` (new, in `agent/schemas.py`)

```python
@dataclass(frozen=True)
class ActionRequest:
    tool: str
    args: Mapping[str, Any]
    source: str
    turn_id: str = ""
    task_id: str = ""
    text: str = ""
    approval_id: str = ""
```

- `source`: one of the values listed in §4;
- `text`: the original wording, used only for the intent fallback path.

### 5.3 Policy and pipeline

- `policy.decide(request, element=None, context=None, policy=None) -> PolicyDecision`
  - `PolicyDecision` gains `tier: str = ""`.
  - `classify()` stays, and `decide()` calls it.
- `gateway.run_action(request, *, executor, broker, store, verifier, cancel, inspect=None) -> tuple[Receipt, ToolOutcome, Verification]`.

### 5.4 Intents (optional typed path)

- `Intent.handle_args: Callable[..., ActionResult | None] | None = None`.
- `ActionResult` gains `verified: bool | None = None` and `evidence: str = ""`, so handlers that can prove their effect say so.

### 5.5 MCP

- `ToolExecutor.execute(tool_name, arguments, approval_id: str = "")`. The executor consumes the approval through the broker; `confirmed: bool` is removed after one release.
- The 3 `call_tool_sync(..., confirmed=True)` callers (`agent/adapters.py:766`, `automation/commands.py:1311`, `automation/command_intents.py:612`) migrate to `approval_id`. The other `confirmed=True` keyword arguments in the tree (`execute_suggestion`, `resume_task`, `audit_intent`) are not MCP calls and are covered by U2/U3.
- `kill_process` from the agent: one approval only. The MCP dialog is skipped when a consumed broker approval is passed.

### 5.6 Local API

| Endpoint | Change |
|---|---|
| `GET /v1/tasks` | Add `type` filter; `everyday` and `mcp` tasks appear |
| `GET /v1/tasks/{id}` | Events include `tier`, `evidence`, `attempt` |
| `POST /v1/approvals/{id}` | Returns 403 `local_decision_required` for HIGH tier (decision D2) |

No endpoint is removed.

## 6. Component integration diagram

```mermaid
flowchart LR
  subgraph Front ends
    KW[Keyword intents<br/>core/intents.py]
    RT[AI router<br/>ai/request_router.py]
    PL[LLM planner<br/>ai/planner.py]
    EV[everyday.run_steps<br/>agent/everyday.py]
    TR[TaskRunner<br/>agent/task_runner.py]
    PR[Proactive<br/>mind/triggers.py, core/orchestrator.py]
    API[Local API<br/>api/app.py]
  end
  subgraph Pipeline [agent/gateway.py run_action]
    REG[(ToolSpec registry<br/>agent/tool_registry.py)]
    POL[policy.decide<br/>agent/policy.py]
    BRK[ApprovalBroker<br/>agent/approvals.py]
    RCP[Receipts<br/>agent/results.py]
    VRF[Verifier<br/>agent/verifier.py + everyday.verify]
  end
  subgraph Executors
    IH[Intent handlers<br/>automation/command_intents.py]
    WA[WindowsAdapter<br/>agent/adapters.py, apps.py, files.py, shell.py]
    BA[Browser adapters<br/>browser_session.py, user_browser.py]
    MX[MCP ToolExecutor<br/>core/mcp/tool_executor.py]
  end
  subgraph State
    DB[(nikki.db<br/>agent_tasks, events, approvals, audit_log)]
    WS[work_state<br/>mind/work_state.py]
  end
  subgraph Presenters
    VP[Voice presenter / threads]
    DLG[Approval dialog]
    CHIP[Task chip, Tasks page, toasts]
  end
  KW --> EV
  RT --> EV
  PL --> EV
  PR --> EV
  PR --> TR
  API --> TR
  EV --> Pipeline
  TR --> Pipeline
  REG --> POL
  POL --> BRK
  BRK --> VP
  BRK --> DLG
  Pipeline --> IH
  Pipeline --> WA
  Pipeline --> BA
  Pipeline --> MX
  RCP --> DB
  BRK --> DB
  TR --> WS
  RCP --> CHIP
```

## 7. What this design deliberately does not do

- It does not create a third engine, a job server or a separate process. The pipeline runs on the caller's thread.
- It does not change the turn order in `commands.handle`, apart from passing `turn_id`.
- It does not add a CPU router. That decision stays with R11's measurement.
- It does not wire `WorkflowStore` before receipts are honest and verified (U12 comes last).
- It does not include the Skydive or FreeFall operating-system architecture. That is recorded as a separate research initiative ([PHASE_4_IMPLEMENTATION_PLAN.md §7](PHASE_4_IMPLEMENTATION_PLAN.md#7-out-of-scope-separate-research-initiative)).
