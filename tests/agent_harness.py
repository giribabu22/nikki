"""Serves tests/fixtures/agent_site through a stand-in for the Rust engine, so
web tests drive the real open-browser code without a browser, the network or
the desktop."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urljoin, urlsplit

from nikki.agent import drivers, open_browser

SITE = Path(__file__).parent / "fixtures" / "agent_site"
BASE = "https://shop.example.test"
_ROLES = {"a": "link", "button": "btn", "input": "edit", "select": "combo"}
_SKIPPED = ("script", "style", "title")


class _Page(HTMLParser):
    def __init__(self, url: str) -> None:
        super().__init__()
        self.url, self.title, self.nodes, self.open = url, "", [], []

    def handle_starttag(self, tag, attrs):
        given = dict(attrs)
        node = {"id": f"e{len(self.nodes) + 1}", "role": _ROLES.get(tag, "text"), "name": "", "rect": [0, 0, 9, 9]}
        if given.get("href"):
            node["href"] = urljoin(self.url, given["href"])
        if tag == "input":
            secret = given.get("type") == "password"
            node.update(name="[protected]" if secret else given.get("aria-label") or given.get("name") or "", is_protected=secret)
        self.nodes.append(node)
        if tag != "input":
            self.open.append((tag, node))

    def handle_endtag(self, tag):
        while self.open and self.open.pop()[0] != tag:
            pass

    def handle_data(self, data):
        text = " ".join(data.split())
        if not text or not self.open:
            return
        tag, node = self.open[-1]
        if tag == "title":
            self.title = text
        elif tag not in _SKIPPED:
            node["name"] = f"{node['name']} {text}".strip()


def parse(url: str) -> dict:
    parts = urlsplit(url)
    file = SITE / (parts.path.lstrip("/") or "index.html")
    if not parts.hostname.endswith(".example.test") or not file.is_file():
        return {"url": url, "title": "Not found", "nodes": [{"id": "e1", "role": "text", "name": "not found", "rect": [0, 0, 9, 9]}]}
    html = file.read_text(encoding="utf-8")
    page = _Page(url)
    page.feed(html)
    plan = re.search(rf"{parts.hostname.split('.')[0]}: '([^']+)'", html)
    if plan:
        page.title = f"{parts.hostname.split('.')[0].title()} pricing"
        page.nodes.append({"id": f"e{len(page.nodes) + 1}", "role": "text", "name": plan.group(1), "rect": [0, 0, 9, 9]})
    return {"url": url, "title": page.title, "nodes": [n for n in page.nodes if n["name"]]}


class SiteDriver:
    name = "rust"
    platform = "Windows"
    available = True

    def __init__(self) -> None:
        self.actions: list[tuple] = []
        self.page = {"url": "https://mail.example.org/inbox", "title": "Inbox",
                     "nodes": [{"id": "e1", "role": "text", "name": "Private mail", "rect": [0, 0, 9, 9]}]}

    def find_browser(self, browser=""):
        return {"hwnd": 11, "pid": 110, "title": f"{self.page['title']} - Browser", "process_name": "chrome.exe", "is_minimized": False}

    def list_windows(self, limit=50):
        return {"windows": [self.find_browser()], "count": 1}

    def browser_command(self, window, command, text="", *, expected_hwnd, expected_pid):
        self.actions.append((command, text))
        if text:
            self.page = parse(text)
        return {"sent": True, "verified": True}

    def read_page(self, hwnd, max_nodes=120):
        return {**self.page, "rect": [0, 0, 100, 100], "truncated": False}

    def page_input(self, node, event, text="", *, submit=False):
        self.actions.append((event, node["name"], text))
        if event == "click" and node.get("href"):
            self.page = parse(node["href"])
        return {"sent": True, "verified": True if event == "type" else None}

    def scroll(self, x, y, clicks, window="", **pin):
        return {"sent": True, "verified": None}

    def hotkey(self, window, keys, **pin):
        self.actions.append(("hotkey", keys))
        return {"sent": True, "verified": None}

    def activate_browser_tab(self, window, query):
        return {"activated": True}


def open_site(monkeypatch) -> SimpleNamespace:
    driver, now = SiteDriver(), [0.0]
    session = open_browser.OpenBrowser(driver, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(open_browser, "_shared", session)
    monkeypatch.setattr(open_browser, "active", lambda: True)
    drivers.set_driver(driver)

    def search_at(path: str) -> None:
        monkeypatch.setenv("NIKKI_AGENT_SEARCH_URL", f"{BASE}/{path}?q={{q}}")

    search_at("search.html")
    return SimpleNamespace(driver=driver, browser=session, search_at=search_at)
