"""What the task runner drives: the agent browser (over its own stdio MCP
server) and Windows tools (over the shared MCPClient). An adapter offers
tool schemas to the model, runs an action that policy already allowed,
and reports where it is."""
from __future__ import annotations

import inspect
from typing import Any, Iterable, Optional, Protocol

from nikki.agent.schemas import AgentAction, ToolOutcome

FINISH_TOOL = "finish"


def _fn(name: str, description: str, properties: Optional[dict] = None, required: Iterable[str] = ()) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties or {}, "required": list(required)},
        },
    }


_REF = {"type": "string", "description": "Element ref from the latest snapshot, like e12"}

BROWSER_SCHEMAS: dict[str, dict] = {
    "browser_open": _fn("browser_open", "Open a web page.", {"url": {"type": "string"}}, ["url"]),
    "browser_search": _fn("browser_search", "Search the web; lists the top results.", {"query": {"type": "string"}}, ["query"]),
    "browser_snapshot": _fn("browser_snapshot", "List the page's buttons, links and fields as refs."),
    "browser_read": _fn("browser_read", "Read the page's main text."),
    "browser_click": _fn("browser_click", "Click an element.", {"ref": _REF}, ["ref"]),
    "browser_fill": _fn("browser_fill", "Type into a text field.", {"ref": _REF, "text": {"type": "string"}}, ["ref", "text"]),
    "browser_select": _fn("browser_select", "Choose an option in a drop-down.", {"ref": _REF, "option": {"type": "string"}}, ["ref", "option"]),
    "browser_press": _fn(
        "browser_press", "Press a key, optionally on an element.",
        {"key": {"type": "string", "enum": ["Enter", "Tab", "Escape", "ArrowDown", "ArrowUp", "PageDown", "PageUp", "Space", "Home", "End"]},
         "ref": _REF},
        ["key"],
    ),
    "browser_back": _fn("browser_back", "Go back one page."),
    "browser_tabs": _fn(
        "browser_tabs", "List, switch, close or open tabs.",
        {"action": {"type": "string", "enum": ["list", "switch", "close", "new"]}, "index": {"type": "integer"},
         "url": {"type": "string"}},
        ["action"],
    ),
    "browser_download": _fn("browser_download", "Download the file behind a link or button.", {"ref": _REF}, ["ref"]),
    "browser_upload": _fn("browser_upload", "Attach a local file to a file field.", {"ref": _REF, "path": {"type": "string"}}, ["ref", "path"]),
    "browser_scroll": _fn(
        "browser_scroll", "Scroll the page or a scrollable element.",
        {"direction": {"type": "string", "enum": ["down", "up", "top", "bottom"]},
         "amount": {"type": "integer"}, "ref": _REF},
    ),
    "browser_hover": _fn("browser_hover", "Hover the pointer over an element.", {"ref": _REF}, ["ref"]),
    "browser_wait": _fn(
        "browser_wait", "Wait for a selector or text to appear on the page.",
        {"selector": {"type": "string"}, "text": {"type": "string"}, "timeout_ms": {"type": "integer"}},
    ),
    "browser_screenshot": _fn(
        "browser_screenshot", "Capture a screenshot of the current browser page.",
        {"full_page": {"type": "boolean"}},
    ),
}

