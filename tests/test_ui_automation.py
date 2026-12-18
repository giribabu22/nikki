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
    monkeypatch.setattr(ui, "_VERIFY_WINDOW_S", 0.2)
    monkeypatch.setattr(ui, "_VERIFY_POLL_S", 0.01)
    monkeypatch.setattr(ui, "_MENU_OPEN_S", 0.0)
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


def _find(monkeypatch, names, query, kind="Button"):
    Desk(monkeypatch, Control("Window", "w", [Control(kind, n, Invoke=Invoke()) for n in names]))
    return ui.find_control("notepad", query)


def test_exact_name_beats_prefix(monkeypatch):
    res = _find(monkeypatch, ["Save as", "Save"], "save")
    assert res.ok and res.data["control"]["name"] == "Save"


def test_near_equal_matches_are_not_guessed(monkeypatch):
    res = _find(monkeypatch, ["New tab", "New window"], "new")
    assert not res.ok
    assert res.data["error"] == "ambiguous"
    assert {c["name"] for c in res.data["candidates"]} == {"New tab", "New window"}


def test_two_controls_with_the_same_name_are_ambiguous(monkeypatch):
    res = _find(monkeypatch, ["Toggle Chat", "Toggle Chat"], "toggle chat")
    assert not res.ok
    assert "2 controls called Toggle Chat" in res.message


def test_shortcut_suffix_is_ignored(monkeypatch):
    res = _find(monkeypatch, ["Toggle Panel (Ctrl+J)", "Toggle Primary Side Bar (Ctrl+B)"], "toggle panel")
    assert res.ok and res.data["control"]["name"] == "Toggle Panel (Ctrl+J)"


def test_nested_duplicate_counts_as_one_control(monkeypatch):
    root = Control("Window", "w", [
        Control("Edit", "Address Bar", [Control("Edit", "Address Bar", Value=Value())], Value=Value()),
    ])
    Desk(monkeypatch, root)
    assert ui.find_control("notepad", "address bar").ok


def test_no_close_match_is_not_found(monkeypatch):
    res = _find(monkeypatch, ["Save", "Open"], "zebra")
    assert not res.ok and res.data["error"] == "not_found"


def test_click_invokes_and_verifies_a_visible_change(monkeypatch):
    desk = None

    def saved():
        desk.title = "notes.txt - Notepad"

    save = Invoke(on_invoke=saved)
    desk = Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save", Invoke=save)]),
                title="*notes.txt - Notepad")
    res = ui.click_control("notepad", "save")
    assert res.ok and res.verified
    assert save.calls == 1
    assert res.data["title_after"] == "notes.txt - Notepad"


def test_click_without_visible_effect_is_reported_unverified(monkeypatch):
    Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save", Invoke=Invoke())]))
    res = ui.click_control("notepad", "save")
    assert res.ok and not res.verified
    assert "couldn't see anything change" in res.message


def test_focus_moving_onto_the_pressed_button_is_not_an_effect(monkeypatch):
    desk = None
    button = None

    def take_focus():
        desk.uia.focused = button

    button = Control("Button", "Do nothing", Invoke=Invoke(on_invoke=take_focus))
    desk = Desk(monkeypatch, Control("Window", "w", [button]))
    res = ui.click_control("notepad", "do nothing")
    assert res.ok and not res.verified


def test_click_that_makes_its_control_vanish_is_still_verified(monkeypatch):
    class Vanishing(Control):
        gone = False

        def __getattribute__(self, attr):
            if attr == "ControlTypeName" and object.__getattribute__(self, "gone"):
                raise RuntimeError("COMError -2147220991 element not available")
            return object.__getattribute__(self, attr)

    root = Control("Window", "w")
    item = Vanishing("ListItem", "sub_a")

    def navigate():
        item.gone = True
        root.children.remove(item)
        desk.title = "sub_a - File Explorer"

    item.patterns["Invoke"] = Invoke(on_invoke=navigate)
    root.add(item)
    desk = Desk(monkeypatch, root, title="parent - File Explorer")
    res = ui.click_control("notepad", "sub_a")
    assert res.ok and res.verified


def test_focus_moving_elsewhere_still_counts(monkeypatch):
    desk = None
    other = Control("Edit", "Name")

    def focus_other():
        desk.uia.focused = other

    desk = Desk(monkeypatch, Control("Window", "w", [Control("Button", "Rename", Invoke=Invoke(on_invoke=focus_other)), other]))
    assert ui.click_control("notepad", "rename").verified


