"""Instant kill-switch: double-Esc global and in-app monitor.

Never consumes or blocks single ``Esc`` presses (Win32 ``WH_KEYBOARD_LL``
always calls ``CallNextHookEx``; Qt ``eventFilter`` always returns ``False``).
When two ``VK_ESCAPE`` / ``Qt.Key_Escape`` key-downs occur within
``window_ms`` (default 400 ms) while enabled (``NIKKI_DOUBLE_ESC_KILL``,
default ``True``), invokes ``on_trigger()`` and resets the detector so a
third rapid press does not immediately re-fire.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from typing import Any, Callable

ENV = "NIKKI_DOUBLE_ESC_KILL"
DEFAULT_WINDOW_MS = 400

_WH_KEYBOARD_LL = 13
_WM_KEYDOWN = 0x0100
_WM_SYSKEYDOWN = 0x0104
_WM_QUIT = 0x0012
_VK_ESCAPE = 0x1B


def double_esc_enabled() -> bool:
    """Return True when double-Esc emergency stop is enabled (default True)."""
    try:
        from nikki.core import settings

        if ENV in settings.SETTINGS:
            return settings.get_bool(ENV)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.kill_hotkey:35", _nikki_exc)
    raw = os.getenv(ENV)
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() in ("1", "true", "yes", "on")


class DoubleEscMonitor:
    """Detects a rapid double-press of ``Esc`` globally (Win32 LL hook) or
    inside the Qt application via ``install_qt_filter(app)``."""

    def __init__(
        self,
        on_trigger: Callable[[], Any],
        window_ms: float = DEFAULT_WINDOW_MS,
        enabled_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._on_trigger = on_trigger
        self.window_ms = max(50.0, float(window_ms))
        self._enabled_fn = enabled_fn or double_esc_enabled
        self._lock = threading.Lock()
        self._last_press_ms: float | None = None
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hook_id: Any = None
        self._hook_proc: Any = None
        self._ready = threading.Event()
        self._hook_active = False
        self._qt_app: Any = None
        self._qt_filter: Any = None
        self.status = "off"

    def is_enabled(self) -> bool:
        try:
            return bool(self._enabled_fn())
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.kill_hotkey:71", _nikki_exc)
            return True

    def feed_escape_press(self, now_ms: float | None = None) -> bool:
        """Pure timestamp detector: return True if two presses arrive within
        ``window_ms``, resetting state after a trigger so a 3rd press starts fresh.
        """
        now = time.monotonic() * 1000.0 if now_ms is None else float(now_ms)
        with self._lock:
            last = self._last_press_ms
            if last is not None and 0.0 <= (now - last) <= self.window_ms:
                self._last_press_ms = None
                return True
            self._last_press_ms = now
            return False

    def reset(self) -> None:
        with self._lock:
            self._last_press_ms = None

    def _safe_trigger(self) -> None:
        try:
            self._on_trigger()
        except Exception as exc:
            print(f"Nikki: double-Esc kill handler failed ({type(exc).__name__}: {exc})", flush=True)

    def _handle_escape_event(self, now_ms: float | None = None, *, async_trigger: bool = False) -> bool:
        if not self.is_enabled():
            self.reset()
            return False
        if not self.feed_escape_press(now_ms):
            return False
        if async_trigger:
            threading.Thread(target=self._safe_trigger, name="nikki-double-esc-fire", daemon=True).start()
        else:
            self._safe_trigger()
        return True

    def start(self) -> bool:
        """Install the global Win32 low-level keyboard hook on Windows."""
        if self._hook_active:
            return True
        if os.name != "nt":
            self.status = "qt_fallback"
            return False
        self._ready.clear()
        self._thread = threading.Thread(target=self._hook_loop, name="nikki-double-esc-hook", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)
        self.status = "on: double-Esc" if self._hook_active else "unavailable"
        return self._hook_active

    def _hook_loop(self) -> None:
        from ctypes import wintypes

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        lresult_t = ctypes.c_ssize_t
        hookproc_t = ctypes.WINFUNCTYPE(lresult_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hookproc_t, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = lresult_t
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        def _proc(n_code: int, w_param: int, l_param: int) -> int:
            try:
                if n_code >= 0 and w_param in (_WM_KEYDOWN, _WM_SYSKEYDOWN) and l_param:
                    info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    if info.vkCode == _VK_ESCAPE:
                        self._handle_escape_event(async_trigger=True)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.kill_hotkey:155", _nikki_exc)
            return user32.CallNextHookEx(self._hook_id, n_code, w_param, l_param)

        self._thread_id = kernel32.GetCurrentThreadId()
        self._hook_proc = hookproc_t(_proc)
        hook = user32.SetWindowsHookExW(_WH_KEYBOARD_LL, self._hook_proc, None, 0)
        if not hook:
            hmod = kernel32.GetModuleHandleW(None)
            hook = user32.SetWindowsHookExW(_WH_KEYBOARD_LL, self._hook_proc, hmod, 0)
        self._hook_id = hook
        self._hook_active = bool(hook)
        self._ready.set()
        if not hook:
            self._hook_proc = None
            return

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            try:
                user32.UnhookWindowsHookEx(hook)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.kill_hotkey:180", _nikki_exc)
            self._hook_id = None
            self._hook_active = False
            self._hook_proc = None

    def install_qt_filter(self, app: Any) -> Any:
        """Install a non-consuming Qt eventFilter fallback on ``app``."""
        if app is None:
            return None
        try:
            from PySide6.QtCore import QEvent, QObject, Qt
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.kill_hotkey:192", _nikki_exc)
            return None

        monitor = self
        key_press_type = QEvent.Type.KeyPress
        esc_key = Qt.Key.Key_Escape

        class _EscEventFilter(QObject):
            def eventFilter(self, watched: Any, event: Any) -> bool:
                try:
                    if event is not None and event.type() == key_press_type:
                        if event.key() == esc_key and not getattr(event, "isAutoRepeat", lambda: False)():
                            if not monitor._hook_active:
                                monitor._handle_escape_event(async_trigger=False)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("interaction.kill_hotkey:206", _nikki_exc)
                return False

        self._remove_qt_filter()
        flt = _EscEventFilter(app)
        app.installEventFilter(flt)
        self._qt_app = app
        self._qt_filter = flt
        if not self._hook_active:
            self.status = "on: qt-fallback"
        return flt

    def _remove_qt_filter(self) -> None:
        app, flt = self._qt_app, self._qt_filter
        self._qt_app = None
        self._qt_filter = None
        if app is not None and flt is not None:
            try:
                app.removeEventFilter(flt)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.kill_hotkey:226", _nikki_exc)

    def stop(self) -> None:
        self._remove_qt_filter()
        thread, tid = self._thread, self._thread_id
        self._thread = None
        self._thread_id = 0
        if thread is not None and tid and os.name == "nt":
            try:
                ctypes.windll.user32.PostThreadMessageW(tid, _WM_QUIT, 0, 0)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.kill_hotkey:237", _nikki_exc)
            if thread is not threading.current_thread():
                thread.join(timeout=2.0)
        self._hook_active = False
        self.reset()
        self.status = "off"
