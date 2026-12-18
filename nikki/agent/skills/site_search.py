"""Shared site-search & site-open skill (A4): used by both voice intents
(`web_goal.py`) and the agent runner so there is one implementation."""
from __future__ import annotations

import webbrowser
from typing import Any, Callable, Optional


def run(
    site_key: str,
    query: str = "",
    *,
    kind: str = "site_search",
    open_url: Optional[Callable[[str], Any]] = None,
) -> tuple[bool, str]:
    from nikki.automation import web_goal

    opener = open_url or webbrowser.open
    site = web_goal.SITES.get(web_goal._site_key(site_key)) if site_key else None
    name = site.name if site else site_key
    if kind == "open" and site is not None:
        opener(site.home)
        return True, f"Opening {name}."
    url = web_goal.search_url(site_key, query) if query else ""
    if url:
        from nikki.core.permissions import lookup_allowed

        if not lookup_allowed():
            return False, "Enable 'Look things up online' in Nikki Hub Settings."
        opener(url)
        verb = "Searching" if kind == "site_search" else "Opening"
        prep = "for" if kind == "site_search" else "on"
        if kind == "site_search":
            return True, f"{verb} {name} {prep} {query}."
        return True, f"Opening {query} on {name}."
    if site is not None:
        opener(site.home)
        return True, f"I opened {name}; it has no search I can jump to, so look for {query} there."
    return False, "I don't know which site to open."
