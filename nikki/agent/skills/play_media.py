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

    from nikki.agent.gateway import permission_speech
    from nikki.core.permissions import lookup_allowed

    key = web_goal._site_key(site_key)
    music = key in ("youtube music", "yt music")
    refusal = permission_speech("network_lookup")
    if (music or (key == "youtube" and query)) and not lookup_allowed():
        return False, refusal, False
    if music:
        if not web_actions.play_song(browser, query) and not lookup_allowed():
            return False, refusal, True
        return True, f"Playing {query} on YouTube Music.", True
    if key == "youtube":
        if web_actions.open_youtube_search(browser, query) is False:
            return False, refusal, True
        return True, f"Opening {query} on YouTube.", True
    ok, speech = site_search.run(key, query, kind="play", open_url=open_url)
    return ok, speech, False
