from __future__ import annotations

import time
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlsplit

from nikki.agent import net_guard
from nikki.agent.agent_common import AgentError
from nikki.agent.schemas import ToolOutcome

_ROLES = {
    "btn": "button", "edit": "textbox", "combo": "combobox", "chk": "checkbox", "rad": "radio",
    "item": "listitem", "menu": "menuitem", "grp": "group",
}
_KEYS = {
    "control": "ctrl", "arrowdown": "down", "arrowup": "up", "arrowleft": "left", "arrowright": "right",
    "escape": "esc",
}
_LOAD_S = 12.0
_CHANGE_S = 2.5
_OPEN_S = 15.0
_READ_S = 5.0
_POLL_S = 0.25


def active() -> bool:
    from nikki.agent import drivers

    return drivers.native_selected()


def _address(url: str) -> str:
    return str(url or "").split("#", 1)[0].rstrip("/").lower()


def _site(url: str) -> str:
    parts = (urlsplit(str(url or "")).hostname or "").split(".")
    return ".".join(parts[-3:] if len(parts) > 2 and len(parts[-2]) <= 3 else parts[-2:])


def same_site(a: str, b: str) -> bool:
    return bool(_site(a)) and _site(a) == _site(b)


def same_address(a: str, b: str) -> bool:
    return bool(a) and _address(a) == _address(b)


