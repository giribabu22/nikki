"""What UI automation may touch, and what may leave the machine (M9 Phase 4,
docs/NIKKI_UI_AUTOMATION_PLAN.md).

ui_automation enforces check() on every call, whoever the caller is, so an
intent, the planner, or a future caller can't skip it. The rules:
  - only apps on the NIKKI_UI_APPS allowlist (process names without .exe);
  - never Nikki's own window, UAC, sign-in, credential or lock screens --
    not even if someone adds them to the allowlist;
  - browsers are handed off: web pages go through Nikki's own Playwright
    browser, never by clicking around inside the user's;
  - destructive-sounding controls ("Delete", "Don't save", ...) are only
    clicked on an exact-name match the user spoke and confirmed;
  - for_model() strips what an AI model must not see: field values, window
    titles, and Notepad tab names, which are the first line of unsaved notes.
"""
from __future__ import annotations

import os
import re

from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

_APPS_ENV = "NIKKI_UI_APPS"
DEFAULT_APPS = ("notepad", "explorer", "code", "windowsterminal", "powershell", "cmd", "pwsh")

BROWSERS = frozenset({"chrome", "msedge", "firefox", "brave", "opera", "vivaldi"})
BLOCKED_PROCESSES = frozenset({"consent", "logonui", "credentialuibroker", "lockapp"})

# Matched as whole words of a control's name ("don't save" -> "don t save").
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


def check(win: WindowInfo, read_only: bool = False) -> tuple[str, str] | None:
    """(error code, spoken refusal) if this window is off limits, else None."""
    from nikki.core import permissions
    required_perm = "screen_inspection" if read_only else "win_control"
    if not permissions.is_granted(required_perm):
        perm_title = "screen inspection" if read_only else "control Windows OS windows"
        return ("not_allowed", f"Permission to {perm_title} has not been granted. You can enable it in the Nikki Control Hub.")
    stem = _stem(win.process)
    if win.pid == os.getpid() or stem in BLOCKED_PROCESSES:
        return "blocked", "I don't touch that window."
    if not read_only:
        if stem in BROWSERS:
            return ("browser", "That's a web browser. I don't click around inside browsers, "
                               "but ask me to search or play something and I'll use my own.")
        if stem not in allowed_apps():
            return ("not_allowed", f"I'm not set up to work inside {app_label(win)} yet. "
                                   f"Add {stem or 'it'} to NIKKI_UI_APPS if you want me to.")
    return None


def is_destructive(name: str) -> bool:
    words = f" {' '.join(re.split(r'[^a-z0-9]+', (name or '').lower())).strip()} "
    return any(f" {term} " in words for term in _DESTRUCTIVE)


# Explorer's address bar as buttons, one per folder level: the full path,
# user name included. Never shown to the model or read out in a summary.
_PATH_CLASSES = frozenset({"FileExplorerExtensions.BreadcrumbBarItemControl"})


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


def visible_name(control: dict, title: str, process: str) -> str | None:
    """A control's name as the model may see it (and Nikki may say it in a
    summary that ends up in conversation history), or None to leave the
    control out. Explorer repeats its window title -- the current folder --
    in the tab, Refresh and Search names, and spells the whole path out as
    breadcrumbs; the title and the Windows user name are replaced wherever
    they appear."""
    if control.get("class_name") in _PATH_CLASSES:
        return None
    name = control.get("name", "")
    if _stem(process) == "notepad" and control.get("control_type") == "TabItem":
        return "(a tab)"
    for secret, placeholder in ((_title_core(title), "(this window)"), (_user_name(), "(user)")):
        if secret:
            name = re.sub(re.escape(secret), placeholder, name, flags=re.IGNORECASE)
    return name[:_MODEL_NAME_CHARS]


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
