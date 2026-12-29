from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.agent import apps
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction


def test_app_tools_and_risky_click_policy(monkeypatch):
    from nikki.automation import app_launcher, ui_automation
    from nikki.perception import win32_windows

    monkeypatch.setattr(app_launcher, "open_app", lambda name: name == "Notepad")
    monkeypatch.setattr(apps, "_find_window", lambda name: SimpleNamespace(hwnd=7, title=name, process="notepad.exe"))
    monkeypatch.setattr(win32_windows, "focus_app", lambda name: True)
    monkeypatch.setattr(win32_windows, "close_app", lambda name: True)
    monkeypatch.setattr(
        ui_automation,
        "click_control",
        lambda w, c, allow_destructive=False: SimpleNamespace(ok=True, verified=True, message="Clicked", data={"allow_destructive": allow_destructive}),
    )
    monkeypatch.setattr(
        ui_automation,
        "type_into_control",
        lambda w, c, t: SimpleNamespace(ok=True, verified=True, message="Typed", data={}),
    )

    from nikki.agent import drivers
    monkeypatch.setenv(drivers.BACKEND_ENV, "python")
    drivers.set_driver(None)
    out_open = WindowsAdapter().call(AgentAction("windows", "app_open", {"app": "Notepad"}))
    assert out_open.ok and out_open.data["verified"]

    out_type = WindowsAdapter().call(AgentAction("windows", "app_type", {"window": "Notepad", "control": "Text Editor", "text": "hello"}))
    assert out_type.ok and out_type.data["verified"]

    lenient = AgentPolicy(desktop_needs_approval=False)
    safe_click = classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "OK"}), policy=lenient)
    assert safe_click.allowed and not safe_click.needs_approval

    risky_click = classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "Delete All"}), policy=AgentPolicy())
    assert risky_click.allowed and risky_click.needs_approval and risky_click.action_class == ActionClass.CONSEQUENTIAL

    close_dec = classify(AgentAction("windows", "app_close", {"app": "Notepad"}), policy=AgentPolicy())
    assert close_dec.allowed and close_dec.needs_approval


def test_strict_desktop_policy_asks_before_every_app_action():
    strict = AgentPolicy()
    assert strict.desktop_needs_approval
    for tool, args in (
        ("app_open", {"app": "Notepad"}),
        ("app_focus", {"app": "Notepad"}),
        ("app_click", {"window": "Notepad", "control": "OK"}),
        ("app_type", {"window": "Notepad", "control": "Editor", "text": "hello"}),
        ("app_close", {"app": "Notepad"}),
    ):
        dec = classify(AgentAction("windows", tool, args), policy=strict)
        assert dec.allowed and dec.needs_approval, tool
    reading = classify(AgentAction("windows", "app_controls", {"window": "Notepad"}), policy=strict)
    assert reading.allowed and not reading.needs_approval


def test_strict_type_question_masks_digits_and_names_the_app():
    dec = classify(
        AgentAction("windows", "app_type", {"window": "Notepad", "control": "Editor", "text": "card 4111 1111 1111 1111"}),
        policy=AgentPolicy(),
    )
    assert "4111 1111" not in dec.reason and "Notepad" in dec.reason


def test_lenient_desktop_policy_restores_old_rules():
    lenient = AgentPolicy(desktop_needs_approval=False)
    assert not classify(AgentAction("windows", "app_open", {"app": "Notepad"}), policy=lenient).needs_approval
    assert not classify(AgentAction("windows", "app_type", {"window": "Notepad", "control": "Editor", "text": "hi"}), policy=lenient).needs_approval
    assert classify(AgentAction("windows", "app_close", {"app": "Notepad"}), policy=lenient).needs_approval


def test_desktop_policy_round_trips_and_rejects_non_bool():
    from nikki.agent import policy_file

    assert policy_file.parse({"desktop_needs_approval": False}).desktop_needs_approval is False
    bad = policy_file.parse({"desktop_needs_approval": "no"})
    assert bad.desktop_needs_approval is True and "desktop_needs_approval" in bad.ignored
    assert policy_file.parse(AgentPolicy(desktop_needs_approval=False).to_json()).desktop_needs_approval is False



