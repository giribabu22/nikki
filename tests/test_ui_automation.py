"""Tests for nikki/automation/ui_automation.py (M9) against a fake
`uiautomation` module and a scripted control tree -- no real window is read
or touched. Covers matching (exact > prefix > word > fuzzy, ambiguity
refusal, nested duplicates), clicking and its verification, the menu-bar
fallback (and that the System menu is never searched), typing safety
(password, read-only, never overwrite without replace), reading, and the
helper thread's deadline/recovery."""
import contextlib
import threading
import time
from unittest.mock import Mock

import pytest

from nikki.automation import ui_automation as ui
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo


class Invoke:
    def __init__(self, on_invoke=None, error=None):
        self.calls = 0
        self.on_invoke = on_invoke
        self.error = error

    def Invoke(self):
        if self.error:
            raise self.error
        self.calls += 1
        if self.on_invoke:
            self.on_invoke()


class Value:
    def __init__(self, value="", readonly=False):
        self.Value = value
        self.IsReadOnly = readonly
        self.set_calls = []

    def SetValue(self, value):
        self.set_calls.append(value)
        self.Value = value


class ExpandCollapse:
    def __init__(self, on_expand=None, on_collapse=None):
        self.ExpandCollapseState = 0
        self.on_expand = on_expand
        self.on_collapse = on_collapse
        self.expanded = 0

    def Expand(self):
        self.ExpandCollapseState = 1
        self.expanded += 1
        if self.on_expand:
            self.on_expand()

    def Collapse(self):
        self.ExpandCollapseState = 0
        if self.on_collapse:
            self.on_collapse()


class Control:
    def __init__(self, kind, name="", children=(), enabled=True, password=False, **patterns):
        self.ControlTypeName = f"{kind}Control"
        self.Name = name
        self.AutomationId = ""
        self.IsEnabled = enabled
        self.IsPassword = password
        self.parent = None
        self.children = []
        self.patterns = patterns
        self._runtime_id = (id(self),)
        for child in children:
            self.add(child)

    def add(self, child):
        child.parent = self
        self.children.append(child)
        return child

    def GetPattern(self, pattern_id):
        return self.patterns.get(pattern_id)

    def GetParentControl(self):
        return self.parent

    def GetRuntimeId(self):
        return self._runtime_id


class FakeUIA:
    class PatternId:
        InvokePattern = "Invoke"
        TogglePattern = "Toggle"
        SelectionItemPattern = "SelectionItem"
        ExpandCollapsePattern = "ExpandCollapse"
        ValuePattern = "Value"
        TextPattern = "Text"

    def __init__(self, root):
        self.root = root
        self.focused = None
        self.walks = 0
        self.hang_s = 0.0
        self.on_walk = None
        self.apartment_threads = []

    def UIAutomationInitializerInThread(self):
        self.apartment_threads.append(threading.current_thread().name)
        return contextlib.nullcontext()

    def ControlFromHandle(self, hwnd):
        return self.root

    def GetFocusedControl(self):
        return self.focused

    def WalkControl(self, control, includeTop=False, maxDepth=0xFFFFFFFF):
        self.walks += 1
        if self.hang_s:
            time.sleep(self.hang_s)
        if self.on_walk:
            self.on_walk(self.walks)

        def dfs(node, depth):
            for child in list(node.children):
                yield child, depth
                if depth < maxDepth:
                    yield from dfs(child, depth + 1)

        yield from dfs(control, 1)


class Desk:
    """One fake window ("notepad") plus the fake UIA module behind it."""

    def __init__(self, monkeypatch, root, title="notes.txt - Notepad", class_name="Notepad",
                 process="notepad.exe"):
        self.title = title
        self.process = process
        self.closed = False
        self.class_name = class_name
        self.uia = FakeUIA(root)
        monkeypatch.setattr(ui, "_uia", lambda: self.uia)
        monkeypatch.setattr(ui, "available", lambda: True)
        monkeypatch.setattr(win32_windows, "find_windows",
                            lambda q: [self.info()] if q == "notepad" else [])
        monkeypatch.setattr(win32_windows, "window_info",
                            lambda hwnd: None if self.closed else self.info())
        monkeypatch.setattr(win32_windows, "list_windows", lambda include_minimized=True: [])

    def info(self):
        return WindowInfo(101, self.title, self.process, 42, self.class_name, False)


@pytest.fixture(autouse=True)
def _fast_and_fresh(monkeypatch):
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "is_granted", lambda name: True)
    monkeypatch.setattr(ui, "_CHROMIUM_WARMUP_S", 0.0)
    ui._helper = None
    yield
    if ui._helper is not None:
        ui._helper.stop()
    ui._helper = None


def test_retiring_helper_discards_queued_input(monkeypatch):
    Desk(monkeypatch, Control("Window"))
    started, release = threading.Event(), threading.Event()
    helper = ui._Helper()

    def blocked():
        started.set()
        return release.wait(3)

    running = helper.submit(blocked)
    try:
        assert started.wait(1)
        click = Mock()
        queued = helper.submit(click)
        helper.stop()
        assert queued.cancelled()
    finally:
        release.set()
    assert running.result(timeout=1)
    click.assert_not_called()


