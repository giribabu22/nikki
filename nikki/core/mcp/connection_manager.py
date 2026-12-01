"""Connection Manager for MCP Servers using the official MCP Python SDK."""
from __future__ import annotations

import asyncio
import os
from contextlib import AsyncExitStack
from typing import Any, Dict, List, Optional

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from nikki.core import debug_log
from nikki.core.mcp.server_config import MCPServerConfig


class ConnectionManager:
    """Manages active stdio subprocess connections to local MCP servers."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self._session: Optional[ClientSession] = None
        self._exit_stack: Optional[AsyncExitStack] = None
        self._lock = asyncio.Lock()
        self._is_connected = False
        self._retry_count = 0

    @property
    def is_connected(self) -> bool:
        return self._is_connected and self._session is not None

    async def connect(self) -> ClientSession:
        """Connect to the server via stdio, returning an initialized ClientSession."""
        async with self._lock:
            if self.is_connected and self._session is not None:
                return self._session

            env = dict(os.environ)
            if self.config.env:
                env.update(self.config.env)

            # Ensure PYTHONPATH contains project root so nikki modules are found
            project_root = str(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
            existing_pythonpath = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = f"{project_root};{existing_pythonpath}" if existing_pythonpath else project_root
            env["PYTHONUNBUFFERED"] = "1"

            server_args = list(self.config.args)
            if server_args and server_args[0] == "-m" and "-u" not in server_args:
                server_args.insert(0, "-u")

            params = StdioServerParameters(
                command=self.config.command,
                args=server_args,
                env=env,
            )

            stack = AsyncExitStack()
            try:
                debug_log.log("mcp", action="launch", command=params.command)
                read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
                
                await asyncio.wait_for(session.initialize(), timeout=self.config.startup_timeout_s)
                
                self._session = session
                self._exit_stack = stack
                self._is_connected = True
                self._retry_count = 0
                debug_log.log("mcp", status="initialized", server=self.config.name)
                return session

            except Exception as e:
                debug_log.log("mcp", error=str(e), server=self.config.name)
                await stack.aclose()
                self._session = None
                self._exit_stack = None
                self._is_connected = False
                raise

    async def list_tools(self) -> List[Any]:
        """Query tools from the active MCP session."""
        session = await self.connect()
        result = await session.list_tools()
        return result.tools

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        """Call a tool on the active session and return the text result."""
        session = await self.connect()
        response = await session.call_tool(name, arguments)
        
        # Extract text content
        output_parts: list[str] = []
        for item in response.content:
            text = getattr(item, "text", None)
            if text:
                output_parts.append(text)
        return "\n".join(output_parts) if output_parts else "Done (no output)."

    async def disconnect(self) -> None:
        """Cleanly close the session and terminate the subprocess."""
        async with self._lock:
            if self._exit_stack:
                try:
                    await self._exit_stack.aclose()
                except Exception as e:
                    debug_log.log("mcp", action="disconnect_error", error=str(e), server=self.config.name)
                finally:
                    self._session = None
                    self._exit_stack = None
                    self._is_connected = False
