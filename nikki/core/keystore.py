"""Keeps secrets (LLM API key, passphrase, audit HMAC keys, API tokens) out of plaintext .env.

On Windows (`win32`), secrets are encrypted with Windows DPAPI (CryptProtectData),
so they can only be decrypted by the same Windows user on the same machine, and
stored in data/secrets.json.

On macOS and Linux, secrets are stored in the OS credential store via `keyring`
(macOS Keychain / Linux SecretService / KWallet). If `keyring` is unavailable or
only a fail/null backend exists (such as headless Linux or CI), an explicit
warning is emitted and callers fall back safely without writing plaintext
secrets to disk.

main.py calls migrate_env_key() then load_into_environ() once at startup;
nothing here runs at import time."""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import sys
import tempfile
import warnings
from pathlib import Path

from nikki.core.config import DATA_DIR, WRITABLE_ROOT

log = logging.getLogger(__name__)

STORE_PATH = DATA_DIR / "secrets.json"
ENV_PATH = WRITABLE_ROOT / ".env"
API_KEY = "NIKKI_LLM_API_KEY"
PASSPHRASE_KEY = "NIKKI_FALLBACK_PASSPHRASE"
KEYRING_SERVICE = "nikki"


def _warn_unavailable(reason: str) -> None:
    msg = (
        f"Cross-platform keystore unavailable ({reason}); "
        "secrets will not be persisted to an encrypted store."
    )
    log.warning(msg)
    warnings.warn(msg, RuntimeWarning, stacklevel=3)


def _load_keyring():
    """Return a usable `keyring` module on non-Windows, or None with a warning."""
    try:
        import keyring as kr
    except ImportError:
        _warn_unavailable("keyring package is not installed")
        return None

    get_keyring = getattr(kr, "get_keyring", None)
    if callable(get_keyring):
        try:
            backend = get_keyring()
        except Exception as exc:
            _warn_unavailable(f"keyring backend probe failed: {exc}")
            return None
        if backend is None:
            _warn_unavailable("keyring returned no backend")
            return None
        backend_id = f"{type(backend).__module__}.{type(backend).__qualname__}".lower()
        priority = getattr(backend, "priority", 1)
        if "fail" in backend_id or "null" in backend_id or (isinstance(priority, (int, float)) and priority <= 0):
            _warn_unavailable(f"no usable keyring backend ({type(backend).__name__})")
            return None

    if not callable(getattr(kr, "get_password", None)) or not callable(getattr(kr, "set_password", None)):
        _warn_unavailable("keyring module does not implement get_password/set_password")
        return None
    return kr


def active_backend() -> str:
    """Return the active secret-storage backend name: 'dpapi', 'keyring', or 'unavailable'."""
    if sys.platform == "win32":
        return "dpapi"
    return "keyring" if _load_keyring() is not None else "unavailable"


def _crypt(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    call = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _protect(data: bytes) -> bytes:
    return _crypt(data, True)


def _unprotect(data: bytes) -> bytes:
    return _crypt(data, False)


def _read_store(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def set_secret(name: str, value: str, path: Path | None = None) -> bool:
    """Encrypt and store `value`. False (and nothing written) on any failure."""
    if sys.platform != "win32":
        kr = _load_keyring()
        if kr is None:
            return False
        try:
            kr.set_password(KEYRING_SERVICE, name, value)
            return True
        except Exception as exc:
            _warn_unavailable(f"keyring set_password failed: {exc}")
            return False

    path = Path(path or STORE_PATH)
    try:
        store = _read_store(path)
        store[name] = base64.b64encode(_protect(value.encode("utf-8"))).decode("ascii")
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(store, f)
        os.replace(tmp, path)
        return True
    except (OSError, ValueError):
        return False


def get_secret(name: str, path: Path | None = None) -> str | None:
    if sys.platform != "win32":
        kr = _load_keyring()
        if kr is None:
            return None
        try:
            value = kr.get_password(KEYRING_SERVICE, name)
        except Exception as exc:
            _warn_unavailable(f"keyring get_password failed: {exc}")
            return None
        return value if isinstance(value, str) else None

    encoded = _read_store(Path(path or STORE_PATH)).get(name)
    if not isinstance(encoded, str):
        return None
    try:
        return _unprotect(base64.b64decode(encoded)).decode("utf-8")
    except (OSError, ValueError):
        return None


def load_into_environ(
    path: Path | None = None,
    names: tuple[str, ...] = (API_KEY, PASSPHRASE_KEY),
) -> None:
    """Fill each unset variable from the store. An empty value counts as unset
    (dotenv sets the blank `KEY=` line the migration leaves behind)."""
    for name in names:
        if not os.environ.get(name, "").strip():
            value = get_secret(name, path)
            if value:
                os.environ[name] = value


def migrate_env_key(env_path: Path | None = None, path: Path | None = None, name: str = API_KEY) -> bool:
    """Move a plaintext key out of .env into the store. The .env line is
    blanked only after the encrypted copy was written, so a failure leaves
    the key exactly where it was."""
    from nikki.core.env_file import read_env, update_env

    env_path = Path(env_path or ENV_PATH)
    value = read_env(env_path).get(name)
    if not value or not set_secret(name, value, path):
        return False
    update_env(env_path, {name: ""})
    return True
