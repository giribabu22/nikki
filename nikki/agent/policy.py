"""Decides what each agent action is and whether it may run, needs the
user's OK, or is never allowed. The model picks a tool and a ref; this
module looks only at what the server says that ref is, the page it is on
and the user's policy file."""
from __future__ import annotations

import math
import os
import re
import shlex
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from nikki.agent import net_guard
from nikki.agent.approvals import mask_value
from nikki.agent.danger import danger_reasons, is_clickable
from nikki.agent.policy_file import AgentPolicy, DEFAULT_LAUNCH_APPS
from nikki.agent.policy_file import load as load_policy
from nikki.agent.schemas import COMMITTING, ActionClass, AgentAction, PolicyDecision

READ_TOOLS = frozenset({"browser_snapshot", "browser_read", "browser_status", "browser_inspect", "browser_screenshot"})
ELEMENT_TOOLS = frozenset({
    "browser_click", "browser_double_click", "browser_right_click",
    "browser_fill", "browser_select", "browser_download", "browser_upload",
})
SUBMIT_TOOLS = frozenset({"browser_click", "browser_click_at", "browser_double_click", "browser_right_click", "browser_press", "mybrowser_click"})
_FORBIDDEN_HREF_SCHEMES = frozenset({"file", "data", "chrome", "edge", "view-source", "blob", "filesystem", "ms-settings"})
_SETTINGS_PATH = re.compile(r"/(account|accounts|settings|security|profile|billing|password|privacy|preferences)\b", re.IGNORECASE)
_SETTINGS_WORDS = re.compile(
    r"\b(save|update|change|enable|disable|turn on|turn off|remove|apply|link|unlink|connect|disconnect|verify)\b",
    re.IGNORECASE,
)
_CARD_RUN = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_CAPTCHA = re.compile(
    r"(captcha|i'?m not a robot|are you a robot|verify (?:that )?you(?:'re| are) (?:a )?human|"
    r"unusual traffic|checking your browser|press and hold|security check to continue|"
    r"bots use \w+ too|confirm (?:that )?(?:this search was made by|you are) a human|"
    r"prove (?:that )?you(?:'re| are) (?:a )?human|attention required!? \| cloudflare|^just a moment\.\.\.)",
    re.IGNORECASE,
)


_APPROVAL_GATED_LAUNCH_APPS = frozenset({
    "taskmgr",
    "task manager",
    "cmd",
    "command prompt",
    "windows terminal",
    "wt",
    "windowsterminal",
    "git bash",
    "git-bash",
    "bash",
})


_SENSITIVE_LAUNCH_APPS = frozenset({
    "regedit",
    "registry editor",
    "powershell",
    "pwsh",
    "windows powershell",
    "terminal",
    "sh",
    "wsl",
    "wslg",
    "mmc",
    "secpol",
    "gpedit",
    "compmgmt",
    "services",
    "eventvwr",
    "consent",
    "logonui",
    "credentialuibroker",
    "lockapp",
    "cmdkey",
    "runas",
    "keepass",
    "keepassxc",
    "keypass",
    "bitwarden",
    "1password",
    "lastpass",
    "dashlane",
    "enpass",
    "nordpass",
    "roboform",
    "protonpass",
    "keeper",
    "tor",
    "tor browser",
})


def _launch_app_candidates(app_name: str) -> set[str]:
    raw = str(app_name or "").strip().lower()
    if not raw:
        return set()
    base = raw.replace("\\", "/").rsplit("/", 1)[-1]
    candidates = {raw, raw.removesuffix(".exe"), base, base.removesuffix(".exe")}
    try:
        from nikki.automation.app_launcher import canonical_name

        canon = str(canonical_name(raw) or "").strip().lower()
        if canon:
            candidates.add(canon)
            candidates.add(canon.removesuffix(".exe"))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.policy:111", _nikki_exc)
    return {c for c in candidates if c}


def _is_approval_gated_launch_app(app_name: str) -> bool:
    candidates = _launch_app_candidates(app_name)
    return any(c in _APPROVAL_GATED_LAUNCH_APPS for c in candidates)


def _is_sensitive_launch_app(app_name: str) -> bool:
    candidates = _launch_app_candidates(app_name)
    return any(c in _SENSITIVE_LAUNCH_APPS for c in candidates)


@dataclass(frozen=True)
class PolicyContext:
    page_url: str = ""
    trusted_origins: frozenset[str] = frozenset()


def _allow(cls: ActionClass, reason: str, category: str = "") -> PolicyDecision:
    return PolicyDecision(cls, True, False, reason, category)


def _ask(cls: ActionClass, reason: str, category: str) -> PolicyDecision:
    return PolicyDecision(cls, True, True, reason, category)


def _never(reason: str, category: str) -> PolicyDecision:
    return PolicyDecision(ActionClass.FORBIDDEN, False, False, reason, category)


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def looks_like_card_number(text: str) -> bool:
    for match in _CARD_RUN.finditer(str(text or "")):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            return True
    return False


def _url_decision(url: str, policy: AgentPolicy) -> Optional[PolicyDecision]:
    from nikki.agent.agent_common import normalize_url

    target = normalize_url(url)
    ok, why = net_guard.check(target)
    if not ok:
        return _never(why, "local_or_scheme")
    if policy.blocks(target):
        host = urllib.parse.urlsplit(target).hostname or target
        return _never(f"You blocked {host} for the agent.", "blocked_domain")
    return None


def _href_decision(href: str, policy: AgentPolicy) -> Optional[PolicyDecision]:
    raw = str(href or "").strip()
    if not raw:
        return None
    scheme = raw.split(":", 1)[0].lower() if ":" in raw else ""
    if scheme in _FORBIDDEN_HREF_SCHEMES:
        return _never(f"That link goes to a '{scheme}' address, which the agent never opens.", "local_or_scheme")
    if scheme in ("http", "https"):
        return _url_decision(raw, policy)
    return None


def _origin_of(element: Optional[Mapping[str, Any]], ctx: PolicyContext) -> str:
    if element and element.get("origin"):
        return str(element["origin"])
    return net_guard.origin(ctx.page_url)


def _page_url(element: Optional[Mapping[str, Any]], ctx: PolicyContext) -> str:
    if element and element.get("url"):
        return str(element["url"])
    return ctx.page_url


def _site(origin: str) -> str:
    return urllib.parse.urlsplit(origin).hostname or "this site"


def _label(element: Mapping[str, Any]) -> str:
    name = str(element.get("name") or "").strip()
    return f"'{name}'" if name else "that element"


def _reasons(element: Mapping[str, Any]) -> list[str]:
    merged = list(element.get("danger") or [])
    for r in danger_reasons(dict(element)):
        if r not in merged:
            merged.append(r)
    return merged


def _settings_change(element: Mapping[str, Any], page_url: str) -> bool:
    path = urllib.parse.urlsplit(page_url or "").path
    return bool(_SETTINGS_PATH.search(path)) and bool(_SETTINGS_WORDS.search(str(element.get("name") or "")))


def _activation(element: Mapping[str, Any], page_url: str, policy: AgentPolicy, verb: str) -> PolicyDecision:
    site = _site(net_guard.origin(page_url))
    label = _label(element)
    reasons = _reasons(element)
    if reasons == ["submit"] and element.get("search_form") and not element.get("secret_form"):
        reasons = []
    if reasons:
        if "file_input" in reasons:
            return _ask(ActionClass.CONSEQUENTIAL, f"{verb} {label} on {site} opens a file upload.", "upload")
        return _ask(ActionClass.CONSEQUENTIAL, f"{verb} {label} on {site} may submit, send, buy or delete something.", "danger_click")
    if _settings_change(element, page_url):
        return _ask(ActionClass.CONSEQUENTIAL, f"{verb} {label} changes account or security settings on {site}.", "account_settings")
    if policy.click_needs_approval:
        return _ask(ActionClass.INPUT, f"You asked me to check before every click ({label} on {site}).", "click_policy")
    return _allow(ActionClass.INPUT, f"{verb} {label}.")


def _cross_origin(origin: str, ctx: PolicyContext) -> bool:
    return bool(origin) and origin not in ctx.trusted_origins


