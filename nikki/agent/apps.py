"""App & UI Automation tools for the agent runner (A5): open/focus/close/manage
apps and list/inspect/click/type/hotkey into controls through Windows UIA and Win32."""
from __future__ import annotations

import base64
import hashlib
import io
import math
import os
import re
import subprocess
import sys
import time
from typing import Any, Optional

from nikki.agent import window_guard
from nikki.agent.browser_session import AgentError
from nikki.automation import app_launcher, ui_automation, ui_policy
from nikki.core import permissions
from nikki.core.child_env import child_env
from nikki.core.redact import redact_text
from nikki.perception import dpi, win32_windows

_OPEN_WAIT_S = 2.5
_OPEN_POLL_S = 0.2
_OCR_TEXT_THRESHOLD = 40
_SUMMARY_CONTROL_LIMIT = 40
_VALID_MOUSE_BUTTONS = frozenset({"left", "right", "middle"})
_PROTECTED_SHELL_CLASSES = frozenset({
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "TopLevelWindowForOverflowXamlIsland",
})
_PROTECTED_TITLES = frozenset({
    "program manager",
    "taskbar",
    "user account control",
    "windows security",
    "windows default lock screen",
})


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


def _refuse_protected(target: str, win: Any) -> None:
    status = window_guard.first_blocked([target], [win])
    if status is not None and status.category != window_guard.NOT_FOUND:
        raise AgentError("sensitive_window", status.reason)


def _is_protected(win: Any) -> bool:
    return window_guard.classify_window(win, block_private=True).blocked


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

    out = {"app": name, "opened": True, "delivered": True, "verified": True if win else None,
           "window_ready": win is not None}
    if win is None:
        out["evidence"] = "Launch requested, but the application window didn't appear."
    if win is not None and not _is_protected(win):
        out.update({"hwnd": win.hwnd, "title": win.title, "process": win.process})
    return out


def focus_app(app_name: str) -> dict:
    name = _require(app_name, "no_app", "Which app should I focus?")
    win = _find_window(name)
    _refuse_protected(name, win)
    if not win or not win32_windows.focus_window(win.hwnd):
        raise AgentError("focus_failed", f"I couldn't focus '{name}'.")
    focused = _foreground_window_info()[0] == win.hwnd
    return {"app": name, "window": name, "delivered": True, "focused": focused,
            "verified": True if focused else None, "evidence": "Window focused." if focused else "Focus not confirmed."}


def close_app(app_name: str) -> dict:
    name = _require(app_name, "no_app", "Which app should I close?")
    win = _find_window(name)
    _refuse_protected(name, win)
    if not win or not win32_windows.close_window(win.hwnd):
        raise AgentError("close_failed", f"I couldn't close '{name}'.")
    closed = ui_automation._wait_for(lambda: win32_windows.window_info(win.hwnd) is None)
    return {"app": name, "delivered": True, "closed": closed, "verified": True if closed else None,
            "evidence": "Window closed." if closed else "Close requested, but the window is still open."}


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
        if item.get("states"):
            label += f" [state={', '.join(item['states'])}]"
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


def app_control_state(window: str, control: str, desired_state: str, *, inspect_only: bool = False,
                      expected_target: dict | None = None) -> dict:
    target = _require(window, "no_window", "Which window contains the control?")
    ctrl = _require(control, "no_control", "Which control should I use?")
    matches = win32_windows.find_windows(target)
    if len(matches) != 1:
        raise AgentError("ambiguous" if matches else "no_window", "I need one matching window.")
    with ui_policy.agent_policy_scope():
        result = ui_automation.control_state(matches[0], ctrl, desired_state, inspect_only=inspect_only,
                                             expected=expected_target)
    if not result.ok:
        raise AgentError(result.data.get("error") or "unknown_delivery", result.message)
    if inspect_only:
        return result.data
    return {**result.data, "window": target, "control": ctrl, "verified": result.verified, "evidence": result.message}


def app_click(window: str, control: str) -> dict:
    target = _require(window, "no_window", "Which window should I click in?")
    ctrl = _require(control, "no_control", "Which button or control should I click?")
    allow_risky = ui_policy.is_destructive(ctrl)
    with ui_policy.agent_policy_scope():
        res = ui_automation.click_control(target, ctrl, allow_destructive=allow_risky)
    if not res.ok:
        raise AgentError((res.data or {}).get("error") or "click_failed", res.message or "Couldn't click that control.")
    if res.data.get("dialog_opened"):
        return {"window": target, "control": ctrl, "delivered": True, "verified": None,
                "changed": True, "evidence": "The application opened a dialog that needs review."}
    return {"window": target, "control": ctrl, "delivered": True, "verified": True if res.verified else None,
            "changed": bool(res.verified), "data": dict(res.data or {}),
            "evidence": "Control responded." if res.verified else "Control invoked, but its effect couldn't be confirmed."}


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
        raise AgentError((res.data or {}).get("error") or "type_failed", res.message or f"Couldn't type into '{ctrl}' in '{target}'.")
    return {
        "window": target,
        "control": ctrl,
        "delivered": True,
        "verified": bool(res.verified),
        "length": len(str(text)),
        "replace": bool(replace),
    }


def list_windows() -> dict:
    own_pid = os.getpid()
    items: list[dict[str, Any]] = []
    for w in win32_windows.list_windows():
        stem = w.process.lower().removesuffix(".exe")
        if w.pid == own_pid or _is_protected(w):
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
    if win is None or _is_protected(win):
        return ""
    try:
        rect = win32_windows.visible_rect(win.hwnd)
    except Exception:
        return ""
    if _protected_in_view(win, rect):
        return ""
    try:
        from nikki.perception import ocr

        if ocr.available() and rect and rect[2] > rect[0] and rect[3] > rect[1]:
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
        if info.active_window and info.active_window.hwnd == win.hwnd and not _is_protected(info.active_window):
            return str(info.ocr_text or info.active_text or "").strip()[:1200]
        if info.terminal_info and win.process.lower() in screen_inspector.TERMINAL_PROCESSES and (
            info.active_window is None or not _is_protected(info.active_window)
        ):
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


