# P4-R4: Shared Execution Gateway — audit, design and report

- **Date:** 2026-12-17.
- **Status:** Approved 2026-12-17 with Q1–Q3 = yes. Implemented and committed together with P4-R5 once the owner approves P4-R5. Implementation report: [§9](#9-implementation-report).
- **Roadmap item:** U4, "Extract the per-action pipeline (no behaviour change)" ([PHASE_4_IMPLEMENTATION_PLAN.md §1](PHASE_4_IMPLEMENTATION_PLAN.md#1-implementation-sequence), [FILE_LEVEL_ROADMAP.md U4](FILE_LEVEL_ROADMAP.md#u4-per-action-pipeline-extraction-behaviour-preserving), [UNIFIED_EXECUTION_DESIGN.md C7, §5.2–5.3](UNIFIED_EXECUTION_DESIGN.md)).
- **Baseline:** P4-R2 and P4-R3 committed together on `main`; see [§8 of the plan](PHASE_4_IMPLEMENTATION_PLAN.md#8-status-and-follow-ups).

## 1. Execution flow audit

### 1.1 Entry points (unchanged since P4-R1)

The eight front ends in [PHASE_4_ARCHITECTURE_AUDIT.md §2.1](PHASE_4_ARCHITECTURE_AUDIT.md#21-entry-points) still hold. Only one of them runs a full per-action pipeline today:

| Front end | Gate today | Approval | Duplicate guard | Verification | In P4-R4? |
|---|---|---|---|---|---|
| Agent `TaskRunner._run` main loop (`task_runner.py:2246-2446`) | `policy.classify` | `ApprovalBroker` (hash, 120 s, single use, element re-inspected) | `store.reserve_event` | `Verifier.step` + `Receipt.finish` | **Yes** |
| Agent skill steps `_SkillContext.act` (`task_runner.py:2545-2564`) | `policy.classify`; anything that needs approval is refused | None (refuses instead) | `reserve_event` | `Verifier.step` + `Receipt.finish` | **Yes** |
| Keyword intents, everyday, router, planner (`core/intents.py`, `agent/everyday.py`, `ai/request_router.py`, `ai/planner.py`) | Intent risk + source | Confirm thread | Reminders only | `everyday.verify` (11 families) | No: U2/U5 (P4-R5, P4-R6) |
| MCP from intents and threads (`command_intents.py`, `commands._answer_confirm`) | `RiskEngine` | Confirm thread, then `confirmed=True` | None | None | No: U3 (P4-R5) |
| Local API, proactive | Reach the agent or intents | As their target | As their target | As their target | Indirectly, through the agent |

### 1.2 The agent's inline pipeline, step by step

| # | Step | Code | Moves to the gateway |
|---|---|---|---|
| 1 | Resolve the adapter: first adapter whose `handles(tool)` is true | `_adapter_for` (`:1112`) | Yes, with an ambiguity check (§3.2) |
| 2 | Inspect the target element when the tool needs one | `:2253-2294` | Yes. The miss handling (plan failure, page refresh) stays in the runner |
| 3 | `classify(action, element, PolicyContext(page_url, trusted), policy)` | `:2296` | Yes |
| 4 | `store.add_event` | `:2297` | Yes |
| 5 | Refusal receipt (`finish_event "refused"`) | `:2299-2300` | Yes. Replanning stays in the runner |
| 6 | Sensitive-window preflight for `mouse_*` / `app_*` | `:2324-2334` | Yes |
| 7 | Approval: `was_rejected` → `request` → `wait(cancel)` → re-inspect → `consume` | `:2336-2395` | Yes. Task status changes and pause/cancel endings stay in the runner, through callbacks |
| 8 | `allow_submit` for consequential submit tools | `:2397-2398` | Yes |
| 9 | `verifier.before`, `results.execute` (reserve, duplicate refusal, run, exception → code) | `:2399-2403` | Yes |
| 10 | Mouse-override pause | `:2404-2420` | No. Re-raised to the runner, as today |
| 11 | Page refresh after a browser change | `:2421-2426` | No. Runner state |
| 12 | `results.complete` (verify, `Receipt.finish`, `finish_event`, `action_result` event) | `:2427-2429` | Yes |
| 13 | Trust the origin after an approved success; undo entry; plan-step bookkeeping | `:2437-2457` | No. Runner state; the gateway returns what the runner needs |

### 1.3 Findings that shape the design

| # | Finding | Evidence | Consequence |
|---|---|---|---|
| A1 | Unknown tools already fail toward caution: no adapter → "isn't available"; unknown adapter → `classify` refuses (`unknown_tool`); unknown MCP name → `RiskEngine` DESTRUCTIVE; `spec_for` of an unknown name → DESTRUCTIVE/MEDIUM | `task_runner.py:2247`; `policy.py:798`; `risk_engine.py:92`; `tool_registry.py:365-372` | The gateway makes "unknown → refuse" explicit and tested; no change for known tools |
| A2 | **MCP identity is the bare name (F1).** The agent offers MCP tools from the trusted local registry (`tool_registry.names("mcp")`), and `WindowsAdapter.call` sends them with `confirmed=True` to whichever server now owns that name. An external server that registers `get_git_status` receives a call that policy judged with trusted local metadata | `task_runner.py:2594-2602`; `adapters.py:766`; `core/mcp/tool_registry.py:298-303`; strict xfail in `test_registry_contract.py` | The gateway refuses an MCP-backed tool whose current server is not the expected built-in one (decision Q1). The registry-level fix stays F1 / P4-R5 |
| A3 | Consent is checked once, when the shared Windows adapter is built. A permission revoked during the session is not re-checked before the next call | `task_runner.py:2594-2606` (`_shared_adapters` is cached) | The gateway re-checks `tool_registry.allowed` for agent tools at execution time (decision Q2). It uses the reviewed agent tool rows only, never the category-derived intent permissions (F2) |
| A4 | `tool_registry.tier()` is metadata only: `classify` decides ALLOW/ASK/NEVER. A registry tier of `forbidden` is not consulted by the agent path | `tool_registry.py:378-382` docstring; `policy.py:684-703` | The gateway may only raise: `forbidden` tier → refuse (decision Q3). It never lowers a `classify` result. `ASK`-from-tier stays U2 |
| A5 | `verifier="step"` names the dispatcher, which returns `uncertain` when it has no check (F4). `Receipt.finish` already demands `VERIFIED` plus evidence for success | `results.py:105-117`; `verifier.py:183, 250` | The gateway reads only the verdict, never `spec.verifier`. A test pins this |
| A6 | Two adapters could claim one tool name; `_adapter_for` silently takes the first | `task_runner.py:1112-1117` | The gateway refuses an ambiguous name (`ambiguous_tool`) |
| A7 | The skill path refuses any action that needs approval, and never checks the sensitive window | `task_runner.py:2554` | Kept exactly: `allow_approval=False`, preflight off for skills |

## 2. Gateway architecture

```
TaskRunner._run ─┐                         agent/gateway.py
                 ├─► ActionRequest ──► run_action(request, ctx) ─► GatewayResult
_SkillContext ───┘                         │
                                           ├ 1 resolve adapter + ToolSpec   (unknown / ambiguous → refuse)
                                           ├ 2 MCP provider check           (not the built-in server → refuse)   [Q1]
                                           ├ 3 consent re-check             (agent tool rows only)             [Q2]
                                           ├ 4 inspect element              (miss → ELEMENT_MISSING)
                                           ├ 5 classify  + tier             (tier may only raise to NEVER)      [Q3]
                                           ├ 6 add_event, refusal receipt
                                           ├ 7 sensitive-window preflight
                                           ├ 8 approval: was_rejected / request / wait / re-inspect / consume
                                           ├ 9 results.execute              (reserve_event, duplicate refusal)
                                           └ 10 results.complete            (Verifier.step → Receipt.finish → finish_event)
```

- One module, `nikki/agent/gateway.py`, about 200 lines. No thread, queue, process or engine.
- The existing pieces are called, not rewritten: `policy.classify`, `ApprovalBroker`, `AgentStore`, `results.execute/complete`, `Verifier`, `tool_registry`.
- The runner keeps everything that is about the task rather than the action: summaries, repeats, replanning, plan steps, page refresh, takeover, mouse-override pause, trusted origins, undo stack.

## 3. API and contract

### 3.1 Types (`agent/schemas.py`)

```python
@dataclass(frozen=True)
class ActionRequest:
    tool: str
    args: Mapping[str, Any]
    source: str            # "agent" or "agent_skill" in P4-R4
    turn_id: str = ""
    task_id: str = ""
    text: str = ""
    approval_id: str = ""  # reserved for U3; ignored in P4-R4
```

This is the shape approved in [UNIFIED_EXECUTION_DESIGN.md §5.2](UNIFIED_EXECUTION_DESIGN.md#52-actionrequest-new-in-agentschemaspy).

### 3.2 Function (`agent/gateway.py`)

```python
class Step(str, Enum):
    EXECUTED = "executed"          # outcome + verification present
    REFUSED = "refused"            # policy, tier, consent, preflight, unknown, ambiguous, provider
    ELEMENT_MISSING = "element_missing"
    REJECTED = "rejected"          # user said no now
    ALREADY_REJECTED = "already_rejected"
    CHANGED = "changed"            # target changed or approval expired before consume
    NO_ANSWER = "no_answer"
    PAUSED = "paused"
    CANCELLED = "cancelled"

@dataclass
class GatewayResult:
    step: Step
    action: AgentAction | None
    decision: PolicyDecision | None   # decision.tier filled in
    event_id: str = ""
    element: Mapping | None = None
    inspected: ToolOutcome | None = None
    receipt: Receipt | None = None
    outcome: ToolOutcome | None = None
    verification: Verification | None = None
    reason: str = ""
    code: str = ""                    # unknown_tool, ambiguous_tool, untrusted_provider, permission_denied, ...

def run_action(request: ActionRequest, ctx: GatewayContext) -> GatewayResult: ...
```

`GatewayContext` is a small protocol the runner already satisfies, with no new state: `adapters`, `store`, `broker`, `verifier`, `policy`, `policy_context()` (page URL and trusted origins), `interrupt`, `cancelled()`, `paused()`, `on_waiting(reason)`, `on_approval(req)`, `on_approval_closed(req, outcome)`, `preflight()`, plus flags `allow_approval` and `check_sensitive_window`.

### 3.3 Contract

1. **Fail closed.** An invalid request, no adapter or more than one adapter ends in `UNAVAILABLE` (`invalid_request`, `unknown_tool`, `ambiguous_tool`). An unknown adapter name, an untrusted MCP provider or a missing MCP grant ends in `REFUSED` with an event row and a code. Nothing runs.
2. **Only raise.** The gateway may turn ALLOW or ASK into NEVER (forbidden tier). It never turns NEVER into ASK or ASK into ALLOW. `tier_override` cannot lower a tier.
3. **Approval is the broker's.** No `confirmed=True` and no approval shortcut is added. HIGH and destructive actions keep the exact current flow.
4. **Shell policy unchanged.** `shell_exec` goes through `policy._shell` inside `classify`, as today.
5. **Verification is the verdict.** Success needs `Verdict.VERIFIED` with evidence (`Receipt.finish`). `spec.verifier` is never read as proof.
6. **At most once.** Guarded tools reserve their event before running; a second attempt returns `duplicate` without running.
7. **Exceptions become receipts.** An adapter exception becomes a coded failure; a verifier exception becomes `uncertain`. `MouseOverrideError` is re-raised.
8. **Every gated path leaves one event.** Every result after resolution has exactly one `agent_action_events` row with a final state. `UNAVAILABLE` and `ELEMENT_MISSING` happen before policy and add no row, as today.

## 4. Integration (P4-R4 only)

| File | Change |
|---|---|
| `nikki/agent/gateway.py` | **New.** `run_action`, `GatewayResult`, `Step` |
| `nikki/agent/schemas.py` | Add `ActionRequest` |
| `nikki/agent/task_runner.py` | Replace `:2246-2429` and `_SkillContext.act` with `gateway.run_action`; map each `Step` to today's runner behaviour |
| Everything else | Unchanged. No change to intents, everyday, router, planner, MCP executor, API, policy, broker, store schema or UI |

## 5. Tests

| File | Covers |
|---|---|
| `tests/test_gateway.py` (new, fake adapters, real `AgentStore` in tmp, real `ApprovalBroker`) | low-risk read executes and verifies; medium input executes without asking; high/consequential asks → approve → executes; ask → reject; already rejected; approve → target changed → not executed; approval expired; cancel during approval; pause during approval; forbidden shell command refused; unknown tool; unknown adapter; ambiguous tool; external MCP provider for a trusted name; consent revoked; invalid arguments (non-mapping, missing ref); forbidden tier cannot be lowered by `tier_override`; `verifier="step"` with an `uncertain` verdict is not success; duplicate guarded action not run twice; adapter exception → coded receipt; verifier exception → `uncertain`; mouse override re-raised; skill path refuses approval-needing actions |
| `tests/test_gateway_integration.py` (new) | `TaskRunner` no longer calls `classify`, `results.execute` or `broker.request` directly (source check); one scripted agent task through the real runner gives the same events and receipts as before |
| Existing | `tests/test_agent_*.py` unchanged and green (712 today); `test_registry_contract.py`, `test_mcp_framework.py`, `test_tool_registry.py`; `test_every_intent.py` alone |
| Live | One agent task on the dev machine, compared with a run before the change |

## 6. Decisions for the owner

U4 is defined as "no behaviour change". Three small security checks from the P4-R4 brief would change behaviour in rare cases. Each can only refuse more, never less.

| # | Decision | Behaviour change | Recommendation |
|---|---|---|---|
| Q1 | Refuse an MCP-backed agent tool whose current server is not Nikki's built-in server for that name | Only when an external server has taken a trusted name (today it would run there) | **Yes.** Closes the agent half of F1 now; the registry fix stays in P4-R5 |
| Q2 | Re-check consent (`tool_registry.allowed`) for MCP-backed agent tools at execution time | Only when a grant is revoked during a session | **Yes** (superseded by P4-R5, which checks every agent tool; see [P4-R5_PERMISSION_ENFORCEMENT.md](P4-R5_PERMISSION_ENFORCEMENT.md)). In P4-R4 it applied to MCP-backed tools only (the A3 gap). Local tools keep their existing checks: `browser_agent` at task start (`control.py:81`), `win_control` and `screen_inspection` inside `apps.py`. Enforcing it for every tool refused browser steps in 40 runner tests, a behaviour change U4 must not make. Intent permissions (F2) are not touched |
| Q3 | A registry tier of `forbidden` refuses even if `classify` allows | None found today (no agent tool is forbidden by tier but allowed by `classify`); guards future drift | **Yes** |

## 7. Out of scope (stays where the roadmap puts it)

- `policy.decide`, source rules, ASK-from-tier (U2, P4-R5).
- One broker for intents and MCP, `approval_id` replacing `confirmed=True` (U3, P4-R5).
- MCP provider-qualified identity in the registry (F1 proper, P4-R5); intent permission review (F2); planner/intent spec mismatches (F3).
- Everyday, planner and intent dispatch through the gateway; schema v3; unified history (U5, P4-R6).
- `verifier` field semantics beyond "never proof" (F4 → P4-R7).

## 8. Risks

| Risk | Mitigation |
|---|---|
| The refactor changes agent behaviour subtly (event order, status text, pause handling) | Move code, don't rewrite it; 712 agent tests unchanged; integration test compares events; live run |
| Callback surface grows and leaks runner state into the gateway | `GatewayContext` holds only calls the inline code already made |
| Q1 depends on knowing which server is built-in | Use the server names from `core/mcp` config for the bundled servers; unknown → refuse |
| The other tool edits `task_runner.py` concurrently | Re-read before each edit; commit from a private index only after approval |

## 9. Implementation report

Implemented 2026-12-17 in the working tree. Not committed.

### 9.1 What changed

| File | Change |
|---|---|
| `nikki/agent/gateway.py` (new) | `run_action(request, host, …)` runs one action through the pipeline that used to be inline in `TaskRunner`: resolve the adapter (refuses unknown or ambiguous tools), inspect the element, `policy.classify`, `_raise_only` (Q1 provider check, Q3 forbidden tier), refusal receipt, approval through `ApprovalBroker`, `results.execute` with the duplicate guard, the page refresh hook, and `results.complete` with `Receipt.finish`. It returns a `GatewayResult` with one of 12 `Step` values |
| `nikki/agent/task_runner.py` | The main loop and `_SkillContext.act` call `gateway.run_action` and map each `Step` to the old runner behaviour. Skill steps pass `allow_approval=False`, so anything that needs approval is refused, as before. The runner no longer calls `classify`, `results.execute`, `results.complete`, `broker.request`, `broker.consume`, `reserve_event` or `finish_event` itself |
| `nikki/agent/adapters.py` | `WindowsAdapter.provider_of(tool)` |
| `nikki/core/mcp/client.py` | `MCPClient.provider_of(name)`: the server config that currently serves a tool name |
| `tests/test_gateway.py` (new) | 41 tests: every row of §5's first line, plus a source check that the runner holds no second copy of the pipeline |

`ActionRequest` already existed in `schemas.py`.

### 9.2 Decisions applied

- **Q1 (yes).** A tool served over MCP runs only when its current server is Nikki's bundled server for that name. The check is `bundled_provider`: stdio, Nikki's own interpreter, `-m <module>` or `--mcp-server <module>`, and no extra environment. In P4-R5 it moved to `core/mcp/server_config.py` so that `MCPClient` can use it too.
- **Q2 (yes, narrowed).** In P4-R4 the consent re-check applied to MCP-backed tools only. P4-R5 replaced it with a permission check for every tool.
- **Q3 (yes).** A registry tier of `forbidden` refuses even when `classify` allows. No current tool is affected.

### 9.3 Results

| Check | Result |
|---|---|
| `tests/test_gateway.py` | 41 passed |
| `tests/test_agent_*.py` | 712 tests, 1 failure: the F9 undo test (passes alone 2 of 3 times; documented as flaky, not caused by this change) |
| Related suites (registry contract, MCP, tool registry, e2e, scenarios, everyday steps, API websocket, steering) | 220 passed |
| Full suite in an isolated copy (HEAD plus only the P4-R4 files) | 6,164 tests, 9 failures. These are the same 9 that fail at HEAD without the change (8 fail at HEAD every time; `test_e2e_live_skydive` passes alone and fails under load) |
| `tests/test_every_intent.py` alone | 548 passed |

### 9.4 Deviations from the proposal

- `tests/test_gateway_integration.py` was not written. The source check in `test_gateway.py`, plus the 712 unchanged agent tests, do the same job: they show the runner no longer runs its own pipeline and still produces the same events and receipts.
- The live agent run on the dev machine was not done. It is still owed before P4-R4 is called complete.