class OpenBrowser:
    """The browser window the user already has open, worked with real mouse and keyboard input."""

    def __init__(self, driver: Any = None, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._driver_override = driver
        self._clock, self._sleep = clock, sleep
        self._window: dict = {}
        self.page: dict = {}
        self.owns_tab = False

    @property
    def driver(self) -> Any:
        if self._driver_override is not None:
            return self._driver_override
        from nikki.agent.drivers import get_driver

        return get_driver()

    @property
    def url(self) -> str:
        return str(self.page.get("url") or "")

    @property
    def title(self) -> str:
        return str(self.page.get("title") or "")

    def window(self) -> dict:
        if self.owns_tab and self._window:
            return self._window
        self._window = dict(self.driver.find_browser())
        return self._window

    def _pin(self) -> dict:
        win = self.window()
        return {"expected_hwnd": int(win["hwnd"]), "expected_pid": int(win["pid"])}

    def _command(self, command: str, text: str = "") -> dict:
        return self.driver.browser_command(str(self.window()["hwnd"]), command, text, **self._pin())

    def _start(self) -> dict:
        try:
            return self.window()
        except AgentError as exc:
            if exc.code != "target_not_found":
                raise
        from nikki.core import default_browser

        found = default_browser.detect()
        self.driver.open_app(found.name if found else "Microsoft Edge")
        deadline = self._clock() + _OPEN_S
        while True:
            try:
                return self.window()
            except AgentError as exc:
                if exc.code != "target_not_found" or self._clock() >= deadline:
                    raise
            self._sleep(_POLL_S)

    def _look(self) -> dict:
        return dict(self.driver.read_page(int(self.window()["hwnd"])))

    def _settle(self, ready: Callable[[dict], bool], timeout_s: float, *, keep: bool = False) -> dict:
        deadline = self._clock() + timeout_s
        page: dict = {}
        failed: Optional[AgentError] = None
        while True:
            try:
                page = self._look()
                if ready(page):
                    break
            except AgentError as exc:
                if exc.code not in ("pattern_unavailable", "uia_error", "timeout"):
                    raise
                failed = exc
            if self._clock() >= deadline:
                break
            self._sleep(_POLL_S)
        if keep:
            if not page and failed is not None:
                raise failed
            return page
        self.page = page
        return page

    def open(self, url: str) -> dict:
        ok, reason = net_guard.check(url, allow_blank=False)
        if not ok:
            raise AgentError("blocked_url", reason)
        self._start()
        front = self._front()
        before = str(front.get("url") or "")
        reuse = self.owns_tab and self._is_ours(front)
        new_tab_seen = self._command("navigate" if reuse else "new_tab", url).get("verified") is True and not reuse
        self.owns_tab = True
        wanted = net_guard.origin(url)

        def arrived(page: Mapping[str, Any]) -> bool:
            shown = str(page.get("url") or "")
            return same_site(shown, url) and (new_tab_seen or shown != before)

        page = self._settle(
            lambda p: bool(p.get("nodes")) and arrived(p) and (
                same_address(p["url"], url) or net_guard.origin(p["url"]) == wanted),
            _LOAD_S, keep=True,
        )
        if not arrived(page):
            self.owns_tab, self.page = False, {}
            if not net_guard.origin(str(page.get("url") or "")):
                raise AgentError("load_failed", "I asked your browser to open the page, but it didn't load.")
            raise AgentError("not_confirmed", "I opened a tab in your browser, but another page is in front, so I left it alone.")
        self.page = page
        return page

    def _front(self) -> dict:
        try:
            return self._look()
        except AgentError:
            return {}

    def _is_ours(self, page: Mapping[str, Any]) -> bool:
        """Nikki's page, also after the site rewrote its own query string."""
        shown = str(page.get("url") or "")
        if same_address(shown, self.url):
            return True
        a, b = urlsplit(shown), urlsplit(self.url)
        return bool(a.hostname) and (a.hostname, a.path) == (b.hostname, b.path) \
            and bool(self.title) and str(page.get("title") or "") == self.title

    def read(self) -> dict:
        """The page on screen. In a tab Nikki opened, another page in front means the user moved."""
        page = self._settle(lambda p: bool(p), _READ_S, keep=True)
        if self.owns_tab and self.url and net_guard.origin(page.get("url", "")) != net_guard.origin(self.url):
            try:
                self.driver.activate_browser_tab(str(self.window()["hwnd"]), self.title)
                self._sleep(_POLL_S)
                page = self._look()
            except AgentError:
                pass
            if net_guard.origin(page.get("url", "")) != net_guard.origin(self.url):
                raise AgentError("tab_lost", "You're on another tab now, so I stopped. Bring my tab back or ask me again.")
        self.page = page
        return page

    def node(self, ref: str) -> Optional[dict]:
        return next((n for n in self.page.get("nodes") or () if n.get("id") == ref), None)

    def _signature(self, page: Optional[dict] = None) -> tuple:
        page = self.page if page is None else page
        shown = tuple((n.get("role"), n.get("name"), n.get("state")) for n in page.get("nodes") or ())
        return (str(page.get("url") or ""), str(page.get("title") or ""), shown)

    def _after(self, act: Callable[[], dict], timeout_s: float = _CHANGE_S) -> dict:
        before, old = self._signature(), self.url
        result = act()

        self._settle(lambda page: self._signature(page) != before, timeout_s)
        if not self.page or self._signature() != before:
            last: list[tuple] = [()]

            def steady(page: dict) -> bool:
                now = self._signature(page)
                same, last[0] = now == last[0], now
                return same

            self._settle(steady, _LOAD_S if not self.page else _CHANGE_S)
        return {**result, "changed": self._signature() != before, "url_changed": self.url != old}

    def input(self, ref: str, event: str, text: str = "", submit: bool = False) -> dict:
        node = self.node(ref)
        if node is None:
            raise AgentError("stale_ref", "That element is gone; read the page again.")
        return self._after(lambda: self.driver.page_input(node, event, text, submit=submit))

    def history(self, command: str) -> dict:
        return self._after(lambda: self._command(command))

    def scroll(self, direction: str, steps: int = 3) -> dict:
        def act() -> dict:
            win = str(self.window()["hwnd"])
            if direction in ("top", "bottom"):
                return self.driver.hotkey(win, "ctrl+home" if direction == "top" else "ctrl+end", **self._pin())
            left, top, right, bottom = self.page.get("rect") or self._look()["rect"]
            return self.driver.scroll((left + right) // 2, (top + bottom) // 2,
                                      steps if direction == "up" else -steps, win, **self._pin())

        return self._after(act)

    def press(self, key: str) -> dict:
        combo = "+".join(_KEYS.get(part.lower(), part.lower()) for part in key.split("+"))
        return self._after(lambda: self.driver.hotkey(str(self.window()["hwnd"]), combo, **self._pin()))

    def wait_for(self, text: str, timeout_s: float) -> bool:
        wanted = text.casefold()

        def shown(page: Mapping[str, Any]) -> bool:
            names = " ".join(str(n.get("name") or "") for n in page.get("nodes") or ())
            return wanted in f"{page.get('title') or ''} {names}".casefold()

        return shown(self._settle(shown, timeout_s))

    def close_tab(self) -> dict:
        if not self.owns_tab or not self._is_ours(self._front()):
            raise AgentError("not_supported", "I only close tabs I opened.")
        done = self._command("close_tab")
        self.owns_tab, self.page = False, {}
        return done

    def screenshot(self) -> dict:
        return self.driver.screenshot(str(self.window()["hwnd"]), **self._pin())

    def find(self, wanted: str, roles: tuple[str, ...] = ("link", "btn", "tab", "menu", "chk", "rad")) -> Optional[dict]:
        low = " ".join(wanted.split()).casefold()
        nodes = [n for n in self.page.get("nodes") or () if n.get("role") in roles and n.get("name")]
        names = [(n, " ".join(n["name"].split()).casefold()) for n in nodes]
        for matches in (lambda name: name == low, lambda name: name.startswith(low), lambda name: low in name):
            found = next((n for n, name in names if matches(name)), None)
            if found is not None:
                return found
        return None

    def seek(self, wanted: str, screens: int = 8) -> Optional[dict]:
        """Looks for a link or button on screen, then further down the page."""
        for screen in range(screens + 1):
            found = self.find(wanted)
            if found is not None or screen == screens or not self.scroll("down", 6)["changed"]:
                return found
        return None

    def links(self) -> list[dict]:
        return [n for n in self.page.get("nodes") or () if n.get("role") in ("link", "btn") and str(n.get("name") or "").strip()]


def read_text(web: OpenBrowser, max_chars: int, screens: int = 6) -> tuple[str, bool]:
    """The words on Nikki's page, read a screen at a time as a person would. Returns the text and whether more is left."""
    lines: list[str] = []
    seen: set[str] = set()
    web.read()
    for screen in range(screens):
        for node in web.page.get("nodes") or ():
            name = " ".join(str(node.get("name") or "").split())
            if name and not node.get("is_protected") and name not in seen:
                seen.add(name)
                lines.append(name)
        if sum(len(line) + 1 for line in lines) >= max_chars:
            return "\n".join(lines)[:max_chars], True
        if screen == screens - 1:
            return "\n".join(lines), True
        moved = web.scroll("down", 6)["changed"]
        web.read()
        if not moved:
            break
    return "\n".join(lines), False


def search(web: OpenBrowser, query: str) -> dict:
    import os
    from urllib.parse import quote_plus

    from nikki.agent import agent_common as engines
    from nikki.agent import search as web_search
    from nikki.agent.policy import looks_like_human_check
    from nikki.core.permissions import lookup_allowed

    q = str(query or "").strip()
    if not q:
        raise AgentError("empty_query", "Search for what?")
    if not lookup_allowed():
        raise AgentError("permission_denied", "Enable 'Look things up online' in Nikki Hub Settings.")
    cfg = web_search.load_config()
    if cfg.uses_api():
        try:
            return {"url": "", "title": f"{web_search.LABELS[cfg.provider]} results", "query": q,
                    "results": web_search.api_search(q, cfg), "provider": cfg.provider}
        except web_search.SearchError as exc:
            if exc.code != "search_unreachable":
                raise AgentError(exc.code, exc.message) from exc
    own = os.getenv("NIKKI_AGENT_SEARCH_URL", "").strip()
    pages = [own] if own else [engines.DEFAULT_SEARCH_URL, *engines.FALLBACK_SEARCH_URLS]
    failure: Optional[AgentError] = None
    for template in pages:
        address = template.replace("{q}", quote_plus(q))
        try:
            web.open(address)
        except AgentError as exc:
            if exc.code != "load_failed":
                raise
            failure = exc
            continue
        links = [{"href": n["href"], "text": n.get("name") or ""} for n in web.page.get("nodes") or () if n.get("href")]
        results = engines.pick_results(links, address)
        if results:
            return {"url": web.url, "title": web.title, "query": q, "results": results}
        if looks_like_human_check(as_text(web.page)):
            failure = AgentError("human_check", "The search page wants proof that a person is searching. "
                                                "Solve it in your browser, then tell me to carry on.")
    if failure is not None:
        raise failure
    return {"url": web.url, "title": web.title, "query": q, "results": []}


def agent_tool(tool: str, args: Mapping[str, Any]) -> ToolOutcome:
    """Serves research and job search from the user's open browser, one tab at a time."""
    from nikki.agent.agent_common import normalize_url

    if not active():
        return ToolOutcome(False, "Web tasks need Windows for now.", {}, "not_supported")
    web = shared()
    try:
        if tool == "browser_search":
            found = search(web, str(args.get("query") or ""))
            text = "\n".join(f"[{i}] {r['title']} — {r['url']}" for i, r in enumerate(found["results"], 1))
            return ToolOutcome(True, text or f"No results found for '{found['query']}'.", found)
        if tool == "browser_open":
            web.open(normalize_url(str(args.get("url") or "")))
            return ToolOutcome(True, f"{web.title} — {web.url}", {"url": web.url, "title": web.title})
        if tool == "browser_read" and web.owns_tab:
            text, more = read_text(web, int(args.get("max_chars") or 3000))
            note = "\n[more text not shown]" if more else ""
            return ToolOutcome(True, f"{web.title} — {web.url}\n{text}{note}",
                               {"url": web.url, "title": web.title, "text": text, "truncated": more})
    except AgentError as exc:
        return ToolOutcome(False, exc.message, {}, exc.code)
    return ToolOutcome(False, "I can only do that in the browser you have open.", {}, "not_supported")


def describe(node: Mapping[str, Any]) -> dict:
    role = str(node.get("role") or "")
    name = "password or secret field" if node.get("is_protected") else str(node.get("name") or "")
    return {"ref": node.get("id"), "role": _ROLES.get(role, role), "name": name, "is_protected": bool(node.get("is_protected"))}


def as_text(page: Mapping[str, Any]) -> str:
    import json

    lines = [f"Page URL: {page.get('url') or ''}", f"Page Title: {page.get('title') or ''}"]
    for node in page.get("nodes") or ():
        shown = describe(node)
        if node.get("role") == "text":
            lines.append(f"- text: {shown['name']}")
            continue
        state = f" [{node['state']}]" if node.get("state") else ""
        lines.append(f"- {shown['role']} {json.dumps(shown['name'][:160], ensure_ascii=False)} [ref={shown['ref']}]{state}")
    if page.get("truncated"):
        lines.append("[more below; scroll to see it]")
    return "\n".join(lines)


_shared: Optional[OpenBrowser] = None


def shared() -> OpenBrowser:
    global _shared
    if _shared is None:
        _shared = OpenBrowser()
    return _shared


def reset_for_tests() -> None:
    global _shared
    _shared = None
