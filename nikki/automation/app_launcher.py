"""Open any installed app by spoken name.

Indexes the same Start Menu shortcut folders the Windows key search does
(all-users + current-user Programs folders), fuzzy-matches the spoken name
against shortcut names, and launches the .lnk directly via os.startfile --
Windows resolves the shortcut, so there's no need for pywin32 to read .lnk
targets or a slower whole-filesystem .exe crawl.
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

_MATCH_CUTOFF = 0.55
_INDEX_MAX_AGE_S = 600  # re-scan the Start Menu if the index is this old
# A lookup miss force-rebuilds the index so a freshly-installed app is found
# immediately -- but not more than once per this many seconds, or a string of
# misses ("open xyz" when nothing matches) would each pay for a full .lnk walk.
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
    # Refresh if we've never built it, it's stale, or a lookup just missed
    # (so a freshly-installed app is found without waiting for the age out).
    if _index is None or force or time.monotonic() - _index_built_at > _INDEX_MAX_AGE_S:
        refresh_index()
    return _index


def _match_in(index: dict[str, Path], app_name: str) -> Path | None:
    if app_name in index:
        return index[app_name]

    matches = difflib.get_close_matches(app_name, index.keys(), n=1, cutoff=_MATCH_CUTOFF)
    if matches:
        return index[matches[0]]

    # Prefer a name where the query is a whole word (e.g. "code" matching
    # "visual studio code") over an arbitrary substring hit -- a plain
    # substring search alone can match "code" against some unrelated
    # project's shortcut like "mastercode-feature-login-logout.lnk" before
    # it ever reaches "Visual Studio Code". Among whole-word matches, the
    # shortest name wins, since that's most likely the actual app rather
    # than something with extra decoration in its name.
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
    # First pass against the (possibly stale) index; if it misses, force a
    # rebuild once and retry, so a brand-new install is found immediately --
    # but rate-limit the force rebuild so a miss streak doesn't re-walk the
    # Start Menu every time.
    result = _match_in(_get_index(), app_name)
    if result is None:
        now = time.monotonic()
        if now - _last_force_rebuild_at >= _FORCE_REBUILD_MIN_GAP_S:
            _last_force_rebuild_at = now
            result = _match_in(_get_index(force=True), app_name)
    return result


def open_app(app_name: str) -> bool:
    if os.name != "nt":
        return False  # os.startfile / Start Menu paths are Windows-only
    path = find(app_name)
    if path is None:
        return False
    os.startfile(str(path))  # noqa: S606 -- launching a resolved Start Menu shortcut, not arbitrary input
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
        return False  # os.startfile is Windows-only
    folder = _COMMON_FOLDERS.get(name.strip().lower())
    if folder is None:
        return False
    path = Path.home() / folder
    if not path.exists():
        return False
    os.startfile(str(path))  # noqa: S606 -- fixed known-folder allowlist above, not arbitrary input
    return True
