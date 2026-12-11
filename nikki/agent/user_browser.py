"""Nikki in the user's own Chrome or Edge, through Microsoft's Playwright MCP
server in extension mode (C6, docs/NIKKI_COMPUTER_CONTROL_V1_REVIEW.md).

Off unless NIKKI_USER_BROWSER=extension. The user installs the Playwright
extension and picks the tab to share; Nikki never attaches to a browser on
its own and never opens a debugging port. Every click, typed text and Enter
asks first, because this browser holds the user's real logins. Tools are
named mybrowser_* so they never mix with Nikki's own browser_* tools."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Any, Iterable, Optional

from nikki.agent import net_guard
from nikki.agent.schemas import AgentAction, ToolOutcome

PACKAGE = "@playwright/mcp@0.0.86"
_ITEM = re.compile(r"^\s*-\s+(?P<body>.+)$")
_KEY = re.compile(r'^(?P<role>[\w-]+)(?:\s+(?P<name>"(?:[^"\\]|\\.)*"|/.*?/(?=\s\[|$)))?.*?\[ref=(?P<ref>[^\]\s]+)\]')
_PAGE_URL = re.compile(r"Page URL:\s*(\S+)")
_PAGE_TITLE = re.compile(r"Page Title:\s*(.+?)\s*$", re.MULTILINE)
_ERROR = re.compile(r"^(?:###\s*)?Error\b", re.IGNORECASE | re.MULTILINE)
_OWN_BROWSER = re.compile(
    r"\b(?:my|the user'?s|in my|on my)\s+(?:own\s+)?(?:browser|chrome|edge|tab|tabs|open tab)\b|\bthis tab\b|\bmy current tab\b",
    re.IGNORECASE,
)
_SNAPSHOT_CAP = 6000

TOOLS = {
    "mybrowser_snapshot": "browser_snapshot",
    "mybrowser_navigate": "browser_navigate",
    "mybrowser_back": "browser_navigate_back",
    "mybrowser_click": "browser_click",
    "mybrowser_type": "browser_type",
    "mybrowser_press": "browser_press_key",
    "mybrowser_tabs": "browser_tabs",
}
ELEMENT_TOOLS = frozenset({"mybrowser_click", "mybrowser_type"})
_REF = {"type": "string", "description": "Element ref from the latest mybrowser_snapshot, like e12"}


def _fn(name: str, description: str, properties: Optional[dict] = None, required: Iterable[str] = ()) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties or {}, "required": list(required)}}}


SCHEMAS = {
    "mybrowser_snapshot": _fn("mybrowser_snapshot", "Read the tab the user shared in their own browser, with element refs."),
    "mybrowser_navigate": _fn("mybrowser_navigate", "Open a web address in the user's shared tab.",
                              {"url": {"type": "string"}}, ["url"]),
    "mybrowser_back": _fn("mybrowser_back", "Go back one page in the user's shared tab."),
    "mybrowser_click": _fn("mybrowser_click", "Click an element in the user's browser. The user is asked first.",
                           {"ref": _REF}, ["ref"]),
    "mybrowser_type": _fn("mybrowser_type", "Type text into a field in the user's browser. The user is asked first.",
                          {"ref": _REF, "text": {"type": "string"}}, ["ref", "text"]),
    "mybrowser_press": _fn("mybrowser_press", "Press one key (Enter, Tab, Escape, arrows) in the user's browser.",
                           {"key": {"type": "string"}}, ["key"]),
    "mybrowser_tabs": _fn("mybrowser_tabs", "List the tabs, or select one by index, in the user's browser.",
                          {"action": {"type": "string", "enum": ["list", "select"]}, "index": {"type": "integer"}},
                          ["action"]),
}


def enabled() -> bool:
    return os.getenv("NIKKI_USER_BROWSER", "").strip().lower() == "extension"


def node_ok() -> tuple[bool, str]:
    node = shutil.which("node")
    if node is None:
        return False, "Node.js 20 or newer isn't installed."
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False, "Node.js didn't answer."
    try:
        major = int(out.lstrip("v").split(".")[0])
    except ValueError:
        return False, f"Couldn't read the Node.js version ({out})."
    if major < 20:
        return False, f"Node.js {out} is too old; the extension bridge needs 20 or newer."
    return True, out


def mentions_own_browser(goal: str) -> bool:
    return bool(_OWN_BROWSER.search(str(goal or "")))


def parse_refs(snapshot: str) -> dict[str, dict]:
    refs: dict[str, dict] = {}
    for line in str(snapshot or "").splitlines():
        item = _ITEM.match(line)
        if not item:
            continue
        m = _KEY.match(_unquote_key(item.group("body")))
        if not m:
            continue
        refs[m.group("ref")] = {"ref": m.group("ref"), "role": m.group("role"), "name": _name(m.group("name"))}
    return refs


def _unquote_key(body: str) -> str:
    if not body.startswith("'"):
        return body
    out, i = [], 1
    while i < len(body):
        if body[i] == "'":
            if body[i + 1:i + 2] == "'":
                out.append("'")
                i += 2
                continue
            break
        out.append(body[i])
        i += 1
    return "".join(out)


def _name(raw: Optional[str]) -> str:
    if not raw:
        return ""
    if raw.startswith('"'):
        try:
            return str(json.loads(raw))
        except ValueError:
            return raw.strip('"')
    return raw


def page_url(snapshot: str) -> str:
    m = _PAGE_URL.search(str(snapshot or ""))
    return m.group(1) if m else ""


def page_title(snapshot: str) -> str:
    m = _PAGE_TITLE.search(str(snapshot or ""))
    return m.group(1).strip() if m else ""


def page_meta(snapshot: str) -> dict:
    text = str(snapshot or "")
    url = page_url(text)
    title = page_title(text)
    return {
        "url": url,
        "title": title,
        "has_page": bool(url or title or "[ref=" in text),
    }


def default_config(env: Optional[dict] = None) -> Any:
    from nikki.core.mcp.server_config import MCPServerConfig

    npx = shutil.which("npx") or "npx"
    package = os.getenv("NIKKI_USER_BROWSER_MCP", "").strip() or PACKAGE
    return MCPServerConfig(name="user_browser", command=npx, args=["-y", package, "--extension"],
                           env=env, startup_timeout_s=60.0, restart_limit=2)


class _TextLink:
    def __init__(self) -> None:
        from nikki.agent.mcp_link import AgentServerLink

        self._link = AgentServerLink(default_config())

    @property
    def status(self) -> str:
        return self._link.status

    def call(self, tool: str, arguments: dict, timeout_s: float = 150.0) -> dict:
        import asyncio

        loop = self._link._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(self._link._conn.call_tool(tool, dict(arguments)), loop)
        try:
            text = str(fut.result(timeout=timeout_s))
        except Exception as exc:
            fut.cancel()
            return {"ok": False, "error": "user_browser_down",
                    "for_model": f"Your browser isn't connected ({type(exc).__name__}). "
                                 "Check that the Playwright extension is on and a tab is shared."}
        if _ERROR.search(text[:400]):
            return {"ok": False, "error": "user_browser_error", "for_model": text[:800]}
        return {"ok": True, "for_model": text}

    def close(self) -> None:
        self._link.close()


class UserBrowserAdapter:
    name = "user_browser"
    element_tools = ELEMENT_TOOLS

    def __init__(self, link: Any = None) -> None:
        self._link = link if link is not None else _TextLink()
        self.last_snapshot = ""
        self.last_url = ""
        self.last_title = ""
        self.has_page = False

    def handles(self, tool: str) -> bool:
        return tool in TOOLS

    def needs_element(self, tool: str) -> bool:
        return tool in ELEMENT_TOOLS

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]:
        wanted = list(names) if names is not None else list(SCHEMAS)
        return [SCHEMAS[n] for n in wanted if n in SCHEMAS]

    def _raw(self, tool: str, args: dict) -> ToolOutcome:
        prev_snap = self.last_snapshot
        prev_url = self.last_url
        res = self._link.call(TOOLS[tool], args)
        text = str(res.get("for_model") or "")
        data: dict = {}
        if res.get("ok") and ("[ref=" in text or "Page URL:" in text or "Page Title:" in text):
            self.last_snapshot = text
            meta = page_meta(text)
            self.last_url = meta["url"]
            self.last_title = meta["title"]
            self.has_page = meta["has_page"]
            data.update(meta)
            if tool in ("mybrowser_click", "mybrowser_type", "mybrowser_press", "mybrowser_navigate", "mybrowser_back"):
                url_changed = bool(meta["url"] and prev_url and meta["url"] != prev_url)
                data["url_changed"] = url_changed
                data["changed"] = bool(url_changed or (prev_snap and text != prev_snap))
        if len(text) > _SNAPSHOT_CAP:
            text = text[:_SNAPSHOT_CAP] + "\n[more not shown]"
        return ToolOutcome(ok=bool(res.get("ok")), for_model=text, data=data, error=res.get("error"))

    def snapshot(self) -> ToolOutcome:
        out = self._raw("mybrowser_snapshot", {})
        if out.ok and self.last_snapshot:
            out.data.setdefault("refs", list(parse_refs(self.last_snapshot).values()))
        return out

    def inspect(self, ref: str) -> tuple[Optional[dict], ToolOutcome]:
        snap = self.snapshot()
        if not snap.ok:
            return None, snap
        found = parse_refs(self.last_snapshot).get(str(ref or ""))
        if found is None:
            return None, ToolOutcome(ok=False, for_model=f"There is no element {ref} on the page any more. "
                                     "Take a new mybrowser_snapshot.", error="stale_ref")
        url = page_url(self.last_snapshot)
        info = {**found, "url": url, "origin": net_guard.origin(url), "secret_form": False}
        return info, ToolOutcome(ok=True, for_model=f"{ref}: {found['role']} \"{found['name']}\"", data=info)

    def call(self, action: AgentAction) -> ToolOutcome:
        args = dict(action.args or {})
        tool = action.tool
        if tool not in TOOLS:
            return ToolOutcome(ok=False, for_model=f"'{tool}' isn't a tool for your browser.", error="unknown_tool")
        if tool in ELEMENT_TOOLS:
            found = parse_refs(self.last_snapshot).get(str(args.get("ref") or ""))
            if found is None:
                return ToolOutcome(ok=False, for_model="That element is gone; take a new snapshot.", error="stale_ref")
            call_args = {"target": found["ref"], "element": f'{found["role"]} "{found["name"]}"'}
            if tool == "mybrowser_type":
                call_args.update(text=str(args.get("text") or ""), submit=False)
            return self._raw(tool, call_args)
        if tool == "mybrowser_navigate":
            return self._raw(tool, {"url": str(args.get("url") or "")})
        if tool == "mybrowser_press":
            return self._raw(tool, {"key": str(args.get("key") or "")})
        if tool == "mybrowser_tabs":
            out = {"action": "select" if args.get("action") == "select" else "list"}
            if out["action"] == "select":
                out["index"] = int(args.get("index") or 0)
            return self._raw(tool, out)
        return self._raw(tool, {})

    def context(self) -> dict:
        return {
            "alive": getattr(self._link, "status", "") == "connected",
            "url": self.last_url,
            "title": self.last_title,
            "has_page": self.has_page,
        }

    def close(self) -> None:
        close = getattr(self._link, "close", None)
        if close is not None:
            close()
