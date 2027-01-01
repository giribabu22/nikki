"""Nikki in the browser window the user has open, read and worked through
`RustControlDriver` (`nikki-ctl`) with real mouse and keyboard input, in a tab
Nikki opens. `window_guard` blocks private windows and password managers, and
`ApprovalBroker` asks before clicks and typing."""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from nikki.agent import net_guard
from nikki.agent.schemas import AgentAction, ToolOutcome

_OWN_BROWSER = re.compile(
    r"\b(?:my|the user'?s|in my|on my)\s+(?:own\s+)?(?:browser|chrome|edge|tab|tabs|open tab)\b|\bthis tab\b|\bmy current tab\b",
    re.IGNORECASE,
)
_CURRENT_PAGE = re.compile(
    r"\b(?:this|the current|the open|current(?:ly)? open)\s+(?:web\s?page|page|site|website|article|tab)\b",
    re.IGNORECASE,
)
_SNAPSHOT_CAP = 6000
_MAX_TAB_QUERY_LEN = 120
_TAB_ACTIONS = frozenset({"list", "select"})

TOOLS = frozenset({
    "mybrowser_snapshot", "mybrowser_navigate", "mybrowser_back", "mybrowser_click", "mybrowser_type", "mybrowser_press",
    "mybrowser_tabs", "mybrowser_scroll", "mybrowser_select", "mybrowser_hover", "mybrowser_wait", "mybrowser_screenshot",
})
ELEMENT_TOOLS = frozenset({"mybrowser_click", "mybrowser_type", "mybrowser_select", "mybrowser_hover"})
_REF = {"type": "string", "description": "Element ref from the latest mybrowser_snapshot, like e12"}
_SCROLL_KEYS = {"down": "PageDown", "up": "PageUp", "top": "Home", "bottom": "End"}


def _fn(name: str, description: str, properties: Optional[dict] = None, required: Iterable[str] = ()) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties or {}, "required": list(required)}}}


SCHEMAS = {
    "mybrowser_snapshot": _fn("mybrowser_snapshot", "Read the page in the user's browser, with element refs."),
    "mybrowser_navigate": _fn("mybrowser_navigate", "Open a web address in the user's browser.",
                              {"url": {"type": "string"}}, ["url"]),
    "mybrowser_back": _fn("mybrowser_back", "Go back one page in the user's browser."),
    "mybrowser_click": _fn("mybrowser_click", "Click an element in the user's browser. The user is asked first.",
                           {"ref": _REF}, ["ref"]),
    "mybrowser_type": _fn("mybrowser_type", "Type text into a field in the user's browser. The user is asked first.",
                          {"ref": _REF, "text": {"type": "string"}}, ["ref", "text"]),
    "mybrowser_select": _fn("mybrowser_select", "Choose an option in a drop-down in the user's browser.",
                            {"ref": _REF, "option": {"type": "string"}}, ["ref", "option"]),
    "mybrowser_press": _fn("mybrowser_press", "Press a key or safe key combination in the user's browser.",
                           {"key": {"type": "string"}}, ["key"]),
    "mybrowser_scroll": _fn("mybrowser_scroll", "Scroll the page down, up, top or bottom.",
                            {"direction": {"type": "string", "enum": ["down", "up", "top", "bottom"]},
                             "amount": {"type": "integer"}, "ref": _REF}),
    "mybrowser_hover": _fn("mybrowser_hover", "Hover the pointer over an element in the user's browser.",
                           {"ref": _REF}, ["ref"]),
    "mybrowser_wait": _fn("mybrowser_wait", "Wait for text or a short settle time in the user's browser.",
                          {"text": {"type": "string"}, "selector": {"type": "string"}, "timeout_ms": {"type": "integer"}}),
    "mybrowser_screenshot": _fn("mybrowser_screenshot", "Capture a screenshot of the user's browser.",
                                {"full_page": {"type": "boolean"}}),
    "mybrowser_tabs": _fn("mybrowser_tabs", "List, select, open, or close tabs in the user's browser.",
                          {"action": {"type": "string", "enum": ["list", "select", "new", "close"]},
                           "index": {"type": "integer"}, "url": {"type": "string"},
                           "window": {"type": "string"}, "query": {"type": "string"}},
                          ["action"]),
}


