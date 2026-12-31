"""What UI automation may touch, and what may leave the machine (M9 Phase 4,
docs/NIKKI_UI_AUTOMATION_PLAN.md).

ui_automation enforces check() on every call, whoever the caller is, so an
intent, the planner, or a future caller can't skip it. The rules:
  - only apps on the NIKKI_UI_APPS allowlist (process names without .exe);
  - never Nikki's own window, UAC, sign-in, credential or lock screens,
    password managers, admin tools or private browser windows (whatever
    agent/window_guard.py blocks) -- not even if someone adds them to the
    allowlist;
  - browsers are handed off: web pages go through the browser commands,
    never by clicking around with these;
  - destructive-sounding controls ("Delete", "Don't save", ...) are only
    clicked on an exact-name match the user spoke and confirmed;
  - for_model() strips what an AI model must not see: field values, window
    titles, and Notepad tab names, which are the first line of unsaved notes.
"""
from __future__ import annotations

import contextlib
import os
import re
import threading
from typing import Any, Iterator

from nikki.core.default_browser import PRIVATE_BROWSER_STEMS
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

_APPS_ENV = "NIKKI_UI_APPS"
DEFAULT_APPS = ("notepad", "explorer", "code", "windowsterminal", "powershell", "cmd", "pwsh", "calculatorapp")

BROWSERS = PRIVATE_BROWSER_STEMS
BLOCKED_PROCESSES = frozenset({"consent", "logonui", "credentialuibroker", "lockapp"})
FRAME_HOST_STEM = "applicationframehost"

LAUNCH_APP_STEMS: dict[str, tuple[str, ...]] = {
    "notepad": ("notepad",),
    "calculator": ("calc", "calculatorapp", "win32calc"),
    "paint": ("mspaint",),
    "file explorer": ("explorer",),
    "vs code": ("code",),
    "windows terminal": ("windowsterminal", "wt"),
    "settings": ("systemsettings",),
    "control panel": ("control",),
    "snipping tool": ("snippingtool",),
    "word": ("winword",),
    "excel": ("excel",),
    "powerpoint": ("powerpnt",),
    "outlook": ("outlook", "olk"),
    "teams": ("ms-teams", "teams"),
    "spotify": ("spotify",),
}

_agent_scope = threading.local()

_DESTRUCTIVE = ("close", "delete", "discard", "don t save", "dont save", "remove", "clear",
                "erase", "uninstall", "format", "reset", "sign out", "shut down", "restart",
                "end task", "empty", "overwrite", "replace")

FRIENDLY_NAMES = {
    "notepad": "Notepad",
    "explorer": "File Explorer",
    "code": "VS Code",
    "windowsterminal": "Windows Terminal",
    "powershell": "PowerShell",
    "cmd": "Command Prompt",
    "pwsh": "PowerShell",
    "calc": "Calculator",
    "calculatorapp": "Calculator",
    "win32calc": "Calculator",
    "winword": "Word",
    "excel": "Excel",
    "powerpnt": "PowerPoint",
    "outlook": "Outlook",
    "olk": "Outlook",
    "ms-teams": "Teams",
    "teams": "Teams",
    "spotify": "Spotify",
    "systemsettings": "Settings",
    "control": "Control Panel",
    "snippingtool": "Snipping Tool",
    "chrome": "Google Chrome",
    "msedge": "Microsoft Edge",
    "firefox": "Firefox",
    "brave": "Brave",
}

_MODEL_NAME_CHARS = 40


def _stem(process: str) -> str:
    return process.lower().removesuffix(".exe")


def allowed_apps() -> frozenset[str]:
    raw = os.getenv(_APPS_ENV)
    if raw is None:
        return frozenset(DEFAULT_APPS)
    return frozenset(_stem(p.strip()) for p in raw.split(",") if p.strip())


