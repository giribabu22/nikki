"""Tests for the Nikki Local Automation Framework (MCP Subsystem)."""
from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import MagicMock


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
    # Path traversal must be blocked
    ok, reason = PermissionManager.validate_tool_call("search_files", {"directory": "..\\..\\Windows"})
    assert not ok
    assert "traversal" in reason.lower()

    # Host validation
    ok, _ = PermissionManager.validate_tool_call("ping_host", {"host": "google.com"})
    assert ok
    ok, reason = PermissionManager.validate_tool_call("ping_host", {"host": "google.com; rm -rf /"})
    assert not ok

    # Process protection (PID 0, 4 or self)
    ok, _ = PermissionManager.validate_tool_call("kill_process", {"pid": 4})
    assert not ok
    ok, _ = PermissionManager.validate_tool_call("kill_process", {"pid": os.getpid()})
    assert not ok


def test_risk_engine():
    assert RiskEngine.evaluate("get_wifi_details", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("search_files", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("flush_dns_cache", {}) == RiskMode.REVERSIBLE
    assert RiskEngine.evaluate("kill_process", {"pid": 1234}) == RiskMode.DESTRUCTIVE
    # Dry run should be READ_ONLY
    assert RiskEngine.evaluate("organize_downloads", {"dry_run": True}) == RiskMode.READ_ONLY
    # Actual organize should be REVERSIBLE
    assert RiskEngine.evaluate("organize_downloads", {"dry_run": False}) == RiskMode.REVERSIBLE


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

    # Query about wifi should ONLY return network tools
    wifi_schemas = registry.get_dynamic_schemas("what is my wifi signal")
    names = [s["function"]["name"] for s in wifi_schemas]
    assert "get_wifi_details" in names
    assert "search_files" not in names
    assert "kill_process" not in names

    # Query about files should return files
    file_schemas = registry.get_dynamic_schemas("find my resume pdf in downloads")
    file_names = [s["function"]["name"] for s in file_schemas]
    assert "search_files" in file_names
    assert "get_wifi_details" not in file_names


def test_mcp_client_integration():
    async def _run():
        client = MCPClient()
        await client.initialize()

        # Verify tools registered
        assert client.is_mcp_tool("detailed_system_summary")
        assert client.is_mcp_tool("get_wifi_details")
        assert client.is_mcp_tool("search_files")

        # Call a read-only tool
        result = await client.call_tool_async("detailed_system_summary", {})
        assert "<tool_output" in result
        assert "CPU Load" in result or "System Health" in result

        # Call with unconfirmed destructive action should request confirmation
        kill_result = await client.call_tool_async("kill_process", {"pid": 999999})
        assert "CONFIRMATION_REQUIRED" in kill_result

        await client.close()

    asyncio.run(_run())


def test_planner_mcp_integration():
    from nikki.ai.planner import AIPlanner, tool_definitions
    from nikki.core.state import NikkiState

    state = NikkiState()
    planner = AIPlanner(state=state)

    # 1. Test dynamic tool definition injection
    defs = tool_definitions("what is my wifi signal")
    names = [d["function"]["name"] for d in defs]
    assert "get_wifi_details" in names

    # 2. Test planner executing read-only MCP tool
    res = planner.execute_tool("detailed_system_summary", {})
    assert res.ok
    assert res.intent == "MCP_DETAILED_SYSTEM_SUMMARY"
    assert "for_model" in res.data
    assert "<tool_output" in res.data["for_model"]

    # 3. Test planner intercepting destructive MCP action for confirmation
    kill_res = planner.execute_tool("kill_process", {"pid": 999999})
    assert not kill_res.ok
    assert kill_res.intent == "CONFIRM_REQUIRED"
    assert "Are you sure" in kill_res.speech


def test_mcp_fast_path_intents():
    from nikki.core.intents import REGISTRY
    from nikki.core.state import NikkiState

    state = NikkiState()

    # Fast-path intent matching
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

    # Answering "yes" should execute confirmed MCP tool
    outcome = _answer_confirm("yes", "yes", DummyThread(), state)
    assert outcome == "yes"

    # Answering "no" should cancel
    outcome_no = _answer_confirm("no", "no", DummyThread(), state)
    assert outcome_no == "no"


def test_process_disambiguation_and_multiserver():
    from nikki.core.mcp.client import MCPClient
    from nikki.core.mcp.server_config import MCPServerConfig
    from nikki.core.intents import REGISTRY

    client = MCPClient.get_instance()

    # 1. Test process search tool
    res = client.call_tool_sync("list_matching_processes", {"process_name": "python"})
    assert "PID" in res or "No active processes found" in res

    # 2. Test intent matching for kill by name and backup
    match_kill_name = REGISTRY.match("kill python")
    assert match_kill_name is not None
    assert match_kill_name[0].name == "MCP_KILL_BY_NAME"

    match_backup = REGISTRY.match("backup my documents")
    assert match_backup is not None
    assert match_backup[0].name == "MCP_BACKUP_FOLDER"

    match_organize = REGISTRY.match("organize my downloads")
    assert match_organize is not None
    assert match_organize[0].name == "MCP_ORGANIZE_DOWNLOADS"

    # 3. Test multi-server registration capability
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




