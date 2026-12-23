"""Recognise secret environment variables and scrub their current values from text."""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

KNOWN_SECRET_NAMES = frozenset({"NIKKI_LLM_API_KEY", "NIKKI_FALLBACK_PASSPHRASE"})
_NOT_SECRET = frozenset({"SSH_AUTH_SOCK"})
_SECRET_PARTS = frozenset({
    "KEY", "KEYS", "APIKEY", "TOKEN", "TOKENS", "SECRET", "SECRETS", "PASSWORD", "PASSWORDS",
    "PASSWD", "PASS", "PASSPHRASE", "CREDENTIAL", "CREDENTIALS", "CREDS", "AUTH", "COOKIE", "PAT",
})
_SECRET_ENDINGS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSPHRASE")
_NAME_SPLIT = re.compile(r"[^A-Z0-9]+")
MIN_VALUE_CHARS = 8
REDACTED = "[REDACTED_SECRET]"

_URL_CRED_RE = re.compile(
    r"([a-z][a-z0-9+.-]{1,15}://[^:/@\s\"'<>]+:)([^@\s\"'<>]+)(@)",
    re.IGNORECASE,
)
_AUTH_HEADER_RE = re.compile(
    r"(?i)(\bauthorization\s*[:=]\s*(?:bearer|basic|token)\s+)([^\s\"'`,;]{6,})"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+([a-z0-9_.~+/-]{8,}=*)")
_TOKEN_PREFIX_RE = re.compile(
    r"\b("
    r"sk-(?:proj-|ant-api\d*-)?[A-Za-z0-9_-]{12,}|"
    r"gh[pousr]_[A-Za-z0-9_]{16,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|"
    r"AIza[0-9A-Za-z_-]{20,}|"
    r"AKIA[0-9A-Z]{16}"
    r")\b"
)
_KV_SECRET_RE = re.compile(
    r"(?i)(\b(?:[a-z0-9_]*?(?:api[_-]?key|apikey|token|secret|password|passwd|passphrase|"
    r"credential|private[_-]?key|access[_-]?key|auth[_-]?token|cookie|pat))[\"']?\s*[:=]\s*[\"']?)"
    r"([A-Za-z0-9_.~+/=-]{6,})"
)
_PS_ENV_TABLE_RE = re.compile(
    r"(?im)^(\s*(?:NIKKI_LLM_API_KEY|NIKKI_FALLBACK_PASSPHRASE|"
    r"[A-Z0-9_]+_(?:KEY|TOKEN|SECRET|PASSWORD|PASSPHRASE))\s{2,})([^\s\r\n].*)$"
)


def is_secret_name(name: str) -> bool:
    upper = str(name).upper()
    if upper in KNOWN_SECRET_NAMES:
        return True
    if upper in _NOT_SECRET:
        return False
    parts = {p for p in _NAME_SPLIT.split(upper) if p}
    return bool(parts & _SECRET_PARTS) or upper.endswith(_SECRET_ENDINGS)


def secret_values(environ: Mapping[str, str] | None = None) -> list[str]:
    env = os.environ if environ is None else environ
    found = {str(v).strip() for k, v in env.items() if is_secret_name(k)}
    return sorted((v for v in found if len(v) >= MIN_VALUE_CHARS), key=len, reverse=True)


def redact_values(text: str, environ: Mapping[str, str] | None = None) -> str:
    out = str(text)
    for value in secret_values(environ):
        out = out.replace(value, REDACTED)
    return out


def redact_text(text: str, environ: Mapping[str, str] | None = None) -> str:
    """Scrub known secret env values and common secret patterns from text."""
    out = redact_values(text, environ)
    out = _URL_CRED_RE.sub(rf"\1{REDACTED}\3", out)
    out = _AUTH_HEADER_RE.sub(rf"\1{REDACTED}", out)
    out = _BEARER_RE.sub(lambda m: f"{m.group(1)} {REDACTED}", out)
    out = _TOKEN_PREFIX_RE.sub(REDACTED, out)
    out = _KV_SECRET_RE.sub(rf"\1{REDACTED}", out)
    out = _PS_ENV_TABLE_RE.sub(rf"\1{REDACTED}", out)
    return out


def redact_data(value: Any, environ: Mapping[str, str] | None = None) -> Any:
    """Recursively redact secrets in nested dicts, lists, tuples, strings, and exceptions."""
    if isinstance(value, str):
        return redact_text(value, environ)
    if isinstance(value, BaseException):
        return redact_text(str(value), environ)
    if isinstance(value, Mapping):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            if isinstance(k, str) and is_secret_name(k):
                out[k] = REDACTED if v not in (None, "") else v
            else:
                out[k] = redact_data(v, environ)
        return out
    if isinstance(value, list):
        return [redact_data(v, environ) for v in value]
    if isinstance(value, tuple):
        return tuple(redact_data(v, environ) for v in value)
    return value


def redact_exception(exc: BaseException, environ: Mapping[str, str] | None = None) -> str:
    """Format an exception as '<Type>: <redacted message>' without leaking secrets."""
    return redact_text(f"{type(exc).__name__}: {exc}", environ)
