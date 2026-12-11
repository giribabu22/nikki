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


def test_snapshot_and_read_traverse_shadow_dom_and_same_origin_iframe(h):
    async def run():
        page = await h.browser.ensure()
        await page.route("https://shadow.example.test/**", lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body=(
                "<!doctype html><html><head><title>Shadow Host</title></head><body>"
                "<main><h1>Main Heading</h1><p>Light paragraph text.</p>"
                "<div id='host'></div>"
                "<iframe id='frame' src='https://shadow.example.test/frame.html' "
                "style='width:400px;height:200px;border:0;'></iframe>"
                "</main>"
                "<script>"
                "const r = document.getElementById('host').attachShadow({mode:'open'});"
                "r.innerHTML = '<h2>Shadow Section</h2><p>Shadow body copy.</p><button>Shadow Action</button>';"
                "</script></body></html>"
                if route.request.url.endswith("/index.html") else
                "<!doctype html><html><body><h3>Frame Heading</h3><p>Iframe body text.</p>"
                "<a href='https://shadow.example.test/next'>Frame Link</a></body></html>"
            ),
        ))
        await h.browser.open("https://shadow.example.test/index.html")
        snap = await h.browser.snapshot()
        read = await h.browser.read(2000)
        return snap, read

    snap, read = h.run(run())
    names = {r["name"]: r for r in snap["refs"]}
    assert "Shadow Action" in names
    assert "Frame Link" in names
    assert "Shadow Section" in snap["headings"]
    assert "Frame Heading" in snap["headings"]
    assert "Light paragraph text." in read["text"]
    assert "Shadow body copy." in read["text"]
    assert "Iframe body text." in read["text"]

    # Clicking a ref discovered inside shadow DOM works end-to-end
    clicked = h.run(h.browser.click(names["Shadow Action"]["ref"]))
    assert clicked["element"] == "Shadow Action"


def test_scroll_hover_and_wait_tools(h):
    async def run():
        page = await h.browser.ensure()
        await page.route("https://interact.example.test/**", lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body=(
                "<!doctype html><html><head><title>Interact</title></head>"
                "<body style='height:3000px;'>"
                "<button id='menu' onmouseenter=\"document.getElementById('tip').style.display='block'\">Menu</button>"
                "<div id='tip' style='display:none'>Menu opened</div>"
                "<div id='late' style='display:none'>Loaded now</div>"
                "<script>setTimeout(() => { document.getElementById('late').style.display='block'; }, 120);</script>"
                "</body></html>"
            ),
        ))
        await h.browser.open("https://interact.example.test/page.html")
        snap = await h.browser.snapshot()
        menu_ref = next(r["ref"] for r in snap["refs"] if r["name"] == "Menu")
        hovered = await h.browser.hover(menu_ref)
        waited = await h.browser.wait_for(selector="#late", timeout_ms=3000)
        scrolled = await h.browser.scroll("down", 600)
        top_scrolled = await h.browser.scroll("top")
        return hovered, waited, scrolled, top_scrolled

    hovered, waited, scrolled, top_scrolled = h.run(run())
    assert hovered["changed"] is True and hovered["element"] == "Menu"
    assert waited["matched"] is True and waited["waited_for"] == "#late"
    assert scrolled["changed"] is True and scrolled["scroll_y"] > 0
    assert top_scrolled["changed"] is True and top_scrolled["scroll_y"] == 0

    with pytest.raises(AgentError) as bad_dir:
        h.run(h.browser.scroll("sideways"))
    assert bad_dir.value.code == "bad_direction"

    with pytest.raises(AgentError) as wait_err:
        h.run(h.browser.wait_for(text="Never appears", timeout_ms=250))
    assert wait_err.value.code == "wait_timeout"


def test_agent_browser_server_exposes_scroll_hover_wait(monkeypatch):
    import asyncio
    from nikki.core.mcp.servers import agent_browser_server as srv

    async def fake_scroll(direction="down", amount=500, ref=""):
        return {"url": "https://example.test", "title": "Ex", "direction": direction, "at_bottom": False, "changed": True}

    async def fake_hover(ref):
        return {"url": "https://example.test", "title": "Ex", "changed": True, "element": "Menu"}

    async def fake_wait(selector="", text="", timeout_ms=5000):
        return {"url": "https://example.test", "title": "Ex", "matched": True, "waited_for": selector or text or "page"}

    monkeypatch.setattr(srv._browser, "scroll", fake_scroll)
    monkeypatch.setattr(srv._browser, "hover", fake_hover)
    monkeypatch.setattr(srv._browser, "wait_for", fake_wait)

    s_out = json.loads(asyncio.run(srv.browser_scroll("down", 400)))
    h_out = json.loads(asyncio.run(srv.browser_hover("e1")))
    w_out = json.loads(asyncio.run(srv.browser_wait(text="Ready")))
    assert s_out["ok"] and "Scrolled down" in s_out["for_model"]
    assert h_out["ok"] and "The page changed" in h_out["for_model"]
    assert w_out["ok"] and "Ready (Ready)" in w_out["for_model"]


def test_screenshot_captures_in_memory_jpeg(h):
    import base64

    h.run(h.browser.open(f"{BASE}/index.html"))
    shot = h.run(h.browser.screenshot())
    assert shot["ok"] is True
    assert shot["mime_type"] == "image/jpeg"
    assert shot["url"].startswith(BASE)
    assert shot["title"] == "Example Shop"
    assert "image_b64" not in shot["for_model"]
    raw = base64.b64decode(shot["image_b64"])
    assert raw.startswith(b"\xff\xd8")
    assert shot["bytes"] == len(raw)


def test_agent_browser_server_exposes_screenshot_and_save_state(monkeypatch):
    import asyncio
    from nikki.core.mcp.servers import agent_browser_server as srv

    async def fake_shot(full_page=False):
        return {
            "ok": True,
            "for_model": "Captured screenshot of Example — https://example.test/.",
            "image_b64": "AAAA",
            "mime_type": "image/jpeg",
            "url": "https://example.test/",
            "title": "Example",
        }

    async def fake_save():
        return True

    monkeypatch.setattr(srv._browser, "screenshot", fake_shot)
    monkeypatch.setattr(srv._browser, "save_storage_state", fake_save)

    shot_out = json.loads(asyncio.run(srv.browser_screenshot(full_page=True)))
    save_out = json.loads(asyncio.run(srv.browser_save_state()))
    assert shot_out["ok"] and shot_out["image_b64"] == "AAAA" and shot_out["mime_type"] == "image/jpeg"
    assert "AAAA" not in shot_out["for_model"]
    assert save_out["ok"] and save_out["saved"] is True
