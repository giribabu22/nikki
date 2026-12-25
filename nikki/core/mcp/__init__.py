"""Nikki Model Context Protocol (MCP) Subsystem.
Provides extensible, local-first automation connecting local LLMs to system tools.
"""
from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

_EXPORTS = {
    "MCPClient": "nikki.core.mcp.client",
    "ConnectionManager": "nikki.core.mcp.connection_manager",
    "ToolRegistry": "nikki.core.mcp.tool_registry",
    "ToolExecutor": "nikki.core.mcp.tool_executor",
    "SchemaMapper": "nikki.core.mcp.schema_mapper",
    "MCPServerConfig": "nikki.core.mcp.server_config",
    "get_default_server_configs": "nikki.core.mcp.server_config",
    "RiskEngine": "nikki.core.mcp.security",
    "RiskMode": "nikki.core.mcp.security",
    "PermissionManager": "nikki.core.mcp.security",
    "ConfirmationManager": "nikki.core.mcp.security",
    "OutputSanitizer": "nikki.core.mcp.security",
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


if TYPE_CHECKING:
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
