"""Hands-free web actions in the browser the user has open. On Windows the Rust
engine works the page with real mouse and keyboard input; elsewhere a page can
only be opened in the default browser."""
from __future__ import annotations

import re
import webbrowser
from urllib.parse import quote_plus

from nikki.automation import own_browser_actions
from nikki.core.config import DEFAULT_MEET_LINK
from nikki.interaction import tts

_SONG_PATTERN = re.compile(r"(?:play songs in youtube music|play some|play|music)\s*(?:some|a|an|the|music|song)?\s*(.*)", re.IGNORECASE)
_WINDOWS_ONLY = "I can only work inside a web page on Windows for now."

_book_opened: bool | None = None
_play_result: bool | None = None


def _own():
    """The browser the user has open, or None where the Rust engine doesn't run."""
    from nikki.agent import open_browser

    return open_browser.shared() if open_browser.active() else None


def in_open_browser() -> bool:
    return _own() is not None


def search_allowed() -> bool:
    from nikki.core.permissions import lookup_allowed

    if lookup_allowed():
        return True
    tts.say("Enable 'Look things up online' in Nikki Hub Settings.")
    return False


def _open(url: str, said: str = "") -> str:
    web = _own()
    if web is not None:
        return own_browser_actions.open_page(web, url, said)
    if not webbrowser.open(url):
        tts.say("I couldn't open your browser.")
        return ""
    tts.say(said or "Opened it in your browser.")
    return url


def _song_name(spoken_text: str) -> str:
    match = _SONG_PATTERN.search(spoken_text)
    return (match.group(1) if match else spoken_text).strip(" .,;:!?") or "music"


def open_youtube_search(query: str) -> bool:
    if query and not search_allowed():
        return False
    web = _own()
    if web is not None:
        return own_browser_actions.youtube(web, query)
    if query:
        return bool(_open(f"https://www.youtube.com/results?search_query={quote_plus(query)}", f"Here's YouTube for {query}."))
    return bool(_open("https://www.youtube.com/", "Opening YouTube."))


def play_song(spoken_text: str) -> bool:
    global _play_result

    _play_result = False
    if not search_allowed():
        return False
    song = _song_name(spoken_text)
    web = _own()
    if web is not None:
        _play_result = own_browser_actions.music(web, song)
    else:
        _open(f"https://music.youtube.com/search?q={quote_plus(song)}", f"Here's {song} on YouTube Music. Press play when you're ready.")
    return _play_result


def last_play_result() -> bool | None:
    return _play_result


def music_playing(timeout_s: float = 6.0) -> bool | None:
    web = _own()
    return own_browser_actions.playing(web, timeout_s) if web is not None else None


def toggle_playback(want: str = "toggle") -> bool | None:
    from nikki.interaction import system_control

    return system_control.media_playback(want)


def join_meet(link: str | None = None, *, report_failure: bool = True) -> bool:
    """Opens the meeting and presses its join button. False means a retry may
    work: companion/meetings.py tries again on later ticks. `report_failure=False`
    keeps the "couldn't join" line back until the last try."""
    link = link or DEFAULT_MEET_LINK
    web = _own()
    if web is not None:
        return own_browser_actions.join_meet(web, link, report_failure=report_failure)
    if not link:
        tts.say("No meeting link is set.")
        return False
    url = link if link.startswith("http") else f"https://meet.google.com/{link}"
    return bool(_open(url, "I opened the meeting. Press join when you're ready."))


def open_book_search(book: str) -> bool:
    global _book_opened

    if not search_allowed():
        return False
    web = _own()
    if web is not None:
        _book_opened = own_browser_actions.book(web, book)
    else:
        _book_opened = bool(_open(f"https://www.google.com/search?tbm=bks&q={quote_plus(book)}", f"Here are books matching {book}."))
    return _book_opened


def last_book_opened() -> bool | None:
    return _book_opened


_KNOWN_SITES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "wikipedia": "https://en.wikipedia.org",
    "github": "https://github.com",
    "reddit": "https://www.reddit.com",
    "news": "https://news.ycombinator.com",
}

_ORDINALS = {
    "first": 1, "1st": 1, "one": 1, "1": 1,
    "second": 2, "2nd": 2, "two": 2, "2": 2,
    "third": 3, "3rd": 3, "three": 3, "3": 3,
    "fourth": 4, "4th": 4, "four": 4, "4": 4,
    "fifth": 5, "5th": 5, "five": 5, "5": 5,
}


def _normalize_url(target: str) -> str:
    cleaned = (target or "").strip().strip(".,!?")
    low = cleaned.lower()
    if low in _KNOWN_SITES:
        return _KNOWN_SITES[low]
    if low.startswith(("http://", "https://")):
        return cleaned
    if "." in cleaned and " " not in cleaned:
        return f"https://{cleaned}"
    return f"https://duckduckgo.com/?q={quote_plus(cleaned)}"


def browse_open(target: str) -> str:
    address = _normalize_url(target)
    if address.startswith("https://duckduckgo.com/?q=") and not search_allowed():
        return ""
    return _open(address)


def browse_search(query: str) -> str:
    wanted = (query or "").strip()
    if not wanted:
        tts.say("Search for what?")
        return ""
    if not search_allowed():
        return ""
    return _open(f"https://www.google.com/search?q={quote_plus(wanted)}", f"Showing results for {wanted}.")


def _page():
    web = _own()
    if web is None:
        tts.say(_WINDOWS_ONLY)
    return web


def browse_scroll(direction: str, amount: int = 500) -> bool:
    web = _page()
    return web is not None and own_browser_actions.scroll(web, direction.lower(), amount)


def browse_links(limit: int = 8) -> list[str]:
    web = _page()
    return own_browser_actions.links(web, limit) if web is not None else []


def browse_click(target: str) -> str | None:
    web = _page()
    return own_browser_actions.click(web, target, _ORDINALS) if web is not None else None


def browse_back() -> bool:
    web = _page()
    return web is not None and own_browser_actions.history(web, "back")


def browse_forward() -> bool:
    web = _page()
    return web is not None and own_browser_actions.history(web, "forward")


def browse_read() -> str:
    web = _page()
    return own_browser_actions.read(web) if web is not None else _WINDOWS_ONLY
