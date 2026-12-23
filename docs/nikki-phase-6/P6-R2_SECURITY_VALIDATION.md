# P6-R2 Security Validation

Date: 2026-12-23. Status: **Core P6-R2 hardening implemented and focused security suites green; production approval withheld (P6-R3–R6 and Docker egress validation remain open).**

No commits, pushes, model downloads, package installs, GPU changes, or modifications to real `.env` / secrets / memories were performed.

### Integrity checks

Protected file hashes recorded at the end of P6-R2:

- `.env`: `49AD7BC82657AB339012A4C708E87759CDCA4C93A850E27F7DAEA8FE...` (LastWriteTime `2026-12-23 17:35:11`, prior to this P6-R2 pass starting `18:42`; differs from earlier P5-R12/R13 hash `822BA3F2...` — not modified during this pass)
- `data/secrets.json`: `9758A99AE442FD5BCED4E7F859F0B95F9659DB1D34B37BC52CC13873...` (unchanged, LastWriteTime `2026-12-22 11:29:15`)
- `data/permissions.json`: `BBE9F1BB9D7E7140DDDA284B89B916F70CDF60AF360720965E4291D6...` (unchanged, LastWriteTime `2026-12-18 22:00:45`)

---

## 1. Corrections implemented

### Earlier P6-R2 milestone (verified in working tree)
1. **Local-only HIGH approval policy** (`nikki/agent/approvals.py`, `nikki/api/app.py`): `ApprovalBroker.decide()` requires `via in ("voice", "dialog")` to approve `high`-tier requests; API/WebSocket clients can still deny them (`403` HTTP / `local_required` WS).
2. **Strict permission persistence** (`nikki/core/save.py`, `nikki/core/permissions.py`): opt-in `strict=True` on `save_json_atomic()` raises on write failures; failed saves preserve the disk file and do not activate new grants in memory (requested revocations stay effective in-process).
3. **API memory deletion HIGH approval** (`nikki/api/app.py`): `DELETE /v1/memory/{item_id}` now creates a `high`-tier broker approval, waits for local confirmation, re-checks `personal_info` after approval, and consumes the action-bound approval once before deleting.

### Completed in this hardening pass
4. **MCP approval enforcement & dispatch-time provider binding** ([gateway.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/agent/gateway.py), [adapters.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/agent/adapters.py)):
   - Added a `contextvars.ContextVar` (`_ACTIVE_APPROVAL`) and `gateway.active_approval_for(action)` set strictly around `results.execute()` for the exact consumed `(approval_id, adapter, tool, canonical_args)` and reset in `finally:`.
   - Removed unconditional `confirmed=True` from `WindowsAdapter.call()` (`adapters.py`); it now passes `confirmed=bool(gateway.active_approval_for(action))`.
   - Added dispatch-time `bundled_provider(action.tool, client.provider_of(action.tool))` re-verification right before calling `call_tool_sync()`, refusing swapped/untrusted providers with `error="untrusted_provider"`.
   - Updated legacy unit assertions that pinned the old unconditional `confirmed=True` bug in [test_agent_adapters.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_agent_adapters.py) and [test_gateway.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_gateway.py).
5. **Cross-process permission reload, fail-closed corrupt handling & stale-save guard** ([permissions.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/core/permissions.py)):
   - Tracks file signature `(st_mtime_ns, st_size)` and path alongside `_cache`; `get_all_permissions()` automatically reloads whenever another process updates `permissions.json` and fires revoke listeners for any `True → False` transition.
   - Fails closed (all `False`, uncached) when `permissions.json` exists but is corrupt/unreadable, and refuses to overwrite a corrupt file in `set_permission()`.
   - Added bounded inter-process lockfile `_permissions_lock()` (atomic `O_CREAT | O_EXCL`, 5 s timeout, 30 s stale recovery) guarding `set_permission()` and `save_permissions()`. `set_permission()` reloads fresh from disk inside the lock so a stale process cannot resurrect a permission revoked by another process.
   - On `OSError` in `_save_permissions_locked()`, preserves both prior and newly requested in-memory revocations and never activates unpersisted grants.
   - Kept test-fixture compatibility in [conftest.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/conftest.py), [test_p4r6_approval_lifecycle.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_p4r6_approval_lifecycle.py), and [test_network_lookup_permission.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_network_lookup_permission.py).
