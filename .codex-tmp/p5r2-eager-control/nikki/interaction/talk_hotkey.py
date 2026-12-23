"""Talk from anywhere: a global Windows hotkey (default Ctrl+Alt+N) that
does exactly what tapping Nikki does -- starts a listen, or cuts her off
mid-sentence -- even when she's hidden behind other windows.

Registered with the Win32 RegisterHotKey on a small daemon thread with its
own message loop (no extra package, no keyboard hook: Windows only tells us
about this one key combination). The callback runs on that thread; the
caller marshals it to the Qt thread. NIKKI_TALK_HOTKEY sets the combination
("ctrl+alt+n", "ctrl+shift+space", "alt+f9"...), "off" disables it.
"""
from __future__ import annotations

import ctypes
import os
import threading
from typing import Callable

ENV = "NIKKI_TALK_HOTKEY"
DEFAULT = "ctrl+alt+n"

_MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
_MOD_NOREPEAT = 0x4000
_NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "home": 0x24, "end": 0x23, "insert": 0x2D,
               "pause": 0x13, "backquote": 0xC0, "`": 0xC0}
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_HOTKEY_ID = 0x4E4B
STOP_ENV = "NIKKI_STOP_HOTKEY"
STOP_DEFAULT = "ctrl+alt+shift+x"
STOP_HOTKEY_ID = 0x4E4C
TOGGLE_HOTKEY_ID = 0x4E4D
HUD_HOTKEY_ID = 0x4E4E
HUD_TOGGLE_DEFAULT = "ctrl+alt+h"


def spec_from_env(env: str = ENV, default: str = DEFAULT) -> str | None:
    """The configured combination, or None when it's turned off."""
    spec = os.getenv(env, default).strip().lower()
    return None if spec in ("", "off", "none", "false") else spec


def parse(spec: str) -> tuple[int, int] | None:
    """("ctrl+alt+n") -> (modifier flags, virtual-key code), or None if it
    isn't a usable combination. At least one modifier is required, so a bare
    letter can never be swallowed from every app."""
    mods, key = 0, None
    for part in (p.strip() for p in spec.lower().split("+")):
        if part in _MODIFIERS:
            mods |= _MODIFIERS[part]
        elif key is not None or not part:
            return None
        elif len(part) == 1 and part.isalnum():
            key = ord(part.upper())
        elif part in _NAMED_KEYS:
            key = _NAMED_KEYS[part]
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            key = 0x70 + int(part[1:]) - 1
        else:
            return None
    if not mods or key is None:
        return None
    return mods, key


def display(spec: str) -> str:
    return "+".join(p.capitalize() if len(p) > 1 else p.upper() for p in spec.split("+"))


class TalkHotkey:
    """start() registers and returns whether Windows accepted the
    combination (False when another app already owns it); status says
    which, for Feature Status."""

    def __init__(
        self,
        on_press: Callable[[], None],
        spec: str | None = None,
        hotkey_id: int = _HOTKEY_ID,
        name: str = "talk",
        *,
        toggle: bool = False,
        on_stop: Callable[[], None] | None = None,
        is_active_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._on_press = on_press
        self.spec = spec
        self._id = hotkey_id
        self._name = name
        self._toggle = bool(toggle)
        self._on_stop = on_stop
        self._is_active_fn = is_active_fn
        self._toggled = False
        self.status = "off"
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._registered = False

    def _handle_press(self) -> None:
        if not self._toggle:
            self._on_press()
            return
        if self._is_active_fn is not None:
            try:
                active = bool(self._is_active_fn())
            except Exception:
                active = self._toggled
        else:
            active = self._toggled
        if active:
            self._toggled = False
            (self._on_stop or self._on_press)()
        else:
            self._toggled = True
            self._on_press()

    def trigger(self) -> None:
        """Invoke the hotkey action directly (useful for UI buttons and tests)."""
        self._handle_press()

    def start(self) -> bool:
        if not self.spec:
            self.status = "off"
            return False
        parsed = parse(self.spec)
        if parsed is None:
            self.status = f"invalid: {self.spec!r}"
            return False
        if os.name != "nt":
            self.status = "off"
            return False
        self._thread = threading.Thread(target=self._loop, args=parsed, name=f"nikki-{self._name}-hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        self.status = f"on: {display(self.spec)}" if self._registered else f"taken by another app: {display(self.spec)}"
        return self._registered

    def _loop(self, mods: int, vk: int) -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        user32.UnregisterHotKey(None, self._id)
        self._registered = bool(user32.RegisterHotKey(None, self._id, mods | _MOD_NOREPEAT, vk))
        self._ready.set()
        if not self._registered:
            return
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY and msg.wParam == self._id:
                    try:
                        self._handle_press()
                    except Exception as exc:
                        print(f"Nikki: {self._name} hotkey handler failed ({type(exc).__name__}: {exc})", flush=True)
        finally:
            user32.UnregisterHotKey(None, self._id)

    def stop(self) -> None:
        if self._thread is not None and self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread.join(timeout=2.0)
        self._toggled = False
        self.status = "off"


class ToggleHotkey(TalkHotkey):
    """Global toggle-start/stop hotkey helper: starts on idle, stops when active."""

    def __init__(
        self,
        on_start: Callable[[], None],
        on_stop: Callable[[], None] | None = None,
        is_active_fn: Callable[[], bool] | None = None,
        spec: str | None = DEFAULT,
        hotkey_id: int = TOGGLE_HOTKEY_ID,
        name: str = "toggle",
    ) -> None:
        super().__init__(
            on_start,
            spec=spec,
            hotkey_id=hotkey_id,
            name=name,
            toggle=True,
            on_stop=on_stop,
            is_active_fn=is_active_fn,
        )


def make_hud_toggle_hotkey(
    on_toggle: Callable[[], None],
    spec: str | None = HUD_TOGGLE_DEFAULT,
    hotkey_id: int = HUD_HOTKEY_ID,
) -> TalkHotkey:
    """Create a global hotkey helper for toggling the live HUD pill / session."""
    return TalkHotkey(on_toggle, spec=spec, hotkey_id=hotkey_id, name="hud")
