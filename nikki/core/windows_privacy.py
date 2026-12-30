"""Windows' own privacy switches for the microphone and camera.

Nikki's in-app permission (core/permissions.py) is only half the story:
Windows keeps three switches per device under
HKCU/HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\CapabilityAccessManager\\ConsentStore\\<device>,
and any one set to "Deny" silently gives a desktop app no audio or video:

  HKLM ...\\<device>             Value  "access for this device" (admin, whole PC)
  HKCU ...\\<device>             Value  "<device> access" for this user
  HKCU ...\\<device>\\NonPackaged Value  "Let desktop apps access your <device>"

A missing value means Windows' default, which is allowed. Nikki only reads
these keys; turning a switch back on is the user's call, in Windows Settings
(open_settings() takes them straight to the right page)."""
from __future__ import annotations

import os
import sys
from collections.abc import Callable

MICROPHONE = "microphone"
CAMERA = "webcam"

ALLOWED = "allowed"
BLOCKED_DEVICE = "blocked_device"
BLOCKED_USER = "blocked_user"
BLOCKED_DESKTOP_APPS = "blocked_desktop_apps"
UNKNOWN = "unknown"

_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
_SETTINGS_URI = {MICROPHONE: "ms-settings:privacy-microphone", CAMERA: "ms-settings:privacy-webcam"}
_NAMES = {MICROPHONE: "microphone", CAMERA: "camera"}

Reader = Callable[[str, str], "str | None"]


def _read_registry(hive: str, subkey: str) -> str | None:
    import winreg

    root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
    try:
        with winreg.OpenKey(root, subkey) as key:
            value, _kind = winreg.QueryValueEx(key, "Value")
            return str(value)
    except OSError:
        return None


def status(device: str, reader: Reader | None = None) -> str:
    """ALLOWED, one of the BLOCKED_* states, or UNKNOWN off Windows."""
    if reader is None:
        if sys.platform != "win32":
            return UNKNOWN
        reader = _read_registry
    base = f"{_KEY}\\{device}"
    try:
        if (reader("HKLM", base) or "").lower() == "deny":
            return BLOCKED_DEVICE
        if (reader("HKCU", base) or "").lower() == "deny":
            return BLOCKED_USER
        if (reader("HKCU", f"{base}\\NonPackaged") or "").lower() == "deny":
            return BLOCKED_DESKTOP_APPS
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.windows_privacy:63", _nikki_exc)
        return UNKNOWN
    return ALLOWED


def is_blocked(device: str, reader: Reader | None = None) -> bool:
    return status(device, reader) not in (ALLOWED, UNKNOWN)


def explain(device: str, state: str) -> str:
    """One plain sentence on what's wrong and which switch fixes it."""
    name = _NAMES.get(device, device)
    if state == BLOCKED_DEVICE:
        return (f"Windows has the {name} turned off for this whole PC. In Windows Settings, turn on "
                f"\"{name.capitalize()} access\" (an administrator may need to do this).")
    if state == BLOCKED_USER:
        return f"Windows is blocking the {name} for your account. In Windows Settings, turn on \"{name.capitalize()} access\"."
    if state == BLOCKED_DESKTOP_APPS:
        return (f"Windows is blocking desktop apps from the {name}. In Windows Settings, turn on "
                f"\"Let desktop apps access your {name}\".")
    if state == ALLOWED:
        return f"Windows allows apps to use the {name}."
    return f"Couldn't read Windows' {name} privacy setting."


def open_settings(device: str) -> bool:
    """Open the matching Windows Settings privacy page."""
    uri = _SETTINGS_URI.get(device)
    if not uri or sys.platform != "win32":
        return False
    try:
        os.startfile(uri)
        return True
    except OSError:
        return False
