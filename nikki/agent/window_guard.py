"""Read-only sensitive-window pre-flight guard for desktop agent actions."""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, replace
from typing import Any, Iterable, Mapping, Optional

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


_WINDOW_FIELDS = ("title", "process", "process_name", "class_name")
_ACTIVE_WINDOW_NAMES = frozenset({"window", "this window", "current window", "the window", "active window"})
UNVERIFIED = "unverified"
NOT_FOUND = "not_found"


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


def _text(win: Any, key: str) -> str:
    value = _field(win, key, "")
    return value.strip() if isinstance(value, str) else ""


def _describes_window(target: Any) -> bool:
    if isinstance(target, (str, bytes, bytearray, int, float)):
        return False
    return any(_text(target, key) for key in _WINDOW_FIELDS)


def unverified() -> SensitiveStatus:
    return SensitiveStatus(
        sensitive=True,
        category=UNVERIFIED,
        reason="I couldn't check what that window is, so I won't touch it.",
        blocked=True,
    )


def _app_name(stem: str) -> str:
    return ui_policy.FRIENDLY_NAMES.get(stem) or stem


def classify_window(win: Any, *, block_private: bool = False) -> SensitiveStatus:
    """Classify a window (WindowInfo, mapping, or None) for sensitive content or blocked state."""
    if win is None:
        return SensitiveStatus(sensitive=False)
    if not _describes_window(win):
        return unverified()

    title = _text(win, "title")
    process = _text(win, "process") or _text(win, "process_name")
    stem = process.lower().removesuffix(".exe").strip()
    cls = _text(win, "class_name")
    pid = _field(win, "pid", None)
    app = _app_name(stem)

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

    if not stem:
        return unverified()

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


def _unreadable_window(hwnd: int = 0) -> win32_windows.WindowInfo:
    return win32_windows.WindowInfo(hwnd, "", "", 0, "", False)


def window_by_handle(hwnd: int) -> win32_windows.WindowInfo:
    return win32_windows.window_info(hwnd) or _unreadable_window(hwnd)


def foreground_window() -> Optional[win32_windows.WindowInfo]:
    """Return WindowInfo for the current OS foreground window, or None when nothing is in front."""
    try:
        import win32gui
    except ImportError:
        return _unreadable_window() if os.name == "nt" else None
    try:
        hwnd = int(win32gui.GetForegroundWindow() or 0)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.window_guard:208", _nikki_exc)
        return _unreadable_window()
    return window_by_handle(hwnd) if hwnd else None


def is_uia_browser_blocked(win: Any) -> SensitiveStatus:
    """Classify a window for UIA browser tab ops, hard-blocking private browsing too."""
    return classify_window(win, block_private=True)


def matches(win: Any, name: str) -> bool:
    if name.isdecimal() and str(_field(win, "hwnd", "")) == name:
        return True
    needle = name.lower()
    return any(needle in _text(win, key).lower() for key in ("title", "process", "process_name"))


def _windows_named(name: str) -> list[Any]:
    found = []
    if name.isdecimal():
        found.append(win32_windows.window_info(int(name)))
    if name.lower() in _ACTIVE_WINDOW_NAMES:
        found.append(foreground_window())
    ranked = win32_windows.find_windows(name)
    if not ranked:
        ranked = [win for win in win32_windows.list_windows(include_minimized=True) if matches(win, name)]
    return [win for win in (*found, *ranked[:1]) if win is not None]


def inspect_target_window(target: Any, *, block_private: bool = False) -> SensitiveStatus:
    """Inspect a target window (mapping, WindowInfo, hwnd int, or title/process string)."""
    if isinstance(target, (bytes, bytearray)):
        try:
            target = bytes(target).decode("utf-8")
        except UnicodeDecodeError:
            return unverified()
    if isinstance(target, bool) or not isinstance(target, (str, int)):
        return _as_target(unverified() if target is None else classify_window(target, block_private=block_private))
    name = str(target).strip()
    if not name:
        return unverified()
    named = classify_window({"title": name, "process": name}, block_private=block_private)
    if named.blocked:
        return _as_target(named)
    try:
        windows = _windows_named(name)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.window_guard:254", _nikki_exc)
        return unverified()
    if not windows:
        return SensitiveStatus(
            sensitive=True,
            category=NOT_FOUND,
            reason=f"I couldn't find an open window for '{name[:80]}'.",
            blocked=True,
        )
    statuses = [classify_window(win, block_private=block_private) for win in windows]
    return _as_target(next((status for status in statuses if status.blocked), statuses[0]))


def _as_target(status: SensitiveStatus) -> SensitiveStatus:
    return replace(status, reason=status.reason.replace("is in the foreground", "is the target"))


def first_blocked(names: Iterable[Any], windows: Iterable[Any]) -> Optional[SensitiveStatus]:
    names = list(names)
    located = [win for win in windows if win is not None]
    statuses = [classify_window(win, block_private=True) for win in located]
    if names:
        statuses = [_as_target(status) for status in statuses]
        statuses += [inspect_target_window(name, block_private=True) for name in names]
    return next((s for s in statuses if s.blocked and not (located and s.category == NOT_FOUND)), None)


def inspect_foreground(*, block_private: bool = False) -> SensitiveStatus:
    """Inspect the active foreground window and return its SensitiveStatus."""
    return classify_window(foreground_window(), block_private=block_private)
