from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_log = logging.getLogger(__name__)

HEALTHY = "healthy"
MISSING = "missing"
RESTORED = "restored"
QUARANTINED = "quarantined"
UNAVAILABLE = "unavailable"

GOOD_PREFIX = "-last-good-"
GOOD_KEEP = 2
GOOD_MAX_AGE_S = 24 * 3600


@dataclass
class Outcome:
    status: str
    detail: str = ""
    preserved: Optional[Path] = None
    restored_from: Optional[Path] = None
    sidecars: list[Path] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.status != UNAVAILABLE

    @property
    def needs_notice(self) -> bool:
        return self.status in (RESTORED, QUARANTINED, UNAVAILABLE)

    def message(self) -> str:
        if self.status == RESTORED:
            when = time.strftime("%d %b %Y %H:%M", time.localtime(self.restored_from.stat().st_mtime)) if self.restored_from and self.restored_from.exists() else "an earlier snapshot"
            return (
                "Nikki's memory database was damaged, so she restored her last good copy "
                f"from {when}. Anything saved after that may be missing. "
                f"The damaged file was kept as {self.preserved.name if self.preserved else 'a .corrupt copy'} "
                "in her data folder; nothing was deleted."
            )
        if self.status == QUARANTINED:
            return (
                "Nikki's memory database was damaged and there was no good copy to restore, "
                "so she started with a fresh one. Your old memories and reminders were not deleted: "
                f"the damaged file was kept as {self.preserved.name if self.preserved else 'a .corrupt copy'} "
                "in her data folder."
            )
        if self.status == UNAVAILABLE:
            return (
                "Nikki can't open her memory database right now "
                f"({self.detail or 'it is locked or unreadable'}). Nothing was changed. "
                "Close any other copy of Nikki or any program using the file, then start her again."
            )
        return ""


def _probe(path: Path) -> tuple[str, str]:
    conn = None
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        rows = conn.execute("PRAGMA quick_check(5)").fetchall()
    except sqlite3.OperationalError as exc:
        text = str(exc).lower()
        if "malformed" in text or "not a database" in text:
            return "corrupt", type(exc).__name__
        return "unavailable", str(exc) or type(exc).__name__
    except sqlite3.DatabaseError as exc:
        return "corrupt", str(exc) or type(exc).__name__
    finally:
        if conn is not None:
            conn.close()
    messages = [str(r[0]) for r in rows] if rows else ["empty"]
    if len(messages) == 1 and messages[0].lower() == "ok":
        return "ok", "ok"
    return "corrupt", "; ".join(messages)[:200]