def test_app_open_refuses_apps_outside_the_launch_list():
    pol = AgentPolicy(launch_apps=("Notepad", "VS Code"))
    for name in ("Notepad", "notepad.exe", "code", "Visual Studio Code"):
        dec = classify(AgentAction("windows", "app_open", {"app": name}), policy=pol)
        assert dec.allowed and dec.needs_approval, name
    refused = classify(AgentAction("windows", "app_open", {"app": "regedit"}), policy=pol)
    assert not refused.allowed and refused.category == "app_not_allowed"
    focus = classify(AgentAction("windows", "app_focus", {"app": "regedit"}), policy=pol)
    assert focus.allowed


def test_launch_apps_parse_and_default():
    from nikki.agent import policy_file

    assert "Notepad" in policy_file.DEFAULT.launch_apps
    assert "powershell" not in [a.lower() for a in policy_file.DEFAULT.launch_apps]
    assert policy_file.parse({"launch_apps": [" Spotify ", "", 3]}).launch_apps == ("Spotify", "3")
    bad = policy_file.parse({"launch_apps": "Spotify"})
    assert bad.launch_apps == policy_file.DEFAULT.launch_apps and "launch_apps" in bad.ignored
    assert not policy_file.parse({"launch_apps": []}).may_launch("Notepad")


def test_open_app_waits_for_window_readiness(monkeypatch):
    from nikki.automation import app_launcher
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(app_launcher, "open_app", lambda name: True)
    calls = {"n": 0}

    def _find(query):
        calls["n"] += 1
        if calls["n"] < 2:
            return []
        return [WindowInfo(101, "Untitled - Notepad", "notepad.exe", 999, "Notepad", False)]

    monkeypatch.setattr(win32_windows, "find_windows", _find)
    res = apps.open_app("Notepad", wait_s=0.2)
    assert res["opened"] and res["verified"] and res["window_ready"]
    assert res["hwnd"] == 101 and res["title"] == "Untitled - Notepad"

    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [])
    not_ready = apps.open_app("Notepad", wait_s=0.0)
    assert not_ready["delivered"] and not_ready["verified"] is None and not_ready["window_ready"] is False


def test_app_controls_sanitizes_and_builds_summary(monkeypatch):
    from nikki.automation import ui_automation

    monkeypatch.setenv("USERNAME", "durgauser")
    crumb = "FileExplorerExtensions.BreadcrumbBarItemControl"
    monkeypatch.setattr(
        ui_automation,
        "list_controls",
        lambda target: SimpleNamespace(
            ok=True,
            message="ok",
            data={
                "window": "Taxes 2026 - File Explorer",
                "process": "explorer.exe",
                "controls": [
                    {"name": "durgauser", "control_type": "SplitButton", "automation_id": "crumb1", "class_name": crumb},
                    {"name": "Copy", "control_type": "Button", "automation_id": "CopyBtn"},
                    {"name": "Search Taxes 2026", "control_type": "Edit", "automation_id": "SearchBox"},
                ],
            },
        ),
    )
    res = apps.app_controls("File Explorer")
    assert res["count"] == 2
    assert "durgauser" not in res["summary"] and "Taxes" not in res["summary"]
    assert "Button: Copy [id=CopyBtn]" in res["summary"]
    assert "Edit: Search (this window) [id=SearchBox]" in res["summary"]


def test_app_type_passes_replace_flag(monkeypatch):
    from nikki.automation import ui_automation

    seen = []
    monkeypatch.setattr(
        ui_automation,
        "type_into_control",
        lambda w, c, t, replace=False: seen.append((w, c, t, replace))
        or SimpleNamespace(ok=True, verified=True, message="Typed", data={}),
    )
    res = apps.app_type("Notepad", "Editor", "new text", replace=True)
    assert res["verified"] and res["replace"] is True
    assert seen == [("Notepad", "Editor", "new text", True)]


