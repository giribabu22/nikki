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

    safe_click = classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "OK"}), policy=AgentPolicy())
    assert safe_click.allowed and not safe_click.needs_approval

    risky_click = classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "Delete All"}), policy=AgentPolicy())
    assert risky_click.allowed and risky_click.needs_approval and risky_click.action_class == ActionClass.CONSEQUENTIAL

    close_dec = classify(AgentAction("windows", "app_close", {"app": "Notepad"}), policy=AgentPolicy())
    assert close_dec.allowed and close_dec.needs_approval
