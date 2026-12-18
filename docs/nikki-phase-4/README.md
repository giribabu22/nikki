# Nikki Phase 4 (Unified Execution): P4-R1 Architecture Audit

- **Date:** 2026-12-17
- **Task:** P4-R1 only. Audit and architecture planning. No application code, setting or data file was changed. The only new files are the documents in this folder.
- **Code audited:** `main` at `ac10bd54`, read as the working tree (see below).
- **Status:** P4-R1 approved. P4-R2 is closed (U0g formally deferred). P4-R3 is approved with follow-up items. P4-R2 and P4-R3 are committed together. P4-R4 (gateway) and P4-R5 (permission enforcement) are implemented and awaiting owner approval. Current state and open follow-ups: [PHASE_4_IMPLEMENTATION_PLAN.md §8](PHASE_4_IMPLEMENTATION_PLAN.md#8-status-and-follow-ups). The findings below describe the code as audited for P4-R1.

## Documents

| # | Document | What it answers |
|---|---|---|
| 1 | [README.md](README.md) | Scope, method, headline findings |
| 2 | [PHASE_4_ARCHITECTURE_AUDIT.md](PHASE_4_ARCHITECTURE_AUDIT.md) | Deliverables 1–13: what exists for agent execution, browser, Windows control, files, terminal, tool orchestration, approvals and security, UI; what is missing, duplicated, insecure or slow |
| 3 | [UNIFIED_EXECUTION_DESIGN.md](UNIFIED_EXECUTION_DESIGN.md) | Deliverables 14–18: the 11 components (reuse vs. change), lifecycle and integration diagrams, DB schema v3, interface changes |
| 4 | [EXECUTION_SECURITY_MODEL.md](EXECUTION_SECURITY_MODEL.md) | Low/Medium/High/Forbidden tiers, approval policy per tier and per source, evidence rules for verification, gaps G1–G12 |
| 5 | [FILE_LEVEL_ROADMAP.md](FILE_LEVEL_ROADMAP.md) | Deliverable 19: items U0–U12 with exact files, changes and tests |
| 6 | [PHASE_4_IMPLEMENTATION_PLAN.md](PHASE_4_IMPLEMENTATION_PLAN.md) | Deliverables 20–22: task sequence P4-R2…R10, testing strategy, the measured baseline, dependencies, risks, open decisions D1–D5, known limitations |
| 7 | [P4-R4_GATEWAY_PROPOSAL.md](P4-R4_GATEWAY_PROPOSAL.md) | P4-R4: audit, design and implementation report for the shared execution gateway |
| 8 | [P4-R5_PERMISSION_ENFORCEMENT.md](P4-R5_PERMISSION_ENFORCEMENT.md) | P4-R5: permission audit, contract, intent mapping decisions and results |

These documents build on [../nikki-phase-1-audit/](../nikki-phase-1-audit/README.md) (2026-12-16). Phase 1 material is linked, not repeated.

## Method and evidence

| Tag | Meaning |
|---|---|
| **[CODE]** | Read in the source, cited as `path:line` relative to the repo root (package paths `nikki/...` are sometimes shortened to `agent/...`, `core/...`) |
| **[PROBE]** | Pure Python run against the real modules with an isolated `NIKKI_DATA_DIR`. No model calls, no audio, no UI, no subprocesses. Used to count intents by risk and tool specs and schemas |
| **[TEST]** | Existing pytest files run in this audit (results in [PHASE_4_IMPLEMENTATION_PLAN.md §2.4](PHASE_4_IMPLEMENTATION_PLAN.md#24-baseline-measured-in-this-audit-test)) |
| **[DOC]** | An earlier measurement or audit document, named where used |
| **[ASSUMPTION]** | Not verified here. Stated as such wherever it appears |

**What was executed:**

- 2 read-only probes;
- the execution test baseline: **980 passed, 3 failed**. Two failures are a real defect (G11). The third is order-dependent and passes alone.

**What was not executed:**

- the full test suite;
- `tests/test_every_intent.py`;
- any live UI test;
- any model or benchmark.

### Working tree at audit time

`git status` at the start, unchanged by this audit apart from adding this folder:

| State | Files |
|---|---|
| Staged | `nikki/ai/memory_reconcile.py`, `nikki/ai/preferences.py`, `nikki/core/db.py`, `tests/test_preference_recall.py` (new) |
| Staged and modified | `nikki/core/memory_fts.py` (new), `nikki/mind/recall.py`, `tests/test_memory_fts.py` (new) |
| Unstaged | `nikki/ai/episodic_memory.py`, `nikki/ai/semantic_memory.py`, `nikki/automation/command_intents.py` |
| Untracked | `AUDIT_STATUS_2026-12-17.md`; this folder |

Those changes belong to R4, R5 and R14 work and to another tool working in the same tree. They were read, not modified, and the test baseline ran against them as they were.

### Hardware note

The brief targets an 8 GB RAM, CPU-only Windows PC. This audit ran on the development laptop (i7-13650HX, 31.7 GB RAM, RTX 4060 8 GB). No model was loaded, so CPU-only figures come from earlier measurements [DOC].

## Headline findings

1. **Nikki already has the right execution pipeline, but only the agent uses it.** `TaskRunner` runs every action through:
   - policy;
   - a hash-bound, single-use, expiring approval;
   - a duplicate reservation;
   - execution;
   - verification;
   - a stored receipt.

   That sequence lives in `agent/task_runner.py:2296-2440`. The everyday intent path, which handles most voice requests, has none of the hash binding, persistence or default-honest verification.
2. **Two engines are right; five gates are not.** The two engines are `everyday.run_steps` (deterministic, CPU-friendly) and `TaskRunner` (model-driven). Keep both. Replace the five approval gates with one decision (`policy.decide`) and one broker (`ApprovalBroker`), and share one per-action pipeline (`agent/gateway.py`, extracted from the runner, not newly written).
3. **G1 (High):** "Forget everything about me", spoken, wipes all memory with no confirmation. HIGH intents only ask when the source is not voice (`core/intents.py:240`).
4. **G2 (Medium-High):** the voice terminal intent types any command into an open terminal. It bypasses the shell classifier and forbidden list, and its confirmation does not say which command will run.
5. **Verification is not always evidence-based:**
   - intents without a check report `ok` (R3b still open);
   - any shell command with exit code 0 is "verified";
   - MCP results are strings, audited `ok` when no exception occurs.
6. **The registry covers less than half of what Nikki can do.**
   - It holds 157 tool specs.
   - There are 264 intents, and only 49 of them have a spec.
   - Schemas live in five places [PROBE].
7. **Closed since Phase 1:**
   - secrets no longer reach child processes (S1/S2, `core/child_env.py`);
   - reminders are durable, with request-id de-duplication (R2);
   - interrupted tasks are reconciled at startup (R7).
8. **Missing capabilities:**
   - file watching;
   - long-running process handles;
   - process-tree kill on timeout;
   - browser dialog handling;
   - per-step resume;
   - workflow replay (`WorkflowStore` is still imported by nothing).
9. **CPU-only reality:** the AI router and multi-step agent are GPU- or cloud-grade. On the 8 GB target the deterministic everyday path does most of the work, so its safety and honesty matter most.

## Out of scope

Skydive / FreeFall operating-system architecture is recorded as a separate future research initiative ([PHASE_4_IMPLEMENTATION_PLAN.md §7](PHASE_4_IMPLEMENTATION_PLAN.md#7-out-of-scope-separate-research-initiative)).
