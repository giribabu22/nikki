"""Decides what each agent action is and whether it may run, needs the
user's OK, or is never allowed. The model picks a tool and a ref; this
module looks only at what the server says that ref is, the page it is on
and the user's policy file."""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from nikki.agent import net_guard
from nikki.agent.approvals import mask_value
from nikki.agent.danger import danger_reasons, is_clickable
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.policy_file import load as load_policy
from nikki.agent.schemas import COMMITTING, ActionClass, AgentAction, PolicyDecision

READ_TOOLS = frozenset({"browser_snapshot", "browser_read", "browser_status", "browser_inspect", "browser_screenshot"})
ELEMENT_TOOLS = frozenset({"browser_click", "browser_fill", "browser_select", "browser_download", "browser_upload"})
SUBMIT_TOOLS = frozenset({"browser_click", "browser_press"})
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
    from nikki.agent.browser_session import normalize_url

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

    if tool == "browser_press":
        key = str(args.get("key") or "")
        if key not in ("Enter", "Space"):
            return _allow(ActionClass.INPUT, f"Pressing {key}.")
        if not args.get("ref"):
            return _ask(ActionClass.CONSEQUENTIAL, f"Pressing {key} without knowing what has focus could submit a form.", "enter_unknown_focus")
        if not element:
            return _never("I need a fresh look at that element first.", "element_unknown")
        page_url = _page_url(element, ctx)
        if key == "Enter" and not element.get("search_form") and (element.get("form_action") or element.get("submit")):
            site = _site(net_guard.origin(page_url))
            return _ask(ActionClass.CONSEQUENTIAL, f"Pressing Enter in {_label(element)} submits the form on {site}.", "enter_in_form")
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

    return _activation(element, page_url, policy, "Clicking")


def _windows(action: AgentAction, policy: Optional[AgentPolicy] = None) -> PolicyDecision:
    folders = policy.allowed_folders if policy is not None else None
    if action.tool == "move_file":
        from nikki.agent import files
        from nikki.agent.browser_session import AgentError

        args = action.args or {}
        try:
            src, target = files.resolve_move(str(args.get("source") or ""), str(args.get("destination") or ""))
        except AgentError as exc:
            return _never(exc.message, exc.code)
        return _allow(ActionClass.INPUT, f"Moving {src.name} to {target.parent.name}; it can be moved back.", "move_file")
    if action.tool in ("find_files", "copy_file", "move_any", "rename_file", "recycle_file"):
        from nikki.agent import files
        from nikki.agent.browser_session import AgentError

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
    if action.tool in ("list_windows", "app_inspect"):
        return _allow(ActionClass.READ, "Inspecting open windows." if action.tool == "list_windows" else "Inspecting window contents.", action.tool)
    if action.tool == "window_manage":
        args = action.args or {}
        app = str(args.get("app") or "that app")
        act = str(args.get("action") or "").lower()
        if act not in ("focus", "minimize", "maximize", "restore", "snap"):
            return _never(f"'{act}' isn't a window action I know.", "unknown_tool")
        return _allow(ActionClass.NAVIGATE, f"Managing {app} ({act}).", "window_manage")
    if action.tool == "app_hotkey":
        args = action.args or {}
        app = str(args.get("window") or "that app")
        raw_keys = args.get("keys")
        keys_str = "+".join(str(k) for k in raw_keys) if isinstance(raw_keys, list) else str(raw_keys or "")
        return _ask(ActionClass.CONSEQUENTIAL, f"Press shortcut '{keys_str}' in {app}?", "app_hotkey")
    if action.tool == "app_send_keys":
        args = action.args or {}
        app = str(args.get("window") or "that app")
        raw_text = str(args.get("text") or "")
        if looks_like_card_number(raw_text):
            return _never("That text looks like a card number; you type those yourself.", "secret_value")
        text = mask_value(raw_text, app)
        return _ask(ActionClass.INPUT, f"Send keys '{text}' to {app}?", "app_send_keys")
    if action.tool in ("app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type"):
        from nikki.automation import ui_policy

        args = action.args or {}
        strict = policy.desktop_needs_approval if policy is not None else True
        app = str(args.get("app") or args.get("window") or "that app")
        if action.tool == "app_open" and policy is not None and not policy.may_launch(app):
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
            ctrl = str(args.get("control") or "that control")
            if ui_policy.is_destructive(ctrl):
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
        if action.tool == "clipboard_read":
            return _allow(ActionClass.READ, "Reading the clipboard.", "clipboard_read")
        return _allow(ActionClass.INPUT, "Copying text to the clipboard.", "clipboard_write")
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
        if spec.action_class == ActionClass.SYSTEM:
            return _ask(ActionClass.SYSTEM, f"{action.tool} changes a system setting.", "system")
        return _allow(ActionClass.INPUT, f"Running {action.tool}; it can be undone.")
    return _ask(ActionClass.DESTRUCTIVE, f"{action.tool} can't be undone.", "destructive")


def _user_browser(action: AgentAction, element: Optional[Mapping[str, Any]], policy: AgentPolicy) -> PolicyDecision:
    from nikki.agent.approvals import _SECRET_WORDS
    from nikki.agent.browser_session import ALLOWED_KEYS

    args = action.args or {}
    tool = action.tool
    if tool == "mybrowser_snapshot" or (tool == "mybrowser_tabs" and args.get("action") != "select"):
        return _allow(ActionClass.READ, "Looking at your browser.", tool)
    if tool in ("mybrowser_back", "mybrowser_tabs"):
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
        if key == "Enter":
            return _ask(ActionClass.CONSEQUENTIAL, "Press Enter in your browser? It may submit a form.", "mybrowser_enter")
        if policy.desktop_needs_approval:
            return _ask(ActionClass.INPUT, f"Press {key} in your browser?", "mybrowser_press")
        return _allow(ActionClass.INPUT, f"Pressing {key}.", "mybrowser_press")
    if tool in ("mybrowser_click", "mybrowser_type"):
        if not element:
            return _never("I couldn't see that element in your browser.", "no_element")
        label = _label(element)
        if tool == "mybrowser_type":
            if _SECRET_WORDS.search(str(element.get("name") or "")):
                return _never("I never type into password, card or code fields in your browser.", "secret_field")
            text = mask_value(args.get("text"), label)
            return _ask(ActionClass.INPUT, f"Type '{text}' into {label} in your browser?", "mybrowser_type")
        if danger_reasons(dict(element)):
            return _ask(ActionClass.CONSEQUENTIAL, f"Click {label} in your browser? It may submit, send, buy or delete something.",
                        "mybrowser_click_risky")
        return _ask(ActionClass.INPUT, f"Click {label} in your browser?", "mybrowser_click")
    return _never(f"'{tool}' isn't a tool for your browser.", "unknown_tool")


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
        return _windows(action, pol)
    if action.adapter == "user_browser":
        return _user_browser(action, element, pol)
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
