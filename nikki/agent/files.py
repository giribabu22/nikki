"""Safe file operations for Nikki's agent: moving downloads, managing files
inside allowed folders, and scoped write/edit operations inside allowed
folders and configured project roots with undo support."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, Optional

from nikki.agent.agent_common import EXECUTABLE_EXTS, AgentError, downloads_dir, safe_filename, unique_path

MOVE_FOLDERS = ("Documents", "Desktop", "Pictures", "Music", "Videos", "Downloads")
DEFAULT_ALLOWED_FOLDERS = ("Downloads", "Documents", "Desktop")
_NEVER_FOLDERS = frozenset({"windows", "program files", "program files (x86)", "programdata", "appdata", ".ssh", ".gnupg"})
_UNDO_LOCK = threading.Lock()
_MAX_UNDO = 100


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
    _record_undo("move", source=str(src), destination=str(target))
    return {"source": str(src), "destination": str(target), "file": target.name, "size": size, "folder": shown}


def _undo_log_path() -> Path:
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "file_undo.json"


def _load_undo() -> list[dict]:
    path = _undo_log_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.files:108", _nikki_exc)
    return []


def _save_undo(entries: list[dict]) -> None:
    from nikki.core.save import save_json_atomic

    path = _undo_log_path()
    try:
        save_json_atomic(path, entries[-_MAX_UNDO:])
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.files:119", _nikki_exc)


def _record_undo(kind: str, **fields: Any) -> str:
    undo_id = uuid.uuid4().hex[:12]
    entry = {"id": undo_id, "ts": time.time(), "kind": kind, **fields}
    with _UNDO_LOCK:
        entries = _load_undo()
        entries.append(entry)
        _save_undo(entries)
    return undo_id


def undo_history() -> list[dict]:
    with _UNDO_LOCK:
        return list(_load_undo())


def _undo_text(entry: dict) -> str:
    words = [str(v) for k, v in entry.items() if k != "prior_b64"]
    if entry.get("prior_b64"):
        words.append(base64.b64decode(str(entry["prior_b64"])).decode("utf-8", "ignore"))
    return " ".join(words).lower()


def forget_undo(term: Optional[str] = None, since: Optional[float] = None) -> int:
    from nikki.core.save import save_json_atomic

    needle = None if term is None else term.strip().lower()
    if needle == "":
        return 0
    path = _undo_log_path()
    with _UNDO_LOCK:
        entries = _load_undo()
        kept = [e for e in entries if (since is not None and float(e.get("ts") or 0.0) < since)
                or (needle is not None and needle not in _undo_text(e))]
        if kept:
            if len(kept) != len(entries):
                save_json_atomic(path, kept, strict=True)
        else:
            path.unlink(missing_ok=True)
    return len(entries) - len(kept)


_HARD_NEVER_FOLDERS = frozenset({"windows", "program files", "program files (x86)", "programdata", ".ssh", ".gnupg"})


def _is_unsafe_root(path: Path, *, allow_temp_appdata: bool = False) -> bool:
    if path == path.parent:
        return True
    if allow_temp_appdata:
        parts = {p.lower() for p in path.parts}
        if parts & _HARD_NEVER_FOLDERS:
            return True
        # Still block AppData except Temp (pytest tmp_path on Windows lives under AppData/Local/Temp).
        lowered = [p.lower() for p in path.parts]
        if "appdata" in lowered:
            idx = lowered.index("appdata")
            tail = lowered[idx + 1 : idx + 3]
            if tail != ["local", "temp"]:
                return True
        return False
    try:
        rel_parts = {p.lower() for p in path.relative_to(home()).parts}
        return bool(rel_parts & _NEVER_FOLDERS)
    except ValueError:
        parts = {p.lower() for p in path.parts}
        return bool(parts & _NEVER_FOLDERS)


def allowed_roots(folders: Optional[Iterable[str]] = None) -> list[Path]:
    if folders is None:
        try:
            from nikki.agent import policy_file

            folders = policy_file.load().allowed_folders
        except Exception:
            folders = DEFAULT_ALLOWED_FOLDERS
    roots: list[Path] = []
    for raw in folders or DEFAULT_ALLOWED_FOLDERS:
        name = str(raw or "").strip()
        if not name:
            continue
        p = Path(name).expanduser()
        if not p.is_absolute():
            p = home() / name
        resolved = p.resolve(strict=False)
        if not _is_unsafe_root(resolved):
            roots.append(resolved)
    return roots


def project_roots() -> list[Path]:
    """Configured project roots (NIKKI_PROJECTS_DIR / ~/Projects and workspace root)."""
    candidates: list[tuple[Path, bool]] = []
    env_projects = os.getenv("NIKKI_PROJECTS_DIR", "").strip()
    if env_projects:
        for chunk in env_projects.split(os.pathsep):
            raw = chunk.strip()
            if raw:
                candidates.append((Path(raw).expanduser(), True))
    else:
        candidates.append((home() / "Projects", False))

    env_workspace = os.getenv("NIKKI_WORKSPACE_ROOT", "").strip()
    if env_workspace:
        candidates.append((Path(env_workspace).expanduser(), True))
    else:
        try:
            from nikki.core import config

            if getattr(config, "PROJECT_ROOT", None):
                candidates.append((Path(config.PROJECT_ROOT), True))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.files:233", _nikki_exc)

    roots: list[Path] = []
    seen: set[Path] = set()
    for candidate, explicit in candidates:
        resolved = candidate.resolve(strict=False)
        if resolved in seen:
            continue
        if _is_unsafe_root(resolved, allow_temp_appdata=explicit):
            continue
        seen.add(resolved)
        roots.append(resolved)
    return roots


def editable_roots(folders: Optional[Iterable[str]] = None) -> list[Path]:
    """Combined allowed folders and configured project roots for write/edit/shell."""
    combined: list[Path] = []
    seen: set[Path] = set()
    for root in [*allowed_roots(folders), *project_roots()]:
        if root not in seen:
            seen.add(root)
            combined.append(root)
    return combined


def _check_blocked_path(raw_path: Path, resolved: Path, matched_root: Path) -> None:
    if any(part.lower() == ".git" for part in (*raw_path.parts, *resolved.parts)):
        raise AgentError("protected_path", "I never modify files inside .git.")
    try:
        rel_parts = resolved.relative_to(matched_root).parts
    except ValueError:
        rel_parts = (resolved.name,)
    if raw_path.name.lower().startswith(".env") or any(part.lower().startswith(".env") for part in rel_parts):
        raise AgentError("secret_file", f"'{resolved.name}' looks like an environment or secrets file, so I won't modify it.")
    if raw_path.suffix.lower() in EXECUTABLE_EXTS or resolved.suffix.lower() in EXECUTABLE_EXTS:
        raise AgentError("blocked_file_type", f"'{resolved.name}' is a program or script, so I won't touch it.")


def _resolve_editable(
    raw_path: str,
    *,
    must_exist: bool,
    folders: Optional[Iterable[str]] = None,
) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise AgentError("no_file", "Which file should I use?")
    p = Path(text).expanduser()
    if not p.is_absolute():
        p = home() / text.replace("\\", "/").strip("/")
    roots = editable_roots(folders)

    if p.is_symlink():
        try:
            link_target = p.readlink()
            target_path = link_target if link_target.is_absolute() else (p.parent / link_target)
            target_resolved = target_path.resolve(strict=False)
        except OSError as exc:
            raise AgentError("outside_allowed_folders", f"Symlink '{p.name}' cannot be resolved safely.") from exc
        if not any(_inside(target_resolved, r) for r in roots):
            raise AgentError("outside_allowed_folders", f"Symlink '{p.name}' escapes allowed folders or project roots.")

    try:
        resolved = p.resolve(strict=must_exist)
    except (OSError, RuntimeError) as exc:
        raise AgentError("no_file", f"I can't find '{text}'.") from exc

    matched_root = next((r for r in roots if _inside(resolved, r)), None)
    if matched_root is None:
        names = ", ".join(r.name for r in roots) or "allowed folders"
        raise AgentError("outside_allowed_folders", f"I can only touch files inside {names}.")

    _check_blocked_path(p, resolved, matched_root)

    if must_exist and not resolved.is_file():
        raise AgentError("not_a_file", f"'{resolved.name}' isn't a file.")
    if not must_exist and resolved.exists() and resolved.is_dir():
        raise AgentError("not_a_file", f"'{resolved.name}' is a folder, not a file.")
    return resolved


def _read_text_exact(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def _write_text_exact(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(content)


def _resolve_in_allowed(
    raw_path: str,
    *,
    must_exist: bool = True,
    allow_dir: bool = False,
    folders: Optional[Iterable[str]] = None,
) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise AgentError("no_file", "Which file or folder should I use?")
    p = Path(text).expanduser()
    if not p.is_absolute():
        p = home() / text.replace("\\", "/").strip("/")
    try:
        resolved = p.resolve(strict=must_exist)
    except (OSError, RuntimeError) as exc:
        raise AgentError("no_file", f"I can't find '{text}'.") from exc
    roots = allowed_roots(folders)
    if not any(_inside(resolved, r) for r in roots):
        names = ", ".join(r.name for r in roots) or "allowed folders"
        raise AgentError("outside_allowed_folders", f"I can only touch files inside {names}.")
    if must_exist and not allow_dir and not resolved.is_file():
        raise AgentError("not_a_file", f"'{resolved.name}' isn't a file.")
    if resolved.suffix.lower() in EXECUTABLE_EXTS:
        raise AgentError("blocked_file_type", f"'{resolved.name}' is a program or script, so I won't touch it.")
    return resolved


def find_files(
    folder: str = "Downloads",
    pattern: str = "*",
    *,
    recursive: bool = False,
    limit: int = 50,
    folders: Optional[Iterable[str]] = None,
) -> dict:
    root = _resolve_in_allowed(folder or "Downloads", must_exist=True, allow_dir=True, folders=folders)
    if not root.is_dir():
        raise AgentError("destination_not_folder", f"'{root.name}' isn't a folder.")
    glob_pat = pattern.strip() or "*"
    it = root.rglob(glob_pat) if recursive else root.glob(glob_pat)
    items: list[dict] = []
    for p in it:
        if p.is_file():
            try:
                st = p.stat()
                items.append({"name": p.name, "path": str(p), "size": st.st_size, "mtime": st.st_mtime})
            except OSError:
                continue
        if len(items) >= int(limit):
            break
    return {"folder": str(root), "pattern": glob_pat, "items": items, "count": len(items), "verified": True}


def copy_file(source: str, destination: str, *, folders: Optional[Iterable[str]] = None) -> dict:
    src = _resolve_in_allowed(source, must_exist=True, allow_dir=False, folders=folders)
    dest = _resolve_in_allowed(destination, must_exist=False, allow_dir=True, folders=folders)
    if dest.suffix and dest.suffix.lower() == src.suffix.lower() and not dest.is_dir():
        folder, name = dest.parent, safe_filename(dest.name)
    else:
        folder, name = dest, src.name
    folder.mkdir(parents=True, exist_ok=True)
    target = unique_path(folder, name) if (folder / name).exists() else folder / name
    shutil.copy2(str(src), str(target))
    undo_id = _record_undo("copy", source=str(src), destination=str(target))
    return {"source": str(src), "destination": str(target), "file": target.name, "undo_id": undo_id, "verified": target.exists()}


def move_any(source: str, destination: str, *, folders: Optional[Iterable[str]] = None) -> dict:
    src = _resolve_in_allowed(source, must_exist=True, allow_dir=False, folders=folders)
    dest = _resolve_in_allowed(destination, must_exist=False, allow_dir=True, folders=folders)
    if dest.suffix and dest.suffix.lower() == src.suffix.lower() and not dest.is_dir():
        folder, name = dest.parent, safe_filename(dest.name)
    else:
        folder, name = dest, src.name
    folder.mkdir(parents=True, exist_ok=True)
    target = unique_path(folder, name) if (folder / name).exists() else folder / name
    shutil.move(str(src), str(target))
    undo_id = _record_undo("move", source=str(src), destination=str(target))
    return {"source": str(src), "destination": str(target), "file": target.name, "undo_id": undo_id, "verified": target.exists() and not src.exists()}


def rename_file(source: str, new_name: str, *, folders: Optional[Iterable[str]] = None) -> dict:
    src = _resolve_in_allowed(source, must_exist=True, allow_dir=False, folders=folders)
    cleaned = safe_filename(str(new_name or "").strip())
    if not cleaned:
        raise AgentError("no_name", "What should I rename it to?")
    if Path(cleaned).suffix.lower() in EXECUTABLE_EXTS:
        raise AgentError("blocked_file_type", "I won't rename a file to an executable type.")
    target = unique_path(src.parent, cleaned) if (src.parent / cleaned).exists() and (src.parent / cleaned) != src else src.parent / cleaned
    src.rename(target)
    undo_id = _record_undo("rename", source=str(src), destination=str(target))
    return {"source": str(src), "destination": str(target), "file": target.name, "undo_id": undo_id, "verified": target.exists() and not src.exists()}


def _send_to_recycle_bin(path: Path) -> None:
    if sys.platform != "win32":
        raise AgentError("recycle_failed", "Moving files to Recycle Bin is only supported on Windows.")
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", wintypes.LPVOID),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400
    op = SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = str(path) + "\0\0"
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise AgentError("recycle_failed", f"Couldn't move '{path.name}' to the Recycle Bin (code {rc}).")


def recycle_file(path: str, *, folders: Optional[Iterable[str]] = None) -> dict:
    src = _resolve_in_allowed(path, must_exist=True, allow_dir=False, folders=folders)
    _send_to_recycle_bin(src)
    undo_id = _record_undo("recycle", source=str(src))
    return {"source": str(src), "file": src.name, "recycled": True, "undo_id": undo_id, "verified": not src.exists()}


def write_file(
    path: str,
    content: str,
    *,
    overwrite: bool = False,
    folders: Optional[Iterable[str]] = None,
) -> dict:
    target = _resolve_editable(path, must_exist=False, folders=folders)
    text_content = "" if content is None else str(content)
    existed = target.exists()
    undo_fields: dict[str, Any] = {"path": str(target), "existed": existed}
    if existed:
        if not overwrite:
            raise AgentError("file_exists", f"'{target.name}' already exists; pass overwrite=True to replace it.")
        prior_bytes = target.read_bytes()
        try:
            undo_fields["prior_content"] = prior_bytes.decode("utf-8")
        except UnicodeDecodeError:
            undo_fields["prior_b64"] = base64.b64encode(prior_bytes).decode("ascii")

    target.parent.mkdir(parents=True, exist_ok=True)
    _write_text_exact(target, text_content)
    undo_id = _record_undo("write", **undo_fields)
    verified = target.is_file() and _read_text_exact(target) == text_content
    return {
        "path": str(target),
        "file": target.name,
        "created": not existed,
        "overwritten": existed,
        "bytes": len(text_content.encode("utf-8")),
        "undo_id": undo_id,
        "verified": verified,
    }


def write_bytes_with_undo(
    path: str,
    data: bytes,
    *,
    overwrite: bool = False,
    folders: Optional[Iterable[str]] = None,
) -> dict:
    """Write binary bytes atomically inside allowed folders and record an undo entry."""
    import os
    import tempfile

    target = _resolve_editable(path, must_exist=False, folders=folders)
    blob = bytes(data)
    existed = target.exists()
    undo_fields: dict[str, Any] = {"path": str(target), "existed": existed}
    if existed:
        if not overwrite:
            raise AgentError("exists", f"File already exists: {target.name}. Pass overwrite=True to replace.")
        prior_bytes = target.read_bytes()
        undo_fields["prior_b64"] = base64.b64encode(prior_bytes).decode("ascii")

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".nikki_bin_", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(blob)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    undo_id = _record_undo("write", **undo_fields)
    verified = target.is_file() and target.stat().st_size == len(blob)
    return {
        "path": str(target),
        "file": target.name,
        "created": not existed,
        "overwritten": existed,
        "bytes": len(blob),
        "undo_id": undo_id,
        "verified": verified,
    }


def edit_file(
    path: str,
    old_text: str,
    new_text: str,
    *,
    folders: Optional[Iterable[str]] = None,
) -> dict:
    target = _resolve_editable(path, must_exist=True, folders=folders)
    if not old_text:
        raise AgentError("invalid_edit", "old_text must not be empty.")
    try:
        current = _read_text_exact(target)
    except UnicodeDecodeError as exc:
        raise AgentError("not_text_file", f"'{target.name}' isn't a UTF-8 text file.") from exc

    occurrences = current.count(old_text)
    if occurrences == 0:
        raise AgentError("text_not_found", f"Could not find old_text in '{target.name}'.")
    if occurrences > 1:
        raise AgentError(
            "ambiguous_edit",
            f"Found {occurrences} matches for old_text in '{target.name}'; provide more context.",
        )

    updated = current.replace(old_text, new_text, 1)
    _write_text_exact(target, updated)
    undo_id = _record_undo("edit", path=str(target), existed=True, prior_content=current)
    verified = target.is_file() and _read_text_exact(target) == updated
    return {
        "path": str(target),
        "file": target.name,
        "replacements": 1,
        "bytes": len(updated.encode("utf-8")),
        "undo_id": undo_id,
        "verified": verified,
    }


def undo_last() -> tuple[bool, str]:
    with _UNDO_LOCK:
        entries = _load_undo()
        if not entries:
            return False, "There is no file change to undo."
        entry = entries.pop()
        _save_undo(entries)

    kind = entry.get("kind")
    if kind in ("move", "rename"):
        src = Path(str(entry.get("source") or ""))
        dst = Path(str(entry.get("destination") or ""))
        if not dst.exists():
            return False, f"Couldn't undo: '{dst.name}' is no longer at {dst.parent.name}."
        if src.exists():
            return False, f"Couldn't undo: '{src.name}' already exists at the original location."
        src.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(src))
        return True, f"Moved '{dst.name}' back to '{src.name}'."
    if kind == "copy":
        dst = Path(str(entry.get("destination") or ""))
        if not dst.exists():
            return False, f"Couldn't undo: '{dst.name}' is already gone."
        _send_to_recycle_bin(dst)
        return True, f"Moved the copy '{dst.name}' to the Recycle Bin."
    if kind == "recycle":
        src = Path(str(entry.get("source") or ""))
        return True, f"'{src.name}' was sent to the Recycle Bin — restore it from the Recycle Bin."
    if kind in ("write", "edit"):
        target = Path(str(entry.get("path") or ""))
        if not str(entry.get("path") or "").strip():
            return False, "Couldn't undo: missing file path."
        if entry.get("existed"):
            target.parent.mkdir(parents=True, exist_ok=True)
            if "prior_b64" in entry:
                target.write_bytes(base64.b64decode(str(entry["prior_b64"])))
            else:
                _write_text_exact(target, str(entry.get("prior_content") or ""))
            return True, f"Restored '{target.name}' to its previous contents."
        if not target.exists():
            return False, f"Couldn't undo: '{target.name}' is already gone."
        if target.is_dir():
            return False, f"Couldn't undo: '{target.name}' is a folder."
        target.unlink()
        return True, f"Removed created file '{target.name}'."
    return False, "I don't know how to undo that change."
