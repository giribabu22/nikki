"""Seeing and using the controls inside a desktop app's window through
Windows UI Automation (M9, docs/NIKKI_UI_AUTOMATION_PLAN.md).

win32_windows finds the window; this module reads its control tree and acts
through each control's own automation patterns (Invoke, Toggle, Value, ...)
-- never by moving the mouse, so it can't fight the gesture controller.
Every public function returns a UIResult and never raises.

All UI Automation calls run on one daemon helper thread that owns its COM
apartment, behind a hard deadline: a hung app costs the caller a few
seconds and a "not responding" result, never a stuck command queue. A
helper that blows its deadline is abandoned and the next call gets a fresh
one. `uiautomation` is only imported on that thread, so this module loads
on machines without it.

Phase 0 findings encoded here:
  - typing is ValuePattern.SetValue only -- simulated keystrokes came out
    garbled -- and it refuses to overwrite a field that already has text
    unless told to replace it;
  - Chromium/Electron windows (VS Code) build their tree only after the
    first query, so a near-empty walk of one is retried once;
  - patterns come from GetPattern(PatternId.X): the typed helpers
    (GetValuePattern, ...) are missing on some control classes;
  - Notepad's "Save" lives in the File menu, so clicking falls back to
    searching the menu bar -- but never the window's System menu, whose
    items are Restore/Move/Close.

Window chrome (the title bar's Close/Minimize/Maximize/Restore) is never
clicked: the first live run of "click close in notepad" pressed the title
bar's Close and shut a window holding 19 tabs. Closing or resizing a window
is its own explicit action, not a side effect of "click X".
"""
from __future__ import annotations

import contextlib
import difflib
import importlib.util
import os
import queue
import re
import threading
import time
import unicodedata
from concurrent.futures import Future, wait
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from nikki.automation import ui_policy
from nikki.core import debug_log
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

_ENABLED_ENV = "NIKKI_UI_AUTOMATION"

READ_TIMEOUT_S = 6.0
ACTION_TIMEOUT_S = 8.0
_VERIFY_WINDOW_S = 1.5
_VERIFY_POLL_S = 0.15

_CHROMIUM_CLASS = "Chrome_WidgetWin_1"
_CHROMIUM_COLD_MAX = 25
_CHROMIUM_WARMUP_S = 1.5

_MAX_DEPTH = 30
_MAX_NODES = 3000
_LIST_LIMIT = 60
_MAX_MENUS_SEARCHED = 6
_MENU_OPEN_S = 0.4

_MATCH_CUTOFF = 0.6
_AMBIGUOUS_MARGIN = 0.05
_MAX_READ_CHARS = 2000

ACTIONABLE_TYPES = frozenset({
    "Button", "CheckBox", "ComboBox", "DataItem", "Document", "Edit",
    "Hyperlink", "ListItem", "MenuItem", "RadioButton", "SplitButton",
    "TabItem", "TreeItem",
})
_TEXT_TARGETS = ("Document", "Edit")
_CLICK_PATTERNS = ("Invoke", "Toggle", "SelectionItem", "ExpandCollapse")
_STATE_PATTERNS = {
    "Toggle": ("ToggleState", ("unchecked", "checked")),
    "SelectionItem": ("IsSelected", ("unselected", "selected")),
    "ExpandCollapse": ("ExpandCollapseState", ("collapsed", "expanded")),
}
_STATE_METHODS = {
    "checked": ("Toggle", "Toggle"), "unchecked": ("Toggle", "Toggle"),
    "selected": ("SelectionItem", "Select"),
    "expanded": ("ExpandCollapse", "Expand"), "collapsed": ("ExpandCollapse", "Collapse"),
}
_ELEMENT_PATTERNS = ("Invoke", "Toggle", "SelectionItem", "ExpandCollapse", "Value", "Text")
_WINDOW_CHROME = frozenset({"close", "minimize", "maximize", "minimise", "maximise", "restore"})
_SCROLLBAR_PARTS = frozenset({"line up", "line down", "line left", "line right", "page up", "page down",
                              "page left", "page right", "column left", "column right"})

