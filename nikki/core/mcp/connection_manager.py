"""Connection Manager for MCP Servers using the official MCP Python SDK."""
from __future__ import annotations

import asyncio
import sys
import time
from contextlib import AsyncExitStack
from typing import Any, Dict, List, Optional

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from nikki.core import config, debug_log
from nikki.core.child_env import child_env
from nikki.core.mcp.server_config import MCPServerConfig
from nikki.core.redact import redact_text


_BACKOFF_S = (1.0, 2.0, 4.0)
_DOWN_COOLDOWN_S = 60.0


class ServerUnavailable(RuntimeError):
    """The server failed restart_limit times in a row and is resting."""


class ConnectionManager:
    """Manages active stdio subprocess connections to local MCP servers.

    Consecutive failures (a launch that fails, or a call that kills the
    server) back off 1 s, 2 s, 4 s. After restart_limit of them in a row the
    server is down for a minute: calls fail fast instead of spawning another
    process, then one retry is allowed. Any successful call resets it."""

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

    @property
    def is_connected(self) -> bool:
        return self._is_connected and self._session is not None

    async def connect(self) -> ClientSession:
        """Connect to the server via stdio, returning an initialized ClientSession."""
        async with self._get_lock():
            if self.is_connected and self._session is not None:
                return self._session

            now = self._clock()
            if self._down_until > now:
                raise ServerUnavailable(
                    f"The {self.config.name} helper failed {self._failures} times in a row; "
                    f"trying again in {self._down_until - now:.0f} seconds."
                )
            wait_s = self._next_attempt_at - now
            if wait_s > 0:
                await asyncio.sleep(wait_s)

            is_internal_server = any(str(a).startswith("nikki.") for a in (self.config.args or ()))
            env = child_env(nikki_settings=is_internal_server, extra=self.config.env)

            project_root = str(config.bundle_root())
            existing_pythonpath = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = f"{project_root};{existing_pythonpath}" if existing_pythonpath else project_root
            env["PYTHONUNBUFFERED"] = "1"

            server_args = list(self.config.args)
            if (
                not getattr(sys, "frozen", False)
                and server_args
                and server_args[0] == "-m"
                and "-u" not in server_args
            ):
                server_args.insert(0, "-u")

            params = StdioServerParameters(
                command=self.config.command,
                args=server_args,
                env=env,
            )

            stack = AsyncExitStack()
            try:
                debug_log.log("mcp", action="launch", command=params.command, server=self.config.name)
                read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(read_stream, write_stream))

                await asyncio.wait_for(session.initialize(), timeout=self.config.startup_timeout_s)

                self._session = session
                self._exit_stack = stack
                self._is_connected = True
                debug_log.log("mcp", status="initialized", server=self.config.name)
                return session

            except Exception as e:
                debug_log.log("mcp", error=redact_text(str(e)), server=self.config.name)
                self._record_failure()
                try:
                    await stack.aclose()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("core.mcp.connection_manager:139", _nikki_exc)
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

    async def list_tools(self) -> List[Any]:
        """Query tools from the active MCP session."""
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

    async def _reset_connection(self) -> None:
        if self._exit_stack:
            try:
                await self._exit_stack.aclose()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.mcp.connection_manager:171", _nikki_exc)
        self._session = None
        self._exit_stack = None
        self._is_connected = False

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        """Call a tool on the active session and return the text result.
        Automatically reconnects once if a stale pipe or crashed server is detected.
        """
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
                return "\n".join(output_parts) if output_parts else "Done (no output)."
            except Exception as exc:
                last_exc = exc
                self._record_failure()
                debug_log.log("mcp", action="call_reconnect", server=self.config.name, tool=name, attempt=attempt, error=str(exc))
                async with self._get_lock():
                    await self._reset_connection()
                if attempt == 0:
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    async def disconnect(self) -> None:
        """Cleanly close the session and terminate the subprocess."""
        async with self._get_lock():
            if self._exit_stack:
                try:
                    await self._exit_stack.aclose()
                except Exception as e:
                    debug_log.log("mcp", action="disconnect_error", error=str(e), server=self.config.name)
                finally:
                    self._session = None
                    self._exit_stack = None
                    self._is_connected = False
