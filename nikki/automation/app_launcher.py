"""Open any installed app by spoken name.

Indexes the same Start Menu shortcut folders the Windows key search does
(all-users + current-user Programs folders), fuzzy-matches the spoken name
against shortcut names, and launches the .lnk directly via os.startfile --
Windows resolves the shortcut, so there's no need for pywin32 to read .lnk
targets or a slower whole-filesystem .exe crawl.

Built-in Windows apps (Notepad, Calculator, Paint, ...) are mostly Store
apps with no shortcut there, so they launch by their own program name
instead; fuzzy matching used to turn "notepad" into OneNote.

On macOS the index is the .app bundles in the Applications folders, opened
with `open -a`; on Linux it is the desktop entries (.desktop files) in the
XDG application folders, opened with `gio launch`. Windows app names
("notepad", "file explorer") map to each system's own app.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Union

IndexTarget = Union[Path, str]

_START_MENU_DIRS = [
    Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
]

_MATCH_CUTOFF = 0.75
_START_APPS_TIMEOUT_S = 3.0
_APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"

SYSTEM_APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "windows terminal": "wt.exe",
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "settings": "ms-settings:",
    "snipping tool": "snippingtool.exe",
}

ALIASES = {
    "calc": "calculator",
    "mspaint": "paint",
    "explorer": "file explorer",
    "cmd": "command prompt",
    "terminal": "windows terminal",
    "wt": "windows terminal",
    "taskmgr": "task manager",
    "code": "vs code",
    "vscode": "vs code",
    "visual studio code": "vs code",
    "windows settings": "settings",
}

_START_MENU_NAMES = {"vs code": "visual studio code"}

_OTHER_SYSTEM_NAMES = {
    "mac": {
        "notepad": "textedit",
        "file explorer": "finder",
        "task manager": "activity monitor",
        "command prompt": "terminal",
        "powershell": "terminal",
        "windows terminal": "terminal",
        "settings": "system settings",
        "control panel": "system settings",
        "snipping tool": "screenshot",
    },
    "linux": {
        "notepad": "text editor",
        "file explorer": "files",
        "task manager": "system monitor",
        "command prompt": "terminal",
        "powershell": "terminal",
        "windows terminal": "terminal",
        "control panel": "settings",
        "snipping tool": "screenshot",
    },
}

_MAC_APP_DIRS = [
    Path("/Applications"),
    Path("/Applications/Utilities"),
    Path("/System/Applications"),
    Path("/System/Applications/Utilities"),
    Path.home() / "Applications",
]

_DESKTOP_FIELD_CODE = re.compile(r"%[fFuUdDnNickvm]")


def _system() -> str:
    if os.name == "nt":
        return "windows"
    return "mac" if sys.platform == "darwin" else "linux"


def canonical_name(app_name: str) -> str:
    name = re.sub(r"\.exe$", "", str(app_name or "").strip().lower())
    name = " ".join(re.split(r"[^a-z0-9+]+", name)).strip()
    return ALIASES.get(name, ALIASES.get(name.replace(" ", ""), name))
_INDEX_MAX_AGE_S = 600
_FORCE_REBUILD_MIN_GAP_S = 30

_index: dict[str, IndexTarget] | None = None
_index_built_at = 0.0
_last_force_rebuild_at = 0.0


def _discover_start_apps() -> dict[str, IndexTarget]:
    """Discover installed Store/UWP/MSIX apps via PowerShell Get-StartApps."""
    if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    kwargs: dict = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=_START_APPS_TIMEOUT_S,
            **kwargs,
        )
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            return {}
        data = json.loads(proc.stdout)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.app_launcher:150", _nikki_exc)
        return {}
    rows = [data] if isinstance(data, dict) else (data if isinstance(data, list) else [])
    found: dict[str, IndexTarget] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("Name") or "").strip().lower()
        appid = str(row.get("AppID") or "").strip()
        if name and appid:
            found[name] = f"shell:AppsFolder\\{appid}"
    return found


def _clean_registry_exe(raw: str) -> Path | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.startswith('"') and '"' in text[1:]:
        text = text[1:text.index('"', 1)]
    elif not text.lower().endswith(".exe") and ".exe " in text.lower():
        idx = text.lower().index(".exe ")
        text = text[: idx + 4]
    expanded = os.path.expandvars(text.strip().strip('"'))
    if not expanded:
        return None
    path = Path(expanded)
    try:
        return path if path.is_file() else None
    except OSError:
        return None


def _discover_app_paths() -> dict[str, IndexTarget]:
    """Discover executables registered under HKCU/HKLM App Paths."""
    if os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    try:
        import winreg
    except ImportError:
        return {}
    found: dict[str, IndexTarget] = {}
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, _APP_PATHS_KEY) as root:
                count = winreg.QueryInfoKey(root)[0]
                for i in range(count):
                    try:
                        subname = winreg.EnumKey(root, i)
                        with winreg.OpenKey(root, subname) as sub:
                            val, _ = winreg.QueryValueEx(sub, "")
                    except OSError:
                        continue
                    exe = _clean_registry_exe(str(val or ""))
                    if exe is None:
                        continue
                    alias = subname.lower().removesuffix(".exe").strip()
                    if alias:
                        found.setdefault(alias, exe)
                    stem = exe.stem.lower().strip()
                    if stem:
                        found.setdefault(stem, exe)
        except OSError:
            continue
    return found


def _linux_app_dirs() -> list[Path]:
    """Desktop-entry folders, least important first, so a user's own entry
    replaces the system one with the same name."""
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    data_dirs = [Path(d) for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    extra = [Path("/var/lib/snapd/desktop"), Path("/var/lib/flatpak/exports/share"), data_home / "flatpak" / "exports" / "share"]
    return [d / "applications" for d in extra + list(reversed(data_dirs)) + [data_home]]


def _desktop_entry(path: Path) -> dict[str, str]:
    fields: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return fields
    in_entry = False
    for raw in lines:
        line = raw.strip()
        if line.startswith("["):
            in_entry = line == "[Desktop Entry]"
        elif in_entry and "=" in line:
            key, value = line.split("=", 1)
            fields.setdefault(key.strip(), value.strip())
    return fields


def _discover_linux_apps() -> dict[str, IndexTarget]:
    index: dict[str, IndexTarget] = {}
    for base in _linux_app_dirs():
        if not base.is_dir():
            continue
        for desktop in sorted(base.rglob("*.desktop")):
            entry = _desktop_entry(desktop)
            hidden = "true" in (entry.get("NoDisplay", "").lower(), entry.get("Hidden", "").lower())
            if entry.get("Type", "Application") != "Application" or hidden:
                continue
            for key in (desktop.stem.rsplit(".", 1)[-1], entry.get("Name", "")):
                key = key.strip().lower()
                if key:
                    index[key] = desktop
    return index


def _discover_mac_apps() -> dict[str, IndexTarget]:
    index: dict[str, IndexTarget] = {}
    for base in _MAC_APP_DIRS:
        if base.is_dir():
            for app in sorted(base.glob("*.app")):
                index[app.stem.lower()] = app
    return index


def _build_index() -> dict[str, IndexTarget]:
    system = _system()
    if system == "mac":
        return _discover_mac_apps()
    if system == "linux":
        return _discover_linux_apps()
    index: dict[str, IndexTarget] = {}
    index.update(_discover_start_apps())
    index.update(_discover_app_paths())
    for base in _START_MENU_DIRS:
        try:
            if not base.exists():
                continue
            for shortcut in base.rglob("*.url"):
                index[shortcut.stem.lower()] = shortcut
            for shortcut in base.rglob("*.lnk"):
                index[shortcut.stem.lower()] = shortcut
        except OSError:
            continue
    return index


def refresh_index() -> dict[str, IndexTarget]:
    global _index, _index_built_at, _last_force_rebuild_at
    _index = _build_index()
    now = time.monotonic()
    _index_built_at = now
    _last_force_rebuild_at = now
    return _index


def _get_index(force: bool = False) -> dict[str, IndexTarget]:
    global _index, _index_built_at
    if _index is None or force or time.monotonic() - _index_built_at > _INDEX_MAX_AGE_S:
        refresh_index()
    return _index


def _match_in(index: dict[str, IndexTarget], app_name: str) -> IndexTarget | None:
    if app_name in index:
        return index[app_name]

    matches = difflib.get_close_matches(app_name, index.keys(), n=1, cutoff=_MATCH_CUTOFF)
    if matches:
        return index[matches[0]]

    word_matches = [(name, path) for name, path in index.items() if app_name in re.split(r"[^a-z0-9]+", name)]
    if word_matches:
        return min(word_matches, key=lambda item: len(item[0]))[1]

    substring_matches = [(name, path) for name, path in index.items() if app_name in name]
    if substring_matches:
        return min(substring_matches, key=lambda item: len(item[0]))[1]

    return None


def find(app_name: str) -> IndexTarget | None:
    global _last_force_rebuild_at
    app_name = app_name.strip().lower()
    if not app_name:
        return None
    result = _match_in(_get_index(), app_name)
    if result is None:
        now = time.monotonic()
        if now - _last_force_rebuild_at >= _FORCE_REBUILD_MIN_GAP_S:
            _last_force_rebuild_at = now
            result = _match_in(_get_index(force=True), app_name)
    return result


def _system_name(app_name: str) -> str:
    name = canonical_name(app_name)
    return _OTHER_SYSTEM_NAMES.get(_system(), {}).get(name, name)


def resolve(app_name: str) -> str | None:
    name = canonical_name(app_name)
    if not name:
        return None
    if _system() == "windows" and name in SYSTEM_APPS:
        return SYSTEM_APPS[name]
    name = _system_name(app_name)
    path = find(_START_MENU_NAMES.get(name, name)) or find(app_name)
    return str(path) if path is not None else None


def _run_ok(cmd: list[str]) -> bool:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _start_detached(cmd: list[str]) -> bool:
    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError:
        return False


def _desktop_command(path: Path) -> list[str] | None:
    if shutil.which("gio"):
        return ["gio", "launch", str(path)]
    if shutil.which("gtk-launch"):
        return ["gtk-launch", path.name]
    try:
        parts = shlex.split(_desktop_entry(path).get("Exec", ""))
    except ValueError:
        return None
    return [p for p in parts if not _DESKTOP_FIELD_CODE.fullmatch(p)] or None


def open_app(app_name: str) -> bool:
    system = _system()
    target = resolve(app_name)
    if system == "mac":
        name = target or _system_name(app_name)
        return bool(name) and _run_ok(["open", "-a", name])
    if system == "linux":
        command = _desktop_command(Path(target)) if target else None
        return command is not None and _start_detached(command)
    if target is None:
        return False
    try:
        if target.startswith("shell:AppsFolder\\"):
            subprocess.Popen(["explorer.exe", target])
            return True
        os.startfile(target)
        return True
    except OSError:
        return False


_COMMON_FOLDERS = {
    "downloads": "Downloads",
    "documents": "Documents",
    "desktop": "Desktop",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
}


def open_common_folder(name: str) -> bool:
    """A small fixed set of well-known user folders (Downloads, Documents,
    Desktop, Pictures, Music, Videos) -- deliberately not a general path
    lookup, since resolving an arbitrary spoken folder name against the
    filesystem has no safe/sane way to disambiguate or bound it."""
    folder = _COMMON_FOLDERS.get(name.strip().lower())
    if folder is None:
        return False
    path = _user_folder(folder)
    if not path.exists():
        return False
    system = _system()
    if system == "windows":
        os.startfile(str(path))
        return True
    return _start_detached(["open" if system == "mac" else "xdg-open", str(path)])


_XDG_FOLDER_KEYS = {
    "Downloads": "DOWNLOAD",
    "Documents": "DOCUMENTS",
    "Desktop": "DESKTOP",
    "Pictures": "PICTURES",
    "Music": "MUSIC",
    "Videos": "VIDEOS",
}


def _user_folder(folder: str) -> Path:
    """Linux desktops can rename these folders (and translate them), which
    xdg-user-dir knows; macOS calls Videos "Movies"."""
    system = _system()
    if system == "linux" and shutil.which("xdg-user-dir"):
        try:
            out = subprocess.run(
                ["xdg-user-dir", _XDG_FOLDER_KEYS[folder]], capture_output=True, text=True, timeout=5
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            out = ""
        if out and Path(out) != Path.home():
            return Path(out)
    if system == "mac" and folder == "Videos":
        return Path.home() / "Movies"
    return Path.home() / folder
