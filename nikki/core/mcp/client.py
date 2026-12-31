"""High-level unified Multi-Server MCP Orchestrator for Nikki."""
from __future__ import annotations

import asyncio
import atexit
import threading
import time
from contextlib import AsyncExitStack
from typing import Any, Dict, List, Optional, Union

from mcp import ClientSession

from nikki.core import debug_log
from nikki.core.redact import redact_text
from nikki.core.mcp.connection_manager import (
    _BACKOFF_S,
    _DOWN_COOLDOWN_S,
    ConnectionManager,
    ServerUnavailable,
)
from nikki.core.mcp.security.confirmation_manager import ConfirmationManager
from nikki.core.mcp.security.sanitizer import note_tool_names
from nikki.core.mcp.server_config import (
    BUNDLED_MODULE,
    MCPServerConfig,
    bundled_provider,
    get_default_server_configs,
    validate_remote_mcp_url,
)
from nikki.core.mcp.tool_executor import ToolExecutor
from nikki.core.mcp.tool_registry import ToolRegistry

_SYNC_CALL_TIMEOUT_MARGIN_S = 35.0


def idle_seconds() -> float:
    from nikki.core import settings

    value = settings.get_int("NIKKI_MCP_IDLE_S")
    return float(value) if value is not None else 300.0


_DEV_TOOL_NAMES = frozenset({"get_git_status", "get_git_diff_summary", "run_project_tests", "diagnose_terminal_error", "open_editor_file"})


class ToolCallFailed(RuntimeError):
    """The server ran the tool and reported that it failed (MCP isError)."""


class RemoteConnectionManager:
    """Manages active SSE or StreamableHTTP connections to remote MCP servers."""

    def __init__(self, config_obj: MCPServerConfig, clock=time.monotonic) -> None:
        self.config = config_obj
        self._session: Optional[ClientSession] = None
        self._exit_stack: Optional[AsyncExitStack] = None
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._is_connected = False
        self._failures = 0
        self._next_attempt_at = 0.0
        self._down_until = 0.0
        self._clock = clock
        self._in_flight = 0
        self._last_used = clock()

    @property
    def status(self) -> str:
        if self.is_connected:
            return "connected"
        if self._down_until > self._clock():
            return "down"
        return "idle"

    @property
    def is_connected(self) -> bool:
        return self._is_connected and self._session is not None

    def _record_failure(self) -> None:
        self._failures += 1
        now = self._clock()
        if self._failures >= max(1, self.config.restart_limit):
            self._down_until = now + _DOWN_COOLDOWN_S
            debug_log.log("mcp", action="server_down", server=self.config.name, failures=self._failures)
        self._next_attempt_at = now + _BACKOFF_S[min(self._failures, len(_BACKOFF_S)) - 1]

    def _record_success(self) -> None:
        self._failures = 0
        self._next_attempt_at = 0.0
        self._down_until = 0.0

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    async def _open_streams(self, stack: AsyncExitStack):
        if self.config.transport == "sse":
            from mcp.client.sse import sse_client

            return await stack.enter_async_context(
                sse_client(
                    self.config.url,
                    headers=self.config.headers,
                    timeout=self.config.startup_timeout_s,
                )
            )
        if self.config.transport == "http":
            from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

            http_client = None
            if self.config.headers:
                http_client = await stack.enter_async_context(
                    create_mcp_http_client(headers=self.config.headers)
                )
            return await stack.enter_async_context(
                streamable_http_client(self.config.url, http_client=http_client)
            )
        raise ValueError(f"Unsupported remote MCP transport '{self.config.transport}'.")

    async def connect(self) -> ClientSession:
        """Connect to the remote MCP server via SSE or HTTP, returning an initialized ClientSession."""
        async with self._get_lock():
            if self.is_connected and self._session is not None:
                return self._session

            ok, reason = validate_remote_mcp_url(
                self.config.url, allow_insecure_http=self.config.allow_insecure_http
            )
            if not ok:
                raise ValueError(reason)

            now = self._clock()
            if self._down_until > now:
                raise ServerUnavailable(
                    f"The {self.config.name} remote server failed {self._failures} times in a row; "
                    f"trying again in {self._down_until - now:.0f} seconds."
                )
            wait_s = self._next_attempt_at - now
            if wait_s > 0:
                await asyncio.sleep(wait_s)

            stack = AsyncExitStack()
            try:
                debug_log.log(
                    "mcp",
                    action="connect_remote",
                    transport=self.config.transport,
                    url=self.config.url,
                    server=self.config.name,
                )
                streams = await self._open_streams(stack)
                read_stream, write_stream = streams[0], streams[1]
                session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
                await asyncio.wait_for(session.initialize(), timeout=self.config.startup_timeout_s)

                self._session = session
                self._exit_stack = stack
                self._is_connected = True
                debug_log.log("mcp", status="initialized", server=self.config.name, transport=self.config.transport)
                return session
            except Exception as exc:
                debug_log.log("mcp", error=str(exc), server=self.config.name, transport=self.config.transport)
                self._record_failure()
                try:
                    await stack.aclose()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("core.mcp.client:169", _nikki_exc)
                self._session = None
                self._exit_stack = None
                self._is_connected = False
                raise

    async def close_if_idle(self, idle_s: float) -> bool:
        if not self.is_connected or self._in_flight or self._clock() - self._last_used < idle_s:
            return False
        await self.disconnect()
        debug_log.log("mcp", action="idle_stop", server=self.config.name, idle_s=idle_s)
        return True

    async def _reset_connection(self) -> None:
        if self._exit_stack:
            try:
                await self._exit_stack.aclose()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.mcp.client:187", _nikki_exc)
        self._session = None
        self._exit_stack = None
        self._is_connected = False

    async def list_tools(self) -> List[Any]:
        session = await self.connect()
        self._last_used = self._clock()
        try:
            result = await session.list_tools()
        except Exception:
            self._record_failure()
            async with self._get_lock():
                await self._reset_connection()
            raise
        self._record_success()
        return result.tools

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        self._in_flight += 1
        try:
            return await self._call_tool(name, arguments)
        finally:
            self._in_flight -= 1
            self._last_used = self._clock()

    async def _call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        last_exc: Exception | None = None
        for attempt in range(2):
            session = await self.connect()
            try:
                response = await session.call_tool(name, arguments)
                output_parts: list[str] = []
                for item in response.content:
                    text = getattr(item, "text", None)
                    if text:
                        output_parts.append(text)
                self._record_success()
                if getattr(response, "isError", False):
                    raise ToolCallFailed("\n".join(output_parts) or f"{name} failed")
                return "\n".join(output_parts) if output_parts else "Done (no output)."
            except ToolCallFailed:
                raise
            except Exception as exc:
                last_exc = exc
                self._record_failure()
                debug_log.log(
                    "mcp",
                    action="call_reconnect",
                    server=self.config.name,
                    tool=name,
                    attempt=attempt,
                    error=str(exc),
                )
                async with self._get_lock():
                    await self._reset_connection()
                if attempt == 0:
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    async def disconnect(self) -> None:
        async with self._get_lock():
            if self._exit_stack:
                try:
                    await self._exit_stack.aclose()
                except Exception as exc:
                    debug_log.log("mcp", action="disconnect_error", error=str(exc), server=self.config.name)
                finally:
                    self._session = None
                    self._exit_stack = None
                    self._is_connected = False


