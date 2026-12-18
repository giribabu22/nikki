from __future__ import annotations

import inspect
from typing import Any

from nikki.agent.drivers.base import ComputerDriver, Observation


def _apps() -> Any:
    from nikki.agent import apps

    return apps


class WindowsDriver(ComputerDriver):
    name = "windows"
    platform = "win32"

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