def _window_matches(win: Any, action: str, side: str) -> bool:
    if action == "focus":
        return _foreground_window_info()[0] == win.hwnd
    if action == "close":
        return win32_windows.window_info(win.hwnd) is None
    geo = win32_windows.window_geometry(win.hwnd)
    if not geo:
        return False
    if action == "snap":
        try:
            import win32api
            import win32con
            import win32gui

            left, top, right, bottom = win32api.SystemParametersInfo(win32con.SPI_GETWORKAREA)
            half = (right - left) // 2
            x = left + half if side == "right" else left
            return win32gui.GetWindowRect(win.hwnd) == (x, top, x + half, bottom)
        except Exception:
            return False
    return {"minimize": geo.minimized, "maximize": geo.maximized,
            "restore": geo.visible and not geo.minimized and not geo.maximized}.get(action, False)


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
    _refuse_protected(target, win)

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
    confirmed = win is not None and ui_automation._wait_for(lambda: _window_matches(win, act, side))
    return {
        "app": target,
        "action": act,
        "side": side or ("left" if act == "snap" else ""),
        "message": msg,
        "delivered": True,
        "verified": True if confirmed else None,
        "evidence": msg if confirmed else "The requested window state wasn't confirmed.",
    }


def _pyautogui() -> Any:
    from nikki.interaction import system_control

    return system_control.pyautogui


def _protected_in_view(win: Any, rect: Any) -> bool:
    if win is not None and _is_protected(win):
        return True
    try:
        others = _list_non_minimized_windows(strict=True)
    except Exception:
        return True
    for other in others:
        if win is not None and other.hwnd == win.hwnd:
            continue
        if not _is_protected(other) or win32_windows._cloaked(other.hwnd):
            continue
        area = win32_windows.visible_rect(other.hwnd)
        if not rect or not area or (area[0] < rect[2] and area[2] > rect[0] and area[1] < rect[3] and area[3] > rect[1]):
            return True
    return False


def _capture_screenshot_jpeg(win: Any = None) -> bytes:
    from nikki.perception import proactive_vision

    if win is not None:
        try:
            rect = win32_windows.visible_rect(win.hwnd)
            if rect and rect[2] > rect[0] and rect[3] > rect[1] and not _protected_in_view(win, rect):
                from PIL import Image, ImageGrab

                try:
                    img = ImageGrab.grab(bbox=rect, all_screens=True)
                except TypeError:
                    img = ImageGrab.grab(bbox=rect)
                if img is not None:
                    image = img.convert("RGB")
                    image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    image.save(buf, format="JPEG", quality=80, optimize=True)
                    return buf.getvalue()
        except Exception:
            pass
    if win is not None:
        return b""
    try:
        return b"" if _protected_in_view(None, None) else proactive_vision.capture_screen_jpeg()
    except Exception:
        return b""


def _foreground_window_info() -> tuple[int | None, str]:
    try:
        import win32gui

        hwnd = int(win32gui.GetForegroundWindow() or 0)
        if not hwnd:
            return None, ""
        return hwnd, str(win32gui.GetWindowText(hwnd) or "")
    except Exception:
        return None, ""


def _list_non_minimized_windows(*, strict: bool = False) -> list[Any]:
    if strict:
        try:
            wins = win32_windows.list_windows(include_minimized=False, strict=True)
        except TypeError:
            wins = win32_windows.list_windows(include_minimized=False)
    else:
        try:
            wins = win32_windows.list_windows(include_minimized=False)
        except TypeError:
            wins = win32_windows.list_windows()
    return [w for w in wins if not getattr(w, "minimized", False)]


def _active_window() -> Any:
    fg_hwnd, _ = _foreground_window_info()
    if fg_hwnd:
        win = win32_windows.window_info(fg_hwnd)
        if (
            win is not None
            and win.pid != os.getpid()
            and win.class_name not in _PROTECTED_SHELL_CLASSES
            and win.class_name not in win32_windows._SHELL_CLASSES
        ):
            return win
    for w in _list_non_minimized_windows():
        if w.pid != os.getpid():
            return w
    return None


def _is_own_hwnd(hwnd: int) -> bool:
    if not hwnd:
        return False
    info = win32_windows.window_info(hwnd)
    if info is not None and info.pid == os.getpid():
        return True
    try:
        import win32process

        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == os.getpid():
            return True
    except Exception:
        pass
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            for widget in app.topLevelWidgets():
                if widget.internalWinId() and int(widget.winId()) == int(hwnd):
                    return True
    except Exception:
        pass
    return False


def _is_protected_title(title: str) -> bool:
    return str(title or "").strip().lower() in _PROTECTED_TITLES


def _validate_and_map_point(x: Any, y: Any, pag: Any) -> tuple[int, int, int, int]:
    if isinstance(x, bool) or isinstance(y, bool) or x is None or y is None:
        raise AgentError("invalid_coords", "Mouse coordinates must be finite numbers.")
    try:
        fx = float(x)
        fy = float(y)
    except (TypeError, ValueError) as exc:
        raise AgentError("invalid_coords", "Mouse coordinates must be finite numbers.") from exc
    if not (math.isfinite(fx) and math.isfinite(fy)):
        raise AgentError("invalid_coords", "Mouse coordinates must be finite numbers.")

    screens = dpi.screen_specs()
    if screens:
        if not any(gx <= fx < gx + w and gy <= fy < gy + h for gx, gy, w, h, _d in screens):
            raise AgentError("invalid_coords", f"Coordinates ({fx:g}, {fy:g}) are outside the screen bounds.")
        nx, ny = dpi.point_to_native(fx, fy, screens)
    else:
        if fx < 0 or fy < 0:
            raise AgentError("invalid_coords", f"Coordinates ({fx:g}, {fy:g}) cannot be negative.")
        size_fn = getattr(pag, "size", None)
        if callable(size_fn):
            try:
                sz = size_fn()
            except Exception:
                sz = None
            if (
                isinstance(sz, (tuple, list))
                and len(sz) == 2
                and not isinstance(sz[0], bool)
                and not isinstance(sz[1], bool)
                and isinstance(sz[0], (int, float))
                and isinstance(sz[1], (int, float))
                and sz[0] > 0
                and sz[1] > 0
                and (fx >= sz[0] or fy >= sz[1])
            ):
                raise AgentError(
                    "invalid_coords",
                    f"Coordinates ({fx:g}, {fy:g}) are outside screen size ({int(sz[0])}x{int(sz[1])}).",
                )
        nx, ny = dpi.point_to_native(fx, fy, screens)
    return round(fx), round(fy), nx, ny


