"""The agent's one file action: move a file it downloaded out of
NikkiDownloads into one of the user's ordinary folders. Nothing is ever
overwritten, and nothing outside those folders is touched."""
from __future__ import annotations

import shutil
from pathlib import Path

from nikki.agent.browser_session import EXECUTABLE_EXTS, AgentError, downloads_dir, safe_filename, unique_path

MOVE_FOLDERS = ("Documents", "Desktop", "Pictures", "Music", "Videos", "Downloads")


def home() -> Path:
    return Path.home()


def move_roots() -> list[Path]:
    return [home() / name for name in MOVE_FOLDERS]


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def resolve_move(source: str, destination: str) -> tuple[Path, Path]:
    downloads = downloads_dir().expanduser().resolve()
    raw_src = str(source or "").strip()
    if not raw_src:
        raise AgentError("no_file", "Which downloaded file should I move?")
    src = Path(raw_src).expanduser()
    if not src.is_absolute():
        src = downloads / Path(raw_src).name
    try:
        src = src.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise AgentError("no_file", f"I can't find '{Path(raw_src).name}' in NikkiDownloads.") from exc
    if not src.is_file() or src.parent != downloads:
        raise AgentError("outside_downloads", "I only move files I downloaded into NikkiDownloads.")
    if src.suffix.lower() in EXECUTABLE_EXTS:
        raise AgentError("blocked_file_type", f"'{src.name}' is a program or script, so I won't move it.")

    raw_dest = str(destination or "").strip().replace("\\", "/")
    if not raw_dest:
        raise AgentError("no_destination", "Where should I put it?")
    dest = Path(raw_dest).expanduser()
    if not dest.is_absolute():
        dest = home() / raw_dest.strip("/")
    dest = dest.resolve(strict=False)
    roots = [r.resolve(strict=False) for r in move_roots()]
    if not any(_inside(dest, root) for root in roots):
        raise AgentError("destination_not_allowed", "I can only put files in Documents, Desktop, Pictures, Music, Videos or Downloads.")
    if _inside(dest, downloads):
        raise AgentError("destination_not_allowed", "It's already in NikkiDownloads; pick another folder.")

    if dest.suffix and dest.suffix.lower() == src.suffix.lower() and not dest.is_dir():
        folder, name = dest.parent, safe_filename(dest.name)
    else:
        folder, name = dest, src.name
    if folder.exists() and not folder.is_dir():
        raise AgentError("destination_not_folder", f"'{folder.name}' is a file, not a folder.")
    target = unique_path(folder, name) if (folder / name).exists() else folder / name
    return src, target


def move_file(source: str, destination: str) -> dict:
    src, target = resolve_move(source, destination)
    size = src.stat().st_size
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(src), str(target))
    except OSError as exc:
        raise AgentError("move_failed", f"Couldn't move '{src.name}' ({type(exc).__name__}).") from exc
    try:
        shown = str(target.parent.relative_to(home()))
    except ValueError:
        shown = str(target.parent)
    return {"source": str(src), "destination": str(target), "file": target.name, "size": size, "folder": shown}