def test_list_windows_and_inspect_target(monkeypatch):
    import os
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(
        win32_windows,
        "list_windows",
        lambda: [
            WindowInfo(1, "Nikki", "python.exe", os.getpid(), "Qt", False),
            WindowInfo(2, "Consent", "consent.exe", 555, "Cred", False),
            WindowInfo(3, "Notes - Notepad", "notepad.exe", 777, "Notepad", False),
        ],
    )
    listed = apps.list_windows()
    assert listed["count"] == 1
    assert listed["windows"][0]["process"] == "notepad"
    assert "Notepad" in listed["summary"]

    monkeypatch.setattr(
        win32_windows,
        "find_windows",
        lambda q: [WindowInfo(3, "Notes - Notepad", "notepad.exe", 777, "Notepad", False)] if q == "Notepad" else [],
    )
    assert apps.inspect_target("Notepad") == {"hwnd": 3, "title": "Notes - Notepad", "process": "notepad.exe"}
    assert apps.inspect_target("Missing") is None


def test_app_inspect_uses_ocr_fallback_when_text_sparse(monkeypatch):
    from nikki.automation import ui_automation
    from nikki.perception import ocr, screen_inspector, win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(
        ui_automation,
        "inspect_window",
        lambda w: SimpleNamespace(
            ok=True,
            message="ok",
            data={
                "window": "*secret - Notepad",
                "process": "notepad.exe",
                "tabs": ["secret note"],
                "text": "",
                "controls": ["Button: Save", "Button: Cancel"],
            },
        ),
    )
    win = WindowInfo(11, "*secret - Notepad", "notepad.exe", 888, "Notepad", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [win])
    monkeypatch.setattr(ocr, "available", lambda: False)
    monkeypatch.setattr(
        screen_inspector,
        "inspect_screen",
        lambda: SimpleNamespace(active_window=win, ocr_text="OCR detected text", active_text="", terminal_info=None),
    )

    res = apps.app_inspect("Notepad", include_ocr=True)
    assert res["verified"] and res["used_ocr"]
    assert res["tabs"] == ["(a tab)"]
    assert res["ocr_text"] == "OCR detected text"
    assert "secret" not in res["summary"]

    res_no_ocr = apps.app_inspect("Notepad", include_ocr=False)
    assert not res_no_ocr["used_ocr"] and res_no_ocr["ocr_text"] == ""


def test_window_manage_hotkey_and_send_keys(monkeypatch):
    from nikki.agent.browser_session import AgentError
    from nikki.automation import ui_automation, window_controller
    from nikki.core import permissions
    from nikki.interaction import system_control
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(permissions, "is_granted", lambda p: True)
    win = WindowInfo(22, "Calculator", "calculatorapp.exe", 999, "ApplicationFrameWindow", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [win] if "calc" in q.lower() else [])
    monkeypatch.setattr(window_controller, "snap_target", lambda target, side="left": (True, f"Snapped {target} {side}"))
    monkeypatch.setattr(apps, "_window_matches", lambda w, action, side: w == win and (action, side) == ("snap", "right"))

    managed = apps.window_manage("Calculator", "snap", side="right")
    assert managed["verified"] and managed["side"] == "right"

    # Without any observable UI delta, verified must be False with explanatory evidence.
    hotkeys = []
    monkeypatch.setattr(system_control, "send_hotkey", lambda t, k, expected_window: hotkeys.append((t, k, expected_window)) or True)
    hk_unchanged = apps.app_hotkey("Calculator", "ctrl+c")
    assert hk_unchanged["verified"] is False
    assert "no observable" in hk_unchanged["evidence"].lower()
    assert hotkeys == [("Calculator", ["ctrl", "c"], win)]

    # Seeing different text does not prove that the requested calculation ran.
    texts = iter(["0", "50"])
    monkeypatch.setattr(
        ui_automation,
        "inspect_window",
        lambda w: SimpleNamespace(ok=True, data={"window": "Calculator", "text": next(texts), "controls": [], "tabs": []}),
    )
    typed = []
    monkeypatch.setattr(
        system_control,
        "send_keys_to_target",
        lambda t, txt, expected_window, press_enter=False: typed.append((t, txt, press_enter, expected_window)) or True,
    )
    sk = apps.app_send_keys("Calculator", "42+8", press_enter=True)
    assert sk["changed"] and sk["verified"] is None and sk["press_enter"] is True
    assert typed == [("Calculator", "42+8", True, win)]

    browser_win = WindowInfo(33, "Chrome", "chrome.exe", 111, "Chrome_WidgetWin_1", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [browser_win])
    with pytest.raises(AgentError) as exc:
        apps.app_hotkey("Chrome", ["ctrl", "l"])
    assert exc.value.code == "browser"


