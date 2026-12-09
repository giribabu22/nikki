from __future__ import annotations

import asyncio
import socket

import pytest

from nikki.agent import browser_session as bs


@pytest.mark.parametrize("raw, expected", [
    ("", bs.DEFAULT_ISOLATED_WS),
    ("ws://127.0.0.1:3200/", "ws://127.0.0.1:3200/"),
    ("ws://localhost:3100/", "ws://localhost:3100/"),
    ("ws://10.0.0.5:3100/", bs.DEFAULT_ISOLATED_WS),
    ("ws://evil.example:3100/", bs.DEFAULT_ISOLATED_WS),
    ("wss://127.0.0.1:3100/", bs.DEFAULT_ISOLATED_WS),
    ("http://127.0.0.1:3100/", bs.DEFAULT_ISOLATED_WS),
])
def test_isolated_endpoint_must_be_ws_on_this_pc(monkeypatch, raw, expected):
    monkeypatch.setenv("NIKKI_AGENT_BROWSER_WS", raw)
    assert bs.isolated_ws_endpoint() == expected


@pytest.mark.parametrize("raw, where", [("", "local"), ("docker", "docker"), ("Docker ", "docker"), ("vm", "local")])
def test_browser_where(monkeypatch, raw, where):
    monkeypatch.setenv("NIKKI_AGENT_BROWSER", raw)
    assert bs.browser_where() == where


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_container_down_stops_with_how_to_start_it(tmp_path):
    browser = bs.AgentBrowser(where="docker", ws_endpoint=f"ws://127.0.0.1:{_free_port()}/",
                              profile_dir=tmp_path / "p", downloads=tmp_path / "d")

    async def go():
        try:
            await browser.ensure()
        finally:
            await browser.close()

    with pytest.raises(bs.AgentError) as err:
        asyncio.run(go())
    assert err.value.code == "isolated_browser_down"
    assert "docker compose" in err.value.message and "Hub" in err.value.message
    assert browser._pw is None and browser._remote is None


def test_version_mismatch_is_named_instead_of_saying_the_container_is_down():
    banner = ("WebSocket error: ws://127.0.0.1:3100/ 428 Precondition Required\n"
              "Playwright version mismatch:\n  - server version: v1.65\n  - client version: v1.49\n")
    err = bs.isolated_connect_error(Exception(banner))
    assert err.code == "isolated_browser_version"
    assert "1.65" in err.message and "1.49" in err.message and "requirements.txt" in err.message
    assert bs.isolated_connect_error(Exception("connect ECONNREFUSED 127.0.0.1:3100")).code == "isolated_browser_down"


class FakeRoute:
    def __init__(self):
        self.result = None

    async def continue_(self):
        self.result = "continue"

    async def abort(self, reason="failed"):
        self.result = f"abort:{reason}"


def _route(browser, url):
    route = FakeRoute()
    asyncio.run(browser._guard_route(route, type("Req", (), {"url": url})()))
    return route.result


def test_guard_route_blocks_private_and_metadata_addresses(tmp_path, monkeypatch):
    browser = bs.AgentBrowser(where="docker", profile_dir=tmp_path / "p", downloads=tmp_path / "d")
    monkeypatch.setattr(bs.net_guard, "check_dns", lambda url: (True, ""))
    assert _route(browser, "https://example.org/") == "continue"
    assert _route(browser, "http://169.254.169.254/latest/meta-data") == "abort:blockedbyclient"
    assert _route(browser, "http://192.168.1.1/admin") == "abort:blockedbyclient"
    assert _route(browser, "http://localhost:8080/") == "abort:blockedbyclient"
    assert browser.last_blocked
    assert _route(browser, "data:text/html,hi") == "continue"


def test_guard_route_checks_dns_once_per_host(tmp_path, monkeypatch):
    browser = bs.AgentBrowser(where="docker", profile_dir=tmp_path / "p", downloads=tmp_path / "d")
    seen = []

    def fake_dns(url):
        seen.append(url)
        return (False, "'rebind.example' points at a private or local address, so I won't open it.")

    monkeypatch.setattr(bs.net_guard, "check_dns", fake_dns)
    assert _route(browser, "https://rebind.example/a") == "abort:blockedbyclient"
    assert _route(browser, "https://rebind.example/b") == "abort:blockedbyclient"
    assert len(seen) == 1
    assert "private" in browser.last_blocked
