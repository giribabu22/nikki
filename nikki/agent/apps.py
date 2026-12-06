"""App & UI Automation tools for the agent runner (A5): open/focus/close apps
and list/click/type into controls through Windows UI Automation."""
from __future__ import annotations

from typing import Any

from nikki.agent.browser_session import AgentError
from nikki.automation import app_launcher, ui_automation, ui_policy
from nikki.perception import win32_windows


def _require(value: str, code: str, message: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise AgentError(code, message)
    return text


def open_app(app_name: str) -> dict:
    name = _require(app_name, "no_app", "Which app should I open?")
    if not app_launcher.open_app(name):
        raise AgentError("open_failed", f"I couldn't open '{name}'.")
    return {"app": name, "opened": True, "verified": True}


def focus_app(app_name: str) -> dict:
    name = _require(app_name, "no_app", "Which app should I focus?")
    if not win32_windows.focus_app(name):
        raise AgentError("focus_failed", f"I couldn't find an open window for '{name}'.")
    return {"app": name, "window": name, "focused": True, "verified": True}


def close_app(app_name: str) -> dict:
    name = _require(app_name, "no_app", "Which app should I close?")
    if not win32_windows.close_app(name):
        raise AgentError("close_failed", f"I couldn't close '{name}'.")
    return {"app": name, "closed": True, "verified": True}


def app_controls(window: str) -> dict:
    target = _require(window, "no_window", "Which window's controls should I list?")
    res = ui_automation.list_controls(target)
    if not res.ok:
        raise AgentError("uia_failed", res.message or f"Couldn't inspect '{target}'.")
    items = list((res.data or {}).get("controls") or [])
    return {"window": target, "controls": items, "items": items, "count": len(items), "verified": True}


def app_click(window: str, control: str) -> dict:
    target = _require(window, "no_window", "Which window should I click in?")
    ctrl = _require(control, "no_control", "Which button or control should I click?")
    allow_risky = ui_policy.is_destructive(ctrl)
    res = ui_automation.click_control(target, ctrl, allow_destructive=allow_risky)
    if not res.ok:
        raise AgentError("click_failed", res.message or f"Couldn't click '{ctrl}' in '{target}'.")
    return {"window": target, "control": ctrl, "verified": bool(res.verified), "data": dict(res.data or {})}


def app_type(window: str, control: str, text: str) -> dict:
    target = _require(window, "no_window", "Which window should I type into?")
    ctrl = _require(control, "no_control", "Which text box should I type into?")
    if text is None or str(text) == "":
        raise AgentError("no_text", "What should I type?")
    res = ui_automation.type_into_control(target, ctrl, str(text))
    if not res.ok:
        raise AgentError("type_failed", res.message or f"Couldn't type into '{ctrl}' in '{target}'.")
    return {"window": target, "control": ctrl, "verified": bool(res.verified), "length": len(str(text))}
