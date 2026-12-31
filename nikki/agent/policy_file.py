"""data/automation_policy.json: the user's agent policy choices.

The file configures approval and safety preferences. Low-risk desktop UI
actions default to `desktop_needs_approval=False` (while consequential actions
such as save/send/delete/terminal/admin always ask, and malformed non-bool
values fail closed to `True`). It may require approval for ordinary fills and
clicks, block domains, choose whether downloads into NikkiDownloads need
approval, and list the apps the agent may open. Keys that try to loosen
anything else are ignored and listed in `ignored`."""
from __future__ import annotations

import json
import logging
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

DOWNLOAD_MODES = ("approval", "auto")
DEFAULT_ALLOWED_FOLDERS = ("Downloads", "Documents", "Desktop")
DEFAULT_LAUNCH_APPS = (
    "Notepad", "Calculator", "Paint", "File Explorer", "VS Code", "Settings",
    "Snipping Tool", "Word", "Excel", "PowerPoint", "Outlook", "Teams", "Spotify",
    "Chrome", "Edge", "Firefox", "Discord", "Slack", "Zoom", "VLC", "OBS Studio",
    "Figma", "GIMP", "Notion", "Obsidian",
)
_MAX_APPS = 50
_MAX_DOMAINS = 500
_MAX_FOLDERS = 20


def default_path() -> Path:
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "automation_policy.json"


def _clean_domain(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        raw = urllib.parse.urlsplit(raw).hostname or ""
    raw = raw.split("/")[0].split(":")[0].strip(".")
    if raw.startswith("*."):
        raw = raw[2:]
    if raw.startswith("www."):
        raw = raw[4:]
    return raw if "." in raw and " " not in raw else ""


@dataclass(frozen=True)
class AgentPolicy:
    fill_needs_approval: bool = False
    click_needs_approval: bool = False
    download: str = "approval"
    blocked_domains: frozenset[str] = frozenset()
    allowed_folders: tuple[str, ...] = DEFAULT_ALLOWED_FOLDERS
    desktop_needs_approval: bool = False
    launch_apps: tuple[str, ...] = DEFAULT_LAUNCH_APPS
    ignored: tuple[str, ...] = field(default=(), compare=False)
    ask_once_for_drawing: bool = True
    ask_once_per_task: bool = True

    def blocks(self, url: str) -> bool:
        try:
            host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower().rstrip(".")
        except ValueError:
            return False
        if not host:
            return False
        return any(host == d or host.endswith("." + d) for d in self.blocked_domains)

    def may_launch(self, app_name: str) -> bool:
        from nikki.automation.app_launcher import canonical_name

        wanted = canonical_name(app_name)
        return bool(wanted) and any(canonical_name(a) == wanted for a in self.launch_apps)

    def to_json(self) -> dict:
        return {
            "fill_needs_approval": self.fill_needs_approval,
            "click_needs_approval": self.click_needs_approval,
            "download": self.download,
            "blocked_domains": sorted(self.blocked_domains),
            "allowed_folders": list(self.allowed_folders),
            "desktop_needs_approval": self.desktop_needs_approval,
            "ask_once_for_drawing": self.ask_once_for_drawing,
            "ask_once_per_task": self.ask_once_per_task,
            "launch_apps": list(self.launch_apps),
        }


DEFAULT = AgentPolicy()


def parse(data: Any) -> AgentPolicy:
    if not isinstance(data, dict):
        return DEFAULT
    ignored: list[str] = []
    fill = DEFAULT.fill_needs_approval
    click = DEFAULT.click_needs_approval
    download = DEFAULT.download
    domains: set[str] = set()
    folders = list(DEFAULT_ALLOWED_FOLDERS)
    desktop = DEFAULT.desktop_needs_approval
    ask_once_drawing = DEFAULT.ask_once_for_drawing
    ask_once_task = DEFAULT.ask_once_per_task
    launch = list(DEFAULT_LAUNCH_APPS)
    for key, value in data.items():
        if key == "fill_needs_approval":
            if value is True:
                fill = True
            elif value is not False:
                ignored.append(key)
        elif key == "click_needs_approval":
            if value is True:
                click = True
            elif value is not False:
                ignored.append(key)
        elif key == "download":
            if value in DOWNLOAD_MODES:
                download = value
            else:
                ignored.append(key)
        elif key == "blocked_domains":
            if isinstance(value, list):
                for item in value[:_MAX_DOMAINS]:
                    d = _clean_domain(item)
                    if d:
                        domains.add(d)
            else:
                ignored.append(key)
        elif key == "allowed_folders":
            if isinstance(value, list):
                cleaned = [str(x).strip() for x in value[:_MAX_FOLDERS] if str(x).strip()]
                if cleaned:
                    folders = cleaned
            else:
                ignored.append(key)
        elif key == "desktop_needs_approval":
            if isinstance(value, bool):
                desktop = value
            else:
                desktop = True
                ignored.append(key)
        elif key == "ask_once_for_drawing":
            if isinstance(value, bool):
                ask_once_drawing = value
            else:
                ignored.append(key)
        elif key == "ask_once_per_task":
            if isinstance(value, bool):
                ask_once_task = value
            else:
                ignored.append(key)
        elif key == "launch_apps":
            if isinstance(value, list):
                launch = [str(x).strip() for x in value[:_MAX_APPS] if str(x).strip()]
            else:
                ignored.append(key)
        else:
            ignored.append(key)
    return AgentPolicy(
        fill, click, download, frozenset(domains), tuple(folders), desktop,
        tuple(launch), tuple(sorted(ignored)),
        ask_once_for_drawing=ask_once_drawing,
        ask_once_per_task=ask_once_task,
    )


def load(path: Optional[Path] = None) -> AgentPolicy:
    p = Path(path) if path else default_path()
    try:
        raw = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return DEFAULT
    except OSError as exc:
        log.warning("agent policy unreadable (%s); using defaults", exc)
        return DEFAULT
    try:
        data = json.loads(raw)
    except ValueError:
        log.warning("agent policy is not valid JSON; using defaults")
        return DEFAULT
    policy = parse(data)
    if policy.ignored:
        log.warning("agent policy ignored keys: %s", ", ".join(policy.ignored))
    return policy


def save(policy: AgentPolicy, path: Optional[Path] = None) -> Path:
    p = Path(path) if path else default_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(policy.to_json(), indent=2), encoding="utf-8")
    tmp.replace(p)
    return p
