"""P6-R5 regression tests: installer exclusions, updater integrity, backup/rollback, and path safety."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.core import config, updater
from nikki.core.db import Database
from scripts.build_package import populate_bundle_extras, validate_packaging_files


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_minimal_packaging_root(root: Path, *, installer_excl: str, slim_excl: str) -> None:
    pkg = root / "packaging"
    assets = root / "nikki" / "assets"
    pkg.mkdir(parents=True)
    assets.mkdir(parents=True)

    spec_text = (
        'restricted = ("nikki/assets/3d/michelle", "nikki/assets/3d/clonex", "nikki/assets/3d/mira")\n'
        'excludes = ["phonemizer", "espeakng_loader", '
        '"cv2", "mediapipe", "playwright", "torch", "torchaudio", "torchvision", '
        '"transformers", "omnivoice", "numba", "llvmlite", "jax", "jaxlib", '
        '"matplotlib", "pandas", "sklearn", "PySide6.QtWebEngineCore"]\n'
    )
    (pkg / "nikki.spec").write_text(spec_text, encoding="utf-8")
    (pkg / "nikki_slim.spec").write_text(spec_text, encoding="utf-8")
    (pkg / "Package.appxmanifest").write_text("<Package/>", encoding="utf-8")
    (pkg / "nikki.entitlements").write_text("<plist/>", encoding="utf-8")
    (assets / "nikki.icns").write_bytes(b"icns\x00\x00\x00\x08")
    (root / "nikki" / "core").mkdir(parents=True)
    (root / "nikki" / "core" / "version.py").write_text('APP_VERSION = "1.0.0"\n', encoding="utf-8")
    setup = "[Setup]\nPrivilegesRequired=lowest\nDefaultDirName={localappdata}\\Programs\\Nikki\n"
    (pkg / "installer.iss").write_text(f"{setup}[Files]\nSource: \"x\"; Excludes: \"{installer_excl}\"\n", encoding="utf-8")
    (pkg / "installer_slim.iss").write_text(f"{setup}[Files]\nSource: \"x\"; Excludes: \"{slim_excl}\"\n", encoding="utf-8")

    for rel in ("main.py", ".env.example", "THIRD_PARTY_NOTICES.md", "LICENSE"):
        (root / rel).write_text("ok", encoding="utf-8")


_FULL_EXCL = ".env,.env.local,\\data,\\data\\*,\\.browser_profile,\\.browser_profile\\*"


def test_validate_packaging_files_requires_env_and_data_exclusions(tmp_path):
    ok_root = tmp_path / "ok"
    _make_minimal_packaging_root(ok_root, installer_excl=_FULL_EXCL, slim_excl=_FULL_EXCL)
    assert validate_packaging_files(ok_root) == []

    missing_env = tmp_path / "missing_env"
    _make_minimal_packaging_root(missing_env, installer_excl="\\data,\\data\\*,\\.browser_profile,\\.browser_profile\\*", slim_excl=_FULL_EXCL)
    errs = validate_packaging_files(missing_env)
    assert any("installer.iss must exclude .env" in e for e in errs)

    missing_data = tmp_path / "missing_data"
    _make_minimal_packaging_root(missing_data, installer_excl=_FULL_EXCL, slim_excl=".env,.env.*,data\\nikki.lock")
    errs = validate_packaging_files(missing_data)
    assert any("installer_slim.iss must exclude \\data\\*" in e for e in errs)

    substring_only = tmp_path / "substring_only"
    _make_minimal_packaging_root(substring_only, installer_excl=".env.example,data\\*.log", slim_excl=_FULL_EXCL)
    errs = validate_packaging_files(substring_only)
    assert any("installer.iss must exclude .env to" in e for e in errs)
    assert any("installer.iss must exclude \\data\\* to" in e for e in errs)


def test_check_for_update_rejects_http_unless_explicitly_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "UPDATER_STATE_FILE", tmp_path / "updater.json")
    called = []

    def fake_get(url, timeout=5.0):
        called.append(url)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"version": "9.9.9", "url": "https://example.com/NikkiSetup.exe", "sha256": "a" * 64},
        )

    monkeypatch.setattr(updater.requests, "get", fake_get)

    assert updater.check_for_update("http://example.com/update.json", current_version="0.1.0") is None
    assert called == []

    info = updater.check_for_update("http://example.com/update.json", current_version="0.1.0", allow_http=True)
    assert info is not None
    assert info.version == "9.9.9"
    assert called == ["http://example.com/update.json"]


def test_download_update_enforces_sha256_sanitizes_name_and_cleans_partial(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "UPDATER_STATE_FILE", tmp_path / "updater.json")
    dest_dir = tmp_path / "updates"

    with pytest.raises(ValueError, match="64-character SHA-256"):
        updater.download_update(
            updater.UpdateInfo("0.9.0", "https://example.com/NikkiSetup.exe", sha256=""),
            dest_dir,
        )

    with pytest.raises(ValueError, match="64-character SHA-256"):
        updater.download_update(
            updater.UpdateInfo("0.9.0", "https://example.com/NikkiSetup.exe", sha256="abc123"),
            dest_dir,
        )

    class _InterruptingResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size=65536):
            yield b"partial-bytes"
            raise ConnectionResetError("connection dropped mid-stream")

    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: _InterruptingResp())
    with pytest.raises(ConnectionResetError, match="connection dropped"):
        updater.download_update(
            updater.UpdateInfo("0.9.0", "https://example.com/NikkiSetup.exe", sha256="a" * 64),
            dest_dir,
        )
    assert list(dest_dir.glob("*")) == []

    payload = b"clean-installer-payload"
    good_sha = hashlib.sha256(payload).hexdigest()

    class _OkResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size=65536):
            yield payload

    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: _OkResp())
    downloaded = updater.download_update(
        updater.UpdateInfo("0.9.0", "https://example.com/..%2F..%2Fevil.exe?token=1#frag", sha256=good_sha),
        dest_dir,
    )
    assert downloaded.parent == dest_dir
    assert downloaded.read_bytes() == payload
    assert downloaded.name == "evil.exe"
    assert ".." not in downloaded.name
    state = json.loads((tmp_path / "updater.json").read_text(encoding="utf-8"))
    assert state["sha256"] == good_sha


def _seed_user_data(data_dir: Path) -> None:
    (data_dir / "memory").mkdir(parents=True, exist_ok=True)
    db = Database(data_dir / "nikki.db")
    db.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, body TEXT)")
    db.execute("INSERT INTO notes (body) VALUES (?)", ("before-update",))
    db.close()

    (data_dir / "permissions.json").write_text(json.dumps({"shell": False}), encoding="utf-8")
    (data_dir / "settings.json").write_text(json.dumps({"theme": "calm"}), encoding="utf-8")
    (data_dir / "memory" / "events.jsonl").write_text('{"event":"hello"}\n', encoding="utf-8")
    (data_dir / "memory" / "habits.json").write_text(json.dumps({"morning": "coffee"}), encoding="utf-8")


def test_backup_and_rollback_user_data_preserves_existing_state(tmp_path):
    data_dir = tmp_path / "data"
    backup_root = tmp_path / "backups"
    _seed_user_data(data_dir)

    snap_dir = updater.backup_user_data(data_dir, backup_root, app_version="0.3.0")
    manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "nikki-backup/2"
    assert manifest["app_version"] == "0.3.0"
    assert "nikki.db" in manifest["files"]
    assert "permissions.json" in manifest["files"]
    assert "memory/events.jsonl" in manifest["files"]
    assert manifest["files"]["nikki.db"]["sha256"] == _sha256(snap_dir / "nikki.db")

    # Simulate a failed/bad update mutating user data and DB.
    db = Database(data_dir / "nikki.db")
    db.execute("UPDATE notes SET body = ?", ("after-bad-update",))
    db.close()
    (data_dir / "permissions.json").write_text(json.dumps({"shell": True}), encoding="utf-8")
    (data_dir / "settings.json").write_text(json.dumps({"theme": "broken"}), encoding="utf-8")

    result = updater.rollback_user_data(snap_dir, data_dir)
    assert "nikki.db" in result["restored"]
    assert "permissions.json" in result["restored"]
    assert any(p.startswith("nikki.db.corrupt.") for p in result["preserved"])
    assert any(p.startswith("permissions.json.pre_rollback.") for p in result["preserved"])

    conn = sqlite3.connect(data_dir / "nikki.db")
    try:
        rows = conn.execute("SELECT body FROM notes").fetchall()
    finally:
        conn.close()
    assert rows == [("before-update",)]
    assert json.loads((data_dir / "permissions.json").read_text(encoding="utf-8")) == {"shell": False}
    assert json.loads((data_dir / "settings.json").read_text(encoding="utf-8")) == {"theme": "calm"}


def test_backup_refuses_corrupt_database(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "nikki.db").write_bytes(b"not a valid sqlite database file" * 16)

    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        updater.backup_user_data(data_dir, tmp_path / "backups", app_version="0.3.0")
    assert not (tmp_path / "backups").exists() or list((tmp_path / "backups").iterdir()) == []


def test_rollback_rejects_tampered_checksum_and_traversal_without_modifying_target(tmp_path):
    data_dir = tmp_path / "data"
    _seed_user_data(data_dir)
    snap_dir = updater.backup_user_data(data_dir, tmp_path / "backups", app_version="0.3.0")

    # Mutate live target to confirm failed rollback leaves it untouched.
    live_perms = json.dumps({"shell": False, "marker": "keep"})
    (data_dir / "permissions.json").write_text(live_perms, encoding="utf-8")

    # Tamper snapshot file checksum.
    (snap_dir / "settings.json").write_text('{"tampered": true}', encoding="utf-8")
    with pytest.raises(ValueError, match="checksum verification failed"):
        updater.rollback_user_data(snap_dir, data_dir)
    assert (data_dir / "permissions.json").read_text(encoding="utf-8") == live_perms

    # Traversal entry in manifest must be rejected before any write.
    manifest_path = snap_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"] = {"../escape.json": {"sha256": "a" * 64, "size": 1, "kind": "file"}}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsafe backup path entry"):
        updater.rollback_user_data(snap_dir, data_dir)
    assert (data_dir / "permissions.json").read_text(encoding="utf-8") == live_perms


def test_non_admin_writable_root_handles_spaces_and_readonly_exe_dir(tmp_path, monkeypatch):
    exe_dir = tmp_path / "Program Files" / "Nikki App"
    exe_dir.mkdir(parents=True)
    local_app = tmp_path / "Users" / "Test User" / "AppData" / "Local"
    local_app.mkdir(parents=True)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "Nikki.exe"))
    monkeypatch.delenv("NIKKI_WRITABLE_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))

    # Even without portable.txt, frozen non-portable app uses %LOCALAPPDATA%\Nikki.
    root = config.writable_root()
    assert root == local_app / "Nikki"
    assert " " in str(root)
    assert root.is_dir()


def test_populate_bundle_extras_strips_stale_user_data(tmp_path):
    fake_root = tmp_path / "repo"
    (fake_root / "nikki" / "assets").mkdir(parents=True)
    (fake_root / ".env.example").write_text("NIKKI_OWNER_NAME=Boss\n", encoding="utf-8")
    (fake_root / "LICENSE").write_text("MIT", encoding="utf-8")
    (fake_root / "THIRD_PARTY_NOTICES.md").write_text("notices", encoding="utf-8")

    dist_dir = tmp_path / "dist" / "Nikki"
    (dist_dir / "data").mkdir(parents=True)
    (dist_dir / "data" / "secrets.json").write_text('{"key":"secret"}', encoding="utf-8")
    (dist_dir / ".browser_profile").mkdir(parents=True)
    (dist_dir / ".browser_profile" / "Cookies").write_text("cookie", encoding="utf-8")

    populate_bundle_extras(dist_dir, slim=False, portable=False, root=fake_root)
    assert not (dist_dir / "data").exists()
    assert not (dist_dir / ".browser_profile").exists()
    assert (dist_dir / ".env.example").is_file()
    assert (dist_dir / "LICENSE").is_file()
    assert (dist_dir / "THIRD_PARTY_NOTICES.md").is_file()
