"""What the task runner drives: the browser the user has open and Windows
tools (over the shared MCPClient). An adapter offers
tool schemas to the model, runs an action that policy already allowed,
and reports where it is."""
from __future__ import annotations

import math
import time
from typing import Any, Iterable, Mapping, Optional, Protocol

from nikki.agent.agent_common import AgentError
from nikki.agent.overlay_tools import OVERLAY_SCHEMAS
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
    "browser_read": _fn("browser_read", "Read the page's main text."),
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
    "app_open": _fn(
        "app_open",
        "Launch an installed Windows application (Win32 or UWP/Store) by display name (e.g., 'Notepad', 'Calculator', 'Paint' — no '.exe' suffix or file path). Always use app_open to start apps; never use open_editor_file.",
        {"app": {"type": "string", "description": "Application display name, e.g., 'Notepad', 'Calculator', 'Paint'"}},
        ["app"],
    ),
    "app_focus": _fn("app_focus", "Bring an open application window to the front.", {"app": {"type": "string"}}, ["app"]),
    "app_close": _fn("app_close", "Close an application window (asks first).", {"app": {"type": "string"}}, ["app"]),
    "app_controls": _fn("app_controls", "List controls in an application window.", {"window": {"type": "string"}}, ["window"]),
    "app_click": _fn(
        "app_click", "Click a control, or set an exact named control to a desired state and verify it.",
        {"window": {"type": "string"}, "control": {"type": "string"},
         "desired_state": {"type": "string", "enum": ["checked", "unchecked", "selected", "expanded", "collapsed"],
                           "description": "Use for checkboxes, tabs, list or radio items, trees and dropdowns. Skips input if already set."}},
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
        {
            "window": {"type": "string"},
            "text": {"type": "string"},
            "press_enter": {"type": "boolean", "description": "Press Enter after sending the text"},
        },
        ["window", "text"],
    ),
    "app_snapshot": _fn(
        "app_snapshot",
        "Capture a snapshot of the foreground or named application window (controls, OCR text, and screenshot).",
        {"window": {"type": "string", "description": "Optional window title or app name (defaults to active window)"}},
    ),
    "app_screenshot": _fn(
        "app_screenshot",
        "Capture a screenshot of the foreground or named application window.",
        {"window": {"type": "string", "description": "Optional window title or app name (defaults to active window)"}},
    ),
    "mouse_click": _fn(
        "mouse_click",
        "Click at logical screen coordinates (optionally within a target window; asks first under strict policy).",
        {
            "x": {"type": "integer", "description": "Logical X coordinate"},
            "y": {"type": "integer", "description": "Logical Y coordinate"},
            "button": {"type": "string", "enum": ["left", "right", "middle"]},
            "clicks": {"type": "integer", "description": "Number of clicks (default 1)"},
            "modifiers": {"type": "array", "items": {"type": "string", "enum": ["ctrl", "shift", "alt"]}},
            "restore_cursor": {"type": "boolean"},
            "window": {"type": "string", "description": "Optional target window title or app name"},
        },
        ["x", "y"],
    ),
    "mouse_move": _fn(
        "mouse_move",
        "Move the cursor to a screen point (or relative delta when relative=true) without clicking.",
        {
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "modifiers": {"type": "array", "items": {"type": "string", "enum": ["ctrl", "shift", "alt"]}},
            "relative": {"type": "boolean"},
            "window": {"type": "string"},
        },
        ["x", "y"],
    ),
    "mouse_right_click": _fn("mouse_right_click", "Right-click a screen point.",
                      {"x": {"type": "integer"}, "y": {"type": "integer"}, "window": {"type": "string"}}, ["x", "y"]),
    "mouse_triple_click": _fn("mouse_triple_click", "Triple-click a screen point.",
                      {"x": {"type": "integer"}, "y": {"type": "integer"}, "window": {"type": "string"}}, ["x", "y"]),
    "app_scroll": _fn("app_scroll", "Scroll inside a named window.",
                      {"window": {"type": "string"}, "delta": {"type": "integer"}}, ["window", "delta"]),
    "app_wait": _fn("app_wait", "Wait up to ten seconds for a named window.",
                    {"window": {"type": "string"}, "timeout_s": {"type": "number"}}, ["window"]),
    "screen_info": _fn("screen_info", "Read monitor layout, cursor position and foreground app.", {}, []),
    "mouse_double_click": _fn(
        "mouse_double_click",
        "Double-click at logical screen coordinates (optionally within a target window; asks first under strict policy).",
        {
            "x": {"type": "integer", "description": "Logical X coordinate"},
            "y": {"type": "integer", "description": "Logical Y coordinate"},
            "window": {"type": "string", "description": "Optional target window title or app name"},
        },
        ["x", "y"],
    ),
    "mouse_drag": _fn(
        "mouse_drag",
        "Drag the mouse from (x1, y1) to (x2, y2) in logical screen coordinates.",
        {
            "x1": {"type": "integer"},
            "y1": {"type": "integer"},
            "x2": {"type": "integer"},
            "y2": {"type": "integer"},
            "button": {"type": "string", "enum": ["left", "right", "middle"]},
            "modifiers": {"type": "array", "items": {"type": "string", "enum": ["ctrl", "shift", "alt"]}},
            "restore_cursor": {"type": "boolean"},
            "window": {"type": "string", "description": "Optional target window title or app name"},
        },
        ["x1", "y1", "x2", "y2"],
    ),
    "draw_strokes": _fn(
        "draw_strokes",
        "Draw 1-64 consecutive canvas strokes inside a pinned window in one batch.",
        {
            "window": {"type": "string", "description": "Target window title or app name"},
            "strokes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"points": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}}},
                    "required": ["points"],
                },
            },
            "restore_cursor": {"type": "boolean"},
        },
        ["window", "strokes"],
    ),
    "mouse_scroll": _fn(
        "mouse_scroll",
        "Scroll the mouse wheel at logical screen coordinates (positive = up/right, negative = down/left).",
        {
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "delta": {"type": "integer", "description": "Non-zero scroll amount"},
            "horizontal": {"type": "boolean"},
            "modifiers": {"type": "array", "items": {"type": "string", "enum": ["ctrl", "shift", "alt"]}},
            "restore_cursor": {"type": "boolean"},
            "window": {"type": "string", "description": "Optional target window title or app name"},
        },
        ["x", "y", "delta"],
    ),
    "paste_text": _fn(
        "paste_text",
        "Safely paste bulk UTF-8 text into a pinned non-password window via Ctrl+V and restore the prior text clipboard.",
        {
            "window": {"type": "string", "description": "Target window title or app name"},
            "text": {"type": "string", "description": "Text to paste (<= 64000 UTF-8 bytes, no secrets/card numbers)"},
            "restore_clipboard": {"type": "boolean", "description": "Restore prior clipboard text after pasting (default true)"},
        },
        ["window", "text"],
    ),
    "run_steps": _fn(
        "run_steps",
        "Execute 1-32 allowlisted primitive actions sequentially on one pinned window with per-step foreground/cancel guards.",
        {
            "window": {"type": "string", "description": "Target window title or app name"},
            "steps": {"type": "array", "items": {"type": "object"}, "description": "Allowlisted native action step objects"},
            "stop_on_error": {"type": "boolean", "description": "Stop immediately on first failed step (default true)"},
        },
        ["window", "steps"],
    ),
    "write_file": _fn(
        "write_file",
        "Write text to a file inside allowed folders or configured project roots.",
        {
            "path": {"type": "string", "description": "File path (relative to home or absolute inside allowed roots)"},
            "content": {"type": "string", "description": "Text content to write"},
            "overwrite": {"type": "boolean", "description": "Replace existing file if it exists (asks first)"},
        },
        ["path", "content"],
    ),
    "edit_file": _fn(
        "edit_file",
        "Replace a unique exact text match in an existing file inside allowed folders or project roots (asks first).",
        {
            "path": {"type": "string", "description": "File path to edit"},
            "old_text": {"type": "string", "description": "Exact text to find (must match once)"},
            "new_text": {"type": "string", "description": "Replacement text"},
        },
        ["path", "old_text", "new_text"],
    ),
    "shell_exec": _fn(
        "shell_exec",
        "Run a shell command confined to allowed folders or project roots (read-only runs directly; mutating/build commands ask first).",
        {
            "command": {"type": "string", "description": "Shell command to run"},
            "cwd": {"type": "string", "description": "Optional working directory inside allowed roots"},
            "timeout_s": {"type": "integer", "description": "Timeout in seconds (default 30)"},
        },
        ["command"],
    ),
    "clipboard_read": _fn("clipboard_read", "Read the current text on the clipboard."),
    "clipboard_write": _fn(
        "clipboard_write", "Copy text to the clipboard.",
        {"text": {"type": "string"}},
        ["text"],
    ),
    "package_install": _fn(
        "package_install",
        "Install a package using an allowlisted package manager (winget, pip, npm); always asks for approval first.",
        {
            "manager": {"type": "string", "enum": ["winget", "pip", "npm"], "description": "Package manager"},
            "package": {"type": "string", "description": "Exact package identifier or name"},
            "dry_run": {"type": "boolean", "description": "Preview the command without installing"},
        },
        ["manager", "package"],
    ),
    **OVERLAY_SCHEMAS,
}