6. **Case-insensitive `HIGH` and `FORBIDDEN` tier enforcement** ([approvals.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/agent/approvals.py), [app.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/api/app.py)):
   - Normalizes `tier = str(row.get("tier") or "").strip().lower()` in both `ApprovalBroker.decide()` and `_decide_approval()`.
   - Blocks approving `tier="forbidden"` on all channels (including `voice` and `dialog`) while still allowing denial.
7. **Secret redaction in persisted task/approval records** ([store.py](file:///c:/Users/durga/Desktop/my-world/nikki/nikki/agent/store.py)):
   - Applies `redact_text()` to `user_request` in `AgentStore.create_task()` (and its `audit.record()` entry) and to `summary` in `AgentStore.create_approval()`.

---

## 2. Regression Test & Lint Evidence

| Suite / Check | Result | Notes |
|---|---|---|
| New [test_p6r2_security_hardening.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_p6r2_security_hardening.py) + 15 security/policy/API/privacy/injection files (`test_agent_adapters`, `test_agent_approvals`, `test_p4r6_approval_lifecycle`, `test_permissions`, `test_api_v1`, `test_api_skydive_ws`, `test_gateway`, `test_permission_contract`, `test_agent_store`, `test_network_lookup_permission`, `test_windows_privacy`, `test_agent_injection`, `test_terminal_execute_policy`, `test_comms_server`, `test_office_server`) | **386 passed, 1 skipped** (initial run had 1 fixture drift in `test_network_lookup_permission.py`, fixed and rerun **124/124 passed**) | Skipped: `test_office_server::test_office_allowed_folders_and_symlink_blocking` (Windows symlink privilege not enabled). |
| Additional `_cache`-fixture regression files (`test_hub_shell`, `test_onboarding`, `test_web_goal`) | **61 passed, 0 failed** | Confirms no fixture breakage from signature-based cache invalidation. |
| **Total verified security batch** | **447 passed, 1 skipped, 0 failed** | 12 new hardening tests in `test_p6r2_security_hardening.py` cover MCP approval binding, swapped provider blocking, unconfirmed `ToolExecutor` blocking, `HIGH`/`FORBIDDEN` tiers, cross-process reload, stale-save preservation, corrupt fail-closed, lock timeout, `AgentStore`/audit redaction, and `EgressProxy` private/loopback refusal. |
| `ruff check` on all edited/new Python files | **All checks passed!** | Zero lint errors. |
| `git diff --check` | **exit 0** | LF→CRLF warnings only. |

---

## 3. Remaining Security Risks & Scope

| ID | Severity | Status / Notes |
|---|---|---|
| P6-06 | High | **Sandbox Docker egress validation unexecuted** — `EgressProxy.resolve()` unit checks pass for loopback/private/link-local hosts, but live container network isolation (`infrastructure/` / noVNC) has not been executed in this environment. |
| P6-R2-A | Medium | **Legacy voice-confirmed MCP calls** (`nikki/automation/commands.py:1336`, `nikki/automation/command_intents.py:854`) still pass `confirmed=True` after prompt-matching text validation rather than going through `ApprovalBroker`. `ToolExecutor` still enforces `request_ui_approval()` on `DESTRUCTIVE` tools. |
| P6-R2-B | Medium | **UI surfacing of failed permission saves** — `save_permissions()` raises `OSError`, and revocations cannot be durable on disk if disk writes fail (old grants may reappear after restart). End-to-end Hub UI error presentation should be verified in P6-R3/R6. |
| P6-R2-C | Medium | **Legacy/missing approval tier rows** — approvals created without a `tier` (historical rows) retain existing behavior; migration/default-tier policy remains a review item. |
| P6-R2-D | Low | **Cross-process lockfile relies on `st_mtime` age (30 s)** for stale recovery; acceptable on local NTFS volumes, not intended for distributed network filesystems. |

Next pending Phase 6 milestones (not started — awaiting explicit approval):
- **P6-R3:** Reliability and recovery (`core/save.py` callers, corrupt config/SQLite recovery, crash/interruption tests)
- **P6-R4:** Performance validation (including residual P5-R13 15.6 s post-ready QML spike and constrained RAM tiers)
- **P6-R5:** Installation and deployment (clean Windows install, upgrade, rollback, offline/missing-dep behavior)
- **P6-R6:** End-to-end validation & full repository test sweep
- **P6-FINAL:** Final production readiness report

**Stopping after P6-R2. Production approval remains withheld.**
