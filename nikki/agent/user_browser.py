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
from nikki.core.child_env import child_env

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
    "mybrowser_scroll": "browser_press_key",
    "mybrowser_select": "browser_select_option",
    "mybrowser_hover": "browser_hover",
    "mybrowser_wait": "browser_wait_for",
    "mybrowser_screenshot": "browser_take_screenshot",
}
ELEMENT_TOOLS = frozenset({"mybrowser_click", "mybrowser_type", "mybrowser_select", "mybrowser_hover"})
_REF = {"type": "string", "description": "Element ref from the latest mybrowser_snapshot, like e12"}
_SCROLL_KEYS = {"down": "PageDown", "up": "PageUp", "top": "Home", "bottom": "End"}
_CHANGED_TOOLS = frozenset({
    "mybrowser_click", "mybrowser_type", "mybrowser_press", "mybrowser_navigate",
    "mybrowser_back", "mybrowser_select", "mybrowser_hover", "mybrowser_scroll", "mybrowser_tabs",
})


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
    "mybrowser_select": _fn("mybrowser_select", "Choose an option in a drop-down in the user's browser.",
                            {"ref": _REF, "option": {"type": "string"}}, ["ref", "option"]),
    "mybrowser_press": _fn("mybrowser_press", "Press a key or safe key combination in the user's browser.",
                           {"key": {"type": "string"}}, ["key"]),
    "mybrowser_scroll": _fn("mybrowser_scroll", "Scroll the shared tab down, up, top or bottom.",
                            {"direction": {"type": "string", "enum": ["down", "up", "top", "bottom"]},
                             "amount": {"type": "integer"}, "ref": _REF}),
    "mybrowser_hover": _fn("mybrowser_hover", "Hover the pointer over an element in the user's browser.",
                           {"ref": _REF}, ["ref"]),
    "mybrowser_wait": _fn("mybrowser_wait", "Wait for text or a short settle time in the user's browser.",
                          {"text": {"type": "string"}, "selector": {"type": "string"}, "timeout_ms": {"type": "integer"}}),
    "mybrowser_screenshot": _fn("mybrowser_screenshot", "Capture a screenshot of the user's shared browser tab.",
                                {"full_page": {"type": "boolean"}}),
    "mybrowser_tabs": _fn("mybrowser_tabs", "List, select, open, or close tabs in the user's browser.",
                          {"action": {"type": "string", "enum": ["list", "select", "new", "close"]},
                           "index": {"type": "integer"}, "url": {"type": "string"}},
                          ["action"]),
}


def enabled() -> bool:
    return os.getenv("NIKKI_USER_BROWSER", "").strip().lower() == "extension"