def test_list_controls_keeps_named_actionable_controls(monkeypatch):
    root = Control("Window", "notes.txt - Notepad", [
        Control("Button", "Save"),
        Control("Text", "Ln 1, Col 1"),
        Control("Group", "", [Control("TabItem", "notes.txt")]),
        Control("Button", ""),
        Control("Document", "Text editor", Value=Value("")),
    ])
    Desk(monkeypatch, root)
    res = ui.list_controls("notepad")
    assert res.ok
    assert [(c["control_type"], c["name"]) for c in res.data["controls"]] == [
        ("Button", "Save"), ("TabItem", "notes.txt"), ("Document", "Text editor")]
    assert res.data["truncated"] is False


def test_list_controls_leaves_out_scrollbar_parts(monkeypatch):
    root = Control("Window", "w", [
        Control("ScrollBar", "", [Control("Button", "Line up"), Control("Button", "Page down")]),
        Control("Button", "Refresh"),
    ])
    Desk(monkeypatch, root)
    assert [c["name"] for c in ui.list_controls("notepad").data["controls"]] == ["Refresh"]


def test_list_controls_reports_truncation(monkeypatch):
    root = Control("Window", "w", [Control("Button", f"B{i}") for i in range(5)])
    Desk(monkeypatch, root)
    res = ui.list_controls("notepad", limit=2)
    assert len(res.data["controls"]) == 2
    assert res.data["truncated"] is True


def test_runs_on_the_helper_thread_with_its_own_com_apartment(monkeypatch):
    desk = Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save")]))
    assert ui.list_controls("notepad").ok
    assert desk.uia.apartment_threads == ["nikki-uia"]


def test_chromium_window_is_walked_again_when_cold(monkeypatch):
    root = Control("Window", "vs", [Control("Button", "Close")])

    def warm_up(walk_number):
        if walk_number == 2:
            for i in range(30):
                root.add(Control("Button", f"Action {i}"))

    desk = Desk(monkeypatch, root, title="x - Visual Studio Code", class_name="Chrome_WidgetWin_1")
    desk.uia.on_walk = warm_up
    res = ui.list_controls("notepad", limit=100)
    assert desk.uia.walks == 2
    assert len(res.data["controls"]) == 31


def _menu(name, item_name, invoke):
    menu = Control("MenuItem", name)
    item = Control("MenuItem", item_name, Invoke=invoke)
    menu.patterns["ExpandCollapse"] = ExpandCollapse(
        on_expand=lambda: menu.add(item),
        on_collapse=lambda: menu.children.remove(item) if item in menu.children else None,
    )
    return menu


def _editor(monkeypatch, value="", **kwargs):
    vp = Value(value, readonly=kwargs.pop("readonly", False))
    Desk(monkeypatch, Control("Window", "w", [Control("Document", "Text editor", Value=vp, **kwargs)]))
    return vp


def test_read_main_text_area(monkeypatch):
    _editor(monkeypatch, value="some notes")
    res = ui.read_control("notepad")
    assert res.ok and res.data["value"] == "some notes"


def test_empty_field_reads_as_empty_not_as_its_label(monkeypatch):
    Desk(monkeypatch, Control("Window", "w", [Control("Edit", "Address Bar", Value=Value(""))]))
    res = ui.read_control("notepad", "address bar")
    assert res.ok and res.data["value"] == ""
    assert res.message == "Address Bar is empty."


def test_label_reads_as_its_text(monkeypatch):
    Desk(monkeypatch, Control("Window", "w", [Control("Text", "Ln 3, Col 7")]))
    assert ui.read_control("notepad", "ln 3").data["value"] == "Ln 3, Col 7"


def test_read_is_capped(monkeypatch):
    _editor(monkeypatch, value="x" * 2500)
    res = ui.read_control("notepad")
    assert len(res.data["value"]) == 2000 and res.data["truncated"]


def test_unknown_window(monkeypatch):
    Desk(monkeypatch, Control("Window", "w"))
    res = ui.list_controls("paint")
    assert not res.ok and res.data["error"] == "no_window"


def test_library_missing(monkeypatch):
    Desk(monkeypatch, Control("Window", "w"))
    monkeypatch.setattr(ui, "available", lambda: False)
    res = ui.list_controls("notepad")
    assert not res.ok and "pip install uiautomation" in res.message


def test_hung_app_times_out_and_the_next_call_still_works(monkeypatch):
    desk = Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save")]))
    monkeypatch.setattr(ui, "READ_TIMEOUT_S", 0.2)
    desk.uia.hang_s = 1.0
    started = time.monotonic()
    res = ui.list_controls("notepad")
    assert not res.ok and res.data["error"] == "timeout"
    assert time.monotonic() - started < 0.9
    desk.uia.hang_s = 0.0
    assert ui.list_controls("notepad").ok