LOCAL_SCHEMAS: dict[str, dict] = {
    "move_file": _fn(
        "move_file", "Move a file you downloaded from NikkiDownloads into a folder like Documents/Invoices.",
        {"source": {"type": "string", "description": "The downloaded file's name"},
         "destination": {"type": "string", "description": "Folder under the user's home, like Documents/Invoices"}},
        ["source", "destination"],
    ),
    "find_files": _fn(
        "find_files", "List files inside an allowed folder (e.g. Downloads, Documents, Desktop).",
        {"folder": {"type": "string", "description": "Folder name or path, like Downloads"},
         "pattern": {"type": "string", "description": "Glob pattern like *.pdf (default *)"},
         "recursive": {"type": "boolean"}},
        ["folder"],
    ),
    "copy_file": _fn(
        "copy_file", "Copy a file inside allowed folders without overwriting.",
        {"source": {"type": "string"}, "destination": {"type": "string"}},
        ["source", "destination"],
    ),
    "move_any": _fn(
        "move_any", "Move a file inside allowed folders without overwriting.",
        {"source": {"type": "string"}, "destination": {"type": "string"}},
        ["source", "destination"],
    ),
    "rename_file": _fn(
        "rename_file", "Rename a file inside its allowed folder.",
        {"source": {"type": "string"}, "new_name": {"type": "string"}},
        ["source", "new_name"],
    ),
    "recycle_file": _fn(
        "recycle_file", "Send a file inside an allowed folder to the Recycle Bin (always asks first).",
        {"path": {"type": "string"}},
        ["path"],
    ),
    "app_open": _fn("app_open", "Open an application by name.", {"app": {"type": "string"}}, ["app"]),
    "app_focus": _fn("app_focus", "Bring an open application window to the front.", {"app": {"type": "string"}}, ["app"]),
    "app_close": _fn("app_close", "Close an application window (asks first).", {"app": {"type": "string"}}, ["app"]),
    "app_controls": _fn("app_controls", "List controls in an application window.", {"window": {"type": "string"}}, ["window"]),
    "app_click": _fn(
        "app_click", "Click a button or control in an application window.",
        {"window": {"type": "string"}, "control": {"type": "string"}},
        ["window", "control"],
    ),
    "app_type": _fn(
        "app_type", "Type text into a control in an application window.",
        {"window": {"type": "string"}, "control": {"type": "string"}, "text": {"type": "string"},
         "replace": {"type": "boolean", "description": "Replace existing text instead of appending"}},
        ["window", "control", "text"],
    ),
    "list_windows": _fn("list_windows", "List currently open desktop application windows."),
    "app_inspect": _fn(
        "app_inspect", "Read visible text, tabs, and controls of an application window (with OCR fallback).",
        {"window": {"type": "string"}, "include_ocr": {"type": "boolean"}},
        ["window"],
    ),
    "window_manage": _fn(
        "window_manage", "Focus, minimize, maximize, restore, or snap an application window.",
        {"app": {"type": "string"},
         "action": {"type": "string", "enum": ["focus", "minimize", "maximize", "restore", "snap"]},
         "side": {"type": "string", "enum": ["left", "right", ""]}},
        ["app", "action"],
    ),
    "app_hotkey": _fn(
        "app_hotkey", "Press a keyboard shortcut in an application window (asks first).",
        {"window": {"type": "string"}, "keys": {"type": "string", "description": "Shortcut like 'ctrl+s' or 'ctrl+c'"}},
        ["window", "keys"],
    ),
    "app_send_keys": _fn(
        "app_send_keys", "Send keystrokes directly to an application window (asks first).",
        {"window": {"type": "string"}, "text": {"type": "string"}},
        ["window", "text"],
    ),
    "clipboard_read": _fn("clipboard_read", "Read the current text on the clipboard."),
    "clipboard_write": _fn(
        "clipboard_write", "Copy text to the clipboard.",
        {"text": {"type": "string"}},
        ["text"],
    ),
}

FINISH_SCHEMA = _fn(
    FINISH_TOOL, "Stop: the goal is done, or it can't be done.",
    {"summary": {"type": "string", "description": "What you found or did, for the user"},
     "success": {"type": "boolean"}},
    ["summary", "success"],
)


def to_outcome(raw: Any) -> ToolOutcome:
    if not isinstance(raw, dict):
        return ToolOutcome(False, str(raw)[:500], {}, "bad_reply")
    data = {k: v for k, v in raw.items() if k not in ("ok", "for_model", "error")}
    return ToolOutcome(bool(raw.get("ok")), str(raw.get("for_model") or ""), data, raw.get("error") or None)


class Adapter(Protocol):
    name: str

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]: ...

    def call(self, action: AgentAction) -> ToolOutcome: ...

    def context(self) -> dict: ...


class BrowserAdapter:
    name = "browser"

    def __init__(self, link: Any = None) -> None:
        if link is None:
            from nikki.agent.mcp_link import AgentServerLink

            link = AgentServerLink()
        self._link = link

    def handles(self, tool: str) -> bool:
        return tool.startswith("browser_")

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]:
        wanted = list(names) if names is not None else list(BROWSER_SCHEMAS)
        return [BROWSER_SCHEMAS[n] for n in wanted if n in BROWSER_SCHEMAS]

    def call(self, action: AgentAction) -> ToolOutcome:
        outcome = to_outcome(self._link.call(action.tool, dict(action.args or {})))
        if action.tool == "browser_screenshot" and outcome.ok:
            b64 = str(outcome.data.get("image_b64") or "")
            if (b64 and b64 in outcome.for_model) or "data:image" in outcome.for_model or len(outcome.for_model) > 500:
                url = str(outcome.data.get("url") or "the page")
                outcome = ToolOutcome(True, f"Screenshot captured ({url}).", outcome.data, outcome.error)
        return outcome

    def inspect(self, ref: str) -> tuple[Optional[dict], ToolOutcome]:
        outcome = self.call(AgentAction("browser", "browser_inspect", {"ref": ref}))
        return (outcome.data if outcome.ok else None), outcome

    def snapshot(self) -> ToolOutcome:
        return self.call(AgentAction("browser", "browser_snapshot", {}))

    def screenshot(self, full_page: bool = False) -> ToolOutcome:
        args = {"full_page": True} if full_page else {}
        return self.call(AgentAction("browser", "browser_screenshot", args))

    def context(self) -> dict:
        outcome = self.call(AgentAction("browser", "browser_status", {}))
        return outcome.data if outcome.ok else {"alive": False}

    def close(self) -> None:
        try:
            self._link.call("browser_close", {}, timeout_s=10.0)
        except Exception:
            pass
        close = getattr(self._link, "close", None)
        if close is not None:
            close()