def _check_point_target(nx: int, ny: int, target_win: Any = None) -> tuple[int, str] | None:
    pt = win32_windows.window_at_point(nx, ny)
    if pt is None:
        return None
    pt_hwnd, pt_title = int(pt[0]), str(pt[1] or "")
    if _is_own_hwnd(pt_hwnd):
        raise AgentError("blocked", "I don't touch that window.")
    pt_win = win32_windows.window_info(pt_hwnd)
    if pt_win is None:
        raise AgentError("blocked", "I couldn't verify the window at that point.")
    stem = pt_win.process.lower().removesuffix(".exe")
    if (
        pt_win.pid == os.getpid()
        or stem in ui_policy.BLOCKED_PROCESSES
        or pt_win.class_name in _PROTECTED_SHELL_CLASSES
        or _is_protected_title(pt_title)
    ):
        raise AgentError("blocked", "I don't touch that window.")
    with ui_policy.agent_policy_scope():
        refusal = ui_policy.check(pt_win, read_only=False)
    if refusal is not None:
        raise AgentError(refusal[0], refusal[1])
    return pt_hwnd, pt_title


def windows_under(args: dict) -> list[Any]:
    found = []
    checked_any = False
    for across, down in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
        try:
            _, _, nx, ny = _validate_and_map_point(args.get(across), args.get(down), _pyautogui())
        except AgentError:
            continue
        checked_any = True
        found += [window_guard.window_by_handle(hwnd) for hwnd in win32_windows.window_and_owner_at(nx, ny)]
    if not checked_any:
        return [window_guard._unreadable_window()]
    return found


def _prepare_mouse_points(
    points: list[tuple[Any, Any]],
    window: str,
    pag: Any,
) -> tuple[list[tuple[int, int, int, int]], Any]:
    mapped = [_validate_and_map_point(px, py, pag) for px, py in points]
    target_win = None
    target_label = str(window or "").strip()
    if target_label:
        _, target_win = _require_writable_window(target_label, "no_window", "Which window should receive mouse input?")

    for _lx, _ly, nx, ny in mapped:
        pt = _check_point_target(nx, ny, target_win=target_win)
        if target_win is not None and pt is not None and pt[0] != target_win.hwnd:
            win32_windows.focus_window(target_win.hwnd)
            pt = _check_point_target(nx, ny, target_win=target_win)
        if target_win is not None and (pt is None or pt[0] != target_win.hwnd):
            raise AgentError("focus_failed", "The destination is no longer inside the target window.")
    return mapped, target_win


def inspect_point(win: Any, nx: int, ny: int) -> dict:
    result = ui_automation.point_target(win, nx, ny)
    if not result.ok:
        raise AgentError(result.data.get("error") or "capture_failed", "I couldn't confirm the control at that point.")
    return result.data


def click_target(window: str, x: Any, y: Any) -> dict:
    _, _, nx, ny = _validate_and_map_point(x, y, _pyautogui())
    point = _check_point_target(nx, ny)
    win = win32_windows.window_info(point[0]) if point else None
    requested = _find_window(window) if window else win
    if not win or not requested or win.hwnd != requested.hwnd:
        raise AgentError("stale_target", "The requested window isn't under that point.")
    return {
        **inspect_point(win, nx, ny),
        "title": win.title,
        "process": win.process,
        "class_name": getattr(win, "class_name", ""),
        "pid": getattr(win, "pid", None),
        "point": (nx, ny),
    }


def check_observed_point(point: dict, elements: tuple) -> None:
    x, y = point["point"]
    candidates = []
    for item in elements:
        if item.get("rect"):
            left, top, right, bottom = item["rect"]
            if left <= x < right and top <= y < bottom:
                candidates.append(((right - left) * (bottom - top), item))
    if not candidates:
        return
    expected = min(candidates, key=lambda entry: entry[0])[1]
    name = ui_policy.visible_name(point, point["title"], point["process"])
    if (expected.get("name") != name or expected.get("control_type") != point["control_type"]
            or tuple(expected["rect"]) != tuple(point["rect"])):
        raise AgentError("stale_target", "The control changed since the last observation.")


def _check_control(win: Any, nx: int, ny: int, expected: dict) -> None:
    actual = inspect_point(win, nx, ny)
    for key in ("hwnd", "pid", "name", "automation_id", "control_type", "rect", "runtime_id"):
        if key in expected and actual.get(key) != expected[key]:
            raise AgentError("stale_target", "That control changed before the click. Refresh the window.")


def _pointer_result(win: Any, before: dict | None) -> dict:
    evidence = _wait_for_ui_delta(win, before) if before is not None else ""
    return {"delivered": True, "changed": bool(evidence) if before is not None else None,
            "verified": None, "evidence": evidence or "Input sent. The expected result couldn't be confirmed."}


def mouse_click(
    x: int,
    y: int,
    *,
    button: str = "left",
    clicks: int = 1,
    window: str = "",
    expected_target: dict | None = None,
    speed: Any = None,
    cancel_ev: Any = None,
) -> dict:
    from nikki.agent.mouse_motion import MouseOverrideError, current_position, smooth_move

    btn = str(button or "").strip().lower()
    if btn not in _VALID_MOUSE_BUTTONS:
        raise AgentError("invalid_button", f"Unsupported mouse button '{button}'.")
    if isinstance(clicks, bool) or not isinstance(clicks, int) or clicks < 1:
        raise AgentError("invalid_clicks", "Mouse clicks must be a positive integer.")

    pag = _pyautogui()
    [(lx, ly, nx, ny)], target_win = _prepare_mouse_points([(x, y)], window, pag)

    if expected_target and target_win is None:
        target_win = win32_windows.window_info(expected_target.get("hwnd", 0))
    before = _capture_ui_state(target_win) if target_win is not None else None
    try:
        sx, sy = current_position(pag, nx, ny)
        moved = smooth_move(pag, sx, sy, nx, ny, speed=speed, cancel_ev=cancel_ev)
        if not moved:
            raise AgentError("cancelled", "Mouse movement was cancelled.")
        point = _check_point_target(nx, ny, target_win)
        if target_win is not None and (point is None or point[0] != target_win.hwnd):
            raise AgentError("focus_failed", "The target window moved before the click.")
        if expected_target is not None:
            if target_win is None:
                raise AgentError("stale_target", "The original window is unavailable.")
            _check_control(target_win, nx, ny, expected_target)
            if _check_point_target(nx, ny) != point:
                raise AgentError("stale_target", "The target window changed before the click.")
        if cancel_ev is not None and cancel_ev.is_set():
            raise AgentError("cancelled", "Click cancelled.")
        pag.click(x=nx, y=ny, clicks=clicks, button=btn)
    except (AgentError, MouseOverrideError):
        raise
    except Exception as exc:
        raise AgentError("mouse_failed", f"Couldn't click at ({lx}, {ly}): {type(exc).__name__}.") from exc

    return {
        "x": lx,
        "y": ly,
        "native_x": nx,
        "native_y": ny,
        "button": btn,
        "clicks": clicks,
        "window": str(window or "").strip(),
        "hwnd": target_win.hwnd if target_win is not None else None,
        **_pointer_result(target_win, before),
    }