def _browser(action: AgentAction, element: Optional[Mapping[str, Any]], ctx: PolicyContext, policy: AgentPolicy) -> PolicyDecision:
    from nikki.agent.agent_common import is_allowed_key

    tool, args = action.tool, action.args or {}

    if tool in READ_TOOLS:
        return _allow(ActionClass.READ, "Looking at the page.")
    if tool == "browser_search":
        query = str(args.get("query") or "")
        if looks_like_card_number(query):
            return _never("That search contains what looks like a card number.", "secret_value")
        return _allow(ActionClass.NAVIGATE, "Searching the web.")
    if tool == "browser_open":
        return _url_decision(str(args.get("url") or ""), policy) or _allow(ActionClass.NAVIGATE, "Opening the page.")
    if tool in ("browser_back", "browser_close", "browser_save_state"):
        return _allow(ActionClass.NAVIGATE, "Moving around the browser.")
    if tool == "browser_scroll":
        return _allow(ActionClass.NAVIGATE, "Scrolling the page.")
    if tool == "browser_hover":
        return _allow(ActionClass.NAVIGATE, "Hovering over the element.")
    if tool == "browser_wait":
        return _allow(ActionClass.READ, "Waiting for page content.")
    if tool == "browser_tabs":
        act = str(args.get("action") or "list").lower()
        if act == "list":
            return _allow(ActionClass.READ, "Listing tabs.")
        if act == "new" and args.get("url"):
            return _url_decision(str(args["url"]), policy) or _allow(ActionClass.NAVIGATE, "Opening a new tab.")
        if act in ("switch", "close", "new"):
            return _allow(ActionClass.NAVIGATE, "Switching tabs.")
        return _never(f"'{act}' isn't a tab action I know.", "unknown_tool")

    if tool == "browser_click_at":
        x, y = _valid_coord(args.get("x")), _valid_coord(args.get("y"))
        if x is None or y is None or x < 0 or y < 0 or x > 10_000 or y > 10_000:
            return _never("Browser click requires valid x and y coordinates between 0 and 10000.", "invalid_coords")
        if "button" in args and args.get("button") is not None:
            btn = str(args.get("button") or "").strip().lower()
            if btn not in _MOUSE_BUTTONS:
                return _never(f"Unsupported mouse button '{btn}'.", "invalid_coords")
        if "clicks" in args and args.get("clicks") is not None:
            clicks = args.get("clicks")
            if isinstance(clicks, bool) or not isinstance(clicks, int) or not 1 <= clicks <= 3:
                return _never("Click count must be 1, 2, or 3.", "invalid_coords")
        site = _site(net_guard.origin(ctx.page_url))
        if policy.click_needs_approval:
            return _ask(
                ActionClass.INPUT,
                f"You asked me to check before every click (({int(round(x))}, {int(round(y))}) on {site}).",
                "click_policy",
            )
        return _allow(ActionClass.INPUT, f"Clicking at ({int(round(x))}, {int(round(y))}).")

    if tool == "browser_drag":
        coords = (
            _valid_coord(args.get("x1")),
            _valid_coord(args.get("y1")),
            _valid_coord(args.get("x2")),
            _valid_coord(args.get("y2")),
        )
        if any(c is None or c < 0 or c > 10_000 for c in coords):
            return _never("Browser drag requires valid x1, y1, x2, y2 coordinates between 0 and 10000.", "invalid_coords")
        x1, y1, x2, y2 = (int(round(c)) for c in coords if c is not None)
        site = _site(net_guard.origin(ctx.page_url))
        if policy.click_needs_approval:
            return _ask(
                ActionClass.INPUT,
                f"You asked me to check before dragging ({x1}, {y1}) -> ({x2}, {y2}) on {site}.",
                "click_policy",
            )
        return _allow(ActionClass.INPUT, f"Dragging from ({x1}, {y1}) to ({x2}, {y2}).")

    if tool == "browser_press":
        key = str(args.get("key") or "").strip()
        if not is_allowed_key(key):
            return _never(f"I only press safe keys in the browser, not '{key}'.", "key_not_allowed")
        if key not in ("Enter", "Space", "Control+Enter", "Shift+Enter"):
            return _allow(ActionClass.INPUT, f"Pressing {key}.")
        if not args.get("ref"):
            return _ask(ActionClass.CONSEQUENTIAL, f"Pressing {key} without knowing what has focus could submit a form.", "enter_unknown_focus")
        if not element:
            return _never("I need a fresh look at that element first.", "element_unknown")
        page_url = _page_url(element, ctx)
        if key in ("Enter", "Control+Enter", "Shift+Enter") and not element.get("search_form") and (element.get("form_action") or element.get("submit")):
            site = _site(net_guard.origin(page_url))
            return _ask(ActionClass.CONSEQUENTIAL, f"Pressing {key} in {_label(element)} submits the form on {site}.", "enter_in_form")
        if is_clickable(dict(element)) or element.get("submit"):
            return _activation(element, page_url, policy, f"Pressing {key} on")
        return _allow(ActionClass.INPUT, f"Pressing {key}.")

    if tool not in ELEMENT_TOOLS:
        return _never(f"'{tool}' isn't something the agent may do.", "unknown_tool")
    if not element:
        return _never("I need a fresh look at that element first.", "element_unknown")

    page_url = _page_url(element, ctx)
    origin = _origin_of(element, ctx)
    site = _site(origin)
    label = _label(element)

    if tool == "browser_fill":
        if element.get("secret"):
            return _never(
                f"{label} is a password, card or code field. You type those yourself; say 'take control'.", "secret_field"
            )
        if looks_like_card_number(str(args.get("text") or "")):
            return _never("That text looks like a card number; you type those yourself.", "secret_value")
        if policy.fill_needs_approval:
            return _ask(ActionClass.INPUT, f"You asked me to check before typing into {label} on {site}.", "fill_policy")
        return _allow(ActionClass.INPUT, f"Typing into {label}.")

    if tool == "browser_select":
        if policy.fill_needs_approval:
            return _ask(ActionClass.INPUT, f"You asked me to check before choosing in {label} on {site}.", "fill_policy")
        return _allow(ActionClass.INPUT, f"Choosing an option in {label}.")

    if tool == "browser_upload":
        name = str(args.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1]
        return _ask(ActionClass.CONSEQUENTIAL, f"Upload '{name}' to {label} on {site}.", "upload")

    href = _href_decision(str(element.get("href") or ""), policy)
    if href is not None:
        return href

    if tool == "browser_download":
        if policy.download != "auto":
            return _ask(ActionClass.CONSEQUENTIAL, f"Download the file behind {label} from {site} into NikkiDownloads.", "download")
        if _cross_origin(origin, ctx):
            return _ask(ActionClass.CONSEQUENTIAL, f"Download from {site}, a site you didn't name.", "cross_origin")
        return _allow(ActionClass.CONSEQUENTIAL, f"Downloading into NikkiDownloads from {site}.", "download")

    if tool == "browser_double_click":
        return _activation(element, page_url, policy, "Double-clicking")
    if tool == "browser_right_click":
        return _activation(element, page_url, policy, "Right-clicking")
    return _activation(element, page_url, policy, "Clicking")


_READ_DESKTOP_TOOLS = frozenset({"list_windows", "app_inspect", "app_snapshot", "app_screenshot", "app_wait", "screen_info"})
_MOUSE_TOOLS = frozenset({"mouse_click", "mouse_double_click", "mouse_drag", "draw_strokes", "mouse_scroll", "mouse_move", "mouse_right_click", "mouse_triple_click", "app_scroll"})
_MOUSE_BUTTONS = frozenset({"left", "right", "middle"})
_POINTER_MODIFIERS = frozenset({"ctrl", "shift", "alt"})
_RUN_STEPS_ALLOWED_KINDS = frozenset({
    "click", "move", "drag", "draw_strokes", "scroll", "type", "hotkey",
    "paste_text", "wait_ms", "wait_window_event", "focus", "manage",
})
_MAX_PASTE_TEXT_BYTES = 64_000
_MAX_RUN_STEPS = 32
_MAX_WAIT_MS = 500
_MAX_BATCH_WAIT_MS = 6_000
_SECRET_VALUE_RE = re.compile(
    r"(?:\b(?:api[_ -]?key|bearer|private[_ -]?key|access[_ -]?key|auth[_ -]?token|passwd|passcode|password)\s*[:=]"
    r"|\bbearer\s+[A-Za-z0-9._~+/=-]{12,}"
    r"|\b(?:sk|pk|ghp|gho|glpat|xoxb|xoxp|xoxa)[-_][A-Za-z0-9_-]{12,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bAIza[0-9A-Za-z_-]{20,}\b)",
    re.IGNORECASE,
)
from nikki.core.default_browser import PRIVATE_BROWSER_STEMS