def node_ok() -> tuple[bool, str]:
    node = shutil.which("node")
    if node is None:
        return False, "Node.js 20 or newer isn't installed."
    try:
        out = subprocess.run(
            [node, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            env=child_env(nikki_settings=False),
        ).stdout.strip()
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


def _yaml_value(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        try:
            return str(json.loads(text))
        except ValueError:
            return text[1:-1]
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    return text


def _split_item(body: str) -> tuple[str, str]:
    if body.startswith("'"):
        i = 1
        while i < len(body):
            if body[i] == "'":
                if body[i + 1:i + 2] == "'":
                    i += 2
                    continue
                break
            i += 1
        key, rest = _unquote_key(body), body[i + 1:]
    else:
        end = body.find("]", body.find("[ref=")) + 1 if "[ref=" in body else 0
        while end and body[end:].lstrip().startswith("["):
            close = body.find("]", end)
            if close < 0:
                break
            end = close + 1
        key, rest = body[:end], body[end:]
    rest = rest.lstrip()
    return key, rest[1:].strip() if rest.startswith(":") else ""


def read_field(snapshot: str, ref: str) -> Optional[dict]:
    lines = str(snapshot or "").splitlines()
    for at, line in enumerate(lines):
        item = _ITEM.match(line)
        if not item:
            continue
        m = _KEY.match(_unquote_key(item.group("body")))
        if not m or m.group("ref") != ref:
            continue
        indent = len(line) - len(line.lstrip())
        value = _yaml_value(_split_item(item.group("body"))[1])
        texts: list[str] = [value] if value else []
        selected: list[str] = []
        for child in lines[at + 1:]:
            if not child.strip() or len(child) - len(child.lstrip()) <= indent:
                break
            sub = _ITEM.match(child)
            if not sub:
                continue
            body = _unquote_key(sub.group("body"))
            if body.startswith("text:"):
                texts.append(_yaml_value(body[5:]))
            elif body.startswith("option ") and "[selected]" in body:
                name = re.match(r'option\s+("(?:[^"\\]|\\.)*")', body)
                if name:
                    selected.append(_name(name.group(1)))
        return {"role": m.group("role"), "value": " ".join(texts).strip(), "selected": selected}
    return None


def _squash(text: Any) -> str:
    return " ".join(str(text or "").split())


def typed_ok(field: Optional[dict], wanted: str) -> Optional[bool]:
    if field is None:
        return None
    shown, target = _squash(field["value"]), _squash(wanted)
    if shown == target:
        return True
    if not shown:
        return None
    bare = [re.sub(r"[\W_]+", "", s).casefold() for s in (shown, target)]
    return None if bare[0] and bare[0] == bare[1] else False


def selected_ok(field: Optional[dict], wanted: str) -> Optional[bool]:
    if field is None:
        return None
    shown = [_squash(s).casefold() for s in (field["selected"] or [field["value"]]) if _squash(s)]
    return True if _squash(wanted).casefold() in shown else None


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
        self._response = ""

    def handles(self, tool: str) -> bool:
        return tool in TOOLS

    def needs_element(self, tool: str) -> bool:
        return tool in ELEMENT_TOOLS

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]:
        wanted = list(names) if names is not None else list(SCHEMAS)
        return [SCHEMAS[n] for n in wanted if n in SCHEMAS]

    def _raw(self, tool: str, args: dict, *, extra_data: Optional[dict] = None) -> ToolOutcome:
        prev_snap = self.last_snapshot
        prev_url = self.last_url
        res = self._link.call(TOOLS[tool], args)
        text = str(res.get("for_model") or "")
        self._response = text
        data: dict = {}
        if res.get("image_b64"):
            data["image_b64"] = res["image_b64"]
            data["mime_type"] = res.get("mime_type") or "image/jpeg"
        if res.get("ok") and ("[ref=" in text or "Page URL:" in text or "Page Title:" in text):
            self.last_snapshot = text
            meta = page_meta(text)
            self.last_url = meta["url"]
            self.last_title = meta["title"]
            self.has_page = meta["has_page"]
            data.update(meta)
            if tool in _CHANGED_TOOLS:
                url_changed = bool(meta["url"] and prev_url and meta["url"] != prev_url)
                data["url_changed"] = url_changed
                data["changed"] = bool(url_changed or (prev_snap and text != prev_snap))
        if res.get("ok") and extra_data:
            data.update(extra_data)
        if tool == "mybrowser_screenshot" and res.get("ok"):
            if "url" not in data and self.last_url:
                data["url"] = self.last_url
            if "title" not in data and self.last_title:
                data["title"] = self.last_title
            b64 = str(data.get("image_b64") or "")
            if (b64 and b64 in text) or "data:image" in text or len(text) > 500 or not text:
                text = f"Screenshot captured ({self.last_url or 'your browser'})."
        if len(text) > _SNAPSHOT_CAP:
            text = text[:_SNAPSHOT_CAP] + "\n[more not shown]"
        return ToolOutcome(ok=bool(res.get("ok")), for_model=text, data=data, error=res.get("error"))

    def _read_back(self, ref: str, response: str) -> Optional[dict]:
        found = read_field(response, ref)
        if found is not None:
            return found
        res = self._link.call("browser_snapshot", {})
        text = str(res.get("for_model") or "")
        if not res.get("ok") or "[ref=" not in text:
            return None
        self.last_snapshot = text
        return read_field(text, ref)

    def _raw_checked(self, tool: str, call_args: dict, ref: str, check: Any, wanted: str, extra: dict) -> ToolOutcome:
        self._response = ""
        out = self._raw(tool, call_args, extra_data=extra)
        if not out.ok:
            return out
        try:
            verified = check(self._read_back(ref, self._response), wanted)
        except Exception:
            verified = None
        if verified is not None:
            out.data["verified"] = verified
        return out

    def snapshot(self) -> ToolOutcome:
        out = self._raw("mybrowser_snapshot", {})
        if out.ok and self.last_snapshot:
            out.data.setdefault("refs", list(parse_refs(self.last_snapshot).values()))
        return out

    def screenshot(self, full_page: bool = False) -> ToolOutcome:
        return self.call(AgentAction("user_browser", "mybrowser_screenshot", {"full_page": bool(full_page)}))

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
        from nikki.agent.browser_session import is_allowed_key, normalize_url

        args = dict(action.args or {})
        tool = action.tool
        if tool not in TOOLS:
            return ToolOutcome(ok=False, for_model=f"'{tool}' isn't a tool for your browser.", error="unknown_tool")
        if tool in ELEMENT_TOOLS:
            found = parse_refs(self.last_snapshot).get(str(args.get("ref") or ""))
            if found is None:
                return ToolOutcome(ok=False, for_model="That element is gone; take a new snapshot.", error="stale_ref")
            call_args: dict[str, Any] = {"target": found["ref"], "element": f'{found["role"]} "{found["name"]}"'}
            if tool == "mybrowser_type":
                wanted = str(args.get("text") or "")
                call_args.update(text=wanted, submit=False)
                return self._raw_checked(tool, call_args, found["ref"], typed_ok, wanted, {})
            if tool == "mybrowser_select":
                wanted = str(args.get("option") or "").strip()
                if not wanted:
                    return ToolOutcome(ok=False, for_model="Which option should I choose?", error="bad_args")
                call_args["values"] = [wanted]
                return self._raw_checked(
                    tool, call_args, found["ref"], selected_ok, wanted,
                    {"field": found["name"] or found["ref"], "selected": wanted},
                )
            return self._raw(tool, call_args)
        if tool == "mybrowser_navigate":
            target = normalize_url(str(args.get("url") or ""))
            ok, reason = net_guard.check(target, allow_blank=False)
            if not ok:
                return ToolOutcome(ok=False, for_model=reason, error="blocked_url")
            return self._raw(tool, {"url": target})
        if tool == "mybrowser_press":
            key = str(args.get("key") or "").strip()
            if not is_allowed_key(key):
                return ToolOutcome(ok=False, for_model=f"I only press safe keys in your browser, not '{key}'.",
                                   error="key_not_allowed")
            return self._raw(tool, {"key": "Space" if key == "Space" else key})
        if tool == "mybrowser_scroll":
            direction = str(args.get("direction") or "down").strip().lower()
            if direction not in _SCROLL_KEYS:
                return ToolOutcome(ok=False, for_model=f"Scroll direction must be down, up, top or bottom, not '{direction}'.",
                                   error="bad_direction")
            if args.get("ref") and parse_refs(self.last_snapshot).get(str(args.get("ref") or "")) is None:
                return ToolOutcome(ok=False, for_model="That element is gone; take a new snapshot.", error="stale_ref")
            try:
                px = max(50, min(int(args.get("amount") if args.get("amount") is not None else 500), 5000))
            except (TypeError, ValueError):
                px = 500
            steps = max(1, min(round(px / 600), 5)) if direction in ("down", "up") else 1
            key = _SCROLL_KEYS[direction]
            out = ToolOutcome(ok=False, for_model="Scroll failed.", error="scroll_failed")
            for _ in range(steps):
                out = self._raw(tool, {"key": key}, extra_data={"direction": direction})
                if not out.ok:
                    break
            return out
        if tool == "mybrowser_wait":
            sel = str(args.get("selector") or "").strip()
            txt = str(args.get("text") or "").strip()
            if len(sel) > 200 or len(txt) > 200:
                return ToolOutcome(ok=False, for_model="Wait target is too long.", error="bad_wait")
            try:
                timeout = max(200, min(int(args.get("timeout_ms") if args.get("timeout_ms") is not None else 5000), 15_000))
            except (TypeError, ValueError):
                timeout = 5000
            if txt:
                return self._raw(tool, {"text": txt}, extra_data={"matched": True, "waited_for": txt})
            seconds = round(timeout / 1000.0, 2)
            return self._raw(tool, {"time": seconds}, extra_data={"waited_s": seconds, "waited_for": sel or "page"})
        if tool == "mybrowser_screenshot":
            return self._raw(tool, {"type": "jpeg", "fullPage": bool(args.get("full_page", False))})
        if tool == "mybrowser_tabs":
            act = str(args.get("action") or "list").strip().lower()
            if act == "list":
                return self._raw(tool, {"action": "list"})
            if act == "select":
                return self._raw(tool, {"action": "select", "index": int(args.get("index") or 0)})
            if act == "close":
                close_args: dict[str, Any] = {"action": "close"}
                if args.get("index") is not None:
                    close_args["index"] = int(args["index"])
                return self._raw(tool, close_args)
            if act == "new":
                raw_url = str(args.get("url") or "").strip()
                target = ""
                if raw_url:
                    target = normalize_url(raw_url)
                    ok, reason = net_guard.check(target, allow_blank=False)
                    if not ok:
                        return ToolOutcome(ok=False, for_model=reason, error="blocked_url")
                out = self._raw(tool, {"action": "new"})
                if out.ok and target:
                    return self._raw("mybrowser_navigate", {"url": target})
                return out
            return ToolOutcome(ok=False, for_model=f"'{act}' isn't a tab action I know.", error="bad_action")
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
