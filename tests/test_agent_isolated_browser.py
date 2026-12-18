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


class _LocalProbe(bs.AgentBrowser):
    local_launches = 0

    async def _launch(self):
        if self.where_mode == "local":
            self.local_launches += 1
            return
        await super()._launch()


def test_container_down_falls_back_to_the_local_browser(tmp_path):
    browser = _LocalProbe(where="docker", ws_endpoint=f"ws://127.0.0.1:{_free_port()}/",
                          profile_dir=tmp_path / "p", downloads=tmp_path / "d")

    async def go():
        try:
            await browser.ensure()
        finally:
            await browser.close()

    asyncio.run(go())
    assert browser.where_mode == "local" and browser.local_launches == 1
    assert any("Docker browser isn't running" in n for n in browser.notes)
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


def test_default_storage_state_is_disabled_under_pytest_unless_overridden(monkeypatch, tmp_path):
    monkeypatch.delenv("NIKKI_AGENT_STORAGE_STATE", raising=False)
    assert bs.default_storage_state_path() is None
    custom = tmp_path / "state.json"
    monkeypatch.setenv("NIKKI_AGENT_STORAGE_STATE", str(custom))
    assert bs.default_storage_state_path() == custom


def test_docker_mode_persists_and_reloads_storage_state(monkeypatch, tmp_path):
    import json
    import sys
    from types import SimpleNamespace

    state_path = tmp_path / "agent_browser_state.json"
    seen_opts = []

    class FakePage:
        main_frame = object()
        url = "https://example.test/"

        def is_closed(self):
            return False

        def on(self, *_a):
            pass

        async def title(self):
            return "Example"

        async def evaluate(self, *_a):
            return None

    class FakeContext:
        def __init__(self, opts):
            self.opts = opts
            self.pages = [FakePage()]
            self.closed = False

        def on(self, *_a):
            pass

        async def add_init_script(self, *_a):
            pass

        async def route(self, *_a):
            pass

        async def storage_state(self):
            return {"cookies": [{"name": "sid", "value": "xyz"}], "origins": []}

        async def close(self):
            self.closed = True

    class FakeRemote:
        def on(self, *_a):
            pass

        async def new_context(self, **opts):
            seen_opts.append(opts)
            return FakeContext(opts)

        async def close(self):
            pass

    class FakeChromium:
        async def connect(self, *_a, **_kw):
            return FakeRemote()

    class FakePW:
        chromium = FakeChromium()

        async def stop(self):
            pass

    class FakeCM:
        async def start(self):
            return FakePW()

    monkeypatch.setitem(sys.modules, "playwright.async_api", SimpleNamespace(async_playwright=lambda: FakeCM()))

    async def scenario():
        b1 = bs.AgentBrowser(where="docker", profile_dir=tmp_path / "p", downloads=tmp_path / "d",
                             storage_state_path=state_path)
        await b1.ensure()
        assert "storage_state" not in seen_opts[-1]
        await b1.close()
        assert state_path.is_file()
        assert json.loads(state_path.read_text(encoding="utf-8"))["cookies"][0]["name"] == "sid"

        b2 = bs.AgentBrowser(where="docker", profile_dir=tmp_path / "p", downloads=tmp_path / "d",
                             storage_state_path=state_path)
        await b2.ensure()
        assert seen_opts[-1]["storage_state"] == str(state_path)
        await b2.close()

        # Corrupt JSON is ignored safely on launch
        state_path.write_text("{not-json", encoding="utf-8")
        b3 = bs.AgentBrowser(where="docker", profile_dir=tmp_path / "p", downloads=tmp_path / "d",
                             storage_state_path=state_path)
        await b3.ensure()
        assert "storage_state" not in seen_opts[-1]
        await b3.close()

    asyncio.run(scenario())

    from nikki.agent import docker_services as ds

    monkeypatch.setenv("NIKKI_AGENT_STORAGE_STATE", str(state_path))
    assert ds.browser_state_path() == state_path
    assert ds.has_browser_state() is True
    assert ds.clear_browser_state() is True
    assert ds.has_browser_state() is False


