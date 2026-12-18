from __future__ import annotations

import asyncio

import pytest

from nikki.core.mcp import connection_manager as cm_mod
from nikki.core.mcp.client import MCPClient
from nikki.core.mcp.connection_manager import ConnectionManager, ServerUnavailable
from nikki.core.mcp.server_config import MCPServerConfig


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class _CrashingSession:
    def __init__(self, counter: dict) -> None:
        self.counter = counter

    async def call_tool(self, name, arguments):
        self.counter["calls"] += 1
        raise BrokenPipeError("server died")


def _manager(monkeypatch, restart_limit: int = 3):
    clock = _Clock()
    counter = {"launches": 0, "calls": 0}
    cfg = MCPServerConfig(name="flaky", command="python", args=["-c", "pass"], restart_limit=restart_limit)
    mgr = ConnectionManager(cfg, clock=clock)

    async def fake_connect():
        async with mgr._get_lock():
            if mgr.is_connected:
                return mgr._session
            now = clock()
            if mgr._down_until > now:
                raise ServerUnavailable("down")
            counter["launches"] += 1
            mgr._session = _CrashingSession(counter)
            mgr._is_connected = True
            return mgr._session

    monkeypatch.setattr(mgr, "connect", fake_connect)

    async def no_sleep(_s):
        return None

    monkeypatch.setattr(cm_mod.asyncio, "sleep", no_sleep)
    return mgr, clock, counter


def test_crash_looping_server_goes_down_after_restart_limit(monkeypatch):
    mgr, clock, counter = _manager(monkeypatch, restart_limit=3)

    async def run():
        for _ in range(2):
            with pytest.raises(Exception):
                await mgr.call_tool("x", {})

    asyncio.run(run())
    assert mgr.status == "down"
    launches = counter["launches"]

    async def again():
        with pytest.raises(ServerUnavailable):
            await mgr.call_tool("x", {})

    asyncio.run(again())
    assert counter["launches"] == launches


def test_down_server_allows_one_retry_after_cooldown(monkeypatch):
    mgr, clock, counter = _manager(monkeypatch, restart_limit=2)

    async def run():
        with pytest.raises(Exception):
            await mgr.call_tool("x", {})

    asyncio.run(run())
    assert mgr.status == "down"
    clock.now += cm_mod._DOWN_COOLDOWN_S + 1
    assert mgr.status == "idle"
    before = counter["launches"]
    asyncio.run(run())
    assert counter["launches"] == before + 1
    assert mgr.status == "down"


def test_success_resets_failures():
    clock = _Clock()
    mgr = ConnectionManager(MCPServerConfig(name="s", command="python", restart_limit=3), clock=clock)
    mgr._record_failure()
    mgr._record_failure()
    assert mgr.status == "idle"
    mgr._record_success()
    mgr._record_failure()
    mgr._record_failure()
    assert mgr.status == "idle"
    mgr._record_failure()
    assert mgr.status == "down"


def test_backoff_grows_between_attempts():
    clock = _Clock()
    mgr = ConnectionManager(MCPServerConfig(name="s", command="python", restart_limit=10), clock=clock)
    waits = []
    for _ in range(4):
        mgr._record_failure()
        waits.append(mgr._next_attempt_at - clock.now)
    assert waits == [1.0, 2.0, 4.0, 4.0]


def test_launch_failure_is_counted_and_fails_fast_when_down():
    clock = _Clock()
    cfg = MCPServerConfig(
        name="missing", command="definitely-not-a-real-binary-xyz", args=[], restart_limit=1, startup_timeout_s=2.0
    )
    mgr = ConnectionManager(cfg, clock=clock)

    async def run():
        with pytest.raises(Exception):
            await mgr.connect()
        with pytest.raises(ServerUnavailable):
            await mgr.connect()

    asyncio.run(run())
    assert mgr.status == "down"


def test_client_reports_server_status():
    cfgs = {
        "on": MCPServerConfig(name="on", command="python", args=["-c", "pass"]),
        "off": MCPServerConfig(name="off", command="python", args=["-c", "pass"], enabled=False),
    }
    client = MCPClient(server_configs=cfgs)
    assert client.server_status() == {"on": "idle", "off": "disabled"}
