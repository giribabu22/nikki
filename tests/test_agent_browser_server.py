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


def test_agent_browser_server_exposes_phase2_tools(monkeypatch):
    import asyncio
    from nikki.core.mcp.servers import agent_browser_server as srv

    async def fake_click_at(x, y, button="left", clicks=1, allow_submit=False):
        return {"url": "https://example.test", "title": "Ex", "changed": True, "x": x, "y": y, "button": button, "clicks": clicks}

    async def fake_dbl(ref, allow_submit=False):
        return {"url": "https://example.test", "title": "Ex", "changed": True, "element": "Target"}

    async def fake_rclk(ref, allow_submit=False):
        return {"url": "https://example.test", "title": "Ex", "changed": True, "element": "Target"}

    async def fake_drag(x1, y1, x2, y2):
        return {"url": "https://example.test", "title": "Ex", "changed": True, "x1": x1, "y1": y1, "x2": x2, "y2": y2}

    async def fake_shot(full_page=False, annotate=False):
        return {
            "ok": True,
            "for_model": "Captured annotated screenshot of Ex (1 boxes) — https://example.test/.",
            "image_b64": "AAAA",
            "mime_type": "image/jpeg",
            "boxes": [{"id": 1, "x": 10, "y": 20, "w": 30, "h": 40, "tag": "button"}] if annotate else [],
        }

    monkeypatch.setattr(srv._browser, "click_at", fake_click_at)
    monkeypatch.setattr(srv._browser, "double_click", fake_dbl)
    monkeypatch.setattr(srv._browser, "right_click", fake_rclk)
    monkeypatch.setattr(srv._browser, "drag", fake_drag)
    monkeypatch.setattr(srv._browser, "screenshot", fake_shot)

    c_out = json.loads(asyncio.run(srv.browser_click_at(120, 240, button="right", clicks=1)))
    d_out = json.loads(asyncio.run(srv.browser_double_click("e1")))
    r_out = json.loads(asyncio.run(srv.browser_right_click("e1")))
    g_out = json.loads(asyncio.run(srv.browser_drag(10, 20, 100, 120)))
    s_out = json.loads(asyncio.run(srv.browser_screenshot(annotate=True)))

    assert c_out["ok"] and c_out["x"] == 120 and c_out["y"] == 240 and "The page changed" in c_out["for_model"]
    assert d_out["ok"] and d_out["element"] == "Target"
    assert r_out["ok"] and r_out["element"] == "Target"
    assert g_out["ok"] and g_out["x2"] == 100 and g_out["y2"] == 120
    assert s_out["ok"] and len(s_out["boxes"]) == 1


def test_click_at_double_click_right_click_and_drag(h):
    async def run():
        page = await h.browser.ensure()
        await page.route("https://coords.example.test/**", lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body=(
                "<!doctype html><html><head><title>Coords</title></head>"
                "<body style='margin:0;padding:0;'>"
                "<button id='dbl' style='position:absolute;left:20px;top:20px;width:120px;height:40px;' "
                "ondblclick=\"this.textContent='DblClicked'\" "
                "oncontextmenu=\"event.preventDefault();this.textContent='RightClicked'\">TargetBtn</button>"
                "<div id='pad' style='position:absolute;left:20px;top:80px;width:240px;height:80px;background:#eee;'>"
                "Pad</div>"
                "<input id='picker' type='file' style='position:absolute;left:20px;top:180px;width:140px;height:30px;'>"
                "<div id='log'></div>"
                "<script>"
                "const pad = document.getElementById('pad');"
                "const log = document.getElementById('log');"
                "let dragging = false;"
                "pad.addEventListener('mousedown', (e) => { dragging = true; log.dataset.start = e.clientX + ',' + e.clientY; });"
                "window.addEventListener('mouseup', (e) => { if (dragging) { dragging = false; log.textContent = 'drag:' + log.dataset.start + '->' + e.clientX + ',' + e.clientY; } });"
                "pad.addEventListener('click', (e) => { if (!log.textContent.startsWith('drag:')) log.textContent = 'click:' + e.clientX + ',' + e.clientY; });"
                "</script></body></html>"
            ),
        ))
        await h.browser.open("https://coords.example.test/index.html")
        snap = await h.browser.snapshot()
        btn_ref = next(r["ref"] for r in snap["refs"] if r["name"] == "TargetBtn")

        dbl = await h.browser.double_click(btn_ref)
        rclk = await h.browser.right_click(btn_ref)
        cat = await h.browser.click_at(100, 120)
        drg = await h.browser.drag(40, 110, 200, 120)
        text = await page.locator("#log").inner_text()
        return dbl, rclk, cat, drg, text

    dbl, rclk, cat, drg, text = h.run(run())
    assert dbl["changed"] is True and dbl["title"] == "Coords" and "coords.example.test" in dbl["url"]
    assert rclk["changed"] is True and rclk["element"] == "DblClicked"
    assert cat["x"] == 100 and cat["y"] == 120 and cat["button"] == "left" and cat["clicks"] == 1
    assert drg["x1"] == 40 and drg["y1"] == 110 and drg["x2"] == 200 and drg["y2"] == 120
    assert text.startswith("drag:40,110->200,120")

    with pytest.raises(AgentError) as bad_coord:
        h.run(h.browser.click_at(-5, 10))
    assert bad_coord.value.code == "invalid_coords"

    with pytest.raises(AgentError) as bad_btn:
        h.run(h.browser.click_at(10, 10, button="side"))
    assert bad_btn.value.code == "invalid_button"

    with pytest.raises(AgentError) as bad_drag:
        h.run(h.browser.drag(10, 10, 99999, 10))
    assert bad_drag.value.code == "invalid_coords"

    with pytest.raises(AgentError) as file_guard:
        h.run(h.browser.click_at(60, 195))
    assert file_guard.value.code == "use_upload"