def _has_control_chars(text: str) -> bool:
    return any(ord(c) <= 0x1F or 0x7F <= ord(c) <= 0x9F for c in text)


def _validate_tab_query(raw: Any) -> tuple[Optional[str], Optional[str]]:
    if not isinstance(raw, str):
        return None, "Tab query must be a non-empty string."
    if _has_control_chars(raw):
        return None, "Tab query must not contain control characters."
    trimmed = raw.strip()
    if not (1 <= len(trimmed) <= _MAX_TAB_QUERY_LEN):
        return None, f"Tab query length must be between 1 and {_MAX_TAB_QUERY_LEN} characters."
    return trimmed, None


def _mask_tab_title(title: Any) -> str:
    from nikki.agent.approvals import mask_value

    return mask_value(str(title or "")[:_MAX_TAB_QUERY_LEN], "tab_title")


def mentions_current_page(goal: str) -> bool:
    return mentions_own_browser(goal) or bool(_CURRENT_PAGE.search(str(goal or "")))


def mentions_own_browser(goal: str) -> bool:
    return bool(_OWN_BROWSER.search(str(goal or "")))


class UserBrowserAdapter:
    name = "user_browser"
    element_tools = ELEMENT_TOOLS

    def __init__(self, *, driver: Any = None, bridge: Any = None) -> None:
        from nikki.agent.open_browser import OpenBrowser

        self._driver = driver
        self._bridge = bridge
        self.browser = OpenBrowser(driver)
        self.use_current_tab = False
        self.last_snapshot = ""
        self.last_url = ""
        self.last_title = ""
        self.has_page = False

    def _active_bridge(self) -> Any:
        if self._bridge is not None:
            return self._bridge if getattr(self._bridge, "connected", True) else None
        from nikki.agent import browser_bridge

        return browser_bridge.connected_bridge()

    def _get_driver(self) -> Any:
        if self._driver is not None:
            return self._driver
        from nikki.agent.drivers import get_driver

        return get_driver()

    def _require_rust_driver(self) -> tuple[Any, Optional[ToolOutcome]]:
        driver = self._get_driver()
        if getattr(driver, "name", "") != "rust":
            return None, ToolOutcome(ok=False, for_model="Working in your browser needs Windows for now.", data={},
                                     error="not_supported")
        if not getattr(driver, "available", True):
            return None, ToolOutcome(ok=False, for_model="The Rust engine (nikki-ctl.exe) is missing. Reinstall Nikki, or "
                                     "build it with 'cargo build --release -p nikki-ctl' in the native folder.",
                                     data={}, error="sidecar_missing")
        return driver, None

    def windows_in_reach(self, action: AgentAction) -> list[Any]:
        from nikki.agent import window_guard

        window = str((action.args or {}).get("window") or "").strip()
        driver, _missing = self._require_rust_driver()
        if not window and (action.tool != "mybrowser_tabs" or str((action.args or {}).get("action") or "list") in ("new", "close")):
            try:
                return [self.browser.window()] if driver is not None else []
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.user_browser:139", _nikki_exc)
                return []
        if not window:
            return [window_guard.foreground_window()]
        listed = (driver.list_windows() or {}).get("windows") or () if driver is not None else ()
        return [win for win in listed if isinstance(win, dict) and window_guard.matches(win, window)]

    def _check_window_guard(self, action: AgentAction) -> Optional[ToolOutcome]:
        from nikki.agent import window_guard

        window = str((action.args or {}).get("window") or "").strip()
        status = window_guard.first_blocked([window] if window else [], self.windows_in_reach(action))
        if status is None:
            return None
        missing = status.category == window_guard.NOT_FOUND
        return ToolOutcome(ok=False, for_model=status.reason, data={}, error="no_window" if missing else "blocked_window")

    def _call_bridge(self, bridge: Any, action: AgentAction, tool: str, args: dict, act: str) -> ToolOutcome:
        from nikki.agent import browser_bridge, open_browser
        from nikki.agent.agent_common import AgentError, normalize_url
        from nikki.agent.gateway import active_approval_for

        try:
            if tool == "mybrowser_tabs" and act == "list":
                res = bridge.call("list_tabs", {})
                raw_tabs = list(res.get("tabs") or [])
                safe_tabs = [
                    {
                        "id": t.get("id"),
                        "title": _mask_tab_title(t.get("title")),
                        "url": browser_bridge.strip_url(str(t.get("url") or "")) if not t.get("blocked") else "",
                        "is_selected": bool(t.get("is_selected")),
                        "blocked": bool(t.get("blocked")),
                    }
                    for t in raw_tabs
                    if isinstance(t, dict)
                ]
                summary = (
                    "No browser tabs found."
                    if not safe_tabs
                    else f"Open browser tabs ({len(safe_tabs)}):\n" + "\n".join(
                        f"- {'[active] ' if t['is_selected'] else ''}{t['title']}" for t in safe_tabs[:25]
                    )
                )
                return ToolOutcome(ok=True, for_model=summary, data={
                    "count": len(safe_tabs), "tabs": safe_tabs, "mode": "extension",
                })
            if tool == "mybrowser_tabs" and act == "select":
                raw_query = args.get("query") if "query" in args and args.get("query") is not None else args.get("title")
                clean_q, err_msg = _validate_tab_query(raw_query)
                if err_msg is not None or clean_q is None:
                    return ToolOutcome(ok=False, for_model=err_msg or "Invalid tab query.", data={}, error="invalid_args")
                res = bridge.call("select_tab", {"query": clean_q})
                tab = dict(res.get("tab") or {})
                safe_tab = {
                    "id": tab.get("id"),
                    "title": _mask_tab_title(tab.get("title") or clean_q),
                    "is_selected": bool(tab.get("is_selected", True)),
                }
                return ToolOutcome(ok=bool(res.get("activated", True)),
                                   for_model=f"Switched to tab '{safe_tab['title']}'.",
                                   data={"activated": bool(res.get("activated", True)), "tab": safe_tab, "mode": "extension"})
            if tool == "mybrowser_navigate" or (tool == "mybrowser_tabs" and act == "new"):
                raw = str(args.get("url") or "").strip()
                if not raw:
                    return ToolOutcome(ok=False, for_model="Which web address should I open?", error="bad_args")
                url = normalize_url(raw)
                blocked, reason = browser_bridge.is_blocked_page(url)
                if blocked:
                    return ToolOutcome(ok=False, for_model=f"Blocked page ({reason}).", data={}, error="blocked_url")
                bridge_op = "new_tab" if (tool == "mybrowser_tabs" or not self.browser.owns_tab) else "navigate"
                bridge.call(bridge_op, {"url": url})
                self.browser.owns_tab = True
                snap = bridge.call("snapshot", {})
                if snap.get("blocked"):
                    return ToolOutcome(ok=False, for_model=f"Blocked page ({snap.get('reason') or 'sensitive'}).",
                                       data={}, error="blocked_window")
                self.browser.page = dict(snap)
                return self._page_result(mode="extension")
            if tool == "mybrowser_tabs" and act == "close":
                bridge.call("close_tab", {})
                self.browser.owns_tab, self.browser.page = False, {}
                return ToolOutcome(ok=True, for_model="Closed the tab I opened.", data={"closed": True, "mode": "extension"})
            if tool == "mybrowser_snapshot":
                snap = bridge.call("snapshot", {})
                if snap.get("blocked"):
                    return ToolOutcome(ok=False, for_model=f"Blocked page ({snap.get('reason') or 'sensitive'}).",
                                       data={}, error="blocked_window")
                self.browser.page = dict(snap)
                return self._page_result(
                    mode="extension",
                    refs=[{**open_browser.describe(n),
                           "is_submit": bool(n.get("is_submit")),
                           "is_risky": bool(n.get("is_risky")),
                           "in_shadow_dom": bool(n.get("in_shadow_dom"))}
                          for n in self.browser.page.get("nodes") or ()],
                )
            if tool == "mybrowser_back":
                bridge.call("back", {})
                snap = bridge.call("snapshot", {})
                self.browser.page = dict(snap)
                return self._page_result(mode="extension", changed=True)
            if tool == "mybrowser_scroll":
                direction = str(args.get("direction") or "down").strip().lower()
                if direction not in _SCROLL_KEYS:
                    return ToolOutcome(ok=False, for_model=f"Scroll direction must be down, up, top or bottom, not '{direction}'.",
                                       error="bad_direction")
                amount = int(args.get("amount")) if isinstance(args.get("amount"), int) else 500
                bridge.call("scroll", {"direction": direction, "amount": amount})
                snap = bridge.call("snapshot", {})
                self.browser.page = dict(snap)
                return self._page_result(mode="extension", changed=True, direction=direction)
            if tool in ELEMENT_TOOLS:
                ref = str(args.get("ref") or "")
                node = self.browser.node(ref)
                if node is None:
                    return ToolOutcome(ok=False, for_model="That element is gone; read the page again.", error="stale_ref")
                event = {"mybrowser_click": "click", "mybrowser_hover": "hover", "mybrowser_type": "type", "mybrowser_select": "choose"}[tool]
                if event in ("type", "choose") and node.get("is_protected"):
                    return ToolOutcome(ok=False, for_model="Refused to modify protected credential field.", error="protected_field")
                text = str(args.get("text") or "") if event == "type" else str(args.get("option") or "").strip() if event == "choose" else ""
                if event == "choose" and not text:
                    return ToolOutcome(ok=False, for_model="Which option should I choose?", error="bad_args")
                allow_submit = bool(args.get("allow_submit") is True and active_approval_for(action))
                moved = bridge.call("page_input", {
                    "element_id": ref, "event": event, "text": text, "allow_submit": allow_submit,
                })
                old_url = self.browser.url
                snap = bridge.call("snapshot", {})
                if not snap.get("blocked"):
                    self.browser.page = dict(snap)
                extra: dict[str, Any] = {"mode": "extension", "changed": True, "url_changed": self.browser.url != old_url}
                if event in ("type", "choose"):
                    extra["verified"] = moved.get("verified")
                if event == "choose":
                    extra["selected"] = moved.get("selected", text)
                return self._page_result(**extra)
            return ToolOutcome(ok=False, for_model=f"Extension bridge does not handle '{tool}'.", data={}, error="not_supported")
        except AgentError as exc:
            return ToolOutcome(ok=False, for_model=exc.message, data={"mode": "extension"}, error=exc.code)

    def call(self, action: AgentAction) -> ToolOutcome:
        from nikki.agent.agent_common import AgentError

        args = dict(action.args or {})
        tool = action.tool
        act = str(args.get("action") or "list").strip().lower()
        bridge = self._active_bridge()
        if bridge is not None and tool in (
            "mybrowser_snapshot", "mybrowser_navigate", "mybrowser_back", "mybrowser_click",
            "mybrowser_type", "mybrowser_select", "mybrowser_hover", "mybrowser_scroll", "mybrowser_tabs",
        ):
            if tool == "mybrowser_tabs" and act not in _TAB_ACTIONS and act not in ("new", "close"):
                return ToolOutcome(
                    ok=False,
                    for_model=f"mybrowser_tabs(action='{act}') isn't something I can do with your tabs.",
                    data={},
                    error="not_supported",
                )
            return self._call_bridge(bridge, action, tool, args, act)
        if tool != "mybrowser_tabs" or act in ("new", "close"):
            return self._call_page(tool, args, act)
        if act not in _TAB_ACTIONS:
            return ToolOutcome(
                ok=False,
                for_model=f"mybrowser_tabs(action='{act}') isn't something I can do with your tabs.",
                data={},
                error="not_supported",
            )
        window = str(args.get("window") or "").strip()
        clean_query = ""
        if act == "select":
            raw_query = args.get("query") if "query" in args and args.get("query") is not None else args.get("title")
            clean_q, err_msg = _validate_tab_query(raw_query)
            if err_msg is not None or clean_q is None:
                return ToolOutcome(ok=False, for_model=err_msg or "Invalid tab query.", data={}, error="invalid_args")
            clean_query = clean_q

        driver, err = self._require_rust_driver()
        if err is not None:
            return err

        try:
            blocked = self._check_window_guard(action)
            if blocked is not None:
                return blocked
            if act == "list":
                res = driver.list_browser_tabs(window)
                raw_tabs = list((res or {}).get("tabs") or [])
                safe_tabs = [
                    {
                        "title": _mask_tab_title(t.get("title")),
                        "is_selected": bool(t.get("is_selected")),
                        "hwnd": t.get("hwnd"),
                        "process_name": str(t.get("process_name") or ""),
                    }
                    for t in raw_tabs
                    if isinstance(t, dict)
                ]
                data = {
                    "window": (res or {}).get("window") or {},
                    "count": int((res or {}).get("count", len(safe_tabs))),
                    "tabs": safe_tabs,
                    "mode": "uia",
                }
                if not safe_tabs:
                    summary = "No browser tabs found."
                else:
                    lines = [
                        f"- {'[active] ' if t['is_selected'] else ''}{t['title']}"
                        for t in safe_tabs[:25]
                    ]
                    summary = f"Open browser tabs ({len(safe_tabs)}):\n" + "\n".join(lines)
                return ToolOutcome(ok=True, for_model=summary, data=data)

            res = driver.activate_browser_tab(window, clean_query)
            raw_tab = dict((res or {}).get("tab") or {})
            safe_tab = {
                "title": _mask_tab_title(raw_tab.get("title") or clean_query),
                "is_selected": bool(raw_tab.get("is_selected", True)),
                "hwnd": raw_tab.get("hwnd"),
                "process_name": str(raw_tab.get("process_name") or ""),
            }
            return ToolOutcome(
                ok=bool((res or {}).get("activated", True)),
                for_model=f"Switched to tab '{safe_tab['title']}'.",
                data={"activated": bool((res or {}).get("activated", True)), "tab": safe_tab, "mode": "uia"},
            )
        except AgentError as exc:
            return ToolOutcome(ok=False, for_model=exc.message, data={}, error=exc.code)

    def _call_page(self, tool: str, args: dict, act: str) -> ToolOutcome:
        from nikki.agent.agent_common import AgentError

        if tool not in TOOLS:
            return ToolOutcome(ok=False, for_model=f"'{tool}' isn't a tool for your browser.", error="unknown_tool")
        _driver, missing = self._require_rust_driver()
        if missing is not None:
            return missing
        try:
            return self._page_step(tool, args, act)
        except AgentError as exc:
            return ToolOutcome(ok=False, for_model=exc.message, data={}, error=exc.code)

    def _page_result(self, note: str = "", **data: Any) -> ToolOutcome:
        from nikki.agent import open_browser

        page = self.browser.page
        self.last_url, self.last_title, self.has_page = self.browser.url, self.browser.title, bool(page)
        self.last_snapshot = open_browser.as_text(page) if page else ""
        text = "\n".join(part for part in (note, self.last_snapshot) if part)
        if len(text) > _SNAPSHOT_CAP:
            text = text[:_SNAPSHOT_CAP] + "\n[more not shown]"
        return ToolOutcome(ok=True, for_model=text, data={
            "url": self.last_url, "title": self.last_title, "has_page": self.has_page, **data})

    def _page_step(self, tool: str, args: dict, act: str) -> ToolOutcome:
        from nikki.agent import open_browser
        from nikki.agent.agent_common import is_allowed_key, normalize_url

        web = self.browser
        if tool == "mybrowser_navigate" or (tool == "mybrowser_tabs" and act == "new"):
            raw = str(args.get("url") or "").strip()
            if not raw:
                return ToolOutcome(ok=False, for_model="Which web address should I open?", error="bad_args")
            if tool == "mybrowser_tabs":
                web.owns_tab = False
            web.open(normalize_url(raw))
            return self._page_result()
        if tool == "mybrowser_tabs":
            web.close_tab()
            return ToolOutcome(ok=True, for_model="Closed the tab I opened.", data={"closed": True})
        if not web.owns_tab and not self.use_current_tab:
            return ToolOutcome(ok=False, for_model="I haven't opened a page yet. Use mybrowser_navigate first.", error="no_page")
        if tool == "mybrowser_snapshot":
            web.read()
            return self._page_result(refs=[open_browser.describe(n) for n in web.page.get("nodes") or ()])
        if tool == "mybrowser_screenshot":
            shot = web.screenshot()
            return ToolOutcome(ok=True, for_model=f"Screenshot captured ({web.url or 'your browser'}).", data={
                "image_b64": shot.get("screenshot_b64") or "", "mime_type": shot.get("mime_type") or "image/png",
                "url": web.url, "title": web.title})
        if tool == "mybrowser_wait":
            wanted = str(args.get("text") or args.get("selector") or "").strip()
            timeout = max(200, min(int(args.get("timeout_ms") or 5000), 15_000)) / 1000
            if wanted:
                return self._page_result(matched=web.wait_for(wanted[:200], timeout), waited_for=wanted[:200])
            web.wait_for("\0", timeout)
            return self._page_result(waited_s=round(timeout, 2), waited_for="page")
        if not web.page:
            web.read()
        if tool == "mybrowser_back":
            moved = web.history("back")
        elif tool == "mybrowser_press":
            key = str(args.get("key") or "").strip()
            if not is_allowed_key(key):
                return ToolOutcome(ok=False, for_model=f"I only press safe keys in your browser, not '{key}'.", error="key_not_allowed")
            moved = web.press(key)
        elif tool == "mybrowser_scroll":
            direction = str(args.get("direction") or "down").strip().lower()
            if direction not in _SCROLL_KEYS:
                return ToolOutcome(ok=False, for_model=f"Scroll direction must be down, up, top or bottom, not '{direction}'.",
                                   error="bad_direction")
            pixels = args.get("amount") if isinstance(args.get("amount"), int) else 500
            moved = web.scroll(direction, max(1, min(round(pixels / 120), 20)))
            return self._page_result(changed=moved["changed"], url_changed=moved["url_changed"], direction=direction)
        else:
            event = {"mybrowser_click": "click", "mybrowser_hover": "hover", "mybrowser_type": "type", "mybrowser_select": "choose"}[tool]
            text = str(args.get("text") or "") if event == "type" else str(args.get("option") or "").strip() if event == "choose" else ""
            if event == "choose" and not text:
                return ToolOutcome(ok=False, for_model="Which option should I choose?", error="bad_args")
            moved = web.input(str(args.get("ref") or ""), event, text)
            if event in ("type", "choose"):
                extra = {"selected": text} if event == "choose" else {}
                return self._page_result(verified=moved.get("verified"), changed=moved["changed"], **extra)
        return self._page_result(changed=moved["changed"], url_changed=moved["url_changed"])

    def handles(self, tool: str) -> bool:
        return tool in TOOLS

    def needs_element(self, tool: str) -> bool:
        return tool in ELEMENT_TOOLS

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]:
        wanted = list(names) if names is not None else list(SCHEMAS)
        return [SCHEMAS[n] for n in wanted if n in SCHEMAS]

    def snapshot(self) -> ToolOutcome:
        return self.call(AgentAction(self.name, "mybrowser_snapshot", {}))

    def screenshot(self, full_page: bool = False) -> ToolOutcome:
        return self.call(AgentAction("user_browser", "mybrowser_screenshot", {"full_page": bool(full_page)}))

    def inspect(self, ref: str) -> tuple[Optional[dict], ToolOutcome]:
        from nikki.agent import open_browser

        if self._active_bridge() is None:
            _driver, missing = self._require_rust_driver()
            if missing is not None:
                return None, missing
        node = self.browser.node(str(ref or ""))
        if node is None:
            return None, ToolOutcome(ok=False, for_model=f"There is no element {ref} on the page any more. "
                                     "Take a new mybrowser_snapshot.", error="stale_ref")
        page = self.browser.url
        info = {
            **open_browser.describe(node),
            "url": page,
            "origin": net_guard.origin(page),
            "secret_form": bool(node.get("is_protected")),
            "is_submit": bool(node.get("is_submit")),
            "is_risky": bool(node.get("is_risky")),
            "in_shadow_dom": bool(node.get("in_shadow_dom")),
        }
        return info, ToolOutcome(ok=True, for_model=f"{ref}: {info['role']} \"{info['name']}\"", data=info)

    def context(self) -> dict:
        if self._active_bridge() is not None:
            return {"alive": True, "mode": "extension", "url": self.last_url, "title": self.last_title, "has_page": self.has_page}
        driver = self._get_driver()
        alive = getattr(driver, "name", "") == "rust" and bool(getattr(driver, "available", False))
        return {"alive": alive, "mode": "uia", "url": self.last_url, "title": self.last_title, "has_page": self.has_page}

    def close(self) -> None:
        return None
