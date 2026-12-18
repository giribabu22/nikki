from __future__ import annotations

import json
from unittest.mock import MagicMock

from nikki.core.mcp.server_config import load_external_server_configs
from nikki.core.mcp.tool_registry import AGENT_INTERNAL, ToolRegistry


def _tool(name: str) -> MagicMock:
    t = MagicMock()
    t.name = name
    t.description = f"{name} tool"
    t.inputSchema = {"type": "object", "properties": {}}
    return t


def _names(schemas) -> set[str]:
    return {s["function"]["name"] for s in schemas}


def test_external_server_tools_are_offered_for_their_declared_category():
    reg = ToolRegistry()
    reg.register_tools([_tool("browser_navigate")], server="playwright", categories=["browser"])
    assert "browser_navigate" in _names(reg.get_dynamic_schemas("open this website for me"))
    assert "browser_navigate" not in _names(reg.get_dynamic_schemas("what is my wifi signal"))


def test_undeclared_external_tools_stay_unoffered():
    reg = ToolRegistry()
    reg.register_tools([_tool("query_db")], server="sqlite")
    assert "query_db" not in _names(reg.get_dynamic_schemas("query the database"))


def test_new_category_with_keywords_is_offered():
    reg = ToolRegistry()
    reg.register_tools([_tool("query_db")], server="sqlite", categories=["database"])
    reg.add_category_keywords("database", ["database", "sql"])
    assert "query_db" in _names(reg.get_dynamic_schemas("query the database"))
    assert "query_db" not in _names(reg.get_dynamic_schemas("what is my wifi signal"))


def test_agent_internal_tools_are_never_offered_but_reachable_by_server():
    reg = ToolRegistry()
    reg.register_tools([_tool("browser_click")], server="browser_automation", categories=["browser", AGENT_INTERNAL])
    assert reg.is_internal("browser_click")
    assert "browser_click" not in _names(reg.get_dynamic_schemas("click the link on this website"))
    assert "browser_click" not in _names(reg.get_all_schemas())
    assert _names(reg.get_server_schemas("browser_automation")) == {"browser_click"}
    assert _names(reg.get_server_schemas("browser_automation", names=["other"])) == set()


def test_remove_tools_clears_every_index():
    reg = ToolRegistry()
    reg.register_tools([_tool("x_tool")], server="s", categories=["browser"])
    reg.remove_tools(["x_tool"])
    assert reg.get_tool("x_tool") is None
    assert reg.server_of("x_tool") is None
    assert "x_tool" not in reg.tools_in_category("browser")


def test_config_reads_categories_and_keywords(tmp_path):
    path = tmp_path / "mcp_servers.json"
    path.write_text(json.dumps({"mcpServers": {
        "playwright": {"command": "npx", "args": ["@playwright/mcp@0.0.86"], "categories": ["browser", AGENT_INTERNAL]},
        "db": {"command": "uvx", "args": [], "categories": "database", "keywords": ["sql", "database"]},
    }}), encoding="utf-8")
    cfgs = load_external_server_configs(path)
    assert cfgs["playwright"].categories == ["browser", AGENT_INTERNAL]
    assert cfgs["db"].categories == ["database"]
    assert cfgs["db"].keywords == ["sql", "database"]


def test_planner_never_offers_or_runs_internal_tools():
    from nikki.ai.planner import AIPlanner, tool_definitions
    from nikki.core.mcp import MCPClient
    from nikki.core.state import NikkiState

    client = MCPClient.get_instance()
    client.registry.register_tools([_tool("browser_secret_click")], server="browser_automation",
                                   categories=["browser", AGENT_INTERNAL])
    try:
        offered = _names(tool_definitions("click the button on this website"))
        assert "browser_secret_click" not in offered
        res = AIPlanner(NikkiState()).execute_tool("browser_secret_click", {"ref": "e1"})
        assert res.ok is False
        assert res.data["for_model"] == {"error": "not_available"}
    finally:
        client.registry.remove_tools(["browser_secret_click"])
