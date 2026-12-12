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
    assert not_ready["opened"] and not_ready["verified"] and not_ready["window_ready"] is False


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
    from nikki.automation import window_controller
    from nikki.core import permissions
    from nikki.interaction import system_control
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(permissions, "is_granted", lambda p: True)
    win = WindowInfo(22, "Calculator", "calculatorapp.exe", 999, "ApplicationFrameWindow", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [win] if "calc" in q.lower() else [])
    monkeypatch.setattr(window_controller, "snap_target", lambda target, side="left": (True, f"Snapped {target} {side}"))

    managed = apps.window_manage("Calculator", "snap", side="right")
    assert managed["verified"] and managed["side"] == "right"

    hotkeys = []
    monkeypatch.setattr(system_control, "send_hotkey", lambda t, k: hotkeys.append((t, k)) or True)
    hk = apps.app_hotkey("Calculator", "ctrl+c")
    assert hk["verified"] and hotkeys == [("Calculator", ["ctrl", "c"])]

    typed = []
    monkeypatch.setattr(
        system_control,
        "send_keys_to_target",
        lambda t, txt, press_enter=False: typed.append((t, txt, press_enter)) or True,
    )
    sk = apps.app_send_keys("Calculator", "42+8", press_enter=True)
    assert sk["verified"] and typed == [("Calculator", "42+8", True)]

    browser_win = WindowInfo(33, "Chrome", "chrome.exe", 111, "Chrome_WidgetWin_1", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [browser_win])
    with pytest.raises(AgentError) as exc:
        apps.app_hotkey("Chrome", ["ctrl", "l"])
    assert exc.value.code == "browser"
