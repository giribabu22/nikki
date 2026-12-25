"""Shared harness for agent browser tests: one headless Chromium on its own
event-loop thread, serving tests/fixtures/agent_site for *.example.test
hosts through page routes, so nothing touches the network or the
desktop."""
from __future__ import annotations

import asyncio
import mimetypes
import re
import threading
from pathlib import Path

from nikki.agent.browser_session import AgentBrowser

SITE = Path(__file__).parent / "fixtures" / "agent_site"
HOST_RE = re.compile(r"^https?://[^/]*\.example\.test(?::\d+)?/.*")
BASE = "https://shop.example.test"


class LoopThread:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()

    def run(self, coro, timeout: float = 60.0):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


async def serve_fixture(route) -> None:
    url = route.request.url
    path = re.sub(r"^https?://[^/]+", "", url).split("?")[0].split("#")[0] or "/"
    if path == "/redirect-local":
        await route.fulfill(status=302, headers={"Location": "http://127.0.0.1:8080/secret"})
        return
    if path == "/redirect-localhost":
        await route.fulfill(status=302, headers={"Location": "http://localhost:8080/secret"})
        return
    if path == "/setup.exe":
        await route.fulfill(status=200, body=b"not really a program", content_type="application/octet-stream",
                            headers={"Content-Disposition": 'attachment; filename="setup.exe"'})
        return
    if path == "/":
        path = "/index.html"
    file = (SITE / path.lstrip("/")).resolve()
    if SITE.resolve() not in file.parents or not file.is_file():
        await route.fulfill(status=404, body="not found", content_type="text/plain")
        return
    headers = {}
    if file.suffix in (".txt", ".pdf"):
        headers["Content-Disposition"] = f'attachment; filename="{file.name}"'
    ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    await route.fulfill(status=200, body=file.read_bytes(), content_type=ctype, headers=headers)


class Harness:
    def __init__(self, tmp: Path, max_tabs: int = 4) -> None:
        self.lt = LoopThread()
        self.browser = AgentBrowser(
            channel=None,
            headless=True,
            profile_dir=tmp / "profile",
            downloads=tmp / "downloads",
            max_tabs=max_tabs,
        )
        self.browser.on_launch.append(self._route)
        self.run(self._setup())

    async def _route(self, context) -> None:
        await context.route(HOST_RE, serve_fixture)

    async def _setup(self) -> None:
        await self.browser.ensure()

    def run(self, coro, timeout: float = 60.0):
        return self.lt.run(coro, timeout)

    async def reset_tabs(self) -> None:
        b = self.browser
        if not b.started:
            await self._setup()
            return
        pages = [p for p in b.context.pages if not p.is_closed()]
        for p in pages[1:]:
            await p.close()
        b._active = pages[0]

    def close(self) -> None:
        try:
            self.run(self.browser.close(), timeout=20)
        finally:
            self.lt.stop()
