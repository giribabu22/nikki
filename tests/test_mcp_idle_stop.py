from __future__ import annotations

import asyncio
from types import SimpleNamespace

from nikki.core.mcp import client as client_mod
from nikki.core.mcp.client import MCPClient
from nikki.core.mcp.connection_manager import ConnectionManager
from nikki.core.mcp.server_config import MCPServerConfig


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class _Stack:
    def __init__(self, log: list) -> None:
        self.log = log

    async def aclose(self) -> None:
        self.log.append("closed")


class _Session:
    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.gate = gate

    async def call_tool(self, name, arguments):
        if self.gate is not None:
            await self.gate.wait()
        return SimpleNamespace(content=[SimpleNamespace(text=f"{name} ok")])


def _connected(clock: _Clock, log: list, gate=None) -> ConnectionManager:
    mgr = ConnectionManager(MCPServerConfig(name="win", command="python"), clock=clock)

    async def fake_connect():
        if not mgr.is_connected:
            log.append("launched")
            mgr._session, mgr._exit_stack, mgr._is_connected = _Session(gate), _Stack(log), True
        return mgr._session

    mgr.connect = fake_connect
    return mgr


def test_a_server_unused_for_the_idle_time_is_stopped_and_starts_again_on_demand():
    async def go():
        clock, log = _Clock(), []
        mgr = _connected(clock, log)
        assert await mgr.call_tool("detailed_system_summary", {}) == "detailed_system_summary ok"
        clock.now += 299
        assert not await mgr.close_if_idle(300)
        clock.now += 2
        assert await mgr.close_if_idle(300)
        assert not mgr.is_connected and mgr.status == "idle"
        assert await mgr.call_tool("ping_host", {}) == "ping_host ok"
        assert log == ["launched", "closed", "launched"]

    asyncio.run(go())


def test_a_server_mid_call_is_never_stopped():
    async def go():
        clock, log = _Clock(), []
        gate = asyncio.Event()
        mgr = _connected(clock, log, gate)
        call = asyncio.create_task(mgr.call_tool("run_project_tests", {}))
        await asyncio.sleep(0)
        clock.now += 10_000
        assert not await mgr.close_if_idle(300)
        gate.set()
        assert await call == "run_project_tests ok"
        assert not await mgr.close_if_idle(300)

    asyncio.run(go())


def test_the_client_reaps_idle_servers_in_the_background(monkeypatch):
    async def go():
        monkeypatch.setattr(client_mod, "idle_seconds", lambda: 2.0)
        clock, log = _Clock(), []
        mgr = _connected(clock, log)
        client = MCPClient({"win": MCPServerConfig(name="win", command="python")})
        client.connections = {"win": mgr}
        client._ensure_reaper()
        await mgr.call_tool("x", {})
        clock.now += 5
        for _ in range(30):
            if not mgr.is_connected:
                break
            await asyncio.sleep(0.1)
        assert not mgr.is_connected
        await client.close()
        assert client._reaper is None

    asyncio.run(go())


def test_zero_keeps_servers_running(monkeypatch):
    async def go():
        monkeypatch.setattr(client_mod, "idle_seconds", lambda: 0.0)
        client = MCPClient({"win": MCPServerConfig(name="win", command="python")})
        client._ensure_reaper()
        assert client._reaper is None

    asyncio.run(go())


def test_the_idle_time_is_a_setting(monkeypatch):
    monkeypatch.setenv("NIKKI_MCP_IDLE_S", "45")
    assert client_mod.idle_seconds() == 45.0
    monkeypatch.delenv("NIKKI_MCP_IDLE_S")
    assert client_mod.idle_seconds() == 300.0
