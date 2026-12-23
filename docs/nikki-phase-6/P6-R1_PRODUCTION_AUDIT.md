# P6-R1 Production Audit

Date: 2026-12-23. Decision: **production approval withheld**.

This is the initial audit, not completion of Phase 6 security or end-to-end validation. Application code was not changed. P6-R2 requires the owner's explicit review and approval.

## Repository baseline and evidence limits

- Branch `main`; HEAD `689e088102129c4bbac06ea57fda981dd045fe54`.
- Other worktrees: `nikki-tauri` at `2371a63c` (`feat/tauri-shell`), and `nikki-ui` at `9b74c070` (`ui/friendly`). Neither was changed.
- The working tree has extensive pre-existing staged, unstaged and untracked work. The unstaged diff reported 71 files, 3,571 additions and 903 deletions; untracked Phase 5 reports, implementations, tests and artifacts are additional. Tracked scratch deletions also predate this audit. Findings apply to this working tree, not a reproducible release at HEAD.
- Reviewed Phase 1–3 completion reports, Phase 4 permission/approval material, Phase 5 R5/R6, completion, R12 and R13 reports; checked relevant implementation and regression evidence. Historical totals below are attributed to those reports, not presented as fresh execution.
- No live desktop, microphone, browser, installation, hardware matrix or destructive recovery exercise was performed. Complete Phase 1–5 acceptance is not established by this audit.

## Architecture and previous-phase status

| Component | Current evidence and status |
|---|---|
| Windows UI and lifecycle | PySide6 desktop companion, Hub and QML avatar; background worker integration in `nikki/ui/bubble.py`, entry point `nikki/main.py`. Phase 5 adds lazy tabs and asynchronous avatar loading. Live stability remains release-gated. |
| AI brain and routing | `llm.py`, local/Ollama managers, request router and planner support optional models, fallback, resource policy and tool shortlisting. Availability and routing tests do not establish live task accuracy. |
| Execution | Phase 1's adapters, task runner and verifier provide observation/action/verification; Phase 4 gateway centralizes per-action policy and permission checks. Source inspection confirms post-approval permission recheck and target-bound consumption. |
| Browser | Phase 2 documents isolated and user-browser adapters, visual actions and network guards. That report explicitly left sandbox egress and noVNC validation gaps; closure was not established here. |
| Control plane | Phase 3 local API, WebSocket supervision and approval presenters exist. Current API approval decisions pass through the broker. Local versus API approval authority remains a Phase 4 policy gap. |
| Memory and reminders | SQLite migration and delivery claims exist in current reminder code, despite its stale JSON-only module introduction. `agent/store.py` includes migration and action claiming. Atomic JSON helpers coexist with SQLite stores. Backup/restore and corruption handling need broader validation. |
| Voice and perception | STT/TTS lifecycle, lazy audio, camera cache and optional components have focused coverage recorded in Phase 5. Real microphone failure, multilingual accuracy and interrupted playback remain unverified here. |
| Packaging | Python >=3.11 metadata and Windows Inno Setup/PyInstaller sources exist. Slim installer requests lowest privilege and uses local application storage. Clean installation, upgrade and uninstall have not been executed. |

Prior completion headings must not be treated as unconditional approval. Phase 2 itself lists remaining gaps; Phase 4 R6 lists incomplete design requirements; Phase 5 R12 explicitly says it is not fully closed. R13 improves startup but retains a substantial post-ready UI stall.

## R5 and R6 verification

The request does not identify a phase for R5/R6, so both Phase 4 and Phase 5 were examined.

**Phase 4 R5:** `gateway.authorize()` rejects unknown permission contracts and checks current grants; `run_action()` checks authorization before execution and again after approval. Focused gateway and permission-contract regressions were selected. This supports the implemented gateway contract, not a proof that every legacy execution route is covered.

**Phase 4 R6:** approval lifecycle code includes revoked/consumed states, broker listeners and action-bound consumption. The current API `_decide_approval()` invokes `broker.decide(..., "api")` without a local-only tier check at that boundary. The implementation report explicitly leaves HIGH API approvals, local approval for memory deletion, provider binding and legacy MCP confirmation unresolved. `nikki/agent/adapters.py:809` still passes `confirmed=True` to MCP. This is a concrete incomplete integration contract; an exploitable bypass was not demonstrated in this audit.

**Phase 5 R5:** `resources.ExecutionProfile` and the router contain model residency/keep-alive policy. Tests cover resource tiers and residency. Real low-RAM model fit and externally managed Ollama limits remain unproven.

**Phase 5 R6:** planner `tool_definitions()` calls `_permitted()` before shortlisting (`planner.py:1057`); request-router shortlisting and schema-preservation tests exist. Fresh focused tests passed. Prompt-size reductions in the R6 report are historical measurements, not new latency measurements.

## Findings and correction priorities

Severity denotes release impact; an evidence gap is not a confirmed vulnerability.