def test_british_spelling_of_caption_buttons_is_chrome(monkeypatch):
    buttons = {n: Invoke() for n in ("Minimise", "Maximise")}
    root = Control("Window", "w", [Control("Pane", "", [Control("Button", n, Invoke=i) for n, i in buttons.items()])])
    Desk(monkeypatch, root)
    for name in buttons:
        assert ui.click_control("notepad", name).data["error"] == "window_chrome"


def test_disabled_control_is_not_clicked(monkeypatch):
    save = Invoke()
    Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save", enabled=False, Invoke=save)]))
    res = ui.click_control("notepad", "save")
    assert not res.ok and res.data["error"] == "disabled"
    assert save.calls == 0


def test_control_without_a_click_pattern(monkeypatch):
    Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save")]))
    res = ui.click_control("notepad", "save")
    assert not res.ok and res.data["error"] == "not_clickable"


def test_ambiguous_click_does_nothing(monkeypatch):
    a, b = Invoke(), Invoke()
    Desk(monkeypatch, Control("Window", "w", [Control("Button", "New tab", Invoke=a),
                                              Control("Button", "New window", Invoke=b)]))
    res = ui.click_control("notepad", "new")
    assert not res.ok and res.data["error"] == "ambiguous"
    assert a.calls == b.calls == 0


def test_title_bar_close_is_never_clicked(monkeypatch):
    close = Invoke()
    root = Control("Window", "w", [Control("TitleBar", "", [Control("Button", "Close", Invoke=close)])])
    Desk(monkeypatch, root)
    res = ui.click_control("notepad", "close")
    assert not res.ok and res.data["error"] == "window_chrome"
    assert close.calls == 0


def test_any_title_bar_button_is_refused_even_unnamed_as_chrome(monkeypatch):
    pin = Invoke()
    root = Control("Window", "w", [Control("TitleBar", "", [Control("Button", "Keep on top", Invoke=pin)])])
    Desk(monkeypatch, root)
    assert ui.click_control("notepad", "keep on top").data["error"] == "window_chrome"
    assert pin.calls == 0


def test_self_drawn_title_bar_buttons_are_refused_by_name(monkeypatch):
    buttons = {n: Invoke() for n in ("Minimize", "Maximize", "Close")}
    root = Control("Window", "w", [Control("Pane", "", [Control("Button", n, Invoke=i) for n, i in buttons.items()])])
    Desk(monkeypatch, root)
    for name in buttons:
        assert ui.click_control("notepad", name).data["error"] == "window_chrome"
    assert all(i.calls == 0 for i in buttons.values())


def test_close_tab_is_not_window_chrome_but_is_destructive(monkeypatch):
    close_tab = Invoke()
    Desk(monkeypatch, Control("Window", "w", [Control("Button", "Close Tab", Invoke=close_tab)]))
    refused = ui.click_control("notepad", "close tab")
    assert not refused.ok and refused.data["error"] == "destructive"
    assert close_tab.calls == 0
    assert ui.click_control("notepad", "close tab", allow_destructive=True).ok
    assert close_tab.calls == 1


def test_destructive_control_needs_an_exact_name_even_when_allowed(monkeypatch):
    delete = Invoke()
    Desk(monkeypatch, Control("Window", "w", [Control("Button", "Delete", Invoke=delete)]))
    res = ui.click_control("notepad", "deletes", allow_destructive=True)
    assert not res.ok and res.data["error"] == "destructive"
    assert "exact name" in res.message
    assert delete.calls == 0


def test_policy_refuses_before_any_ui_automation_call(monkeypatch):
    desk = Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save", Invoke=Invoke())]),
                process="chrome.exe")
    res = ui.click_control("notepad", "save")
    assert not res.ok and res.data["error"] == "browser"
    assert desk.uia.walks == 0


def _menu(name, item_name, invoke):
    menu = Control("MenuItem", name)
    item = Control("MenuItem", item_name, Invoke=invoke)
    menu.patterns["ExpandCollapse"] = ExpandCollapse(
        on_expand=lambda: menu.add(item),
        on_collapse=lambda: menu.children.remove(item) if item in menu.children else None,
    )
    return menu


