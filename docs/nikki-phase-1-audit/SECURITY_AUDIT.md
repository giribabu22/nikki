# Security and Production Readiness Audit

**Date:** 2026-12-16. Scope: a single-user Windows desktop assistant with a loopback API, local models, optional cloud models, browser and Windows automation, and local data.

## 1. Controls that exist (with evidence)

| Area | Control | Evidence |
|---|---|---|
| Authentication (local API) | A per-install bearer token, created with `secrets.token_urlsafe(32)` and stored in the keystore, compared in constant time | `nikki/api/auth.py:15-34` |
| Network exposure | The API binds to 127.0.0.1 only; other hosts are coerced to loopback | `nikki/api/app.py:30, 869, 891` |
| Secrets at rest | DPAPI (CryptProtectData) in `data/secrets.json` on Windows; OS keyring elsewhere; a plaintext key is migrated out of `.env` | `nikki/core/keystore.py:1-14, 120-200` |
| Audit log | An HMAC chain (`prev_mac` + canonical row); the key lives in the keystore; `verify()` exists | `nikki/core/audit.py:15, 77-78, 113-114, 133` |
| Agent arguments at rest | Only an HMAC of the arguments is stored; typed values, cookies and page text are never stored | `nikki/agent/store.py:1-5, 119-120` |
| Consent grants | Per-capability switches; `browser_agent` and `comms_send` off by default | `nikki/core/permissions.py:69-80` |
| Action policy | ALLOW / ASK / NEVER per action. Cross-origin activations and settings pages ask. Card numbers are detected (Luhn). Shell commands are tiered. Writes stay inside allowed roots. Protected working directories are refused. A CAPTCHA hands control to the user | `nikki/agent/policy.py:63-81, 137-160, 426-483, 486-561, 797-813` |
| Approvals | Bound to the action hash, time-limited, single-use; rejected hashes are remembered | `nikki/agent/store.py:279-334` |
| Prompt injection | Per-domain system prompts mark page, window, file and tool text as untrusted (`task_runner.py:78-128`). Tool output is wrapped in `<tool_output untrusted="true">` with tool-call markup neutralised (`core/mcp/security/sanitizer.py:15-41`). The planner prompt does the same (`ai/planner.py:1585`) | [TEST] `test_agent_injection.py`, `test_mcp_injection_guard.py` passed |
| Network egress (agent browser) | SSRF guard for public http/https only (`core/permissions.py:39-66`); egress proxy and net guard (`agent/egress_proxy.py`, `agent/net_guard.py`) | Code |
| MCP gate | Permission check, then a risk gate (reversible or destructive actions ask; destructive ones need a UI dialog), a timeout, then an audit entry | `nikki/core/mcp/tool_executor.py:65-109` |
| Updates | HTTPS-only download; SHA-256 checked **when the manifest provides one** | `nikki/core/updater.py:1-12, 83-100` |
| Data deletion | Forget this / today / about X / everything | `automation/command_intents.py:2170-2345` |

## 2. Findings

