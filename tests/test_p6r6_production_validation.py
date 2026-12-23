"""Production acceptance checks using disposable state only."""
import sqlite3

import pytest

from nikki.core import config, install_check
from nikki.core.db import Database


def test_self_check_rejects_missing_startup_dependency(tmp_path, monkeypatch):
    """F-07: STT imports speech_recognition at module load, so it is required."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "WRITABLE_ROOT", tmp_path)
    monkeypatch.setattr(install_check, "_module_present", lambda name: name != "speech_recognition")
    report = install_check.run()
    assert report["ok"] is False, "Self-check must reject an installation that cannot import STT"
    assert "speech_recognition" in report["checks"]["required_modules"]["missing"]


def test_corrupt_database_failure_preserves_original_and_releases_handle(tmp_path):
    path = tmp_path / "nikki.db"
    original = b"P6-R6 corrupt sqlite fixture" * 128
    path.write_bytes(original)
    with pytest.raises(sqlite3.DatabaseError):
        Database(path)
    assert path.read_bytes() == original
    preserved = tmp_path / "preserved.db"
    path.rename(preserved)
    assert preserved.read_bytes() == original


def test_self_check_reports_corrupt_database_without_overwriting_it(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "WRITABLE_ROOT", tmp_path)
    monkeypatch.setattr(install_check, "_module_present", lambda name: True)
    path = tmp_path / "nikki.db"
    original = b"P6-R6 corrupt sqlite fixture" * 128
    path.write_bytes(original)
    report = install_check.run()
    assert report["ok"] is False
    assert report["checks"]["database"]["ok"] is False
    assert path.read_bytes() == original
