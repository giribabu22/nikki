from __future__ import annotations

from types import SimpleNamespace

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