def mouse_drag(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    window: str = "",
    speed: Any = None,
    cancel_ev: Any = None,
) -> dict:
    from nikki.agent.mouse_motion import MouseOverrideError, current_position, smooth_move, speed_duration

    pag = _pyautogui()
    [(lx1, ly1, nx1, ny1), (lx2, ly2, nx2, ny2)], target_win = _prepare_mouse_points(
        [(x1, y1), (x2, y2)],
        window,
        pag,
    )
    before = _capture_ui_state(target_win) if target_win is not None else None
    try:
        sx, sy = current_position(pag, nx1, ny1)
        moved = smooth_move(pag, sx, sy, nx1, ny1, speed=speed, cancel_ev=cancel_ev)
        if not moved:
            raise AgentError("cancelled", "Mouse movement was cancelled.")
        for px, py in ((nx1, ny1), (nx2, ny2)):
            point = _check_point_target(px, py, target_win)
            if target_win is not None and (point is None or point[0] != target_win.hwnd):
                raise AgentError("focus_failed", "The target moved before the drag.")
        drag_dur = max(0.15, speed_duration(math.hypot(nx2 - nx1, ny2 - ny1), speed=speed))
        pag.dragTo(nx2, ny2, duration=drag_dur, button="left")
    except (AgentError, MouseOverrideError):
        raise
    except Exception as exc:
        raise AgentError(
            "mouse_failed",
            f"Couldn't drag from ({lx1}, {ly1}) to ({lx2}, {ly2}): {type(exc).__name__}.",
        ) from exc

    return {
        "x1": lx1,
        "y1": ly1,
        "x2": lx2,
        "y2": ly2,
        "native_from": [nx1, ny1],
        "native_to": [nx2, ny2],
        "window": str(window or "").strip(),
        "hwnd": target_win.hwnd if target_win is not None else None,
        **_pointer_result(target_win, before),
    }


def _scroll_position(win: Any, nx: int, ny: int) -> tuple[int, int] | None:
    if not win or not permissions.is_granted("screen_inspection"):
        return None
    try:
        import win32con
        import win32gui
        import win32process

        hwnd = win32gui.WindowFromPoint((nx, ny))
        if win32process.GetWindowThreadProcessId(hwnd)[1] != win.pid:
            return None
        info = win32gui.GetScrollInfo(hwnd, win32con.SB_VERT, win32con.SIF_POS)
        return hwnd, info[4]
    except Exception:
        return None


def mouse_scroll(
    x: int,
    y: int,
    delta: int,
    *,
    window: str = "",
    speed: Any = None,
    cancel_ev: Any = None,
) -> dict:
    from nikki.agent.mouse_motion import MouseOverrideError, current_position, smooth_move

    if isinstance(delta, bool) or not isinstance(delta, int) or delta == 0:
        raise AgentError("invalid_delta", "Scroll delta must be a non-zero integer.")

    pag = _pyautogui()
    [(lx, ly, nx, ny)], target_win = _prepare_mouse_points([(x, y)], window, pag)
    before = _capture_ui_state(target_win) if target_win is not None else None
    try:
        sx, sy = current_position(pag, nx, ny)
        moved = smooth_move(pag, sx, sy, nx, ny, speed=speed, cancel_ev=cancel_ev)
        if not moved:
            raise AgentError("cancelled", "Mouse movement was cancelled.")
        point = _check_point_target(nx, ny, target_win)
        if target_win is not None and (point is None or point[0] != target_win.hwnd):
            raise AgentError("focus_failed", "The target window moved before scrolling.")
        initial = _scroll_position(target_win, nx, ny)
        # PyAutoGUI's Windows backend passes the argument directly to mouse_event.
        if sys.platform == "win32":
            from win32con import WHEEL_DELTA
            pag.scroll(delta * WHEEL_DELTA, x=nx, y=ny)
        else:
            pag.scroll(delta, x=nx, y=ny)
    except (AgentError, MouseOverrideError):
        raise
    except Exception as exc:
        raise AgentError("mouse_failed", f"Couldn't scroll at ({lx}, {ly}): {type(exc).__name__}.") from exc

    effect = _pointer_result(target_win, before)
    final = _scroll_position(target_win, nx, ny)
    if initial and final and initial[0] == final[0] and (initial[1] - final[1]) * delta > 0:
        effect.update(changed=True, verified=True, evidence="The scroll position moved in the requested direction.")
    return {
        "x": lx,
        "y": ly,
        "native_x": nx,
        "native_y": ny,
        "delta": delta,
        "window": str(window or "").strip(),
        "hwnd": target_win.hwnd if target_win is not None else None,
        **effect,
    }


def mouse_move(x: int, y: int, *, window: str = "", speed: Any = None, cancel_ev: Any = None) -> dict:
    from nikki.agent.mouse_motion import current_position, smooth_move

    pag = _pyautogui()
    [(lx, ly, nx, ny)], target = _prepare_mouse_points([(x, y)], window, pag)
    sx, sy = current_position(pag, nx, ny)
    if not smooth_move(pag, sx, sy, nx, ny, speed=speed, cancel_ev=cancel_ev):
        raise AgentError("cancelled", "Mouse movement was cancelled.")
    point = _check_point_target(nx, ny, target)
    if target is not None and (point is None or point[0] != target.hwnd):
        raise AgentError("focus_failed", "The target window moved before the cursor arrived.")
    return {"x": lx, "y": ly, "native_x": nx, "native_y": ny, "window": window,
            "hwnd": target.hwnd if target else None, "verified": current_position(pag, -1, -1) == (nx, ny)}


def mouse_right_click(x: int, y: int, *, window: str = "", speed: Any = None, cancel_ev: Any = None) -> dict:
    return mouse_click(x, y, button="right", window=window, speed=speed, cancel_ev=cancel_ev)