def test_app_hotkey_and_send_keys_verification_edges(monkeypatch):
    import pyperclip
    from nikki.automation import ui_automation
    from nikki.core import permissions
    from nikki.interaction import system_control
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(permissions, "is_granted", lambda p: True)
    win = WindowInfo(101, "Untitled - Notepad", "notepad.exe", 888, "Notepad", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [win])
    monkeypatch.setattr(ui_automation, "inspect_window", lambda w: SimpleNamespace(ok=False, data={}))

    # 1. Merely focusing the target window without changing content/title must NOT falsely verify.
    fg_calls = iter([(55, "Other"), (101, "Untitled - Notepad")])
    monkeypatch.setattr(apps, "_foreground_window_info", lambda: next(fg_calls))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: win)
    monkeypatch.setattr(system_control, "send_keys_to_target", lambda t, txt, expected_window, press_enter=False: True)
    res_focus_only = apps.app_send_keys("Notepad", "abc")
    assert res_focus_only["verified"] is None
    assert "no observable" in res_focus_only["evidence"].lower()

    # 2. A title change alone is insufficient.
    titles = iter([win, WindowInfo(101, "*Untitled - Notepad", "notepad.exe", 888, "Notepad", False)])
    monkeypatch.setattr(apps, "_foreground_window_info", lambda: (101, "Untitled - Notepad"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: next(titles))
    res_title = apps.app_send_keys("Notepad", "abc")
    assert res_title["changed"] and res_title["verified"] is None
    assert "title" in res_title["evidence"].lower()

    # 3. Window closing after Ctrl+W verifies app_hotkey.
    present = iter([win, None])
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: next(present))
    monkeypatch.setattr(system_control, "send_hotkey", lambda t, k, expected_window: True)
    res_closed = apps.app_hotkey("Notepad", "ctrl+w")
    assert res_closed["verified"] is True
    assert "closed" in res_closed["evidence"].lower()

    # 4. Clipboard change verifies Ctrl+C.
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: win)
    clips = iter(["old", "copied text"])
    monkeypatch.setattr(pyperclip, "paste", lambda: next(clips))
    res_copy = apps.app_hotkey("Notepad", ["ctrl", "c"])
    assert res_copy["verified"] is True
    assert "clipboard" in res_copy["evidence"].lower()

    # 5. Save As still needs a destination.
    fg_dialog = iter([(101, "Untitled - Notepad"), (202, "Save As")])
    monkeypatch.setattr(apps, "_foreground_window_info", lambda: next(fg_dialog))
    res_dialog = apps.app_hotkey("Notepad", "ctrl+s")
    assert res_dialog["changed"] and res_dialog["verified"] is False
    assert "foreground" in res_dialog["evidence"].lower()


