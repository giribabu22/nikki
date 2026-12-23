"""P6-R3 reliability and recovery regression tests:
- Corrupt JSON detection, logging, and non-destructive quarantine
- Strict JSON / JSONL atomic write error reporting
- SQLite integrity_check, online atomic backup_to, and verified restore_database (preserving corrupt original + WAL/SHM)
- UI permission-save failure handling (reverting switch / keeping dialog open / warning user)
"""
from __future__ import annotations

import json
import logging
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from nikki.core import db as db_mod, permissions, save
from nikki.core.db import Database, restore_database


def test_load_json_quarantines_corrupt_file_preserving_bytes(tmp_path, caplog):
    bad = tmp_path / "settings.json"
    raw = b"{not valid json!!"
    bad.write_bytes(raw)

    with caplog.at_level(logging.WARNING, logger="nikki.core.save"):
        out = save.load_json(bad, {"ok": False}, quarantine=True)

    assert out == {"ok": False}
    assert not bad.exists()
    quarantined = list(tmp_path.glob("settings.json.corrupt.*"))
    assert len(quarantined) == 1
    assert quarantined[0].read_bytes() == raw
    assert "corrupt JSON" in caplog.text


def test_load_json_quarantine_skips_missing_file(tmp_path):
    missing = tmp_path / "missing.json"
    assert save.load_json(missing, [], quarantine=True) == []
    assert list(tmp_path.iterdir()) == []


def test_quarantine_never_overwrites_existing_backup(tmp_path):
    p = tmp_path / "data.json"
    p.write_text("{first", encoding="utf-8")
    first = save.quarantine_corrupt_file(p)
    assert first is not None and first.read_text(encoding="utf-8") == "{first"

    p.write_text("{second", encoding="utf-8")
    second = save.quarantine_corrupt_file(p)
    assert second is not None and second != first
    assert first.read_text(encoding="utf-8") == "{first"
    assert second.read_text(encoding="utf-8") == "{second"


def test_save_json_and_jsonl_atomic_strict_raise_on_io_error(tmp_path, caplog):
    blocker = tmp_path / "file_blocker"
    blocker.write_text("x", encoding="utf-8")
    bad_json = blocker / "out.json"
    bad_jsonl = blocker / "out.jsonl"

    with caplog.at_level(logging.WARNING, logger="nikki.core.save"):
        save.save_json_atomic(bad_json, {"a": 1})
        save.save_jsonl_atomic(bad_jsonl, [{"a": 1}])
        with pytest.raises(OSError):
            save.save_json_atomic(bad_json, {"a": 1}, strict=True)
        with pytest.raises(OSError):
            save.save_jsonl_atomic(bad_jsonl, [{"a": 1}], strict=True)

    assert "failed to save JSON" in caplog.text
    assert "failed to save JSONL" in caplog.text


def test_sqlite_integrity_check_backup_and_verified_restore(tmp_path):
    src_path = tmp_path / "nikki.db"
    bak_path = tmp_path / "nikki.bak.db"
    db = Database(src_path)
    try:
        db.execute(
            "INSERT INTO memories (id, kind, content, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("m1", "fact", "user drinks tea", 1.0, 1.0),
        )
        ok, detail = db.integrity_check()
        assert ok is True and detail.lower() == "ok"
        db.backup_to(bak_path)
        assert bak_path.is_file()
    finally:
        db.close()

    # Corrupt live target (plus WAL sidecar) and restore from verified backup.
    src_path.write_bytes(b"corrupt sqlite header bytes" * 40)
    wal_path = tmp_path / "nikki.db-wal"
    wal_path.write_bytes(b"stale wal")

    restored, preserved = restore_database(bak_path, src_path)
    assert restored == src_path
    assert preserved is not None and preserved.exists()
    assert preserved.read_bytes().startswith(b"corrupt sqlite header bytes")
    assert preserved.with_name(preserved.name + "-wal").read_bytes() == b"stale wal"

    reopened = Database(src_path)
    try:
        ok, detail = reopened.integrity_check()
        assert ok is True and detail.lower() == "ok"
        row = reopened.one("SELECT content FROM memories WHERE id = ?", ("m1",))
        assert row is not None and row["content"] == "user drinks tea"
    finally:
        reopened.close()


def test_restore_database_refuses_corrupt_backup_and_leaves_target_untouched(tmp_path):
    target = tmp_path / "live.db"
    bad_backup = tmp_path / "bad.bak.db"
    db = Database(target)
    try:
        db.execute(
            "INSERT INTO memories (id, kind, content, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("keep", "fact", "important user fact", 1.0, 1.0),
        )
    finally:
        db.close()
    bad_backup.write_bytes(b"definitely not sqlite")

    with pytest.raises(ValueError, match="integrity check"):
        restore_database(bad_backup, target)

    reopened = Database(target)
    try:
        row = reopened.one("SELECT content FROM memories WHERE id = ?", ("keep",))
        assert row is not None and row["content"] == "important user fact"
    finally:
        reopened.close()


def test_sqlite_backup_cleans_up_temp_on_failure(tmp_path, monkeypatch):
    db = Database(tmp_path / "src.db")
    try:
        def _boom(src, dst):
            raise OSError("disk full")

        monkeypatch.setattr(db_mod.os, "replace", _boom)
        with pytest.raises(OSError, match="disk full"):
            db.backup_to(tmp_path / "dest.db")
        assert not (tmp_path / "dest.db").exists()
        assert list(tmp_path.glob("*.bak.tmp")) == []
    finally:
        db.close()


def test_permissions_dialog_keeps_open_and_warns_on_save_failure(monkeypatch):
    from nikki.ui.ui_permissions_dialog import WindowsPermissionsDialog

    _app = QApplication.instance() or QApplication([])
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a))

    def _fail(_perms):
        raise OSError("read-only disk")

    monkeypatch.setattr(permissions, "save_permissions", _fail)
    dlg = WindowsPermissionsDialog()
    accepted = []
    dlg.accepted.connect(lambda: accepted.append(True))
    try:
        dlg._on_confirm()
        assert accepted == []
        assert len(warnings) == 1
        assert "Couldn't save permissions" in warnings[0][1]
    finally:
        dlg.close()


def test_hub_permission_toggle_reverts_and_warns_on_save_failure(monkeypatch):
    from PySide6.QtWidgets import QCheckBox
    from nikki.ui.ui_app_window import NikkiAppWindow

    _app = QApplication.instance() or QApplication([])
    warnings = []
    reentered = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a))
    monkeypatch.setattr(permissions, "set_permission", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    monkeypatch.setattr(permissions, "is_granted", lambda _k: False)

    switch = QCheckBox()
    switch.setChecked(True)
    switch.toggled.connect(lambda val: reentered.append(val))

    fake_win = SimpleNamespace(_refresh_lookup_status=lambda: None)
    NikkiAppWindow._on_permission_toggled(fake_win, "camera_access", True, switch)
    assert switch.isChecked() is False
    assert reentered == []
    assert len(warnings) == 1
    assert "Couldn't save permission" in warnings[0][1]


def test_corrupt_json_roundtrip_with_save_after_quarantine(tmp_path):
    p = tmp_path / "cfg.json"
    p.write_text("{broken", encoding="utf-8")
    assert save.load_json(p, {}, quarantine=True) == {}
    save.save_json_atomic(p, {"recovered": True}, strict=True)
    assert json.loads(p.read_text(encoding="utf-8")) == {"recovered": True}
    assert len(list(tmp_path.glob("cfg.json.corrupt.*"))) == 1