def test_press_allows_safe_modifier_combos_and_blocks_chrome_shortcuts(h):
    from nikki.agent.browser_session import is_allowed_key

    assert is_allowed_key("Control+Enter")
    assert is_allowed_key("Shift+Tab")
    assert is_allowed_key("Alt+ArrowLeft")
    assert is_allowed_key("Control+a")
    assert not is_allowed_key("Control+W")
    assert not is_allowed_key("Control+t")
    assert not is_allowed_key("Control+Shift+I")
    assert not is_allowed_key("Alt+F4")
    assert not is_allowed_key("Meta+l")
    assert not is_allowed_key("F12")

    async def run():
        page = await h.browser.ensure()
        await page.route("https://keys.example.test/**", lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body=(
                "<!doctype html><html><head><title>Keys</title></head><body>"
                "<input id='a' value='hello world'>"
                "<button id='b'>Next</button>"
                "<div id='out'></div>"
                "<script>"
                "document.getElementById('a').addEventListener('keydown', (e) => {"
                "  if (e.ctrlKey && e.key === 'Enter') document.getElementById('out').textContent = 'ctrl-enter';"
                "});"
                "</script></body></html>"
            ),
        ))
        await h.browser.open("https://keys.example.test/index.html")
        snap = await h.browser.snapshot()
        inp = next(r["ref"] for r in snap["refs"] if r["tag"] == "input")
        await h.browser.press("Control+a", inp)
        await h.browser.press("Control+Enter", inp)
        out_txt = await page.locator("#out").inner_text()
        tabbed = await h.browser.press("Shift+Tab")
        return out_txt, tabbed

    out_txt, tabbed = h.run(run())
    assert out_txt == "ctrl-enter"
    assert tabbed["key"] == "Shift+Tab"

    for bad_key in ("Control+W", "Control+t", "Control+Shift+I", "Alt+F4", "F12"):
        with pytest.raises(AgentError) as err:
            h.run(h.browser.press(bad_key))
        assert err.value.code == "bad_key"


def test_screenshot_annotate_draws_set_of_mark_boxes(h):
    import base64
    import io
    from PIL import Image

    h.run(h.browser.open(f"{BASE}/index.html"))
    plain = h.run(h.browser.screenshot(annotate=False))
    annotated = h.run(h.browser.screenshot(annotate=True))

    assert "boxes" not in plain
    assert isinstance(annotated["boxes"], list) and len(annotated["boxes"]) >= 1
    first = annotated["boxes"][0]
    assert set(first.keys()) == {"id", "x", "y", "w", "h", "tag"}
    assert first["id"] == 1 and first["w"] > 0 and first["h"] > 0
    assert "boxes" in annotated["for_model"]

    raw_plain = base64.b64decode(plain["image_b64"])
    raw_ann = base64.b64decode(annotated["image_b64"])
    assert raw_ann != raw_plain
    img = Image.open(io.BytesIO(raw_ann))
    assert img.format == "JPEG" and img.width > 0 and img.height > 0


@pytest.mark.usefixtures("network_lookup_permission")
def test_search_falls_back_to_browser_when_searxng_unreachable(h, monkeypatch):
    from nikki.agent import search as web_search

    monkeypatch.setattr(
        web_search,
        "load_config",
        lambda path=None: web_search.SearchConfig(provider="searxng", searxng_url="http://127.0.0.1:8080"),
    )

    def _down(_q, _cfg):
        raise web_search.SearchError("search_unreachable", "I couldn't reach SearXNG (ConnectionError).")

    monkeypatch.setattr(web_search, "api_search", _down)
    monkeypatch.setattr(h.browser, "search_url", f"{BASE}/index.html?q={{q}}")
    res = h.run(h.browser.search("budget earbuds"))
    assert "results" in res
    assert res.get("query") == "budget earbuds"
