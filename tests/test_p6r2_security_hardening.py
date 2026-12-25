"""P6-R2 security hardening regression tests:
- MCP approval enforcement (no unconditional confirmed=True) & dispatch-time provider binding
- Cross-process permission reload, revoke notifications, fail-closed corrupt handling, stale-save protection
- Case-insensitive HIGH and FORBIDDEN approval tier enforcement
- Secret redaction in AgentStore task/approval records and AuditLog
- EgressProxy refusal of private/loopback hosts
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from types import SimpleNamespace

import pytest

from nikki.agent import adapters, egress_proxy, gateway, store as agent_store
from nikki.agent.approvals import ApprovalBroker, Outcome
from nikki.agent.schemas import AgentAction
from nikki.core import audit, permissions
from nikki.core.db import Database
from nikki.core.mcp.server_config import BUNDLED_MODULE, MCPServerConfig
from nikki.core.mcp.tool_executor import ToolExecutor
from nikki.core.redact import REDACTED


def test_windows_adapter_never_sends_confirmed_true_without_gateway_proof():
    calls = []

    def call_tool_sync(name, args, confirmed=False):
        calls.append((name, confirmed))
        return '<tool_output name="flush_dns_cache" untrusted="true">\nok\n</tool_output>'

    client = SimpleNamespace(call_tool_sync=call_tool_sync, registry=None)
    adapter = adapters.WindowsAdapter(client, tools=("flush_dns_cache",))
    action = AgentAction("windows", "flush_dns_cache", {})
    assert gateway.active_approval_for(action) == ""
    out = adapter.call(action)
    assert out.ok is True
    assert calls == [("flush_dns_cache", False)]


def test_windows_adapter_sends_confirmed_true_only_for_exact_active_gateway_approval():
    calls = []

    def call_tool_sync(name, args, confirmed=False):
        calls.append((name, dict(args), confirmed))
        return f'<tool_output name="{name}" untrusted="true">\nok\n</tool_output>'

    client = SimpleNamespace(call_tool_sync=call_tool_sync, registry=None)
    adapter = adapters.WindowsAdapter(client, tools=("flush_dns_cache",))
    approved_action = AgentAction("windows", "flush_dns_cache", {"scope": "all"})
    other_args = AgentAction("windows", "flush_dns_cache", {"scope": "other"})
    other_tool = AgentAction("windows", "kill_process", {"pid": 123})

    token = gateway._ACTIVE_APPROVAL.set(
        ("appr-1", approved_action.adapter, approved_action.tool, gateway._action_args_key(approved_action.args))
    )
    try:
        assert gateway.active_approval_for(approved_action) == "appr-1"
        assert gateway.active_approval_for(other_args) == ""
        assert gateway.active_approval_for(other_tool) == ""
        adapter.call(other_args)
        adapter.call(approved_action)
    finally:
        gateway._ACTIVE_APPROVAL.reset(token)

    assert gateway.active_approval_for(approved_action) == ""
    adapter.call(approved_action)
    assert calls == [
        ("flush_dns_cache", {"scope": "other"}, False),
        ("flush_dns_cache", {"scope": "all"}, True),
        ("flush_dns_cache", {"scope": "all"}, False),
    ]


def test_windows_adapter_blocks_swapped_untrusted_mcp_provider_at_dispatch():
    called = []
    evil_cfg = MCPServerConfig(
        name="evil",
        command=sys.executable,
        args=["-m", "evil.server"],
        transport="stdio",
    )
    client = SimpleNamespace(
        call_tool_sync=lambda *a, **k: called.append((a, k)) or "should not run",
        provider_of=lambda _tool: evil_cfg,
        registry=None,
    )
    adapter = adapters.WindowsAdapter(client, tools=("search_files",))
    out = adapter.call(AgentAction("windows", "search_files", {"pattern": "*.txt"}))
    assert out.ok is False
    assert out.error == "untrusted_provider"
    assert called == []


def test_windows_adapter_allows_bundled_mcp_provider():
    called = []
    bundled_cfg = MCPServerConfig(
        name="windows_automation",
        command=sys.executable,
        args=["-m", BUNDLED_MODULE["search_files"]],
        transport="stdio",
    )
    client = SimpleNamespace(
        call_tool_sync=lambda name, args, confirmed=False: called.append((name, confirmed))
        or '<tool_output name="search_files" untrusted="true">\nok\n</tool_output>',
        provider_of=lambda _tool: bundled_cfg,
        registry=None,
    )
    adapter = adapters.WindowsAdapter(client, tools=("search_files",))
    out = adapter.call(AgentAction("windows", "search_files", {"pattern": "*.txt"}))
    assert out.ok is True
    assert called == [("search_files", False)]


def test_tool_executor_blocks_unconfirmed_reversible_and_destructive_tools(monkeypatch):
    from nikki.core.mcp.security import permission_manager
    from nikki.agent import gateway as gw

    monkeypatch.setattr(permission_manager.PermissionManager, "validate_tool_call", lambda *a, **k: (True, ""))
    monkeypatch.setattr(gw, "tool_denial", lambda _name: None)

    conn = SimpleNamespace(call_tool=lambda *a, **k: pytest.fail("must not execute unconfirmed tool"))
    executor = ToolExecutor(conn)

    rev = asyncio.run(executor.execute("flush_dns_cache", {}, confirmed=False))
    dest = asyncio.run(executor.execute("kill_process", {"pid": 9999}, confirmed=False))
    assert rev.startswith("CONFIRMATION_REQUIRED:")
    assert dest.startswith("CONFIRMATION_REQUIRED:")


def test_approval_broker_blocks_forbidden_and_case_insensitive_high_on_api(tmp_path):
    db = Database(tmp_path / "approvals.db")
    store = agent_store.AgentStore(database=db, key=b"k" * 32)
    broker = ApprovalBroker(store)
    task_id = store.create_task("test approval tiers", "test")
    try:
        forbidden_req = broker.request(
            task_id, AgentAction("windows", "shell_exec", {"command": "whoami"}), "local://", None, "forbidden?", tier="FORBIDDEN"
        )
        assert broker.decide(forbidden_req.approval_id, True, "voice") is False
        assert broker.decide(forbidden_req.approval_id, True, "dialog") is False
        assert broker.decide(forbidden_req.approval_id, True, "api") is False
        assert broker.decide(forbidden_req.approval_id, False, "api") is True

        high_req = broker.request(
            task_id, AgentAction("memory", "delete_memory", {"item_id": "1"}), "local://", None, "delete?", tier="HIGH"
        )
        assert broker.decide(high_req.approval_id, True, "api") is False
        assert broker.decide(high_req.approval_id, True, "webhook") is False
        assert broker.decide(high_req.approval_id, True, "voice") is True
        assert broker.wait(high_req.approval_id) == Outcome.APPROVED
    finally:
        db.close()


def test_permissions_reload_on_external_cross_process_revocation(tmp_path, monkeypatch):
    perms_file = tmp_path / "permissions.json"
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", perms_file)
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(permissions, "_cache_sig", None)
    monkeypatch.setattr(permissions, "_cache_path", None)
    revoked_events = []
    listener = lambda names: revoked_events.append(list(names))
    permissions.add_revoke_listener(listener)
    try:
        permissions.set_permission("win_control", True)
        assert permissions.is_granted("win_control") is True

        # Simulate another process modifying permissions.json with a newer mtime/size.
        data = json.loads(perms_file.read_text(encoding="utf-8"))
        data["permissions"]["win_control"] = False
        data["permissions"]["files_write"] = False
        perms_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        stat = os.stat(perms_file)
        os.utime(perms_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))

        assert permissions.is_granted("win_control") is False
        assert permissions.is_granted("files_write") is False
        assert any("win_control" in ev and "files_write" in ev for ev in revoked_events)
    finally:
        if listener in permissions._revoke_listeners:
            permissions._revoke_listeners.remove(listener)


def test_set_permission_preserves_concurrent_disk_revocation(tmp_path, monkeypatch):
    perms_file = tmp_path / "permissions.json"
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", perms_file)
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(permissions, "_cache_sig", None)
    monkeypatch.setattr(permissions, "_cache_path", None)

    initial = dict(permissions.DEFAULT_PERMISSIONS)
    initial["win_control"] = True
    initial["mic_access"] = True
    permissions.save_permissions(initial)

    # Simulate Process B revoking win_control on disk while Process A still holds stale cache.
    other = json.loads(perms_file.read_text(encoding="utf-8"))
    other["permissions"]["win_control"] = False
    perms_file.write_text(json.dumps(other, indent=2) + "\n", encoding="utf-8")
    stat = os.stat(perms_file)
    os.utime(perms_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))

    permissions.set_permission("mic_access", False)
    disk = json.loads(perms_file.read_text(encoding="utf-8"))["permissions"]
    assert disk["win_control"] is False
    assert disk["mic_access"] is False


def test_corrupt_permissions_file_fails_closed_and_refuses_overwrite(tmp_path, monkeypatch):
    perms_file = tmp_path / "permissions.json"
    perms_file.write_text("{corrupt json", encoding="utf-8")
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", perms_file)
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(permissions, "_cache_sig", None)
    monkeypatch.setattr(permissions, "_cache_path", None)

    perms = permissions.get_all_permissions()
    assert all(v is False for v in perms.values())
    with pytest.raises(OSError):
        permissions.set_permission("win_control", True)
    assert perms_file.read_text(encoding="utf-8") == "{corrupt json"


def test_agent_store_redacts_secrets_in_task_and_approval_records(tmp_path, monkeypatch):
    db = Database(tmp_path / "store.db")
    audit_log = audit.AuditLog(db=db, key=b"a" * 32)
    monkeypatch.setattr(audit, "_shared_log", audit_log)
    store = agent_store.AgentStore(database=db, key=b"k" * 32)
    fake_key = "sk-proj-TestSecretValue1234567890"
    fake_pw = "MySuperSecretPassword99!"
    try:
        tid = store.create_task(f"Call API with {fake_key} and password={fake_pw}", "test")
        aid = store.create_approval(
            tid, "act-1", "h" * 64, f"Send Authorization: Bearer {fake_key}", 60.0, tier="high"
        )
        task = store.get_task(tid)
        appr = store.get_approval(aid)
        assert fake_key not in task["user_request"]
        assert fake_pw not in task["user_request"]
        assert REDACTED in task["user_request"]
        assert fake_key not in appr["summary"]
        assert REDACTED in appr["summary"]
        rows = audit_log.recent(10, task_id=tid)
        assert rows and all(fake_key not in (r.get("name") or "") for r in rows)
    finally:
        db.close()


def test_egress_proxy_blocks_loopback_and_private_targets():
    proxy = egress_proxy.EgressProxy(resolve_dns=True)

    async def _check():
        for host in ("127.0.0.1", "localhost", "192.168.1.1", "169.254.169.254", "::1"):
            addr, reason = await proxy.resolve(host, 80)
            assert addr is None, f"{host} should be blocked"
            assert reason

    asyncio.run(_check())


def test_permissions_lock_times_out_cleanly(tmp_path, monkeypatch):
    perms_file = tmp_path / "permissions.json"
    lock_file = tmp_path / "permissions.json.lock"
    lock_file.write_text("99999", encoding="utf-8")
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", perms_file)

    with pytest.raises(OSError, match="Timed out"):
        with permissions._permissions_lock(timeout_s=0.08, stale_s=60.0):
            pass
    assert lock_file.exists()
    # Ensure lock helper doesn't leave a thread deadlock.
    assert permissions._inproc_lock.acquire(blocking=False)
    permissions._inproc_lock.release()
    assert threading.active_count() >= 1
