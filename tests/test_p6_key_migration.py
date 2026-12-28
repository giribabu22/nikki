"""Phase 6 F: the .env API key moving into the encrypted store, across upgrade and rollback."""
from __future__ import annotations

import json
import logging
import os
import stat
import sys

import pytest

from nikki.core import keystore, updater

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI store is Windows only")

KEY = "sk-SYNTHETICp6Fkey0123456789abcdefABCDEF"
PASS = "synthetic-passphrase-p6F-42"


def _env(tmp_path, body):
    path = tmp_path / ".env"
    path.write_bytes(body.encode("utf-8"))
    return path


def _assert_no_secret(text):
    for secret in (KEY, PASS, KEY[:16]):
        assert secret not in text


def test_migration_encrypts_blanks_only_that_line_and_logs_no_secret(tmp_path, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    body = "# keep me\nNIKKI_OWNER_NAME=prem\nNIKKI_LLM_API_KEY=" + KEY + "\nNIKKI_FALLBACK_PASSPHRASE=" + PASS + "\nNIKKI_MIC=\n"
    env = _env(tmp_path, body)
    store = tmp_path / "data" / "secrets.json"
    assert keystore.migrate_env_key(env, store) is True
    assert keystore.migrate_env_key(env, store, name=keystore.PASSPHRASE_KEY) is True
    raw = store.read_text(encoding="utf-8")
    _assert_no_secret(raw)
    assert set(json.loads(raw)) == {keystore.API_KEY, keystore.PASSPHRASE_KEY}
    lines = env.read_text(encoding="utf-8").splitlines()
    assert lines == ["# keep me", "NIKKI_OWNER_NAME=prem", "NIKKI_LLM_API_KEY=", "NIKKI_FALLBACK_PASSPHRASE=", "NIKKI_MIC="]
    assert keystore.get_secret(keystore.API_KEY, store) == KEY
    assert keystore.get_secret(keystore.PASSPHRASE_KEY, store) == PASS
    assert keystore.migrate_env_key(env, store) is False
    out = capsys.readouterr()
    _assert_no_secret(caplog.text + out.out + out.err)
    assert "Moved NIKKI_LLM_API_KEY" in caplog.text


def test_load_into_environ_fills_blank_env_line(tmp_path, monkeypatch):
    store = tmp_path / "secrets.json"
    assert keystore.set_secret(keystore.API_KEY, KEY, store)
    monkeypatch.setenv(keystore.API_KEY, "")
    keystore.load_into_environ(store, names=(keystore.API_KEY,))
    assert os.environ[keystore.API_KEY] == KEY


def test_read_only_env_does_not_stop_startup_and_keeps_the_key(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    env = _env(tmp_path, "NIKKI_LLM_API_KEY=" + KEY + "\n")
    store = tmp_path / "secrets.json"
    os.chmod(env, stat.S_IREAD)
    try:
        assert keystore.migrate_env_key(env, store) is False
        assert KEY in env.read_text(encoding="utf-8")
        assert keystore.get_secret(keystore.API_KEY, store) == KEY
    finally:
        os.chmod(env, stat.S_IREAD | stat.S_IWRITE)
    assert "could not be updated" in caplog.text
    _assert_no_secret(caplog.text)


def test_store_write_failure_leaves_env_untouched(tmp_path, monkeypatch):
    env = _env(tmp_path, "NIKKI_LLM_API_KEY=" + KEY + "\n")
    before = env.read_bytes()
    monkeypatch.setattr(keystore, "set_secret", lambda *a, **k: False)
    assert keystore.migrate_env_key(env, tmp_path / "secrets.json") is False
    assert env.read_bytes() == before


def test_newer_plaintext_key_replaces_the_stored_one(tmp_path):
    store = tmp_path / "secrets.json"
    assert keystore.set_secret(keystore.API_KEY, "sk-OLDsyntheticKEY000000000000", store)
    env = _env(tmp_path, "NIKKI_LLM_API_KEY=" + KEY + "\n")
    assert keystore.migrate_env_key(env, store) is True
    assert keystore.get_secret(keystore.API_KEY, store) == KEY


def test_key_survives_update_backup_and_rollback(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "profile.json").write_text('{"name": "x"}', encoding="utf-8")
    env = _env(tmp_path, "NIKKI_OWNER_NAME=prem\nNIKKI_LLM_API_KEY=" + KEY + "\n")
    store = data / "secrets.json"
    assert keystore.migrate_env_key(env, store) is True
    env_after_migration = env.read_bytes()
    store_after_migration = store.read_bytes()

    backup = updater.backup_user_data(data, tmp_path / "backups", app_version="4.1.2")
    names = {p.name for p in backup.rglob("*") if p.is_file()}
    assert "secrets.json" not in names
    for p in backup.rglob("*"):
        if p.is_file():
            _assert_no_secret(p.read_bytes().decode("utf-8", "replace"))

    (data / "profile.json").write_text('{"name": "newer"}', encoding="utf-8")
    result = updater.rollback_user_data(backup, data)
    assert "profile.json" in result["restored"]
    assert "secrets.json" not in result["restored"]
    assert store.read_bytes() == store_after_migration
    assert env.read_bytes() == env_after_migration
    assert keystore.get_secret(keystore.API_KEY, store) == KEY


def test_migrate_all_env_secrets_moves_custom_password_and_restores_to_environ(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    blog_pw = "synthetic-blog-secret-98765"
    env = _env(
        tmp_path,
        f"NIKKI_OWNER_NAME=prem\nNIKKI_BLOG_EMAIL=user@example.com\nNIKKI_BLOG_PASSWORD={blog_pw}\nNIKKI_LLM_API_KEY={KEY}\n",
    )
    store = tmp_path / "data" / "secrets.json"
    migrated = keystore.migrate_all_env_secrets(env, store)
    assert set(migrated) == {"NIKKI_BLOG_PASSWORD", keystore.API_KEY}
    raw_store = store.read_text(encoding="utf-8")
    assert blog_pw not in raw_store
    assert KEY not in raw_store
    assert blog_pw not in caplog.text
    lines = env.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "NIKKI_OWNER_NAME=prem",
        "NIKKI_BLOG_EMAIL=user@example.com",
        "NIKKI_BLOG_PASSWORD=",
        "NIKKI_LLM_API_KEY=",
    ]
    monkeypatch.setenv("NIKKI_BLOG_PASSWORD", "")
    monkeypatch.setenv(keystore.API_KEY, "")
    keystore.load_into_environ(store)
    assert os.environ["NIKKI_BLOG_PASSWORD"] == blog_pw
    assert os.environ[keystore.API_KEY] == KEY


def test_migration_message_is_recorded_in_default_app_log(tmp_path):
    """app_log defaults to WARNING; keystore migration must record the moved key name (never value)."""
    import logging
    from nikki.core import app_log

    log_file = tmp_path / "nikki.log"
    root_logger = logging.getLogger("nikki")
    prev_handlers = list(root_logger.handlers)
    prev_level = root_logger.level
    for h in prev_handlers:
        root_logger.removeHandler(h)
    try:
        app_log.setup(log_file)
        env = _env(tmp_path, "NIKKI_LLM_API_KEY=" + KEY + "\n")
        store = tmp_path / "data" / "secrets.json"
        assert keystore.migrate_env_key(env, store) is True
        for h in root_logger.handlers:
            h.flush()
        text = log_file.read_text(encoding="utf-8")
        assert "Moved NIKKI_LLM_API_KEY" in text
        _assert_no_secret(text)
    finally:
        for h in list(root_logger.handlers):
            if h not in prev_handlers:
                root_logger.removeHandler(h)
                h.close()
        for h in prev_handlers:
            root_logger.addHandler(h)
        root_logger.setLevel(prev_level)
