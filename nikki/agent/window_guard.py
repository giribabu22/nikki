"""Read-only sensitive-window pre-flight guard for desktop agent actions."""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Optional

from nikki.automation import ui_policy
from nikki.perception import win32_windows

_PASSWORD_MANAGER_STEMS = frozenset({
    "1password",
    "bitwarden",
    "keepass",
    "keepassxc",
    "lastpass",
    "dashlane",
    "enpass",
    "nordpass",
    "roboform",
    "protonpass",
    "keeper",
    "keypass",
})
_ADMIN_BLOCKED_STEMS = frozenset({"taskmgr", "regedit", "mmc", "secpol", "gpedit"})
_PROTECTED_CLASSES = frozenset({"Credential Dialog Xaml Host"})

_SYSTEM_TITLE_RE = re.compile(
    r"\b(?:user account control|windows security|windows default lock screen|credential manager)\b",
    re.IGNORECASE,
)
_PASSWORD_TITLE_RE = re.compile(
    r"\b(?:1password|bitwarden|keepass(?:xc)?|lastpass|dashlane|enpass|nordpass|proton\s*pass|keeper\s*(?:vault|security)|password\s*manager)\b",
    re.IGNORECASE,
)
_PRIVATE_TITLE_RE = re.compile(
    r"\b(?:inprivate|incognito|private browsing|private window|tor browser)\b",
    re.IGNORECASE,
)
_BROWSER_PRIVATE_MARKER_RE = re.compile(
    r"(?:\(\s*private\s*\)|\[\s*private\s*\]|[-–—]\s*private\b|\bprivate\s*[-–—]\s*(?:brave|opera)\b)",
    re.IGNORECASE,
)
_BROWSER_STEMS = frozenset({
    "chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "dia", "zen", "chromium", "tor",
})
_SECRET_FILE_RE = re.compile(
    r"(?:(?<![a-z0-9_])\.env(?:\.[a-z0-9_-]+)?(?![a-z0-9_])|"
    r"\b(?:secrets?\.(?:json|ya?ml|toml|txt)|credentials(?:\.json)?|id_rsa|id_ed25519)\b|"
    r"\.(?:pem|key|pfx|p12)\b)",
    re.IGNORECASE,
)
_BANK_AUTH_RE = re.compile(
    r"\b(?:bank(?:ing)?|netbanking|chase|wells\s*fargo|citibank|hdfc|icici|sbi|kotak|paypal|"
    r"sign[\s-]?in|log[\s-]?in|two[\s-]?factor|2fa|authenticator|verification code|"
    r"one[\s-]?time password|otp|password reset|checkout|credit card)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SensitiveStatus:
    sensitive: bool
    category: str = ""
    app: str = ""
    reason: str = ""
    blocked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _field(win: Any, key: str, default: Any = "") -> Any:
    if isinstance(win, Mapping):
        return win.get(key, default)
    return getattr(win, key, default)


def _app_name(win: Any, stem: str, title: str) -> str:
    if stem:
        friendly = ui_policy.FRIENDLY_NAMES.get(stem)
        if friendly:
            return friendly
        return stem
    return str(title or "").strip()[:40]


def classify_window(win: Any, *, block_private: bool = False) -> SensitiveStatus:
    """Classify a window (WindowInfo, mapping, or None) for sensitive content or blocked state."""
    if win is None:
        return SensitiveStatus(sensitive=False)

    title = str(_field(win, "title", "") or "").strip()
    process = str(_field(win, "process", "") or _field(win, "process_name", "") or "").strip()
    stem = process.lower().removesuffix(".exe").strip()
    cls = str(_field(win, "class_name", "") or "").strip()
    pid = _field(win, "pid", None)
    app = _app_name(win, stem, title)

    if pid is not None and pid == os.getpid():
        return SensitiveStatus(sensitive=False, category="self", app="Nikki", reason="", blocked=False)

    if stem in ui_policy.BLOCKED_PROCESSES or cls in _PROTECTED_CLASSES or _SYSTEM_TITLE_RE.search(title):
        return SensitiveStatus(
            sensitive=True,
            category="blocked_process",
            app=app or "Windows Security",
            reason="Protected Windows security or lock screen is in the foreground.",
            blocked=True,
        )

    if stem in _ADMIN_BLOCKED_STEMS:
        return SensitiveStatus(
            sensitive=True,
            category="system_admin",
            app=app or stem,
            reason=f"Protected administrative tool ({app or stem}) is in the foreground.",
            blocked=True,
        )

    if stem in _PASSWORD_MANAGER_STEMS or _PASSWORD_TITLE_RE.search(title):
        return SensitiveStatus(
            sensitive=True,
            category="password_manager",
            app=app or "Password Manager",
            reason="A password manager window is in the foreground.",
            blocked=True,
        )

    is_private = (
        stem == "tor"
        or bool(_PRIVATE_TITLE_RE.search(title))
        or (stem in _BROWSER_STEMS and bool(_BROWSER_PRIVATE_MARKER_RE.search(title)))
    )
    if is_private:
        return SensitiveStatus(
            sensitive=True,
            category="private_browsing",
            app=app or "Private Browser",
            reason="A private or incognito browser window is in the foreground.",
            blocked=bool(block_private),
        )

    if _SECRET_FILE_RE.search(title):
        return SensitiveStatus(
            sensitive=True,
            category="secret_editor",
            app=app or "Editor",
            reason="An environment or secrets file appears to be open in the foreground.",
            blocked=False,
        )

    if _BANK_AUTH_RE.search(title):
        return SensitiveStatus(
            sensitive=True,
            category="banking_auth",
            app=app or "Window",
            reason="A banking, payment, or authentication window appears to be in the foreground.",
            blocked=False,
        )

    return SensitiveStatus(sensitive=False, category="", app=app, reason="", blocked=False)


def foreground_window() -> Optional[win32_windows.WindowInfo]:
    """Return WindowInfo for the current OS foreground window, or None if unavailable."""
    try:
        import win32gui
    except ImportError:
        return None
    try:
        hwnd = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        return None
    if not hwnd:
        return None
    return win32_windows.window_info(hwnd)


def is_uia_browser_blocked(win: Any) -> SensitiveStatus:
    """Classify a window for UIA browser tab ops, hard-blocking private browsing too."""
    return classify_window(win, block_private=True)


def inspect_target_window(target: Any, *, block_private: bool = False) -> SensitiveStatus:
    """Inspect a target window (mapping, WindowInfo, hwnd int, or title/process string)."""
    if target is None or target == "":
        return classify_window(None, block_private=block_private)
    if isinstance(target, Mapping) or hasattr(target, "title"):
        return classify_window(target, block_private=block_private)
    raw = str(target).strip()
    if not raw:
        return classify_window(None, block_private=block_private)
    text_status = classify_window({"title": raw, "process": raw}, block_private=block_private)
    if text_status.blocked:
        return text_status
    if raw.isdigit():
        info = win32_windows.window_info(int(raw))
        if info is not None:
            return classify_window(info, block_private=block_private)
        return text_status
    needle = raw.lower()
    for info in win32_windows.list_windows(include_minimized=True):
        hay = f"{info.title} {info.process}".lower()
        if needle in hay:
            return classify_window(info, block_private=block_private)
    return text_status


def inspect_foreground(*, block_private: bool = False) -> SensitiveStatus:
    """Inspect the active foreground window and return its SensitiveStatus."""
    return classify_window(foreground_window(), block_private=block_private)
