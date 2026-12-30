from __future__ import annotations

import time
from typing import Callable, Optional
from urllib.parse import quote_plus

from nikki.agent.agent_common import AgentError
from nikki.agent.open_browser import OpenBrowser
from nikki.core import debug_log
from nikki.interaction import tts

_JOIN = ("Join now", "Ask to join")
_PLAY = ("btn",)


def _try(what: str, act: Callable, sorry: str):
    try:
        return act()
    except AgentError as exc:
        debug_log.log("own_browser", action=what, error=exc.code)
        tts.say(f"{sorry} {exc.message}")
        return None


def open_page(web: OpenBrowser, url: str, said: str = "") -> str:
    page = _try("open", lambda: web.open(url), "I couldn't open that page.")
    if page is None:
        return ""
    title = web.title or web.url
    tts.say(said or f"Opened {title}.")
    return title


def scroll(web: OpenBrowser, direction: str, amount: int) -> bool:
    done = _try("scroll", lambda: web.scroll(direction, max(1, round(abs(amount) / 120))), "I couldn't scroll.")
    return done is not None


def links(web: OpenBrowser, limit: int) -> list[str]:
    page = _try("links", web.read, "I couldn't read your browser.")
    return [str(n["name"]) for n in web.links()[:limit]] if page is not None else []


def click(web: OpenBrowser, target: str, ordinals: dict[str, int]) -> Optional[str]:
    wanted = (target or "").strip().strip(".,!?")
    for prefix in ("link ", "result ", "button ", "the "):
        if wanted.lower().startswith(prefix):
            wanted = wanted[len(prefix):].strip()
    if not wanted:
        tts.say("Which link should I click?")
        return None
    if _try("read", web.read, "I couldn't read your browser.") is None:
        return None
    shown, place = web.links(), ordinals.get(wanted.lower())
    if place:
        node = shown[place - 1] if place <= len(shown) else None
    else:
        node = _try("seek", lambda: web.seek(wanted), "I couldn't look through the page.")
    if node is None:
        tts.say(f"I couldn't find a link matching {wanted} on this page.")
        return None
    label = str(node["name"])
    if _try("click", lambda: web.input(node["id"], "click"), f"I couldn't click {label}.") is None:
        return None
    tts.say(f"Clicked {label}.")
    return label


def history(web: OpenBrowser, command: str) -> bool:
    def go():
        web.read()
        return web.history(command)

    done = _try(command, go, f"I couldn't go {command}.")
    if done is None:
        return False
    if not done["changed"]:
        tts.say(f"I pressed {command}, but the page didn't change.")
        return False
    tts.say("Went back." if command == "back" else "Went forward.")
    return True


def read(web: OpenBrowser) -> str:
    if _try("read", web.read, "I couldn't read your browser.") is None:
        return ""
    names = [str(n["name"]) for n in web.links()[:4]]
    line = f"You're on {web.title or 'this page'}." + (f" Links include: {', '.join(names)}." if names else "")
    tts.say(line)
    return line


def _first_link(web: OpenBrowser, *parts: str, timeout_s: float = 10.0) -> Optional[dict]:
    deadline = time.monotonic() + timeout_s
    while True:
        found = next((n for n in web.links() if any(p in str(n.get("href") or "") for p in parts)), None)
        if found is not None or time.monotonic() >= deadline:
            return found
        time.sleep(0.4)
        web.read()


def youtube(web: OpenBrowser, query: str) -> bool:
    if not query:
        return bool(open_page(web, "https://www.youtube.com/", "Opening YouTube."))
    tts.say(f"Opening YouTube and looking for {query}")

    def go() -> bool:
        web.open(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
        first = _first_link(web, "/watch?v=")
        if first is None:
            return False
        return bool(web.input(first["id"], "click")["changed"])

    played = _try("youtube", go, "I couldn't use YouTube.")
    if played is False:
        tts.say("I opened the results but couldn't open the first video.")
    return played is not None


def music(web: OpenBrowser, song: str) -> bool:
    tts.say(f"Opening YouTube Music and playing {song}")

    def go() -> bool:
        web.open(f"https://music.youtube.com/search?q={quote_plus(song)}")
        first = _first_link(web, "watch?v=")
        node = web.find("Play", _PLAY) or first
        if node is None:
            return False
        web.input(node["id"], "click")
        return True

    started = _try("music", go, "I couldn't use YouTube Music.")
    if started is False:
        tts.say(f'I couldn\'t find "{song}" on YouTube Music.')
    return bool(started)


def playing(web: OpenBrowser, timeout_s: float) -> Optional[bool]:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            web.read()
        except AgentError:
            return None
        if web.find("Pause", _PLAY) is not None:
            return True
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.5)


def book(web: OpenBrowser, name: str) -> bool:
    tts.say(f"Looking for the book {name}")

    def go() -> bool:
        web.open(f"https://www.google.com/search?tbm=bks&q={quote_plus(name)}")
        first = _first_link(web, "books.google.", "google.com/books/")
        if first is None:
            return False
        web.input(first["id"], "click")
        return "books" in web.url

    opened = _try("book", go, "I couldn't open the book.")
    if opened is False:
        tts.say("I opened the book results but couldn't open the first one.")
    return bool(opened)


def join_meet(web: OpenBrowser, link: Optional[str], *, report_failure: bool = True) -> bool:
    if not link:
        tts.say("No meeting link is set.")
        return False
    url = link if link.startswith("http") else f"https://meet.google.com/{link}"
    tts.say("Opening Google Meet")

    def go() -> bool:
        web.open(url)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            button = next((b for b in (web.find(text, _PLAY) for text in _JOIN) if b is not None), None)
            if button is not None:
                web.input(button["id"], "click")
                return True
            time.sleep(0.5)
            web.read()
        return False

    joined = _try("meet", go, "I couldn't open the meeting.")
    if joined is False and report_failure:
        tts.say("I couldn't find the join button -- you may need to join manually.")
    return bool(joined)
