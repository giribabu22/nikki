"""Keeps the LLM API key out of the plaintext .env.

The key is encrypted with Windows DPAPI (CryptProtectData), so it can only be
decrypted by the same Windows user on the same machine, and stored in
data/secrets.json. No extra package: DPAPI is a system call. Where DPAPI isn't
available (or a call fails) every function reports failure and the caller
keeps using .env exactly as before.

main.py calls migrate_env_key() then load_into_environ() once at startup;
nothing here runs at import time."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
import tempfile
from pathlib import Path

from nikki.core.config import DATA_DIR, WRITABLE_ROOT

STORE_PATH = DATA_DIR / "secrets.json"
ENV_PATH = WRITABLE_ROOT / ".env"
API_KEY = "NIKKI_LLM_API_KEY"
PASSPHRASE_KEY = "NIKKI_FALLBACK_PASSPHRASE"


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