| ID | Finding | Evidence | Severity | Recommendation |
|---|---|---|---|---|
| S1 | **Agent shell commands inherit Nikki's secrets, and a read-tier command can print them without an approval prompt.** `keystore.load_into_environ` puts `NIKKI_LLM_API_KEY` and `NIKKI_FALLBACK_PASSPHRASE` into `os.environ`; `shell_exec` passes the whole environment to the child. `Get-ChildItem env:` and `dir env:` classify as **read** (auto-allowed). The output sanitiser redacts `KEY=value` but not PowerShell's `Name  Value` table, and never redacts the passphrase name | `keystore.py:168-178`; `agent/shell.py:549`; `agent/policy.py:335-339, 502-503`; [PROBE] tier = `read`; sanitiser left `NIKKI_LLM_API_KEY  FAKEVALUE…` and `NIKKI_FALLBACK_PASSPHRASE=FAKEPASS…` unredacted | **Medium-High**. `shell_exec` needs the `win_control` grant, which is on by default (`core/permissions.py:70`, `agent/tool_registry.py:228`). The coding domain offers it whenever a request mentions git, tests or a terminal (`agent/task_runner.py:573-577`). Exploiting it needs a prompt-injected or mistaken step, e.g. from a file the task reads | Build the child environment from an allowlist (PATH, SYSTEMROOT, TEMP, …) and never include `NIKKI_*` secrets. Classify any `env:` provider path and `set`/`printenv` as **system** (ask). Redact known secret **values**, not only `key=value` shapes |
| S2 | MCP stdio servers also inherit the full environment | `core/mcp/connection_manager.py:96`, `server_config.py:150` | Medium | Same allowlisted environment; pass only the variables each server needs |
| S3 | Facts inferred by the LLM or regex are stored as `confirmed`, so content Nikki read can become "what she knows about you" (memory poisoning) | `semantic_memory.py:339`; `reflection.py:158`; [PROBE] | Medium (passive memory is off by default) | Store inferred facts as `proposed`; show them in a memory inspector; keep them out of tool decisions until confirmed |
| S4 | The update checksum is optional; there is no signature | `core/updater.py:7, 83-100` | Medium for a distributed build | Require `sha256` in the manifest, or sign the installer (Authenticode) and verify before running |
| S5 | The WebSocket token is accepted from the query string | `api/app.py:307-317` | Low (loopback; uvicorn log level is warning) | Prefer the Authorization header or a subprotocol; never log URLs |
| S6 | Personal data at rest is plaintext: `nikki.db` (facts, conversations, tasks), `conversation.jsonl` and the journal | `core/db.py:125-140`; `data/` listing [DATA] | Low-Medium (protected by the Windows account) | Document it. Optional later: SQLCipher, or DPAPI-wrapped column encryption for facts |
| S7 | Six permission layers with different rules ([CURRENT_ARCHITECTURE.md §4](CURRENT_ARCHITECTURE.md#4-permission-and-confirmation-six-layers)) | — | Medium (inconsistency) | One policy entry point for every tool call, whichever front end chose it (roadmap R12) |
| S8 | No idempotency on user-level actions (double reminders and notes) | `reminders.py:201-211` | Low | Dedupe key (roadmap R2, R8) |
| S9 | Interrupted agent tasks keep stale `running` or `planning` statuses with no reconciliation | `agent/store.py:185-199`; `agent/control.py:434-460` | Low | Mark `interrupted` at startup (roadmap R9) |
| S10 | Two tests depend on the real Downloads folder | `tests/test_suggestion_flow.py` [TEST] | Low (test hygiene) | Inject the folder path |

S1 and S2 were found by reading the code and confirmed with pure function calls on fake values. No shell command was run and no secret was read.

## 3. Prompt-injection surfaces

| Surface | Path to the model | Guard |
|---|---|---|
| Web pages (agent browser, research) | Page text → agent prompt | Untrusted framing plus sanitiser (`task_runner.py:489-499`) |
| Files, Office documents | Read tools → prompt | Same |
| Windows UI text (UIA) | Inspect tools → prompt | Same |
| MCP tool output | `tool_executor` → sanitiser | Same |
| **Chat history → reflection → memory** | Assistant replies may quote web content; reflection reads recent turns and writes facts | **None** beyond passive memory being off by default (S3) |
| **Router history** | Last turns appended to the router prompt as "already handled, never act on it" | Prompt wording only (`request_router.py:211-214`) |
| Approvals | A human decision bound to the action hash | Strong |

## 4. Prototype readiness vs production readiness

| Dimension | Prototype (today) | Production bar | Status |
|---|---|---|---|
| Single-user local trust model | Windows account = owner; loopback API with a token | Same, documented, with a threat model | Prototype-ready |
| Secrets | DPAPI keystore | Secrets never reach child processes or model prompts | **Gap: S1, S2** |
| Consequential actions | Ask or approval with hash binding | Same, through **one** policy entry point | Partially ready (S7) |
| Memory integrity | All facts `confirmed` | Provenance-aware: proposed vs confirmed; superseded history | Gap: S3, R4 |
| Updates | HTTPS + optional checksum | Signed installer + mandatory checksum | Gap: S4 |
| Recovery | Reminders persist; tasks resumable by voice | Delivery outbox; interrupted tasks reconciled | Gap (see [REMINDER_FEASIBILITY.md](REMINDER_FEASIBILITY.md)) |
| Audit | HMAC chain with verify | Same, plus an exportable report in the Hub | Mostly ready |
| Testing | 1,013 of 1,015 audited tests pass; CI runs ruff + pytest on Windows (`.github/workflows/ci.yml`) | CI green, plus end-to-end outcome tests and a security regression suite (S1–S3) | Partial |
| Observability | `debug_log`, `nikki.log`, journal, trace | Per-turn record of branch, tool, permission decision and verified outcome | Partial |

**Conclusion:** Nikki is a **well-guarded prototype**. Its agent safety work (policy, approvals, injection framing) is ahead of most hobby assistants. Before treating it as production-grade:

1. close S1 and S2 (secret exposure to child processes);
2. close S3 (unreviewed facts);
3. move every tool call through one policy decision point.