def policy_allowed_apps(policy: Any = None) -> frozenset[str]:
    """Process stems implied by AgentPolicy.launch_apps (excluding blocked/browser processes)."""
    if policy is None:
        try:
            from nikki.agent import policy_file

            policy = policy_file.load()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.ui_policy:107", _nikki_exc)
            return frozenset()
    from nikki.automation.app_launcher import canonical_name

    stems: set[str] = set()
    for entry in getattr(policy, "launch_apps", ()) or ():
        raw = str(entry or "").strip()
        if not raw:
            continue
        canon = canonical_name(raw)
        if canon in LAUNCH_APP_STEMS:
            stems.update(LAUNCH_APP_STEMS[canon])
        for candidate in (_stem(raw).replace(" ", ""), canon.replace(" ", "")):
            if candidate:
                stems.add(candidate)
    return frozenset(stems - BLOCKED_PROCESSES - BROWSERS)


@contextlib.contextmanager
def agent_policy_scope(policy: Any = None) -> Iterator[None]:
    """Temporarily align ui_policy.check() with AgentPolicy.launch_apps for agent-runner calls."""
    prev_depth = int(getattr(_agent_scope, "depth", 0))
    prev_policy = getattr(_agent_scope, "policy", None)
    _agent_scope.depth = prev_depth + 1
    _agent_scope.policy = policy if policy is not None else prev_policy
    try:
        yield
    finally:
        _agent_scope.depth = prev_depth
        _agent_scope.policy = prev_policy


def app_label(win: WindowInfo) -> str:
    """How Nikki names the app aloud: "Notepad", not the window title (which
    in Notepad is a file name or the first line of a note)."""
    stem = _stem(win.process)
    return FRIENDLY_NAMES.get(stem) or (stem.capitalize() if stem else "that window")


def names_app(phrase: str) -> bool:
    """Does a spoken window phrase name an app UI automation knows -- an
    allowed app, one of its spoken aliases, or an open window? Keeps "read
    the news in hindi" from being claimed as a window command."""
    words = " ".join(re.split(r"[^a-z0-9+]+", phrase.lower())).strip()
    if not words:
        return False
    if words.endswith((" window", " app")):
        words = words.rsplit(" ", 1)[0]
    allowed = allowed_apps()
    if words.replace(" ", "") in allowed or win32_windows.PROCESS_ALIASES.get(words) in allowed:
        return True
    return bool(win32_windows.find_windows(words))


def check(
    win: WindowInfo,
    read_only: bool = False,
    *,
    include_launch_policy: bool = False,
) -> tuple[str, str] | None:
    """(error code, spoken refusal) if this window is off limits, else None."""
    from nikki.core import permissions
    required_perm = "screen_inspection" if read_only else "win_control"
    if not permissions.is_granted(required_perm):
        perm_title = "screen inspection" if read_only else "control Windows OS windows"
        return ("not_allowed", f"Permission to {perm_title} has not been granted. You can enable it in the Nikki Control Hub.")
    stem = _stem(win.process)
    if win.pid == os.getpid() or stem in BLOCKED_PROCESSES:
        return "blocked", "I don't touch that window."
    from nikki.agent import window_guard

    status = window_guard.inspect_target_window(win, block_private=True)
    if status.blocked:
        return "sensitive_window", status.reason
    if not read_only:
        if stem == FRAME_HOST_STEM:
            inner_pid, inner_proc = win32_windows.hosted_app(win.hwnd, win.pid, win.process, {})
            inner_stem = _stem(inner_proc)
            if inner_stem and inner_stem != FRAME_HOST_STEM:
                inner_win = WindowInfo(win.hwnd, win.title, inner_proc, inner_pid, win.class_name, win.is_minimized)
                inner_status = window_guard.inspect_target_window(inner_win, block_private=True)
                if inner_status.blocked:
                    return "sensitive_window", inner_status.reason
                stem = inner_stem
            else:
                return ("not_allowed", "I can't tell which app owns that window right now. "
                                       "Bring it to the front and ask me again.")
        if stem in BLOCKED_PROCESSES:
            return "blocked", "I don't touch that window."
        if stem in BROWSERS:
            return ("browser", "That's a web browser. I don't click around inside browsers, "
                               "but ask me to search or play something and I'll do that for you.")
        if os.getenv(_APPS_ENV) is not None:
            allowed = allowed_apps()
            if include_launch_policy or int(getattr(_agent_scope, "depth", 0)) > 0:
                allowed = allowed | policy_allowed_apps(getattr(_agent_scope, "policy", None))
            if stem not in allowed:
                return ("not_allowed", f"I'm not set up to work inside {app_label(win)} yet. "
                                       f"Add {stem or 'it'} to NIKKI_UI_APPS if you want me to.")
    return None


