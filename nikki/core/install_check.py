"""`Nikki --self-check`: a read-only health check of an installed or source copy.

It never migrates or writes the database, never downloads anything, never
opens the network, and never prints a setting's value. It writes only the
report file named by `--self-check-out` and a probe file it deletes at once;
SQLite may add empty -wal/-shm files beside a database it reads.
A packaged build has no console, so the report file is how an installer
script or a support person reads the result.
"""
from __future__ import annotations

import ctypes
import importlib.util
import json
import os
import platform
import sqlite3
import sys
import time
from pathlib import Path

REQUIRED_MODULES = ("PySide6", "numpy", "requests", "dotenv", "psutil", "sqlite3", "speech_recognition")
OPTIONAL_MODULES = (
    "sounddevice", "faster_whisper", "onnxruntime", "phonemizer",
    "cv2", "mediapipe", "playwright", "fastapi", "uvicorn", "mcp", "pyautogui", "uiautomation", "win32api",
)


def _module_present(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _is_admin() -> bool | None:
    if sys.platform != "win32":
        return os.geteuid() == 0 if hasattr(os, "geteuid") else None
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return None


def _writable(folder: Path) -> tuple[bool, str]:
    probe = folder / f".self_check_{os.getpid()}.tmp"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, "writable"
    except OSError as exc:
        return False, type(exc).__name__


def _env_file_report(path: Path) -> dict:
    if not path.is_file():
        return {"present": False, "keys": 0, "unparsed_lines": []}
    from nikki.core.env_file import _LINE

    keys, bad = 0, []
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return {"present": True, "readable": False, "error": type(exc).__name__}
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if _LINE.match(line):
            keys += 1
        else:
            bad.append(number)
    return {"present": True, "readable": True, "keys": keys, "unparsed_lines": bad}


def _database_report(db_path: Path) -> dict:
    from nikki.core import db as dbmod

    if not db_path.is_file():
        return {"present": False, "ok": True, "detail": "created on first start"}
    try:
        conn = sqlite3.connect(dbmod.readonly_uri(db_path), uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        return {"present": True, "ok": False, "detail": type(exc).__name__}
    try:
        quick = conn.execute("PRAGMA quick_check").fetchone()[0]
        try:
            rows = dict(conn.execute("SELECT component, version FROM schema_versions").fetchall())
        except sqlite3.Error:
            rows = {}
        drift = {}
        for component, migrations in dbmod.MIGRATION_SETS:
            try:
                found = dbmod.missing_columns(conn, migrations, int(rows.get(component, 0)))
            except sqlite3.Error:
                found = []
            drift[component] = [f"{table}.{column}" for table, column, _s in found]
    except sqlite3.Error as exc:
        return {"present": True, "ok": False, "detail": type(exc).__name__}
    finally:
        conn.close()
    schema = {}
    for component, migrations in dbmod.MIGRATION_SETS:
        have = int(rows.get(component, 0))
        state = "current" if have == len(migrations) else ("pending" if have < len(migrations) else "newer")
        if drift.get(component):
            state = "drift"
        schema[component] = {"version": have, "app_expects": len(migrations), "state": state}
        if drift.get(component):
            schema[component]["missing_columns"] = drift[component]
    return {"present": True, "ok": quick == "ok", "detail": quick, "schema": schema}


def run() -> dict:
    from nikki.core import config, version

    data_dir = Path(config.DATA_DIR)
    writable_ok, writable_detail = _writable(data_dir)
    checks: dict = {
        "data_dir_writable": {"ok": writable_ok, "detail": writable_detail},
        "database": _database_report(data_dir / "nikki.db"),
    }
    missing_required = [m for m in REQUIRED_MODULES if not _module_present(m)]
    checks["required_modules"] = {"ok": not missing_required, "missing": missing_required}
    optional = {m: _module_present(m) for m in OPTIONAL_MODULES}
    env_path = Path(config.WRITABLE_ROOT) / ".env"
    pending = data_dir / "update_pending.json"
    winver = sys.getwindowsversion() if sys.platform == "win32" else None
    report = {
        "schema": "nikki-self-check/1",
        "app_version": version.APP_VERSION,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "frozen": config.is_frozen(),
        "python": platform.python_version(),
        "os": {
            "platform": sys.platform,
            "release": platform.release(),
            "version": platform.version(),
            "build": getattr(winver, "build", None),
            "machine": platform.machine(),
        },
        "elevated": _is_admin(),
        "paths": {
            "executable": sys.executable,
            "bundle_root": str(config.PROJECT_ROOT),
            "writable_root": str(config.WRITABLE_ROOT),
            "data_dir": str(data_dir),
            "has_space": " " in str(data_dir) or " " in sys.executable,
            "non_ascii": not (str(data_dir) + sys.executable).isascii(),
        },
        "env_file": _env_file_report(env_path),
        "template_present": (Path(config.PROJECT_ROOT) / ".env.example").is_file(),
        "pending_update": pending.is_file(),
        "first_run": {
            "setup_done": (data_dir / "setup_done.json").is_file(),
            "voice_model_downloaded": (data_dir / "models" / "kokoro").is_dir(),
        },
        "checks": checks,
        "optional_modules": optional,
    }
    report["ok"] = all(c.get("ok", True) for c in checks.values())
    return report


def cli(argv: list[str]) -> int:
    out = ""
    if "--self-check-out" in argv:
        idx = argv.index("--self-check-out")
        out = argv[idx + 1] if idx + 1 < len(argv) else ""
    try:
        report = run()
    except Exception as exc:
        report = {"schema": "nikki-self-check/1", "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if out:
        target = Path(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    if sys.stdout is not None:
        try:
            print(text)
        except (OSError, UnicodeEncodeError):
            pass
    return 0 if report.get("ok") else 1
