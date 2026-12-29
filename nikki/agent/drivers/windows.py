from __future__ import annotations

import inspect
import time
from typing import Any

from nikki.agent.drivers.base import ComputerDriver, Observation


def _apps() -> Any:
    from nikki.agent import apps

    return apps


class WindowsDriver(ComputerDriver):
    name = "windows"
    platform = "win32"

    def adaptive_scene(self, process: str) -> dict:
        """Avoid taking a screenshot of an unrelated or sensitive foreground app."""
        from nikki.agent import window_guard
        from nikki.agent.nuace import Blocked, Pending
        from nikki.automation import ui_automation

        if not process:
            return {**self.list_windows(), "captured_at": time.time()}
        foreground = window_guard.foreground_window()
        if not foreground or foreground.process.lower() != process:
            raise Pending("The requested application is not in front.")
        if window_guard.classify_window(foreground, block_private=True).blocked:
            raise Blocked("A protected window is in front.")
        data = self.observe().raw
        win = data.get("active_window") or {}
        if win.get("hwnd") != foreground.hwnd or win.get("pid") != foreground.pid:
            raise Pending("Focus changed during capture.")
        data["uia"] = ui_automation.available()
        if foreground.class_name == "#32770" and foreground.title == "Save As":
            result = ui_automation.read_control(foreground, "File name:")
            if result.ok and not result.data.get("truncated"):
                data["filename"] = result.data.get("value")
        return data

    def check_target(self, window: str, hwnd: int, points: tuple) -> None:
        """Re-hit-test both endpoints on the same non-interactive drawing surface."""
        from nikki.agent.nuace import Pending
        from nikki.agent import window_guard

        apps = _apps()
        target = apps._find_window(window)
        front = window_guard.foreground_window()
        if not target or not front or front.hwnd != hwnd or target.hwnd != hwnd:
            raise Pending("The approved window changed.")
        identity = None
        for x, y in points:
            point = apps.click_target(window, x, y)
            current = (point["hwnd"], point["runtime_id"], point["rect"])
            if (point["hwnd"] != hwnd or point["control_type"] not in
                    {"Pane", "Document", "Custom", "Image", "Canvas", "Group"}
                    or identity is not None and identity != current):
                raise Pending("The drawing area is obstructed or changed.")
            identity = current

    def observe(self, window: str = "", screenshot: bool = False) -> Observation:
        apps = _apps()
        data = apps.app_snapshot(window)
        shot = ""
        if screenshot:
            shot = str(apps.app_screenshot(window).get("screenshot_b64") or "")
        return Observation(
            window=str(data.get("window_title") or data.get("window") or window),
            hwnd=data.get("hwnd"),
            summary=str(data.get("summary") or ""),
            elements=tuple(data.get("elements") or ()),
            screenshot_b64=shot,
            raw=data,
        )

    def list_windows(self) -> dict:
        return _apps().list_windows()

    def focus(self, app: str) -> dict:
        return _apps().focus_app(app)

    def click_control(self, window: str, control: str) -> dict:
        return _apps().app_click(window, control)

    def click_point(self, x, y, *, button="left", clicks=1, window="") -> dict:
        return _apps().mouse_click(x, y, button=button, clicks=clicks, window=window)

    def type_into(self, window: str, control: str, text: str, replace: bool = False) -> dict:
        fn = _apps().app_type
        if "replace" in inspect.signature(fn).parameters:
            return fn(window, control, text, replace=replace)
        return fn(window, control, text)

    def send_keys(self, window: str, text: str, press_enter: bool = False) -> dict:
        fn = _apps().app_send_keys
        if "press_enter" in inspect.signature(fn).parameters:
            return fn(window, text, press_enter=press_enter)
        return fn(window, text)

    def hotkey(self, window: str, keys) -> dict:
        return _apps().app_hotkey(window, keys)

    def scroll(self, x, y, delta, window: str = "") -> dict:
        return _apps().mouse_scroll(x, y, delta, window=window)

    def drag(self, x1, y1, x2, y2, window: str = "") -> dict:
        return _apps().mouse_drag(x1, y1, x2, y2, window=window)

    def move(self, x, y, window: str = "") -> dict:
        return _apps().mouse_move(x, y, window=window)

    def wait(self, window: str, timeout_s: float = 10.0) -> dict:
        return _apps().app_wait(window, timeout_s=timeout_s)

    def open_app(self, app: str) -> dict:
        return _apps().open_app(app)

    def close_app(self, app: str) -> dict:
        return _apps().close_app(app)

    def manage_window(self, app: str, action: str, side: str = "") -> dict:
        return _apps().window_manage(app, action, side)

    def screen_info(self) -> dict:
        return _apps().screen_info()

    def clipboard_read(self) -> dict:
        return _apps().clipboard_read()

    def clipboard_write(self, text: str) -> dict:
        return _apps().clipboard_write(text)
