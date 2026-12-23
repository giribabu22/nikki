"""Windows OS permissions and user privacy access controls for Nikki.

Provides explicit consent management for:
- Controlling Windows OS windows (minimize, focus, position)
- Accessing & automating browser tabs
- Accessing personal info, calendar, notes, clipboard, and semantic memory
- Microphone & voice recording access
- Camera & webcam access
- Screen inspection & vision
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.parse

from nikki.core import config
from nikki.core.save import load_json, save_json_atomic

_LOCAL_HOSTS = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})


def _is_unsafe_ip(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_public_http_url(url: str, *, resolve_dns: bool = False) -> tuple[bool, str]:
    """Allow only public http/https URLs (rejects file://, localhost, and private/loopback IPs)."""
    raw = str(url or "").strip()
    if not raw:
        return False, "A non-empty http/https URL is required."
    try:
        parsed = urllib.parse.urlsplit(raw)
    except Exception:
        return False, f"Malformed URL: '{raw}'"
    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"Unsupported URL scheme '{parsed.scheme}': only http/https allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "URL has no valid hostname."
    if host in _LOCAL_HOSTS or host.endswith(".localhost") or host.endswith(".local"):
        return False, f"Refusing local/internal host '{host}'."
    if _is_unsafe_ip(host):
        return False, f"Refusing private/internal IP address '{host}'."
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror:
            return True, ""
        for info in infos:
            addr = info[4][0]
            if _is_unsafe_ip(addr):
                return False, f"Refusing private/internal destination address for '{host}'."
    return True, "Allowed"

PERMISSIONS_FILE = config.DATA_DIR / "permissions.json"

DEFAULT_PERMISSIONS: dict[str, bool] = {
    "win_control": True,
    "browser_tabs": True,
    "browser_agent": False,
    "personal_info": True,
    "files_read": True,
    "files_write": True,
    "comms_send": False,
    "mic_access": True,
    "camera_access": False,
    "screen_inspection": True,
    "network_lookup": False,
}

ESSENTIAL_PERMISSIONS = frozenset({
    "win_control", "browser_tabs", "personal_info", "files_read", "files_write", "mic_access",
})

PERMISSION_METADATA: dict[str, dict[str, str]] = {
    "win_control": {
        "title": "Control app windows",
        "description": "Allow Nikki to minimize, focus, resize, reposition, and organize application windows.",
        "icon": "🪟",
        "category": "System Control",
    },
    "browser_tabs": {
        "title": "Use your browser tabs",
        "description": "Allow Nikki to inspect active tabs, navigate websites, and perform web actions.",
        "icon": "🌐",
        "category": "Web & Browser",
    },
    "browser_agent": {
        "title": "Do web tasks for me",
        "description": "Let Nikki research, compare and fill in forms in her own browser window. Anything that submits, buys, sends, uploads or deletes still asks you first.",
        "icon": "🧭",
        "category": "Web & Browser",
    },
    "personal_info": {
        "title": "Personal info, calendar and memory",
        "description": "Allow Nikki to access your personal calendar (.ics), notes, reminders, memory, and clipboard.",
        "icon": "🔒",
        "category": "Privacy",
    },
    "files_read": {
        "title": "Read documents and spreadsheets",
        "description": "Allow Nikki to read Word, Excel, and PDF documents inside your allowed folders.",
        "icon": "📄",
        "category": "Files",
    },
    "files_write": {
        "title": "Write and fill documents",
        "description": "Allow Nikki to fill Word templates and write Excel spreadsheets inside your allowed folders.",
        "icon": "📝",
        "category": "Files",
    },
    "comms_send": {
        "title": "Send emails and calendar invites",
        "description": "Allow Nikki to send emails and create calendar events after you preview and confirm.",
        "icon": "✉️",
        "category": "Communications",
    },
    "mic_access": {
        "title": "Microphone",
        "description": "Allow Nikki to listen to your voice for speech commands and conversations.",
        "icon": "🎙️",
        "category": "Hardware",
    },
    "camera_access": {
        "title": "Camera",
        "description": "Allow Nikki to use the webcam for head-steering, hand gestures, and ambient presence detection.",
        "icon": "📷",
        "category": "Hardware",
    },
    "screen_inspection": {
        "title": "See your screen",
        "description": "Allow Nikki to capture the active window when you ask 'look at my screen' or 'help with this code'.",
        "icon": "🖥️",
        "category": "Vision",
    },
    "network_lookup": {
        "title": "Look things up online",
        "description": "Allow weather, headlines, exchange rates, gold prices, definitions, translations, Wikipedia, time and public IP lookups. Also required for online searches, page summaries, remote calendars and update checks. Browser and calendar permissions still apply.",
        "icon": "📡",
        "category": "Online lookups",
    },
}

_cache: dict[str, bool] | None = None


def get_all_permissions() -> dict[str, bool]:
    """Return all permissions with their current granted status."""
    global _cache
    if _cache is not None:
        return dict(_cache)
    data = load_json(PERMISSIONS_FILE, default=None)
    if isinstance(data, dict) and isinstance(data.get("permissions"), dict):
        merged = dict(DEFAULT_PERMISSIONS)
        merged.update({k: v is True for k, v in data["permissions"].items() if k in DEFAULT_PERMISSIONS})
        _cache = merged
        return dict(merged)
    if PERMISSIONS_FILE.exists():
        return dict.fromkeys(DEFAULT_PERMISSIONS, False)
    _cache = dict(DEFAULT_PERMISSIONS)
    return dict(DEFAULT_PERMISSIONS)


def is_granted(permission_name: str) -> bool:
    """Check whether a specific OS permission is granted."""
    perms = get_all_permissions()
    return perms.get(permission_name) is True


def lookup_allowed() -> bool:
    """Guard direct lookups, including callers outside intent dispatch."""
    try:
        return is_granted("network_lookup") is True
    except Exception:
        return False


def set_permission(permission_name: str, granted: bool) -> None:
    """Update a single permission and persist."""
    perms = get_all_permissions()
    perms[permission_name] = bool(granted)
    save_permissions(perms)


_revoke_listeners: list = []


def add_revoke_listener(fn) -> None:
    if fn not in _revoke_listeners:
        _revoke_listeners.append(fn)


def _notify_revoked(revoked: list[str]) -> None:
    for fn in list(_revoke_listeners):
        try:
            fn(revoked)
        except Exception:
            pass


def save_permissions(perms: dict[str, bool]) -> None:
    """Save the full permission map atomically to disk."""
    global _cache
    before = get_all_permissions()
    _cache = dict(perms)
    revoked = sorted(k for k, v in before.items() if v is True and perms.get(k) is not True)
    try:
        save_json_atomic(PERMISSIONS_FILE, {"permissions": perms, "prompted": True})
    finally:
        if revoked:
            _notify_revoked(revoked)


def has_been_prompted() -> bool:
    """Whether the user has already been asked for initial Windows permissions."""
    data = load_json(PERMISSIONS_FILE, default=None)
    if isinstance(data, dict):
        return bool(data.get("prompted", False))
    return False


def mark_prompted() -> None:
    """Mark that permissions prompt has been presented."""
    perms = get_all_permissions()
    save_json_atomic(PERMISSIONS_FILE, {"permissions": perms, "prompted": True})
