"""The handful of flows that genuinely need to click things in a live page --
ported from Selenium to Playwright. Each one replaces a `WebDriverWait(...)
.until(EC.element_to_be_clickable(...))` block with a single auto-waiting
Playwright call.

Note: the old demo-blog flow (exploring-blog-app.herokuapp.com) was removed --
Heroku shut down free dynos in Nov 2022, so that demo target is long dead.
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote_plus, urljoin



def _pw_timeout():
    """Playwright's TimeoutError, imported when an exception is actually being
    matched (an except clause evaluates its expression lazily). Importing
    playwright at module load cost ~2 s of startup for every user, including
    ones who never ask for music or a web page."""
    from playwright.sync_api import TimeoutError as pw_timeout

    return pw_timeout


from nikki.perception import accessibility
from nikki.interaction import tts
from nikki.automation.browser import Browser
from nikki.core.config import DEFAULT_MEET_LINK

_SONG_PATTERN = re.compile(r"(?:play songs in youtube music|play some|play|music)\s*(?:some|a|an|the|music|song)?\s*(.*)", re.IGNORECASE)

_LONG_LISTENING_SONGS = 4

_music_page = None
_current_song: str | None = None
_last_seen_title: str | None = None
_songs_played = 0
_browse_page = None
_book_opened: bool | None = None
_play_result: bool | None = None


def open_youtube_search(browser: Browser, query: str) -> bool:
    if query and not _search_allowed():
        return False
    tts.say(f"Opening YouTube and looking for {query}" if query else "Opening YouTube")
    page = browser.new_page()
    if query:
        page.goto(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
        try:
            page.locator("ytd-video-renderer a#video-title").first.click(timeout=10_000)
        except _pw_timeout():
            tts.say("I opened the results but couldn't auto-click the first video.")
    else:
        page.goto("https://www.youtube.com/")
    return True


def play_song(browser: Browser, spoken_text: str) -> bool:
    global _music_page, _current_song, _last_seen_title, _songs_played, _play_result

    if not _search_allowed():
        _play_result = False
        return False
    match = _SONG_PATTERN.search(spoken_text)
    song = match.group(1) if match else spoken_text
    song = song.strip(" .,;:!?")
    if not song:
        song = "music"

    if _music_page is not None and not _music_page.is_closed():
        page = _music_page
        page.goto(f"https://music.youtube.com/search?q={quote_plus(song)}")
    else:
        page = browser.new_page(f"https://music.youtube.com/search?q={quote_plus(song)}")
        _music_page = page

    tts.say(f"Opening YouTube Music and playing {song}")
    if not (_click_play_button(page) or _open_first_track(page)):
        tts.say(f'I couldn\'t find "{song}" on YouTube Music.')
        _play_result = False
        return False
    try:
        page.locator("tp-yt-paper-icon-button.player-minimize-button").click(timeout=5_000)
    except _pw_timeout():
        pass

    _current_song = song
    _last_seen_title = None
    _songs_played = 0
    _play_result = True
    return True


def last_play_result() -> bool | None:
    return _play_result


def _click_play_button(page) -> bool:
    button = page.locator("ytmusic-play-button-renderer yt-icon").first
    try:
        button.wait_for(state="visible", timeout=8_000)
        button.click(timeout=2_000)
        return True
    except _pw_timeout():
        return False


def _open_first_track(page) -> bool:
    try:
        href = page.locator("a[href*='watch?v=']").first.get_attribute("href", timeout=3_000)
    except _pw_timeout():
        return False
    if not href:
        return False
    page.goto(urljoin("https://music.youtube.com/", href))
    return True


def music_playing(timeout_s: float = 6.0) -> bool | None:
    page = _music_page
    if page is None or page.is_closed():
        return None
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            state = page.evaluate("() => { const v = document.querySelector('video'); "
                                  "return v ? {paused: v.paused, t: v.currentTime} : null }")
        except Exception:
            return None
        if state and not state["paused"] and state["t"] > 0:
            return True
        if time.monotonic() >= deadline:
            return False
        page.wait_for_timeout(500)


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


def _music_tab(browser: Browser):
    """The YouTube Music tab Nikki drives, else any tab titled so."""
    if _music_page is not None and not _music_page.is_closed():
        return _music_page
    return browser.page_with_title_containing("youtube music")


def toggle_playback(browser: Browser) -> None:
    page = _music_tab(browser)
    if page is None:
        tts.say("No YouTube Music tab is open.")
        return
    page.bring_to_front()
    try:
        page.locator("#play-pause-button").click(timeout=2_000)
    except _pw_timeout():
        page.keyboard.press("Space")


def skip_track(browser: Browser, direction: str = "next") -> bool:
    """Next/previous track in the YouTube Music tab. False when there's no
    such tab or its button can't be pressed -- the caller then falls back to
    the system media key, which controls whichever app has media focus."""
    page = _music_page
    if page is None or page.is_closed():
        return False
    selector = ".previous-button" if direction == "previous" else ".next-button"
    try:
        page.locator(selector).first.click(timeout=2_000)
    except _pw_timeout():
        return False
    return True


_meet_page = None
_MEET_ATTEMPTS = 2


def _click_join(page) -> bool:
    """One pass over a Meet lobby: dismiss the popup, press the join button."""
    try:
        page.get_by_text("Dismiss", exact=True).click(timeout=4_000)
    except _pw_timeout():
        pass
    for text in ("Ask to join", "Join now"):
        try:
            page.get_by_text(text, exact=True).click(timeout=6_000)
            return True
        except _pw_timeout():
            continue
    return False


def join_meet(browser: Browser, link: str | None = None, *, report_failure: bool = True) -> bool:
    """Opens the meeting and presses its join button. Returns True once the
    button was pressed, False when it couldn't be (a retry may succeed: the
    scheduler in companion/meetings.py tries again on later ticks).
    `report_failure=False` keeps the "couldn't join" line back until the
    caller has run out of retries."""
    global _meet_page
    link = link or DEFAULT_MEET_LINK
    if not link:
        tts.say("No meeting link is set.")
        return False
    url = link if link.startswith("http") else f"https://meet.google.com/{link}"
    reuse = _meet_page is not None and not _meet_page.is_closed()
    if not reuse:
        tts.say("Opening Google Meet")
    try:
        if reuse:
            page = _meet_page
            page.goto(url)
        else:
            page = _meet_page = browser.new_page(url)
        for attempt in range(_MEET_ATTEMPTS):
            if _click_join(page):
                return True
            if attempt + 1 < _MEET_ATTEMPTS:
                page.reload()
    except Exception as exc:
        print(f"Nikki: Google Meet join attempt failed: {exc}", flush=True)
        _meet_page = None
    if report_failure:
        tts.say("I couldn't find the join button -- you may need to join manually.")
    return False


def _search_allowed() -> bool:
    from nikki.core.permissions import lookup_allowed

    if lookup_allowed():
        return True
    tts.say("Enable 'Look things up online' in Nikki Hub Settings.")
    return False


def open_book_search(browser: Browser, book: str) -> bool:
    global _book_opened
    if not _search_allowed():
        return False
    tts.say(f"Looking for the book {book}")
    page = browser.new_page(f"https://www.google.com/search?tbm=bks&q={quote_plus(book)}")
    try:
        page.locator("#search a:has(h3)").first.click(timeout=8_000)
        page.wait_for_load_state("domcontentloaded", timeout=10_000)
    except _pw_timeout():
        tts.say("I opened the book results but couldn't open the first one.")
        _book_opened = False
        return False
    _book_opened = "books" in page.url or "/books/" in page.url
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


def active_browse_page(browser: Browser | None = None, *, create: bool = True):
    global _browse_page
    if _browse_page is not None and not _browse_page.is_closed():
        return _browse_page
    if browser is None:
        return None
    pages = getattr(getattr(browser, "context", None), "pages", None) or []
    if pages and not create:
        _browse_page = pages[-1]
        return _browse_page
    if create:
        _browse_page = browser.new_page()
        return _browse_page
    return None


def apply_large_target_page(page) -> None:
    if page is None:
        return
    try:
        if hasattr(page, "add_style_tag"):
            page.add_style_tag(content=accessibility.large_target_css())
    except Exception:
        pass


def browse_open(browser: Browser, target: str, *, large_target: bool = False) -> str:
    url = _normalize_url(target)
    if url.startswith("https://duckduckgo.com/?q=") and not _search_allowed():
        return ""
    page = active_browse_page(browser, create=True)
    page.goto(url)
    if large_target:
        apply_large_target_page(page)
    try:
        title = page.title() or url
    except Exception:
        title = url
    tts.say(f"Opened {title}.")
    return title


def browse_search(browser: Browser, query: str, *, large_target: bool = False) -> str:
    if not _search_allowed():
        return ""
    q = (query or "").strip()
    if not q:
        tts.say("Search for what?")
        return ""
    page = active_browse_page(browser, create=True)
    page.goto(f"https://duckduckgo.com/?q={quote_plus(q)}")
    if large_target:
        apply_large_target_page(page)
    try:
        title = page.title() or q
    except Exception:
        title = q
    tts.say(f"Showing results for {q}.")
    return title


def browse_scroll(browser: Browser | None, direction: str, amount: int = 500) -> bool:
    page = active_browse_page(browser, create=False)
    d = direction.lower()
    if page is not None:
        try:
            if d == "top":
                page.evaluate("window.scrollTo(0, 0)")
            elif d == "bottom":
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            elif d == "up":
                page.evaluate(f"window.scrollBy(0, -{abs(amount)})")
            else:
                page.evaluate(f"window.scrollBy(0, {abs(amount)})")
            return True
        except Exception:
            pass
    try:
        from nikki.agent import drivers

        drv = drivers.get_driver()
        if getattr(drv, "name", "") == "rust":
            from nikki.agent import window_guard

            fg = window_guard.foreground_window()
            if fg is None or window_guard.classify_window(fg, block_private=True).blocked:
                return False
            key_map = {"top": "home", "bottom": "end", "up": "pageup", "down": "pagedown"}
            drv.hotkey(str(fg.hwnd), key_map.get(d, "pagedown"))
            return True
    except Exception:
        return False
    try:
        import pyautogui
        clicks = 5 if d in ("up", "top") else -5
        pyautogui.scroll(clicks)
        return True
    except Exception:
        return False


def _collect_links(page, limit: int = 12) -> list[dict]:
    try:
        items = page.evaluate(
            """(limit) => {
                const els = Array.from(document.querySelectorAll('a, button, [role="link"], [role="button"]'));
                const out = [];
                for (const el of els) {
                    const label = (el.innerText || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
                    if (!label) continue;
                    out.push({label});
                    if (out.length >= limit) break;
                }
                return out;
            }""",
            limit,
        )
        if isinstance(items, list):
            return items
    except Exception:
        pass
    return []


def browse_links(browser: Browser | None, limit: int = 8) -> list[str]:
    page = active_browse_page(browser, create=False)
    if page is None:
        return []
    return [item["label"] for item in _collect_links(page, limit=limit) if item.get("label")]


def browse_click(browser: Browser | None, target: str, *, large_target: bool = False) -> str | None:
    page = active_browse_page(browser, create=False)
    if page is None:
        tts.say("No active browser page is open yet. Say 'browse to' and a site first.")
        return None
    cleaned = (target or "").strip().strip(".,!?")
    low = cleaned.lower()
    for prefix in ("link ", "result ", "button ", "the "):
        if low.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
            low = cleaned.lower()
    ordinal = _ORDINALS.get(low)
    links = _collect_links(page, limit=25)
    chosen_label = None
    if ordinal is not None and 1 <= ordinal <= len(links):
        chosen_label = links[ordinal - 1]["label"]
    elif low:
        for item in links:
            if low in item["label"].lower():
                chosen_label = item["label"]
                break
        if chosen_label is None:
            chosen_label = cleaned
    if not chosen_label:
        tts.say("Which link should I click?")
        return None
    try:
        page.get_by_text(chosen_label, exact=False).first.click(timeout=5_000)
        if large_target:
            apply_large_target_page(page)
        tts.say(f"Clicked {chosen_label}.")
        return chosen_label
    except Exception:
        tts.say(f"I couldn't find a link matching {chosen_label}.")
        return None


def browse_back(browser: Browser | None, *, large_target: bool = False) -> bool:
    page = active_browse_page(browser, create=False)
    if page is None:
        try:
            from nikki.automation import window_controller
            ok, msg = window_controller.browser_go_back()
            if ok:
                tts.say(msg)
                return True
        except Exception:
            pass
        tts.say("No browser page is open.")
        return False
    try:
        page.go_back()
        if large_target:
            apply_large_target_page(page)
        tts.say("Went back.")
        return True
    except Exception:
        tts.say("I couldn't go back from this page.")
        return False


def browse_forward(browser: Browser | None, *, large_target: bool = False) -> bool:
    page = active_browse_page(browser, create=False)
    if page is None:
        try:
            from nikki.automation import window_controller
            ok, msg = window_controller.browser_go_forward()
            if ok:
                tts.say(msg)
                return True
        except Exception:
            pass
        tts.say("No browser page is open.")
        return False
    try:
        page.go_forward()
        if large_target:
            apply_large_target_page(page)
        tts.say("Went forward.")
        return True
    except Exception:
        tts.say("I couldn't go forward from this page.")
        return False


def browse_read(browser: Browser | None) -> str:
    page = active_browse_page(browser, create=False)
    if page is None:
        line = "No browser page is open right now."
        tts.say(line)
        return line
    try:
        title = page.title() or "this page"
    except Exception:
        title = "this page"
    links = browse_links(browser, limit=4)
    if links:
        line = f"You're on {title}. Links include: {', '.join(links)}."
    else:
        line = f"You're on {title}."
    tts.say(line)
    return line