def is_destructive(name: str) -> bool:
    words = f" {' '.join(re.split(r'[^a-z0-9]+', (name or '').lower())).strip()} "
    return any(f" {term} " in words for term in _DESTRUCTIVE)


_PATH_CLASSES = frozenset({"FileExplorerExtensions.BreadcrumbBarItemControl"})
_NATIVE_TYPES = {"btn": "Button", "menu": "MenuItem", "chk": "CheckBox", "link": "Hyperlink", "tab": "TabItem",
                 "item": "ListItem", "edit": "Edit", "combo": "ComboBox", "rad": "RadioButton", "doc": "Document"}


def control_type(role: str) -> str:
    """The Rust engine's short role ("btn") as a UI Automation control type ("Button")."""
    return _NATIVE_TYPES.get(role, role)


def _title_core(title: str) -> str:
    """The identifying part of a window title: "SYNTHFOLDER2026" from
    "SYNTHFOLDER2026 - File Explorer", "notes.txt" from "*notes.txt - Notepad".
    Empty when too short to redact safely."""
    core = (title or "").lstrip("*").strip()
    if " - " in core:
        core = core.rsplit(" - ", 1)[0].strip()
    return core if len(core) >= 3 else ""


def _user_name() -> str:
    name = os.getenv("USERNAME") or os.getenv("USER") or ""
    return name if len(name) >= 3 else ""


def scrub_text(text: str, title: str = "") -> str:
    """Redact the active window title core and OS username from text."""
    out = str(text or "")
    for secret, placeholder in ((_title_core(title), "(this window)"), (_user_name(), "(user)")):
        if secret:
            out = re.sub(re.escape(secret), placeholder, out, flags=re.IGNORECASE)
    return out


def visible_name(control: dict, title: str, process: str) -> str | None:
    """A control's name as the model may see it (and Nikki may say it in a
    summary that ends up in conversation history), or None to leave the
    control out. Explorer repeats its window title -- the current folder --
    in the tab, Refresh and Search names, and spells the whole path out as
    breadcrumbs; the title and the Windows user name are replaced wherever
    they appear."""
    kind = control_type(control.get("control_type") or control.get("role") or "")
    if control.get("class_name") in _PATH_CLASSES or (_stem(process) == "explorer" and kind == "ctrl"):
        return None
    name = control.get("name", "")
    if _stem(process) == "notepad" and kind == "TabItem":
        return "(a tab)"
    return scrub_text(name, title)[:_MODEL_NAME_CHARS]


def visible_controls(controls: list[dict], title: str, process: str) -> list[dict]:
    out = []
    for control in controls:
        name = visible_name(control, title, process)
        if name is not None:
            out.append({"name": name, "control_type": control.get("control_type", "")})
    return out


_MODEL_KEYS = ("error", "truncated", "how", "chars", "replaced_chars", "existing_chars", "verified")


def for_model(data: dict, process: str) -> dict:
    """The part of a UI result an AI model may see: app, control names and
    types, outcome codes. Never values, window titles (not even inside
    control names), the folder path, or Notepad tab names."""
    title = data.get("window", "")
    out = {"app": _stem(process)}
    out.update({k: data[k] for k in _MODEL_KEYS if k in data})
    for key in ("controls", "candidates"):
        if key in data:
            out[key] = visible_controls(data[key], title, process)
    if "control" in data:
        shown = visible_controls([data["control"]], title, process)
        out["control"] = shown[0] if shown else {"name": "(path)", "control_type": "SplitButton"}
    return out