_SHORTCUT_SUFFIX = re.compile(r"\s*\((?:ctrl|alt|shift|win|f\d+)\b[^)]*\)?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class ControlInfo:
    name: str
    control_type: str
    automation_id: str
    enabled: bool
    is_password: bool
    depth: int
    class_name: str = ""


@dataclass(frozen=True)
class UIElementNode:
    """Structured UI element descriptor with screen bounding rectangle and patterns."""

    name: str
    control_type: str
    automation_id: str
    rect: tuple[int, int, int, int] | None
    enabled: bool
    patterns: tuple[str, ...] = ()
    runtime_id: tuple[int, ...] = ()

    @property
    def center(self) -> tuple[int, int] | None:
        if self.rect is None:
            return None
        left, top, right, bottom = self.rect
        return ((left + right) // 2, (top + bottom) // 2)


@dataclass
class UIResult:
    ok: bool
    message: str
    verified: bool = False
    data: dict[str, Any] = field(default_factory=dict)


def enabled() -> bool:
    """Opt-in gate (same env pattern as NIKKI_APP_AWARENESS). The functions
    below don't check it -- the intents and planner tools that expose them
    do."""
    return os.getenv(_ENABLED_ENV, "false").strip().lower() == "true"


def available() -> bool:
    return os.name == "nt" and importlib.util.find_spec("uiautomation") is not None


def _uia():
    import uiautomation

    return uiautomation


class _Helper:
    def __init__(self) -> None:
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        threading.Thread(target=self._loop, name="nikki-uia", daemon=True).start()

    def _loop(self) -> None:
        try:
            apartment = _uia().UIAutomationInitializerInThread()
        except Exception:
            apartment = contextlib.nullcontext()
        with apartment:
            while True:
                job = self._jobs.get()
                if job is None:
                    return
                fn, fut = job
                try:
                    if fut.set_running_or_notify_cancel():
                        fut.set_result(fn())
                except BaseException as exc:
                    fut.set_exception(exc)
                finally:
                    # The worker can sit idle indefinitely. Release the input and result now.
                    del job, fn, fut

    def submit(self, fn: Callable[[], UIResult]) -> Future:
        fut: Future = Future()
        self._jobs.put((fn, fut))
        return fut

    def stop(self) -> None:
        """Discard queued actions. A running COM call can still finish."""
        while True:
            try:
                job = self._jobs.get_nowait()
            except queue.Empty:
                break
            if job is not None:
                job[1].cancel()
        self._jobs.put(None)


_helper: _Helper | None = None
_helper_lock = threading.Lock()


def _retire_helper(helper: _Helper) -> None:
    global _helper
    with _helper_lock:
        if _helper is helper:
            _helper = None
            helper.stop()


def _explain(exc: BaseException) -> str:
    if isinstance(exc, ImportError):
        return "UI Automation isn't installed -- pip install uiautomation."
    if isinstance(exc, _WindowGone):
        return "That window closed."
    text = str(exc).lower()
    if "-2147024891" in text or "access is denied" in text:
        return "That window is running as administrator, so I can't reach inside it."
    if "-2147220991" in text or "not available" in text or "element" in text:
        return "That control went away before I could use it."
    return "Something went wrong reading that window."


def _call(fn: Callable[[], UIResult], timeout: float, what: str,
          pending: Callable[[], UIResult | None] | None = None) -> UIResult:
    global _helper
    with _helper_lock:
        if _helper is None:
            _helper = _Helper()
        helper = _helper
        fut = helper.submit(fn)
    try:
        deadline = time.monotonic() + timeout
        while pending is not None and not fut.done() and time.monotonic() < deadline:
            wait([fut], timeout=min(_VERIFY_POLL_S, max(0, deadline - time.monotonic())))
            if not fut.done():
                observed = pending()
                if observed is not None:
                    _retire_helper(helper)
                    return observed
        return fut.result(timeout=max(0, deadline - time.monotonic()))
    except FutureTimeout:
        fut.cancel()
        _retire_helper(helper)
        debug_log.log("ui_automation", action="timeout", what=what, timeout_s=timeout)
        return UIResult(False, "That app isn't responding.", data={"error": "timeout"})
    except Exception as exc:
        debug_log.log("ui_automation", action="error", what=what, error=repr(exc))
        code = "unknown_delivery" if what in {"click_control", "type_into_control", "set_control_state"} else type(exc).__name__
        return UIResult(False, _explain(exc), data={"error": code})


def _with_window(window: str | int | WindowInfo, timeout: float, what: str,
                 fn: Callable[[WindowInfo], UIResult], read_only: bool = False,
                 pending: Callable[[], UIResult | None] | None = None) -> UIResult:
    if not available():
        return UIResult(False, "UI Automation isn't installed -- pip install uiautomation.",
                        data={"error": "unavailable"})
    win = _resolve(window)
    if win is None:
        return UIResult(False, f"I can't find a window for {window}.", data={"error": "no_window"})
    refusal = ui_policy.check(win, read_only=read_only)
    if refusal is not None:
        code, message = refusal
        debug_log.log("ui_automation", action="refused", what=what, reason=code, app=win.process)
        return UIResult(False, message, data={"error": code, "process": win.process})
    return _call(lambda: fn(win), timeout, what, pending)


def _resolve(window: str | int | WindowInfo) -> WindowInfo | None:
    if isinstance(window, WindowInfo):
        return window
    if isinstance(window, int):
        return win32_windows.window_info(window)
    matches = win32_windows.find_windows(str(window))
    return matches[0] if matches else None


class _WindowGone(Exception):
    pass


@dataclass
class _Node:
    info: ControlInfo
    control: Any
    order: int


def _type_name(control: Any) -> str:
    return (control.ControlTypeName or "").removesuffix("Control")


def _root(win: WindowInfo) -> Any:
    current = win32_windows.window_info(win.hwnd)
    if current is None or current.pid != win.pid:
        raise _WindowGone
    root = _uia().ControlFromHandle(win.hwnd)
    if root is None:
        raise _WindowGone
    return root


def _walk_once(root: Any) -> list[_Node]:
    nodes: list[_Node] = []
    walked = 0
    for control, depth in _uia().WalkControl(root, includeTop=False, maxDepth=_MAX_DEPTH):
        walked += 1
        try:
            info = ControlInfo(
                name=(control.Name or "").strip(),
                control_type=_type_name(control),
                automation_id=control.AutomationId or "",
                enabled=bool(control.IsEnabled),
                is_password=bool(getattr(control, "IsPassword", False)),
                depth=depth,
                class_name=getattr(control, "ClassName", "") or "",
            )
        except Exception:
            continue
        if info.name or info.control_type in _TEXT_TARGETS:
            nodes.append(_Node(info, control, walked))
        if walked >= _MAX_NODES:
            break
    return nodes


def _walk(win: WindowInfo, root: Any | None = None) -> list[_Node]:
    root = root if root is not None else _root(win)
    nodes = _walk_once(root)
    if win.class_name == _CHROMIUM_CLASS and len(nodes) <= _CHROMIUM_COLD_MAX:
        time.sleep(_CHROMIUM_WARMUP_S)
        nodes = _walk_once(root)
    return nodes


def _pattern(control: Any, name: str) -> Any:
    try:
        return control.GetPattern(getattr(_uia().PatternId, f"{name}Pattern"))
    except Exception:
        return None


def _bounding_rect(control: Any) -> tuple[int, int, int, int] | None:
    try:
        rect = getattr(control, "BoundingRectangle", None)
        if rect is None:
            return None
        if isinstance(rect, (tuple, list)) and len(rect) == 4:
            left, top, right, bottom = (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
        else:
            left = int(rect.left)
            top = int(rect.top)
            right = int(rect.right)
            bottom = int(rect.bottom)
        if right <= left or bottom <= top:
            return None
        return (left, top, right, bottom)
    except Exception:
        return None


def _supported_patterns(control: Any) -> tuple[str, ...]:
    found: list[str] = []
    for pname in _ELEMENT_PATTERNS:
        if _pattern(control, pname) is not None:
            found.append(pname)
    return tuple(found)


def _runtime_id(control: Any) -> tuple[int, ...]:
    try:
        raw = control.GetRuntimeId()
        return tuple(int(x) for x in raw) if raw else ()
    except Exception:
        return ()


def _to_element_node(node: _Node) -> UIElementNode:
    return UIElementNode(
        name=node.info.name,
        control_type=node.info.control_type,
        automation_id=node.info.automation_id,
        rect=_bounding_rect(node.control),
        enabled=node.info.enabled,
        patterns=_supported_patterns(node.control),
        runtime_id=_runtime_id(node.control),
    )


def _norm(text: str) -> str:
    text = _SHORTCUT_SUFFIX.sub("", text or "").replace("&", "")
    text = unicodedata.normalize("NFC", text).casefold()
    return " ".join("".join(c if c.isalnum() or unicodedata.category(c).startswith("M") else " "
                            for c in text).split())


def _score(query: str, name: str) -> float:
    if not query or not name:
        return 0.0
    if name == query:
        return 1.0
    if name.startswith(query + " "):
        return 0.9
    if f" {query} " in f" {name} ":
        return 0.8
    return difflib.SequenceMatcher(None, query, name).ratio()


def _is_nested_duplicate(node: _Node, other: _Node) -> bool:
    """Explorer's address bar is an Edit holding an Edit of the same name:
    one control to a person, two in the tree."""
    return (node.order == other.order + 1 and node.info.depth == other.info.depth + 1
            and _norm(node.info.name) == _norm(other.info.name))


def _pick(nodes: list[_Node], name: str, control_type: str | None,
          patterns: tuple[str, ...]) -> tuple[_Node | None, list[_Node]]:
    """(the one control `name` means, []) or (None, the candidates it could
    mean). Never guesses between near-equal matches."""
    query = _norm(name)
    want_type = (control_type or "").lower().removesuffix("control")
    scored = []
    for node in nodes:
        if want_type and node.info.control_type.lower() != want_type:
            continue
        score = _score(query, _norm(node.info.name))
        if score >= _MATCH_CUTOFF:
            scored.append((score, node))
    if not scored:
        return None, []
    scored.sort(key=lambda item: (-item[0], item[1].order))
    best = scored[0][0]
    margin = 0 if best == 1.0 else _AMBIGUOUS_MARGIN
    top = [node for score, node in scored if best - score <= margin]
    if patterns:
        capable = [n for n in top if any(_pattern(n.control, p) is not None for p in patterns)]
        top = capable or top
    top = sorted(top, key=lambda n: n.order)
    top = [n for i, n in enumerate(top) if not (i and _is_nested_duplicate(n, top[i - 1]))]
    if len(top) == 1:
        return top[0], []
    return None, top[:5]


def _is_window_chrome(node: _Node) -> bool:
    """Title-bar buttons. Win32 and WinUI apps parent them to a TitleBar;
    VS Code draws its own title bar, so its are only recognisable by name."""
    if node.info.control_type != "Button":
        return False
    if _norm(node.info.name) in _WINDOW_CHROME:
        return True
    try:
        return _type_name(node.control.GetParentControl()) == "TitleBar"
    except Exception:
        return False


def _text_target(nodes: list[_Node]) -> _Node | None:
    """The field "type into notepad" means with no field named: the first
    writable Document, else the first writable Edit."""
    for kind in _TEXT_TARGETS:
        for node in nodes:
            if node.info.control_type == kind and not node.info.is_password:
                vp = _pattern(node.control, "Value")
                if vp is not None and not vp.IsReadOnly:
                    return node
    return None


def _short(title: str) -> str:
    return title if len(title) <= 40 else title[:37] + "..."


def spoken_name(name: str) -> str:
    """A control name as Nikki says it: no "(Ctrl+J)" shortcut, at most 40
    characters."""
    return _short(_SHORTCUT_SUFFIX.sub("", name or "").strip())


def _not_found(name: str, candidates: list[_Node], win: WindowInfo) -> UIResult:
    if candidates:
        names = list(dict.fromkeys(c.info.name for c in candidates))
        if len(names) == 1:
            message = f"I see {len(candidates)} controls called {names[0]}, so I'm not sure which you mean."
        else:
            message = f"I see more than one match for {name}: {', '.join(names[:-1])} or {names[-1]}. Which one?"
        return UIResult(False, message,
                        data={"error": "ambiguous", "candidates": [asdict(c.info) for c in candidates]})
    return UIResult(False, f"I couldn't find {name} in {_short(win.title)}.", data={"error": "not_found"})


def _find_in_menus(win: WindowInfo, nodes: list[_Node], name: str,
                   control_type: str | None) -> tuple[_Node | None, list[_Node], Any]:
    """Open each menu-bar menu in turn and look inside. A hit is returned
    with its menu left open (clicking the item closes it) and that menu's
    ExpandCollapse pattern, so a refused click can close it again; a miss
    closes the menu. The System menu (Restore/Move/Close) is never searched."""
    menus = []
    for node in nodes:
        if node.info.control_type != "MenuItem" or len(menus) >= _MAX_MENUS_SEARCHED:
            continue
        try:
            bar = node.control.GetParentControl()
            if _type_name(bar) != "MenuBar" or (bar.Name or "").strip().lower() == "system":
                continue
        except Exception:
            continue
        if _pattern(node.control, "ExpandCollapse") is not None:
            menus.append(node)
    for menu in menus:
        ec = _pattern(menu.control, "ExpandCollapse")
        try:
            ec.Expand()
        except Exception:
            continue
        time.sleep(_MENU_OPEN_S)
        found, candidates = _pick(_walk(win), name, control_type, _CLICK_PATTERNS)
        if found is not None or candidates:
            if found is None:
                with contextlib.suppress(Exception):
                    ec.Collapse()
            return found, candidates, ec if found is not None else None
        with contextlib.suppress(Exception):
            ec.Collapse()
    return None, [], None


def _activate(control: Any) -> str | None:
    pattern = _pattern(control, "Invoke")
    if pattern is not None:
        pattern.Invoke()
        return "invoke"
    pattern = _pattern(control, "Toggle")
    if pattern is not None:
        pattern.Toggle()
        return "toggle"
    pattern = _pattern(control, "SelectionItem")
    if pattern is not None:
        pattern.Select()
        return "select"
    pattern = _pattern(control, "ExpandCollapse")
    if pattern is not None:
        if int(pattern.ExpandCollapseState) == 0:
            pattern.Expand()
        else:
            pattern.Collapse()
        return "expand"
    return None


def _snapshot(win: WindowInfo, control: Any) -> tuple:
    """Everything a click could visibly change: the window's title, the
    app's set of windows (a dialog opening), keyboard focus, and the
    control's own toggle/expand/selection/value state."""
    info = win32_windows.window_info(win.hwnd)
    app_windows = frozenset(w.hwnd for w in win32_windows.list_windows() if w.pid == win.pid)
    try:
        focused = _uia().GetFocusedControl()
        focus = (focused.Name, focused.ControlTypeName) if focused is not None else None
    except Exception:
        focus = None
    state = []
    for pattern_name, attr in (("Toggle", "ToggleState"), ("ExpandCollapse", "ExpandCollapseState"),
                               ("SelectionItem", "IsSelected"), ("Value", "Value")):
        pattern = _pattern(control, pattern_name)
        try:
            state.append(getattr(pattern, attr) if pattern is not None else None)
        except Exception:
            state.append("gone")
    return (info.title if info else None, app_windows, focus, tuple(state))


def _wait_for(check: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + _VERIFY_WINDOW_S
    while True:
        if check():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_VERIFY_POLL_S)


def _same_text(a: str, b: str) -> bool:
    def norm(s: str) -> str:
        return (s or "").replace("\r\n", "\n").replace("\r", "\n")

    return norm(a) == norm(b)


def _native_edit_selection(win: WindowInfo, field: Any, identity: tuple[int, ...], repair: bool) -> UIResult:
    """WinForms Edit can expose ValuePattern without TextPattern. Read offsets only."""
    import win32con
    import win32gui
    import win32process

    hwnd = field.NativeWindowHandle

    def matches() -> bool:
        return bool(hwnd and win32gui.GetForegroundWindow() == win.hwnd
                    and win32gui.GetAncestor(hwnd, win32con.GA_ROOT) == win.hwnd
                    and win32process.GetWindowThreadProcessId(hwnd)[1] == win.pid
                    and re.fullmatch(r"(?:Edit|WindowsForms\d+\.EDIT\..+)", win32gui.GetClassName(hwnd), re.I)
                    and not win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE) & win32con.ES_PASSWORD
                    and field.HasKeyboardFocus and tuple(field.GetRuntimeId()) == identity)

    def send(message: int, end: int = 0) -> int:
        ok, result = win32gui.SendMessageTimeout(hwnd, message, 0, end, win32con.SMTO_ABORTIFHUNG, 100)
        if not ok:
            raise TimeoutError("Edit control timed out")
        return result

    if not matches():
        return UIResult(False, "No matching edit field.")
    length = send(win32con.WM_GETTEXTLENGTH)
    # The packed EM_GETSEL return value uses two 16-bit offsets.
    if not 0 < length < 0xffff:
        return UIResult(False, "Selection unavailable or document empty.")
    offsets = send(win32con.EM_GETSEL)
    corrected = False
    if (repair and offsets >= 0 and offsets & 0xffff == offsets >> 16
            and ui_policy.check(win, read_only=False, include_launch_policy=True) is None
            and matches() and send(win32con.EM_GETSEL) == offsets and send(win32con.WM_GETTEXTLENGTH) == length):
        send(win32con.EM_SETSEL, length)
        corrected = True
        offsets = send(win32con.EM_GETSEL)
    selected = offsets == length << 16 and send(win32con.WM_GETTEXTLENGTH) == length and matches()
    return UIResult(True, "Checked selection.", verified=selected,
                    data={"identity": identity, "corrected": corrected, "method": "win32"})


def text_selection(window: WindowInfo, *, select_if_empty: tuple[int, ...] = ()) -> UIResult:
    """Compare selection endpoints without reading or recording document text."""
    def run(win: WindowInfo) -> UIResult:
        field = _uia().GetFocusedControl()
        if (not field or field.ProcessId != win.pid or field.IsPassword
                or _type_name(field) not in _TEXT_TARGETS
                or field.GetTopLevelControl().NativeWindowHandle != win.hwnd):
            return UIResult(False, "Focus changed.")
        identity = tuple(field.GetRuntimeId() or ())
        if not identity or (select_if_empty and identity != select_if_empty):
            return UIResult(False, "No matching text field.")
        pattern = _pattern(field, "Text")
        if pattern is None:
            if _type_name(field) == "Edit" and os.name == "nt":
                return _native_edit_selection(win, field, identity, bool(select_if_empty))
            return UIResult(False, "Selection information unavailable.")
        document = pattern.DocumentRange
        selection = pattern.GetSelection()
        if len(selection) != 1 or document.CompareEndpoints(0, document, 1) == 0:
            return UIResult(False, "Selection unavailable or document empty.")
        corrected = False
        if (select_if_empty and selection[0].CompareEndpoints(0, selection[0], 1) == 0
                and field.HasKeyboardFocus and ui_policy.check(win, read_only=False, include_launch_policy=True) is None):
            document.Select()
            corrected = True
            selection = pattern.GetSelection()
        selected = len(selection) == 1 and document.Compare(selection[0]) and field.HasKeyboardFocus
        return UIResult(True, "Checked selection.", verified=selected,
                        data={"identity": identity, "corrected": corrected, "method": "uia"})

    return _with_window(window, READ_TIMEOUT_S, "selection", run, read_only=True)


def _state(pattern: Any, kind: str) -> str | None:
    attr, labels = _STATE_PATTERNS[kind]
    try:
        value = getattr(pattern, attr)
        if isinstance(value, int) and value in (0, 1):
            return labels[value]
    except Exception:
        pass
    return None  # Indeterminate, partially expanded, leaf or unavailable.


def _states(control: Any, patterns: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(state for kind in _STATE_PATTERNS if kind in patterns
                 if (state := _state(_pattern(control, kind), kind)))


def control_state(window: WindowInfo, name: str, desired: str, *, inspect_only: bool = False,
                  expected: dict | None = None) -> UIResult:
    """Resolve one exact label and use only the requested UIA pattern, never Invoke or a coordinate."""
    def fail(code: str, message: str) -> UIResult:
        return UIResult(False, message, data={"error": code})

    if desired not in _STATE_METHODS or not name.strip():
        return fail("invalid_state", "Specify an exact control name and a supported state.")
    kind, method = _STATE_METHODS[desired]
    label = unicodedata.normalize("NFC", name.strip()).casefold()

    def run(win: WindowInfo) -> UIResult:
        matches = [n for n in _walk(win) if unicodedata.normalize("NFC", n.info.name).casefold() == label]
        if len(matches) != 1:
            return _not_found(name, matches[:5], win)
        node = matches[0]
        refusal = _click_refusal(node, name, allow_destructive=False)
        if refusal:
            return refusal
        control = node.control
        if node.info.is_password or control.IsOffscreen:
            return fail("unavailable", "The control is hidden or protected.")
        pattern = _pattern(control, kind)
        before = _state(pattern, kind)
        if before is None:
            return fail("unsupported_state", "The control doesn't expose a definite state for this operation.")
        runtime_id = tuple(control.GetRuntimeId() or ())

        def same_control() -> bool:
            current = win32_windows.window_info(win.hwnd)
            return bool(current and current.pid == win.pid and runtime_id
                        and control.ProcessId == win.pid and control.GetTopLevelControl().NativeWindowHandle == win.hwnd
                        and tuple(control.GetRuntimeId() or ()) == runtime_id
                        and (control.Name or "").strip() == node.info.name and control.IsEnabled
                        and not control.IsPassword and not control.IsOffscreen)

        target = {"hwnd": win.hwnd, "pid": win.pid, "title": win.title, "type": win.process,
                  "role": node.info.control_type, "name": node.info.name, "tag": "desktop_control",
                  "automation_id": node.info.automation_id, "runtime_id": runtime_id,
                  "rect": _bounding_rect(control), "state": before}
        if not same_control() or (expected is not None and target != expected):
            return fail("stale_target", "The control or its state changed. No input sent.")
        if inspect_only:
            return UIResult(True, "Located control.", verified=True, data=target)
        data = {"before": before, "desired_state": desired, "state": before, "delivered": False, "changed": False}
        if before == desired:
            return UIResult(True, f"Already {desired}. No input needed.", verified=True, data=data)
        denied = ui_policy.check(win, read_only=False, include_launch_policy=True)
        if denied:
            return fail(*denied)
        if not same_control() or _state(pattern, kind) != before:
            return fail("stale_target", "The target changed before dispatch.")
        getattr(pattern, method)()
        data["delivered"] = True

        def confirmed() -> bool:
            data["state"] = _state(pattern, kind) if same_control() else None
            return data["state"] == desired

        verified = _wait_for(confirmed)
        data["changed"] = data["state"] != before if data["state"] is not None else None
        message = f"Confirmed {desired}." if verified else "Input sent. The requested state wasn't confirmed."
        return UIResult(True, message, verified=verified, data=data)

    return _with_window(window, READ_TIMEOUT_S if inspect_only else ACTION_TIMEOUT_S,
                        "inspect_control_state" if inspect_only else "set_control_state", run, read_only=inspect_only)


def point_target(window: WindowInfo, x: int, y: int) -> UIResult:
    """Read the exposed control under a native screen point without invoking it."""
    def run(win: WindowInfo) -> UIResult:
        control = _uia().ControlFromPoint(x, y)
        if (control is None or control.ProcessId != win.pid or not control.IsEnabled
                or control.IsPassword or control.IsOffscreen):
            return UIResult(False, "I can't confirm this control.", data={"error": "stale_target"})
        rect = _bounding_rect(control)
        if not rect or not (rect[0] <= x < rect[2] and rect[1] <= y < rect[3]):
            return UIResult(False, "That control moved.", data={"error": "stale_target"})
        return UIResult(True, "Located control.", data={
            "hwnd": win.hwnd, "pid": win.pid, "name": (control.Name or "").strip(),
            "control_type": _type_name(control), "automation_id": control.AutomationId or "",
            "rect": rect, "runtime_id": tuple(control.GetRuntimeId() or ()),
            "states": _states(control, tuple(_STATE_PATTERNS)),
        })

    return _with_window(window, READ_TIMEOUT_S, "point_target", run, read_only=True)


def list_controls(window: str | int | WindowInfo, limit: int = _LIST_LIMIT) -> UIResult:
    """The named, actionable controls in a window (buttons, menu items,
    tabs, fields, list items, ...), in tree order, at most `limit`."""

    def run(win: WindowInfo) -> UIResult:
        tree = _walk(win)
        nodes = [n for n in tree if n.info.control_type in ACTIONABLE_TYPES
                 and _norm(n.info.name) not in _SCROLLBAR_PARTS]
        shown = [asdict(n.info) for n in nodes[:limit]]
        elements = [asdict(_to_element_node(n)) for n in nodes[:limit]]
        for node, item, element in zip(nodes, shown, elements):
            if not node.info.is_password and (states := _states(node.control, element["patterns"])):
                item["states"] = states
        for node in tree:
            if len(elements) >= limit:
                break
            info = node.info
            if info.is_password or not info.name:
                continue
            rect = _bounding_rect(node.control)
            if rect and not getattr(node.control, "IsOffscreen", False):
                elements.append({
                    **asdict(info),
                    "rect": rect,
                    "patterns": _supported_patterns(node.control),
                    "runtime_id": tuple(node.control.GetRuntimeId() or ()),
                })
        return UIResult(True, f"I can see {len(nodes)} controls in {_short(win.title)}.",
                        verified=True,
                        data={"window": win.title, "process": win.process, "controls": shown,
                              "elements": elements, "truncated": len(nodes) > limit})

    return _with_window(window, READ_TIMEOUT_S, "list_controls", run, read_only=True)


def inspect_window(window: str | int | WindowInfo, limit: int = 15) -> UIResult:
    """Inspects a window's structure in one pass: open tabs, visible text, and
    actionable controls. Safe and read-only."""

    def run(win: WindowInfo) -> UIResult:
        nodes = _walk(win)
        tabs = [n.info.name for n in nodes if n.info.control_type == "TabItem" and n.info.name]

        text = ""
        for n in nodes:
            if n.info.control_type in _TEXT_TARGETS or n.info.control_type == "Text":
                if n.info.is_password:
                    continue
                tp = _pattern(n.control, "Text")
                if tp is not None:
                    try:
                        text = tp.DocumentRange.GetText(_MAX_READ_CHARS + 1)
                    except Exception:
                        pass
                if not text:
                    vp = _pattern(n.control, "Value")
                    if vp is not None:
                        try:
                            text = vp.Value or ""
                        except Exception:
                            pass
                if text and text.strip():
                    break

        controls = [
            f"{n.info.control_type}: {spoken_name(n.info.name)}"
            for n in nodes
            if n.info.control_type in ("Button", "MenuItem", "ComboBox", "Hyperlink") and n.info.name
        ][:limit]
        element_nodes = [
            n for n in nodes
            if n.info.control_type in ACTIONABLE_TYPES
            and _norm(n.info.name) not in _SCROLLBAR_PARTS
            and (n.info.name or n.info.control_type in _TEXT_TARGETS)
        ][:limit]
        elements = [asdict(_to_element_node(n)) for n in element_nodes]

        return UIResult(
            True,
            f"Inspected {_short(win.title)}.",
            verified=True,
            data={
                "window": win.title,
                "process": win.process,
                "tabs": tabs,
                "text": text[:_MAX_READ_CHARS],
                "controls": controls,
                "elements": elements,
            },
        )

    return _with_window(window, READ_TIMEOUT_S, "inspect_window", run, read_only=True)


def find_control(window: str | int | WindowInfo, name: str, control_type: str | None = None) -> UIResult:
    """Locate one control by its spoken name: exact, then prefix, then whole
    word, then fuzzy. Near-equal matches come back as candidates instead."""

    def run(win: WindowInfo) -> UIResult:
        node, candidates = _pick(_walk(win), name, control_type, ())
        if node is None:
            return _not_found(name, candidates, win)
        return UIResult(True, f"Found {node.info.name}.", verified=True,
                        data={"window": win.title, "control": asdict(node.info),
                              "element": asdict(_to_element_node(node))})

    return _with_window(window, READ_TIMEOUT_S, "find_control", run, read_only=True)


def _click_refusal(node: _Node, name: str, allow_destructive: bool) -> UIResult | None:
    """Why this control must not be clicked, checked before anything is
    touched: window chrome, a destructive control not asked for exactly, or
    a disabled one."""
    label = node.info.name
    if _is_window_chrome(node):
        return UIResult(False, f"That's the window's own {label} button. I don't click those.",
                        data={"error": "window_chrome", "control": asdict(node.info)})
    if ui_policy.is_destructive(label) and not (allow_destructive and _norm(label) == _norm(name)):
        return UIResult(False, f"The closest match is {spoken_name(label)}, which I only click "
                               f"when you ask for it by its exact name.",
                        data={"error": "destructive", "control": asdict(node.info)})
    if not node.info.enabled:
        return UIResult(False, f"{label} is greyed out right now.", data={"error": "disabled"})
    return None


def _new_modal(win: WindowInfo, previous: frozenset[int]) -> bool:
    try:
        import win32con
        import win32gui
        import win32process

        active = win32gui.GetForegroundWindow()
        if active and active not in previous:
            pid = win32process.GetWindowThreadProcessId(active)[1]
            if pid == win.pid:
                owner = win32gui.GetWindow(active, win32con.GW_OWNER)
                if owner == win.hwnd and not win32gui.IsWindowEnabled(win.hwnd):
                    return True
        for hwnd in win32_windows.list_windows():
            if hwnd.hwnd in previous or hwnd.pid != win.pid:
                continue
            if not win32gui.IsWindowVisible(hwnd.hwnd):
                continue
            owner = win32gui.GetWindow(hwnd.hwnd, win32con.GW_OWNER)
            if owner == win.hwnd and not win32gui.IsWindowEnabled(win.hwnd):
                return True
    except Exception:
        pass
    return False


def _readout_signature(nodes: list[_Node]) -> tuple[tuple[str, str, str], ...]:
    """Lightweight signature of visible text/status readouts (e.g. Calculator
    display, status bars) so clicks that update a separate label instead of
    the window title, focus, or clicked button state are still verified."""
    return tuple(
        (n.info.control_type, n.info.automation_id, n.info.name)
        for n in nodes
        if n.info.control_type in ("Text", "StatusBar") and n.info.name and not n.info.is_password
    )


def click_control(window: str | int | WindowInfo, name: str, control_type: str | None = None,
                  allow_destructive: bool = False) -> UIResult:
    """Press, toggle, select or expand a control through its automation
    pattern, then watch up to _VERIFY_WINDOW_S for a visible effect.
    ok=True, verified=False means it was clicked but nothing observable
    changed -- reported as such, never as success.

    A destructive-sounding control (ui_policy.is_destructive: Delete, Close
    Tab, Don't save, ...) is only clicked when the caller allows it -- the
    user said that word and confirmed -- and only on an exact-name match,
    so "click clothes" can never land on "Close"."""

    invoking = None

    def modal_result() -> UIResult | None:
        if invoking is None:
            return None
        win, previous, info = invoking
        if _new_modal(win, previous):
            return UIResult(True, "The app opened a dialog.", verified=True,
                            data={"window": win.title, "control": asdict(info), "how": "invoke", "dialog_opened": True})
        return None

    def run(win: WindowInfo) -> UIResult:
        nonlocal invoking
        nodes = _walk(win)
        node, candidates = _pick(nodes, name, control_type, _CLICK_PATTERNS)
        opened_menu = None
        if node is None and not candidates:
            node, candidates, opened_menu = _find_in_menus(win, nodes, name, control_type)
        if node is None:
            return _not_found(name, candidates, win)
        refusal = _click_refusal(node, name, allow_destructive)
        if refusal is None:
            before = _snapshot(win, node.control)
            before_readout = _readout_signature(nodes)
            invoking = (win, before[1], node.info)
            how = _activate(node.control)
            if how is None:
                refusal = UIResult(False, f"I found {node.info.name}, but it isn't something I can click.",
                                   data={"error": "not_clickable", "control": asdict(node.info)})
        if refusal is not None:
            if opened_menu is not None:
                with contextlib.suppress(Exception):
                    opened_menu.Collapse()
            return refusal
        label = node.info.name
        pressed = (node.info.name, f"{node.info.control_type}Control")

        def changed() -> bool:
            after = _snapshot(win, node.control)
            if after[2] == pressed:
                after = (after[0], after[1], before[2], after[3])
            if after != before:
                return True
            if before_readout:
                try:
                    return _readout_signature(_walk(win)) != before_readout
                except Exception:
                    return False
            return False

        verified = _wait_for(changed)
        info = win32_windows.window_info(win.hwnd)
        data = {"window": win.title, "control": asdict(node.info), "how": how,
                "title_after": info.title if info else None}
        if verified:
            return UIResult(True, f"Clicked {label}.", verified=True, data=data)
        return UIResult(True, f"I clicked {label}, but I couldn't see anything change.", data=data)

    return _with_window(window, ACTION_TIMEOUT_S, "click_control", run, pending=modal_result)


def type_into_control(window: str | int | WindowInfo, name: str | None, text: str,
                      replace: bool = False) -> UIResult:
    """Set a field's text (ValuePattern.SetValue -- the only typing path;
    keystrokes proved unreliable) and read it back. `name=None` means the
    window's main text area. Refuses password and read-only fields, and
    refuses to overwrite existing text unless `replace` -- SetValue swaps
    the whole contents, which in a Notepad tab would erase someone's notes."""

    def run(win: WindowInfo) -> UIResult:
        nodes = _walk(win)
        if name:
            node, candidates = _pick(nodes, name, None, ("Value",))
            if node is None:
                return _not_found(name, candidates, win)
        else:
            node = _text_target(nodes)
            if node is None:
                return UIResult(False, f"I don't see a text box in {_short(win.title)}.",
                                data={"error": "not_found"})
        label = node.info.name or "the text box"
        if node.info.is_password:
            return UIResult(False, "That's a password field. I don't type into those.",
                            data={"error": "password"})
        vp = _pattern(node.control, "Value")
        if vp is None:
            return UIResult(False, f"I can't type into {label}.", data={"error": "not_editable"})
        if vp.IsReadOnly:
            return UIResult(False, f"{label} is read-only.", data={"error": "read_only"})
        existing = vp.Value or ""
        if existing.strip() and not replace:
            return UIResult(False, f"{label} already has text in it, and typing would replace it.",
                            data={"error": "has_text", "existing_chars": len(existing)})
        vp.SetValue(text)
        verified = _wait_for(lambda: _same_text(vp.Value, text))
        data = {"window": win.title, "control": asdict(node.info), "chars": len(text),
                "replaced_chars": len(existing)}
        if verified:
            return UIResult(True, f"Typed it into {label}.", verified=True, data=data)
        return UIResult(True, f"I typed into {label}, but what's there now doesn't match.", data=data)

    return _with_window(window, ACTION_TIMEOUT_S, "type_into_control", run)


def read_control(window: str | int | WindowInfo, name: str | None = None) -> UIResult:
    """A control's text (its value, else its text, else its name), capped at
    _MAX_READ_CHARS. `name=None` reads the main text area. Never reads
    password fields."""

    def run(win: WindowInfo) -> UIResult:
        nodes = _walk(win)
        if name:
            node, candidates = _pick(nodes, name, None, ())
            if node is None:
                return _not_found(name, candidates, win)
        else:
            node = _text_target(nodes) or next(
                (n for n in nodes if n.info.control_type in _TEXT_TARGETS), None)
            if node is None:
                return UIResult(False, f"I don't see any text in {_short(win.title)}.",
                                data={"error": "not_found"})
        if node.info.is_password:
            return UIResult(False, "That's a password field. I don't read those.",
                            data={"error": "password"})
        value = None
        vp = _pattern(node.control, "Value")
        if vp is not None:
            value = vp.Value
        if not value:
            tp = _pattern(node.control, "Text")
            if tp is not None:
                value = tp.DocumentRange.GetText(_MAX_READ_CHARS + 1)
        if not value and node.info.control_type not in _TEXT_TARGETS:
            value = node.info.name
        value = value or ""
        label = node.info.name or "the text box"
        message = f"Read {label}." if value else f"{label} is empty."
        return UIResult(True, message, verified=True,
                        data={"window": win.title, "control": asdict(node.info),
                              "value": value[:_MAX_READ_CHARS],
                              "truncated": len(value) > _MAX_READ_CHARS})

    return _with_window(window, READ_TIMEOUT_S, "read_control", run, read_only=True)