def test_click_finds_an_item_inside_a_menu(monkeypatch):
    save = Invoke()
    root = Control("Window", "w", [Control("MenuBar", "", [_menu("File", "Save", save)])])
    Desk(monkeypatch, root)
    res = ui.click_control("notepad", "save")
    assert res.ok
    assert save.calls == 1


def test_system_menu_is_never_searched(monkeypatch):
    close = Invoke()
    system = _menu("System", "Close", close)
    root = Control("Window", "w", [Control("MenuBar", "System", [system])])
    Desk(monkeypatch, root)
    res = ui.click_control("notepad", "close")
    assert not res.ok and res.data["error"] == "not_found"
    assert system.patterns["ExpandCollapse"].expanded == 0
    assert close.calls == 0


def test_menu_that_does_not_hold_the_item_is_closed_again(monkeypatch):
    file_menu = _menu("File", "Save", Invoke())
    Desk(monkeypatch, Control("Window", "w", [Control("MenuBar", "", [file_menu])]))
    res = ui.click_control("notepad", "zebra")
    assert not res.ok
    assert file_menu.patterns["ExpandCollapse"].ExpandCollapseState == 0


def _editor(monkeypatch, value="", **kwargs):
    vp = Value(value, readonly=kwargs.pop("readonly", False))
    Desk(monkeypatch, Control("Window", "w", [Control("Document", "Text editor", Value=vp, **kwargs)]))
    return vp


def test_type_into_empty_editor_sets_and_verifies(monkeypatch):
    vp = _editor(monkeypatch)
    res = ui.type_into_control("notepad", None, "hello there")
    assert res.ok and res.verified
    assert vp.set_calls == ["hello there"]
    assert res.data["chars"] == 11
    assert "hello there" not in repr(res.data)


def test_type_refuses_to_overwrite_existing_text(monkeypatch):
    vp = _editor(monkeypatch, value="my shopping list")
    res = ui.type_into_control("notepad", None, "hello")
    assert not res.ok and res.data["error"] == "has_text"
    assert vp.set_calls == []
    assert vp.Value == "my shopping list"


def test_type_with_replace_overwrites(monkeypatch):
    vp = _editor(monkeypatch, value="old")
    res = ui.type_into_control("notepad", None, "new", replace=True)
    assert res.ok and vp.Value == "new"
    assert res.data["replaced_chars"] == 3


def test_type_refuses_read_only(monkeypatch):
    _editor(monkeypatch, readonly=True)
    res = ui.type_into_control("notepad", "text editor", "x")
    assert not res.ok and res.data["error"] == "read_only"


def test_password_field_is_never_typed_into_or_read(monkeypatch):
    vp = Value("")
    Desk(monkeypatch, Control("Window", "w", [Control("Edit", "Password", password=True, Value=vp)]))
    typed = ui.type_into_control("notepad", "password", "hunter2")
    read = ui.read_control("notepad", "password")
    assert not typed.ok and typed.data["error"] == "password"
    assert not read.ok and read.data["error"] == "password"
    assert vp.set_calls == []


def test_newline_differences_still_verify(monkeypatch):
    class RichEdit(Value):
        def SetValue(self, value):
            super().SetValue(value.replace("\n", "\r"))

    vp = RichEdit("")
    Desk(monkeypatch, Control("Window", "w", [Control("Document", "Text editor", Value=vp)]))
    assert ui.type_into_control("notepad", None, "a\nb").verified


def test_trailing_newlines_are_part_of_typed_text():
    assert ui._same_text("文\r\n", "文\n")
    assert not ui._same_text("文\r\n", "文")
    assert not ui._same_text("文", "文\n")


