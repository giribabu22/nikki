"""Full CPU speed for the camera loops, despite Windows power throttling.

Windows 11 throttles ("EcoQoS") a process it judges to be in the
background: its threads are steered to efficiency cores at a reduced
clock. Nikki is almost never the foreground window -- she sits on top of
whatever you're working in -- so the MediaPipe inference in the gesture and
hand-play loops ran throttled. Measured on an i7-13650HX (6 performance +
8 efficiency cores), per 640x480 frame:

    MediaPipe Hands      24-34 ms  ->  17 ms  opted out of throttling
    MediaPipe FaceMesh    7-11 ms  ->   2.5 ms

which takes gesture control's tracked-hand frame from ~36 ms (under the
camera's 30 fps) to ~20 ms, and steadies the frame-to-frame jitter.

full_speed() opts the process out while a camera loop runs and hands the
decision back to Windows when the last one stops, so there's no battery
cost the rest of the time. NIKKI_CAMERA_FULL_SPEED=false keeps Windows'
default throughout. A no-op off Windows, and on a Windows too old to have
the setting (it fails quietly, once).
"""
from __future__ import annotations

import sys
import threading
from contextlib import contextmanager

from nikki.core import debug_log
from nikki.core.config import CAMERA_FULL_SPEED

_lock = threading.Lock()
_holders = 0
_failed = False

# SetProcessInformation(ProcessPowerThrottling, PROCESS_POWER_THROTTLING_STATE)
_PROCESS_POWER_THROTTLING = 4
_STATE_VERSION = 1
_EXECUTION_SPEED = 0x1


def _set_throttling(opt_out: bool) -> bool:
    """Opt the process out of execution-speed throttling (opt_out=True), or
    let Windows decide again (False). True when the setting was applied."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class _State(ctypes.Structure):
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetProcessInformation.restype = wintypes.BOOL
    # Controlling EXECUTION_SPEED with its state bit off means "never
    # throttle"; controlling nothing means "system decides" (the default).
    state = _State(_STATE_VERSION, _EXECUTION_SPEED if opt_out else 0, 0)
    ok = kernel32.SetProcessInformation(
        kernel32.GetCurrentProcess(), _PROCESS_POWER_THROTTLING, ctypes.byref(state), ctypes.sizeof(state)
    )
    if not ok:
        debug_log.log("power", action="throttling", status="error", error=ctypes.get_last_error())
    return bool(ok)


@contextmanager
def full_speed():
    """Run the body unthrottled. Nests and overlaps across threads: the
    process stays opted out until the last holder exits."""
    global _holders, _failed
    enabled = CAMERA_FULL_SPEED and not _failed
    if enabled:
        with _lock:
            _holders += 1
            if _holders == 1:
                _failed = not _set_throttling(True)
                debug_log.log("power", action="full_speed", on=not _failed)
    try:
        yield
    finally:
        if enabled:
            with _lock:
                _holders -= 1
                if _holders == 0 and not _failed:
                    _set_throttling(False)
                    debug_log.log("power", action="full_speed", on=False)
