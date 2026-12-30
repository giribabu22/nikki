"""Auto-update checker, verified installer downloader, and update safety net.

Checks an optional update feed (`NIKKI_UPDATE_URL`) returning JSON:
  {"version": "0.4.0", "url": "https://.../NikkiSetup.exe", "sha256": "...", "notes": "..."}

Never executes or accepts an unverified binary: `download_update()` requires
an `https://` URL and a valid 64-character SHA-256 checksum by default (failing
cleanly and removing partial downloads on mismatch or interruption). Offline or
unconfigured feeds fail silently to None.

Before an installer runs, `start_update()` re-verifies it, snapshots the user's
data, and leaves an `update_pending.json` marker. The next start calls
`reconcile_pending_update()`, which tells an applied update from one that was
cancelled, failed or interrupted, and records what a rollback needs.
`rollback_update()` reinstalls the previous verified installer and, only when
asked, restores the pre-update data snapshot.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

import requests

from nikki.core import config, version
from nikki.core.db import Database, readonly_uri, restore_database
from nikki.core.save import load_json, save_json_atomic

UPDATE_URL = os.getenv("NIKKI_UPDATE_URL", "").strip()
_log = logging.getLogger(__name__)

UPDATER_STATE_FILE = config.DATA_DIR / "updater.json"
UPDATES_DIR = config.DATA_DIR / "updates"
BACKUPS_DIR = config.DATA_DIR / "backups"
PENDING_UPDATE_NAME = "update_pending.json"
BACKUP_PREFIX = "pre-update-"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ROTATED_LOG_RE = re.compile(r"\.log\.\d+$")
_BACKUP_SKIP_DIRS = frozenset({
    "models", "backups", "updates", "crashes", "benchmarks", "face_auth", "packages", "cache", "__pycache__",
})
_BACKUP_SKIP_FILES = frozenset({
    "secrets.json", "nikki.lock", "updater.json", PENDING_UPDATE_NAME, "debug.log",
})
_BACKUP_SKIP_SUFFIXES = (".log", ".tmp", ".part", ".lock", "-wal", "-shm", "-journal", ".pyc")
_BACKUP_MAX_FILE_BYTES = 256 * 1024 * 1024
_DISK_HEADROOM_BYTES = 64 * 1024 * 1024
MAX_INSTALLER_BYTES = 1024 * 1024 * 1024


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    url: str
    sha256: str = ""
    notes: str = ""
    signature: str = ""


def verify_signature(ver: str, sha256: str, signature_b64: str, public_key_b64: str) -> bool:
    """Verify a base64-encoded Ed25519 signature over '<version>:<sha256>'."""
    import base64

    if not ver or not _SHA256_RE.match(sha256.strip().lower()) or not signature_b64 or not public_key_b64:
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        pub_bytes = base64.b64decode(public_key_b64.strip())
        sig_bytes = base64.b64decode(signature_b64.strip())
        pub = Ed25519PublicKey.from_public_bytes(pub_bytes)
        payload = f"{ver.strip()}:{sha256.strip().lower()}".encode("ascii")
        pub.verify(sig_bytes, payload)
        return True
    except (InvalidSignature, ValueError, TypeError, ImportError):
        return False


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _same_version(a: str, b: str) -> bool:
    return not version.is_newer(a, b) and not version.is_newer(b, a)


def _keep_count() -> int:
    try:
        return max(1, int(os.getenv("NIKKI_UPDATE_BACKUPS_KEEP", "3")))
    except ValueError:
        return 3


def _state_path(data_dir: Path | None) -> Path:
    return Path(data_dir) / "updater.json" if data_dir is not None else UPDATER_STATE_FILE


def _pending_path(data_dir: Path | None) -> Path:
    return (Path(data_dir) if data_dir is not None else config.DATA_DIR) / PENDING_UPDATE_NAME


def load_state(data_dir: Path | None = None) -> dict:
    data = load_json(_state_path(data_dir), {})
    return data if isinstance(data, dict) else {}


def _update_state(fields: dict, data_dir: Path | None = None) -> dict:
    state = load_state(data_dir)
    state.update(fields)
    save_json_atomic(_state_path(data_dir), state, strict=True)
    return state


def _safe_installer_name(url: str, ver: str) -> str:
    path_part = unquote(url.split("?", 1)[0].split("#", 1)[0]).replace("\\", "/")
    raw = Path(path_part).name
    cleaned = _SAFE_FILENAME_RE.sub("_", raw).strip("._")
    while ".." in cleaned:
        cleaned = cleaned.replace("..", "_")
    if not cleaned or cleaned in (".", ".."):
        safe_ver = _SAFE_FILENAME_RE.sub("_", str(ver or "update")).strip("._") or "update"
        return f"nikki-{safe_ver}-update.bin"
    return cleaned


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def check_for_update(
    feed_url: str | None = None,
    current_version: str = version.APP_VERSION,
    timeout: float = 5.0,
    *,
    allow_http: bool = False,
) -> UpdateInfo | None:
    """Return UpdateInfo if `feed_url` advertises a newer version, else None."""
    url = (UPDATE_URL if feed_url is None else feed_url).strip()
    lower = url.lower()
    if not url or not (lower.startswith("https://") or (allow_http and lower.startswith("http://"))):
        return None
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.updater:163", _nikki_exc)
        return None
    if not isinstance(data, dict):
        return None
    candidate = str(data.get("version") or "").strip()
    dl_url = str(data.get("url") or "").strip()
    if not candidate or not dl_url:
        return None
    if not version.is_newer(candidate, current_version):
        _update_state({"last_checked": _now(), "latest": candidate})
        return None
    info = UpdateInfo(
        version=candidate,
        url=dl_url,
        sha256=str(data.get("sha256") or "").strip().lower(),
        notes=str(data.get("notes") or "").strip(),
        signature=str(data.get("signature") or "").strip(),
    )
    _update_state({"last_checked": _now(), "available": candidate})
    return info


def download_update(
    info: UpdateInfo,
    dest_dir: Path | None = None,
    *,
    allow_http: bool = False,
    require_sha256: bool = True,
    public_key_b64: str | None = None,
    timeout: float = 30.0,
) -> Path:
    """Download `info.url` to `dest_dir` and verify SHA-256 (and Ed25519 signature when configured)."""
    url = info.url.strip()
    if not (url.lower().startswith("https://") or (allow_http and url.lower().startswith("http://"))):
        raise ValueError("Update download URL must use https://")

    expected_sha = str(info.sha256 or "").strip().lower()
    if require_sha256 and not _SHA256_RE.match(expected_sha):
        raise ValueError("Update download requires a valid 64-character SHA-256 checksum")
    if expected_sha and not _SHA256_RE.match(expected_sha):
        raise ValueError("Update SHA-256 checksum format is invalid")

    pub_key = (os.getenv("NIKKI_UPDATE_PUBLIC_KEY", "") if public_key_b64 is None else public_key_b64).strip()
    if pub_key and not info.signature:
        raise ValueError("Update download requires a valid Ed25519 signature when NIKKI_UPDATE_PUBLIC_KEY is set")

    target_dir = Path(dest_dir) if dest_dir is not None else UPDATES_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = _safe_installer_name(url, info.version)
    dest = target_dir / filename
    tmp = dest.with_suffix(dest.suffix + ".part")

    digest = hashlib.sha256()
    downloaded = 0
    try:
        with requests.get(url, stream=True, timeout=timeout) as resp:
            resp.raise_for_status()
            content_length = (getattr(resp, "headers", None) or {}).get("Content-Length")
            if content_length:
                try:
                    if int(content_length) > MAX_INSTALLER_BYTES:
                        raise ValueError(f"Update download exceeds maximum allowed size ({MAX_INSTALLER_BYTES} bytes)")
                except (TypeError, ValueError) as exc:
                    if "maximum allowed size" in str(exc):
                        raise
            with tmp.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        downloaded += len(chunk)
                        if downloaded > MAX_INSTALLER_BYTES:
                            raise ValueError(f"Update download exceeds maximum allowed size ({MAX_INSTALLER_BYTES} bytes)")
                        fh.write(chunk)
                        digest.update(chunk)
        actual = digest.hexdigest().lower()
        if expected_sha and actual != expected_sha:
            raise ValueError(f"Checksum mismatch for {filename}: expected {expected_sha}, got {actual}")
        if pub_key and not verify_signature(info.version, actual, info.signature, pub_key):
            raise ValueError(f"Signature verification failed for {filename}")
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    installers = dict(load_state().get("installers") or {})
    installers[info.version] = {"path": str(dest), "sha256": actual}
    _update_state(
        {
            "last_checked": _now(),
            "downloaded_version": info.version,
            "installer_path": str(dest),
            "sha256": actual,
            "installers": installers,
        }
    )
    return dest


def _skip_backup(rel: Path, size: int) -> str | None:
    name = rel.name
    if any(part in _BACKUP_SKIP_DIRS for part in rel.parts[:-1]):
        return "excluded folder"
    if name in _BACKUP_SKIP_FILES or name.endswith(_BACKUP_SKIP_SUFFIXES) or _ROTATED_LOG_RE.search(name):
        return "excluded file"
    if ".pre_rollback." in name or ".corrupt." in name:
        return "earlier recovery copy"
    if size > _BACKUP_MAX_FILE_BYTES:
        return "too large"
    return None


def _backup_candidates(src_dir: Path) -> tuple[list[Path], list[dict]]:
    picked: list[Path] = []
    skipped: list[dict] = []
    for root, dirs, files in os.walk(src_dir):
        root_path = Path(root)
        rel_root = root_path.relative_to(src_dir)
        dirs[:] = sorted(d for d in dirs if d not in _BACKUP_SKIP_DIRS and not (root_path / d).is_symlink())
        for name in sorted(files):
            path = root_path / name
            rel = rel_root / name
            if path.is_symlink() or rel.as_posix() == "nikki.db":
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            reason = _skip_backup(rel, size)
            if reason == "too large":
                skipped.append({"path": rel.as_posix(), "reason": reason, "size": size})
            elif reason is None:
                picked.append(rel)
    return picked, skipped


def _sqlite_snapshot(src: Path, dst: Path) -> bool:
    try:
        src_conn = sqlite3.connect(readonly_uri(src), uri=True, timeout=10.0)
    except sqlite3.Error:
        return False
    try:
        if src_conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            return False
        dst_conn = sqlite3.connect(str(dst))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
        return True
    except sqlite3.Error:
        dst.unlink(missing_ok=True)
        return False
    finally:
        src_conn.close()


def _ensure_free_space(src_dir: Path, rels: list[Path], root: Path) -> None:
    need = _DISK_HEADROOM_BYTES
    for rel in [Path("nikki.db"), *rels]:
        try:
            need += (src_dir / rel).stat().st_size
        except OSError:
            pass
    free = shutil.disk_usage(root).free
    if free < need:
        raise OSError(f"Not enough disk space for a pre-update backup: need {need // 1048576} MB, have {free // 1048576} MB")


def prune_backups(backup_root: Path | None = None, keep: int | None = None) -> list[str]:
    """Delete the oldest `pre-update-*` snapshots beyond `keep`; returns removed names."""
    root = Path(backup_root) if backup_root is not None else BACKUPS_DIR
    keep = _keep_count() if keep is None else max(1, keep)
    if not root.is_dir():
        return []
    snaps = sorted(
        (p for p in root.iterdir() if p.is_dir() and p.name.startswith(BACKUP_PREFIX) and (p / "manifest.json").is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    removed = []
    for old in snaps[:-keep]:
        shutil.rmtree(old, ignore_errors=True)
        removed.append(old.name)
    return removed


def replace_backups(data_dir: Path | None = None) -> int:
    base = Path(data_dir) if data_dir is not None else config.DATA_DIR
    root = base / "backups"
    old = [p for p in root.glob(f"{BACKUP_PREFIX}*") if p.is_dir()]
    if not old or _pending_path(data_dir).is_file():
        return len(old)
    try:
        fresh = backup_user_data(base, root, keep=len(old) + 1)
    except (OSError, ValueError, sqlite3.Error) as exc:
        _log.warning("Old backups kept: a clean one could not be made (%s)", type(exc).__name__)
        return len(old)
    for path in old:
        shutil.rmtree(path, ignore_errors=True)
    previous = str(load_state(data_dir).get("previous_backup") or "")
    if previous and not Path(previous).exists():
        _update_state({"previous_backup": str(fresh)}, data_dir)
    return sum(p.exists() for p in old)


def backup_user_data(
    data_dir: Path | None = None,
    backup_root: Path | None = None,
    *,
    app_version: str = version.APP_VERSION,
    keep: int | None = None,
) -> Path:
    """Create a timestamped, SHA-256-verified pre-update snapshot of user data.

    Everything under the data folder is included except regenerable or
    sensitive material (models, logs, crash dumps, caches, earlier backups,
    downloaded installers, `secrets.json`, face templates). SQLite files are
    copied with the online backup API so a running app cannot tear them.
    """
    src_dir = Path(data_dir) if data_dir is not None else config.DATA_DIR
    root = Path(backup_root) if backup_root is not None else (src_dir / "backups")
    root.mkdir(parents=True, exist_ok=True)
    rels, skipped = _backup_candidates(src_dir) if src_dir.is_dir() else ([], [])
    _ensure_free_space(src_dir, rels, root)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = root / f"{BACKUP_PREFIX}{stamp}"
    counter = 1
    while dest.exists():
        dest = root / f"{BACKUP_PREFIX}{stamp}-{counter}"
        counter += 1
    dest.mkdir(parents=True, exist_ok=False)

    manifest_files: dict[str, dict[str, object]] = {}
    try:
        db_src = src_dir / "nikki.db"
        if db_src.is_file():
            db_dst = dest / "nikki.db"
            db = Database(db_src)
            try:
                ok, detail = db.integrity_check()
                if not ok:
                    raise ValueError(f"Refusing to back up corrupt database ({detail})")
                db.backup_to(db_dst)
            finally:
                db.close()
            manifest_files["nikki.db"] = {"sha256": _file_sha256(db_dst), "size": db_dst.stat().st_size, "kind": "sqlite"}

        for rel in rels:
            src = src_dir / rel
            dst = dest / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            kind = "file"
            if src.suffix == ".db" and _sqlite_snapshot(src, dst):
                kind = "sqlite"
            else:
                try:
                    shutil.copy2(src, dst)
                except FileNotFoundError:
                    continue
            manifest_files[rel.as_posix()] = {"sha256": _file_sha256(dst), "size": dst.stat().st_size, "kind": kind}

        manifest = {
            "schema": "nikki-backup/2",
            "app_version": app_version,
            "created_at": _now(),
            "files": manifest_files,
            "skipped": skipped,
        }
        save_json_atomic(dest / "manifest.json", manifest, strict=True)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    prune_backups(root, keep)
    return dest


def verify_backup(backup_dir: Path) -> dict:
    """Check a snapshot's manifest and every file's SHA-256; raises on any problem."""
    backup_dir = Path(backup_dir)
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("Backup manifest.json is missing")
    manifest = load_json(manifest_path, None)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        raise ValueError("Backup manifest.json is invalid")
    for rel, meta in manifest["files"].items():
        if Path(rel).is_absolute() or ".." in Path(rel).parts or ":" in rel:
            raise ValueError(f"Unsafe backup path entry: {rel!r}")
        snap = backup_dir / rel
        if not snap.is_file():
            raise FileNotFoundError(f"Backup file missing: {rel}")
        expected = str((meta or {}).get("sha256") or "").lower()
        if not _SHA256_RE.match(expected) or _file_sha256(snap) != expected:
            raise ValueError(f"Backup checksum verification failed for {rel}")
    return manifest


def rollback_user_data(backup_dir: Path, data_dir: Path | None = None) -> dict[str, list[str]]:
    """Verify and restore a pre-update backup without silently deleting existing files."""
    backup_dir = Path(backup_dir)
    target_dir = Path(data_dir) if data_dir is not None else config.DATA_DIR
    entries: dict = verify_backup(backup_dir)["files"]

    restored: list[str] = []
    preserved: list[str] = []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for rel, meta in entries.items():
        snap = backup_dir / rel
        dst = target_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if (meta or {}).get("kind") == "sqlite" or rel == "nikki.db":
            _res, prev = restore_database(snap, dst)
            if prev is not None:
                preserved.append(prev.name)
            restored.append(rel)
            continue
        if dst.exists():
            if _file_sha256(dst) == str(meta.get("sha256") or "").lower():
                restored.append(rel)
                continue
            saved = dst.with_name(f"{dst.name}.pre_rollback.{stamp}")
            counter = 1
            while saved.exists():
                saved = dst.with_name(f"{dst.name}.pre_rollback.{stamp}.{counter}")
                counter += 1
            os.replace(dst, saved)
            preserved.append(saved.name)
        fd, tmp_name = tempfile.mkstemp(prefix=dst.name + ".", suffix=".restore.tmp", dir=str(dst.parent))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            shutil.copy2(snap, tmp_path)
            os.replace(tmp_path, dst)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        restored.append(rel)
    return {"restored": restored, "preserved": preserved}


def pending_installer(state_path: Path | None = None) -> Path | None:
    data = load_json(state_path or UPDATER_STATE_FILE, {})
    if not isinstance(data, dict):
        return None
    raw = data.get("installer_path")
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_file() else None


def _verified_installer(path: Path, sha256: str) -> Path:
    path = Path(path)
    expected = str(sha256 or "").strip().lower()
    if not _SHA256_RE.match(expected):
        raise ValueError("Installer has no recorded SHA-256 checksum")
    if not path.is_file():
        raise FileNotFoundError(f"Installer not found: {path.name}")
    if _file_sha256(path) != expected:
        raise ValueError(f"Installer {path.name} changed since it was verified")
    return path


def start_update(
    installer: Path,
    info: UpdateInfo,
    *,
    data_dir: Path | None = None,
    current_version: str = version.APP_VERSION,
    launch=None,
) -> dict:
    """Re-verify the installer, back up user data, write the pending marker, then launch.

    Nothing is launched when verification or the backup fails.
    """
    installer = _verified_installer(installer, info.sha256)
    backup = backup_user_data(data_dir, app_version=current_version)
    record = {
        "schema": "nikki-update/1",
        "kind": "update",
        "from_version": current_version,
        "to_version": info.version,
        "installer": str(installer),
        "sha256": info.sha256.lower(),
        "backup_dir": str(backup),
        "started_at": _now(),
    }
    save_json_atomic(_pending_path(data_dir), record, strict=True)
    try:
        (launch or subprocess.Popen)([str(installer)])
    except BaseException:
        _pending_path(data_dir).unlink(missing_ok=True)
        raise
    return record


def reconcile_pending_update(current_version: str = version.APP_VERSION, data_dir: Path | None = None) -> dict | None:
    """Settle an update or rollback started by an earlier run; None when there was none.

    status "applied": the installer finished and this run is the new version.
    status "not_applied": this run is still the old version, so the installer
    was cancelled, failed, or interrupted; the backup is kept and nothing is lost.
    """
    marker = _pending_path(data_dir)
    if not marker.is_file():
        return None
    record = load_json(marker, None)
    if not isinstance(record, dict) or not record.get("to_version") or not record.get("from_version"):
        bad = marker.with_name(f"{marker.name}.invalid.{time.strftime('%Y%m%d-%H%M%S')}")
        os.replace(marker, bad)
        return {"status": "invalid", "marker": bad.name}
    to_v = str(record["to_version"])
    from_v = str(record["from_version"])
    if _same_version(current_version, to_v):
        status = "applied"
    elif _same_version(current_version, from_v):
        status = "not_applied"
    else:
        status = "unexpected"
    result = {**record, "status": status, "running_version": current_version, "settled_at": _now()}
    state = load_state(data_dir)
    fields: dict = {"last_update": result}
    if status == "applied":
        installers = dict(state.get("installers") or {})
        if record.get("installer") and record.get("sha256"):
            installers[to_v] = {"path": record["installer"], "sha256": record["sha256"]}
        fields.update({"installers": installers, "current_version": to_v})
        if record.get("kind") == "rollback":
            fields.update({"previous_version": "", "previous_backup": ""})
        else:
            fields.update({"previous_version": from_v, "previous_backup": record.get("backup_dir", "")})
    _update_state(fields, data_dir)
    marker.unlink(missing_ok=True)
    if status == "applied":
        try:
            prune_installers(data_dir)
        except OSError:
            pass
    return result


def _nikki_running(data_dir: Path | None) -> bool:
    lock = (Path(data_dir) if data_dir is not None else config.DATA_DIR) / "nikki.lock"
    try:
        pid = int(lock.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    if pid == os.getpid():
        return False
    from nikki.core import single_instance

    return single_instance._pid_is_this_app(pid)


def rollback_update(
    *,
    data_dir: Path | None = None,
    current_version: str = version.APP_VERSION,
    installer: Path | None = None,
    installer_sha256: str = "",
    restore_data: bool = False,
    launch=None,
) -> dict:
    """Go back to the version that ran before the last applied update.

    Refuses while Nikki is running. The previous installer must match its
    recorded SHA-256 (or the one passed in). The pre-update data snapshot is
    restored only with `restore_data=True`; current files are kept beside it.
    """
    if _nikki_running(data_dir):
        raise RuntimeError("Close Nikki before rolling back an update")
    state = load_state(data_dir)
    previous = str(state.get("previous_version") or "")
    if installer is None:
        if not previous:
            raise LookupError("No earlier version is recorded, so there is nothing to roll back to")
        entry = (state.get("installers") or {}).get(previous) or {}
        if not entry.get("path"):
            raise LookupError(f"No installer for Nikki {previous} is kept; pass one with --installer")
        installer, installer_sha256 = Path(entry["path"]), str(entry.get("sha256") or "")
    if installer_sha256:
        installer = _verified_installer(installer, installer_sha256)
    elif not Path(installer).is_file():
        raise FileNotFoundError(f"Installer not found: {Path(installer).name}")
    result: dict = {"previous_version": previous, "installer": str(installer), "data": None}
    if restore_data:
        backup = state.get("previous_backup") or ""
        if not backup:
            raise LookupError("No pre-update backup is recorded")
        result["data"] = rollback_user_data(Path(backup), data_dir)
    record = {
        "schema": "nikki-update/1",
        "kind": "rollback",
        "from_version": current_version,
        "to_version": previous or "unknown",
        "installer": str(installer),
        "sha256": installer_sha256.lower(),
        "backup_dir": str(state.get("previous_backup") or ""),
        "started_at": _now(),
    }
    save_json_atomic(_pending_path(data_dir), record, strict=True)
    if launch is not False:
        (launch or subprocess.Popen)([str(installer)])
    return result


def prune_installers(data_dir: Path | None = None, keep_versions: tuple[str, ...] = ()) -> list[str]:
    """Delete kept installers other than the current and previous versions."""
    state = load_state(data_dir)
    installers = dict(state.get("installers") or {})
    keep = set(keep_versions) | {str(state.get("current_version") or ""), str(state.get("previous_version") or "")}
    updates_dir = ((Path(data_dir) if data_dir is not None else config.DATA_DIR) / "updates").resolve()
    removed = []
    for ver, entry in list(installers.items()):
        if ver in keep:
            continue
        path = Path(str((entry or {}).get("path") or ""))
        try:
            inside = path.resolve().parent == updates_dir
        except OSError:
            inside = False
        if inside and path.is_file():
            path.unlink(missing_ok=True)
        installers.pop(ver)
        removed.append(ver)
    if removed:
        _update_state({"installers": installers}, data_dir)
    return removed


def cli(argv: list[str]) -> int:
    """`Nikki --rollback-update [--restore-data] [--installer PATH --sha256 HEX] [--no-launch]`."""
    import json
    import sys

    def _arg(flag: str) -> str:
        return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else ""

    try:
        result = rollback_update(
            installer=Path(_arg("--installer")) if _arg("--installer") else None,
            installer_sha256=_arg("--sha256"),
            restore_data="--restore-data" in argv,
            launch=False if "--no-launch" in argv else None,
        )
    except Exception as exc:
        print(f"Nikki: rollback refused ({exc})", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0
