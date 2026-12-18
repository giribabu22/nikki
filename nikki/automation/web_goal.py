"""What a web request is asking for, read the way a person would read it.

parse() turns "open amazon and search for earbuds", "play believer on
youtube", "find the cheapest iphone on flipkart and tell me the price" into
a WebGoal: play something, search a site, open a site, or a job for the
browser agent (anything that needs judging pages, several steps, or acting
on a site). The WEB_GOAL intent sends each kind to the right place."""
from __future__ import annotations

import re
import webbrowser
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import quote, quote_plus


@dataclass(frozen=True)
class Site:
    name: str
    home: str
    search: str = ""
    app_too: bool = False


SITES: dict[str, Site] = {
    "youtube music": Site("YouTube Music", "https://music.youtube.com", "https://music.youtube.com/search?q={q}"),
    "yt music": Site("YouTube Music", "https://music.youtube.com", "https://music.youtube.com/search?q={q}"),
    "youtube": Site("YouTube", "https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "amazon": Site("Amazon", "https://www.amazon.in", "https://www.amazon.in/s?k={q}"),
    "flipkart": Site("Flipkart", "https://www.flipkart.com", "https://www.flipkart.com/search?q={q}"),
    "myntra": Site("Myntra", "https://www.myntra.com", "https://www.myntra.com/{path}"),
    "ebay": Site("eBay", "https://www.ebay.com", "https://www.ebay.com/sch/i.html?_nkw={q}"),
    "wikipedia": Site("Wikipedia", "https://en.wikipedia.org", "https://en.wikipedia.org/w/index.php?search={q}"),
    "google maps": Site("Google Maps", "https://www.google.com/maps", "https://www.google.com/maps/search/{path}"),
    "maps": Site("Google Maps", "https://www.google.com/maps", "https://www.google.com/maps/search/{path}"),
    "google": Site("Google", "https://www.google.com", "https://www.google.com/search?q={q}"),
    "bing": Site("Bing", "https://www.bing.com", "https://www.bing.com/search?q={q}"),
    "duckduckgo": Site("DuckDuckGo", "https://duckduckgo.com", "https://duckduckgo.com/?q={q}"),
    "github": Site("GitHub", "https://github.com", "https://github.com/search?q={q}"),
    "stack overflow": Site("Stack Overflow", "https://stackoverflow.com", "https://stackoverflow.com/search?q={q}"),
    "stackoverflow": Site("Stack Overflow", "https://stackoverflow.com", "https://stackoverflow.com/search?q={q}"),
    "reddit": Site("Reddit", "https://www.reddit.com", "https://www.reddit.com/search/?q={q}"),
    "linkedin": Site("LinkedIn", "https://www.linkedin.com", "https://www.linkedin.com/search/results/all/?keywords={q}"),
    "imdb": Site("IMDb", "https://www.imdb.com", "https://www.imdb.com/find/?q={q}"),
    "quora": Site("Quora", "https://www.quora.com", "https://www.quora.com/search?q={q}"),
    "naukri": Site("Naukri", "https://www.naukri.com"),
    "indeed": Site("Indeed", "https://in.indeed.com", "https://in.indeed.com/jobs?q={q}"),
    "spotify": Site("Spotify", "https://open.spotify.com", "https://open.spotify.com/search/{path}", app_too=True),
    "netflix": Site("Netflix", "https://www.netflix.com", "https://www.netflix.com/search?q={q}", app_too=True),
    "gmail": Site("Gmail", "https://mail.google.com", "https://mail.google.com/mail/u/0/#search/{path}"),
    "swiggy": Site("Swiggy", "https://www.swiggy.com"),
    "zomato": Site("Zomato", "https://www.zomato.com"),
    "bigbasket": Site("BigBasket", "https://www.bigbasket.com", "https://www.bigbasket.com/ps/?q={q}"),
    "blinkit": Site("Blinkit", "https://blinkit.com", "https://blinkit.com/s/?q={q}"),
    "irctc": Site("IRCTC", "https://www.irctc.co.in"),
    "makemytrip": Site("MakeMyTrip", "https://www.makemytrip.com"),
    "goibibo": Site("Goibibo", "https://www.goibibo.com"),
    "cleartrip": Site("Cleartrip", "https://www.cleartrip.com"),
    "booking": Site("Booking.com", "https://www.booking.com"),
    "airbnb": Site("Airbnb", "https://www.airbnb.co.in"),
    "redbus": Site("redBus", "https://www.redbus.in"),
    "bookmyshow": Site("BookMyShow", "https://in.bookmyshow.com"),
    "tripadvisor": Site("Tripadvisor", "https://www.tripadvisor.in", "https://www.tripadvisor.in/Search?q={q}"),
}

_SITE = "(?P<site>" + "|".join(re.escape(k).replace(r"\ ", r"\s?") for k in sorted(SITES, key=len, reverse=True)) + r")(?:\.com|\.in|\.co\.in|\.org)?"
_LEAD = re.compile(
    r"^(?:(?:hey|ok|okay|hi)\s+)?(?:nikki[,!]?\s+)?"
    r"(?:(?:please|kindly|just|now|so|then|also)\s+|(?:can|could|would|will) you\s+|"
    r"i (?:need|want|would like|'d like) (?:you )?to\s+|let'?s\s+|go ahead and\s+|help me\s+)*"
)
_TAIL = re.compile(r"(?:\s+(?:please|for me|right now|now|nikki))+$|[\s.!?,]+$")
_GO = r"(?:open|go to|go on|goto|visit|launch|use|head to|take me to|check)"
_SEARCH = r"(?:search(?: up)?|look up|look|find|show me|browse)(?: for)?"
_PLAY = r"(?:play|put on|start playing|listen to|watch)"

_PLAY_ON = re.compile(rf"^{_PLAY}\s+(?P<q>.+?)\s+(?:on|in|from|using|at)\s+(?:the\s+)?{_SITE}$")
_GO_PLAY = re.compile(rf"^{_GO}\s+{_SITE}\s+(?:and|then|to|,)\s*(?:then\s+)?{_PLAY}\s+(?P<q>.+)$")
_SEARCH_ON = re.compile(rf"^{_SEARCH}\s+(?P<q>.+?)\s+(?:on|in|at|from|using)\s+(?:the\s+)?{_SITE}$")
_SITE_FOR = re.compile(rf"^(?:search|look up|check)\s+{_SITE}\s+for\s+(?P<q>.+)$")
_GO_SEARCH = re.compile(rf"^{_GO}\s+{_SITE}\s+(?:and|then|to|,)\s*(?:then\s+)?{_SEARCH}\s+(?P<q>.+)$")
_GO_DO = re.compile(rf"^{_GO}\s+{_SITE}\s+(?:and|then|to|,)\s*(?P<rest>.+)$")
_ON_SITE = re.compile(rf"\b(?:on|at|from|in|using|via)\s+(?:the\s+)?{_SITE}\b")
_NAMED_SITE = re.compile(
    rf"\b(?:on|at|from|in|using|via|open|visit|go to|goto|search|use|check|to)\s+(?:the\s+)?{_SITE}\b"
)
_OPEN = re.compile(rf"^(?:open|go to|goto|visit|launch|take me to|head to)\s+(?:the\s+)?{_SITE}(?:\s+(?:website|site|page))?$")

_JOB = re.compile(
    r"\b(?:cheapest|cheaper|lowest|best|top\s+(?:\d+|three|five|ten)|compare|comparison|under|below|less than|"
    r"within|reviews?|ratings?|rated|book|order|buy|purchase|add\b.*\bto\s+(?:my\s+|the\s+)?(?:cart|basket|wishlist)|"
    r"checkout|check out|sign ?up|register|apply|fill|subscribe|download|tell me|let me know|read (?:me|out)|"
    r"what(?:'s| is| are| was)|how (?:much|many|long)|which|when|who|where|find out|summari[sz]e|price|prices|cost|"
    r"available|availability|in stock|track|and then|then)\b"
)


@dataclass(frozen=True)
class WebGoal:
    kind: str
    site: str = ""
    query: str = ""
    goal: str = ""

    @property
    def site_info(self) -> Optional[Site]:
        return SITES.get(_site_key(self.site)) if self.site else None


def _site_key(raw: str) -> str:
    key = re.sub(r"\s+", " ", raw.lower().strip())
    if key in SITES:
        return key
    squashed = key.replace(" ", "")
    for name in SITES:
        if name.replace(" ", "") == squashed:
            return name
    return key


def clean(text: str) -> str:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip()
    t = _LEAD.sub("", t)
    return _TAIL.sub("", t).strip()


def _query(raw: str) -> str:
    q = re.sub(r"^(?:for|some|a|an|the)\s+", "", raw.strip())
    return q.strip(" .,!?\"'")


def parse(text: str) -> Optional[WebGoal]:
    t = clean(text)
    if not t:
        return None
    for pattern in (_PLAY_ON, _GO_PLAY):
        m = pattern.match(t)
        if m and _query(m.group("q")):
            return WebGoal("play", _site_key(m.group("site")), _query(m.group("q")), t)
    for pattern in (_SEARCH_ON, _SITE_FOR, _GO_SEARCH):
        m = pattern.match(t)
        if m and _query(m.group("q")):
            q = _query(m.group("q"))
            if _JOB.search(q):
                return WebGoal("task", _site_key(m.group("site")), q, t)
            return WebGoal("site_search", _site_key(m.group("site")), q, t)
    m = _GO_DO.match(t)
    if m:
        return WebGoal("task", _site_key(m.group("site")), "", t)
    m = _OPEN.match(t)
    if m and "." not in t:
        key = _site_key(m.group("site"))
        if SITES[key].app_too:
            return None
        return WebGoal("open", key, "", t)
    m = _ON_SITE.search(t)
    if m and _JOB.search(t[: m.start()]) and not t.startswith(("play ", "watch ", "listen ")):
        return WebGoal("task", _site_key(m.group("site")), "", t)
    return None


def search_url(site_key: str, query: str) -> str:
    site = SITES.get(_site_key(site_key))
    if site is None or not site.search:
        return ""
    return site.search.format(q=quote_plus(query), path=quote(query))


_JUDGING_WORDS = re.compile(
    r"\b(?:cheapest|cheaper|lowest(?: price)?|best|top\s+(?:\d+|three|five|ten)|the|a|an|some|prices?|cost|deals?|"
    r"online|buy|find|and tell me.*|and let me know.*)\b"
)


def _search_words(query: str) -> str:
    return re.sub(r"\s+", " ", _JUDGING_WORDS.sub(" ", query or "")).strip()


def search_page_for(url: str, query: str) -> str:
    """A known site's own results page for `query` when `url` is that
    site's address, else `url` unchanged."""
    from urllib.parse import urlsplit

    def host(u: str) -> str:
        h = (urlsplit(u if "://" in u else f"https://{u}").hostname or "").lower()
        return h[4:] if h.startswith("www.") else h

    words = _search_words(query)
    target = host(url)
    if not words or not target:
        return url
    path = urlsplit(url if "://" in url else f"https://{url}").path
    if path not in ("", "/"):
        return url
    for key, site in SITES.items():
        if site.search and host(site.home) == target:
            words = re.sub(rf"\b(?:on |at |from )?{re.escape(key)}(?:\.com|\.in)?\b", " ", words, flags=re.IGNORECASE)
            words = re.sub(r"\s+", " ", words).strip()
            return search_url(key, words) if words else url
    return url


def hint_for(goal: str) -> str:
    """One line for the agent: where to start on the site the goal names."""
    t = clean(goal)
    m = _NAMED_SITE.search(t)
    if not m:
        return ""
    site = SITES[_site_key(m.group("site"))]
    parsed = parse(goal)
    words = _search_words(parsed.query) if parsed is not None else ""
    if site.search and words and parsed.site == _site_key(m.group("site")):
        return f"Start here, {site.name}'s own search for the user's words: {search_url(parsed.site, words)}"
    if site.search:
        example = site.search.format(q="WORDS", path="WORDS")
        return f"{site.name}'s own search: {example} (put the search words in place of WORDS)."
    return f"{site.name} is at {site.home}."


def open_url(url: str) -> None:
    webbrowser.open(url)


def _say(text: str) -> None:
    from nikki.interaction import tts

    tts.say(text)


def register(cmd_mod: Any) -> None:
    from nikki.agent import control
    from nikki.core.intents import REGISTRY, ActionResult, Intent, Risk

    def matcher(text: str) -> Optional[dict]:
        if re.match(r"^web (?:research|task)\s*:", text.strip().lower()):
            return None
        goal = parse(text)
        if goal is None:
            return None
        if goal.kind == "play" and goal.site in ("youtube",):
            return None
        return {"kind": goal.kind, "site": goal.site, "query": goal.query, "goal": goal.goal}

    def handler(state, text, match_info=None, browser=None, **_kw):
        info = match_info or matcher(text) or {}
        kind, key, query, goal = info.get("kind"), info.get("site", ""), info.get("query", ""), info.get("goal") or text
        site = SITES.get(key)
        name = site.name if site else key
        if query and kind in ("site_search", "task", "play"):
            from nikki.agent.gateway import permission_speech
            from nikki.core.permissions import lookup_allowed

            if not lookup_allowed():
                speech = permission_speech("network_lookup")
                _say(speech)
                return ActionResult(intent="WEB_GOAL", ok=False, speech=speech,
                                    data={"error": "permission_denied", "permission": "network_lookup"})
        if kind == "task":
            if control.enabled():
                ok, speech = control.start(state, goal, None)
                _say(speech)
                if ok:
                    cmd_mod._action_done(state, "agent_task", goal)
                return ActionResult(intent="WEB_GOAL", ok=ok, speech=speech, is_action=ok, data={"for_model": speech})
            url = search_url(key, query) if query else ""
            if url:
                open_url(url)
                speech = (f"Web tasks are switched off, so I searched {name} for {query} instead. "
                          "Turn on 'Do web tasks for me' in the Hub and I can finish jobs like this myself.")
            else:
                if site:
                    open_url(site.home)
                speech = (f"I opened {name}. Web tasks are switched off; turn on 'Do web tasks for me' in the Hub "
                          "and I'll do the rest myself.")
            _say(speech)
            return ActionResult(intent="WEB_GOAL", ok=True, speech=speech, data={"for_model": speech})
        if kind == "play":
            from nikki.agent.skills import play_media

            ok, speech, spoke = play_media.run(key, query, browser=browser, open_url=open_url)
            if not spoke:
                _say(speech)
            action = "play_music" if key in ("youtube music", "yt music") else "web_search"
            detail = query if action == "play_music" else f"{name}: {query}"
            cmd_mod._action_done(state, action, detail)
            return ActionResult(intent="WEB_GOAL", ok=ok, speech="" if spoke else speech, detail=query, is_action=not spoke, data={"for_model": speech})
        if kind in ("site_search", "open"):
            from nikki.agent.skills import site_search

            ok, speech = site_search.run(key, query, kind=kind, open_url=open_url)
            if ok:
                _say(speech)
                cmd_mod._action_done(state, "open_website" if kind == "open" else "web_search", name if kind == "open" else f"{name}: {query}")
                return ActionResult(intent="WEB_GOAL", ok=True, speech=speech, data={"for_model": speech})
        return ActionResult(intent="WEB_GOAL", ok=False, speech="", data={"for_model": "nothing to do"})

    REGISTRY.register(Intent(name="WEB_GOAL", description="Search a site, open it, or do a job on it, as asked",
                             risk=Risk.LOW, priority=86, category="Info & Web", matcher=matcher, handler=handler))
