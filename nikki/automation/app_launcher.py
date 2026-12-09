"""Open any installed app by spoken name.

Indexes the same Start Menu shortcut folders the Windows key search does
(all-users + current-user Programs folders), fuzzy-matches the spoken name
against shortcut names, and launches the .lnk directly via os.startfile --
Windows resolves the shortcut, so there's no need for pywin32 to read .lnk
targets or a slower whole-filesystem .exe crawl.

Built-in Windows apps (Notepad, Calculator, Paint, ...) are mostly Store
apps with no shortcut there, so they launch by their own program name
instead; fuzzy matching used to turn "notepad" into OneNote.
"""
from __future__ import annotations

import difflib
import os
import re
import time
from pathlib import Path

_START_MENU_DIRS = [
    Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
]

_MATCH_CUTOFF = 0.75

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


def canonical_name(app_name: str) -> str:
    name = re.sub(r"\.exe$", "", str(app_name or "").strip().lower())
    name = " ".join(re.split(r"[^a-z0-9+]+", name)).strip()
    return ALIASES.get(name, ALIASES.get(name.replace(" ", ""), name))
_INDEX_MAX_AGE_S = 600
_FORCE_REBUILD_MIN_GAP_S = 30

_index: dict[str, Path] | None = None
_index_built_at = 0.0
_last_force_rebuild_at = 0.0


def _build_index() -> dict[str, Path]:
    index: dict[str, Path] = {}
    for base in _START_MENU_DIRS:
        if not base.exists():
            continue
        for shortcut in base.rglob("*.lnk"):
            index[shortcut.stem.lower()] = shortcut
    return index


def refresh_index() -> dict[str, Path]:
    global _index, _index_built_at, _last_force_rebuild_at
    _index = _build_index()
    now = time.monotonic()
    _index_built_at = now
    _last_force_rebuild_at = now
    return _index


def _get_index(force: bool = False) -> dict[str, Path]:
    global _index, _index_built_at
    if _index is None or force or time.monotonic() - _index_built_at > _INDEX_MAX_AGE_S:
        refresh_index()
    return _index


def _match_in(index: dict[str, Path], app_name: str) -> Path | None:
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


def find(app_name: str) -> Path | None:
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


def resolve(app_name: str) -> str | None:
    name = canonical_name(app_name)
    if not name:
        return None
    if name in SYSTEM_APPS:
        return SYSTEM_APPS[name]
    path = find(_START_MENU_NAMES.get(name, name)) or find(app_name)
    return str(path) if path is not None else None


def open_app(app_name: str) -> bool:
    if os.name != "nt":
        return False
    target = resolve(app_name)
    if target is None:
        return False
    os.startfile(target)
    return True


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
    if os.name != "nt":
        return False
    folder = _COMMON_FOLDERS.get(name.strip().lower())
    if folder is None:
        return False
    path = Path.home() / folder
    if not path.exists():
        return False
    os.startfile(str(path))
    return True
