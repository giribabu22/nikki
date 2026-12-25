"""The task runner's own connection to the agent_browser MCP server.

Separate from the conversational MCPClient on purpose: that client starts
every enabled server at boot and offers their tools to the planner. The
agent browser starts only when a task needs it, its tools are offered
only by the runner, and the runner's policy and approvals (not the
generic RiskEngine) decide what may run."""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from typing import Any, Dict, Optional

from nikki.core.mcp.connection_manager import ConnectionManager
from nikki.core.mcp.server_config import MCPServerConfig
from nikki.core.redact import redact_text

SERVER_MODULE = "nikki.core.mcp.servers.agent_browser_server"


def default_config(env: Optional[Dict[str, str]] = None) -> MCPServerConfig:
    frozen = bool(getattr(sys, "frozen", False))
    args = ["--mcp-server", SERVER_MODULE] if frozen else ["-m", SERVER_MODULE]
    return MCPServerConfig(
        name="agent_browser",
        command=sys.executable,
        args=args,
        env=env,
        startup_timeout_s=25.0,
        restart_limit=3,
    )


class AgentServerLink:
    def __init__(self, config: Optional[MCPServerConfig] = None) -> None:
        self.config = config or default_config()
        self._conn = ConnectionManager(self.config)
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            ready = threading.Event()
            holder: list[asyncio.AbstractEventLoop] = []

            def run() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                holder.append(loop)
                ready.set()
                loop.run_forever()
                loop.close()

            self._thread = threading.Thread(target=run, name="nikki-agent-link", daemon=True)
            self._thread.start()
            ready.wait(5.0)
            self._loop = holder[0]
            return self._loop

    @property
    def status(self) -> str:
        return self._conn.status

    def call(self, tool: str, arguments: Optional[Dict[str, Any]] = None, timeout_s: float = 45.0) -> Dict[str, Any]:
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(self._conn.call_tool(tool, dict(arguments or {})), loop)
        try:
            raw = fut.result(timeout=timeout_s)
        except TimeoutError:
            fut.cancel()
            return {"ok": False, "error": "timeout", "for_model": f"{tool} took longer than {timeout_s:.0f} seconds."}
        except Exception as exc:
            return {"ok": False, "error": "server_error", "for_model": f"The browser helper failed: {redact_text(str(exc))}"}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return {"ok": False, "error": "bad_reply", "for_model": str(raw)[:500]}
        return data if isinstance(data, dict) else {"ok": False, "error": "bad_reply", "for_model": str(raw)[:500]}

    def close(self) -> None:
        loop, thread = self._loop, self._thread
        if loop is None or thread is None or not thread.is_alive():
            return
        try:
            asyncio.run_coroutine_threadsafe(self._conn.disconnect(), loop).result(timeout=10.0)
        except Exception:
            pass
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=3.0)
        self._loop = None
        self._thread = None