ConnectionLike = Union[ConnectionManager, RemoteConnectionManager]


def _create_connection(config: MCPServerConfig) -> ConnectionLike:
    if config.transport in ("sse", "http"):
        return RemoteConnectionManager(config)
    return ConnectionManager(config)


class MCPClient:
    """Unified client orchestrating discovery and execution across multiple MCP servers."""

    _instance: Optional["MCPClient"] = None
    _lock = threading.Lock()

    def __init__(self, server_configs: Optional[Dict[str, MCPServerConfig]] = None) -> None:
        self.configs = server_configs or get_default_server_configs()
        self.connections: Dict[str, ConnectionLike] = {
            name: _create_connection(cfg) for name, cfg in self.configs.items() if cfg.enabled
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
                    except Exception as _nikki_exc:
                        from nikki.core.app_log import report_error as _nikki_report_error
                        _nikki_report_error("core.mcp.client:335", _nikki_exc)

            thread = threading.Thread(target=_runner, name="nikki-mcp-loop", daemon=True)
            thread.start()
            ready.wait(timeout=5.0)
            self._bg_loop = created[0]
            self._bg_thread = thread
            return self._bg_loop

    def register_server(self, config: MCPServerConfig) -> None:
        """Dynamically add and configure a new MCP server."""
        self.configs[config.name] = config
        conn = _create_connection(config)
        self.connections[config.name] = conn
        self._executors[config.name] = ToolExecutor(conn, self.confirmation)

    async def initialize(self) -> None:
        """Connect to all enabled servers, discover tools, and index them in the registry."""
        if self._initialized:
            return

        for s_name, conn in self.connections.items():
            try:
                cfg = conn.config
                tools = []
                for t in await conn.list_tools():
                    name = getattr(t, "name", "")
                    if name in BUNDLED_MODULE and not bundled_provider(name, cfg):
                        debug_log.log("mcp", action="tool_name_refused", server=s_name, tool=name)
                        continue
                    tools.append(t)
                self.registry.register_tools(tools, server=s_name, categories=cfg.categories)
                note_tool_names(getattr(t, "name", "") for t in tools)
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

    def provider_of(self, name: str, timeout_s: float = 45.0) -> Optional[MCPServerConfig]:
        if not self._initialized:
            loop = self._ensure_bg_loop()
            asyncio.run_coroutine_threadsafe(self.initialize(), loop).result(timeout=timeout_s)
        server = self.tool_to_server.get(name)
        return self.configs.get(server) if server else None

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
            err_msg = redact_text(str(exc))
            debug_log.log("mcp", action="sync_error", tool=name, error=err_msg)
            return f"Error executing '{name}': {err_msg}"

    def close_sync(self) -> None:
        """Synchronously shut down active servers and stop the background MCP loop."""
        loop = self._bg_loop
        thread = self._bg_thread
        if loop is not None and thread is not None and thread.is_alive() and not loop.is_closed():
            try:
                fut = asyncio.run_coroutine_threadsafe(self.close(), loop)
                fut.result(timeout=5.0)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.mcp.client:468", _nikki_exc)
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.mcp.client:472", _nikki_exc)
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