class WindowsAdapter:
    name = "windows"
    element_tools = frozenset({
        "app_focus", "app_close", "app_click", "app_type", "window_manage", "app_hotkey", "app_send_keys",
    })

    def __init__(
        self,
        client: Any = None,
        tools: Iterable[str] = (),
        local: Iterable[str] = (
            "move_file", "find_files", "copy_file", "move_any", "rename_file", "recycle_file",
            "app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type",
            "list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys",
            "clipboard_read", "clipboard_write",
        ),
    ) -> None:
        self._client = client
        self.tools = tuple(tools)
        self.local = tuple(n for n in local if n in LOCAL_SCHEMAS)

    def _mcp(self) -> Any:
        if self._client is None:
            from nikki.core.mcp import MCPClient

            self._client = MCPClient.get_instance()
        return self._client

    def handles(self, tool: str) -> bool:
        return tool in self.tools or tool in self.local

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]:
        wanted = list(names) if names is not None else [*self.local, *self.tools]
        out = [LOCAL_SCHEMAS[n] for n in wanted if n in self.local]
        remote = [n for n in wanted if n in self.tools]
        if not remote:
            return out
        registry = getattr(self._mcp(), "registry", None)
        if registry is None:
            return out
        for name in remote:
            schema = registry.get_openai_schema(name)
            if schema:
                out.append(schema)
        return out

    def inspect(self, window: str) -> tuple[Optional[dict], ToolOutcome]:
        from nikki.agent import apps

        target = str(window or "").strip()
        if not target:
            return None, ToolOutcome(False, "Which window should I target?", {}, "no_window")
        fn = getattr(apps, "inspect_target", None)
        info = fn(target) if fn is not None else None
        if info is None:
            return None, ToolOutcome(False, f"I couldn't find an open window for '{target}'.", {}, "window_not_found")
        proc = str(info.get("process") or "")
        title = str(info.get("title") or "")
        hwnd = info.get("hwnd")
        fp = {
            **info,
            "tag": "window",
            "type": proc,
            "role": "window",
            "name": f"{title}#{hwnd}",
        }
        return fp, ToolOutcome(True, f"{title or target} ({proc})", fp)

    def _local(self, action: AgentAction) -> ToolOutcome:
        from nikki.agent import files
        from nikki.agent.browser_session import AgentError

        args = action.args or {}
        try:
            if action.tool == "move_file":
                data = files.move_file(str(args.get("source") or ""), str(args.get("destination") or ""))
                return ToolOutcome(True, f"Moved {data['file']} to {data['folder']}.", data)
            if action.tool == "find_files":
                data = files.find_files(
                    str(args.get("folder") or "Downloads"),
                    str(args.get("pattern") or "*"),
                    recursive=bool(args.get("recursive")),
                )
                names = ", ".join(item["name"] for item in data["items"][:10]) or "none"
                return ToolOutcome(True, f"Found {data['count']} file(s): {names}", data)
            if action.tool == "copy_file":
                data = files.copy_file(str(args.get("source") or ""), str(args.get("destination") or ""))
                return ToolOutcome(True, f"Copied {data['file']}.", data)
            if action.tool == "move_any":
                data = files.move_any(str(args.get("source") or ""), str(args.get("destination") or ""))
                return ToolOutcome(True, f"Moved {data['file']}.", data)
            if action.tool == "rename_file":
                data = files.rename_file(str(args.get("source") or ""), str(args.get("new_name") or ""))
                return ToolOutcome(True, f"Renamed to {data['file']}.", data)
            if action.tool == "recycle_file":
                data = files.recycle_file(str(args.get("path") or ""))
                return ToolOutcome(True, f"Sent {data['file']} to the Recycle Bin.", data)
            if action.tool in (
                "app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type",
                "list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys",
            ):
                from nikki.agent import apps

                if action.tool == "app_open":
                    data = apps.open_app(str(args.get("app") or ""))
                    return ToolOutcome(True, f"Opened {data['app']}.", data)
                if action.tool == "app_focus":
                    data = apps.focus_app(str(args.get("app") or ""))
                    return ToolOutcome(True, f"Focused {data['app']}.", data)
                if action.tool == "app_close":
                    data = apps.close_app(str(args.get("app") or ""))
                    return ToolOutcome(True, f"Closed {data['app']}.", data)
                if action.tool == "app_controls":
                    data = apps.app_controls(str(args.get("window") or ""))
                    summary = str(data.get("summary") or "").strip()
                    msg = summary if summary else f"Found {data['count']} control(s) in {data['window']}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "app_click":
                    data = apps.app_click(str(args.get("window") or ""), str(args.get("control") or ""))
                    return ToolOutcome(True, f"Clicked {data['control']} in {data['window']}.", data)
                if action.tool == "app_type":
                    win = str(args.get("window") or "")
                    ctrl = str(args.get("control") or "")
                    txt = str(args.get("text") or "")
                    if "replace" in inspect.signature(apps.app_type).parameters:
                        data = apps.app_type(win, ctrl, txt, replace=bool(args.get("replace", False)))
                    else:
                        data = apps.app_type(win, ctrl, txt)
                    return ToolOutcome(True, f"Typed into {data['control']} in {data['window']}.", data)
                if action.tool == "list_windows":
                    data = apps.list_windows()
                    summary = str(data.get("summary") or "").strip()
                    if not summary:
                        wins = data.get("windows") or []
                        summary = ", ".join(str(w.get("title") or w.get("process") or w) for w in wins[:15]) or "none"
                        summary = f"Open windows ({len(wins)}): {summary}"
                    return ToolOutcome(True, summary, data)
                if action.tool == "app_inspect":
                    data = apps.app_inspect(str(args.get("window") or ""), include_ocr=bool(args.get("include_ocr", True)))
                    summary = str(data.get("summary") or data.get("text") or "").strip()
                    msg = summary or f"Inspected {data.get('window', args.get('window'))}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "window_manage":
                    data = apps.window_manage(
                        str(args.get("app") or ""), str(args.get("action") or ""), str(args.get("side") or "")
                    )
                    summary = str(data.get("summary") or "").strip()
                    msg = summary or f"{data.get('action', args.get('action'))} on {data.get('app', args.get('app'))}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "app_hotkey":
                    raw_keys = args.get("keys")
                    keys = raw_keys if isinstance(raw_keys, list) else str(raw_keys or "")
                    data = apps.app_hotkey(str(args.get("window") or ""), keys)
                    summary = str(data.get("summary") or "").strip()
                    msg = summary or f"Pressed hotkey in {data.get('window', args.get('window'))}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "app_send_keys":
                    data = apps.app_send_keys(str(args.get("window") or ""), str(args.get("text") or ""))
                    summary = str(data.get("summary") or "").strip()
                    msg = summary or f"Sent keys to {data.get('window', args.get('window'))}."
                    return ToolOutcome(True, msg, data)
            if action.tool == "clipboard_read":
                from nikki.agent import apps

                data = apps.clipboard_read()
                preview = data["text"][:160] if data["text"] else "(empty)"
                return ToolOutcome(True, f"Clipboard: {preview}", data)
            if action.tool == "clipboard_write":
                from nikki.agent import apps

                data = apps.clipboard_write(str(args.get("text") or ""))
                return ToolOutcome(True, f"Copied {data['length']} character(s) to the clipboard.", data)
        except AgentError as exc:
            return ToolOutcome(False, exc.message, {}, exc.code)
        return ToolOutcome(False, f"{action.tool} isn't available.", {}, "unknown_tool")

    def call(self, action: AgentAction) -> ToolOutcome:
        if action.tool in self.local:
            return self._local(action)
        if action.tool not in self.tools:
            return ToolOutcome(False, f"{action.tool} isn't available to the agent.", {}, "not_available")
        try:
            text = self._mcp().call_tool_sync(action.tool, dict(action.args or {}), confirmed=True)
        except Exception as exc:
            return ToolOutcome(False, f"{action.tool} failed ({type(exc).__name__}).", {}, "failed")
        text = str(text)
        ok = text.lstrip().startswith("<tool_output")
        return ToolOutcome(ok, text, {}, None if ok else "failed")

    def context(self) -> dict:
        return {}