@pytest.mark.parametrize("condition", ["collapsed", "partial", "full", "password", "replaced", "blur", "denied"])
def test_select_all_only_repairs_a_collapsed_selection_on_the_same_field(monkeypatch, condition):
    pattern = Mock()
    document, selection = pattern.DocumentRange, Mock()
    document.CompareEndpoints.return_value = -1
    document.Compare.side_effect = lambda other: other is document
    selection.CompareEndpoints.return_value = -1 if condition == "partial" else 0
    pattern.GetSelection.return_value = [document if condition == "full" else selection]
    document.Select.side_effect = lambda: setattr(pattern.GetSelection, "return_value", [document])
    field = Control("Edit", "Body", Text=pattern)
    root = Control("Window", "Editor", [field])
    desk = Desk(monkeypatch, root)
    desk.uia.focused = field
    root.NativeWindowHandle = 101
    field.ProcessId = 42
    field.GetTopLevelControl = lambda: root
    field.GetRuntimeId = lambda: (10, 11)
    field.HasKeyboardFocus = True
    before = ui.text_selection(desk.info())
    assert before.ok
    document.Select.assert_not_called()

    field.IsPassword = condition == "password"
    field.HasKeyboardFocus = condition != "blur"
    if condition == "replaced":
        field.GetRuntimeId = lambda: (10, 12)
    if condition == "denied":
        monkeypatch.setattr(ui.ui_policy, "check",
                            lambda win, read_only, **kw: None if read_only else ("denied", "Blocked"))
    after = ui.text_selection(desk.info(), select_if_empty=before.data["identity"])
    assert bool(after.verified) == (condition in {"collapsed", "full"})
    assert document.Select.call_count == int(condition == "collapsed")
    document.GetText.assert_not_called()


@pytest.mark.parametrize("condition", ["empty", "full", "partial", "blur", "password", "changed", "oversize", "ignored"])
def test_native_edit_selection_requires_stable_identity_and_readback(monkeypatch, condition):
    con = pytest.importorskip("win32con")
    gui = pytest.importorskip("win32gui")
    process = pytest.importorskip("win32process")
    field = Control("Edit", "Body")
    desk = Desk(monkeypatch, Control("Window", "Editor", [field]))
    field.NativeWindowHandle = 12
    field.GetRuntimeId = lambda: (10, 11)
    field.HasKeyboardFocus = condition != "blur"
    monkeypatch.setattr(gui, "GetForegroundWindow", lambda: 101)
    monkeypatch.setattr(gui, "GetAncestor", lambda *_: 101)
    monkeypatch.setattr(process, "GetWindowThreadProcessId", lambda _: (1, 42))
    monkeypatch.setattr(gui, "GetClassName", lambda _: "WindowsForms10.EDIT.app.0.test")
    monkeypatch.setattr(gui, "GetWindowLong", lambda *_: con.ES_PASSWORD if condition == "password" else 0)
    offsets = {"full": 9 << 16, "partial": 3 << 16}.get(condition, 0)
    messages = []

    def send(hwnd, message, start, end, flags, timeout):
        nonlocal offsets
        assert hwnd == 12 and timeout == 100
        messages.append(message)
        if message == con.WM_GETTEXTLENGTH:
            return 1, 65536 if condition == "oversize" else 9
        if message == con.EM_GETSEL:
            if condition == "changed" and messages.count(message) > 1:
                return 1, 2 << 16
            return 1, offsets
        assert message == con.EM_SETSEL and (start, end) == (0, 9)
        if condition != "ignored":
            offsets = end << 16
        return 1, 0

    monkeypatch.setattr(gui, "SendMessageTimeout", send)
    result = ui._native_edit_selection(desk.info(), field, (10, 11), True)
    assert bool(result.verified) == (condition in {"full", "empty"})
    assert messages.count(con.EM_SETSEL) == int(condition in {"empty", "ignored"})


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


def test_window_closed_before_the_call(monkeypatch):
    desk = Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save", Invoke=Invoke())]))
    desk.closed = True
    res = ui.click_control("notepad", "save")
    assert not res.ok and res.message == "That window closed."


def test_control_vanishing_mid_click_is_explained(monkeypatch):
    gone = Invoke(error=RuntimeError("COMError -2147220991 element not available"))
    Desk(monkeypatch, Control("Window", "w", [Control("Button", "Save", Invoke=gone)]))
    res = ui.click_control("notepad", "save")
    assert not res.ok and "went away" in res.message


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


def test_menu_opened_to_find_a_refused_item_is_closed_again(monkeypatch):
    delete = Invoke()
    edit_menu = _menu("Edit", "Delete", delete)
    Desk(monkeypatch, Control("Window", "w", [Control("MenuBar", "", [edit_menu])]))
    res = ui.click_control("notepad", "delete")
    assert not res.ok and res.data["error"] == "destructive"
    assert delete.calls == 0
    assert edit_menu.patterns["ExpandCollapse"].ExpandCollapseState == 0