def test_same_window_decoy_rejected_before_pointer_dispatch(monkeypatch):
    from unittest.mock import Mock
    from nikki.agent import mouse_motion
    from nikki.agent.browser_session import AgentError

    pag = Mock()
    win = SimpleNamespace(hwnd=123)
    target = {"hwnd": 123, "name": "Save", "control_type": "Button", "rect": (0, 0, 20, 20)}
    monkeypatch.setattr(apps, "_pyautogui", lambda: pag)
    monkeypatch.setattr(apps, "_prepare_mouse_points", lambda *args: ([(5, 5, 5, 5)], win))
    monkeypatch.setattr(apps, "_capture_ui_state", lambda w: {})
    monkeypatch.setattr(mouse_motion, "current_position", lambda *_: (1, 1))
    monkeypatch.setattr(mouse_motion, "smooth_move", lambda *args, **kw: True)
    monkeypatch.setattr(apps, "_check_point_target", lambda *args: (123, "Editor"))
    monkeypatch.setattr(apps, "inspect_point", lambda *args: {**target, "name": "Cancel"})
    with pytest.raises(AgentError) as error:
        apps.mouse_click(5, 5, window="Editor", expected_target=target)
    assert error.value.code == "stale_target"
    pag.click.assert_not_called()


def test_adapter_rejects_control_replaced_since_snapshot(monkeypatch):
    from nikki.agent import drivers
    monkeypatch.setenv(drivers.BACKEND_ENV, "python")
    drivers.set_driver(None)
    target = {"hwnd": 123, "name": "Save", "control_type": "Button", "rect": (0, 0, 20, 20)}
    monkeypatch.setattr(apps, "app_snapshot", lambda w: {"hwnd": 123, "elements": [target]})
    monkeypatch.setattr(apps, "click_target", lambda *_: {
        **target, "name": "Delete", "point": (5, 5), "title": "Editor", "process": "notepad.exe"})
    adapter = WindowsAdapter()
    assert adapter.snapshot("Editor").ok
    element, outcome = adapter.inspect_click({"x": 5, "y": 5, "window": "Editor"})
    assert element is None and outcome.error == "stale_target"


def test_point_lookup_timeout_does_not_count_as_a_stale_refusal(monkeypatch):
    from nikki.agent.browser_session import AgentError

    monkeypatch.setattr(apps.ui_automation, "point_target",
                        lambda *_: SimpleNamespace(ok=False, data={"error": "timeout"}))
    with pytest.raises(AgentError) as exc:
        apps.inspect_point(object(), 3, 4)
    assert exc.value.code == "timeout"


def test_hotkey_focus_change_blocks_input(monkeypatch):
    from unittest.mock import Mock
    from nikki.agent import window_guard
    from nikki.interaction import system_control

    keys = Mock()
    monkeypatch.setattr(system_control, "pyautogui", keys)
    monkeypatch.setattr(window_guard, "foreground_window", lambda: SimpleNamespace(hwnd=1, pid=92))
    assert not system_control.send_hotkey("Notepad", ["enter"], expected_window=SimpleNamespace(hwnd=1, pid=40))
    keys.hotkey.assert_not_called()


@pytest.mark.parametrize("text", ["a", "abc"])
def test_focus_loss_stops_typing_and_enter(monkeypatch, text):
    from unittest.mock import Mock
    from nikki.agent import window_guard
    from nikki.interaction import system_control
    from nikki.perception import win32_windows

    keys = Mock()
    win = SimpleNamespace(hwnd=1, pid=40)
    monkeypatch.setattr(system_control, "pyautogui", keys)
    monkeypatch.setattr(win32_windows, "focus_window", lambda hwnd: True)
    monkeypatch.setattr(window_guard, "foreground_window", Mock(side_effect=[win, win, None]))
    assert not system_control.send_keys_to_target("Notepad", text, press_enter=True, expected_window=win)
    keys.write.assert_called_once_with("a", interval=0.01, _pause=False)
    keys.press.assert_not_called()


