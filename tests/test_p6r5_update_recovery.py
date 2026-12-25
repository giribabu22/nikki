"""P6-R5 regression tests: update transaction, interrupted-update recovery, app rollback,
pre-migration database copies, full user-data backups, special-character paths,
the installer validator, and the read-only `--self-check`."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import logging
import sqlite3
import sys
from pathlib import Path

import pytest

from nikki.core import config, db as dbmod, deps_check, env_file, install_check, updater
from nikki.core.db import Database
from scripts.build_package import ROOT, validate_inno_script

SPECIAL = "Nikki Data #1 (ü) & 50%"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_hashes(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): _sha(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def _seed(data_dir: Path) -> None:
    (data_dir / "memory").mkdir(parents=True, exist_ok=True)
    (data_dir / "journal").mkdir(parents=True, exist_ok=True)
    (data_dir / "models" / "kokoro").mkdir(parents=True, exist_ok=True)
    (data_dir / "face_auth").mkdir(parents=True, exist_ok=True)
    (data_dir / "crashes").mkdir(parents=True, exist_ok=True)
    db = Database(data_dir / "nikki.db")
    db.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, body TEXT)")
    db.execute("INSERT INTO notes (body) VALUES ('before-update')")
    db.close()
    side = sqlite3.connect(data_dir / "live_demo.db")
    side.execute("CREATE TABLE t (x)")
    side.execute("INSERT INTO t VALUES (7)")
    side.commit()
    side.close()
    (data_dir / "permissions.json").write_text('{"shell": false}', encoding="utf-8")
    (data_dir / "affection.json").write_text('{"level": 3}', encoding="utf-8")
    (data_dir / "interviews.json").write_text('{"rows": [1, 2]}', encoding="utf-8")
    (data_dir / "memory" / "events.jsonl").write_text('{"event": "hello"}\n', encoding="utf-8")
    (data_dir / "journal" / "2026-12-23.md").write_text("dear diary", encoding="utf-8")
    (data_dir / "secrets.json").write_text('{"k": "dpapi-blob"}', encoding="utf-8")
    (data_dir / "face_auth" / "template.bin").write_bytes(b"face")
    (data_dir / "models" / "kokoro" / "model.onnx").write_bytes(b"weights")
    (data_dir / "crashes" / "dump.dmp").write_bytes(b"crash")
    (data_dir / "nikki.log").write_text("log", encoding="utf-8")
    (data_dir / "local_brain.log.1").write_text("old log", encoding="utf-8")
    (data_dir / "nikki.lock").write_text("123", encoding="utf-8")


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    folder = tmp_path / SPECIAL / "data"
    _seed(folder)
    monkeypatch.setattr(updater, "UPDATER_STATE_FILE", folder / "updater.json")
    monkeypatch.setattr(updater, "_nikki_running", lambda _d: False)
    return folder


def _installer(folder: Path, name: str, payload: bytes) -> tuple[Path, str]:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(payload)
    return path, hashlib.sha256(payload).hexdigest()


def test_backup_covers_all_user_state_but_not_secrets_models_logs(data_dir):
    snap = updater.backup_user_data(data_dir, app_version="4.1.1")
    files = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))["files"]
    for rel in ("nikki.db", "live_demo.db", "permissions.json", "affection.json", "interviews.json",
                "memory/events.jsonl", "journal/2026-12-23.md"):
        assert rel in files, rel
    assert files["live_demo.db"]["kind"] == "sqlite"
    for rel in ("secrets.json", "face_auth/template.bin", "models/kokoro/model.onnx", "crashes/dump.dmp",
                "nikki.log", "local_brain.log.1", "nikki.lock", "nikki.db-wal"):
        assert rel not in files, rel
    assert updater.verify_backup(snap)["schema"] == "nikki-backup/2"


def test_backup_refuses_without_disk_space_and_leaves_nothing(data_dir, monkeypatch):
    monkeypatch.setattr(updater.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1024})())
    with pytest.raises(OSError, match="Not enough disk space"):
        updater.backup_user_data(data_dir)
    assert not list((data_dir / "backups").glob("pre-update-*"))


def test_backup_retention_keeps_newest(data_dir):
    made = [updater.backup_user_data(data_dir, keep=2) for _ in range(4)]
    left = sorted(p.name for p in (data_dir / "backups").glob("pre-update-*"))
    assert left == sorted(p.name for p in made[-2:])


def test_special_character_paths_backup_and_restore_database(data_dir):
    assert "#" in str(data_dir) and "ü" in str(data_dir)
    ok, detail = dbmod._check_sqlite_file(data_dir / "nikki.db")
    assert ok, detail
    snap = updater.backup_user_data(data_dir)
    db = Database(data_dir / "nikki.db")
    db.execute("UPDATE notes SET body = 'after-bad-update'")
    db.close()
    result = updater.rollback_user_data(snap, data_dir)
    assert "nikki.db" in result["restored"]
    conn = sqlite3.connect(data_dir / "nikki.db")
    try:
        assert conn.execute("SELECT body FROM notes").fetchall() == [("before-update",)]
    finally:
        conn.close()


def test_rollback_skips_unchanged_files_and_keeps_newer_ones(data_dir):
    snap = updater.backup_user_data(data_dir)
    (data_dir / "affection.json").write_text('{"level": 9}', encoding="utf-8")
    (data_dir / "created_after.json").write_text("{}", encoding="utf-8")
    result = updater.rollback_user_data(snap, data_dir)
    assert json.loads((data_dir / "affection.json").read_text(encoding="utf-8")) == {"level": 3}
    assert any(p.startswith("affection.json.pre_rollback.") for p in result["preserved"])
    assert not any(p.startswith("permissions.json.pre_rollback.") for p in result["preserved"])
    assert (data_dir / "created_after.json").is_file()


def test_start_update_refuses_tampered_installer_and_launches_nothing(data_dir, tmp_path):
    path, sha = _installer(data_dir / "updates", "Nikki_Setup.exe", b"good installer")
    path.write_bytes(b"swapped after download")
    launched = []
    with pytest.raises(ValueError, match="changed since it was verified"):
        updater.start_update(path, updater.UpdateInfo("4.2.0", "https://x/s.exe", sha), data_dir=data_dir,
                             current_version="4.1.1", launch=launched.append)
    assert launched == []
    assert not (data_dir / updater.PENDING_UPDATE_NAME).exists()
    assert not list((data_dir / "backups").glob("pre-update-*"))


def test_start_update_launch_failure_removes_marker(data_dir):
    path, sha = _installer(data_dir / "updates", "Nikki_Setup.exe", b"good installer")

    def boom(_cmd):
        raise OSError("blocked by policy")

    with pytest.raises(OSError):
        updater.start_update(path, updater.UpdateInfo("4.2.0", "https://x/s.exe", sha), data_dir=data_dir,
                             current_version="4.1.1", launch=boom)
    assert not (data_dir / updater.PENDING_UPDATE_NAME).exists()


def test_interrupted_update_is_detected_and_user_data_is_untouched(data_dir):
    path, sha = _installer(data_dir / "updates", "Nikki_Setup_4.2.0.exe", b"installer 4.2.0")
    before = {k: v for k, v in _tree_hashes(data_dir).items() if not k.startswith(("backups/", "updater.json"))}
    launched = []
    record = updater.start_update(path, updater.UpdateInfo("4.2.0", "https://x/s.exe", sha), data_dir=data_dir,
                                  current_version="4.1.1", launch=launched.append)
    assert launched == [[str(path)]]
    assert Path(record["backup_dir"]).is_dir()
    updater.verify_backup(Path(record["backup_dir"]))

    result = updater.reconcile_pending_update("4.1.1", data_dir)
    assert result["status"] == "not_applied"
    assert not (data_dir / updater.PENDING_UPDATE_NAME).exists()
    state = updater.load_state(data_dir)
    assert state["last_update"]["status"] == "not_applied"
    assert not state.get("previous_version")
    after = {k: v for k, v in _tree_hashes(data_dir).items()
             if not k.startswith(("backups/", "updater.json")) and k in before}
    assert after == before


def test_applied_update_records_rollback_point_and_installer(data_dir):
    path, sha = _installer(data_dir / "updates", "Nikki_Setup_4.2.0.exe", b"installer 4.2.0")
    record = updater.start_update(path, updater.UpdateInfo("4.2.0", "https://x/s.exe", sha), data_dir=data_dir,
                                  current_version="4.1.1", launch=lambda _c: None)
    result = updater.reconcile_pending_update("4.2.0", data_dir)
    assert result["status"] == "applied"
    state = updater.load_state(data_dir)
    assert state["current_version"] == "4.2.0"
    assert state["previous_version"] == "4.1.1"
    assert state["previous_backup"] == record["backup_dir"]
    assert state["installers"]["4.2.0"]["sha256"] == sha
    assert updater.reconcile_pending_update("4.2.0", data_dir) is None


def test_invalid_and_unexpected_markers(data_dir):
    marker = data_dir / updater.PENDING_UPDATE_NAME
    marker.write_text("{not json", encoding="utf-8")
    assert updater.reconcile_pending_update("4.1.1", data_dir)["status"] == "invalid"
    assert not marker.exists()
    assert list(data_dir.glob(updater.PENDING_UPDATE_NAME + ".invalid.*"))
    marker.write_text(json.dumps({"from_version": "4.0.0", "to_version": "4.2.0"}), encoding="utf-8")
    assert updater.reconcile_pending_update("4.1.1", data_dir)["status"] == "unexpected"


def test_check_for_update_keeps_rollback_history(data_dir, monkeypatch):
    updater._update_state({"previous_version": "4.0.3", "installers": {"4.0.3": {"path": "x", "sha256": "a" * 64}}})

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"version": "9.0.0", "url": "https://x/s.exe", "sha256": "b" * 64}

    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: _Resp())
    assert updater.check_for_update("https://feed/update.json", current_version="4.1.1") is not None
    state = updater.load_state()
    assert state["previous_version"] == "4.0.3"
    assert state["available"] == "9.0.0"


def _applied_update(data_dir: Path) -> tuple[Path, str, dict]:
    old, old_sha = _installer(data_dir / "updates", "Nikki_Setup_4.1.1.exe", b"installer 4.1.1")
    new, new_sha = _installer(data_dir / "updates", "Nikki_Setup_4.2.0.exe", b"installer 4.2.0")
    updater._update_state({"installers": {"4.1.1": {"path": str(old), "sha256": old_sha}}}, data_dir)
    record = updater.start_update(new, updater.UpdateInfo("4.2.0", "https://x/s.exe", new_sha), data_dir=data_dir,
                                  current_version="4.1.1", launch=lambda _c: None)
    updater.reconcile_pending_update("4.2.0", data_dir)
    return old, old_sha, record


def test_rollback_reinstalls_previous_version_and_keeps_data_by_default(data_dir):
    old, _sha, _rec = _applied_update(data_dir)
    (data_dir / "affection.json").write_text('{"level": 5}', encoding="utf-8")
    launched = []
    result = updater.rollback_update(data_dir=data_dir, current_version="4.2.0", launch=launched.append)
    assert launched == [[str(old)]]
    assert result["data"] is None
    assert json.loads((data_dir / "affection.json").read_text(encoding="utf-8")) == {"level": 5}
    marker = json.loads((data_dir / updater.PENDING_UPDATE_NAME).read_text(encoding="utf-8"))
    assert marker["kind"] == "rollback" and marker["to_version"] == "4.1.1"
    settled = updater.reconcile_pending_update("4.1.1", data_dir)
    assert settled["status"] == "applied"
    state = updater.load_state(data_dir)
    assert state["current_version"] == "4.1.1" and not state["previous_version"]


def test_rollback_with_restore_data_restores_pre_update_snapshot(data_dir):
    _applied_update(data_dir)
    (data_dir / "affection.json").write_text('{"level": 5}', encoding="utf-8")
    result = updater.rollback_update(data_dir=data_dir, current_version="4.2.0", restore_data=True, launch=False)
    assert "affection.json" in result["data"]["restored"]
    assert json.loads((data_dir / "affection.json").read_text(encoding="utf-8")) == {"level": 3}
    assert list(data_dir.glob("affection.json.pre_rollback.*"))


def test_rollback_refuses_tampered_installer_running_app_or_no_history(data_dir, monkeypatch):
    with pytest.raises(LookupError):
        updater.rollback_update(data_dir=data_dir, current_version="4.1.1", launch=False)
    old, _sha, _rec = _applied_update(data_dir)
    old.write_bytes(b"tampered")
    (data_dir / "affection.json").write_text('{"level": 5}', encoding="utf-8")
    with pytest.raises(ValueError, match="changed since it was verified"):
        updater.rollback_update(data_dir=data_dir, current_version="4.2.0", restore_data=True, launch=False)
    assert json.loads((data_dir / "affection.json").read_text(encoding="utf-8")) == {"level": 5}
    monkeypatch.setattr(updater, "_nikki_running", lambda _d: True)
    with pytest.raises(RuntimeError, match="Close Nikki"):
        updater.rollback_update(data_dir=data_dir, current_version="4.2.0", launch=False)


def test_prune_installers_keeps_current_and_previous_and_never_leaves_updates_dir(data_dir, tmp_path):
    a, sa = _installer(data_dir / "updates", "a.exe", b"a")
    b, sb = _installer(data_dir / "updates", "b.exe", b"b")
    c, sc = _installer(data_dir / "updates", "c.exe", b"c")
    outside, so = _installer(tmp_path / "Downloads", "mine.exe", b"user file")
    updater._update_state({
        "current_version": "3", "previous_version": "2",
        "installers": {"1": {"path": str(a), "sha256": sa}, "2": {"path": str(b), "sha256": sb},
                       "3": {"path": str(c), "sha256": sc}, "0": {"path": str(outside), "sha256": so}},
    }, data_dir)
    assert sorted(updater.prune_installers(data_dir)) == ["0", "1"]
    assert not a.exists() and b.exists() and c.exists()
    assert outside.exists()


def test_rollback_cli_reports_refusal(data_dir, monkeypatch, capsys):
    monkeypatch.setattr(updater, "rollback_update", lambda **_k: (_ for _ in ()).throw(LookupError("nothing")))
    assert updater.cli(["Nikki", "--rollback-update"]) == 1
    assert "rollback refused" in capsys.readouterr().err


def _make_db_with_test_component(path: Path, migrations: tuple[str, ...], monkeypatch) -> None:
    monkeypatch.setattr(dbmod, "MIGRATION_SETS", dbmod.MIGRATION_SETS + (("p6r5", migrations),))


def test_existing_database_is_copied_before_migration(tmp_path, monkeypatch):
    path = tmp_path / SPECIAL / "nikki.db"
    db = Database(path)
    db.ensure_schema("p6r5", ("CREATE TABLE p6 (x INTEGER)",))
    db.execute("INSERT INTO p6 VALUES (42)")
    db.close()
    _make_db_with_test_component(path, ("CREATE TABLE p6 (x INTEGER)", "ALTER TABLE p6 ADD COLUMN y TEXT"), monkeypatch)
    for _ in range(5):
        Database(path).close()
    snaps = sorted((path.parent / "backups" / "db").glob("nikki-pre-migrate-*"))
    assert 1 <= len(snaps) <= dbmod.MIGRATION_KEEP
    conn = sqlite3.connect(snaps[-1])
    try:
        assert conn.execute("SELECT x FROM p6").fetchall() == [(42,)]
    finally:
        conn.close()


def test_fresh_or_newer_database_is_not_copied(tmp_path, monkeypatch, caplog):
    fresh = tmp_path / "fresh" / "nikki.db"
    Database(fresh).close()
    assert not (fresh.parent / "backups").exists()
    newer = tmp_path / "newer" / "nikki.db"
    db = Database(newer)
    db.set_version(dbmod.MEMORY_COMPONENT, len(dbmod.MEMORY_MIGRATIONS) + 3)
    db.close()
    with caplog.at_level(logging.WARNING, logger="nikki.core.db"):
        Database(newer).close()
    assert not (newer.parent / "backups").exists()
    assert "newer than this app" in caplog.text


def test_migration_copy_failure_does_not_block_start(tmp_path, monkeypatch, caplog):
    path = tmp_path / "nikki.db"
    db = Database(path)
    db.ensure_schema("p6r5", ("CREATE TABLE p6 (x INTEGER)",))
    db.close()
    _make_db_with_test_component(path, ("CREATE TABLE p6 (x INTEGER)", "SELECT 1"), monkeypatch)

    def no_space(self, dest):
        raise OSError("disk full")

    monkeypatch.setattr(Database, "backup_to", no_space)
    with caplog.at_level(logging.ERROR, logger="nikki.core.db"):
        Database(path).close()
    assert "Pre-migration database copy failed" in caplog.text


def test_real_installers_pass_validator_and_rules_reject_data_removal():
    for name in ("installer.iss", "installer_slim.iss"):
        text = (ROOT / "packaging" / name).read_text(encoding="utf-8")
        assert validate_inno_script(text, name) == []
        assert '[InstallDelete]\nType: filesandordirs; Name: "{app}\\_internal"' in text.replace("\r\n", "\n")
    base = (ROOT / "packaging" / "installer_slim.iss").read_text(encoding="utf-8")
    assert any("UninstallDelete" in e for e in validate_inno_script(base + '\n[UninstallDelete]\nType: filesandordirs; Name: "{app}\\data"\n'))
    assert any("[InstallDelete] may only clear" in e for e in validate_inno_script(base.replace("{app}\\_internal", "{app}\\data")))
    assert any("per-user" in e for e in validate_inno_script(base.replace("PrivilegesRequired=lowest", "PrivilegesRequired=admin")))


def test_validator_rejects_excludes_that_drop_the_template_or_nested_data():
    base = (ROOT / "packaging" / "installer_slim.iss").read_text(encoding="utf-8")
    wildcard = base.replace('Excludes: ".env,', 'Excludes: ".env,.env.*,')
    assert any("would also drop .env.example" in e for e in validate_inno_script(wildcard))
    unanchored = base.replace("\\data,\\data\\*", "data,data\\*")
    errs = validate_inno_script(unanchored)
    assert any("would also drop _internal\\somepkg\\data\\file.json" in e for e in errs)


def test_inno_exclude_matcher_follows_inno_rules():
    from scripts.build_package import _inno_excludes

    assert _inno_excludes(".env", "_internal\\.env")
    assert not _inno_excludes(".env", ".env.example")
    assert _inno_excludes(".env.*", "_internal\\.env.example")
    assert _inno_excludes("\\data", "data\\nikki.db")
    assert not _inno_excludes("\\data", "_internal\\pkg\\data\\x.json")
    assert _inno_excludes("data", "_internal\\pkg\\data\\x.json")


def test_legacy_install_with_data_beside_exe_keeps_using_it(tmp_path, monkeypatch):
    exe_dir = tmp_path / "Programs" / "Nikki App"
    (exe_dir / "data").mkdir(parents=True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "Nikki.exe"))
    monkeypatch.delenv("NIKKI_WRITABLE_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert config.writable_root() == exe_dir


def test_env_update_keeps_unparseable_lines_comments_and_unknown_keys(tmp_path):
    env = tmp_path / ".env"
    original = "# mine\nNIKKI_OWNER_NAME=prem\nthis line is not key=value\nCUSTOM_THING=1\n\"quoted\nNIKKI_X=old\n"
    env.write_text(original, encoding="utf-8")
    env_file.update_env(env, {"NIKKI_X": "new", "NIKKI_NEW_KEY": "true"})
    text = env.read_text(encoding="utf-8")
    assert text.startswith("# mine\nNIKKI_OWNER_NAME=prem\nthis line is not key=value\nCUSTOM_THING=1\n\"quoted\nNIKKI_X=new\n")
    assert text.rstrip().endswith("NIKKI_NEW_KEY=true")


def test_env_with_byte_order_mark_keeps_its_first_setting(tmp_path):
    env = tmp_path / ".env"
    env.write_bytes("NIKKI_OWNER_NAME=Asha\nNIKKI_THEME=dark\n".encode("utf-8-sig"))
    assert env_file.read_env(env) == {"NIKKI_OWNER_NAME": "Asha", "NIKKI_THEME": "dark"}
    env_file.update_env(env, {"NIKKI_OWNER_NAME": "Ravi"})
    assert env.read_bytes() == b"NIKKI_OWNER_NAME=Ravi\nNIKKI_THEME=dark\n"
    from dotenv import dotenv_values

    env.write_bytes("NIKKI_OWNER_NAME=Asha\n".encode("utf-8-sig"))
    assert dict(dotenv_values(env, encoding="utf-8-sig")) == {"NIKKI_OWNER_NAME": "Asha"}
    assert 'encoding="utf-8-sig"' in (ROOT / "nikki" / "core" / "config.py").read_text(encoding="utf-8")


def test_api_key_on_first_line_of_bom_env_still_moves_to_the_store(tmp_path, monkeypatch):
    from nikki.core import keystore

    env = tmp_path / ".env"
    env.write_bytes("NIKKI_LLM_API_KEY=sk-first-line\nNIKKI_THEME=dark\n".encode("utf-8-sig"))
    stored = {}
    monkeypatch.setattr(keystore, "set_secret", lambda name, value, path=None: stored.setdefault(name, value) or True)
    assert keystore.migrate_env_key(env, tmp_path / "secrets.json") is True
    assert stored == {keystore.API_KEY: "sk-first-line"}
    assert env_file.read_env(env)["NIKKI_LLM_API_KEY"] == ""


def test_first_run_env_starts_from_template(tmp_path):
    template = tmp_path / ".env.example"
    template.write_text("# documented\nNIKKI_OWNER_NAME=Boss\n", encoding="utf-8")
    env = tmp_path / "Some User" / ".env"
    env_file.update_env(env, {"NIKKI_OWNER_NAME": "Asha"}, template)
    assert env.read_text(encoding="utf-8") == "# documented\nNIKKI_OWNER_NAME=Asha\n"
    assert template.read_text(encoding="utf-8").endswith("NIKKI_OWNER_NAME=Boss\n")


def test_deps_check_reports_missing_and_wrong_version_packages(monkeypatch):
    real = importlib.metadata.version

    def fake(name):
        if name.lower() == "psutil":
            raise importlib.metadata.PackageNotFoundError(name)
        if name.lower() == "requests":
            return "0.1"
        return real(name)

    monkeypatch.setattr(importlib.metadata, "version", fake)
    check = deps_check.check_packages()
    assert check.status == deps_check.MISSING
    assert "psutil" in check.detail and "requests 0.1" in check.detail


def _point_config(monkeypatch, root: Path) -> Path:
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "WRITABLE_ROOT", root)
    return data


def test_self_check_is_read_only_and_never_prints_setting_values(tmp_path, monkeypatch):
    root = tmp_path / SPECIAL
    data = _point_config(monkeypatch, root)
    (root / ".env").write_text("NIKKI_LLM_API_KEY=sk-very-secret-value\nbroken line\n", encoding="utf-8")
    db = Database(data / "nikki.db")
    db.close()
    before = _tree_hashes(root)
    out = tmp_path / "report.json"
    assert install_check.cli(["Nikki", "--self-check", "--self-check-out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "sk-very-secret-value" not in text
    report = json.loads(text)
    assert report["ok"] is True
    assert report["env_file"] == {"present": True, "readable": True, "keys": 1, "unparsed_lines": [2]}
    assert all(v["state"] == "current" for v in report["checks"]["database"]["schema"].values())
    assert report["paths"]["has_space"] and report["paths"]["non_ascii"]
    assert isinstance(report["elevated"], bool)
    after = {k: v for k, v in _tree_hashes(root).items() if not k.endswith(("-wal", "-shm"))}
    assert after == before


def test_self_check_fails_on_corrupt_database_or_missing_required_module(tmp_path, monkeypatch):
    data = _point_config(monkeypatch, tmp_path / "root")
    (data / "nikki.db").write_bytes(b"not sqlite" * 100)
    report = install_check.run()
    assert report["ok"] is False and report["checks"]["database"]["ok"] is False
    (data / "nikki.db").unlink()
    monkeypatch.setattr(install_check, "REQUIRED_MODULES", install_check.REQUIRED_MODULES + ("nikki_p6r5_absent_pkg",))
    report = install_check.run()
    assert report["ok"] is False
    assert report["checks"]["required_modules"]["missing"] == ["nikki_p6r5_absent_pkg"]
    assert report["checks"]["database"]["detail"] == "created on first start"


def test_self_check_reports_pending_migration_without_running_it(tmp_path, monkeypatch):
    data = _point_config(monkeypatch, tmp_path / "root")
    db = Database(data / "nikki.db")
    db.set_version(dbmod.REMINDERS_COMPONENT, 1)
    db.close()
    report = install_check.run()
    assert report["checks"]["database"]["schema"]["reminders"]["state"] == "pending"
    conn = sqlite3.connect(data / "nikki.db")
    try:
        assert conn.execute("SELECT version FROM schema_versions WHERE component='reminders'").fetchone()[0] == 1
    finally:
        conn.close()
    assert not (data / "backups").exists()


def test_main_dispatches_headless_install_commands(monkeypatch):
    from nikki import main as nikki_main

    seen = []
    monkeypatch.setattr(install_check, "cli", lambda argv: seen.append(("check", list(argv))) or 0)
    monkeypatch.setattr(updater, "cli", lambda argv: seen.append(("rollback", list(argv))) or 0)
    monkeypatch.setattr(sys, "argv", ["Nikki", "--self-check"])
    assert nikki_main._dispatch_headless_subprocess() == 0
    monkeypatch.setattr(sys, "argv", ["Nikki", "--rollback-update", "--no-launch"])
    assert nikki_main._dispatch_headless_subprocess() == 0
    assert [s[0] for s in seen] == ["check", "rollback"]


@pytest.mark.parametrize("flag", ["--self-check", "--rollback-update"])
def test_root_launcher_never_supervises_headless_install_commands(flag, monkeypatch):
    import importlib.util

    from nikki.core import supervisor

    spec = importlib.util.spec_from_file_location("nikki_root_launcher_p6r5", ROOT / "main.py")
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    asked = []
    monkeypatch.setattr(supervisor, "wanted", lambda: asked.append(True) or True)
    monkeypatch.setattr(supervisor, "run", lambda: pytest.fail("supervisor must not wrap " + flag))
    monkeypatch.setattr(sys, "argv", ["Nikki.exe", flag])
    launcher._supervise_if_wanted()
    assert asked == []


def test_startup_settles_pending_update_and_tells_the_user(tmp_path, monkeypatch):
    from nikki import main as nikki_main
    from nikki.ui import ui_toast

    data = _point_config(monkeypatch, tmp_path / "root")
    assert nikki_main._settle_pending_update() is None
    (data / updater.PENDING_UPDATE_NAME).write_text(
        json.dumps({"from_version": "4.1.1", "to_version": "9.9.9"}), encoding="utf-8")
    real = updater.reconcile_pending_update
    monkeypatch.setattr(updater, "UPDATER_STATE_FILE", data / "updater.json")
    monkeypatch.setattr(updater, "reconcile_pending_update", lambda: real("4.1.1", data))
    posts = []
    monkeypatch.setattr(ui_toast, "post", lambda *a, **k: posts.append(a) or True)
    result = nikki_main._settle_pending_update()
    assert result["status"] == "not_applied"
    assert posts and "didn't finish" in posts[0][0]
