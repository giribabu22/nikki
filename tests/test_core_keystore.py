"""Cross-platform keystore tests covering Windows DPAPI, macOS/Linux keyring,
and explicit-warning safe fallbacks for headless Linux/CI."""
from __future__ import annotations

import builtins
import logging
import sys
import types
import warnings

import pytest

from nikki.api import auth
from nikki.agent import store as agent_store
from nikki.core import audit, keystore
from nikki.core.env_file import read_env


class _FakeKeyringBackend:
    priority = 5


class _FakeKeyringModule(types.ModuleType):
    def __init__(self, backend=None):
        super().__init__("keyring")
        self._data: dict[tuple[str, str], str] = {}
        self._backend = backend if backend is not None else _FakeKeyringBackend()

    def get_keyring(self):
        return self._backend

    def set_password(self, service: str, username: str, password: str) -> None:
        self._data[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self._data.get((service, username))


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_win32_uses_dpapi_primary(tmp_path):
    assert keystore.active_backend() == "dpapi"
    store = tmp_path / "secrets.json"
    assert keystore.set_secret("NIKKI_LLM_API_KEY", "sk-win-secret", store) is True
    assert keystore.get_secret("NIKKI_LLM_API_KEY", store) == "sk-win-secret"
    assert "sk-win-secret" not in store.read_text(encoding="utf-8")


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_non_windows_uses_keyring_for_secrets_and_migration(tmp_path, monkeypatch, platform):
    fake_kr = _FakeKeyringModule()
    monkeypatch.setattr(keystore.sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "keyring", fake_kr)

    assert keystore.active_backend() == "keyring"

    store = tmp_path / "secrets.json"
    env = tmp_path / ".env"
    env.write_text("NIKKI_OWNER_NAME=Giri\nNIKKI_LLM_API_KEY=sk-cross-platform\n", encoding="utf-8")

    assert keystore.migrate_env_key(env, store) is True
    assert not store.exists()
    assert fake_kr.get_password(keystore.KEYRING_SERVICE, keystore.API_KEY) == "sk-cross-platform"
    assert read_env(env)["NIKKI_LLM_API_KEY"] == ""

    monkeypatch.setenv(keystore.API_KEY, "")
    keystore.load_into_environ(store)
    assert keystore.os.environ[keystore.API_KEY] == "sk-cross-platform"

    monkeypatch.setenv(keystore.API_KEY, "explicit-override")
    keystore.load_into_environ(store)
    assert keystore.os.environ[keystore.API_KEY] == "explicit-override"


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_non_windows_keyring_persists_hmac_keys_and_api_token(monkeypatch, platform):
    fake_kr = _FakeKeyringModule()
    monkeypatch.setattr(keystore.sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "keyring", fake_kr)

    audit_key_1 = audit.load_key()
    audit_key_2 = audit.load_key()
    assert len(audit_key_1) == 32
    assert audit_key_1 == audit_key_2

    agent_key_1 = agent_store.load_hmac_key()
    agent_key_2 = agent_store.load_hmac_key()
    assert len(agent_key_1) == 32
    assert agent_key_1 == agent_key_2
    assert audit_key_1 != agent_key_1

    tok_1 = auth.load_or_create_token()
    tok_2 = auth.load_or_create_token()
    assert tok_1 and tok_1 == tok_2


def test_headless_linux_missing_keyring_warns_and_falls_back_safely(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(keystore.sys, "platform", "linux")
    monkeypatch.delitem(sys.modules, "keyring", raising=False)
    real_import = builtins.__import__

    def _no_keyring(name, *args, **kwargs):
        if name == "keyring":
            raise ImportError("No module named 'keyring'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_keyring)

    store = tmp_path / "secrets.json"
    env = tmp_path / ".env"
    env.write_text("NIKKI_LLM_API_KEY=sk-stay-in-env\n", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="nikki.core.keystore"):
        with pytest.warns(RuntimeWarning, match="Cross-platform keystore unavailable"):
            assert keystore.active_backend() == "unavailable"
        with pytest.warns(RuntimeWarning, match="keyring package is not installed"):
            assert keystore.set_secret(keystore.API_KEY, "sk-stay-in-env", store) is False
        with pytest.warns(RuntimeWarning, match="keyring package is not installed"):
            assert keystore.get_secret(keystore.API_KEY, store) is None
        with pytest.warns(RuntimeWarning):
            assert keystore.migrate_env_key(env, store) is False

    assert any("Cross-platform keystore unavailable" in rec.message for rec in caplog.records)
    assert not store.exists()
    assert read_env(env)["NIKKI_LLM_API_KEY"] == "sk-stay-in-env"


def test_headless_linux_fail_backend_warns_and_refuses_plaintext(tmp_path, monkeypatch, caplog):
    class FailKeyring:
        priority = 0

    FailKeyring.__module__ = "keyring.backends.fail"
    fake_kr = _FakeKeyringModule(backend=FailKeyring())
    monkeypatch.setattr(keystore.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "keyring", fake_kr)

    store = tmp_path / "secrets.json"
    with caplog.at_level(logging.WARNING, logger="nikki.core.keystore"):
        with pytest.warns(RuntimeWarning, match="no usable keyring backend"):
            assert keystore.active_backend() == "unavailable"
        with pytest.warns(RuntimeWarning, match="no usable keyring backend"):
            assert keystore.set_secret("audit_hmac_key", "ab" * 32, store) is False
        with pytest.warns(RuntimeWarning, match="no usable keyring backend"):
            assert keystore.get_secret("audit_hmac_key", store) is None

    assert not store.exists()
    assert any("no usable keyring backend" in rec.message for rec in caplog.records)


def test_runtime_keyring_error_warns_and_allows_ephemeral_hmac_fallback(monkeypatch):
    class BrokenKeyringModule(_FakeKeyringModule):
        def set_password(self, service: str, username: str, password: str) -> None:
            raise RuntimeError("D-Bus session not available")

        def get_password(self, service: str, username: str) -> str | None:
            raise RuntimeError("D-Bus session not available")

    monkeypatch.setattr(keystore.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "keyring", BrokenKeyringModule())

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert keystore.set_secret("audit_hmac_key", "00" * 32) is False
        assert keystore.get_secret("audit_hmac_key") is None
        fallback_audit_key = audit.load_key()
        fallback_agent_key = agent_store.load_hmac_key()

    assert len(fallback_audit_key) == 32
    assert len(fallback_agent_key) == 32
    assert any("D-Bus session not available" in str(w.message) for w in caught)