def mouse_triple_click(x: int, y: int, *, window: str = "", speed: Any = None, cancel_ev: Any = None) -> dict:
    return mouse_click(x, y, clicks=3, window=window, speed=speed, cancel_ev=cancel_ev)


def app_scroll(window: str, delta: int, *, speed: Any = None, cancel_ev: Any = None) -> dict:
    target, win = _require_writable_window(window, "no_window", "Which window should I scroll?")
    rect = win32_windows.visible_rect(win.hwnd)
    if not rect:
        raise AgentError("no_window", "The target has no visible bounds.")
    left, top, right, bottom = rect
    x, y = dpi.native_to_logical((left + right) / 2, (top + bottom) / 2)
    return mouse_scroll(round(x), round(y), delta, window=target, speed=speed, cancel_ev=cancel_ev)


def app_wait(window: str, *, timeout_s: float = 10.0) -> dict:
    target = _require(window, "no_window", "Which window should I wait for?")
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not 0 <= timeout_s <= 10:
        raise AgentError("invalid_timeout", "Window wait must be between 0 and 10 seconds.")
    started = time.monotonic()
    while True:
        win = _find_window(target)
        if win is not None:
            with ui_policy.agent_policy_scope():
                refusal = ui_policy.check(win, read_only=True)
            if refusal:
                raise AgentError(*refusal)
            stem, label, title = _safe_window_labels(win)
            return {"window": label, "ready": True, "hwnd": win.hwnd, "title": title,
                    "process": stem, "elapsed_ms": round((time.monotonic() - started) * 1000), "verified": True}
        remaining = timeout_s - (time.monotonic() - started)
        if remaining <= 0:
            return {
                "window": target,
                "ready": False,
                "hwnd": None,
                "title": "",
                "process": "",
                "elapsed_ms": round((time.monotonic() - started) * 1000),
                "verified": False,
            }
        time.sleep(min(_OPEN_POLL_S, remaining))


def screen_info() -> dict:
    from nikki.agent.mouse_motion import current_position
    from nikki.agent.window_guard import inspect_foreground

    if not permissions.is_granted("screen_inspection"):
        raise AgentError("not_allowed", "Screen inspection is disabled.")
    screens = dpi.screen_specs()
    native = current_position(_pyautogui())
    status = inspect_foreground()
    return {"monitors": screens, "cursor_native": native, "cursor_logical": dpi.native_to_logical(*native, screens),
            "foreground_app": status.app, "verified": bool(screens)}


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


def _can_probe_uia(win: Any) -> bool:
    fn = getattr(ui_automation, "inspect_window", None)
    if fn is None:
        return False
    is_real = getattr(fn, "__module__", "") == "nikki.automation.ui_automation"
    if not is_real:
        return True
    if not ui_automation.available():
        return False
    return win32_windows.window_info(win.hwnd) is not None


def _clipboard_digest() -> str | None:
    try:
        import pyperclip

        text = str(pyperclip.paste() or "")
        return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
    except Exception:
        return None


def _capture_ui_state(win: Any, *, check_clipboard: bool = False) -> dict[str, Any]:
    info = win32_windows.window_info(win.hwnd)
    fg_hwnd, fg_title = _foreground_window_info()
    state: dict[str, Any] = {
        "window_present": info is not None,
        "title": info.title if info is not None else "",
        "foreground_hwnd": fg_hwnd,
        "foreground_title": fg_title,
        "uia_ok": False,
        "text_len": None,
        "text_digest": None,
        "controls_sig": None,
        "tabs_sig": None,
        "clipboard_digest": _clipboard_digest() if check_clipboard else None,
    }
    if _can_probe_uia(win):
        try:
            res = ui_automation.inspect_window(win)
            if getattr(res, "ok", False):
                data = dict(getattr(res, "data", None) or {})
                uia_text = str(data.get("text") or "")
                state["uia_ok"] = True
                state["text_len"] = len(uia_text)
                state["text_digest"] = hashlib.sha256(uia_text.encode("utf-8", errors="replace")).hexdigest()
                state["controls_sig"] = tuple(str(c) for c in (data.get("controls") or []))
                state["tabs_sig"] = tuple(str(t) for t in (data.get("tabs") or []))
                if not state["title"] and data.get("window"):
                    state["title"] = str(data.get("window") or "")
        except Exception:
            pass
    return state


def _state_delta(before: dict[str, Any], after: dict[str, Any], target_hwnd: int) -> str:
    if before["window_present"] and not after["window_present"]:
        return "Target window closed after input."
    if before["title"] != after["title"] and (before["title"] or after["title"]):
        return "Target window title changed after input."
    if before["uia_ok"] and after["uia_ok"]:
        if before["text_len"] != after["text_len"]:
            return f"Observed UIA text length change ({before['text_len']} -> {after['text_len']} chars)."
        if before["text_digest"] != after["text_digest"]:
            return "Observed UIA text content change in target window."
        if before["controls_sig"] != after["controls_sig"]:
            return "Observed UIA controls change in target window."
        if before["tabs_sig"] != after["tabs_sig"]:
            return "Observed window tabs change after input."
    elif after["uia_ok"] and not before["uia_ok"]:
        return "Target window UIA tree became readable after input."
    if (
        after["foreground_hwnd"] != before["foreground_hwnd"]
        and after["foreground_hwnd"] not in (None, 0, target_hwnd)
    ):
        return "Foreground window changed after input."
    if (
        after["foreground_hwnd"] == before["foreground_hwnd"]
        and after["foreground_title"] != before["foreground_title"]
        and (after["foreground_title"] or before["foreground_title"])
    ):
        return "Foreground window title changed after input."
    if (
        before["clipboard_digest"] is not None
        and after["clipboard_digest"] is not None
        and before["clipboard_digest"] != after["clipboard_digest"]
    ):
        return "Clipboard contents changed after shortcut."
    return ""


def _wait_for_ui_delta(
    win: Any,
    before: dict[str, Any],
    *,
    check_clipboard: bool = False,
) -> str:
    after = _capture_ui_state(win, check_clipboard=check_clipboard)
    evidence = _state_delta(before, after, win.hwnd)
    if evidence or os.environ.get("PYTEST_CURRENT_TEST"):
        return evidence
    deadline = time.monotonic() + 0.3
    while time.monotonic() < deadline:
        time.sleep(0.06)
        after = _capture_ui_state(win, check_clipboard=check_clipboard)
        evidence = _state_delta(before, after, win.hwnd)
        if evidence:
            return evidence
    return ""


