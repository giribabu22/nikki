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


REDACTED_SENSITIVE = "[redacted]"
_SENSITIVE_NOUN = (
    r"(?:pass\s*word|passwd|passcode|pass\s*phrase|pin(?:\s*(?:code|number))?|"
    r"cvv2?|cvc2?|security\s+code|otp|one[\s-]*time\s+(?:pass\s*word|code|pin)|"
    r"verification\s+code|login\s+code|"
    r"(?:credit|debit|bank|atm)?\s*card\s+(?:number|no\.?)|"
    r"(?:bank\s+)?account\s+(?:number|no\.?)|routing\s+number|iban|sort\s+code|"
    r"aadhaar(?:\s+number)?|ssn|social\s+security\s+number|net\s*banking\s+(?:id|password))"
)
_SENSITIVE_PHRASE_RE = re.compile(
    rf"(?i)(\b{_SENSITIVE_NOUN}\b(?:\s+(?:for|of|to|on)\s+[\w.@-]+(?:\s+[\w.@-]+)?)?"
    r"\s*(?:is|are|was|=|:|-|will\s+be|would\s+be)\s*)"
    r"(?!(?:not|wrong|incorrect|correct|right|weak|strong|expired|too|the|a|an|same|different|changed|"
    r"working|invalid|missing|saved|required|needed|empty|blank|reset|locked|stored|forgotten|what|where"
    r")\b|\[redacted\])"
    r"([\"'“‘][^\"'”’\n]{1,80}[\"'”’]|[^\s,;\"'”’]+(?:\s+\d[\d\s-]{2,}\d)?)"
)
_CARD_CANDIDATE_RE = re.compile(r"(?<![\d.])([3-6]\d{2,3}(?:[ -]?\d{2,4}){2,5})(?![\d.])")
_CVV_RE = re.compile(r"(?i)\b(cvv2?|cvc2?)\s*[:#]?\s*(\d{3,4})\b")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _card_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for match in _CARD_CANDIDATE_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group(1))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            spans.append(match.span(1))
    return spans


def sensitive_kind(text: str) -> str | None:
    """Name the kind of credential or payment detail in `text`, or None."""
    value = str(text or "")
    if _card_spans(value):
        return "card number"
    match = _SENSITIVE_PHRASE_RE.search(value) or _CVV_RE.search(value)
    if not match:
        return None
    noun = match.group(1).lower()
    if "card" in noun or "cvv" in noun or "cvc" in noun or "security code" in noun:
        return "card detail"
    if "account" in noun or "routing" in noun or "iban" in noun or "sort code" in noun:
        return "bank account number"
    if "aadhaar" in noun or "ssn" in noun or "social security" in noun:
        return "ID number"
    if "otp" in noun or "one" in noun or "verification" in noun or "login code" in noun:
        return "one-time code"
    if "pin" in noun:
        return "PIN"
    return "password"


def redact_sensitive(text: str) -> str:
    """Mask spoken credentials, PINs, one-time codes and card or account numbers."""
    out = str(text or "")
    spans = _card_spans(out)
    for start, end in reversed(spans):
        out = out[:start] + REDACTED_SENSITIVE + out[end:]
    out = _CVV_RE.sub(lambda m: f"{m.group(1)} {REDACTED_SENSITIVE}", out)
    return _SENSITIVE_PHRASE_RE.sub(lambda m: f"{m.group(1)}{REDACTED_SENSITIVE}", out)


def redact_sensitive_values(value):
    if isinstance(value, str):
        return redact_sensitive(value)
    if isinstance(value, dict):
        return {
            k: (REDACTED_SENSITIVE if isinstance(v, str) and v and is_secret_name(str(k)) else redact_sensitive_values(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact_sensitive_values(v) for v in value]
    return value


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
