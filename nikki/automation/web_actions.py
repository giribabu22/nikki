"""The handful of flows that genuinely need to click things in a live page --
ported from Selenium to Playwright. Each one replaces a `WebDriverWait(...)
.until(EC.element_to_be_clickable(...))` block with a single auto-waiting
Playwright call.

Note: the old demo-blog flow (exploring-blog-app.herokuapp.com) was removed --
Heroku shut down free dynos in Nov 2022, so that demo target is long dead.
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from playwright.sync_api import TimeoutError as PWTimeoutError

from nikki.interaction import tts
from nikki.automation.browser import Browser
from nikki.core.config import DEFAULT_MEET_LINK

# "play songs in youtube music <song>", "play <song>", "music <song>" --
# then leading filler ("some"/"a"/"the"/"music"/"song") is stripped so
# "play some music, thriller" searches for "thriller", not "some music,
# thriller". The old pattern had a stray "needle" alternative and kept the
# filler words.
_SONG_PATTERN = re.compile(r"(?:play songs in youtube music|play some|play|music)\s*(?:some|a|an|the|music|song)?\s*(.*)", re.IGNORECASE)

# How many song changes count as a "long listening session" before Nikki
# comments unprompted again (see poll_song_change/ui.py's background tick).
_LONG_LISTENING_SONGS = 4

# The one YouTube Music tab Nikki drives, tracked explicitly instead of
# re-found by title each call -- title-matching could land on/close the
# wrong tab if a previous search left a stray tab around, which is what let
# an old song keep playing while a "new" search silently opened elsewhere.
_music_page = None
_current_song: str | None = None
_last_seen_title: str | None = None
_songs_played = 0


def open_youtube_search(browser: Browser, query: str) -> None:
    tts.say(f"Opening YouTube and looking for {query}" if query else "Opening YouTube")
    page = browser.new_page()
    if query:
        page.goto(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
        try:
            page.locator("ytd-video-renderer a#video-title").first.click(timeout=10_000)
        except PWTimeoutError:
            tts.say("I opened the results but couldn't auto-click the first video.")
    else:
        page.goto("https://www.youtube.com/")


def play_song(browser: Browser, spoken_text: str) -> None:
    global _music_page, _current_song, _last_seen_title, _songs_played

    match = _SONG_PATTERN.search(spoken_text)
    song = match.group(1) if match else spoken_text
    song = song.strip(" .,;:!?")  # drop trailing speech noise
    if not song:
        # Bare "play some music"/"music"/"play" -- the filler group already
        # swallowed the only word, so don't fire an empty search query.
        song = "music"

    # Reuse the one tracked tab (navigating it away kills whatever was
    # playing) instead of hunting for "the youtube music tab" by title --
    # that lookup could match/close a stray leftover tab and leave the
    # actually-playing one running underneath a fresh search.
    if _music_page is not None and not _music_page.is_closed():
        page = _music_page
        page.goto(f"https://music.youtube.com/search?q={quote_plus(song)}")
    else:
        page = browser.new_page(f"https://music.youtube.com/search?q={quote_plus(song)}")
        _music_page = page

    tts.say(f"Opening YouTube Music and playing {song}")
    try:
        page.locator("ytmusic-play-button-renderer yt-icon").first.wait_for(state="visible", timeout=8_000)
    except PWTimeoutError:
        tts.say(f'I couldn\'t find "{song}" on YouTube Music.')
        return
    try:
        page.locator("ytmusic-play-button-renderer yt-icon").first.click(timeout=2_000)
    except PWTimeoutError:
        tts.say(f'I couldn\'t find "{song}" on YouTube Music.')
        return
    try:
        page.locator("tp-yt-paper-icon-button.player-minimize-button").click(timeout=5_000)
    except PWTimeoutError:
        pass

    _current_song = song
    _last_seen_title = None  # re-seed on the next poll rather than comparing against the search page's title
    _songs_played = 0  # a fresh explicit request starts a new listening session


def poll_song_change(browser: Browser) -> bool:
    """Called from the worker's periodic background tick while music is
    playing: notices the tracked tab's title changing (autoplay moving to
    the next track) and counts it. Returns True exactly when the count just
    crossed _LONG_LISTENING_SONGS -- ui.py uses that to fire one unprompted
    "still enjoying this" comment instead of chattering every song."""
    global _last_seen_title, _songs_played

    if _music_page is None or _music_page.is_closed():
        return False
    try:
        title = _music_page.title()
    except Exception:
        return False
    if not title:
        return False
    if _last_seen_title is not None and title != _last_seen_title:
        _songs_played += 1
        if _songs_played >= _LONG_LISTENING_SONGS:
            _songs_played = 0
            _last_seen_title = title
            return True
    _last_seen_title = title
    return False


def reset_music_session() -> None:
    """Called once music stops -- the next listening session starts its
    song count fresh instead of continuing an old one."""
    global _last_seen_title, _songs_played
    _last_seen_title = None
    _songs_played = 0


def toggle_playback(browser: Browser) -> None:
    page = _music_page if _music_page is not None and not _music_page.is_closed() else browser.page_with_title_containing("youtube music")
    if page is None:
        tts.say("No YouTube Music tab is open.")
        return
    page.bring_to_front()
    page.keyboard.press("Space")


def join_meet(browser: Browser, link: str | None = None) -> None:
    link = link or DEFAULT_MEET_LINK
    if not link:
        tts.say("No meeting link is set.")
        return
    tts.say("Opening Google Meet")
    page = browser.new_page(link if link.startswith("http") else f"https://meet.google.com/{link}")
    for text in ("Dismiss",):
        try:
            page.get_by_text(text, exact=True).click(timeout=4_000)
        except PWTimeoutError:
            pass
    for text in ("Ask to join", "Join now"):
        try:
            page.get_by_text(text, exact=True).click(timeout=6_000)
            return
        except PWTimeoutError:
            continue
    tts.say("I couldn't find the join button -- you may need to join manually.")


def open_book_search(browser: Browser, book: str) -> None:
    tts.say(f"Looking for the book {book}")
    page = browser.new_page(f"https://www.google.com/search?tbm=bks&q={quote_plus(book)}")
    try:
        page.locator("div.VvrH3b").first.click(timeout=8_000)
    except PWTimeoutError:
        pass