FINISH_SCHEMA = _fn(
    FINISH_TOOL, "Stop: the goal is done, or it can't be done.",
    {"summary": {"type": "string", "description": "What you found or did, for the user"},
     "success": {"type": "boolean"}},
    ["summary", "success"],
)


def _cap_for_model(text: str, limit: int = 2000) -> str:
    body = str(text or "")
    if len(body) <= limit:
        return body
    suffix = "\n...[truncated]"
    return body[: max(0, limit - len(suffix))] + suffix


def _snapshot_for_model(data: dict[str, Any], window: str = "") -> str:
    summary = str(data.get("summary") or "").strip()
    if summary:
        b64 = str(data.get("screenshot_b64") or data.get("image_b64") or "")
        if (b64 and b64 in summary) or "data:image" in summary:
            summary = ""
    if not summary:
        app_label = str(
            data.get("app")
            or data.get("foreground_app")
            or data.get("window_title")
            or data.get("window")
            or window
            or "Desktop"
        )
        parts = [f"App: {app_label}"]
        controls_summary = str(data.get("controls_summary") or "").strip()
        if controls_summary:
            parts.append(f"Controls:\n{controls_summary}")
        ocr_text = str(data.get("ocr_text") or "").strip()
        if ocr_text:
            parts.append(f"OCR text:\n{ocr_text[:600]}")
        summary = "\n".join(parts)
    return _cap_for_model(summary, 2000)


def _shell_for_model(data: dict[str, Any]) -> str:
    parts: list[str] = []
    if data.get("timed_out"):
        parts.append(str(data.get("error") or "Command timed out."))
    elif not data.get("ok"):
        parts.append(str(data.get("error") or f"Command exited with code {data.get('exit_code')}."))
    else:
        parts.append(f"Command succeeded (exit code {data.get('exit_code', 0)}).")
    stdout = str(data.get("stdout") or "").strip()
    stderr = str(data.get("stderr") or "").strip()
    if stdout:
        parts.append("stdout:\n" + _cap_for_model(stdout, 1200))
    if stderr:
        parts.append("stderr:\n" + _cap_for_model(stderr, 600))
    return _cap_for_model("\n".join(parts), 2000)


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
    """Looks things up in the browser the user already has open."""

    name = "browser"

    def handles(self, tool: str) -> bool:
        return tool in BROWSER_SCHEMAS

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]:
        wanted = list(names) if names is not None else list(BROWSER_SCHEMAS)
        return [BROWSER_SCHEMAS[n] for n in wanted if n in BROWSER_SCHEMAS]

    def call(self, action: AgentAction) -> ToolOutcome:
        from nikki.agent import open_browser

        return open_browser.agent_tool(action.tool, dict(action.args or {}))

    def context(self) -> dict:
        from nikki.agent import open_browser

        web = open_browser.shared()
        return {"alive": open_browser.active() and web.owns_tab, "url": web.url, "title": web.title}

    def close(self) -> None:
        return None


def _pointer_extras(args: Mapping[str, Any]) -> dict[str, Any]:
    return {key: args[key] for key in ("modifiers", "restore_cursor") if args.get(key) is not None}


