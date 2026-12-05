"""High-level unified Multi-Server MCP Orchestrator for Nikki."""
from __future__ import annotations

import asyncio
import atexit
import threading
from typing import Any, Dict, List, Optional

from nikki.core import debug_log
from nikki.core.mcp.connection_manager import ConnectionManager
from nikki.core.mcp.security.confirmation_manager import ConfirmationManager
from nikki.core.mcp.server_config import MCPServerConfig, get_default_server_configs
from nikki.core.mcp.tool_executor import ToolExecutor
from nikki.core.mcp.tool_registry import ToolRegistry

_SYNC_CALL_TIMEOUT_MARGIN_S = 35.0
def idle_seconds() -> float:
    from nikki.core import settings

    value = settings.get_int("NIKKI_MCP_IDLE_S")
    return float(value) if value is not None else 300.0


_DEV_TOOL_NAMES = frozenset({"get_git_status", "get_git_diff_summary", "run_project_tests", "diagnose_terminal_error", "open_editor_file"})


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
        if "dev_tools" not in self.connections:
            self.registry.remove_tools(_DEV_TOOL_NAMES)
        self.confirmation = ConfirmationManager()
        self._executors: Dict[str, ToolExecutor] = {
            name: ToolExecutor(conn, self.confirmation) for name, conn in self.connections.items()
        }
        self._initialized = False
        self._loop_lock = threading.Lock()
        self._bg_loop: Optional[asyncio.AbstractEventLoop] = None
        self._bg_thread: Optional[threading.Thread] = None
        self._reaper: Optional[asyncio.Task] = None

    @classmethod
    def get_instance(cls) -> "MCPClient":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
                atexit.register(cls._shutdown_singleton)
            return cls._instance

    @classmethod
    def _shutdown_singleton(cls) -> None:
        inst = cls._instance
        if inst is not None:
            inst.close_sync()

    def _ensure_bg_loop(self) -> asyncio.AbstractEventLoop:
        """Return a dedicated persistent event loop thread so stdio pipes and
        asyncio.Lock objects are always accessed from the same owning loop."""
        with self._loop_lock:
            if (
                self._bg_loop is not None
                and self._bg_thread is not None
                and self._bg_thread.is_alive()
                and not self._bg_loop.is_closed()
            ):
                return self._bg_loop
            ready = threading.Event()
            created: list[asyncio.AbstractEventLoop] = []

            def _runner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                created.append(loop)
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    try:
                        loop.close()
                    except Exception:
                        pass

            thread = threading.Thread(target=_runner, name="nikki-mcp-loop", daemon=True)
            thread.start()
            ready.wait(timeout=5.0)
            self._bg_loop = created[0]
            self._bg_thread = thread
            return self._bg_loop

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
        self._ensure_reaper()

        server_name = self.tool_to_server.get(name)
        if not server_name:
            return f"Error: MCP tool '{name}' is unavailable or its server is disabled."

        executor = self._executors.get(server_name)
        if not executor:
            return f"Error: No MCP server available to execute '{name}'."

        return await executor.execute(name, arguments, confirmed=confirmed)

    def call_tool_sync(
        self,
        name: str,
        arguments: Dict[str, Any],
        confirmed: bool = False,
        timeout_s: float = 45.0,
    ) -> str:
        """Synchronous execution wrapper routed through the dedicated persistent MCP loop."""
        loop = self._ensure_bg_loop()
        if name in ("create_folder_backup", "run_project_tests"):
            timeout_s = max(timeout_s, 135.0)
        elif confirmed:
            timeout_s = max(timeout_s, 75.0)
        fut = asyncio.run_coroutine_threadsafe(
            self.call_tool_async(name, arguments, confirmed=confirmed),
            loop,
        )
        try:
            return fut.result(timeout=timeout_s)
        except TimeoutError:
            fut.cancel()
            debug_log.log("mcp", action="sync_timeout", tool=name, timeout=timeout_s)
            return f"Operation '{name}' timed out after {timeout_s:.0f} seconds."
        except Exception as exc:
            debug_log.log("mcp", action="sync_error", tool=name, error=str(exc))
            return f"Error executing '{name}': {exc}"

    def close_sync(self) -> None:
        """Synchronously shut down active servers and stop the background MCP loop."""
        loop = self._bg_loop
        thread = self._bg_thread
        if loop is not None and thread is not None and thread.is_alive() and not loop.is_closed():
            try:
                fut = asyncio.run_coroutine_threadsafe(self.close(), loop)
                fut.result(timeout=5.0)
            except Exception:
                pass
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
            thread.join(timeout=2.0)
        self._bg_loop = None
        self._bg_thread = None

    def _ensure_reaper(self) -> None:
        idle_s = idle_seconds()
        if idle_s <= 0 or (self._reaper is not None and not self._reaper.done()):
            return
        self._reaper = asyncio.get_running_loop().create_task(self._reap_idle(idle_s))

    async def _reap_idle(self, idle_s: float) -> None:
        while True:
            await asyncio.sleep(max(1.0, min(30.0, idle_s / 2)))
            for conn in list(self.connections.values()):
                try:
                    await conn.close_if_idle(idle_s)
                except Exception as exc:
                    debug_log.log("mcp", action="idle_stop_failed", server=conn.config.name, error=str(exc))

    async def close(self) -> None:
        """Shutdown all active server subprocesses."""
        if self._reaper is not None:
            self._reaper.cancel()
            self._reaper = None
        for conn in self.connections.values():
            await conn.disconnect()
        self._initialized = False
