"""Tests for the Nikki Local Automation Framework (MCP Subsystem)."""
from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import MagicMock

import pytest


from nikki.core.mcp.client import MCPClient
from nikki.core.mcp.schema_mapper import SchemaMapper
from nikki.core.mcp.security.permission_manager import PermissionManager
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode
from nikki.core.mcp.security.sanitizer import OutputSanitizer
from nikki.core.mcp.tool_registry import ToolRegistry


def test_schema_mapper():
    mock_tool = MagicMock()
    mock_tool.name = "test_tool"
    mock_tool.description = "A test tool"
    mock_tool.inputSchema = {"type": "object", "properties": {"arg": {"type": "string"}}}

    schema = SchemaMapper.mcp_to_openai(mock_tool)
    assert schema["type"] == "function"
    assert schema["function"]["name"] == "test_tool"
    assert schema["function"]["description"] == "A test tool"
    assert "arg" in schema["function"]["parameters"]["properties"]


def test_permission_manager():
    ok, reason = PermissionManager.validate_tool_call("search_files", {"directory": "..\\..\\Windows"})
    assert not ok
    assert "traversal" in reason.lower()

    ok, _ = PermissionManager.validate_tool_call("ping_host", {"host": "google.com"})
    assert ok
    ok, reason = PermissionManager.validate_tool_call("ping_host", {"host": "google.com; rm -rf /"})
    assert not ok

    ok, _ = PermissionManager.validate_tool_call("kill_process", {"pid": 4})
    assert not ok
    ok, _ = PermissionManager.validate_tool_call("kill_process", {"pid": os.getpid()})
    assert not ok


