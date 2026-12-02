"""High-level unified Multi-Server MCP Orchestrator for Nikki."""
from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from typing import Any, Dict, List, Optional

from nikki.core import debug_log
from nikki.core.mcp.connection_manager import ConnectionManager
from nikki.core.mcp.security.confirmation_manager import ConfirmationManager
from nikki.core.mcp.server_config import MCPServerConfig, get_default_server_configs
from nikki.core.mcp.tool_executor import ToolExecutor
from nikki.core.mcp.tool_registry import ToolRegistry


class MCPClient:
    """Unified client orchestrating discovery and execution across multiple MCP servers."""

    _instance: Optional["MCPClient"] = None
    _lock = threading.Lock()

    def __init__(self, server_configs: Optional[Dict[str, MCPServerConfig]] = None) -> None:
        self.configs = server_configs or get_default_server_configs()
        self.connections: Dict[str, ConnectionManager] = {
            name: ConnectionManager(cfg) for name, cfg in self.configs.items() if cfg.enabled
        }
        self.tool_to_server: Dict[str, str] = {}
        self.registry = ToolRegistry()
        self.confirmation = ConfirmationManager()
        self._executors: Dict[str, ToolExecutor] = {
            name: ToolExecutor(conn, self.confirmation) for name, conn in self.connections.items()
        }
        self._initialized = False

    @classmethod
    def get_instance(cls) -> "MCPClient":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def register_server(self, config: MCPServerConfig) -> None:
        """Dynamically add and configure a new MCP server."""
        self.configs[config.name] = config
        conn = ConnectionManager(config)
        self.connections[config.name] = conn
        self._executors[config.name] = ToolExecutor(conn, self.confirmation)

    async def initialize(self) -> None:
        """Connect to all enabled servers, discover tools, and index them in the registry."""
        if self._initialized:
            return

        for s_name, conn in self.connections.items():
            try:
                tools = await conn.list_tools()
                cfg = conn.config
                self.registry.register_tools(tools, server=s_name, categories=cfg.categories)
                for cat in cfg.categories:
                    self.registry.add_category_keywords(cat, cfg.keywords)
                for t in tools:
                    name = getattr(t, "name", "")
                    if name:
                        self.tool_to_server[name] = s_name
                debug_log.log("mcp", status="server_initialized", server=s_name, tool_count=len(tools))
            except Exception as e:
                debug_log.log("mcp", action="server_init_failed", server=s_name, error=str(e))

        self._initialized = True

    def get_tool_schemas(self, user_query: str = "") -> List[Dict[str, Any]]:
        """Returns dynamic category-filtered schemas matching user prompt to save context tokens."""
        return self.registry.get_dynamic_schemas(user_query)

    def is_mcp_tool(self, name: str) -> bool:
        """Check if a tool name belongs to the MCP registry."""
        return self.registry.get_tool(name) is not None

    def is_ready(self) -> bool:
        """Check if MCP client has tools registered and ready."""
        return self._initialized or len(self.registry.get_all_schemas()) > 0

    def server_status(self) -> Dict[str, str]:
        """Each configured server: connected, idle, down, or disabled."""
        return {
            name: (self.connections[name].status if cfg.enabled and name in self.connections else "disabled")
            for name, cfg in self.configs.items()
        }

    def list_active_tools(self) -> List[str]:
        """List the names of all active registered MCP tools."""
        return [s["function"]["name"] for s in self.registry.get_all_schemas() if "function" in s]

    async def call_tool_async(
        self,
        name: str,
        arguments: Dict[str, Any],
        confirmed: bool = False,
    ) -> str:
        """Route tool execution asynchronously to its corresponding server."""
        if not self._initialized:
            await self.initialize()

        server_name = self.tool_to_server.get(name)
        if not server_name:
            server_name = next(iter(self.connections.keys()), "windows_automation")

        executor = self._executors.get(server_name)
        if not executor:
            return f"Error: No MCP server available to execute '{name}'."

        return await executor.execute(name, arguments, confirmed=confirmed)

    def call_tool_sync(
        self,
        name: str,
        arguments: Dict[str, Any],
        confirmed: bool = False,
    ) -> str:
        """Synchronous execution wrapper for callers on non-async threads."""
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        if loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(
                    lambda: asyncio.run(self.call_tool_async(name, arguments, confirmed=confirmed))
                )
                return future.result()
        else:
            return loop.run_until_complete(
                self.call_tool_async(name, arguments, confirmed=confirmed)
            )

    async def close(self) -> None:
        """Shutdown all active server subprocesses."""
        for conn in self.connections.values():
            await conn.disconnect()
        self._initialized = False
