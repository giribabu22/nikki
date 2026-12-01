"""Nikki Model Context Protocol (MCP) Subsystem.
Provides extensible, local-first automation connecting local LLMs to system tools.
"""
from nikki.core.mcp.client import MCPClient
from nikki.core.mcp.connection_manager import ConnectionManager
from nikki.core.mcp.schema_mapper import SchemaMapper
from nikki.core.mcp.security import (
    ConfirmationManager,
    OutputSanitizer,
    PermissionManager,
    RiskEngine,
    RiskMode,
)
from nikki.core.mcp.server_config import MCPServerConfig, get_default_server_configs
from nikki.core.mcp.tool_executor import ToolExecutor
from nikki.core.mcp.tool_registry import ToolRegistry

__all__ = [
    "MCPClient",
    "ConnectionManager",
    "ToolRegistry",
    "ToolExecutor",
    "SchemaMapper",
    "MCPServerConfig",
    "get_default_server_configs",
    "RiskEngine",
    "RiskMode",
    "PermissionManager",
    "ConfirmationManager",
    "OutputSanitizer",
]
