"""Which page elements are consequential to click. Decided from what the
element is (a submit button, part of a form with a password or card
field, a name like "Place order"), never from what a model says."""
from __future__ import annotations

import re

_DANGER_WORDS = re.compile(
    r"\b(pay|payment|buy|purchase|order|checkout|check out|send|submit|delete|remove|erase|destroy|"
    r"confirm|transfer|subscribe|unsubscribe|sign up|signup|register|book|reserve|donate|publish|post|"
    r"apply|accept|agree|authori[sz]e|withdraw|deactivate|close account|cancel (?:my |your )?(?:account|subscription|order)|"
    r"reset|upload|share|invite)\b",
    re.IGNORECASE,
)


def is_clickable(info: dict) -> bool:
    return (
        info.get("role") in ("button", "link", "menuitem", "tab", "option")
        or info.get("tag") in ("button", "a", "summary")
        or info.get("type") in ("submit", "button", "image", "reset")
    )


def danger_reasons(info: dict) -> list[str]:
    reasons: list[str] = []
    if info.get("submit"):
        reasons.append("submit")
    if info.get("secret_form") and is_clickable(info):
        reasons.append("secret_form")
    if _DANGER_WORDS.search(str(info.get("name", ""))):
        reasons.append("wording")
    if info.get("type") == "file" or info.get("role") == "file":
        reasons.append("file_input")
    return reasons


def is_danger(info: dict) -> bool:
    return bool(danger_reasons(info))
