"""Universal UIA modal/dialog detector (zero app-specific strings).

Inspects a normalized desktop scene dict (``active_window``/``window``,
``elements``, optional ``states``) and classifies whether a modal dialog is
present across any Windows application (Win32 ``#32770``, UWP, Electron,
WebView2, Chromium, Office, installers, and system prompts).

Safety invariant:
  Risky actions (confirm, delete, save, pay, allow, install, grant, OK, yes,
  overwrite, discard, submit, send, etc.) are NEVER placed in ``safe_dismiss``
  and NEVER eligible for auto-dismissal. ``auto_dismiss_allowed`` is True only
  for benign modals with an unambiguous safe-dismiss button and zero risky
  buttons.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

_WIN32_DIALOG_CLASS = "#32770"

_BUTTON_TYPES = frozenset({"button", "splitbutton", "hyperlink"})
_MODAL_CONTROL_TYPES = frozenset({"dialog"})

# Standard safe-dismiss automation IDs (Win32 IDCANCEL = "2" + common UIA IDs).
_SAFE_DISMISS_IDS = frozenset({
    "2",
    "cancel",
    "close",
    "dismiss",
    "notnow",
    "not_now",
    "not-now",
    "skip",
    "later",
    "maybelater",
    "maybe_later",
    "nothanks",
    "no_thanks",
    "closebutton",
    "dismissbutton",
    "cancelbutton",
})

# Common safe-dismiss button labels (normalized lowercase, stripped).
_SAFE_DISMISS_LABELS = frozenset({
    "cancel",
    "close",
    "dismiss",
    "not now",
    "no thanks",
    "no, thanks",
    "maybe later",
    "skip",
    "skip for now",
    "later",
    "remind me later",
    "got it",
})

# Order matters: highest-risk categories are checked first.
_DESTRUCTIVE_RE = re.compile(
    r"\b(?:delete|remove|erase|uninstall|discard|don'?t\s+save|do\s+not\s+save|"
    r"overwrite|replace|format|reset|terminate|kill|end\s+task|clear\s+all|purge|wipe)\b",
    re.IGNORECASE,
)
_PERMISSION_RE = re.compile(
    r"\b(?:allow|grant|permit|trust|enable|authorize|authorise|install|approve|"
    r"accept|agree|run|always\s+allow|allow\s+once|keep\s+allowing)\b",
    re.IGNORECASE,
)
_PAYMENT_RE = re.compile(
    r"\b(?:pay|buy|purchase|place\s+order|order\s+now|checkout|subscribe|"
    r"transfer|send\s+money|complete\s+purchase|confirm\s+payment)\b",
    re.IGNORECASE,
)
_SAVE_RE = re.compile(
    r"\b(?:save|save\s+as|save\s+changes|save\s+all|export|apply|submit|send)\b",
    re.IGNORECASE,
)
_CONFIRM_RE = re.compile(
    r"\b(?:ok|okay|yes|confirm|continue|proceed|retry|ignore|next|finish|open)\b",
    re.IGNORECASE,
)

# Dialog title/body terms that always require user handling (never auto-dismiss).
_SECURITY_DIALOG_RE = re.compile(
    r"\b(?:password|passcode|credential|sign\s*in|log\s*in|login|mfa|2fa|otp|"
    r"verification\s+code|security|smartscreen|certificate|bitlocker|firewall|"
    r"antivirus|defender|user\s+account\s+control|uac|administrator|elevat(?:e|ed|ion)|"
    r"private\s+key|recovery\s+key|secret)\b",
    re.IGNORECASE,
)

# Risky automation IDs (Win32 IDOK="1", IDABORT="3", IDRETRY="4", IDIGNORE="5", IDYES="6").
_RISKY_IDS = frozenset({"1", "3", "4", "5", "6", "ok", "yes", "confirm", "allow", "delete", "save", "install"})

# Allowed non-secret kind values safe to record in telemetry/traces.
DIALOG_KINDS = frozenset({
    "none",
    "win32_dialog",
    "modal_dialog",
    "info",
    "security",
    "destructive",
    "permission",
    "payment",
    "save",
})


def _norm_label(text: Any) -> str:
    raw = str(text or "").strip().lower()
    raw = raw.replace("&", "")
    raw = re.sub(r"[\u2026.!?:]+$", "", raw).strip()
    return re.sub(r"\s+", " ", raw)


def _norm_states(raw: Any) -> set[str]:
    if not raw:
        return set()
    if isinstance(raw, str):
        return {raw.strip().lower()}
    if isinstance(raw, (list, tuple, set, frozenset)):
        return {str(s).strip().lower() for s in raw if str(s).strip()}
    return set()


def _flatten_elements(elements: Any, *, _depth: int = 0) -> list[Mapping[str, Any]]:
    if not elements or _depth > 4:
        return []
    out: list[Mapping[str, Any]] = []
    if not isinstance(elements, (list, tuple)):
        return out
    for item in elements:
        if not isinstance(item, Mapping):
            continue
        out.append(item)
        children = item.get("children")
        if isinstance(children, (list, tuple)) and children:
            out.extend(_flatten_elements(children, _depth=_depth + 1))
    return out


def _button_info(elem: Mapping[str, Any]) -> dict[str, str]:
    return {
        "name": str(elem.get("name") or elem.get("label") or elem.get("text") or "").strip(),
        "automation_id": str(elem.get("automation_id") or elem.get("id") or "").strip(),
        "control_type": str(elem.get("control_type") or elem.get("role") or "Button").strip(),
    }


def _risk_category(label: str, aid: str) -> str:
    if _DESTRUCTIVE_RE.search(label):
        return "destructive"
    if _PERMISSION_RE.search(label):
        return "permission"
    if _PAYMENT_RE.search(label):
        return "payment"
    if _SAVE_RE.search(label):
        return "save"
    if _CONFIRM_RE.search(label) or aid in _RISKY_IDS:
        return "confirm"
    return ""


def _is_safe_dismiss(elem: Mapping[str, Any], label: str, aid: str) -> bool:
    if _risk_category(label, aid):
        return False
    if elem.get("is_cancel") is True or elem.get("is_dismiss") is True:
        return True
    if label in _SAFE_DISMISS_LABELS:
        return True
    # Only trust automation IDs when the label is empty or also looks benign/dismissive.
    if aid in _SAFE_DISMISS_IDS and (not label or label in _SAFE_DISMISS_LABELS):
        return True
    return False


def _window_dict(scene: Mapping[str, Any]) -> Mapping[str, Any]:
    for key in ("active_window", "window"):
        val = scene.get(key)
        if isinstance(val, Mapping):
            return val
    return {}


def _is_window_modal(win: Mapping[str, Any], scene_states: set[str]) -> tuple[bool, str]:
    cls = str(win.get("class_name") or win.get("window_class") or win.get("class") or "").strip()
    if cls == _WIN32_DIALOG_CLASS:
        return True, "win32_dialog"
    win_states = _norm_states(win.get("states")) | scene_states
    win_type = str(win.get("control_type") or win.get("role") or "").strip().lower()
    if (
        win.get("is_modal") is True
        or win.get("modal") is True
        or win.get("is_dialog") is True
        or "modal" in win_states
        or win_type in _MODAL_CONTROL_TYPES
    ):
        return True, "modal_dialog"
    return False, "none"


def _text_risk_kind(text: str) -> str:
    if not text:
        return ""
    if _SECURITY_DIALOG_RE.search(text):
        return "security"
    if _DESTRUCTIVE_RE.search(text):
        return "destructive"
    if _PAYMENT_RE.search(text):
        return "payment"
    if _PERMISSION_RE.search(text):
        return "permission"
    if _SAVE_RE.search(text):
        return "save"
    return ""


def _dialog_text_risk(dialog_name: str, dialog_elems: list[Mapping[str, Any]], elements: list[Mapping[str, Any]]) -> str:
    """Inspect dialog title and non-button text inside the dialog for sensitive/risky prompts."""
    found = _text_risk_kind(dialog_name)
    if found:
        return found
    pool = _flatten_elements(dialog_elems) if dialog_elems else elements
    for elem in pool:
        ctype = str(elem.get("control_type") or elem.get("role") or "").strip().lower()
        if ctype in _BUTTON_TYPES:
            continue
        for key in ("name", "title", "text", "value"):
            val = str(elem.get(key) or "").strip()
            if not val:
                continue
            found = _text_risk_kind(val)
            if found:
                return found
    return ""


def modal_recovery_decision(dialog: Mapping[str, Any] | None) -> str:
    """Return 'none', 'auto_dismiss', or 'ask_user' for a detect_dialog() result."""
    if not isinstance(dialog, Mapping) or not dialog.get("is_modal"):
        return "none"
    if (
        dialog.get("auto_dismiss_allowed") is True
        and isinstance(dialog.get("auto_dismiss"), Mapping)
        and dialog.get("kind") not in {"security", "destructive", "permission", "payment", "save"}
    ):
        return "auto_dismiss"
    return "ask_user"


def detect_dialog(scene: Mapping[str, Any] | None) -> dict[str, Any]:
    """Inspect a scene dict and return structured modal/dialog metadata.

    Keys returned:
      - ``is_modal``: bool
      - ``dialog_name``: str (empty when no modal is detected)
      - ``kind``: one of ``DIALOG_KINDS``
      - ``safe_dismiss``: list of safe-dismiss button dicts
      - ``risky_buttons``: list of risky/confirm button dicts
      - ``auto_dismiss_allowed``: bool (True ONLY when benign & unambiguous)
      - ``auto_dismiss``: first safe_dismiss dict when allowed, else None
    """
    empty: dict[str, Any] = {
        "is_modal": False,
        "dialog_name": "",
        "kind": "none",
        "safe_dismiss": [],
        "risky_buttons": [],
        "auto_dismiss_allowed": False,
        "auto_dismiss": None,
    }
    if not isinstance(scene, Mapping):
        return empty

    win = _window_dict(scene)
    scene_states = _norm_states(scene.get("states"))
    is_modal, base_kind = _is_window_modal(win, scene_states)
    dialog_name = str(win.get("title") or win.get("name") or "").strip() if is_modal else ""

    elements = _flatten_elements(scene.get("elements") or scene.get("controls") or ())
    dialog_elems: list[Mapping[str, Any]] = []
    for elem in elements:
        ctype = str(elem.get("control_type") or elem.get("role") or "").strip().lower()
        estates = _norm_states(elem.get("states"))
        eclass = str(elem.get("class_name") or elem.get("window_class") or "").strip()
        if (
            ctype in _MODAL_CONTROL_TYPES
            or eclass == _WIN32_DIALOG_CLASS
            or elem.get("is_modal") is True
            or elem.get("modal") is True
            or "modal" in estates
        ):
            dialog_elems.append(elem)
            if not is_modal:
                is_modal = True
                base_kind = "win32_dialog" if eclass == _WIN32_DIALOG_CLASS else "modal_dialog"
                dialog_name = str(elem.get("name") or elem.get("title") or "").strip()
        elif not is_modal and ctype == "window" and ("dialog" in estates or elem.get("is_dialog") is True):
            dialog_elems.append(elem)
            is_modal = True
            base_kind = "modal_dialog"
            dialog_name = str(elem.get("name") or elem.get("title") or "").strip()

    if not is_modal:
        return empty

    # Prefer buttons nested inside detected dialog containers if present.
    nested_buttons: list[Mapping[str, Any]] = []
    for de in dialog_elems:
        for child in _flatten_elements(de.get("children")):
            ctype = str(child.get("control_type") or child.get("role") or "").strip().lower()
            if ctype in _BUTTON_TYPES and child.get("enabled") is not False:
                nested_buttons.append(child)

    candidate_buttons = nested_buttons or [
        elem
        for elem in elements
        if str(elem.get("control_type") or elem.get("role") or "").strip().lower() in _BUTTON_TYPES
        and elem.get("enabled") is not False
        and elem.get("in_dialog") is not False
    ]

    safe_dismiss: list[dict[str, str]] = []
    risky_buttons: list[dict[str, str]] = []
    seen_safe: set[tuple[str, str]] = set()
    seen_risky: set[tuple[str, str]] = set()
    risk_kinds: set[str] = set()

    for btn in candidate_buttons:
        info = _button_info(btn)
        label = _norm_label(info["name"])
        aid = info["automation_id"].lower()
        key = (label, aid)
        risk = _risk_category(label, aid)
        if risk:
            risk_kinds.add(risk)
            if key not in seen_risky:
                seen_risky.add(key)
                risky_buttons.append(info)
        elif _is_safe_dismiss(btn, label, aid):
            if key not in seen_safe:
                seen_safe.add(key)
                safe_dismiss.append(info)

    text_risk = _dialog_text_risk(dialog_name, dialog_elems, elements)
    if text_risk:
        risk_kinds.add(text_risk)

    # Classify overall dialog kind by highest-severity risk present.
    # Keep destructive ahead of security so destructive confirmation labels stay classified as destructive.
    if "destructive" in risk_kinds:
        kind = "destructive"
    elif "security" in risk_kinds:
        kind = "security"
    elif "permission" in risk_kinds:
        kind = "permission"
    elif "payment" in risk_kinds:
        kind = "payment"
    elif "save" in risk_kinds:
        kind = "save"
    elif risk_kinds:
        kind = base_kind if base_kind != "none" else "info"
    else:
        kind = base_kind if base_kind != "none" else "info"

    auto_allowed = bool(safe_dismiss) and not risky_buttons and kind not in {
        "security",
        "destructive",
        "permission",
        "payment",
        "save",
    }
    return {
        "is_modal": True,
        "dialog_name": dialog_name,
        "kind": kind,
        "safe_dismiss": safe_dismiss,
        "risky_buttons": risky_buttons,
        "auto_dismiss_allowed": auto_allowed,
        "auto_dismiss": safe_dismiss[0] if auto_allowed else None,
    }
