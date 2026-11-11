"""The LLM key lives encrypted in data/secrets.json, not in the plaintext .env.
These run real Windows DPAPI against tmp_path (never the user's data dir)."""
import os
import sys

import pytest

from nikki.core import keystore
from nikki.core.env_file import read_env

needs_dpapi = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")

KEY = "sk-secret-123"


@needs_dpapi
def test_round_trip_and_nothing_readable_on_disk(tmp_path):
    store = tmp_path / "secrets.json"
    assert keystore.set_secret("NIKKI_LLM_API_KEY", KEY, store)
    assert keystore.get_secret("NIKKI_LLM_API_KEY", store) == KEY
    assert KEY not in store.read_text(encoding="utf-8")


@needs_dpapi
def test_unknown_missing_and_corrupt_stores_read_as_none(tmp_path):
    store = tmp_path / "secrets.json"
    assert keystore.get_secret("NIKKI_LLM_API_KEY", store) is None  # no file
    store.write_text("{not json", encoding="utf-8")
    assert keystore.get_secret("NIKKI_LLM_API_KEY", store) is None
    store.write_text('{"NIKKI_LLM_API_KEY": "!!not-base64-dpapi!!"}', encoding="utf-8")
    assert keystore.get_secret("NIKKI_LLM_API_KEY", store) is None


def test_a_failed_encryption_writes_nothing(tmp_path, monkeypatch):
    def boom(_data):
        raise OSError("no DPAPI")

    monkeypatch.setattr(keystore, "_protect", boom)
    store = tmp_path / "secrets.json"
    assert keystore.set_secret("NIKKI_LLM_API_KEY", KEY, store) is False
    assert not store.exists()


@needs_dpapi
def test_load_into_environ_fills_only_unset_variables(tmp_path, monkeypatch):
    store = tmp_path / "secrets.json"
    keystore.set_secret("NIKKI_LLM_API_KEY", KEY, store)

    monkeypatch.setenv("NIKKI_LLM_API_KEY", "")  # the blank line a migration leaves behind
    keystore.load_into_environ(store)
    assert os.environ["NIKKI_LLM_API_KEY"] == KEY

    monkeypatch.setenv("NIKKI_LLM_API_KEY", "from-the-environment")  # an explicit value wins
    keystore.load_into_environ(store)
    assert os.environ["NIKKI_LLM_API_KEY"] == "from-the-environment"


@needs_dpapi
def test_migration_moves_the_key_and_blanks_the_env_line(tmp_path):
    env, store = tmp_path / ".env", tmp_path / "secrets.json"
    env.write_text(f"# keep me\nNIKKI_OWNER_NAME=Giri\nNIKKI_LLM_API_KEY={KEY}\n", encoding="utf-8")

    assert keystore.migrate_env_key(env, store) is True

    text = env.read_text(encoding="utf-8")
    assert KEY not in text and "# keep me" in text and read_env(env)["NIKKI_OWNER_NAME"] == "Giri"
    assert keystore.get_secret("NIKKI_LLM_API_KEY", store) == KEY
    assert keystore.migrate_env_key(env, store) is False  # nothing left to move


def test_a_failed_migration_leaves_the_key_in_env(tmp_path, monkeypatch):
    monkeypatch.setattr(keystore, "_protect", lambda _d: (_ for _ in ()).throw(OSError("no DPAPI")))
    env = tmp_path / ".env"
    env.write_text(f"NIKKI_LLM_API_KEY={KEY}\n", encoding="utf-8")

    assert keystore.migrate_env_key(env, tmp_path / "secrets.json") is False
    assert read_env(env)["NIKKI_LLM_API_KEY"] == KEY
