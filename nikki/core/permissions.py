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


from nikki.core import config
from nikki.core.save import load_json, save_json_atomic

PERMISSIONS_FILE = config.DATA_DIR / "permissions.json"

DEFAULT_PERMISSIONS: dict[str, bool] = {
    "win_control": True,
    "browser_tabs": True,
    "browser_agent": False,
    "personal_info": True,
    "mic_access": True,
    "camera_access": False,
    "screen_inspection": True,
}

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
}

_cache: dict[str, bool] | None = None


def get_all_permissions() -> dict[str, bool]:
    """Return all permissions with their current granted status."""
    global _cache
    if _cache is not None:
        return dict(_cache)
    data = load_json(PERMISSIONS_FILE, default=None)
    if isinstance(data, dict) and "permissions" in data:
        merged = dict(DEFAULT_PERMISSIONS)
        merged.update(data["permissions"])
        _cache = merged
        return dict(merged)
    _cache = dict(DEFAULT_PERMISSIONS)
    return dict(DEFAULT_PERMISSIONS)


def is_granted(permission_name: str) -> bool:
    """Check whether a specific OS permission is granted."""
    perms = get_all_permissions()
    return perms.get(permission_name, False)


def set_permission(permission_name: str, granted: bool) -> None:
    """Update a single permission and persist."""
    perms = get_all_permissions()
    perms[permission_name] = bool(granted)
    save_permissions(perms)


def save_permissions(perms: dict[str, bool]) -> None:
    """Save the full permission map atomically to disk."""
    global _cache
    _cache = dict(perms)
    save_json_atomic(PERMISSIONS_FILE, {"permissions": perms, "prompted": True})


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