_SENSITIVE_CHROME_STEMS = frozenset({
    "consent", "logonui", "credentialuibroker", "lockapp", "taskmgr", "regedit",
    "mmc", "secpol", "gpedit", "nikki",
}) | PRIVATE_BROWSER_STEMS
_SENSITIVE_CHROME_CLASSES = frozenset({"Shell_TrayWnd", "Progman", "WorkerW", "Credential Dialog Xaml Host"})
_SENSITIVE_TITLE_RE = re.compile(
    r"\b(user account control|windows security|credential|sign.?in|lock screen|"
    r"task manager|registry editor|nikki|google chrome|microsoft edge|mozilla firefox|brave)\b",
    re.IGNORECASE,
)
_SHELL_META_RE = re.compile(r"[;&|><`\r\n]|\$\(")
_SHELL_FORBIDDEN_RE = re.compile(
    r"(?:"
    r"\brm\s+-[a-z]*[rf][a-z]*\b|"
    r"\b(?:del|erase)\s+[^\r\n]*/[sq]\b|"
    r"\b(?:rmdir|rd)\s+[^\r\n]*/s\b|"
    r"\bremove-item\b[^\r\n]*(?:-recurse|-force)|"
    r"\b(?:format|diskpart|bcdedit|bootrec|vssadmin|wbadmin)\b|"
    r"\breg\s+(?:delete|add|import|save|restore)\b|\bregedit\b|"
    r"\bnet\s+(?:user|localgroup|accounts|share)\b|"
    r"\b(?:icacls|takeown|cacls|schtasks)\b|\bsc\s+(?:delete|config|stop)\b|"
    r"\b(?:shutdown|restart-computer|stop-computer|logoff)\b|"
    r"(?:-enc\b|-encodedcommand\b|\binvoke-expression\b|\biex\b)|"
    r"\b(?:curl|wget|irm|invoke-webrequest)\b[^\r\n]*\|\s*(?:sh|bash|zsh|pwsh|powershell|cmd|iex)\b|"
    r"\b(?:dd\s+if=|mkfs|fdisk|certutil\s+-urlcache|bitsadmin\s+/transfer)\b|"
    r"\bchmod\s+-r\s+777\s+/|\bchown\s+-r\s+/|:\(\)\s*\{|"
    r"\btaskkill\s+/f\s+/im\s+(?:lsass|csrss|svchost|wininit)\b|"
    r"(?:^|[\s/\\])(?:\.env(?:\.|$)|\.ssh(?:[/\\]|$)|id_rsa\b|id_ed25519\b)"
    r")",
    re.IGNORECASE,
)
_SHELL_READ_SIMPLE = frozenset({
    "ls", "dir", "pwd", "whoami", "hostname", "uname", "ver", "which", "where",
    "get-location", "get-childitem", "gci", "test-path", "get-command",
    "cat", "type", "head", "tail", "get-content", "grep", "rg", "select-string", "findstr", "echo",
})
_GIT_READ_SUBCMDS = frozenset({"status", "diff", "log", "show", "rev-parse", "ls-files"})
_GIT_BRANCH_WRITE_FLAGS = frozenset({
    "-d", "-D", "-m", "-M", "-c", "-C", "-f", "-u", "--delete", "--force", "--move",
    "--copy", "--set-upstream-to", "--unset-upstream", "--edit-description",
})


_MAX_VIRTUAL_COORD = 100_000


def _valid_coord(val: Any) -> Optional[float]:
    if val is None or isinstance(val, (bool, str, bytes)):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or abs(num) > _MAX_VIRTUAL_COORD:
        return None
    return num