def test_mouse_primitives_dpi_validation_and_guardrails(monkeypatch):
    import os
    from nikki.agent.browser_session import AgentError
    from nikki.core import permissions
    from nikki.perception import dpi, win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(permissions, "is_granted", lambda p: True)
    calls = []
    fake_pag = SimpleNamespace(
        size=lambda: (1920, 1080),
        click=lambda **kw: calls.append(("click", kw)),
        moveTo=lambda x, y: calls.append(("moveTo", (x, y))),
        dragTo=lambda x, y, duration=0.2, button="left": calls.append(("dragTo", (x, y, button))),
        scroll=lambda delta, x=None, y=None: calls.append(("scroll", (delta, x, y))),
    )
    monkeypatch.setattr(apps, "_pyautogui", lambda: fake_pag)

    notepad_win = WindowInfo(101, "Notes - Notepad", "notepad.exe", 777, "Notepad", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [notepad_win] if q == "Notepad" else [])
    monkeypatch.setattr(win32_windows, "window_at_point", lambda x, y: (101, "Notes - Notepad"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: notepad_win if hwnd == 101 else None)
    monkeypatch.setattr(dpi, "screen_specs", lambda: [(0.0, 0.0, 1536.0, 864.0, 1.25)])

    # DPI mapping: (800, 400) @ 1.25 -> native (1000, 500)
    clicked = apps.mouse_click(800, 400, button="right", clicks=2, window="Notepad")
    assert clicked["delivered"] and clicked["verified"] is None
    assert clicked["native_x"] == 1000 and clicked["native_y"] == 500
    assert calls[-1] == ("click", {"x": 1000, "y": 500, "clicks": 2, "button": "right"})

    dragged = apps.mouse_drag(100, 100, 200, 200, window="Notepad")
    assert dragged["delivered"] and dragged["verified"] is None
    assert dragged["native_from"] == [125, 125] and dragged["native_to"] == [250, 250]
    assert calls[-2:] == [("moveTo", (125, 125)), ("dragTo", (250, 250, "left"))]

    scrolled = apps.mouse_scroll(400, 200, -3, window="Notepad")
    assert scrolled["delivered"] and scrolled["verified"] is None and scrolled["delta"] == -3
    assert calls[-1] == ("scroll", (-360 if apps.sys.platform == "win32" else -3, 500, 250))

    # Validation checks
    for bad_x, bad_y in ((-1, 10), (1600, 400), (True, 10), (float("nan"), 10)):
        with pytest.raises(AgentError) as exc:
            apps.mouse_click(bad_x, bad_y)
        assert exc.value.code == "invalid_coords"

    with pytest.raises(AgentError) as exc_btn:
        apps.mouse_click(100, 100, button="extra")
    assert exc_btn.value.code == "invalid_button"

    with pytest.raises(AgentError) as exc_clicks:
        apps.mouse_click(100, 100, clicks=0)
    assert exc_clicks.value.code == "invalid_clicks"

    with pytest.raises(AgentError) as exc_delta:
        apps.mouse_scroll(100, 100, 0)
    assert exc_delta.value.code == "invalid_delta"

    # Guardrail: refuse Nikki's own HWND
    own_win = WindowInfo(900, "Nikki", "python.exe", os.getpid(), "Qt", False)
    monkeypatch.setattr(win32_windows, "window_at_point", lambda x, y: (900, "Nikki"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: own_win if hwnd == 900 else notepad_win)
    before_calls = len(calls)
    with pytest.raises(AgentError) as exc_own:
        apps.mouse_click(100, 100, window="Notepad")
    assert exc_own.value.code == "blocked"
    assert len(calls) == before_calls

    # Guardrail: refuse BLOCKED_PROCESSES (consent/lockapp)
    uac_win = WindowInfo(901, "User Account Control", "consent.exe", 444, "Credential Dialog", False)
    monkeypatch.setattr(win32_windows, "window_at_point", lambda x, y: (901, "User Account Control"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: uac_win)
    with pytest.raises(AgentError) as exc_uac:
        apps.mouse_scroll(100, 100, 5)
    assert exc_uac.value.code == "blocked"

    # Guardrail: refuse taskbar / protected shell chrome even under explorer.exe
    taskbar_win = WindowInfo(902, "Taskbar", "explorer.exe", 333, "Shell_TrayWnd", False)
    monkeypatch.setattr(win32_windows, "window_at_point", lambda x, y: (902, "Taskbar"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: taskbar_win)
    with pytest.raises(AgentError) as exc_shell:
        apps.mouse_click(100, 100)
    assert exc_shell.value.code == "blocked"

    # Guardrail: refuse drag if endpoint lands in blocked/browser window
    chrome_win = WindowInfo(903, "Chrome", "chrome.exe", 555, "Chrome_WidgetWin_1", False)
    monkeypatch.setattr(
        win32_windows,
        "window_at_point",
        lambda x, y: (101, "Notes - Notepad") if x < 200 else (903, "Chrome"),
    )
    monkeypatch.setattr(
        win32_windows,
        "window_info",
        lambda hwnd: notepad_win if hwnd == 101 else chrome_win,
    )
    with pytest.raises(AgentError) as exc_drag:
        apps.mouse_drag(100, 100, 300, 300)
    assert exc_drag.value.code == "browser"


def test_app_snapshot_and_app_screenshot(monkeypatch):
    import base64
    from nikki.agent.browser_session import AgentError
    from nikki.automation import ui_automation
    from nikki.core import permissions
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setenv("USERNAME", "durgauser")
    monkeypatch.setattr(permissions, "is_granted", lambda p: True)

    explorer_win = WindowInfo(51, "Taxes 2026 - File Explorer", "explorer.exe", 777, "CabinetWClass", False)
    notepad_win = WindowInfo(52, "*secret note - Notepad", "notepad.exe", 778, "Notepad", False)
    monkeypatch.setattr(apps, "_foreground_window_info", lambda: (51, explorer_win.title))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: explorer_win if hwnd == 51 else notepad_win)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [notepad_win] if "note" in q.lower() else [explorer_win])
    monkeypatch.setattr(apps, "_capture_screenshot_jpeg", lambda win=None: b"fake-jpeg-bytes")

    crumb = "FileExplorerExtensions.BreadcrumbBarItemControl"
    monkeypatch.setattr(
        ui_automation,
        "list_controls",
        lambda target: SimpleNamespace(
            ok=True,
            data={
                "window": "Taxes 2026 - File Explorer",
                "process": "explorer.exe",
                "controls": [
                    {"name": "durgauser", "control_type": "SplitButton", "class_name": crumb},
                    {"name": "Copy", "control_type": "Button", "automation_id": "CopyBtn"},
                    {"name": "Search Taxes 2026", "control_type": "Edit", "automation_id": "SearchBox"},
                ],
            },
        ),
    )

    snap = apps.app_snapshot()
    expected_b64 = base64.b64encode(b"fake-jpeg-bytes").decode("ascii")
    assert snap["verified"] is True
    assert snap["foreground_app"] == "explorer"
    assert snap["screenshot_b64"] == expected_b64
    assert snap["image_b64"] == expected_b64
    assert snap["count"] == 2
    assert "durgauser" not in snap["summary"] and "Taxes" not in snap["summary"]
    assert "durgauser" not in snap["controls_summary"] and "Taxes" not in snap["controls_summary"]
    assert "Button: Copy" in snap["controls_summary"]

    # Notepad title & tab redaction in app_screenshot and app_snapshot
    shot = apps.app_screenshot("Notepad")
    assert shot["verified"] is True
    assert shot["foreground_app"] == "notepad"
    assert shot["window_title"] == "Notepad"
    assert "secret" not in shot["window_title"]
    assert shot["screenshot_b64"] == expected_b64

    # Empty screenshot yields verified=False
    monkeypatch.setattr(apps, "_capture_screenshot_jpeg", lambda win=None: b"")
    empty_shot = apps.app_screenshot("Notepad")
    assert empty_shot["verified"] is False and empty_shot["screenshot_b64"] == ""

    # Blocked process is refused even on read-only snapshot/screenshot
    blocked_win = WindowInfo(99, "LockApp", "lockapp.exe", 444, "Lock", False)
    monkeypatch.setattr(apps, "_foreground_window_info", lambda: (99, "LockApp"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: blocked_win)
    with pytest.raises(AgentError) as exc_blk:
        apps.app_snapshot()
    assert exc_blk.value.code == "blocked"


def test_package_install_dry_run_runner_and_validation(monkeypatch):
    import subprocess
    from nikki.agent.browser_session import AgentError

    seen_cmds = []

    def fake_runner(cmd, timeout_s=120.0):
        seen_cmds.append((list(cmd), timeout_s))
        if "failpkg" in cmd:
            return 1, "", "package not found"
        return 0, "Successfully installed pkg", ""

    monkeypatch.setattr(apps, "_run_package_command", fake_runner)

    # Dry run never invokes runner and returns planned command
    dry = apps.package_install("pip", "pytest", dry_run=True)
    assert dry["ok"] is True and dry["dry_run"] is True and dry["verified"] is True
    assert dry["command"][-3:] == ["install", "--", "pytest"]
    assert seen_cmds == []

    # Allowlisted managers (pip, npm, winget) invoke mockable runner
    ok_pip = apps.package_install("pip", "fastapi")
    assert ok_pip["ok"] is True and ok_pip["exit_code"] == 0 and ok_pip["verified"] is True
    assert seen_cmds[-1][0][-3:] == ["install", "--", "fastapi"]

    ok_npm = apps.package_install("NPM", "@nestjs/core@10.0.0")
    assert ok_npm["ok"] is True and ok_npm["manager"] == "npm" and ok_npm["verified"] is True
    assert seen_cmds[-1][0] == ["npm", "install", "--no-audit", "--no-fund", "--", "@nestjs/core@10.0.0"]

    ok_winget = apps.package_install("winget", "Git.Git")
    assert ok_winget["ok"] is True and ok_winget["manager"] == "winget" and ok_winget["verified"] is True
    assert seen_cmds[-1][0][:4] == ["winget", "install", "--id", "Git.Git"]

    # Non-zero exit code reports failure cleanly
    fail_res = apps.package_install("pip", "failpkg")
    assert fail_res["ok"] is False and fail_res["exit_code"] == 1 and fail_res["verified"] is False
    assert "package not found" in fail_res["stderr"]

    # WindowsAdapter integration
    out = WindowsAdapter().call(AgentAction("windows", "package_install", {"manager": "npm", "package": "zod", "dry_run": True}))
    assert out.ok and out.data["dry_run"] is True

    # Timeout & missing manager handling
    monkeypatch.setattr(
        apps,
        "_run_package_command",
        lambda cmd, timeout_s=120.0: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, timeout_s)),
    )
    timed = apps.package_install("pip", "pytest")
    assert timed["ok"] is False and timed["timed_out"] is True and timed["verified"] is False

    monkeypatch.setattr(
        apps,
        "_run_package_command",
        lambda cmd, timeout_s=120.0: (_ for _ in ()).throw(FileNotFoundError("winget")),
    )
    missing = apps.package_install("winget", "Git.Git")
    assert missing["ok"] is False and missing["verified"] is False and "not installed" in missing["error"]

    # Invalid manager
    for bad_mgr in ("", "apt", "choco", "brew"):
        with pytest.raises(AgentError) as exc_mgr:
            apps.package_install(bad_mgr, "pytest")
        assert exc_mgr.value.code == "invalid_manager"

    # Unsafe / invalid package names (shell metacharacters, flags, URLs, traversal)
    for bad_pkg in (
        "",
        "pytest; rm -rf /",
        "pytest && whoami",
        "$(calc)",
        "`id`",
        "--index-url",
        "-e",
        "/etc/passwd",
        "../evil",
        "./local",
        "https://evil.test/pkg.whl",
        "http://127.0.0.1/pkg.tgz",
        "git+https://github.com/evil/repo",
        "pkg name with spaces",
        "@/broken",
        "scope/",
    ):
        with pytest.raises(AgentError) as exc_pkg:
            apps.package_install("pip", bad_pkg)
        assert exc_pkg.value.code == "invalid_package", bad_pkg