def _snapshot_candidates(path: Path) -> list[Path]:
    data_dir = path.parent
    found: list[Path] = []
    db_dir = data_dir / "backups" / "db"
    if db_dir.is_dir():
        found.extend(p for p in db_dir.glob(f"{path.stem}-*{path.suffix or '.db'}") if p.is_file())
    root = data_dir / "backups"
    if root.is_dir():
        for snap in root.glob("pre-update-*"):
            candidate = snap / path.name
            if candidate.is_file():
                found.append(candidate)
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def _quarantine(path: Path) -> tuple[Path, list[Path]]:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.name}.corrupt.{stamp}")
    counter = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.corrupt.{stamp}.{counter}")
        counter += 1
    os.replace(path, dest)
    moved = []
    for suffix in ("-wal", "-shm"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists():
            target = dest.with_name(dest.name + suffix)
            try:
                os.replace(sidecar, target)
                moved.append(target)
            except OSError:
                _log.warning("Could not move %s aside", sidecar.name)
    return dest, moved


def check_and_recover(path: Optional[Path] = None) -> Outcome:
    if path is None:
        from nikki.core.db import default_path

        path = default_path()
    path = Path(path)
    if not path.exists():
        return Outcome(MISSING)
    state, detail = _probe(path)
    if state == "ok":
        return Outcome(HEALTHY)
    if state == "unavailable":
        _log.error("Database unavailable at startup (%s); left untouched", detail)
        return Outcome(UNAVAILABLE, detail)
    _log.error("Database failed its startup check (%s)", detail)
    from nikki.core.db import restore_database

    for snap in _snapshot_candidates(path):
        if _probe(snap)[0] != "ok":
            continue
        try:
            _restored, preserved = restore_database(snap, path)
        except (OSError, ValueError, sqlite3.Error) as exc:
            _log.warning("Restore from %s failed (%s)", snap.name, type(exc).__name__)
            continue
        _log.warning("Restored database from %s; damaged copy kept as %s", snap.name, preserved.name if preserved else "-")
        return Outcome(RESTORED, detail, preserved=preserved, restored_from=snap)
    try:
        preserved, sidecars = _quarantine(path)
    except OSError as exc:
        _log.error("Could not move the damaged database aside (%s)", type(exc).__name__)
        return Outcome(UNAVAILABLE, f"damaged and could not be moved aside: {type(exc).__name__}")
    _log.warning("No usable snapshot; damaged database kept as %s and a fresh one will be created", preserved.name)
    return Outcome(QUARANTINED, detail, preserved=preserved, sidecars=sidecars)


def _stamp_of(snapshot: Path, path: Path) -> float:
    stamp = snapshot.name[len(path.stem) + len(GOOD_PREFIX):].removesuffix(path.suffix or ".db")
    try:
        return time.mktime(time.strptime(stamp, "%Y%m%d-%H%M%S"))
    except ValueError:
        return snapshot.stat().st_mtime


def _good_snapshots(path: Path) -> list[Path]:
    db_dir = path.parent / "backups" / "db"
    if not db_dir.is_dir():
        return []
    return sorted(db_dir.glob(f"{path.stem}{GOOD_PREFIX}*{path.suffix or '.db'}"), key=lambda p: _stamp_of(p, path))


def replace_snapshots(db) -> int:
    path = Path(db.path)
    if str(path) == ":memory:":
        return 0
    db_dir = path.parent / "backups" / "db"
    suffix = path.suffix or ".db"
    old = _good_snapshots(path) + (list(db_dir.glob(f"{path.stem}-pre-migrate-*{suffix}")) if db_dir.is_dir() else [])
    if old:
        newest = max([time.time(), *(_stamp_of(p, path) + 1 for p in _good_snapshots(path))])
        fresh = save_last_good(db, now=newest, keep=len(old) + 1, force=True)
        if fresh is not None:
            for snapshot in old:
                try:
                    snapshot.unlink()
                except OSError:
                    _log.warning("Could not remove %s after a forget request", snapshot.name)
    return sum(p.exists() for p in old)


def older_copies(db) -> int:
    path = Path(db.path)
    if str(path) == ":memory:":
        return 0
    return len([*(path.parent / "backups").glob(f"pre-update-*/{path.name}"),
                *path.parent.glob(f"{path.name}.corrupt.*"), *path.parent.glob(f"{path.name}.pre_rollback.*")])


def save_last_good(
    db, *, now: Optional[float] = None, keep: int = GOOD_KEEP, force: bool = False
) -> Optional[Path]:
    path = Path(db.path)
    if str(path) == ":memory:":
        return None
    now = time.time() if now is None else now
    existing = _good_snapshots(path)
    if not force and existing and now - _stamp_of(existing[-1], path) < GOOD_MAX_AGE_S:
        return None
    ok, detail = db.integrity_check()
    if not ok:
        _log.warning("Skipped last-good snapshot: integrity check failed (%s)", detail[:120])
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    dest = path.parent / "backups" / "db" / f"{path.stem}{GOOD_PREFIX}{stamp}{path.suffix or '.db'}"
    try:
        db.backup_to(dest)
    except (OSError, sqlite3.Error) as exc:
        _log.warning("Last-good snapshot failed (%s)", type(exc).__name__)
        return None
    for old in _good_snapshots(path)[:-max(1, keep)]:
        try:
            old.unlink()
        except OSError:
            pass
    return dest


def save_last_good_in_background(delay_s: float = 60.0) -> threading.Thread:
    def _run() -> None:
        time.sleep(max(0.0, delay_s))
        try:
            from nikki.core import db as db_mod

            if not db_mod.sqlite_memory_enabled():
                return
            save_last_good(db_mod.shared())
        except Exception as exc:
            _log.warning("Last-good snapshot skipped (%s)", type(exc).__name__)

    thread = threading.Thread(target=_run, name="db-last-good", daemon=True)
    thread.start()
    return thread
