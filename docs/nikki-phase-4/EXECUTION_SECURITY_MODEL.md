# Execution Security Model

- **Date:** 2026-12-17.
- **Status:** proposal for review, built on the controls that already exist.
- **What it does:** defines risk tiers, the approval policy for each tier and each source, the evidence rules for verification, and the security gaps found in this audit.
- **Scope:** reuses the existing security architecture. Nothing is replaced. Phase 1's controls (keystore, HMAC audit, loopback API, untrusted-content framing) are summarised in [../nikki-phase-1-audit/SECURITY_AUDIT.md](../nikki-phase-1-audit/SECURITY_AUDIT.md) and not repeated here.

## 1. Risk tiers

Nikki has three risk vocabularies today:

- intent `Risk` (`core/intents.py:51`);
- agent `ActionClass` (`agent/schemas.py:63`);
- MCP `RiskMode` (`core/mcp/security/risk_engine.py:11`).

The proposal keeps all three and adds **one function**, `tier(spec, args, context)`, which maps them onto four tiers. The table states the mapping.

| Tier | Meaning | Examples (from the brief) | Maps from |
|---|---|---|---|
| **Low** | Reads, or reversible navigation with no external effect | Reading information, searching files, opening apps, reading webpages, listing windows, screenshots | `ActionClass.READ`, `NAVIGATE`; intent `Risk.LOW` with a READ/NAVIGATE spec; `RiskMode.READ_ONLY` (after the fixes in §4) |
| **Medium** | Creates or changes the user's own data or settings in a reversible way, or sends data outward without committing anything | Creating files, editing documents, changing app settings, typing into forms, sending data to external services (search queries, form fields before submit), clipboard writes | `ActionClass.INPUT`, `CONSEQUENTIAL` with an undo; intent `Risk.MEDIUM`; `RiskMode.REVERSIBLE` |
| **High** | Hard or impossible to undo, privileged, or commits something outward | Deleting files (even to the Recycle Bin), installing software, privileged or system commands, system configuration, sending messages or emails, form submits that buy, post or delete, killing processes, wiping memory | `ActionClass.DESTRUCTIVE`, `SYSTEM`, `CONSEQUENTIAL` without an undo; intent `Risk.HIGH`; `RiskMode.DESTRUCTIVE`; any `comms_send` permission |
| **Forbidden** | Never executed by Nikki | Typing card numbers or into password, OTP or security-code fields; submitting a payment; writing `.git`, `.env` or executable files; protected system roots; forbidden shell patterns | `policy._never(...)` today (`agent/policy.py:59`) |

**Financial transactions are Forbidden, not High.** Nikki may navigate to a checkout page and fill non-secret fields with approval. The final payment action is handed to the user: a takeover, as is done today for CAPTCHAs (`policy.py:797-823`; `task_runner.py:2514-2523`). This extends the existing card-number refusal (`policy.py:63-81, 638-639`).

**Unknown or incomplete metadata is High.** This keeps today's safe default, where an unknown tool is DESTRUCTIVE/MEDIUM (`agent/tool_registry.py:241-242`).

## 2. Approval policy

### 2.1 Per tier

| Tier | Policy | Binding | Expiry | Who may approve | Logged |
|---|---|---|---|---|---|
| Low | Run. No prompt | — | — | — | Event + audit |
| Medium | **Ask once per action**, unless **all** of these hold: (a) the user's own words in this turn asked for this exact action (the existing `asked_to_act` / `_keywords_agree` test, `request_router.py:416-448`); (b) the spec has an `undo`; (c) the target is inside allowed roots or an allow-listed app. If they all hold, run and say what was done | Approval: SHA of tool + args + target fingerprint (as `ApprovalBroker.action_hash`, `approvals.py:142`) | 120 s (`APPROVAL_TTL_S`) | Voice, on-device dialog, or local API | Event + audit + approval row |
| High | **Always ask, every time**, whatever the source or wording. Never auto-approved by a proactive path, a resumed task, or an earlier approval | Same hash binding; element re-inspected before use (as `task_runner.py:2382-2392`) | 120 s | **Voice or on-device dialog only** (decision D2) | Event + audit + approval row |
| Forbidden | Refuse with the reason; offer a takeover where it makes sense | — | — | Nobody | Event (`refused`) + audit |

### 2.2 Per source

Today the intent gate depends on the source (`core/intents.py:240`):

- a spoken MEDIUM intent runs;
- a typed MEDIUM intent asks;
- a spoken HIGH intent without `confirm_voice` runs.

The proposed policy removes the source dependence, **except** that the source can make a request *stricter*:

| Source | Low | Medium | High |
|---|---|---|---|
| `voice`, `typed` (the user's own words this turn) | Run | §2.1 rule | Ask |
| `router`, `ai_planner` (a model chose the tool) | Run | Ask unless the user's words name the action (`_keywords_agree`) | Ask |
| `agent` (`TaskRunner` step) | Run | `policy.classify` (today's ALLOW/ASK, unchanged) | Ask |
| `proactive:*` | Run only if the suggestion is autonomous (`mind/decide.py:152, 194`) | **Ask** | **Never.** Propose only |
| `api` | Run | Ask | Ask; approval must be local |
| `resume` (a task restarted after a crash) | Run | Ask again | Ask again |

### 2.3 Rules that apply to every approval

1. **Bound:** an approval covers one action hash. A changed target means a new question (`Outcome.CHANGED`, `approvals.py:234-251`).
2. **Single use:** `consume` marks it used (`store.py:402-409`).
3. **Expiring:** after 120 s it expires. An expired approval pauses the task with "You didn't answer my question" (`task_runner.py:2371-2380`).
4. **Remembered refusals:** a rejected hash is not asked again in the same task (`store.py:419-425`).
5. **Voided on restart:** startup reconcile voids open approvals (R7, `mind/work_state.py:454`).
6. **Visible:** every ask shows the masked details (`approvals.mask_details`, `:83-94`). The question names the exact target and value. "Run a command in the terminal?" is not acceptable (G2).
7. **Not inherited:** an everyday step escalated to the agent does not carry its turn's approvals.

## 3. Evidence-based verification

"The command returned successfully" is never enough on its own. Each action type has a required evidence source. A step without that evidence is reported **"done, not checked"** (`uncertain`), never "done".

| Action type | Evidence that counts as `verified` | Present today |
|---|---|---|
| Open or focus an app | A matching top-level window exists and is foreground | Partial: `everyday.verify` waits for a window (`everyday.py:462-466`). `window_manage` and NAVIGATE trust adapter-returned names (`verifier.py:438-454`) |
| Close an app or window | The window is gone, or its process exited | Yes (`everyday.py:312`) |
| Snap or move a window | The rectangle is within tolerance of the work-area half | Yes (`everyday.py:340`) |
| Click or type in an app | UIA state delta, focused-value read-back, or `verified` from the adapter | Partial: `apps._wait_for_ui_delta` (`apps.py:865`). Often `uncertain` |
| Keys or hotkey | Window state delta; clipboard digest for copy | Yes, `uncertain` when no delta (`verifier.py:319-334`) |
| Write or edit a file | Exact read-back of the content; size/hash | Yes (`files.py:289-299`, `verifier.py:404-412`) |
| Move, copy, rename | Destination exists; source gone (move); size equal | Yes (`verifier.py:285-297`) |
| Delete (Recycle Bin) | Path gone and undo id recorded | Partial (`verifier.py:455-458`) |
| Shell, read tier | Exit code 0 with output captured | Yes |
| Shell, mutating tier | **An `expect` postcondition:** path exists or changed, output pattern, port listening, process exists | **No.** Exit code 0 = verified (`shell.py:599`) (G5) |
| Package install | Exit code 0 **and** the manager reports the package installed (`winget list`, `pip show`) | Partial: exit code + adapter `verified` |
| Browser navigate | Final URL is the same site as the target | Yes (`verifier.py:46`) |
| Browser submit | Success URL or text pattern, and no error pattern | Yes (`verifier.py:14-25`) |
| Download | The file is present in the downloads folder with non-zero size | Yes (`verifier.py:258`) |
| Reminder, note, to-do | The store count increased | Yes (`everyday.py:490-495`) |
| Volume | The master volume moved in the asked direction | Yes (`everyday.py:496-505`) |
| MCP tool | A structured result with `ok` and evidence fields | **No.** String result; audited `ok` when no exception (`tool_executor.py:120-122`) |
| Intent with no check | — | Reported `ok` (`everyday.py:506`) (R3b) |

## 4. Gaps found in this audit

| ID | Gap | Evidence | Severity | Fix | Roadmap |
|---|---|---|---|---|---|
| **G1** | Spoken HIGH intents run without confirmation. "Forget everything about me" wipes facts, episodes, milestones, habits, conversations, journal, digests, beliefs, goals and plans at once. Of the 3 HIGH intents, `FORGET_ALL_MEMORY` acts immediately; the two `MCP_KILL_*` handlers open their own confirm thread | `core/intents.py:240`; `command_intents.py:2251-2282, 3047`; [PROBE] 3 HIGH intents, `confirm_voice=0` for all | **High** | HIGH always asks, whatever the source (one-line change at `intents.py:240`), plus a test that every HIGH intent asks by voice | U0a |
| **G2** | `TERMINAL_EXECUTE` types any spoken command into an open terminal. It bypasses `_SHELL_FORBIDDEN_RE` and the tiers, and its confirmation does not name the command | `command_intents.py:1601-1632`; `core/intents.py:204-213` | **Medium-High** | Classify with `policy._classify_shell_tier`; refuse forbidden commands; read tier runs; others ask with the command quoted (`confirm_prompt`) | U0b |
| **G3** | MCP `run_project_tests` is `READ_ONLY` but runs repository code. `set_display_brightness` is `READ_ONLY` but changes a setting. In the agent, `READ_ONLY` makes the call ALLOW (`policy.py:690-694`) | `risk_engine.py:37, 42`; `dev_tools_server.py:231, 438` | Medium | `run_project_tests` → REVERSIBLE (asks; the user opted into dev tools); brightness → REVERSIBLE | U0e |
| **G4** | MCP confirmation is a bare `confirmed` boolean: no hash, no expiry, not single-use. A LOW intent (`MCP_FLUSH_DNS`) passes `confirmed=True` for a SYSTEM tool | `tool_executor.py:65-94`; `command_intents.py:609-616, 668-676` | Medium | `approval_id` consumed through `ApprovalBroker`; until then raise `MCP_FLUSH_DNS` to MEDIUM and drop `confirmed=True` | U0f, U3 |
| **G5** | Shell exit code 0 counts as verified for any tier | `shell.py:591-600`; `verifier.py:335-348` | Medium | `verified` only for the read tier; mutating tiers need `expect` or end `uncertain` | U6 |
| **G6** | A shell timeout kills `cmd.exe` but not its children (`subprocess.run(shell=True)`) | `shell.py:565-584` | Medium | Run in a Windows Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`; terminate the job on timeout or cancel | U9 |
| **G7** | API approvals count the same as on-device approvals for every tier | `api/app.py:619-624` | Low-Medium (needs the local bearer token) | HIGH needs voice or dialog; the API gets 403 `local_decision_required` (decision D2) | U3 |
| **G8** | Source-dependent confirmation: spoken MEDIUM runs, typed MEDIUM asks | `core/intents.py:240` | Medium (consistency; users learn the wrong mental model) | §2.2 table | U2 |
| **G9** | The intent browser's `browse_click` is not checked by the danger-word and cross-origin policy that guards `browser_click` | `web_actions.py:416-452`; `policy.py:142-160` | Low-Medium | Route `browse_click` through `policy.danger_reasons` before clicking | U2 |
| **G10** | The agent goal queue evicts silently at 3 | `control.py:626, 895-897` | Low | Refuse a 4th goal with "I already have 3 queued" | U0d |
| **G11** | The error taxonomy uses substring matching. `search_refused` is reported as "I don't have permission to perform that action." | `results.py:23-35, 59`; [TEST] 2 failing tests in `test_agent_research.py` | Low (honesty) | Exact code map; unknown codes → `execution_failure` | U0c |
| **G12** | Agent → MCP destructive calls ask twice | `adapters.py:766`; `tool_executor.py:86-92` | Low (UX; trains users to click through) | One approval via `approval_id` | U3 |

**Already closed since Phase 1:**

- S1/S2: secrets kept out of child processes (`core/child_env.py`, used by all 14 subprocess paths);
- the `env:` probe is now the system tier (`policy.py:492`).

**Open from Phase 1, still relevant here:**

- S3: inferred facts stored as `confirmed`. R4 is in the working tree, uncommitted;
- S4: optional update checksum;
- S5: WebSocket token in the query string.

## 5. Duplicate-action prevention

| Layer | Rule |
|---|---|
| Turn | `turn_id` + tool + argument hash = `idempotency_key`. A unique index refuses the second insert (schema v3) |
| Create-type intents | Reminders keep the existing `reminder_requests` table. Notes, to-dos and facts reject an identical create within 60 s for the same turn or the same normalised text (R8) |
| Agent | `reserve_event` refuses a second attempt of a guarded action (`results.py:94-103`). This is unchanged |
| Retry | Allowed without a new approval only when `ToolSpec.idempotent` is true and the error is transient |
| Resume | An action whose last event is `running` (outcome unknown) is never re-run automatically. Nikki asks: "I may have already sent X. Check before I try again?" |

## 6. Data protection in execution

These rules are unchanged and enforced in one place by the pipeline:

- arguments are stored only as an HMAC (`agent/store.py:1-5`); evidence is redacted and capped at 300 characters (`results.py:56`);
- page, window, file and tool text is framed as untrusted before reaching a model (`task_runner.py:76-150, 487-499`; `core/mcp/security/sanitizer.py`);
- child processes get the `child_env` allowlist (`core/child_env.py`);
- approval questions use `mask_value` and `mask_details` (`approvals.py:66-94`);
- the audit log is HMAC-chained and verifiable (`core/audit.py`; `api/app.py:845`).

## 7. Threat model (single-user desktop)

| Actor | Can | Control |
|---|---|---|
| The owner | Everything, with approvals for medium and high | Tiers, approvals, double-Esc |
| Content Nikki reads (web pages, files, windows, tool output) | Try to steer the model (prompt injection) | Untrusted framing; policy is decided on the tool and arguments, never on model text; HIGH always needs a human |
| A mistaken model step | Choose the wrong tool or arguments | Schema validation, policy, approvals, verification, undo |
| Another local process running as the user | Read the keystore token and call the local API | Loopback only; HIGH approvals need a local decision (D2) |
| Someone else at the keyboard or in mic range | Speak commands | Out of scope for Phase 4. Wake word and face auth exist (`interaction/face_auth.py`); HIGH tier still asks |