def _is_sensitive_chrome_text(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    norm = raw.lower().removesuffix(".exe").strip()
    if norm in _SENSITIVE_CHROME_STEMS or norm in ("taskbar", "shell_traywnd", "uac"):
        return True
    return bool(_SENSITIVE_TITLE_RE.search(raw))


def _validate_modifiers_arg(args: Mapping[str, Any]) -> Optional[PolicyDecision]:
    if "modifiers" not in args or args.get("modifiers") is None:
        return None
    raw = args.get("modifiers")
    if not isinstance(raw, (list, tuple)) or len(raw) > 3:
        return _never("Pointer modifiers must be a list of up to 3 of 'ctrl', 'shift', 'alt'.", "invalid_coords")
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            return _never("Each pointer modifier must be a string.", "invalid_coords")
        norm = item.strip().lower()
        if norm not in _POINTER_MODIFIERS or norm in seen:
            return _never(f"Invalid or duplicate pointer modifier '{norm}'.", "invalid_coords")
        seen.add(norm)
    return None


def _validate_optional_bool(args: Mapping[str, Any], key: str, label: str) -> Optional[PolicyDecision]:
    if key in args and args.get(key) is not None and not isinstance(args.get(key), bool):
        return _never(f"{label} '{key}' must be a boolean.", "invalid_args")
    return None


def _check_sensitive_target(args: Mapping[str, Any], element: Optional[Mapping[str, Any]]) -> Optional[PolicyDecision]:
    if element:
        if element.get("pid") == os.getpid():
            return _never("I never act inside Nikki's own window.", "blocked_window")
        proc = str(element.get("process") or "").strip().lower().removesuffix(".exe")
        if proc in _SENSITIVE_CHROME_STEMS:
            return _never(f"Input inside '{proc}' is not allowed.", "blocked_window")
        cls = str(element.get("class_name") or "").strip()
        if cls in _SENSITIVE_CHROME_CLASSES:
            return _never("Input on protected system chrome is not allowed.", "blocked_window")
        title = str(element.get("title") or element.get("name") or "")
        if _is_sensitive_chrome_text(title):
            return _never("Input on sensitive or browser chrome is not allowed.", "blocked_window")
    if args.get("pid") == os.getpid():
        return _never("I never act inside Nikki's own window.", "blocked_window")
    proc_arg = str(args.get("process") or "").strip().lower().removesuffix(".exe")
    if proc_arg in _SENSITIVE_CHROME_STEMS:
        return _never(f"Input inside '{proc_arg}' is not allowed.", "blocked_window")
    for field_name in ("window", "title"):
        val = str(args.get(field_name) or "").strip()
        if _is_sensitive_chrome_text(val):
            return _never(f"Input targeting '{val}' is not allowed.", "blocked_window")
    return None


def _check_paste_secret(text: str, args: Mapping[str, Any], element: Optional[Mapping[str, Any]]) -> Optional[PolicyDecision]:
    from nikki.agent.approvals import _SECRET_WORDS

    if element and (
        bool(element.get("is_protected"))
        or bool(element.get("secret"))
        or str(element.get("status") or "").strip().lower() == "protected"
    ):
        return _never("That control is a protected credential field, so I won't paste into it.", "protected_field")
    ctrl_name = str(args.get("control") or (element or {}).get("control_name") or "")
    if ctrl_name and _SECRET_WORDS.search(ctrl_name):
        return _never("I never paste into password, card, or code fields.", "protected_field")
    if looks_like_card_number(text):
        return _never("That text looks like a card number; you type those yourself.", "secret_value")
    if _SECRET_VALUE_RE.search(text):
        return _never("That text looks like a password, API key, or secret token; you paste those yourself.", "secret_value")
    return None


def _validate_stroke_list(strokes: Any) -> Optional[PolicyDecision]:
    if not isinstance(strokes, (list, tuple)) or not 1 <= len(strokes) <= 64:
        return _never("draw_strokes requires 1 to 64 strokes.", "invalid_coords")
    total_pts = 0
    for stroke in strokes:
        pts = stroke.get("points") if isinstance(stroke, Mapping) else None
        if not isinstance(pts, (list, tuple)) or len(pts) < 2:
            return _never("Each stroke requires at least 2 coordinate pairs.", "invalid_coords")
        for pt in pts:
            if not isinstance(pt, (list, tuple)) or len(pt) != 2 or _valid_coord(pt[0]) is None or _valid_coord(pt[1]) is None:
                return _never("Stroke points must be valid [x, y] virtual-desktop coordinates within ±100000.", "invalid_coords")
            total_pts += 1
    if total_pts > 512:
        return _never("draw_strokes exceeds 512 total points.", "invalid_coords")
    return None


def _paste_text_decision(action: AgentAction, element: Optional[Mapping[str, Any]], policy: Optional[AgentPolicy]) -> PolicyDecision:
    args = action.args or {}
    text = args.get("text")
    if not isinstance(text, str) or not text or "\0" in text:
        return _never("paste_text requires non-empty text without NUL bytes.", "invalid_args")
    if len(text.encode("utf-8")) > _MAX_PASTE_TEXT_BYTES:
        return _never(f"paste_text exceeds {_MAX_PASTE_TEXT_BYTES} UTF-8 bytes.", "invalid_args")
    bad_rc = _validate_optional_bool(args, "restore_clipboard", "paste_text")
    if bad_rc is not None:
        return bad_rc
    blocked_win = _check_sensitive_target(args, element)
    if blocked_win is not None:
        return blocked_win
    secret = _check_paste_secret(text, args, element)
    if secret is not None:
        return secret
    target_desc = str(args.get("window") or "that window").strip() or "that window"
    shown = mask_value(text, "paste_text", target_desc)
    return _ask(ActionClass.INPUT, f"Paste '{shown}' into {target_desc}?", "paste_text")


def _step_wait_ms(step: Mapping[str, Any]) -> int:
    kind = step.get("kind")
    if kind == "wait_ms":
        return int(step["ms"])
    if kind == "wait_window_event":
        timeout = step.get("timeout_ms")
        return timeout if type(timeout) is int else 1_500
    if kind == "type":
        delay = step.get("delay_ms")
        return len(step["text"]) * delay if type(delay) is int else 0
    return 0


def _run_steps_decision(action: AgentAction, element: Optional[Mapping[str, Any]], policy: Optional[AgentPolicy]) -> PolicyDecision:
    args = action.args or {}
    bad_soe = _validate_optional_bool(args, "stop_on_error", "run_steps")
    if bad_soe is not None:
        return bad_soe
    steps = args.get("steps")
    if not isinstance(steps, (list, tuple)) or not 1 <= len(steps) <= _MAX_RUN_STEPS:
        return _never(f"run_steps requires 1 to {_MAX_RUN_STEPS} steps.", "invalid_args")
    blocked_win = _check_sensitive_target(args, element)
    if blocked_win is not None:
        return blocked_win

    needs_committing = False
    typed: list[str] = []
    wait_ms = 0
    for idx, step in enumerate(steps):
        if not isinstance(step, Mapping):
            return _never(f"Step {idx} must be an object.", "invalid_args")
        kind = step.get("kind")
        if kind == "run_steps":
            return _never("Nested run_steps is not allowed.", "disallowed_subkind")
        if not isinstance(kind, str) or kind not in _RUN_STEPS_ALLOWED_KINDS:
            return _never(f"Action kind '{kind}' is not allowed inside run_steps.", "disallowed_subkind")

        bad_mod = _validate_modifiers_arg(step)
        if bad_mod is not None:
            return bad_mod
        for bkey in ("restore_cursor", "relative", "horizontal", "restore_clipboard", "press_enter"):
            bad_b = _validate_optional_bool(step, bkey, kind)
            if bad_b is not None:
                return bad_b

        if kind in ("click", "move", "scroll"):
            if _valid_coord(step.get("x")) is None or _valid_coord(step.get("y")) is None:
                return _never(f"Step {idx} ({kind}) requires x and y within ±100000.", "invalid_coords")
            if kind == "click":
                btn = str(step.get("button") or "").lower()
                clicks = step.get("clicks")
                if btn not in _MOUSE_BUTTONS or isinstance(clicks, bool) or not isinstance(clicks, int) or clicks not in (1, 2, 3):
                    return _never(f"Step {idx} (click) has invalid button or click count.", "invalid_coords")
            if kind == "scroll":
                delta = step.get("delta")
                if isinstance(delta, bool) or not isinstance(delta, int) or not 1 <= abs(delta) <= 100:
                    return _never(f"Step {idx} (scroll) requires nonzero integer delta bounded to ±100.", "invalid_coords")
        elif kind == "drag":
            coords = (_valid_coord(step.get("x1")), _valid_coord(step.get("y1")), _valid_coord(step.get("x2")), _valid_coord(step.get("y2")))
            if any(c is None for c in coords):
                return _never(f"Step {idx} (drag) requires x1, y1, x2, y2 within ±100000.", "invalid_coords")
            if "button" in step and step.get("button") is not None:
                btn = str(step.get("button") or "").strip().lower()
                if btn not in _MOUSE_BUTTONS:
                    return _never(f"Step {idx} (drag) has unsupported mouse button '{btn}'.", "invalid_coords")
        elif kind == "draw_strokes":
            bad_s = _validate_stroke_list(step.get("strokes"))
            if bad_s is not None:
                return bad_s
        elif kind == "paste_text":
            txt = step.get("text")
            if not isinstance(txt, str) or not txt or "\0" in txt or len(txt.encode("utf-8")) > _MAX_PASTE_TEXT_BYTES:
                return _never(f"Step {idx} (paste_text) has invalid text.", "invalid_args")
            secret = _check_paste_secret(txt, {**args, **step}, element)
            if secret is not None:
                return secret
            typed.append(f"paste '{mask_value(txt, 'paste_text')}'")
        elif kind == "type":
            txt = step.get("text")
            if not isinstance(txt, str) or "\0" in txt or len(txt) > 4_000:
                return _never(f"Step {idx} (type) has invalid text.", "invalid_args")
            if looks_like_card_number(txt) or _SECRET_VALUE_RE.search(txt):
                return _never("That step contains what looks like a card number or secret.", "secret_value")
            typed.append(f"type '{mask_value(txt, 'type')}'")
            if step.get("press_enter") or "\n" in txt or "\r" in txt:
                typed.append("press Enter")
                needs_committing = True
        elif kind == "wait_ms":
            ms = step.get("ms")
            if isinstance(ms, bool) or not isinstance(ms, int) or not 1 <= ms <= _MAX_WAIT_MS:
                return _never(f"Step {idx} (wait_ms) must be an int in 1..{_MAX_WAIT_MS}.", "invalid_args")
        elif kind == "hotkey":
            needs_committing = True
            typed.append(f"press {mask_value(step.get('keys'), 'keys')}")
        elif kind == "manage":
            if str(step.get("action") or "").strip().lower() == "close":
                needs_committing = True
                typed.append("close the window")
        wait_ms += _step_wait_ms(step)
    if wait_ms > _MAX_BATCH_WAIT_MS:
        return _never(f"run_steps may wait at most {_MAX_BATCH_WAIT_MS} ms in total.", "invalid_args")

    target_desc = _app_words(args.get("window"), element, "that window")
    if needs_committing:
        return _ask(
            ActionClass.CONSEQUENTIAL,
            f"Run {len(steps)} step(s) on {target_desc}: {'; '.join(typed)}?",
            "run_steps_committing",
        )
    if typed:
        return _ask(ActionClass.INPUT, f"Run {len(steps)} step(s) on {target_desc}: {'; '.join(typed)}?", "run_steps_typing")
    strict = policy.desktop_needs_approval if policy is not None else True
    if strict:
        return _ask(ActionClass.INPUT, f"Run {len(steps)} step(s) on {target_desc}?", "run_steps")
    return _allow(ActionClass.INPUT, f"Running {len(steps)} step(s) on {target_desc}.", "run_steps")


def _mouse_decision(action: AgentAction, element: Optional[Mapping[str, Any]], policy: Optional[AgentPolicy]) -> PolicyDecision:
    args = action.args or {}
    if action.tool != "draw_strokes":
        bad_mod = _validate_modifiers_arg(args)
        if bad_mod is not None:
            return bad_mod
    if action.tool in ("mouse_click", "mouse_scroll", "mouse_drag", "draw_strokes"):
        bad_rc = _validate_optional_bool(args, "restore_cursor", action.tool)
        if bad_rc is not None:
            return bad_rc
    if action.tool == "mouse_scroll":
        bad_h = _validate_optional_bool(args, "horizontal", action.tool)
        if bad_h is not None:
            return bad_h
    if action.tool == "mouse_move":
        bad_rel = _validate_optional_bool(args, "relative", action.tool)
        if bad_rel is not None:
            return bad_rel
    if action.tool == "draw_strokes":
        bad_strokes = _validate_stroke_list(args.get("strokes"))
        if bad_strokes is not None:
            return bad_strokes
    elif action.tool == "mouse_drag":
        coords = (_valid_coord(args.get("x1")), _valid_coord(args.get("y1")), _valid_coord(args.get("x2")), _valid_coord(args.get("y2")))
        if any(c is None for c in coords):
            return _never("Mouse drag requires valid x1, y1, x2, y2 virtual-desktop coordinates within ±100000.", "invalid_coords")
        if "button" in args and args.get("button") is not None:
            btn = str(args.get("button") or "").strip().lower()
            if btn not in _MOUSE_BUTTONS:
                return _never(f"Unsupported mouse button '{btn}'.", "invalid_coords")
    elif action.tool != "app_scroll":
        x, y = _valid_coord(args.get("x")), _valid_coord(args.get("y"))
        if x is None or y is None:
            return _never("Mouse action requires valid x and y virtual-desktop coordinates within ±100000.", "invalid_coords")
    if action.tool == "mouse_click" and "button" in args and args.get("button") is not None:
        btn = str(args.get("button") or "").lower()
        if btn not in _MOUSE_BUTTONS:
            return _never(f"Unsupported mouse button '{btn}'.", "invalid_coords")
    if action.tool == "app_scroll" and not str(args.get("window") or "").strip():
        return _never("App scroll requires a named window.", "no_window")
    named_way = action.tool == "app_scroll" and str(args.get("direction") or "").lower() in ("up", "down", "left", "right")
    if action.tool in ("mouse_scroll", "app_scroll") and not named_way:
        delta = args.get("delta")
        if delta is None or isinstance(delta, bool):
            return _never("Mouse scroll requires a numeric delta.", "invalid_coords")
        try:
            if not math.isfinite(float(delta)):
                return _never("Mouse scroll requires a finite delta.", "invalid_coords")
        except (TypeError, ValueError):
            return _never("Mouse scroll requires a numeric delta.", "invalid_coords")

    if element:
        if element.get("pid") == os.getpid():
            return _never("I never click inside Nikki's own window.", "blocked_window")
        proc = str(element.get("process") or "").strip().lower().removesuffix(".exe")
        if proc in _SENSITIVE_CHROME_STEMS:
            return _never(f"Mouse input inside '{proc}' is not allowed.", "blocked_window")
        cls = str(element.get("class_name") or "").strip()
        if cls in _SENSITIVE_CHROME_CLASSES:
            return _never("Mouse input on protected system chrome is not allowed.", "blocked_window")
        title = str(element.get("title") or element.get("name") or "")
        if _is_sensitive_chrome_text(title):
            return _never("Mouse input on sensitive or browser chrome is not allowed.", "blocked_window")

    if args.get("pid") == os.getpid():
        return _never("I never click inside Nikki's own window.", "blocked_window")
    proc_arg = str(args.get("process") or "").strip().lower().removesuffix(".exe")
    if proc_arg in _SENSITIVE_CHROME_STEMS:
        return _never(f"Mouse input inside '{proc_arg}' is not allowed.", "blocked_window")
    for field_name in ("window", "title"):
        val = str(args.get(field_name) or "").strip()
        if _is_sensitive_chrome_text(val):
            return _never(f"Mouse input targeting '{val}' is not allowed.", "blocked_window")

    strict = policy.desktop_needs_approval if policy is not None else True
    label = action.tool.replace("_", " ")
    target_desc = _app_words(args.get("window"), element, "screen")
    if element and element.get("tag") == "desktop_control" and danger_reasons(dict(element)):
        return _ask(ActionClass.CONSEQUENTIAL, f"Confirm {label} on a sensitive control in {target_desc}?", "risky_control")
    if strict:
        return _ask(ActionClass.INPUT, f"Perform {label} on {target_desc}?", action.tool)
    return _allow(ActionClass.INPUT, f"Performing {label}.", action.tool)


def _allowed_write_roots(policy: Optional[AgentPolicy]) -> list[Path]:
    from nikki.agent import files

    folders = policy.allowed_folders if policy is not None else None
    roots = list(files.allowed_roots(folders))
    projects_dir = os.getenv("NIKKI_PROJECTS_DIR", "").strip()
    if projects_dir:
        for raw in projects_dir.split(os.pathsep):
            entry = raw.strip()
            if not entry:
                continue
            resolved = Path(entry).expanduser().resolve(strict=False)
            if not files._is_unsafe_root(resolved) and resolved not in roots:
                roots.append(resolved)
    return roots


def _file_write_decision(tool: str, args: Mapping[str, Any], policy: Optional[AgentPolicy]) -> PolicyDecision:
    from nikki.agent import files
    from nikki.agent.agent_common import EXECUTABLE_EXTS

    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return _never("Which file should I write?", "no_file")

    raw_parts = [p.lower() for p in raw_path.replace("\\", "/").split("/") if p and p != "."]
    if ".git" in raw_parts:
        return _never("Modifying .git files is not allowed.", "forbidden_path")
    raw_name = Path(raw_path).name.lower()
    if raw_name == ".env" or raw_name.startswith(".env."):
        return _never("Modifying .env files is not allowed.", "forbidden_path")

    p = Path(raw_path).expanduser()
    if not p.is_absolute():
        p = files.home() / raw_path.replace("\\", "/").lstrip("/")
    resolved = p.resolve(strict=False)

    if any(part.lower() == ".git" for part in resolved.parts):
        return _never("Modifying .git files is not allowed.", "forbidden_path")
    res_name = resolved.name.lower()
    if res_name == ".env" or res_name.startswith(".env."):
        return _never("Modifying .env files is not allowed.", "forbidden_path")
    if resolved.suffix.lower() in EXECUTABLE_EXTS:
        return _never(f"'{resolved.name}' is an executable or script type, so I won't write it.", "blocked_file_type")
    if files._is_unsafe_root(resolved):
        return _never("Writing inside protected system folders is not allowed.", "outside_allowed_folders")

    roots = _allowed_write_roots(policy)
    if not any(files._inside(resolved, r) for r in roots):
        return _never("That path is outside allowed folders.", "outside_allowed_folders")
    if resolved.exists() and resolved.is_dir():
        return _never(f"'{resolved.name}' is a folder, not a file.", "not_a_file")

    if tool == "edit_file":
        return _ask(ActionClass.CONSEQUENTIAL, f"Edit '{resolved.name}'?", "edit_file")
    if bool(args.get("overwrite")) or resolved.exists():
        return _ask(ActionClass.CONSEQUENTIAL, f"Overwrite '{resolved.name}'?", "write_file_overwrite")
    return _allow(ActionClass.INPUT, f"Create '{resolved.name}'.", "write_file")


def _classify_shell_tier(command: str) -> str:
    cmd = str(command or "").strip()
    if not cmd:
        return "forbidden"
    if _SHELL_FORBIDDEN_RE.search(cmd):
        return "forbidden"
    if _SHELL_META_RE.search(cmd) or re.search(r"(?i)(?:\benv:|%[A-Za-z_][A-Za-z0-9_]*%)", cmd):
        return "system"
    try:
        tokens = shlex.split(cmd, posix=(os.name != "nt"))
    except ValueError:
        tokens = cmd.split()
    if not tokens:
        return "forbidden"
    exe = Path(tokens[0]).name.lower().removesuffix(".exe")
    rest = tokens[1:]
    if exe in _SHELL_READ_SIMPLE:
        return "read"
    if exe == "git" and rest:
        sub = rest[0].lower()
        if sub in _GIT_READ_SUBCMDS:
            return "read"
        if sub == "branch" and not any(t in _GIT_BRANCH_WRITE_FLAGS or t.lower() in _GIT_BRANCH_WRITE_FLAGS for t in rest[1:]):
            return "read"
        if sub == "remote" and (not rest[1:] or rest[1:] == ["-v"] or rest[1:] == ["show"]):
            return "read"
    if exe in ("python", "python3", "node", "npm") and rest in (["--version"], ["-v"], ["-V"]):
        return "read"
    if exe == "pip" and rest and rest[0].lower() in ("list", "show", "--version"):
        return "read"
    if exe == "npm" and rest and rest[0].lower() in ("list", "ls", "view"):
        return "read"
    if exe == "pytest" and any(t in ("--collect-only", "--version", "-V") for t in rest) and "-c" not in rest:
        return "read"
    return "system"


def _shell(action: AgentAction, policy: Optional[AgentPolicy] = None) -> PolicyDecision:
    if action.tool != "shell_exec":
        return _never(f"'{action.tool}' isn't a shell tool.", "unknown_tool")
    args = action.args or {}
    cmd = str(args.get("command") or "").strip()
    if not cmd:
        return _never("Which shell command should I run?", "no_command")

    cwd = str(args.get("cwd") or "").strip()
    if cwd:
        resolved_cwd = Path(cwd).expanduser().resolve(strict=False)
        cwd_parts = {p.lower() for p in resolved_cwd.parts}
        unsafe_cwd = {"windows", "program files", "program files (x86)", "programdata", ".ssh", ".gnupg"}
        if resolved_cwd == resolved_cwd.parent or (cwd_parts & unsafe_cwd):
            return _never("Running shell commands in protected system directories is not allowed.", "forbidden_cwd")

    if _SHELL_FORBIDDEN_RE.search(cmd):
        return _never("That shell command is blocked for safety.", "forbidden_command")

    tier = _classify_shell_tier(cmd)
    try:
        from nikki.agent.shell import classify_shell_command

        ext_tier = str(classify_shell_command(cmd) or "").lower()
        if ext_tier == "forbidden":
            tier = "forbidden"
        elif ext_tier == "read" and not _SHELL_META_RE.search(cmd):
            tier = "read"
        elif ext_tier in ("build_test", "system") and tier == "read":
            tier = "system"
    except ImportError:
        pass

    if tier == "forbidden":
        return _never("That shell command is blocked for safety.", "forbidden_command")
    if tier == "read":
        return _allow(ActionClass.READ, f"Running read-only command '{cmd[:80]}'.", "shell_read")
    return _ask(ActionClass.SYSTEM, f"Run shell command '{cmd}'?", "shell_exec")


def _files(action: AgentAction, policy: Optional[AgentPolicy] = None) -> PolicyDecision:
    if action.tool in (
        "move_file", "find_files", "copy_file", "move_any", "rename_file", "recycle_file",
        "write_file", "edit_file",
        "excel_build_tsv", "excel_build_xlsx", "word_build_docx", "powerpoint_build_pptx",
        "office_recalc",
    ):
        return _windows(action, policy)
    return _never(f"'{action.tool}' isn't a file tool.", "unknown_tool")


_SECRET_FIELD_RE = re.compile(
    r"\b(?:pass ?words?|pass ?code|pass ?phrase|pin|cvv|cvc|otp|one[- ]?time (?:code|password)|security code|"
    r"card number|secret(?: key)?|api key|private key|recovery (?:key|code|phrase)|seed phrase)\b",
    re.IGNORECASE,
)
_SEARCH_FIELD_RE = re.compile(r"\b(?:search|find|filter|look for)\b", re.IGNORECASE)


def _app_words(raw: Any, element: Optional[Mapping[str, Any]], fallback: str) -> str:
    text = str(raw or "").strip()
    if text.isdecimal() and element:
        from nikki.agent.app_surface import app_name

        return app_name(element)
    return text or fallback


def _is_real_control(element: Optional[Mapping[str, Any]]) -> bool:
    return bool(element) and element.get("tag") == "desktop_control" and "surface_kind" in element


def _shell_window(element: Mapping[str, Any]) -> bool:
    from nikki.agent.app_surface import SHELL_STEMS

    return str(element.get("process") or "").strip().lower().removesuffix(".exe") in SHELL_STEMS


def _control_decision(action: AgentAction, element: Mapping[str, Any], policy: Optional[AgentPolicy]) -> Optional[PolicyDecision]:
    from nikki.agent import app_surface
    from nikki.automation import ui_policy

    args, tool = action.args or {}, action.tool
    app, label = app_surface.app_name(element), app_surface.label_of(element)
    named = f"{element.get('name') or ''} {element.get('near') or ''}"
    if element.get("is_protected") and tool != "app_scroll":
        return _never("That's a private field, so I leave it to you.", "protected_field")
    entry = tool == "app_type" or (tool == "app_set" and element.get("role") in ("edit", "doc", "combo", "spin"))
    if entry:
        text = str(args.get("text") if tool == "app_type" else args.get("value") or "")
        if _SECRET_FIELD_RE.search(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", f"{named} {element.get('automation_id') or ''}")):
            return _never("I never type into password, card or code fields. That one is yours.", "secret_field")
        if looks_like_card_number(text) or _SECRET_VALUE_RE.search(text):
            return _never("That text looks like a card number or a secret; you type those yourself.", "secret_value")
        if _shell_window(element):
            return _ask(ActionClass.CONSEQUENTIAL, f"Type '{mask_value(text, named)}' into {app}? It can run as a command.",
                        "app_type_shell")
        if args.get("submit") and not _SEARCH_FIELD_RE.search(f"{named} {element.get('automation_id') or ''}"):
            return _ask(ActionClass.CONSEQUENTIAL, f"Type '{mask_value(text, named)}' into {label} in {app} and press Enter?",
                        "app_type_submit")
        return None
    if tool == "app_drag":
        if str(element.get("process") or "") == "explorer" or danger_reasons(
                {"name": element.get("drop_name"), "role": "button"}) or ui_policy.is_destructive(str(element.get("drop_name") or "")):
            return _ask(ActionClass.CONSEQUENTIAL,
                        f"Drag {label} onto '{str(element.get('drop_name') or 'there')[:60]}' in {app}?", "app_drag_risky")
        return None
    if tool == "app_click" and str(args.get("how") or "") in ("hover", "right"):
        return None
    if tool in ("app_click", "app_set") and element.get("role") in app_surface.COMMAND_ROLES:
        words = str(element.get("name") or "")
        if ui_policy.is_destructive(words) or danger_reasons({"name": words, "role": "button"}):
            return _ask(ActionClass.CONSEQUENTIAL, f"Click {label} in {app}?", "app_click_risky")
    if tool == "app_click" and element.get("role") == "item" and str(args.get("how") or "") in ("double", "open") and (
            _RUNS_CODE_RE.search(str(element.get("name") or ""))):
        return _ask(ActionClass.CONSEQUENTIAL, f"Run {label}?", "app_open_program")
    return None


_RUNS_CODE_RE = re.compile(r"\.(?:exe|msi|msix|bat|cmd|ps1|vbs|js|jse|wsf|scr|com|reg|lnk|jar|hta|cpl)\b", re.IGNORECASE)


def _windows(action: AgentAction, policy: Optional[AgentPolicy] = None, element: Optional[Mapping[str, Any]] = None) -> PolicyDecision:
    folders = policy.allowed_folders if policy is not None else None
    if action.tool in ("write_file", "edit_file"):
        return _file_write_decision(action.tool, action.args or {}, policy)
    if action.tool == "excel_build_tsv":
        return _allow(ActionClass.INPUT, "Build formula-safe Excel TSV data.", "excel_build_tsv")
    if action.tool in ("excel_build_xlsx", "word_build_docx", "powerpoint_build_pptx"):
        return _file_write_decision("write_file", action.args or {}, policy)
    if action.tool == "excel_paste_live":
        from nikki.agent.workflow_store import args_contain_secret

        args = action.args or {}
        if args_contain_secret(args):
            return _never("That table looks like it contains a secret or card number; paste those yourself.", "secret_value")
        win = str(args.get("window") or "spreadsheet").strip()
        cell = str(args.get("target_cell") or "").strip()
        where = f" at {cell}" if cell else ""
        return _ask(ActionClass.CONSEQUENTIAL, f"Paste table rows into {win}{where} and verify readback?", "excel_paste_live")
    if action.tool == "office_recalc":
        args = action.args or {}
        if not bool(args.get("save", True)):
            return _allow(ActionClass.READ, "Recalculate spreadsheet formulas (read-only).", "office_recalc")
        return _file_write_decision("edit_file", args, policy)
    if action.tool == "office_edit_open":
        from nikki.agent.workflow_store import args_contain_secret

        args = action.args or {}
        sub = str(args.get("action") or "").strip().lower()
        app_label = str(args.get("app") or "Office").strip().title()
        if sub in ("read_cells", "read_text", "read_slides"):
            return _allow(ActionClass.READ, f"Read open {app_label} document.", "office_read_open")
        if args_contain_secret(args):
            return _never("That edit appears to contain a secret or card number; enter those yourself.", "secret_value")
        save_note = " and save" if bool(args.get("save", False)) else ""
        return _ask(ActionClass.CONSEQUENTIAL, f"Edit open {app_label} document ({sub}){save_note}?", "office_edit_open")
    if action.tool == "explorer_plan_drop":
        return _ask(ActionClass.CONSEQUENTIAL, "Plan File Explorer drag-and-drop move?", "explorer_plan_drop")
    if action.tool == "shell_exec":
        return _shell(action, policy)
    if action.tool == "package_install":
        from nikki.agent import apps

        args = action.args or {}
        mgr, pkg, err = apps.validate_package_install(args.get("manager"), args.get("package"))
        if err is not None or mgr is None or pkg is None:
            code, msg = err or ("invalid_package", "Invalid package specification.")
            return _never(msg, code)
        dry_tag = " (dry run)" if bool(args.get("dry_run", False)) else ""
        return _ask(ActionClass.SYSTEM, f"Install package '{pkg}' via {mgr}{dry_tag}?", "package_install")
    if action.tool in _MOUSE_TOOLS:
        return _mouse_decision(action, element, policy)
    if action.tool == "paste_text":
        return _paste_text_decision(action, element, policy)
    if action.tool == "run_steps":
        return _run_steps_decision(action, element, policy)
    if action.tool == "move_file":
        from nikki.agent import files
        from nikki.agent.agent_common import AgentError

        args = action.args or {}
        try:
            src, target = files.resolve_move(str(args.get("source") or ""), str(args.get("destination") or ""))
        except AgentError as exc:
            return _never(exc.message, exc.code)
        return _allow(ActionClass.INPUT, f"Moving {src.name} to {target.parent.name}; it can be moved back.", "move_file")
    if action.tool in ("find_files", "copy_file", "move_any", "rename_file", "recycle_file"):
        from nikki.agent import files
        from nikki.agent.agent_common import AgentError

        args = action.args or {}
        try:
            if action.tool == "find_files":
                files._resolve_in_allowed(str(args.get("folder") or "Downloads"), must_exist=True, allow_dir=True, folders=folders)
                return _allow(ActionClass.READ, "Listing files in allowed folder.", "find_files")
            if action.tool in ("copy_file", "move_any"):
                src = files._resolve_in_allowed(str(args.get("source") or ""), must_exist=True, allow_dir=False, folders=folders)
                files._resolve_in_allowed(str(args.get("destination") or ""), must_exist=False, allow_dir=True, folders=folders)
                verb = "Copying" if action.tool == "copy_file" else "Moving"
                return _allow(ActionClass.INPUT, f"{verb} {src.name}; it can be undone.", action.tool)
            if action.tool == "rename_file":
                src = files._resolve_in_allowed(str(args.get("source") or ""), must_exist=True, allow_dir=False, folders=folders)
                return _allow(ActionClass.INPUT, f"Renaming {src.name}; it can be undone.", "rename_file")
            src = files._resolve_in_allowed(str(args.get("path") or ""), must_exist=True, allow_dir=False, folders=folders)
            return _ask(ActionClass.DESTRUCTIVE, f"Send '{src.name}' to the Recycle Bin?", "recycle_file")
        except AgentError as exc:
            return _never(exc.message, exc.code)
    if action.tool in _READ_DESKTOP_TOOLS:
        return _allow(ActionClass.READ, "Inspecting open windows." if action.tool == "list_windows" else "Inspecting window contents.", action.tool)
    if action.tool == "window_manage":
        args = action.args or {}
        app = _app_words(args.get("app"), element, "that app")
        act = str(args.get("action") or "").lower()
        if act not in ("focus", "minimize", "maximize", "restore", "snap"):
            return _never(f"'{act}' isn't a window action I know.", "unknown_tool")
        strict = policy.desktop_needs_approval if policy is not None else True
        if strict:
            return _ask(ActionClass.NAVIGATE, f"Manage {app} ({act})?", "window_manage_strict")
        return _allow(ActionClass.NAVIGATE, f"Managing {app} ({act}).", "window_manage")
    if action.tool == "app_hotkey":
        args = action.args or {}
        app = _app_words(args.get("window"), element, "that app")
        raw_keys = args.get("keys")
        keys_str = "+".join(str(k) for k in raw_keys) if isinstance(raw_keys, list) else str(raw_keys or "")
        return _ask(ActionClass.CONSEQUENTIAL, f"Press shortcut '{keys_str}' in {app}?", "app_hotkey")
    if action.tool == "app_send_keys":
        args = action.args or {}
        app = _app_words(args.get("window"), element, "that app")
        raw_text = str(args.get("text") or "")
        if looks_like_card_number(raw_text):
            return _never("That text looks like a card number; you type those yourself.", "secret_value")
        text = mask_value(raw_text, app)
        return _ask(ActionClass.INPUT, f"Send keys '{text}' to {app}?", "app_send_keys")
    if action.tool in ("app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type", "app_set", "app_drag"):
        from nikki.automation import ui_policy

        args = action.args or {}
        strict = policy.desktop_needs_approval if policy is not None else True
        app = _app_words(args.get("app") or args.get("window"), element, "that app")
        real = _is_real_control(element)
        if real:
            tighter = _control_decision(action, element, policy)
            if tighter is not None:
                return tighter
            args = {**args, "control": str(element.get("name") or element.get("near") or "that control")[:80]}
        elif action.tool in ("app_set", "app_drag"):
            return _never("I couldn't see that control.", "no_element")
        if action.tool == "app_drag":
            if strict:
                return _ask(ActionClass.INPUT, f"Drag '{args['control']}' in {app}?", "app_drag_strict")
            return _allow(ActionClass.INPUT, f"Dragging '{args['control']}'.", "app_drag")
        if action.tool == "app_set":
            value = mask_value(args.get("value"), args["control"])
            if strict or (policy is not None and policy.fill_needs_approval):
                return _ask(ActionClass.INPUT, f"Set '{args['control']}' in {app} to '{value}'?", "app_set_strict")
            return _allow(ActionClass.INPUT, f"Setting '{args['control']}'.", "app_set")
        if action.tool == "app_open" and _is_sensitive_launch_app(app):
            return _never(
                f"{app} is a protected system, shell, or credential tool, so I won't open it.",
                "app_not_allowed",
            )
        if action.tool == "app_open" and _is_approval_gated_launch_app(app):
            return PolicyDecision(
                ActionClass.CONSEQUENTIAL,
                True,
                True,
                f"Open {app} (dev/admin tool)?",
                "app_open_dev_admin",
                "high",
            )
        if (
            action.tool == "app_open"
            and policy is not None
            and tuple(policy.launch_apps) != DEFAULT_LAUNCH_APPS
            and not policy.may_launch(app)
        ):
            return _never(
                f"{app} isn't on the list of apps I may open. You can add it in Hub, Tasks, Safety.",
                "app_not_allowed",
            )
        if action.tool in ("app_open", "app_focus"):
            if strict:
                verb = "Open" if action.tool == "app_open" else "Switch to"
                return _ask(ActionClass.NAVIGATE, f"{verb} {app}?", f"{action.tool}_strict")
            return _allow(ActionClass.NAVIGATE, f"Running {action.tool}.", action.tool)
        if action.tool == "app_controls":
            return _allow(ActionClass.READ, "Listing window controls.", "app_controls")
        if action.tool == "app_close":
            return _ask(ActionClass.CONSEQUENTIAL, f"Close {app}?", "app_close")
        if action.tool == "app_click":
            if element and (
                bool(element.get("is_protected"))
                or str(element.get("status") or "").strip().lower() == "protected"
            ):
                return _never(
                    "That control is a protected credential field, so I won't click it.",
                    "protected_field",
                )
            ctrl = str(args.get("control") or "that control")
            if real and str((action.args or {}).get("how") or "") in ("hover", "right") and not strict:
                return _allow(ActionClass.INPUT, f"Pointing at '{ctrl}'.", "app_click")
            if "desired_state" in args:
                state = args["desired_state"]
                if state not in ("checked", "unchecked", "selected", "expanded", "collapsed") or (
                        ui_policy.is_destructive(ctrl) and not (real and element.get("role") not in ("btn", "link", "menu", "ctrl"))):
                    return _never("I can't set that control state.", "invalid_state")
                if strict or (policy is not None and policy.click_needs_approval):
                    return _ask(ActionClass.INPUT, f"Set '{ctrl}' in {app} to {state}?", "app_control_state")
                return _allow(ActionClass.INPUT, f"Setting '{ctrl}' to {state}.", "app_control_state")
            if ui_policy.is_destructive(ctrl) or ui_policy.is_destructive(str((action.args or {}).get("control") or "")):
                return _ask(ActionClass.CONSEQUENTIAL, f"Click '{ctrl}' in {app}?", "app_click_risky")
            if strict:
                return _ask(ActionClass.INPUT, f"Click '{ctrl}' in {app}?", "app_click_strict")
            if policy is not None and policy.click_needs_approval:
                return _ask(ActionClass.INPUT, f"Click '{ctrl}'?", "app_click")
            return _allow(ActionClass.INPUT, f"Clicking '{ctrl}'.", "app_click")
        ctrl = str(args.get("control") or "that field")
        if strict:
            text = mask_value(args.get("text"), ctrl)
            return _ask(ActionClass.INPUT, f"Type '{text}' into '{ctrl}' in {app}?", "app_type_strict")
        if policy is not None and policy.fill_needs_approval:
            return _ask(ActionClass.INPUT, f"Type into '{ctrl}'?", "app_type")
        return _allow(ActionClass.INPUT, f"Typing into '{ctrl}'.", "app_type")
    if action.tool in ("clipboard_read", "clipboard_write"):
        strict = policy.desktop_needs_approval if policy is not None else True
        if action.tool == "clipboard_read":
            if strict:
                return _ask(ActionClass.READ, "Read the clipboard?", "clipboard_read_strict")
            return _allow(ActionClass.READ, "Reading the clipboard.", "clipboard_read")
        if strict:
            args = action.args or {}
            text = mask_value(args.get("text"), "clipboard")
            return _ask(ActionClass.INPUT, f"Copy '{text}' to the clipboard?", "clipboard_write_strict")
        return _allow(ActionClass.INPUT, "Copying text to the clipboard.", "clipboard_write")
    if action.tool.startswith("overlay_"):
        return _overlay(action)
    from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode

    from nikki.agent import tool_registry

    spec = tool_registry.spec_for(action.tool)
    mode = RiskEngine.evaluate(action.tool, dict(action.args or {}))
    if mode == RiskMode.READ_ONLY:
        cls = spec.action_class if spec.action_class not in COMMITTING else ActionClass.INPUT
        if cls == ActionClass.READ:
            return _allow(ActionClass.READ, f"Reading with {action.tool}.")
        return _allow(cls, f"Running {action.tool}.")
    if mode == RiskMode.REVERSIBLE:
        if action.tool == "run_project_tests":
            from nikki.core.mcp.security.confirmation_manager import project_tests_prompt

            return _ask(ActionClass.SYSTEM, project_tests_prompt(dict(action.args or {})), "system")
        if spec.action_class == ActionClass.SYSTEM:
            return _ask(ActionClass.SYSTEM, f"{action.tool} changes a system setting.", "system")
        return _allow(ActionClass.INPUT, f"Running {action.tool}; it can be undone.")
    return _ask(ActionClass.DESTRUCTIVE, f"{action.tool} can't be undone.", "destructive")


def _has_control_chars(text: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def _user_browser(action: AgentAction, element: Optional[Mapping[str, Any]], policy: AgentPolicy) -> PolicyDecision:
    from nikki.agent.approvals import _SECRET_WORDS
    from nikki.agent.agent_common import ALLOWED_KEYS

    args = action.args or {}
    tool = action.tool
    if tool == "mybrowser_tabs":
        act = str(args.get("action") or "list").strip().lower()
        target_desc = mask_value(str(args.get("window") or "your browser").strip() or "your browser", "window")
        if act == "list":
            return _ask(ActionClass.READ, f"List open tabs in {target_desc}?", "mybrowser_tabs_list_uia")
        if act == "select":
            raw_query = args.get("query") if "query" in args else args.get("title")
            if not isinstance(raw_query, str) or _has_control_chars(raw_query):
                return _never("Tab query must be a non-empty string without control characters.", "invalid_args")
            query = raw_query.strip()
            if not query or len(query) > 120:
                return _never("Tab query length must be between 1 and 120 characters.", "invalid_args")
            shown = mask_value(query, "tab_title")
            return _ask(ActionClass.NAVIGATE, f"Switch to tab '{shown}' in {target_desc}?", "mybrowser_tabs_select_uia")
        if act == "close":
            return _ask(ActionClass.NAVIGATE, "Close the tab I opened in your browser?", "mybrowser_tabs_close_uia")
        if act != "new":
            return _never(f"Tab action '{act}' isn't something I can do in your browser.", "not_supported")
        tool = "mybrowser_navigate"
    if tool in ("mybrowser_snapshot", "mybrowser_screenshot", "mybrowser_wait"):
        return _allow(ActionClass.READ, "Looking at your browser.", tool)
    if tool in ("mybrowser_back", "mybrowser_scroll", "mybrowser_hover"):
        return _allow(ActionClass.NAVIGATE, "Moving around your browser.", tool)
    if tool == "mybrowser_navigate":
        url = str(args.get("url") or "")
        blocked = _url_decision(url, policy)
        if blocked is not None:
            return blocked
        if policy.desktop_needs_approval:
            return _ask(ActionClass.NAVIGATE, f"Open {url} in your browser?", "mybrowser_navigate")
        return _allow(ActionClass.NAVIGATE, f"Opening {url} in your browser.", "mybrowser_navigate")
    if tool == "mybrowser_press":
        key = str(args.get("key") or "")
        if key not in ALLOWED_KEYS:
            return _never(f"I only press simple keys in your browser, not '{key}'.", "key_not_allowed")
        if key in ("Enter", "Control+Enter", "Shift+Enter"):
            return _ask(ActionClass.CONSEQUENTIAL, f"Press {key} in your browser? It may submit a form.", "mybrowser_enter")
        if policy.desktop_needs_approval:
            return _ask(ActionClass.INPUT, f"Press {key} in your browser?", "mybrowser_press")
        return _allow(ActionClass.INPUT, f"Pressing {key}.", "mybrowser_press")
    if tool in ("mybrowser_click", "mybrowser_type", "mybrowser_select"):
        if not element:
            return _never("I couldn't see that element in your browser.", "no_element")
        label = _label(element)
        if tool == "mybrowser_type":
            if element.get("is_protected") or _SECRET_WORDS.search(str(element.get("name") or "")):
                return _never("I never type into password, card or code fields in your browser.", "secret_field")
            text = mask_value(args.get("text"), label)
            return _ask(ActionClass.INPUT, f"Type '{text}' into {label} in your browser?", "mybrowser_type")
        if tool == "mybrowser_select":
            if element.get("is_protected") or _SECRET_WORDS.search(str(element.get("name") or "")):
                return _never("I never change security, card or code fields in your browser.", "secret_field")
            option = mask_value(args.get("option"), label)
            return _ask(ActionClass.INPUT, f"Choose '{option}' in {label} in your browser?", "mybrowser_select")
        if element.get("is_submit") or element.get("is_risky") or danger_reasons(dict(element)):
            return _ask(ActionClass.CONSEQUENTIAL, f"Click {label} in your browser? It may submit, send, buy or delete something.",
                        "mybrowser_click_risky")
        return _ask(ActionClass.INPUT, f"Click {label} in your browser?", "mybrowser_click")
    return _never(f"'{tool}' isn't a tool for your browser.", "unknown_tool")


def _overlay(action: AgentAction) -> PolicyDecision:
    from nikki.agent.overlay_tools import OVERLAY_SCHEMAS, validate_overlay_args

    if action.tool not in OVERLAY_SCHEMAS:
        return _never(f"'{action.tool}' isn't an overlay tool.", "unknown_tool")
    ok, err_code, err_msg = validate_overlay_args(action.tool, action.args or {})
    if not ok:
        return _never(err_msg, err_code)
    return _allow(ActionClass.READ, f"Showing visual guidance ({action.tool}).", action.tool)


def classify(
    action: AgentAction,
    element: Optional[Mapping[str, Any]] = None,
    context: Optional[PolicyContext] = None,
    policy: Optional[AgentPolicy] = None,
) -> PolicyDecision:
    ctx = context or PolicyContext()
    pol = policy if policy is not None else load_policy()
    if action.adapter == "browser":
        return _browser(action, element, ctx, pol)
    if action.adapter == "windows":
        return _windows(action, pol, element)
    if action.adapter == "apps" and action.tool == "package_install":
        return _windows(action, pol, element)
    if action.adapter == "files":
        return _files(action, pol)
    if action.adapter == "shell":
        return _shell(action, pol)
    if action.adapter == "user_browser":
        return _user_browser(action, element, pol)
    if action.adapter == "overlay":
        return _overlay(action)
    return _never(f"'{action.adapter}' isn't an agent adapter.", "unknown_tool")


def looks_like_human_check(text: str) -> bool:
    return bool(_CAPTCHA.search(str(text or "")))


_WALL_TITLE = re.compile(
    r"^\s*(?:client challenge|access denied|one more step|security check|verifying you are human|"
    r"just a moment|attention required)[\s.!\u2026]*(?:[|\-\u2013\u2014].*)?$",
    re.IGNORECASE,
)


def is_human_check(title: str, text: str = "") -> bool:
    title = str(title or "")
    return bool(_WALL_TITLE.search(title) or _CAPTCHA.search(title) or _CAPTCHA.search(str(text or "")[:600]))


def takeover_reason(snapshot: Mapping[str, Any]) -> str:
    refs = list(snapshot.get("refs") or [])
    blob = " ".join(
        [str(snapshot.get("title") or ""), " ".join(str(h) for h in snapshot.get("headings") or [])]
        + [str(r.get("name") or "") for r in refs]
    )
    if _CAPTCHA.search(blob):
        return "captcha"
    if any(r.get("type") == "password" for r in refs):
        return "login"
    return ""
