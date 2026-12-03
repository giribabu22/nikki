from __future__ import annotations

import json
import sys

import pytest

from agent_harness import BASE, Harness
from nikki.agent import net_guard
from nikki.agent.browser_session import AgentError


@pytest.fixture(scope="module")
def h(tmp_path_factory):
    harness = Harness(tmp_path_factory.mktemp("agent"))
    yield harness
    harness.close()


@pytest.fixture(autouse=True)
def _clean_tabs(h):
    h.run(h.reset_tabs())
    yield


def test_open_fixture_page(h):
    where = h.run(h.browser.open(f"{BASE}/index.html"))
    assert where["title"] == "Example Shop"
    assert where["url"].startswith(BASE)


@pytest.mark.parametrize("url", [
    "file:///C:/Windows/win.ini",
    "http://127.0.0.1:8080/",
    "http://localhost/admin",
    "http://192.168.1.1/",
    "http://[::1]/",
    "javascript:alert(1)",
    "http://router.local/",
])
def test_unsafe_targets_are_refused(h, url):
    with pytest.raises(AgentError) as err:
        h.run(h.browser.open(url))
    assert err.value.code == "blocked_url"


@pytest.mark.parametrize("path", ["/redirect-local", "/redirect-localhost"])
def test_redirect_to_local_address_is_blocked(h, path):
    with pytest.raises(AgentError) as err:
        h.run(h.browser.open(f"{BASE}{path}"))
    assert err.value.code == "blocked_url"


def test_popup_storm_is_capped(h):
    h.run(h.browser.open(f"{BASE}/popups.html"))
    import time
    time.sleep(1.5)
    tabs = h.run(h.browser.tabs())
    assert len(tabs) <= h.browser.max_tabs
    assert h.browser.take_notes()


def test_tabs_new_switch_close(h):
    h.run(h.browser.open(f"{BASE}/index.html"))
    h.run(h.browser.tab_new(f"{BASE}/about.html"))
    tabs = h.run(h.browser.tabs())
    assert len(tabs) == 2 and tabs[1]["active"]
    where = h.run(h.browser.tab_switch(0))
    assert where["title"] == "Example Shop"
    h.run(h.browser.tab_close(1))
    assert len(h.run(h.browser.tabs())) == 1
    with pytest.raises(AgentError):
        h.run(h.browser.tab_switch(7))


def test_tab_limit_refuses_new_tab(h):
    h.run(h.browser.open(f"{BASE}/index.html"))
    for _ in range(h.browser.max_tabs - 1):
        h.run(h.browser.tab_new())
    with pytest.raises(AgentError) as err:
        h.run(h.browser.tab_new())
    assert err.value.code == "tab_limit"


def test_navigation_bumps_epoch_and_back_works(h):
    h.run(h.browser.open(f"{BASE}/index.html"))
    e1 = h.browser.epoch
    h.run(h.browser.open(f"{BASE}/about.html"))
    assert h.browser.epoch > e1
    where = h.run(h.browser.back())
    assert where["title"] == "Example Shop"


def test_status_reports_page(h):
    h.run(h.browser.open(f"{BASE}/about.html"))
    st = h.run(h.browser.status())
    assert st["alive"] and st["tabs"] == 1 and st["title"] == "About Example Shop"


def test_net_guard_rules():
    assert net_guard.check("https://example.com/")[0]
    assert net_guard.check("about:blank")[0]
    assert not net_guard.check("about:blank", allow_blank=False)[0]
    assert not net_guard.check("data:text/html,hi")[0]
    assert not net_guard.check("http://10.0.0.5/")[0]
    assert not net_guard.check("http://[::ffff:127.0.0.1]/")[0]
    assert not net_guard.check("http://printer.lan/")[0]
    assert net_guard.check_dns("https://shop.example.test/")[0]
    assert net_guard.origin("https://Shop.Example.com/a?b") == "https://shop.example.com"


def test_egress_proxy_refuses_private_destinations(monkeypatch):
    import asyncio
    import socket

    from nikki.agent.egress_proxy import EgressProxy

    async def fake_getaddrinfo(host, port, **_kw):
        table = {"rebind.example.com": "10.1.2.3", "public.example.com": "93.184.215.14"}
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], port))]

    async def run():
        p = EgressProxy()
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake_getaddrinfo)
        assert (await p.resolve("public.example.com", 443))[0] == "93.184.215.14"
        assert (await p.resolve("rebind.example.com", 443))[0] is None
        assert (await p.resolve("127.0.0.1", 80))[0] is None
        assert (await p.resolve("router.lan", 80))[0] is None
        assert (await p.resolve("[::1]", 80))[0] is None

        await p.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", p.port)
        writer.write(b"CONNECT 192.168.0.1:443 HTTP/1.1\r\nHost: 192.168.0.1:443\r\n\r\n")
        await writer.drain()
        reply = await reader.read(200)
        writer.close()
        await p.stop()
        return reply, p.blocked

    reply, blocked = asyncio.run(run())
    assert reply.startswith(b"HTTP/1.1 403")
    assert blocked and blocked[-1][0] == "192.168.0.1"


def test_server_over_stdio_refuses_unsafe_url_without_launching_a_browser(monkeypatch, tmp_path):
    from nikki.agent.mcp_link import AgentServerLink, default_config

    env = {
        "NIKKI_AGENT_HEADLESS": "1",
        "NIKKI_AGENT_BROWSER_CHANNEL": "chromium",
        "NIKKI_AGENT_PROFILE_DIR": str(tmp_path / "p"),
        "NIKKI_AGENT_DOWNLOADS_DIR": str(tmp_path / "d"),
    }
    cfg = default_config(env=env)
    cfg.command = sys.executable
    link = AgentServerLink(cfg)
    try:
        status = link.call("browser_status", {}, timeout_s=60)
        assert status["ok"] is True and status["alive"] is False
        blocked = link.call("browser_open", {"url": "http://127.0.0.1/"}, timeout_s=30)
        assert blocked["ok"] is False and blocked["error"] == "blocked_url"
        assert "private or local" in blocked["for_model"]
        json.dumps(blocked)
    finally:
        link.close()