def test_risk_engine():
    assert RiskEngine.evaluate("run_project_tests", {}) == RiskMode.REVERSIBLE
    assert RiskEngine.evaluate("get_wifi_details", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("search_files", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("flush_dns_cache", {}) == RiskMode.REVERSIBLE
    assert RiskEngine.evaluate("kill_process", {"pid": 1234}) == RiskMode.DESTRUCTIVE
    assert RiskEngine.evaluate("organize_downloads", {"dry_run": True}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("organize_downloads", {"dry_run": False}) == RiskMode.REVERSIBLE


def test_project_code_requires_permission_and_approval(monkeypatch):
    from unittest.mock import AsyncMock
    from nikki.agent.policy import classify
    from nikki.agent.schemas import ActionClass, AgentAction
    from nikki.core import permissions
    from nikki.core.mcp.tool_executor import ToolExecutor

    name = "run_project_tests"
    args = {"test_target": "tests/test_demo.py"}
    decision = classify(AgentAction("windows", name, args))
    assert decision.action_class == ActionClass.SYSTEM and decision.needs_approval
    assert "tests/test_demo.py" in decision.reason
    connection = AsyncMock()
    connection.call_tool.return_value = "passed"
    executor = ToolExecutor(connection)
    monkeypatch.setattr(permissions, "is_granted", lambda key: key != "win_control")
    assert "blocked" in asyncio.run(executor.execute(name, args, confirmed=True))
    monkeypatch.setattr(permissions, "is_granted", lambda key: True)
    prompt = asyncio.run(executor.execute(name, args))
    assert prompt.startswith("CONFIRMATION_REQUIRED:") and "tests/test_demo.py" in prompt
    connection.call_tool.assert_not_awaited()
    assert "passed" in asyncio.run(executor.execute(name, args, confirmed=True))
    connection.call_tool.assert_awaited_once_with(name, args)


@pytest.mark.parametrize("source", ["voice", "text"])
def test_project_test_intent_requires_explicit_approval(monkeypatch, source):
    from types import SimpleNamespace
    from nikki.ai.threads import ThreadStore
    from nikki.automation import commands

    client = MagicMock()
    client.call_tool_sync.return_value = "<tool_output>passed</tool_output>"
    monkeypatch.setattr(MCPClient, "get_instance", lambda: client)
    state = SimpleNamespace(muted=False, bus=None, threads=ThreadStore())
    commands.handle("run project tests", None, state, source=source)
    assert "execute project code" in state.threads.active().question
    commands.handle("no", None, state, source=source)
    client.call_tool_sync.assert_not_called()
    commands.handle("run project tests", None, state, source=source)
    commands.handle("yes", None, state, source=source)
    client.call_tool_sync.assert_called_once_with("run_project_tests", {}, confirmed=True)


def test_changed_project_target_invalidates_planner_approval(monkeypatch):
    from types import SimpleNamespace
    from nikki.automation.commands import _answer_confirm
    from nikki.core.mcp.security.confirmation_manager import project_tests_prompt

    client = MagicMock()
    monkeypatch.setattr(MCPClient, "get_instance", lambda: client)
    thread = SimpleNamespace(
        question=project_tests_prompt({"test_target": "tests/test_one.py"}),
        context={"pending_mcp_tool": "run_project_tests", "args": {"test_target": "tests/test_two.py"}},
    )
    assert _answer_confirm("yes", "yes", thread, SimpleNamespace()) == "no"
    client.call_tool_sync.assert_not_called()


@pytest.mark.parametrize("phrase, tool, args", [
    ("flush dns", "flush_dns_cache", {}),
    ("set brightness to 80", "set_display_brightness", {"level": 80}),
])
@pytest.mark.parametrize("source", ["voice", "text"])
def test_system_setting_intents_wait_for_a_yes(monkeypatch, phrase, tool, args, source):
    from types import SimpleNamespace
    from nikki.ai.threads import ThreadStore
    from nikki.automation import commands

    client = MagicMock()
    client.call_tool_sync.return_value = "<tool_output>done</tool_output>"
    monkeypatch.setattr(MCPClient, "get_instance", lambda: client)
    state = SimpleNamespace(muted=False, bus=None, threads=ThreadStore())
    commands.handle(phrase, None, state, source=source)
    while state.threads.active() is not None and state.threads.active().context.get("pending_mcp_tool") is None:
        commands.handle("yes", None, state, source=source)
    assert state.threads.active().context["pending_mcp_tool"] == tool
    client.call_tool_sync.assert_not_called()
    commands.handle("no", None, state, source=source)
    client.call_tool_sync.assert_not_called()
    commands.handle(phrase, None, state, source=source)
    while state.threads.active() is not None:
        commands.handle("yes", None, state, source=source)
    client.call_tool_sync.assert_called_once_with(tool, args, confirmed=True)


@pytest.mark.parametrize("phrase", ["flush dns", "set brightness to 80"])
def test_system_setting_intents_refuse_without_a_way_to_ask(monkeypatch, phrase):
    from types import SimpleNamespace
    from nikki.core.intents import REGISTRY

    client = MagicMock()
    monkeypatch.setattr(MCPClient, "get_instance", lambda: client)
    state = SimpleNamespace(muted=False, bus=None, threads=None)
    result = REGISTRY.dispatch(state, phrase, source="voice", confirmed=True)
    assert result is not None and result.ok is False
    client.call_tool_sync.assert_not_called()


def test_brightness_is_a_system_change_for_every_caller():
    from nikki.agent import tool_registry
    from nikki.agent.policy import classify
    from nikki.agent.schemas import ActionClass, AgentAction

    assert RiskEngine.evaluate("set_display_brightness", {"level": 40}) == RiskMode.REVERSIBLE
    decision = classify(AgentAction("windows", "set_display_brightness", {"level": 40}))
    assert decision.action_class == ActionClass.SYSTEM and decision.needs_approval
    spec = tool_registry.spec_for("set_display_brightness")
    assert tool_registry.tier(spec, {"level": 40}) == "high"


def test_sanitizer():
    raw = "Connected to Wi-Fi SSID: TestNet BSSID: 00:14:22:01:23:45 signal 99%"
    sanitized = OutputSanitizer.sanitize("get_wifi_details", raw)
    assert "[REDACTED_MAC]" in sanitized
    assert "00:14:22:01:23:45" not in sanitized
    assert '<tool_output name="get_wifi_details" untrusted="true">' in sanitized


def test_dynamic_tool_subsetting():
    registry = ToolRegistry()
    
    mock_wifi = MagicMock()
    mock_wifi.name = "get_wifi_details"
    mock_wifi.description = "Wifi info"
    mock_wifi.inputSchema = {}

    mock_search = MagicMock()
    mock_search.name = "search_files"
    mock_search.description = "Search files"
    mock_search.inputSchema = {}

    mock_kill = MagicMock()
    mock_kill.name = "kill_process"
    mock_kill.description = "Kill process"
    mock_kill.inputSchema = {}

    registry.register_tools([mock_wifi, mock_search, mock_kill])

    wifi_schemas = registry.get_dynamic_schemas("what is my wifi signal")
    names = [s["function"]["name"] for s in wifi_schemas]
    assert "get_wifi_details" in names
    assert "search_files" not in names
    assert "kill_process" not in names

    file_schemas = registry.get_dynamic_schemas("find my resume pdf in downloads")
    file_names = [s["function"]["name"] for s in file_schemas]
    assert "search_files" in file_names
    assert "get_wifi_details" not in file_names


@pytest.mark.skipif(sys.platform != "win32", reason="starts the built-in tool servers, which call Windows system tools")
def test_mcp_client_integration():
    async def _run():
        client = MCPClient()
        await client.initialize()

        assert client.is_mcp_tool("detailed_system_summary")
        assert client.is_mcp_tool("get_wifi_details")
        assert client.is_mcp_tool("search_files")

        result = await client.call_tool_async("detailed_system_summary", {})
        assert "<tool_output" in result
        assert "CPU Load" in result or "System Health" in result

        kill_result = await client.call_tool_async("kill_process", {"pid": 999999})
        assert "CONFIRMATION_REQUIRED" in kill_result

        await client.close()

    asyncio.run(_run())


def test_planner_mcp_integration():
    from nikki.ai.planner import AIPlanner, tool_definitions
    from nikki.core.state import NikkiState

    state = NikkiState()
    planner = AIPlanner(state=state)

    defs = tool_definitions("what is my wifi signal")
    names = [d["function"]["name"] for d in defs]
    assert "get_wifi_details" in names

    res = planner.execute_tool("detailed_system_summary", {})
    assert res.ok
    assert res.intent == "MCP_DETAILED_SYSTEM_SUMMARY"
    assert "for_model" in res.data
    assert "<tool_output" in res.data["for_model"]

    kill_res = planner.execute_tool("kill_process", {"pid": 999999})
    assert not kill_res.ok
    assert kill_res.intent == "CONFIRM_REQUIRED"
    assert "Are you sure" in kill_res.speech


def test_mcp_fast_path_intents():
    from nikki.core.intents import REGISTRY
    from nikki.core.state import NikkiState

    state = NikkiState()

    match_wifi = REGISTRY.match("wifi status")
    assert match_wifi is not None
    assert match_wifi[0].name == "MCP_WIFI_STATUS"

    match_ping = REGISTRY.match("ping google.com")
    assert match_ping is not None
    assert match_ping[0].name == "MCP_PING"

    match_health = REGISTRY.match("system health")
    assert match_health is not None
    assert match_health[0].name == "MCP_SYSTEM_HEALTH"

    match_bright = REGISTRY.match("set brightness to 80")
    assert match_bright is not None
    assert match_bright[0].name == "MCP_BRIGHTNESS"


def test_mcp_confirmation_flow():
    from nikki.automation.commands import _answer_confirm
    from nikki.core.state import NikkiState

    state = NikkiState()

    class DummyThread:
        context = {
            "pending_mcp_tool": "detailed_system_summary",
            "args": {},
        }

    outcome = _answer_confirm("yes", "yes", DummyThread(), state)
    assert outcome == "yes"

    outcome_no = _answer_confirm("no", "no", DummyThread(), state)
    assert outcome_no == "no"


def test_process_disambiguation_and_multiserver():
    from nikki.core.mcp.client import MCPClient
    from nikki.core.mcp.server_config import MCPServerConfig
    from nikki.core.intents import REGISTRY

    client = MCPClient.get_instance()

    res = client.call_tool_sync("list_matching_processes", {"process_name": "python"})
    assert "PID" in res or "No active processes found" in res

    match_kill_name = REGISTRY.match("kill python")
    assert match_kill_name is not None
    assert match_kill_name[0].name == "MCP_KILL_BY_NAME"

    match_backup = REGISTRY.match("backup my documents")
    assert match_backup is not None
    assert match_backup[0].name == "MCP_BACKUP_FOLDER"

    match_organize = REGISTRY.match("organize my downloads")
    assert match_organize is not None
    assert match_organize[0].name == "MCP_ORGANIZE_DOWNLOADS"

    custom_cfg = MCPServerConfig(
        name="custom_server",
        command="python",
        args=["-c", "pass"],
        enabled=False,
    )
    client.register_server(custom_cfg)
    assert "custom_server" in client.configs


def test_load_external_server_configs(tmp_path):
    from nikki.core.mcp.server_config import load_external_server_configs
    import json

    test_file = tmp_path / "mcp_servers.json"
    test_file.write_text(json.dumps({
        "mcpServers": {
            "sqlite_server": {
                "command": "python",
                "args": ["-m", "sqlite_server"],
                "enabled": True,
                "startup_timeout_s": 5.0
            }
        }
    }), encoding="utf-8")

    configs = load_external_server_configs(test_file)
    assert "sqlite_server" in configs
    assert configs["sqlite_server"].command in ("python", sys.executable)
    assert configs["sqlite_server"].args == ["-m", "sqlite_server"]
    assert configs["sqlite_server"].startup_timeout_s == 5.0




