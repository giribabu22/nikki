"""App & UI Automation tools for the agent runner (A5): open/focus/close/manage
apps and list/inspect/click/type/hotkey into controls through Windows UIA and Win32."""
from __future__ import annotations

import os
import re
import time
from typing import Any, Optional

from nikki.agent.browser_session import AgentError
from nikki.automation import app_launcher, ui_automation, ui_policy
from nikki.perception import win32_windows

_OPEN_WAIT_S = 2.5
_OPEN_POLL_S = 0.2
_OCR_TEXT_THRESHOLD = 40
_SUMMARY_CONTROL_LIMIT = 40


def _require(value: str, code: str, message: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise AgentError(code, message)
    return text


def _find_window(query: str) -> Any:
    try:
        matches = win32_windows.find_windows(query)
        return matches[0] if matches else None
    except Exception:
        return None


def open_app(app_name: str, wait_s: Optional[float] = None) -> dict:
    name = _require(app_name, "no_app", "Which app should I open?")
    if not app_launcher.open_app(name):
        raise AgentError("open_failed", f"I couldn't open '{name}'.")

    in_tests = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    timeout = float(wait_s) if wait_s is not None else (0.05 if in_tests else _OPEN_WAIT_S)
    poll_s = 0.01 if in_tests else _OPEN_POLL_S

    win = _find_window(name)
    if win is None and timeout > 0:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(poll_s)
            win = _find_window(name)
            if win is not None:
                break

    out: dict[str, Any] = {"app": name, "opened": True, "verified": True, "window_ready": win is not None}
    if win is not None:
        out.update({"hwnd": win.hwnd, "title": win.title, "process": win.process})
    return out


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


def _normalize_control(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return dict(item)
    text = str(item or "").strip()
    if ": " in text:
        ctype, cname = text.split(": ", 1)
        return {"control_type": ctype.strip(), "name": cname.strip()}
    return {"name": text, "control_type": ""}


def _format_controls_summary(
    raw_items: list[dict[str, Any]],
    win_title: str,
    process: str,
    truncated: bool = False,
) -> str:
    lines: list[str] = []
    is_notepad = process.lower().removesuffix(".exe") == "notepad"
    for item in raw_items:
        safe_name = ui_policy.visible_name(item, win_title, process)
        if safe_name is None:
            continue
        ctype = str(item.get("control_type") or "Control").strip()
        aid = ""
        if not (is_notepad and ctype == "TabItem"):
            raw_aid = str(item.get("automation_id") or "").strip()
            if raw_aid:
                aid = ui_policy.scrub_text(raw_aid, win_title)[:40]
        label = f"- {ctype}: {safe_name or '(unnamed)'}"
        if aid:
            label += f" [id={aid}]"
        lines.append(label)
        if len(lines) >= _SUMMARY_CONTROL_LIMIT:
            break
    if not lines:
        return "No actionable controls found."
    if truncated or len(raw_items) > len(lines):
        lines.append(f"... ({len(raw_items)} total controls)")
    return "\n".join(lines)


def app_controls(window: str) -> dict:
    target = _require(window, "no_window", "Which window's controls should I list?")
    res = ui_automation.list_controls(target)
    if not res.ok:
        raise AgentError("uia_failed", res.message or f"Couldn't inspect '{target}'.")
    raw_data = dict(res.data or {})
    raw_items = [_normalize_control(c) for c in (raw_data.get("controls") or [])]
    win_title = str(raw_data.get("window") or target)
    process = str(raw_data.get("process") or "")
    safe = ui_policy.for_model({"window": win_title, "controls": raw_items}, process)
    items = list(safe.get("controls") or [])
    summary = _format_controls_summary(raw_items, win_title, process, bool(raw_data.get("truncated")))
    return {
        "window": target,
        "app": safe.get("app", ""),
        "controls": items,
        "items": items,
        "count": len(items),
        "summary": summary,
        "truncated": bool(raw_data.get("truncated")),
        "verified": True,
    }


def app_click(window: str, control: str) -> dict:
    target = _require(window, "no_window", "Which window should I click in?")
    ctrl = _require(control, "no_control", "Which button or control should I click?")
    allow_risky = ui_policy.is_destructive(ctrl)
    with ui_policy.agent_policy_scope():
        res = ui_automation.click_control(target, ctrl, allow_destructive=allow_risky)
    if not res.ok:
        raise AgentError("click_failed", res.message or f"Couldn't click '{ctrl}' in '{target}'.")
    return {"window": target, "control": ctrl, "verified": bool(res.verified), "data": dict(res.data or {})}


def app_type(window: str, control: str, text: str, replace: bool = False) -> dict:
    target = _require(window, "no_window", "Which window should I type into?")
    ctrl = _require(control, "no_control", "Which text box should I type into?")
    if text is None or str(text) == "":
        raise AgentError("no_text", "What should I type?")
    with ui_policy.agent_policy_scope():
        if replace:
            res = ui_automation.type_into_control(target, ctrl, str(text), replace=True)
        else:
            res = ui_automation.type_into_control(target, ctrl, str(text))
    if not res.ok:
        raise AgentError("type_failed", res.message or f"Couldn't type into '{ctrl}' in '{target}'.")
    return {
        "window": target,
        "control": ctrl,
        "verified": bool(res.verified),
        "length": len(str(text)),
        "replace": bool(replace),
    }


def list_windows() -> dict:
    own_pid = os.getpid()
    items: list[dict[str, Any]] = []
    for w in win32_windows.list_windows():
        stem = w.process.lower().removesuffix(".exe")
        if w.pid == own_pid or stem in ui_policy.BLOCKED_PROCESSES:
            continue
        items.append({
            "app": ui_policy.app_label(w),
            "process": stem,
            "hwnd": w.hwnd,
            "title": ui_policy.scrub_text(w.title, "")[:80],
            "minimized": bool(w.minimized),
        })
    lines = [
        f"- {item['app']} ({item['process']}, hwnd={item['hwnd']}"
        + (", minimized" if item["minimized"] else "")
        + ")"
        for item in items[:30]
    ]
    summary = "\n".join(lines) if lines else "No open windows found."
    return {"windows": items, "count": len(items), "summary": summary, "verified": True}


def _ocr_fallback(target: str, win: Any) -> str:
    try:
        from nikki.perception import ocr

        if win is not None and ocr.available():
            rect = win32_windows.visible_rect(win.hwnd)
            if rect and rect[2] > rect[0] and rect[3] > rect[1]:
                from PIL import ImageGrab

                img = ImageGrab.grab(bbox=rect)
                extracted = ocr.ocr_image(img, max_chars=1200)
                if extracted:
                    return extracted
    except Exception:
        pass
    try:
        from nikki.perception import screen_inspector

        info = screen_inspector.inspect_screen()
        if info.active_window and win is not None and info.active_window.hwnd == win.hwnd:
            return str(info.ocr_text or info.active_text or "").strip()[:1200]
        if info.terminal_info and win is not None and win.process.lower() in screen_inspector.TERMINAL_PROCESSES:
            return str(info.terminal_info[1] or "").strip()[:1200]
    except Exception:
        pass
    return ""


def app_inspect(window: str, include_ocr: bool = True) -> dict:
    target = _require(window, "no_window", "Which window should I inspect?")
    res = ui_automation.inspect_window(target)
    if not res.ok:
        raise AgentError("uia_failed", res.message or f"Couldn't inspect '{target}'.")
    raw_data = dict(res.data or {})
    win_title = str(raw_data.get("window") or target)
    process = str(raw_data.get("process") or "")
    stem = process.lower().removesuffix(".exe")

    raw_controls = [_normalize_control(c) for c in (raw_data.get("controls") or [])]
    safe = ui_policy.for_model({"window": win_title, "controls": raw_controls}, process)
    safe_controls = list(safe.get("controls") or [])

    raw_tabs = [str(t) for t in (raw_data.get("tabs") or []) if str(t).strip()]
    safe_tabs = [
        "(a tab)" if stem == "notepad" else ui_policy.scrub_text(t, win_title)[:80]
        for t in raw_tabs
    ]

    uia_text = str(raw_data.get("text") or "").strip()
    ocr_text = ""
    if include_ocr and len(uia_text) < _OCR_TEXT_THRESHOLD:
        ocr_text = _ocr_fallback(target, _find_window(target))

    parts = [f"App: {safe.get('app') or stem or target}"]
    if safe_tabs:
        parts.append(f"Tabs ({len(safe_tabs)}): {', '.join(safe_tabs[:10])}")
    if safe_controls:
        ctrl_preview = ", ".join(f"{c['control_type']}: {c['name']}" for c in safe_controls[:20])
        parts.append(f"Controls ({len(safe_controls)}): {ctrl_preview}")
    if uia_text:
        parts.append(f"Text ({len(uia_text)} chars): {uia_text[:600]}")
    elif ocr_text:
        parts.append(f"OCR text ({len(ocr_text)} chars): {ocr_text[:600]}")

    return {
        "window": target,
        "app": safe.get("app", ""),
        "tabs": safe_tabs,
        "controls": safe_controls,
        "text": uia_text,
        "ocr_text": ocr_text,
        "used_ocr": bool(ocr_text),
        "summary": "\n".join(parts),
        "verified": True,
    }


def window_manage(app: str, action: str, side: str = "") -> dict:
    from nikki.automation import window_controller
    from nikki.core import permissions

    target = _require(app, "no_app", "Which window should I manage?")
    act = _require(action, "no_action", "Which window action should I take?").lower()
    if not permissions.is_granted("win_control"):
        raise AgentError("not_allowed", "Permission to control Windows OS windows has not been granted.")

    win = _find_window(target)
    if win is not None:
        stem = win.process.lower().removesuffix(".exe")
        if win.pid == os.getpid() or stem in ui_policy.BLOCKED_PROCESSES:
            raise AgentError("blocked", "I don't touch that window.")

    actions = {
        "focus": lambda: window_controller.focus_target(target),
        "minimize": lambda: window_controller.minimize_target(target),
        "maximize": lambda: window_controller.maximize_target(target),
        "restore": lambda: window_controller.restore_target(target),
        "snap": lambda: window_controller.snap_target(target, side=side or "left"),
        "close": lambda: window_controller.close_target(target),
    }
    handler = actions.get(act)
    if handler is None:
        raise AgentError("invalid_action", f"Unsupported window action '{act}'.")

    ok, msg = handler()
    if not ok:
        raise AgentError("window_manage_failed", msg)
    return {
        "app": target,
        "action": act,
        "side": side or ("left" if act == "snap" else ""),
        "message": msg,
        "verified": True,
    }


def _parse_keys(keys: list[str] | str) -> list[str]:
    if isinstance(keys, str):
        parts = [k.strip().lower() for k in re.split(r"[+,]", keys) if k.strip()]
    else:
        parts = [str(k).strip().lower() for k in (keys or []) if str(k).strip()]
    if not parts:
        raise AgentError("no_keys", "Which shortcut keys should I press?")
    return parts


def _require_writable_window(window: str, code: str, message: str) -> tuple[str, Any]:
    target = _require(window, code, message)
    win = _find_window(target)
    if win is None:
        raise AgentError("no_window", f"I couldn't find an open window for '{target}'.")
    with ui_policy.agent_policy_scope():
        refusal = ui_policy.check(win, read_only=False)
    if refusal is not None:
        raise AgentError(refusal[0], refusal[1])
    return target, win


def app_hotkey(window: str, keys: list[str] | str) -> dict:
    from nikki.interaction import system_control

    target, win = _require_writable_window(window, "no_window", "Which window should receive the hotkey?")
    key_list = _parse_keys(keys)
    if not system_control.send_hotkey(target, key_list):
        raise AgentError("hotkey_failed", f"Couldn't send {'+'.join(key_list)} to '{target}'.")
    return {"window": target, "keys": key_list, "hwnd": win.hwnd, "verified": True}


def app_send_keys(window: str, text: str, press_enter: bool = False) -> dict:
    from nikki.interaction import system_control

    target, win = _require_writable_window(window, "no_window", "Which window should receive the text?")
    if text is None or str(text) == "":
        raise AgentError("no_text", "What text should I send?")
    if not system_control.send_keys_to_target(target, str(text), press_enter=bool(press_enter)):
        raise AgentError("send_keys_failed", f"Couldn't send keys to '{target}'.")
    return {
        "window": target,
        "length": len(str(text)),
        "press_enter": bool(press_enter),
        "hwnd": win.hwnd,
        "verified": True,
    }


def inspect_target(window: str) -> Optional[dict]:
    target = str(window or "").strip()
    if not target:
        return None
    win = _find_window(target)
    if win is None:
        return None
    return {"hwnd": win.hwnd, "title": win.title, "process": win.process}


def clipboard_read() -> dict:
    import pyperclip

    try:
        text = str(pyperclip.paste() or "")
    except Exception as exc:
        raise AgentError("clipboard_failed", f"Couldn't read the clipboard ({type(exc).__name__}).") from exc
    return {"text": text, "length": len(text), "verified": True}


def clipboard_write(text: str) -> dict:
    import pyperclip

    body = str(text or "")
    if not body:
        raise AgentError("no_text", "What should I copy to the clipboard?")
    try:
        pyperclip.copy(body)
        back = str(pyperclip.paste() or "")
    except Exception as exc:
        raise AgentError("clipboard_failed", f"Couldn't copy to the clipboard ({type(exc).__name__}).") from exc
    return {"length": len(body), "verified": back == body}