def app_hotkey(window: str, keys: list[str] | str) -> dict:
    from nikki.interaction import system_control

    target, win = _require_writable_window(window, "no_window", "Which window should receive the hotkey?")
    key_list = _parse_keys(keys)
    check_clipboard = "ctrl" in key_list and bool(set(key_list) & {"c", "x"})
    before = _capture_ui_state(win, check_clipboard=check_clipboard)
    select_all = key_list == ["ctrl", "a"]
    selection = ui_automation.text_selection(win) if select_all else None
    if not system_control.send_hotkey(target, key_list, expected_window=win):
        raise AgentError("hotkey_failed", f"Couldn't send {'+'.join(key_list)} to '{target}'.")
    if selection and selection.ok:
        after = ui_automation.text_selection(win, select_if_empty=selection.data["identity"])
        if after.verified:
            return {"window": target, "keys": key_list, "hwnd": win.hwnd, "sent": True, "delivered": True,
                    "selection_method": after.data["method"], "selection_corrected": after.data["corrected"],
                    "changed": not selection.verified, "verified": True, "evidence": "The entire document is selected."}
    evidence = _wait_for_ui_delta(win, before, check_clipboard=check_clipboard)
    verified = (check_clipboard and evidence.startswith("Clipboard contents changed")) or (
        key_list in (["ctrl", "w"], ["alt", "f4"]) and evidence.startswith("Target window closed")
    )
    changed = bool(evidence)
    if not evidence:
        evidence = f"No observable UI state change was detected after sending {'+'.join(key_list)} to '{target}'."
    return {
        "window": target,
        "keys": key_list,
        "hwnd": win.hwnd,
        "verified": verified,
        "evidence": evidence,
        "sent": True, "delivered": True, "changed": changed,
    }


def app_send_keys(window: str, text: str, press_enter: bool = False) -> dict:
    from nikki.interaction import system_control

    target, win = _require_writable_window(window, "no_window", "Which window should receive the text?")
    if text is None or str(text) == "":
        raise AgentError("no_text", "What text should I send?")
    before = _capture_ui_state(win)
    if not system_control.send_keys_to_target(target, str(text), press_enter=bool(press_enter), expected_window=win):
        raise AgentError("send_keys_failed", f"Couldn't send keys to '{target}'.")
    evidence = _wait_for_ui_delta(win, before)
    changed = bool(evidence)
    if not changed:
        evidence = f"No observable UI state change was detected after sending keys to '{target}'."
    return {
        "window": target,
        "length": len(str(text)),
        "press_enter": bool(press_enter),
        "hwnd": win.hwnd,
        "verified": None, "delivered": True, "changed": changed,
        "evidence": evidence,
        "sent": True,
    }


def _resolve_observation_window(window: str) -> tuple[str, Any]:
    target = str(window or "").strip()
    if target:
        win = _find_window(target)
        if win is None:
            raise AgentError("no_window", f"I couldn't find an open window for '{target}'.")
    else:
        win = _active_window()
    if win is not None:
        with ui_policy.agent_policy_scope():
            refusal = ui_policy.check(win, read_only=True)
        if refusal is not None:
            raise AgentError(refusal[0], refusal[1])
    elif not permissions.is_granted("screen_inspection"):
        raise AgentError(
            "not_allowed",
            "Permission to screen inspection has not been granted. You can enable it in the Nikki Control Hub.",
        )
    return target, win


def _safe_window_labels(win: Any) -> tuple[str, str, str]:
    if win is None:
        return "", "", ""
    stem = win.process.lower().removesuffix(".exe")
    app_name = ui_policy.app_label(win)
    window_title = "Notepad" if stem == "notepad" else ui_policy.scrub_text(win.title, "")[:80]
    return stem, app_name, window_title


def app_screenshot(window: str = "") -> dict:
    target, win = _resolve_observation_window(window)
    jpeg_bytes = _capture_screenshot_jpeg(win)
    b64 = base64.b64encode(jpeg_bytes).decode("ascii") if jpeg_bytes else ""
    stem, app_name, window_title = _safe_window_labels(win)
    return {
        "window": target or app_name or "Desktop",
        "app": app_name,
        "foreground_app": stem,
        "window_title": window_title,
        "hwnd": win.hwnd if win is not None else None,
        "mime_type": "image/jpeg",
        "screenshot_b64": b64,
        "image_b64": b64,
        "bytes": len(jpeg_bytes),
        "verified": bool(b64),
    }


