"""Shared media-playback skill (A4): YouTube / YouTube Music / media sites,
used by both voice intents and the agent runner."""
from __future__ import annotations

from typing import Any, Callable, Optional

from nikki.agent.skills import site_search


def run(
    site_key: str,
    query: str,
    *,
    browser: Any = None,
    open_url: Optional[Callable[[str], Any]] = None,
) -> tuple[bool, str, bool]:
    """Play or open `query` on `site_key`.
    Returns `(ok, speech, already_spoke)`."""
    from nikki.automation import web_actions, web_goal

    key = web_goal._site_key(site_key)
    if key in ("youtube music", "yt music"):
        web_actions.play_song(browser, query)
        return True, f"Playing {query} on YouTube Music.", True
    if key == "youtube":
        web_actions.open_youtube_search(browser, query)
        return True, f"Opening {query} on YouTube.", True
    ok, speech = site_search.run(key, query, kind="play", open_url=open_url)
    return ok, speech, False
