"""App & UI Automation tools for the agent runner (A5): open/focus/close/manage
apps and list/inspect/click/type/hotkey into controls through Windows UIA and Win32."""
from __future__ import annotations

import io
import math
import os
import re
import subprocess
import sys
import time
from typing import Any, Optional

from nikki.agent import window_guard
from nikki.agent.agent_common import AgentError
from nikki.automation import ui_automation, ui_policy
from nikki.core import permissions
from nikki.core.child_env import child_env
from nikki.core.redact import redact_text
from nikki.perception import dpi, win32_windows

_SUMMARY_CONTROL_LIMIT = 40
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


def _find_window(query: str) -> Any:
    try:
        matches = win32_windows.find_windows(query)
        return matches[0] if matches else None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.apps:44", _nikki_exc)
        return None


def _is_protected(win: Any) -> bool:
    return window_guard.classify_window(win, block_private=True).blocked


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


def _pyautogui() -> Any:
    from nikki.interaction import system_control

    return system_control.pyautogui


def _protected_in_view(win: Any, rect: Any) -> bool:
    if win is not None and _is_protected(win):
        return True
    try:
        others = _list_non_minimized_windows(strict=True)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.apps:106", _nikki_exc)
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
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.apps:138", _nikki_exc)
    if win is not None:
        return b""
    try:
        return b"" if _protected_in_view(None, None) else proactive_vision.capture_screen_jpeg()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.apps:144", _nikki_exc)
        return b""


def _foreground_window_info() -> tuple[int | None, str]:
    try:
        import win32gui

        hwnd = int(win32gui.GetForegroundWindow() or 0)
        if not hwnd:
            return None, ""
        return hwnd, str(win32gui.GetWindowText(hwnd) or "")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.apps:156", _nikki_exc)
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
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.apps:203", _nikki_exc)
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            for widget in app.topLevelWidgets():
                if widget.internalWinId() and int(widget.winId()) == int(hwnd):
                    return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.apps:213", _nikki_exc)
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