def test_docker_mode_wires_egress_proxy_and_blocks_private_targets(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    seen_connect = []
    seen_opts = []

    class FakePage:
        main_frame = object()
        url = "https://example.test/"

        def is_closed(self):
            return False

        def on(self, *_a):
            pass

        async def title(self):
            return "Example"

        async def evaluate(self, *_a):
            return None

    class FakeContext:
        def __init__(self, opts):
            self.opts = opts
            self.pages = [FakePage()]

        def on(self, *_a):
            pass

        async def add_init_script(self, *_a):
            pass

        async def route(self, *_a):
            pass

        async def close(self):
            pass

    class FakeRemote:
        def on(self, *_a):
            pass

        async def new_context(self, **opts):
            seen_opts.append(opts)
            return FakeContext(opts)

        async def close(self):
            pass

    class FakeChromium:
        async def connect(self, endpoint, **kwargs):
            seen_connect.append((endpoint, kwargs))
            return FakeRemote()

    class FakePW:
        chromium = FakeChromium()

        async def stop(self):
            pass

    class FakeCM:
        async def start(self):
            return FakePW()

    monkeypatch.setitem(sys.modules, "playwright.async_api", SimpleNamespace(async_playwright=lambda: FakeCM()))

    async def scenario():
        b = bs.AgentBrowser(where="docker", profile_dir=tmp_path / "p", downloads=tmp_path / "d")
        await b.ensure()
        assert b._proxy is not None and b._proxy.port > 0
        assert b._proxy.host == "::"
        assert "expose_network" not in seen_connect[-1][1]
        proxy_opt = seen_opts[-1]["proxy"]
        assert proxy_opt["server"] == f"http://host.docker.internal:{b._proxy.port}"
        assert proxy_opt["bypass"] == "<-loopback>"
        assert proxy_opt["username"] == "nikki"
        assert len(proxy_opt["password"]) >= 16

        # Unauthenticated proxy request is rejected with 407
        reader, writer = await asyncio.open_connection("127.0.0.1", b._proxy.port)
        writer.write(b"CONNECT 127.0.0.1:8080 HTTP/1.1\r\nHost: 127.0.0.1:8080\r\n\r\n")
        await writer.drain()
        unauth_reply = await reader.read(200)
        writer.close()
        assert unauth_reply.startswith(b"HTTP/1.1 407")

        # Authenticated request to a private/loopback target is blocked with 403
        import base64

        token = base64.b64encode(f"{proxy_opt['username']}:{proxy_opt['password']}".encode("utf-8")).decode("ascii")
        reader, writer = await asyncio.open_connection("127.0.0.1", b._proxy.port)
        writer.write(
            f"CONNECT 127.0.0.1:8080 HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nProxy-Authorization: Basic {token}\r\n\r\n".encode("ascii")
        )
        await writer.drain()
        reply = await reader.read(200)
        writer.close()
        assert reply.startswith(b"HTTP/1.1 403")
        assert b.last_blocked

        await b.close()
        assert b._proxy is None

    asyncio.run(scenario())


def test_docker_mode_invalid_proxy_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("NIKKI_AGENT_DOCKER_PROXY", "ftp://not-http-proxy:21")
    b = bs.AgentBrowser(where="docker", profile_dir=tmp_path / "p", downloads=tmp_path / "d")
    with pytest.raises(bs.AgentError) as err:
        asyncio.run(b.ensure())
    assert err.value.code == "invalid_proxy"


def test_docker_compose_includes_opt_in_novnc_profile_bound_to_loopback():
    from nikki.agent import docker_services as ds

    path = ds.compose_file()
    assert path is not None
    text = path.read_text(encoding="utf-8")
    assert "nikki-novnc:" in text
    assert "- novnc" in text
    assert '"127.0.0.1:6080:8080"' in text
    assert "host.docker.internal:host-gateway" in text
    assert "0.0.0.0:" not in text.replace("--host 0.0.0.0", "")


def test_nav_error_detail_extracts_chromium_net_error():
    class Error(Exception):
        pass

    err = Error("Page.goto: net::ERR_PROXY_CONNECTION_FAILED at https://example.com/\nCall log:")
    assert bs._nav_error_detail(err) == "ERR_PROXY_CONNECTION_FAILED"


def test_egress_proxy_rejects_public_peers_when_local_peers_only():
    from nikki.agent.egress_proxy import EgressProxy

    class FakeWriter:
        def __init__(self, peer):
            self._peer = peer
            self.written = bytearray()
            self.closed = False

        def get_extra_info(self, key):
            return self._peer if key == "peername" else None

        def write(self, data):
            self.written.extend(data)

        async def drain(self):
            pass

        def close(self):
            self.closed = True

    async def scenario():
        p = EgressProxy(auth=("nikki", "secret"), local_peers_only=True)
        w = FakeWriter(("8.8.8.8", 54321))
        await p._handle(asyncio.StreamReader(), w)
        assert w.closed is True
        assert bytes(w.written).startswith(b"HTTP/1.1 403 Forbidden")

    asyncio.run(scenario())