def app_snapshot(window: str = "") -> dict:
    from nikki.perception import desktop_scene, ocr

    target, win = _resolve_observation_window(window)
    observed_at = time.time()
    observed_rect = win32_windows.visible_rect(win.hwnd) if win is not None else None
    safe_controls: list[dict[str, Any]] = []
    elements: list[dict[str, Any]] = []
    controls_summary = "No actionable controls found."
    stem, app_name, window_title = _safe_window_labels(win)
    foreground_app = stem

    if win is not None:
        raw_items: list[dict[str, Any]] = []
        win_title = win.title
        process = win.process
        truncated = False
        try:
            res = ui_automation.list_controls(win, limit=120) if stem == "mspaint" else ui_automation.list_controls(win)
        except Exception:
            res = None
        if res is not None and getattr(res, "ok", False):
            raw_data = dict(getattr(res, "data", None) or {})
            raw_items = [_normalize_control(c) for c in (raw_data.get("controls") or [])]
            win_title = str(raw_data.get("window") or win.title)
            process = str(raw_data.get("process") or win.process)
            truncated = bool(raw_data.get("truncated"))
            for i, element in enumerate(raw_data.get("elements") or []):
                if not isinstance(element, dict):
                    continue
                control = raw_items[i] if i < len(raw_items) else element
                name = ui_policy.visible_name(control, win_title, process)
                if name is None or control.get("is_password"):
                    continue
                aid = "" if stem == "notepad" and control.get("control_type") == "TabItem" else (
                    ui_policy.scrub_text(element.get("automation_id", ""), win_title)[:80]
                )
                elements.append({**element, "name": name, "automation_id": aid,
                                 "states": tuple(control.get("states") or ())})
        safe = ui_policy.for_model({"window": win_title, "controls": raw_items}, process)
        foreground_app = str(safe.get("app") or stem)
        safe_controls = list(safe.get("controls") or [])
        controls_summary = _format_controls_summary(raw_items, win_title, process, truncated)

    jpeg_bytes = _capture_screenshot_jpeg(win)
    scene = desktop_scene.build_scene(win=win, elements=elements, screenshot_jpeg=jpeg_bytes,
                                      captured_at=observed_at)
    rect = scene.active_window.rect if scene.active_window else None
    if observed_rect != rect:
        raise AgentError("stale_scene", "The window moved during observation. Refresh the desktop snapshot.")
    screenshot_size = None
    if jpeg_bytes and rect:
        try:
            from PIL import Image

            with Image.open(io.BytesIO(jpeg_bytes)) as image:
                screenshot_size = image.size
                # Window chrome can be the only structured UIA result on custom surfaces.
                content = [node for node in scene.elements if node.rect and node.enabled and
                           node.name.casefold() not in {"system", "close", "minimize", "minimise",
                                                       "maximize", "maximise", "restore"}]
                if len(content) <= 1 and stem != "notepad" and ocr.available():
                    result = ocr.ocr_with_boxes(image)
                    scene.ocr_text = ui_policy.scrub_text(result.text, win.title)
                    left, top, right, bottom = rect
                    sx, sy = (right - left) / image.width, (bottom - top) / image.height
                    scene.ocr_boxes = [
                        ocr.OcrBox(ui_policy.scrub_text(box.text, win.title)[:80],
                                   left + round(box.x * sx), top + round(box.y * sy),
                                   max(1, round(box.w * sx)), max(1, round(box.h * sy)))
                        for box in result.boxes[:80]
                        if box.w > 0 and box.h > 0 and 0 <= box.x < box.x + box.w <= image.width
                        and 0 <= box.y < box.y + box.h <= image.height
                    ]
        except (OSError, ValueError):
            pass

    payload = scene.for_model()
    if stem == "mspaint":
        for item, original in zip(payload["elements"], elements):
            item["states"] = original["states"]
    if payload["active_window"]:
        payload["active_window"]["title"] = window_title

    summary_parts = [f"App: {app_name or foreground_app or 'Desktop'}"]
    summary_parts.append(f"Controls:\n{controls_summary}")
    if scene.ocr_text:
        summary_parts.append(f"OCR text:\n{scene.ocr_text[:600]}")

    return {
        **payload,
        "window": target or app_name or "Desktop",
        "app": app_name,
        "foreground_app": foreground_app,
        "window_title": window_title,
        "hwnd": win.hwnd if win is not None else None,
        "controls": safe_controls,
        "controls_summary": controls_summary,
        "count": len(safe_controls),
        "screenshot_size": screenshot_size,
        "image_b64": payload["screenshot_b64"],
        "mime_type": "image/jpeg",
        "summary": "\n".join(summary_parts),
        "verified": True,
    }


def inspect_target(window: str) -> Optional[dict]:
    target = str(window or "").strip()
    if not target:
        return None
    win = _find_window(target)
    if win is None:
        return None
    if win.pid == os.getpid() or _is_protected(win):
        return {
            "hwnd": win.hwnd,
            "title": "",
            "process": "",
            "class_name": getattr(win, "class_name", ""),
        }
    return {"hwnd": win.hwnd, "title": win.title, "process": win.process}


def _clipboard_sequence_number() -> int | None:
    if os.name != "nt":
        return None
    try:
        import ctypes

        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        return None


def _clipboard_owner_window() -> Any:
    """Return WindowInfo for the root window owning the clipboard.
    On Windows, returns an unreadable WindowInfo when unowned or lookup fails."""
    from nikki.agent import window_guard

    if os.name != "nt":
        return None
    try:
        import ctypes
        import win32gui

        owner = int(ctypes.windll.user32.GetClipboardOwner() or 0)
        if not owner:
            return window_guard._unreadable_window()
        root = int(win32gui.GetAncestor(owner, 2) or 0) or owner
        return win32_windows.window_info(root) or window_guard._unreadable_window(root)
    except Exception:
        return window_guard._unreadable_window()


def clipboard_read() -> dict:
    from nikki.agent import window_guard

    status = window_guard.inspect_foreground(block_private=True)
    if status.blocked:
        raise AgentError("blocked_window", status.reason or "Clipboard read blocked on protected window.")
    seq_before = _clipboard_sequence_number()
    if os.name == "nt" and seq_before is None:
        raise AgentError("blocked_window", "Clipboard sequence could not be verified.")
    owner_before = _clipboard_owner_window()
    if os.name == "nt" and (
        owner_before is None or window_guard.classify_window(owner_before, block_private=True).blocked
    ):
        raise AgentError("blocked_window", "Clipboard owner could not be verified or is a protected window.")
    import pyperclip

    try:
        text = str(pyperclip.paste() or "")
    except Exception as exc:
        raise AgentError("clipboard_failed", f"Couldn't read the clipboard ({type(exc).__name__}).") from exc
    if window_guard.inspect_foreground(block_private=True).blocked:
        raise AgentError("blocked_window", "Foreground window changed to a protected window during clipboard read.")
    seq_after = _clipboard_sequence_number()
    if os.name == "nt" and (seq_after is None or seq_after != seq_before):
        raise AgentError("blocked_window", "Clipboard changed during read; refusing to return unverified content.")
    owner_after = _clipboard_owner_window()
    if os.name == "nt" and (
        owner_after is None or window_guard.classify_window(owner_after, block_private=True).blocked
    ):
        raise AgentError("blocked_window", "Clipboard owner changed to a protected window during read.")
    return {"text": text, "length": len(text), "verified": True}


def clipboard_write(text: str) -> dict:
    from nikki.agent import window_guard

    status = window_guard.inspect_foreground(block_private=True)
    if status.blocked:
        raise AgentError("blocked_window", status.reason or "Clipboard write blocked on protected window.")
    import pyperclip

    body = str(text or "")
    if not body:
        raise AgentError("no_text", "What should I copy to the clipboard?")
    own_pid = os.getpid()
    try:
        seq_before = _clipboard_sequence_number()
        pyperclip.copy(body)
        seq_after = _clipboard_sequence_number()
        if os.name == "nt" and (seq_before is None or seq_after is None or seq_after == seq_before):
            return {"length": len(body), "verified": False}
        if window_guard.inspect_foreground(block_private=True).blocked:
            return {"length": len(body), "verified": False}
        owner = _clipboard_owner_window()
        if os.name == "nt" and (
            owner is None
            or not getattr(owner, "hwnd", 0)
            or window_guard.classify_window(owner, block_private=True).blocked
            or getattr(owner, "pid", 0) != own_pid
        ):
            return {"length": len(body), "verified": False}
        seq_pre_read = _clipboard_sequence_number()
        if os.name == "nt" and (seq_pre_read is None or seq_pre_read != seq_after):
            return {"length": len(body), "verified": False}
        back = str(pyperclip.paste() or "")
        seq_post_read = _clipboard_sequence_number()
        owner_after = _clipboard_owner_window()
        if os.name == "nt" and (
            seq_post_read is None
            or seq_post_read != seq_after
            or owner_after is None
            or not getattr(owner_after, "hwnd", 0)
            or window_guard.classify_window(owner_after, block_private=True).blocked
            or getattr(owner_after, "pid", 0) != own_pid
            or owner_after.hwnd != owner.hwnd
        ):
            return {"length": len(body), "verified": False}
    except Exception as exc:
        raise AgentError("clipboard_failed", f"Couldn't copy to the clipboard ({type(exc).__name__}).") from exc
    return {"length": len(body), "verified": back == body}