class WindowsAdapter:
    name = "windows"
    point_tools = frozenset({"mouse_click", "mouse_double_click", "mouse_right_click", "mouse_triple_click"})
    element_tools = frozenset({
        "app_focus", "app_close", "app_click", "app_type", "window_manage", "app_hotkey", "app_send_keys",
    })

    def __init__(
        self,
        client: Any = None,
        tools: Iterable[str] = (),
        local: Iterable[str] = (
            "move_file", "find_files", "copy_file", "move_any", "rename_file", "recycle_file",
            "write_file", "edit_file",
            "app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type",
            "list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys",
            "app_snapshot", "app_screenshot",
            "mouse_click", "mouse_double_click", "mouse_drag", "draw_strokes", "mouse_scroll",
            "mouse_move", "mouse_right_click", "mouse_triple_click", "app_scroll", "app_wait", "screen_info",
            "paste_text", "run_steps",
            "clipboard_read", "clipboard_write",
            "shell_exec", "package_install",
        ),
    ) -> None:
        self._client = client
        self.tools = tuple(tools)
        self.local = tuple(n for n in local if n in LOCAL_SCHEMAS)
        self._observed_hwnd = None
        self._observed_pid: Optional[int] = None
        self._observed_title = ""
        self._observed_process = ""
        self._observed_elements = ()
        self._observed_restart_epoch: Optional[int] = None

    def _clear_observed_cache(self) -> None:
        self._observed_hwnd = None
        self._observed_pid = None
        self._observed_title = ""
        self._observed_process = ""
        self._observed_elements = ()

    def _record_observed(self, data: Any) -> None:
        raw = data if isinstance(data, dict) else {}
        win = raw.get("window") if isinstance(raw.get("window"), dict) else {}
        hwnd = raw.get("hwnd") if raw.get("hwnd") is not None else win.get("hwnd")
        pid = raw.get("pid") if raw.get("pid") is not None else win.get("pid")
        self._observed_hwnd = hwnd
        self._observed_pid = pid if (type(pid) is int and pid > 0) else None
        self._observed_title = str(win.get("title") or (raw.get("window") if isinstance(raw.get("window"), str) else "") or "").strip()
        self._observed_process = str(win.get("process") or win.get("process_name") or raw.get("process") or "").strip()
        self._observed_elements = tuple(raw.get("elements") or ())

    @staticmethod
    def _parse_point(raw_x: Any, raw_y: Any) -> Optional[tuple[float, float]]:
        if isinstance(raw_x, bool) or isinstance(raw_y, bool):
            return None
        try:
            x = float(raw_x)
            y = float(raw_y)
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        return (x, y)

    @staticmethod
    def _point_in_rect(x: float, y: float, rect: Any) -> bool:
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            return False
        if any(isinstance(v, bool) for v in rect):
            return False
        try:
            left, top, right, bottom = (float(v) for v in rect)
        except (TypeError, ValueError):
            return False
        if not all(math.isfinite(v) for v in (left, top, right, bottom)):
            return False
        if right <= left or bottom <= top:
            return False
        return left <= x < right and top <= y < bottom

    def _rust_windows_at_point(self, driver: Any, x: float, y: float) -> list[dict[str, Any]]:
        listed = driver.list_windows()
        hits: list[dict[str, Any]] = []
        for w in (listed or {}).get("windows") or ():
            if not isinstance(w, dict):
                continue
            if w.get("is_minimized") or w.get("minimized"):
                continue
            if self._point_in_rect(x, y, w.get("rect")):
                hits.append(dict(w))
        return hits

    def _sync_driver_epoch(self, driver: Any) -> None:
        client = getattr(driver, "client", None)
        epoch = getattr(client, "restart_epoch", None)
        if epoch is not None and self._observed_restart_epoch is not None and epoch != self._observed_restart_epoch:
            self._clear_observed_cache()
        if epoch is not None:
            self._observed_restart_epoch = epoch

    def _window_matches_observed(self, window: str) -> bool:
        win_raw = str(window or "").strip()
        if not win_raw:
            return True
        if self._observed_hwnd is None:
            return False
        if win_raw.isdigit():
            return int(win_raw) == int(self._observed_hwnd)
        needle = win_raw.lower()
        title = self._observed_title.lower()
        proc = self._observed_process.lower()
        stem = proc.removesuffix(".exe")
        return bool(
            (title and needle in title)
            or (proc and needle in proc)
            or (stem and needle == stem)
        )

    def _known_rust_target(self, action: AgentAction, window: str = "") -> dict[str, int]:
        for target in (action.control_target, action.point_target):
            if isinstance(target, dict):
                hwnd = target.get("hwnd")
                pid = target.get("pid")
                if type(hwnd) is int and hwnd > 0 and type(pid) is int and pid > 0:
                    return {"expected_hwnd": hwnd, "expected_pid": pid}
        win_raw = str(window or "").strip()
        if (
            win_raw
            and type(self._observed_hwnd) is int
            and self._observed_hwnd > 0
            and type(self._observed_pid) is int
            and self._observed_pid > 0
            and self._window_matches_observed(win_raw)
        ):
            return {"expected_hwnd": self._observed_hwnd, "expected_pid": self._observed_pid}
        return {}

    def _find_observed_node(self, window: str, control: str) -> Optional[dict[str, Any]]:
        ctrl = str(control or "").strip()
        if not ctrl or not self._observed_elements:
            return None
        if not self._window_matches_observed(window):
            return None
        for node in self._observed_elements:
            if not isinstance(node, dict):
                continue
            if str(node.get("id") or "").strip() == ctrl:
                return node
        needle = ctrl.lower()
        matches = [
            node
            for node in self._observed_elements
            if isinstance(node, dict) and str(node.get("name") or "").strip().lower() == needle
        ]
        if len(matches) == 1:
            return matches[0]
        return None

    def _control_node(self, driver: Any, window: str, control: str) -> Optional[dict[str, Any]]:
        node = self._find_observed_node(window, control)
        lookup = getattr(driver, "scene_control", None)
        if node is None and callable(lookup):
            node = lookup(window, control)
        return node if isinstance(node, dict) else None

    @staticmethod
    def _element_verify_kwargs(node: dict[str, Any]) -> dict[str, Any]:
        return {
            "element_id": str(node.get("id") or "").strip(),
            "expected_role": str(node.get("role") or "").strip(),
            "expected_name": "" if node.get("is_protected") else str(node.get("name") or "").strip(),
            "expected_rect": node.get("rect"),
        }

    def verify_control_target(self, action: AgentAction, element: Optional[dict] = None) -> dict[str, Any]:
        """Verify a cached UIA target before consuming approval or invoking."""
        from nikki.agent.agent_common import AgentError
        from nikki.agent.drivers import get_driver

        driver = get_driver()
        self._sync_driver_epoch(driver)

        args = action.args or {}
        node: Optional[dict[str, Any]] = None
        needs_cached_node = False
        if isinstance(element, dict) and (element.get("element_id") or element.get("id")):
            needs_cached_node = True
            eid = str(element.get("element_id") or element.get("id") or "").strip()
            node = {
                "id": eid,
                "role": element.get("expected_role") or element.get("role") or "",
                "name": element.get("expected_name") or element.get("name") or "",
                "rect": element.get("expected_rect") if element.get("expected_rect") is not None else element.get("rect"),
                "is_protected": bool(element.get("is_protected")),
            }
        elif action.tool == "app_click" and "desired_state" not in args:
            needs_cached_node = True
            node = self._control_node(driver, str(args.get("window") or ""), str(args.get("control") or ""))

        if node is None or not str(node.get("id") or "").strip():
            return {"status": "not_cached"} if needs_cached_node else {"status": "matched"}

        try:
            res = driver.verify_target(**self._element_verify_kwargs(node))
        except AgentError as exc:
            if exc.code == "sidecar_crashed":
                self._clear_observed_cache()
            if exc.code == "protected_field":
                return {"status": "protected", "reason": "Protected credential field."}
            if exc.code == "target_not_cached":
                return {"status": "not_cached"}
            return {"status": "stale", "reason": exc.message}

        status = str((res or {}).get("status") or "stale")
        if status == "protected":
            # Never leak password/credential field names.
            return {"status": "protected", "reason": "Protected credential field."}
        if status == "matched":
            out: dict[str, Any] = {"status": "matched"}
            if "center" in res:
                out["center"] = res["center"]
            return out
        if status == "not_cached":
            return {"status": "not_cached"}
        return {"status": "stale", "reason": str(res.get("reason") or "Target changed since last snapshot.")}

    def _mcp(self) -> Any:
        if self._client is None:
            from nikki.core.mcp import MCPClient

            self._client = MCPClient.get_instance()
        return self._client

    def handles(self, tool: str) -> bool:
        return tool in self.tools or tool in self.local

    def provider_of(self, tool: str) -> Any:
        return self._mcp().provider_of(tool)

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

    def inspect_state(self, args) -> tuple[Optional[dict], ToolOutcome]:
        from nikki.agent.agent_common import AgentError
        from nikki.agent.drivers import get_driver

        driver = get_driver()
        try:
            target = driver.control_state(
                str(args.get("window") or ""),
                str(args.get("control") or ""),
                str(args["desired_state"]),
                inspect_only=True,
            )
        except AgentError as exc:
            return None, ToolOutcome(False, exc.message, {}, exc.code)
        return target, ToolOutcome(True, "Located control.")

    @staticmethod
    def _approved_rust_target(action: AgentAction) -> tuple[Optional[tuple[int, int]], Optional[ToolOutcome]]:
        target = action.point_target
        if not isinstance(target, dict):
            return None, ToolOutcome(
                False,
                "Approved target window identity is missing.",
                {},
                "stale_target",
            )
        expected_hwnd = target.get("hwnd")
        expected_pid = target.get("pid")
        if (
            type(expected_hwnd) is not int
            or expected_hwnd <= 0
            or type(expected_pid) is not int
            or expected_pid <= 0
        ):
            return None, ToolOutcome(
                False,
                "Approved target window identity is missing.",
                {},
                "stale_target",
            )
        return (expected_hwnd, expected_pid), None

    def inspect_click(self, args) -> tuple[Optional[dict], ToolOutcome]:
        from nikki.agent.agent_common import AgentError
        from nikki.agent.drivers import get_driver

        driver = get_driver()
        self._sync_driver_epoch(driver)
        points: list[tuple[float, float]] = []
        if "steps" in args and args.get("steps") is not None:
            for step in args.get("steps") or ():
                if not isinstance(step, Mapping):
                    return None, ToolOutcome(False, "Each step must be an object.", {}, "stale_target")
                skind = step.get("kind")
                if skind == "draw_strokes":
                    for stroke in step.get("strokes") or ():
                        pts = stroke.get("points") if isinstance(stroke, Mapping) else None
                        if not isinstance(pts, (list, tuple)) or len(pts) < 2:
                            return None, ToolOutcome(False, "Each stroke requires at least 2 points.", {}, "stale_target")
                        for pt in pts:
                            if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                                return None, ToolOutcome(False, "Stroke points must be [x, y].", {}, "stale_target")
                            coords = self._parse_point(pt[0], pt[1])
                            if coords is None:
                                return None, ToolOutcome(False, "Stroke coordinates are invalid.", {}, "stale_target")
                            points.append(coords)
                elif skind in ("click", "scroll") or (skind == "move" and not step.get("relative")):
                    coords = self._parse_point(step.get("x"), step.get("y"))
                    if coords is None:
                        return None, ToolOutcome(False, "Step coordinates are invalid.", {}, "stale_target")
                    points.append(coords)
                elif skind == "drag":
                    for across, down in (("x1", "y1"), ("x2", "y2")):
                        coords = self._parse_point(step.get(across), step.get(down))
                        if coords is None:
                            return None, ToolOutcome(False, "Drag step coordinates are invalid.", {}, "stale_target")
                        points.append(coords)
            if not points:
                target = str(args.get("window") or "").strip()
                if not target:
                    return None, ToolOutcome(False, "run_steps requires a target window.", {}, "no_window")
                return self.inspect(target)
        elif "relative" in args and args.get("relative"):
            target = str(args.get("window") or "").strip()
            if not target:
                return None, ToolOutcome(False, "Relative move requires a target window.", {}, "no_window")
            return self.inspect(target)
        elif "strokes" in args and args.get("strokes") is not None:
            for stroke in args.get("strokes") or ():
                pts = stroke.get("points") if isinstance(stroke, Mapping) else None
                if not isinstance(pts, (list, tuple)) or len(pts) < 2:
                    return None, ToolOutcome(False, "Each stroke requires at least 2 points.", {}, "stale_target")
                for pt in pts:
                    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                        return None, ToolOutcome(False, "Stroke points must be [x, y].", {}, "stale_target")
                    coords = self._parse_point(pt[0], pt[1])
                    if coords is None:
                        return None, ToolOutcome(False, "Stroke coordinates are invalid.", {}, "stale_target")
                    points.append(coords)
        else:
            for across, down in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
                has_pair = (across in args and args.get(across) is not None) or (
                    down in args and args.get(down) is not None
                )
                if not has_pair:
                    continue
                coords = self._parse_point(args.get(across), args.get(down))
                if coords is None:
                    return None, ToolOutcome(
                        False,
                        "Click coordinates are invalid.",
                        {},
                        "stale_target",
                    )
                points.append(coords)
        if not points:
            return None, ToolOutcome(
                False,
                "Click coordinates are invalid.",
                {},
                "stale_target",
            )
        target = str(args.get("window") or "").strip()
        if target:
            fp, out = self.inspect(target)
            if fp is None:
                return None, out
            for px, py in points:
                if not self._point_in_rect(px, py, fp.get("rect")):
                    return None, ToolOutcome(
                        False,
                        "Click point is outside the target window.",
                        {},
                        "stale_target",
                    )
        else:
            matched_wins: list[dict[str, Any]] = []
            for px, py in points:
                try:
                    hits = self._rust_windows_at_point(driver, px, py)
                except AgentError as exc:
                    if exc.code == "sidecar_crashed":
                        self._clear_observed_cache()
                    return None, ToolOutcome(False, exc.message, {}, exc.code)
                if not hits:
                    return None, ToolOutcome(
                        False,
                        "I couldn't verify which window is under that click point.",
                        {},
                        "stale_target",
                    )
                matched_wins.append(hits[0])
            hwnds = {w.get("hwnd") for w in matched_wins}
            if len(hwnds) != 1:
                return None, ToolOutcome(
                    False,
                    "Pointer endpoints span different windows.",
                    {},
                    "stale_target",
                )
            win = matched_wins[0]
            proc = str(win.get("process") or win.get("process_name") or "")
            title = str(win.get("title") or "")
            hwnd = win.get("hwnd")
            if not hwnd or not win.get("pid") or not proc:
                return None, ToolOutcome(
                    False,
                    "I couldn't verify the target window identity.",
                    {},
                    "stale_target",
                )
            fp = {
                **win,
                "process": proc,
                "tag": "window",
                "type": proc,
                "role": "window",
                "name": f"{title}#{hwnd}",
            }
        return fp, ToolOutcome(True, "Located target window.")

    def inspect(self, window: str) -> tuple[Optional[dict], ToolOutcome]:
        from nikki.agent.agent_common import AgentError
        from nikki.agent.drivers import get_driver

        target = str(window or "").strip()
        if not target:
            return None, ToolOutcome(False, "Which window should I target?", {}, "no_window")
        driver = get_driver()
        info = None
        self._sync_driver_epoch(driver)
        try:
            listed = driver.list_windows()
        except AgentError as exc:
            if exc.code == "sidecar_crashed":
                self._clear_observed_cache()
            return None, ToolOutcome(False, exc.message, {}, exc.code)
        from nikki.agent.drivers.rust_ctl import match_window

        info = match_window(listed.get("windows"), target)
        if info is None:
            return None, ToolOutcome(False, f"I couldn't find an open window for '{target}'.", {}, "window_not_found")
        proc = str(info.get("process") or info.get("process_name") or "")
        title = str(info.get("title") or "")
        hwnd = info.get("hwnd")
        fp = {
            **info,
            "process": proc,
            "tag": "window",
            "type": proc,
            "role": "window",
            "name": f"{title}#{hwnd}",
        }
        return fp, ToolOutcome(True, f"{title or target} ({proc})", fp)

    def windows_in_reach(self, action: AgentAction) -> list[Any]:
        from nikki.agent import window_guard
        from nikki.agent.drivers import get_driver

        args = action.args or {}
        name = str(args.get("window") or args.get("app") or "").strip()
        driver = get_driver()
        self._sync_driver_epoch(driver)
        if not name:
            if action.tool.startswith("mouse_"):
                found: list[Any] = []
                checked_any = False
                for across, down in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
                    has_pair = (across in args and args.get(across) is not None) or (
                        down in args and args.get(down) is not None
                    )
                    if not has_pair:
                        continue
                    checked_any = True
                    coords = self._parse_point(args.get(across), args.get(down))
                    if coords is None:
                        found.append(window_guard._unreadable_window())
                        continue
                    hits = self._rust_windows_at_point(driver, coords[0], coords[1])
                    if hits:
                        found.append(hits[0])
                    else:
                        found.append(window_guard._unreadable_window())
                if not checked_any:
                    return [window_guard._unreadable_window()]
                return found
            try:
                snap = driver.observe("")
            except AgentError as exc:
                if exc.code == "no_foreground_window" and action.tool in ("clipboard_read", "clipboard_write"):
                    # Rust sidecar enforces G-03 unbound clipboard safety directly
                    # (F-07 owner/blocklist checks for clipboard_read; no read-back for unbound write).
                    return []
                return [window_guard._unreadable_window()]
            win = dict((snap.raw or {}).get("window") or {})
            return [win] if win else [window_guard._unreadable_window()]
        windows = [self.inspect(name)[0]]
        listed = driver.list_windows().get("windows") or ()
        windows += [win for win in listed if window_guard.matches(win, name)][:1]
        return windows

    def snapshot(self, window: str = "") -> ToolOutcome:
        args = {"window": window} if window else {}
        action = AgentAction(self.name, "app_snapshot", args)
        if "app_snapshot" in self.local:
            return self.call(action)
        return self._local(action)

    def screenshot(self, window: str = "") -> ToolOutcome:
        args = {"window": window} if window else {}
        action = AgentAction(self.name, "app_screenshot", args)
        if "app_screenshot" in self.local:
            return self.call(action)
        return self._local(action)

    def _local(self, action: AgentAction) -> ToolOutcome:
        from nikki.agent import files
        from nikki.agent.agent_common import AgentError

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
            if action.tool == "write_file":
                content = "" if args.get("content") is None else str(args.get("content"))
                data = files.write_file(
                    str(args.get("path") or ""),
                    content,
                    overwrite=bool(args.get("overwrite", False)),
                )
                verb = "Overwrote" if data.get("overwritten") else "Wrote"
                return ToolOutcome(True, f"{verb} {data['file']} ({data.get('bytes', 0)} bytes).", data)
            if action.tool == "edit_file":
                new_text = "" if args.get("new_text") is None else str(args.get("new_text"))
                data = files.edit_file(
                    str(args.get("path") or ""),
                    str(args.get("old_text") or ""),
                    new_text,
                )
                return ToolOutcome(True, f"Edited {data['file']} ({data.get('replacements', 1)} replacement(s)).", data)
            if action.tool in (
                "app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type",
                "list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys",
                "app_snapshot", "app_screenshot",
                "mouse_click", "mouse_double_click", "mouse_drag", "draw_strokes", "mouse_scroll",
                "mouse_move", "mouse_right_click", "mouse_triple_click", "app_scroll", "app_wait", "screen_info",
                "paste_text", "run_steps",
            ):
                from nikki.agent import apps
                from nikki.agent.drivers import NotSupported, require_driver

                driver = require_driver(action.tool)
                self._sync_driver_epoch(driver)

                if action.tool == "app_open":
                    app_name = str(args.get("app") or "")
                    from nikki.agent import gateway, policy

                    pre_windows = self._snapshot_windows_safe(driver)
                    approved_dev_admin = (
                        bool(gateway.active_approval_for(action))
                        and policy._is_approval_gated_launch_app(app_name)
                    )
                    data = (
                        driver.open_app(app_name, approved_dev_admin=True)
                        if approved_dev_admin
                        else driver.open_app(app_name)
                    )
                    data = self._verify_app_launch(driver, app_name, data, pre_windows)
                    data = self._bring_launched_to_front(driver, data)
                    return ToolOutcome(True, data.get("evidence") or f"Opened {data['app']}.", data)
                if action.tool == "app_focus":
                    win = str(args.get("app") or "")
                    pin = self._known_rust_target(action, win)
                    data = driver.focus(win, **pin)
                    return ToolOutcome(True, f"Focused {data['app']}.", data)
                if action.tool == "app_close":
                    win = str(args.get("app") or "")
                    pin = self._known_rust_target(action, win)
                    data = driver.close_app(win, **pin)
                    return ToolOutcome(True, f"Closed {data['app']}.", data)
                if action.tool == "app_controls":
                    win = str(args.get("window") or "")
                    res = driver.query_controls(win)
                    controls = res.get("controls") or res.get("elements") or []
                    label = str((res.get("window") or {}).get("title") if isinstance(res.get("window"), dict) else (res.get("window") or win))
                    data = {**res, "window": label, "count": len(controls), "controls": controls}
                    msg = str(data.get("summary") or "").strip() or f"Found {data['count']} control(s) in {label}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "app_click":
                    if "desired_state" in args:
                        data = driver.control_state(
                            str(args.get("window") or ""),
                            str(args.get("control") or ""),
                            str(args["desired_state"]),
                            expected_target=action.control_target,
                        )
                        if not data.get("verified"):
                            return ToolOutcome(False, data["evidence"], data, "unverified")
                        return ToolOutcome(True, data["evidence"], data)
                    win = str(args.get("window") or "")
                    ctrl = str(args.get("control") or "")
                    node = self._control_node(driver, win, ctrl)
                    if node is not None and node.get("id"):
                        data = driver.invoke_control(**self._element_verify_kwargs(node))
                        msg = str(data.get("message") or "").strip() or f"Clicked {ctrl} in {win}."
                        return ToolOutcome(True, msg, data)
                    return ToolOutcome(
                        False,
                        "Target control is not in the current snapshot cache; observe the window first.",
                        {},
                        "target_not_cached",
                    )
                if action.tool == "app_type":
                    win = str(args.get("window") or "")
                    ctrl = str(args.get("control") or "")
                    txt = str(args.get("text") or "")
                    replace = bool(args.get("replace", False))
                    node = self._control_node(driver, win, ctrl)
                    if node is None or not node.get("id"):
                        return ToolOutcome(
                            False,
                            "Target control is not in the current snapshot cache; observe the window first.",
                            {},
                            "target_not_cached",
                        )
                    if node.get("is_protected"):
                        return ToolOutcome(False, "Protected credential field.", {}, "protected_field")
                    if not replace and node.get("has_value"):
                        return ToolOutcome(
                            False,
                            "Field already contains text; pass replace=True to overwrite.",
                            {},
                            "value_exists",
                        )
                    call_args = {**self._element_verify_kwargs(node), "value": txt}
                    res = driver.client.call("set_value", call_args)
                    data = {
                        "window": win,
                        "control": str(node.get("name") or node.get("id")),
                        "element_id": str(node.get("id")),
                        "used_pattern": bool(res.get("used_pattern")),
                        "verified": bool(res.get("verified")),
                        "message": str(res.get("message") or "Set value on element via UIA ValuePattern."),
                        "center": res.get("center"),
                    }
                    return ToolOutcome(True, f"Typed into {data['control']} in {win}.", data)
                if action.tool == "list_windows":
                    data = driver.list_windows()
                    summary = str(data.get("summary") or "").strip()
                    if not summary:
                        wins = data.get("windows") or []
                        summary = ", ".join(str(w.get("title") or w.get("process") or w) for w in wins[:15]) or "none"
                        summary = f"Open windows ({len(wins)}): {summary}"
                    return ToolOutcome(True, summary, data)
                if action.tool == "app_inspect":
                    win = str(args.get("window") or "")
                    data = driver.observe(win).raw
                    self._record_observed(data)
                    self._sync_driver_epoch(driver)
                    return ToolOutcome(True, _snapshot_for_model(data, win), data)
                if action.tool == "window_manage":
                    win = str(args.get("app") or "")
                    pin = self._known_rust_target(action, win)
                    data = driver.manage_window(
                        win, str(args.get("action") or ""), str(args.get("side") or ""), **pin
                    )
                    summary = str(data.get("summary") or "").strip()
                    msg = summary or f"{data.get('action', args.get('action'))} on {data.get('app', args.get('app'))}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "app_hotkey":
                    win = str(args.get("window") or "")
                    raw_keys = args.get("keys")
                    keys = raw_keys if isinstance(raw_keys, list) else str(raw_keys or "")
                    pin = self._known_rust_target(action, win)
                    data = driver.hotkey(win, keys, **pin)
                    summary = str(data.get("summary") or "").strip()
                    msg = summary or str(data.get("evidence") or "").strip() or f"Pressed hotkey in {data.get('window', args.get('window'))}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "app_send_keys":
                    win = str(args.get("window") or "")
                    txt = str(args.get("text") or "")
                    pin = self._known_rust_target(action, win)
                    data = driver.send_keys(win, txt, press_enter=bool(args.get("press_enter", False)), **pin)
                    summary = str(data.get("summary") or "").strip()
                    msg = summary or str(data.get("evidence") or "").strip() or f"Sent keys to {data.get('window', win)}."
                    return ToolOutcome(True, msg, data)
                if action.tool == "app_snapshot":
                    win = str(args.get("window") or "")
                    data = driver.observe(win).raw
                    self._record_observed(data)
                    self._sync_driver_epoch(driver)
                    return ToolOutcome(True, _snapshot_for_model(data, win), data)
                if action.tool == "app_screenshot":
                    win = str(args.get("window") or "")
                    pin = self._known_rust_target(action, win)
                    data = driver.screenshot(win, **pin)
                    b64 = str(data.get("screenshot_b64") or data.get("image_b64") or "")
                    label = str(
                        data.get("window_title")
                        or data.get("app")
                        or data.get("foreground_app")
                        or data.get("window")
                        or win
                        or "screen"
                    )
                    if b64:
                        size = data.get("bytes")
                        msg = (
                            f"Captured screenshot of {label} ({size} bytes)."
                            if size is not None
                            else f"Captured screenshot of {label}."
                        )
                    else:
                        msg = f"Screenshot of {label} was empty."
                    return ToolOutcome(True, msg, data)
                if action.tool in self.point_tools and action.point_target is not None:
                    button = "right" if action.tool == "mouse_right_click" else str(args.get("button") or "left")
                    clicks = {"mouse_double_click": 2, "mouse_triple_click": 3}.get(action.tool, args.get("clicks", 1))
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    data = driver.click_point(
                        args.get("x"),
                        args.get("y"),
                        button=button,
                        clicks=clicks,
                        window=str(args.get("window") or ""),
                        **_pointer_extras(args),
                        expected_hwnd=expected_hwnd,
                        expected_pid=expected_pid,
                    )
                    return ToolOutcome(True, data.get("evidence") or f"Clicked at ({args.get('x')}, {args.get('y')}).", data)
                if action.tool in ("mouse_move", "mouse_right_click", "mouse_triple_click", "app_scroll", "app_wait", "screen_info"):
                    window = str(args.get("window") or "")
                    if action.tool == "screen_info":
                        data = driver.screen_info()
                    elif action.tool == "app_wait":
                        raw_timeout = args.get("timeout_ms")
                        if raw_timeout is None:
                            raw_s = args.get("timeout_s", 1.5)
                            try:
                                raw_timeout = int(float(raw_s) * 1000)
                            except (TypeError, ValueError):
                                raw_timeout = 1500
                        else:
                            try:
                                raw_timeout = int(raw_timeout)
                            except (TypeError, ValueError):
                                raw_timeout = 1500
                        timeout_ms = max(100, min(5000, raw_timeout))
                        raw_settle = args.get("settle_ms", 200)
                        try:
                            settle_ms = max(50, min(1000, int(raw_settle)))
                        except (TypeError, ValueError):
                            settle_ms = 200
                        data = driver.cv_wait_transition(timeout_ms=timeout_ms, settle_ms=settle_ms)
                        ok = bool(data.get("changed") or data.get("settled")) if ("changed" in data or "settled" in data) else data.get("ready") is not False
                        summary = (
                            "app_wait completed."
                            if ok
                            else "No visual transition detected before timeout."
                        )
                        return ToolOutcome(ok, summary, data, None if ok else "window_timeout")
                    elif action.tool == "app_scroll":
                        ids, err = self._approved_rust_target(action)
                        if err is not None or ids is None:
                            return err
                        expected_hwnd, expected_pid = ids
                        data = driver.scroll(
                            args.get("x") or 0,
                            args.get("y") or 0,
                            args.get("delta"),
                            window=window,
                            expected_hwnd=expected_hwnd,
                            expected_pid=expected_pid,
                        )
                    else:
                        ids, err = self._approved_rust_target(action)
                        if err is not None or ids is None:
                            return err
                        expected_hwnd, expected_pid = ids
                        if action.tool == "mouse_move":
                            data = driver.move(
                                args.get("x"),
                                args.get("y"),
                                window=window,
                                modifiers=args.get("modifiers"),
                                relative=args.get("relative"),
                                expected_hwnd=expected_hwnd,
                                expected_pid=expected_pid,
                            )
                        elif action.tool == "mouse_right_click":
                            data = driver.click_point(
                                args.get("x"),
                                args.get("y"),
                                button="right",
                                clicks=1,
                                window=window,
                                **_pointer_extras(args),
                                expected_hwnd=expected_hwnd,
                                expected_pid=expected_pid,
                            )
                        elif action.tool == "mouse_triple_click":
                            data = driver.click_point(
                                args.get("x"),
                                args.get("y"),
                                button="left",
                                clicks=3,
                                window=window,
                                **_pointer_extras(args),
                                expected_hwnd=expected_hwnd,
                                expected_pid=expected_pid,
                            )
                        else:
                            raise NotSupported(driver.platform, action.tool)
                    ok = data.get("ready") is not False
                    summary = str(data) if action.tool == "screen_info" else (
                        f"{action.tool} completed." if ok else "The requested window did not appear."
                    )
                    return ToolOutcome(ok, summary, data, None if ok else "window_timeout")
                if action.tool == "mouse_click":
                    btn = "left" if args.get("button") is None else str(args.get("button"))
                    clicks = 1 if args.get("clicks") is None else args.get("clicks")
                    win = str(args.get("window") or "")
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    data = driver.click_point(
                        args.get("x"),
                        args.get("y"),
                        button=btn,
                        clicks=clicks,
                        window=win,
                        **_pointer_extras(args),
                        expected_hwnd=expected_hwnd,
                        expected_pid=expected_pid,
                    )
                    where = f" in {data['window']}" if data.get("window") else ""
                    return ToolOutcome(
                        True,
                        f"Clicked {data.get('button', btn)} button at ({data.get('x')}, {data.get('y')}){where}.",
                        data,
                    )
                if action.tool == "mouse_double_click":
                    win = str(args.get("window") or "")
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    data = driver.click_point(
                        args.get("x"),
                        args.get("y"),
                        button="left",
                        clicks=2,
                        window=win,
                        expected_hwnd=expected_hwnd,
                        expected_pid=expected_pid,
                    )
                    where = f" in {data['window']}" if data.get("window") else ""
                    return ToolOutcome(
                        True,
                        f"Double-clicked at ({data.get('x')}, {data.get('y')}){where}.",
                        data,
                    )
                if action.tool == "draw_strokes":
                    win = str(args.get("window") or "")
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    strokes = list(args.get("strokes") or ())
                    restore_cursor = bool(args.get("restore_cursor", False))
                    try:
                        data = driver.draw_strokes(
                            strokes,
                            window=win,
                            expected_hwnd=expected_hwnd,
                            expected_pid=expected_pid,
                            restore_cursor=restore_cursor,
                        )
                    except AgentError as exc:
                        if exc.code not in ("invalid_args", "unsupported_op", "unknown_op", "invalid_request"):
                            raise
                        total_pts = 0
                        t0 = time.perf_counter()
                        for stroke in strokes:
                            pts = stroke.get("points") or ()
                            for i in range(len(pts) - 1):
                                driver.drag(
                                    pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                                    window=win,
                                    expected_hwnd=expected_hwnd,
                                    expected_pid=expected_pid,
                                )
                            total_pts += len(pts)
                        data = {
                            "strokes_sent": len(strokes),
                            "points_sent": total_pts,
                            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                            "fallback_drag": True,
                            "window": win,
                        }
                    return ToolOutcome(
                        True,
                        f"Drew {data.get('strokes_sent', len(strokes))} stroke(s) in {win}.",
                        data,
                    )
                if action.tool == "mouse_drag":
                    win = str(args.get("window") or "")
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    data = driver.drag(
                        args.get("x1"),
                        args.get("y1"),
                        args.get("x2"),
                        args.get("y2"),
                        window=win,
                        button=args.get("button"),
                        **_pointer_extras(args),
                        expected_hwnd=expected_hwnd,
                        expected_pid=expected_pid,
                    )
                    where = f" in {data['window']}" if data.get("window") else ""
                    return ToolOutcome(
                        True,
                        f"Dragged from ({data.get('x1')}, {data.get('y1')}) to ({data.get('x2')}, {data.get('y2')}){where}.",
                        data,
                    )
                if action.tool == "mouse_scroll":
                    win = str(args.get("window") or "")
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    data = driver.scroll(
                        args.get("x"),
                        args.get("y"),
                        args.get("delta"),
                        window=win,
                        modifiers=args.get("modifiers"),
                        horizontal=args.get("horizontal"),
                        restore_cursor=args.get("restore_cursor"),
                        expected_hwnd=expected_hwnd,
                        expected_pid=expected_pid,
                    )
                    where = f" in {data['window']}" if data.get("window") else ""
                    return ToolOutcome(
                        True,
                        f"Scrolled {data.get('delta')} at ({data.get('x')}, {data.get('y')}){where}.",
                        data,
                    )
                if action.tool == "paste_text":
                    win = str(args.get("window") or "")
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    restore_cb = True if args.get("restore_clipboard") is None else bool(args.get("restore_clipboard"))
                    data = driver.paste_text(
                        win,
                        str(args.get("text") or ""),
                        restore_clipboard=restore_cb,
                        expected_hwnd=expected_hwnd,
                        expected_pid=expected_pid,
                    )
                    return ToolOutcome(
                        True,
                        f"Pasted {data.get('bytes', 0)} byte(s) into {data.get('window', win)}.",
                        data,
                    )
                if action.tool == "run_steps":
                    win = str(args.get("window") or "")
                    ids, err = self._approved_rust_target(action)
                    if err is not None or ids is None:
                        return err
                    expected_hwnd, expected_pid = ids
                    stop_on_err = True if args.get("stop_on_error") is None else bool(args.get("stop_on_error"))
                    steps = list(args.get("steps") or ())
                    data = driver.run_steps(
                        win,
                        steps,
                        stop_on_error=stop_on_err,
                        expected_hwnd=expected_hwnd,
                        expected_pid=expected_pid,
                    )
                    completed = data.get("steps_completed", 0)
                    total = data.get("total_steps", len(steps))
                    where = data.get("window", win)
                    stopped = str(data.get("stopped_reason") or "")
                    if completed == total and not stopped:
                        return ToolOutcome(True, f"Completed {completed}/{total} step(s) in {where}.", data)
                    failed = next((r for r in data.get("results") or () if not r.get("ok")), {})
                    reason = stopped or str(failed.get("error") or "")
                    code, sep, detail = reason.partition(":")
                    return ToolOutcome(
                        False,
                        f"Completed {completed}/{total} step(s) in {where}; step {int(failed.get('index', completed)) + 1} "
                        f"failed: {detail if sep else reason or 'unknown error'} "
                        "Earlier steps already ran, so look at the window before trying again.",
                        data,
                        code if sep and code.isidentifier() else "step_failed",
                    )
            if action.tool == "shell_exec":
                from nikki.agent import shell

                cmd = str(args.get("command") or "")
                cwd = str(args.get("cwd") or "")
                timeout_s = 30 if args.get("timeout_s") is None else args.get("timeout_s")
                data = shell.shell_exec(cmd, cwd=cwd, timeout_s=timeout_s)
                ok = bool(data.get("ok"))
                err = None
                if not ok:
                    err = (
                        "timeout"
                        if data.get("timed_out")
                        else (str(data.get("error") or "") or f"exit_code_{data.get('exit_code')}")
                    )
                return ToolOutcome(ok, _shell_for_model(data), data, err)
            if action.tool == "clipboard_read":
                from nikki.agent.drivers import require_driver

                driver = require_driver(action.tool)
                data = driver.clipboard_read()
                preview = data["text"][:160] if data["text"] else "(empty)"
                return ToolOutcome(True, f"Clipboard: {preview}", data)
            if action.tool == "clipboard_write":
                from nikki.agent.drivers import require_driver

                driver = require_driver(action.tool)
                data = driver.clipboard_write(str(args.get("text") or ""))
                return ToolOutcome(True, f"Copied {data['length']} character(s) to the clipboard.", data)
            if action.tool == "package_install":
                from nikki.agent import apps

                data = apps.package_install(
                    str(args.get("manager") or ""),
                    str(args.get("package") or ""),
                    dry_run=bool(args.get("dry_run", False)),
                )
                ok = bool(data.get("ok"))
                err = None
                if not ok:
                    err = (
                        "timeout"
                        if data.get("timed_out")
                        else (str(data.get("error") or "") or f"exit_code_{data.get('exit_code')}")
                    )
                msg = str(data.get("summary") or "").strip() or (
                    f"Installed {data.get('package')} via {data.get('manager')}."
                    if ok
                    else str(data.get("error") or "Package install failed.")
                )
                return ToolOutcome(ok, msg, data, err)
        except AgentError as exc:
            if exc.code == "sidecar_crashed":
                self._clear_observed_cache()
            if exc.code == "protected_field":
                return ToolOutcome(False, "Protected credential field.", {}, "protected_field")
            return ToolOutcome(False, exc.message, {}, exc.code)
        return ToolOutcome(False, f"{action.tool} isn't available.", {}, "unknown_tool")

    def call(self, action: AgentAction) -> ToolOutcome:
        if action.tool in self.local:
            return self._local(action)
        if action.tool not in self.tools:
            return ToolOutcome(False, f"{action.tool} isn't available to the agent.", {}, "not_available")
        client = self._mcp()
        if hasattr(client, "provider_of"):
            from nikki.core.mcp.server_config import bundled_provider

            try:
                trusted = bundled_provider(action.tool, client.provider_of(action.tool))
            except Exception:
                trusted = False
            if not trusted:
                return ToolOutcome(
                    False,
                    f"'{action.tool}' isn't served by Nikki's own tool server right now.",
                    {},
                    "untrusted_provider",
                )
        from nikki.agent import gateway

        confirmed = bool(gateway.active_approval_for(action))
        try:
            text = client.call_tool_sync(action.tool, dict(action.args or {}), confirmed=confirmed)
        except Exception as exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.adapters:1524", exc)
            return ToolOutcome(False, f"{action.tool} failed ({type(exc).__name__}).", {}, "failed")
        text = str(text)
        stripped = text.lstrip()
        lowered = stripped.lower()
        is_wrong_tool = "is an app, not a file." in lowered
        is_mcp_error = (
            not stripped.startswith("<tool_output")
            or "unexpectedtoolerror" in lowered
            or "error executing tool " in lowered
            or is_wrong_tool
            or 'is_error="true"' in lowered
        )
        ok = not is_mcp_error
        err_code = "wrong_tool" if is_wrong_tool else (None if ok else "failed")
        return ToolOutcome(ok, text, {}, err_code)

    @staticmethod
    def _snapshot_windows_safe(driver: Any) -> dict[int, dict[str, Any]]:
        try:
            res = driver.list_windows(limit=100)
            wins = res.get("windows") if isinstance(res, dict) else ()
            out: dict[int, dict[str, Any]] = {}
            for w in wins or ():
                if isinstance(w, Mapping) and int(w.get("hwnd") or 0) > 0:
                    out[int(w["hwnd"])] = dict(w)
            return out
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.adapters:1551", _nikki_exc)
            return {}

    @staticmethod
    def _window_matches_app(win: Mapping[str, Any], app_name: str) -> bool:
        target = str(app_name or "").strip().lower()
        if not target:
            return False
        if target.endswith(".exe"):
            target = target[:-4].strip()
        title = str(win.get("title") or "").strip().lower()
        if title == "pop-uphost" and target != "pop-uphost":
            return False
        proc = str(win.get("process") or "").strip().lower()
        if proc.endswith(".exe"):
            proc = proc[:-4]
        proc_name = str(win.get("process_name") or "").strip().lower()
        if proc_name.endswith(".exe"):
            proc_name = proc_name[:-4]
        tokens = [t for t in target.split() if len(t) >= 2]
        if target in title or target == proc or target == proc_name:
            return True
        if proc and proc in target and len(proc) >= 3:
            return True
        if tokens and all(tok in title for tok in tokens):
            return True
        return False

    @staticmethod
    def _wait_briefly(driver: Any, wait_s: float) -> None:
        wait_fn = getattr(driver, "wait_window_event", None)
        if callable(wait_fn) and wait_s > 0:
            timeout_ms = max(100, min(5000, int(wait_s * 1000)))
            try:
                wait_fn("", timeout_ms=timeout_ms, poll_ms=50)
                return
            except AgentError as exc:
                if exc.code == "cancelled":
                    raise
        time.sleep(wait_s)

    @classmethod
    def _bring_launched_to_front(
        cls, driver: Any, data: Mapping[str, Any], *, attempts: int = 3, wait_s: float = 0.3
    ) -> dict[str, Any]:
        out = dict(data)
        hwnd, pid = int(out.get("hwnd") or 0), int(out.get("pid") or 0)
        if out.get("window_ready") is not True or out.get("in_front") is True or not hwnd or not pid:
            return out
        if not callable(getattr(driver, "focus", None)):
            return out
        out["in_front"] = False
        for attempt in range(attempts):
            if attempt:
                cls._wait_briefly(driver, wait_s)
            try:
                focused = driver.focus(str(out.get("window") or ""), expected_hwnd=hwnd, expected_pid=pid)
            except AgentError:
                continue
            if focused.get("verified") is True:
                out["in_front"] = True
                break
        return out

    @classmethod
    def _match_launched_window(
        cls,
        cur_windows: Mapping[int, Mapping[str, Any]],
        pre_windows: Mapping[int, Mapping[str, Any]],
        app_name: str,
    ) -> Optional[dict[str, Any]]:
        # 1) Prefer a newly created window matching app_name (Win32 or UWP).
        for hwnd, win in cur_windows.items():
            if hwnd not in pre_windows and cls._window_matches_app(win, app_name):
                return dict(win)
        # 2) Single-instance app brought to foreground (was not foreground pre-launch).
        for hwnd, win in cur_windows.items():
            prev = pre_windows.get(hwnd)
            if (
                prev is not None
                and cls._window_matches_app(win, app_name)
                and bool(win.get("is_foreground"))
                and not bool(prev.get("is_foreground"))
            ):
                return dict(win)
        return None

    @classmethod
    def _verify_app_launch(
        cls,
        driver: Any,
        app_name: str,
        data: Mapping[str, Any],
        pre_windows: Mapping[int, Mapping[str, Any]],
        *,
        timeout_s: float = 6.0,
        poll_s: float = 0.25,
    ) -> dict[str, Any]:
        out = dict(data)
        if out.get("verified") is True or out.get("sent") is False:
            return out
        if not callable(getattr(driver, "list_windows", None)):
            return out
        wait_fn = getattr(driver, "wait_window_event", None)
        event_available = callable(wait_fn)
        event_wait_used = False
        event_wake_count = 0
        event_fallback_reason = ""
        deadline = time.monotonic() + timeout_s
        matched: Optional[dict[str, Any]] = None
        while True:
            cur_windows = cls._snapshot_windows_safe(driver)
            matched = cls._match_launched_window(cur_windows, pre_windows, app_name)
            if matched is not None or time.monotonic() >= deadline:
                break
            remaining = max(0.0, deadline - time.monotonic())
            if remaining <= 0.0:
                break
            if event_available:
                # Stay safely below the sidecar IPC default timeout (2.5s) and wake early on WinEvent.
                wait_ms = max(100, min(1500, int(remaining * 1000)))
                try:
                    ev = wait_fn("", timeout_ms=wait_ms, poll_ms=100)
                    event_wait_used = True
                    if isinstance(ev, Mapping) and ev.get("changed"):
                        event_wake_count += 1
                    continue
                except AgentError as exc:
                    if exc.code == "cancelled":
                        raise
                    event_available = False
                    event_fallback_reason = exc.code or "wait_failed"
            time.sleep(min(poll_s, remaining))
        out["event_wait_used"] = event_wait_used
        out["event_wake_count"] = event_wake_count
        if event_fallback_reason:
            out["event_fallback_reason"] = event_fallback_reason
        if matched is not None:
            title = str(matched.get("title") or app_name)
            hwnd = int(matched.get("hwnd") or 0)
            pid = int(matched.get("pid") or 0)
            out.update({
                "verified": True,
                "window_ready": True,
                "in_front": bool(matched.get("is_foreground")),
                "hwnd": hwnd,
                "pid": pid,
                "window": title,
                "app": str(out.get("app") or app_name),
                "evidence": f"Launched '{app_name}' and observed window '{title}' (hwnd={hwnd}, pid={pid}).",
            })
            return out
        out.update({
            "verified": False,
            "window_ready": False,
            "evidence": f"Launch sent for '{app_name}', but no matching window appeared within {timeout_s:.1f}s.",
        })
        return out

    def run_office_skill(self, tool: str, args: Mapping[str, Any]) -> ToolOutcome:
        """Execute a pure-stdlib Office/Explorer skill handler inside allowed file roots."""
        from nikki.agent import files
        from nikki.agent.agent_common import AgentError
        from nikki.agent.skills import office_skills

        try:
            if tool == "excel_build_tsv":
                tsv = office_skills.build_excel_tsv(
                    args.get("rows") or (),
                    allow_formulas=bool(args.get("allow_formulas", False)),
                )
                return ToolOutcome(True, tsv, {"tsv": tsv, "verified": True})
            if tool == "explorer_plan_drop":
                plan = office_skills.plan_explorer_drop(
                    str(args.get("source_path") or ""),
                    str(args.get("target_folder") or ""),
                    source_bbox=tuple(args.get("source_bbox") or ()),
                    target_bbox=tuple(args.get("target_bbox") or ()),
                )
                return ToolOutcome(
                    True,
                    f"Planned drop from {plan.source_path} to {plan.target_folder} (approval required).",
                    {
                        "source_path": plan.source_path,
                        "target_folder": plan.target_folder,
                        "drag_from": list(plan.drag_from),
                        "drag_to": list(plan.drag_to),
                        "requires_approval": plan.requires_approval,
                        "verified": True,
                    },
                )
            if tool in ("excel_build_xlsx", "word_build_docx", "powerpoint_build_pptx"):
                raw_path = str(args.get("path") or "").strip()
                if not raw_path:
                    return ToolOutcome(False, f"{tool} requires a destination path.", {}, "invalid_args")
                target = files._resolve_editable(raw_path, must_exist=False)
                if target.exists() and not bool(args.get("overwrite", False)):
                    return ToolOutcome(False, f"File already exists: {target.name}. Pass overwrite=True to replace.", {}, "exists")
                if tool == "excel_build_xlsx":
                    blob = office_skills.build_xlsx_bytes(
                        args.get("rows") or (),
                        sheet_name=str(args.get("sheet_name") or "Sheet1"),
                        allow_formulas=bool(args.get("allow_formulas", False)),
                    )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(blob)
                    check = office_skills.verify_xlsx_bytes(target.read_bytes())
                elif tool == "word_build_docx":
                    blob = office_skills.build_docx_bytes(
                        title=str(args.get("title") or ""),
                        paragraphs=args.get("paragraphs") or (),
                        table_rows=args.get("table_rows") or (),
                    )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(blob)
                    check = office_skills.verify_docx_bytes(target.read_bytes())
                else:
                    blob = office_skills.build_pptx_bytes(args.get("slides") or ())
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(blob)
                    check = office_skills.verify_pptx_bytes(target.read_bytes())
                return ToolOutcome(
                    bool(check.get("verified")),
                    f"Wrote and verified {target.name} ({len(blob)} bytes).",
                    {"path": str(target), "file": target.name, "bytes": len(blob), **check},
                    None if check.get("verified") else "verify_failed",
                )
            return ToolOutcome(False, f"Unsupported office skill tool: {tool}.", {}, "unknown_tool")
        except (AgentError, ValueError, TypeError, OSError) as exc:
            code = getattr(exc, "code", None) or "failed"
            return ToolOutcome(False, str(exc), {"verified": False}, code)

    def context(self) -> dict:
        return {}
