"""The agent's own browser: one visible Edge (or Chromium) window with its
own profile, driven through Playwright's async API inside the
agent_browser MCP server process.

It never shares a profile with the music/Meet browser in
nikki/automation/browser.py: Chromium locks a profile to one process."""
from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from nikki.agent import net_guard
from nikki.agent.egress_proxy import EgressProxy

_BUNDLED = ("chromium", "bundled", "playwright")
_NAV_TIMEOUT_MS = 20_000


class AgentError(RuntimeError):
    """A refusal or failure the model should hear about, with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class BrowserGone(AgentError):
    def __init__(self, message: str = "The browser window was closed.") -> None:
        super().__init__("browser_gone", message)


def _env_bool(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def agent_channel() -> Optional[str]:
    raw = os.getenv("NIKKI_AGENT_BROWSER_CHANNEL", "").strip().lower()
    if raw in _BUNDLED:
        return None
    if raw:
        return raw
    return "msedge" if sys.platform == "win32" else None


def agent_profile_dir() -> Path:
    raw = os.getenv("NIKKI_AGENT_PROFILE_DIR", "").strip()
    if raw:
        return Path(raw)
    from nikki.core.config import BROWSER_PROFILE_DIR

    return BROWSER_PROFILE_DIR.with_name(f"{BROWSER_PROFILE_DIR.name}-agent")


def downloads_dir() -> Path:
    raw = os.getenv("NIKKI_AGENT_DOWNLOADS_DIR", "").strip()
    return Path(raw) if raw else Path.home() / "Downloads" / "NikkiDownloads"


_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+-]*):(?!\d)")


def normalize_url(target: str) -> str:
    t = str(target or "").strip()
    if not t or "://" in t or _SCHEME_RE.match(t):
        return t
    return f"https://{t}"


class AgentBrowser:
    def __init__(
        self,
        *,
        channel: Any = "env",
        headless: Optional[bool] = None,
        profile_dir: Optional[Path] = None,
        downloads: Optional[Path] = None,
        max_tabs: Optional[int] = None,
        resolve_dns: bool = True,
        launcher: Optional[Callable] = None,
    ) -> None:
        self.channel = agent_channel() if channel == "env" else channel
        self.headless = _env_bool("NIKKI_AGENT_HEADLESS") if headless is None else headless
        self.profile_dir = Path(profile_dir) if profile_dir else agent_profile_dir()
        self.downloads = Path(downloads) if downloads else downloads_dir()
        self.max_tabs = max_tabs or _env_int("NIKKI_AGENT_MAX_TABS", 5)
        self.resolve_dns = resolve_dns
        self._launcher = launcher
        self._pw = None
        self._proxy: Optional[EgressProxy] = None
        self.context = None
        self._active = None
        self._gone = False
        self.epoch = 0
        self.last_blocked = ""
        self.notes: list[str] = []

    @property
    def started(self) -> bool:
        return self.context is not None and not self._gone

    async def ensure(self):
        if self.context is not None and not self._gone:
            page = self._active
            if page is None or page.is_closed():
                pages = [p for p in self.context.pages if not p.is_closed()]
                self._active = pages[-1] if pages else await self.context.new_page()
            return self._active
        await self._reset()
        await self._launch()
        return self._active

    async def _launch(self) -> None:
        from playwright.async_api import async_playwright

        self._proxy = EgressProxy(on_block=self._on_block, resolve_dns=self.resolve_dns)
        await self._proxy.start()
        self._pw = await async_playwright().start()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.downloads.mkdir(parents=True, exist_ok=True)
        options: dict[str, Any] = {
            "user_data_dir": str(self.profile_dir),
            "headless": self.headless,
            "viewport": None,
            "accept_downloads": True,
            "downloads_path": str(self.downloads),
            "proxy": {"server": self._proxy.url, "bypass": "<-loopback>"},
        }
        try:
            self.context = await self._open(options, self.channel)
        except Exception:
            if self.channel is None:
                await self._stop_playwright()
                raise
            self.channel = None
            self.context = await self._open(options, None)
        self._gone = False
        self.context.on("close", lambda *_: self._mark_gone())
        self.context.on("page", self._on_page)
        pages = [p for p in self.context.pages if not p.is_closed()]
        self._active = pages[0] if pages else await self.context.new_page()
        self._watch(self._active)

    async def _open(self, options: dict, channel: Optional[str]):
        if self._launcher is not None:
            return await self._launcher(self._pw, options, channel)
        opts = dict(options)
        if channel is not None:
            opts["channel"] = channel
        return await self._pw.chromium.launch_persistent_context(**opts)

    def _mark_gone(self) -> None:
        self._gone = True
        self.epoch += 1

    def _watch(self, page) -> None:
        def on_nav(frame) -> None:
            if frame == page.main_frame:
                self.epoch += 1

        page.on("framenavigated", on_nav)

    async def _on_page(self, page) -> None:
        open_pages = [p for p in self.context.pages if not p.is_closed()]
        if len(open_pages) > self.max_tabs:
            self.notes.append(f"A page tried to open another tab; I closed it (limit {self.max_tabs}).")
            try:
                await page.close()
            except Exception:
                pass
            return
        self._watch(page)
        self._active = page
        self.epoch += 1

    def _on_block(self, host: str, reason: str) -> None:
        self.last_blocked = reason

    async def _stop_playwright(self) -> None:
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
        self._pw = None
        if self._proxy is not None:
            await self._proxy.stop()
        self._proxy = None

    async def _reset(self) -> None:
        ctx, self.context, self._active = self.context, None, None
        if ctx is not None:
            try:
                await ctx.close()
            except Exception:
                pass
        await self._stop_playwright()
        self._gone = False

    async def close(self) -> None:
        await self._reset()

    def page(self):
        if self._active is None or self._active.is_closed():
            raise AgentError("no_page", "No page is open.")
        return self._active

    async def _title(self, page) -> str:
        try:
            return await page.title()
        except Exception:
            return ""

    async def where(self) -> dict:
        page = self.page()
        return {"url": page.url, "title": await self._title(page), "epoch": self.epoch}

    async def open(self, url: str) -> dict:
        target = normalize_url(url)
        ok, reason = net_guard.check(target, allow_blank=False)
        if not ok:
            raise AgentError("blocked_url", reason)
        page = await self.ensure()
        self.last_blocked = ""
        try:
            await page.goto(target, wait_until="domcontentloaded", timeout=_NAV_TIMEOUT_MS)
        except Exception as exc:
            if self.last_blocked:
                raise AgentError("blocked_url", self.last_blocked) from exc
            if self._gone or page.is_closed():
                raise BrowserGone() from exc
            raise AgentError("navigation_failed", f"The page didn't load: {type(exc).__name__}.") from exc
        if self.last_blocked:
            raise AgentError("blocked_url", self.last_blocked)
        return await self.where()

    async def back(self) -> dict:
        page = await self.ensure()
        try:
            await page.go_back(wait_until="domcontentloaded", timeout=_NAV_TIMEOUT_MS)
        except Exception as exc:
            raise AgentError("navigation_failed", f"Couldn't go back: {type(exc).__name__}.") from exc
        return await self.where()

    async def tabs(self) -> list[dict]:
        await self.ensure()
        out = []
        for i, p in enumerate(p for p in self.context.pages if not p.is_closed()):
            out.append({"index": i, "title": await self._title(p), "url": p.url, "active": p is self._active})
        return out

    def _page_at(self, index: int):
        pages = [p for p in self.context.pages if not p.is_closed()]
        if not 0 <= int(index) < len(pages):
            raise AgentError("bad_tab", f"There is no tab {index}.")
        return pages[int(index)]

    async def tab_switch(self, index: int) -> dict:
        await self.ensure()
        page = self._page_at(index)
        self._active = page
        self.epoch += 1
        try:
            await page.bring_to_front()
        except Exception:
            pass
        return await self.where()

    async def tab_close(self, index: int) -> dict:
        await self.ensure()
        page = self._page_at(index)
        await page.close()
        self._active = None
        await self.ensure()
        self.epoch += 1
        return await self.where()

    async def tab_new(self, url: str = "") -> dict:
        await self.ensure()
        if len([p for p in self.context.pages if not p.is_closed()]) >= self.max_tabs:
            raise AgentError("tab_limit", f"{self.max_tabs} tabs are already open.")
        page = await self.context.new_page()
        self._active = page
        if url:
            return await self.open(url)
        return await self.where()

    async def status(self) -> dict:
        if not self.started:
            return {"alive": False, "tabs": 0}
        page = self._active
        return {
            "alive": True,
            "tabs": len([p for p in self.context.pages if not p.is_closed()]),
            "url": page.url if page is not None and not page.is_closed() else "",
            "title": await self._title(page) if page is not None and not page.is_closed() else "",
            "epoch": self.epoch,
            "channel": self.channel or "chromium",
        }

    def take_notes(self) -> list[str]:
        notes, self.notes = self.notes, []
        return notes