| ID | Severity | Finding and evidence | Required closure |
|---|---|---|---|
| P6-01 | High | Approval design remains incomplete: API HIGH-tier decision policy, memory deletion approval, legacy MCP `confirmed=True`, provider binding and lifecycle correlation remain open in Phase 4 R6 and relevant current source. | Resolve intended authority model in R2, trace all entry paths and add denial/replay/provider-change regressions. |
| P6-02 | High | Data recovery risk: `core/save.py` returns defaults for corrupt/unreadable JSON and silently swallows write failures. Atomic replacement protects against torn writes, but does not report failed persistence or quarantine corrupt originals. | Trace affected user-data callers, test disk-full/access-denied/corrupt-file behavior, preserve originals and require evidence before claiming persistence. No actual user-data loss was induced. |
| P6-03 | High | Historical full-suite failures remain unreconciled against this working tree. R12 records 23 failures and 5 errors initially, followed by selected fixes; its later counts differ between sections. | Re-run complete suites with isolation, classify every result and retain machine-readable evidence. Do not waive failures as merely pre-existing. |
| P6-04 | High | R13 records a 15.631-second post-ready QML stall, despite ready time improving to 6.069 seconds. Peak RSS remains about 893 MB on the measured host. | Validate cold startup responsiveness and optimize the remaining stall; establish resource budgets on supported hardware. |
| P6-05 | High | Release evidence missing for clean Windows installation, update rollback, corruption recovery, complete workflow and prolonged operation. | Execute controlled Windows 10/11 and standard-account release scenarios with isolated data and recorded outcomes. |
| P6-06 | High | Phase 2 documented sandbox egress enforcement incomplete; current closure not verified. | Reconcile sandbox configuration and enforce/test outbound restrictions before advertising isolation. Treat as unresolved, not newly reproduced. |
| P6-07 | Medium | Core dependencies still include OpenCV, Playwright, MCP, FastAPI and Uvicorn in `pyproject.toml`; optional-runtime imports do not make installation lightweight. | Define supported installation profiles and measure offline/missing-component behavior. |
| P6-08 | Medium | Authentication, credential storage, log redaction, retention/deletion and prompt-injection resistance have not received exhaustive current-source validation. Gateway event recording includes action arguments; end-to-end redaction needs examination. | R2 source-to-sink review and synthetic-secret tests across logs, API responses and persisted events. No secret files were inspected. |
| P6-09 | Medium | Soak, real low-memory hardware, multilingual speech and failure recovery evidence remains incomplete. Phase 5 hardware tiers are policy simulations except the development host. | Measure supported configurations; keep GPU settings unchanged. |
| P6-10 | Medium | Release is not reproducible from HEAD because implementation and tests include substantial uncommitted/untracked work. | Establish a reviewed release manifest after owner approval; no commit or cleanup is authorized here. |
| P6-11 | Low | Documentation drift: reminder module introduction describes JSON while implementation contains SQLite migration and delivery claims; earlier Phase 5 completion summaries are superseded by R12/R13. | Reconcile operational documentation with current persistence and latest evidence. |

No Critical finding was confirmed in this bounded audit. That is not a declaration that none exists.

## Fresh validation

Tests use `tests/conftest.py` isolation for data, credentials-file writes, microphone and voice, and an offline HTTP guard. This validates deterministic behavior rather than live peripherals.

1. A broad `pytest --collect-only -q` attempt was interrupted and subsequently stopped; no usable collection result was obtained.
2. Initial focused execution failed during fixture setup: Windows denied access to `AppData/Local/Temp/pytest-of-durga`. A one-test diagnostic reproduced this exact `PermissionError`; these are environment errors, not application assertion failures.
3. Retried with approved execution and a fresh workspace basetemp:

   `rtk proxy .venv/Scripts/python.exe -m pytest tests/test_p4r6_approval_lifecycle.py tests/test_execution_profile.py tests/test_model_residency.py tests/test_request_router_residency.py tests/test_router_shortlist.py tests/test_planner_shortlist.py -q -p no:cacheprovider --basetemp=.codex-tmp/p6r1-audit-20261223-a --maxfail=3 --tb=short`

   Result: exit 0; 139 passing test progress indicators, no failures/errors. Quiet configuration suppresses the usual summary.

4. Additional focused run: `tests/test_gateway.py`, `tests/test_permission_contract.py`, `tests/test_agent_recovery.py`, and `tests/test_memory_sqlite_migration.py`, using the same command options and fresh basetemp `.codex-tmp/p6r1-audit-20261223-b`. Result: exit 0; 105 passing test progress indicators, no failures/errors. Total fresh focused checks: 244 passed across ten files.

The full suite has not been rerun in P6-R1. Historical Phase 5 results and performance numbers above must not be interpreted as fresh acceptance evidence.

## Operational handoff and approval gate

Preserve the current working tree and user data. For later recovery tests, use disposable copies and retain corrupt originals; do not test rollback against the live database. Do not install optional models/dependencies or change GPU settings without approval. A future installer review must inspect the actual distribution manifest as well as installer exclusions; source configuration alone cannot prove that credentials are excluded from a built artifact.

Recommended sequence: review this audit; approve P6-R2 security scope and settle the approval-channel requirements; then validate reliability/data recovery, performance, deployment and end-to-end workflows in order. Each high-severity item needs explicit closure evidence before production approval. P6-R2 and later implementation have not begun.
