from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

FOLLOW_OS = ("", "default", "system", "os")

_WIN_PROGIDS = {
    "chromehtml": ("Google Chrome", "chrome"),
    "chromebhtml": ("Google Chrome Beta", "chrome-beta"),
    "chromedhtml": ("Google Chrome Dev", "chrome-dev"),
    "chromesshtm": ("Google Chrome Canary", "chrome-canary"),
    "msedgehtm": ("Microsoft Edge", "msedge"),
    "msedgebhtml": ("Microsoft Edge Beta", "msedge-beta"),
    "msedgedhtml": ("Microsoft Edge Dev", "msedge-dev"),
    "msedgeshtml": ("Microsoft Edge Canary", "msedge-canary"),
}

_CHROMIUM_EXES = {
    "brave.exe": "Brave",
    "vivaldi.exe": "Vivaldi",
    "chromium.exe": "Chromium",
    "chrome.exe": "Chromium",
    "msedge.exe": "Microsoft Edge",
}

_LINUX_DESKTOP = {
    "google-chrome": ("Google Chrome", "chrome"),
    "google-chrome-beta": ("Google Chrome Beta", "chrome-beta"),
    "google-chrome-unstable": ("Google Chrome Dev", "chrome-dev"),
    "microsoft-edge": ("Microsoft Edge", "msedge"),
    "microsoft-edge-beta": ("Microsoft Edge Beta", "msedge-beta"),
    "microsoft-edge-dev": ("Microsoft Edge Dev", "msedge-dev"),
}

_LINUX_EXES = {
    "brave-browser": ("Brave", ("brave-browser", "brave")),
    "com.brave.browser": ("Brave", ("brave-browser", "brave")),
    "vivaldi-stable": ("Vivaldi", ("vivaldi-stable", "vivaldi")),
    "chromium": ("Chromium", ("chromium", "chromium-browser")),
    "chromium-browser": ("Chromium", ("chromium-browser", "chromium")),
}

_MAC_BUNDLES = {
    "com.google.chrome": ("Google Chrome", "chrome"),
    "com.google.chrome.beta": ("Google Chrome Beta", "chrome-beta"),
    "com.google.chrome.dev": ("Google Chrome Dev", "chrome-dev"),
    "com.google.chrome.canary": ("Google Chrome Canary", "chrome-canary"),
    "com.microsoft.edgemac": ("Microsoft Edge", "msedge"),
    "com.microsoft.edgemac.beta": ("Microsoft Edge Beta", "msedge-beta"),
    "com.microsoft.edgemac.dev": ("Microsoft Edge Dev", "msedge-dev"),
}

_MAC_APPS = {
    "com.brave.browser": ("Brave", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
    "com.vivaldi.vivaldi": ("Vivaldi", "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi"),
    "org.chromium.chromium": ("Chromium", "/Applications/Chromium.app/Contents/MacOS/Chromium"),
}


@dataclass(frozen=True)
class DefaultBrowser:
    name: str
    target: Optional[str]

    @property
    def drivable(self) -> bool:
        return bool(self.target)


def is_path(channel: Optional[str]) -> bool:
    return bool(channel) and (os.path.isabs(channel) or channel.lower().endswith(".exe"))


def launch_options(channel: Optional[str]) -> dict:
    if not channel:
        return {}
    if is_path(channel):
        return {"executable_path": channel}
    return {"channel": channel}


def slug(channel: str) -> str:
    if is_path(channel):
        return Path(channel).stem.lower().replace(" ", "-")
    return channel


def _exe_from_command(command: str) -> Optional[str]:
    try:
        parts = shlex.split(command, posix=False)
    except ValueError:
        return None
    if not parts:
        return None
    exe = parts[0].strip('"')
    return exe if exe else None


def _windows() -> Optional[DefaultBrowser]:
    try:
        import winreg
    except ImportError:
        return None
    base = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations"
    prog_id = ""
    for scheme in ("https", "http"):
        for key in (rf"{base}\{scheme}\UserChoiceLatest\ProgId", rf"{base}\{scheme}\UserChoice"):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                    prog_id = str(winreg.QueryValueEx(handle, "ProgId")[0] or "")
            except OSError:
                continue
            if prog_id:
                break
        if prog_id:
            break
    if not prog_id:
        return None
    known = _WIN_PROGIDS.get(prog_id.lower())
    if known:
        return DefaultBrowser(*known)
    command = ""
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog_id}\shell\open\command") as handle:
            command = str(winreg.QueryValueEx(handle, "")[0] or "")
    except OSError:
        pass
    exe = _exe_from_command(command)
    if exe and Path(exe).name.lower() in _CHROMIUM_EXES and Path(exe).is_file():
        return DefaultBrowser(_CHROMIUM_EXES[Path(exe).name.lower()], exe)
    name = Path(exe).stem.title() if exe else prog_id
    if prog_id.lower().startswith("firefox"):
        name = "Firefox"
    return DefaultBrowser(name, None)


def _linux() -> Optional[DefaultBrowser]:
    try:
        out = subprocess.run(
            ["xdg-settings", "get", "default-web-browser"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    desktop = out.removesuffix(".desktop").lower()
    if desktop in _LINUX_DESKTOP:
        return DefaultBrowser(*_LINUX_DESKTOP[desktop])
    if desktop in _LINUX_EXES:
        name, commands = _LINUX_EXES[desktop]
        for command in commands:
            exe = shutil.which(command)
            if exe:
                return DefaultBrowser(name, exe)
        return DefaultBrowser(name, None)
    return DefaultBrowser(desktop.split(".")[-1].title(), None)


def _mac() -> Optional[DefaultBrowser]:
    plist = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    try:
        handlers = plistlib.loads(plist.read_bytes()).get("LSHandlers", [])
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    bundle = ""
    for scheme in ("https", "http"):
        for handler in handlers:
            if str(handler.get("LSHandlerURLScheme", "")).lower() == scheme:
                bundle = str(handler.get("LSHandlerRoleAll", "")).lower()
                break
        if bundle:
            break
    if not bundle:
        return DefaultBrowser("Safari", None)
    if bundle in _MAC_BUNDLES:
        return DefaultBrowser(*_MAC_BUNDLES[bundle])
    if bundle in _MAC_APPS:
        name, exe = _MAC_APPS[bundle]
        return DefaultBrowser(name, exe if Path(exe).is_file() else None)
    return DefaultBrowser(bundle.split(".")[-1].title(), None)


def detect() -> Optional[DefaultBrowser]:
    try:
        if sys.platform == "win32":
            return _windows()
        if sys.platform == "darwin":
            return _mac()
        return _linux()
    except Exception:
        return None


def fallback() -> Optional[str]:
    return "msedge" if sys.platform == "win32" else None


def resolve() -> Optional[str]:
    found = detect()
    if found is not None and found.drivable:
        return found.target
    return fallback()


def describe() -> str:
    found = detect()
    if found is None:
        return "couldn't read the default browser"
    if found.drivable:
        return f"{found.name} (your default browser)"
    backup = fallback() or "Playwright's Chromium"
    return f"{found.name} is your default but can't be driven, so {backup} is used"