ALLOWED_PACKAGE_MANAGERS = frozenset({"winget", "pip", "npm"})
_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z0-9._/@:-]+$")
_PACKAGE_URL_RE = re.compile(r"^(?:https?|ftp|ftps|file|git|ssh|smb|data|javascript):", re.IGNORECASE)
_PACKAGE_OUTPUT_LIMIT = 4000
_PACKAGE_TIMEOUT_S = 120.0


def _cap_package_output(text: str, limit: int = _PACKAGE_OUTPUT_LIMIT) -> str:
    body = str(text or "")
    if len(body) <= limit:
        return body
    suffix = "\n...[truncated]"
    return body[: max(0, limit - len(suffix))] + suffix


def validate_package_install(
    manager: Any,
    package: Any,
) -> tuple[Optional[str], Optional[str], Optional[tuple[str, str]]]:
    """Validate package manager allowlist and strict safe package identifier."""
    mgr = str(manager or "").strip().lower()
    if mgr not in ALLOWED_PACKAGE_MANAGERS:
        return None, None, (
            "invalid_manager",
            f"Unsupported package manager '{manager}'. Allowed: winget, pip, npm.",
        )

    pkg = str(package or "").strip()
    if not pkg or len(pkg) > 200:
        return None, None, ("invalid_package", "Package name must be a non-empty string up to 200 characters.")
    if not _PACKAGE_NAME_RE.fullmatch(pkg):
        return None, None, ("invalid_package", f"Unsafe or invalid package name '{pkg}'.")
    if (
        pkg.startswith(("-", "/", "."))
        or pkg.endswith("/")
        or pkg in ("@", ":")
        or "@/" in pkg
        or ".." in pkg
        or "//" in pkg
        or "://" in pkg
        or _PACKAGE_URL_RE.match(pkg)
    ):
        return None, None, (
            "invalid_package",
            f"Package name '{pkg}' looks like a flag, path traversal, or URL, which is not allowed.",
        )
    return mgr, pkg, None


def _run_package_command(cmd: list[str], timeout_s: float = _PACKAGE_TIMEOUT_S) -> tuple[int, str, str]:
    """Execute a package manager command without shell interpolation (mockable test seam)."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    done = subprocess.run(
        cmd,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        creationflags=flags,
        env=child_env(nikki_settings=False),
    )
    return int(done.returncode), str(done.stdout or ""), str(done.stderr or "")


def _package_command(manager: str, package: str) -> list[str]:
    if manager == "winget":
        return [
            "winget",
            "install",
            "--id",
            package,
            "--exact",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]
    if manager == "pip":
        return [sys.executable, "-m", "pip", "install", "--", package]
    if manager == "npm":
        return ["npm", "install", "--no-audit", "--no-fund", "--", package]
    raise AgentError("invalid_manager", f"Unsupported package manager '{manager}'.")


def package_install(manager: str, package: str, *, dry_run: bool = False) -> dict:
    """Install a package via an allowlisted manager (winget/pip/npm) with strict validation."""
    mgr, pkg, err = validate_package_install(manager, package)
    if err is not None or mgr is None or pkg is None:
        code, message = err or ("invalid_package", "Invalid package specification.")
        raise AgentError(code, message)

    cmd = _package_command(mgr, pkg)
    if dry_run:
        return {
            "ok": True,
            "manager": mgr,
            "package": pkg,
            "dry_run": True,
            "command": cmd,
            "exit_code": 0,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "verified": True,
            "error": "",
            "summary": f"Dry run: would run {' '.join(cmd)}",
        }

    try:
        code, stdout, stderr = _run_package_command(cmd, timeout_s=_PACKAGE_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        out_raw = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_raw = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {
            "ok": False,
            "manager": mgr,
            "package": pkg,
            "dry_run": False,
            "command": cmd,
            "exit_code": -1,
            "stdout": _cap_package_output(redact_text(out_raw)),
            "stderr": _cap_package_output(redact_text(err_raw)),
            "timed_out": True,
            "verified": False,
            "error": f"{mgr} install timed out after {int(_PACKAGE_TIMEOUT_S)}s.",
            "summary": f"Timed out installing {pkg} via {mgr}.",
        }
    except FileNotFoundError:
        return {
            "ok": False,
            "manager": mgr,
            "package": pkg,
            "dry_run": False,
            "command": cmd,
            "exit_code": -1,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "verified": False,
            "error": f"Package manager '{mgr}' is not installed or not on PATH.",
            "summary": f"Package manager '{mgr}' was not found.",
        }
    except OSError as exc:
        err_msg = redact_text(str(exc))
        return {
            "ok": False,
            "manager": mgr,
            "package": pkg,
            "dry_run": False,
            "command": cmd,
            "exit_code": -1,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "verified": False,
            "error": f"Failed to run {mgr}: {err_msg}",
            "summary": f"Failed to install {pkg} via {mgr}: {err_msg}",
        }

    ok = int(code) == 0
    return {
        "ok": ok,
        "manager": mgr,
        "package": pkg,
        "dry_run": False,
        "command": cmd,
        "exit_code": int(code),
        "stdout": _cap_package_output(redact_text(stdout)),
        "stderr": _cap_package_output(redact_text(stderr)),
        "timed_out": False,
        "verified": ok,
        "error": "" if ok else f"{mgr} install exited with code {int(code)}.",
        "summary": (
            f"Installed {pkg} via {mgr}."
            if ok
            else f"Failed to install {pkg} via {mgr} (exit code {int(code)})."
        ),
    }
