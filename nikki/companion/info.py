"""Lookups that don't need a browser at all: HTTP requests + light HTML parsing,
or the stdlib webbrowser module to just open a URL for the human to look at.

None of this ever used Selenium in the original project -- it's kept here
close to unchanged, except weather now uses wttr.in (a plain-text weather API,
no key needed) instead of scraping Google's weather snippet, which broke
every time Google changed a CSS class name.
"""
from __future__ import annotations

import time
import os
import random
import webbrowser

import requests

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

try:
    from deep_translator import GoogleTranslator
except ImportError:
    GoogleTranslator = None

from nikki.interaction import tts


_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Nikki-assistant/2.0)"}
# "translate X" target language. Default was hardcoded to Telugu (the
# original project's audience); now configurable via .env, default kept.
_TRANSLATE_TARGET = os.getenv("NIKKI_TRANSLATE_TARGET", "te")


def open_search(query: str) -> None:
    tts.say(f"Opening a search for {query}")
    webbrowser.open(f"https://www.google.com/search?q={requests.utils.quote(query)}")


_WEATHER_TTL_S = 600.0  # the briefing, "what's the weather" and the day view share one fetch
_weather_cache: dict[str, tuple[float, str]] = {}


def weather_line(place: str) -> str | None:
    """Same wttr.in fetch as weather() but silent -- returns the line instead
    of speaking it, so nikki/daily.py's morning briefing can fold it into a
    longer spoken summary without a separate, overlapping utterance.

    A reading under ten minutes old is reused rather than refetched. wttr.in
    answers an unknown place (or an outage) with a 200 and an error page, so
    HTML or a multi-line body is treated as a failed fetch instead of being
    read out as the weather."""
    key = place.strip().lower()
    cached = _weather_cache.get(key)
    if cached is not None and time.monotonic() - cached[0] < _WEATHER_TTL_S:
        return cached[1]
    try:
        resp = requests.get(f"https://wttr.in/{requests.utils.quote(place)}?format=3", timeout=8)
        resp.raise_for_status()
        text = resp.text.strip()
    except requests.RequestException:
        return None
    if not text or "<" in text or len(text.splitlines()) > 1 or text.lower().startswith("unknown location"):
        return None
    _weather_cache[key] = (time.monotonic(), text)
    return text


def weather(place: str) -> str | None:
    text = weather_line(place)
    if text is None:
        tts.say(f"Sorry, I couldn't reach the weather service for {place}.")
        return None
    tts.say(text)
    return text


def who_is(query: str) -> str | None:
    """Wikipedia's REST summary API -- a stable, documented, no-key JSON
    endpoint. Trims the extract to at most 2 sentences so Nikki gives a
    crisp JARVIS-style summary rather than a full encyclopedia dump."""
    query = query.strip()
    if not query:
        tts.say("Who?")
        return None
    try:
        resp = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{requests.utils.quote(query)}",
            headers=_HEADERS,
            timeout=8,
        )
        if resp.status_code == 404:
            tts.say(f"I couldn't find anything on {query}.")
            return None
        resp.raise_for_status()
        data = resp.json()
        if data.get("type") == "disambiguation":
            tts.say(f"There are a few different things called {query} -- can you be more specific?")
            return None
        extract = (data.get("extract") or "").strip()
        if not extract:
            tts.say(f"I couldn't find anything on {query}.")
            return None
        # Trim to at most 2 sentences so the reply stays concise.
        sentences = [s.strip() for s in extract.split(".") if s.strip()]
        summary = ". ".join(sentences[:2]) + "."
        tts.say(summary)
        return summary
    except (requests.RequestException, ValueError):
        tts.say("Sorry, that lookup failed.")
        return None


def time_in(place: str) -> str | None:
    """Time lookup: worldtimeapi.org is the primary source (a proper JSON
    API, more reliable than scraping Google's HTML). Falls back to a
    Google search page for place names the API doesn't recognise."""
    place = place.strip()
    if not place:
        tts.say("Time in where?")
        return None
    # Primary: worldtimeapi.org fuzzy search
    try:
        resp = requests.get(
            f"https://worldtimeapi.org/api/timezone/{requests.utils.quote(place.replace(' ', '_'))}",
            headers=_HEADERS,
            timeout=6,
        )
        if resp.status_code == 200:
            data = resp.json()
            dt_str = data.get("datetime", "")
            if dt_str:
                # datetime format: "2024-08-17T14:30:00.123456+05:30"
                from datetime import datetime
                try:
                    dt = datetime.fromisoformat(dt_str)
                    time_str = dt.strftime("%I:%M %p")
                    tts.say(f"It's {time_str} in {place}.")
                    return time_str
                except ValueError:
                    pass
    except requests.RequestException:
        pass
    # Fallback: Google scrape via BeautifulSoup
    if BeautifulSoup is None:
        tts.say("Time lookup requires beautifulsoup4 to be installed.")
        return None
    try:
        resp = requests.get(
            "https://www.google.com/search",
            params={"q": f"time in {place}"},
            headers=_HEADERS,
            timeout=8,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
        snippet = soup.find("div", class_="BNeawe iBp4i AP7Wnd")
        if snippet is None:
            tts.say(f"I couldn't find the time in {place}.")
            return None
        text = snippet.get_text()
        tts.say(f"It's {text} in {place}.")
        return text
    except requests.RequestException:
        tts.say("Sorry, that lookup failed.")
        return None


def news_today() -> str | None:
    """Fetch the top 3 headlines. Tries GNews API (no-key, public feed)
    first, then falls back to NDTV scraping for robustness. Returns a
    spoken summary of up to 3 distinct headlines."""
    headlines: list[str] = []

    # Primary: GNews public RSS feed (no API key, reliable)
    try:
        resp = requests.get(
            "https://gnews.io/api/v4/top-headlines?lang=en&country=in&max=5&apikey=demo",
            headers=_HEADERS, timeout=6,
        )
        if resp.status_code == 200:
            data = resp.json()
            for article in data.get("articles", [])[:3]:
                title = (article.get("title") or "").strip()
                if title:
                    headlines.append(title)
    except requests.RequestException:
        pass

    # Fallback: NDTV scrape
    if not headlines and BeautifulSoup is not None:
        try:
            resp = requests.get("https://www.ndtv.com/latest", headers=_HEADERS, timeout=8)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")
            items = [i.get_text(strip=True) for i in soup.find_all("div", class_="news_Itm")]
            items = [i for i in items if i and "window._taboola" not in i]
            headlines = items[:3]
        except requests.RequestException:
            pass

    if not headlines:
        tts.say("I couldn't reach any news sources right now.")
        return None

    if len(headlines) == 1:
        tts.say(f"Top headline: {headlines[0]}")
    else:
        intro = f"Here are today's top {len(headlines)} headlines. "
        spoken = intro + " Next: ".join(headlines)
        tts.say(spoken)
    return "\n".join(headlines)


def translate(word: str, target: str | None = None) -> str | None:
    word = word.strip()
    if not word:
        tts.say("Translate what?")
        return None
    if GoogleTranslator is None:
        tts.say("Translation requires deep-translator to be installed.")
        return None
    try:
        result = GoogleTranslator(source="auto", target=target or _TRANSLATE_TARGET).translate(word)
        if not result:
            tts.say(f"I couldn't translate {word}.")
            return None
        tts.say(result)
        return result

    except requests.exceptions.RequestException:
        # Distinct from the generic case below -- this is the one failure
        # mode that's actually actionable ("check your connection"), same
        # pattern as who_is/weather's network-vs-nothing-found split.
        tts.say("Sorry, I couldn't reach the translation service -- check your connection.")
        return None
    except Exception:
        tts.say(f"Sorry, I couldn't translate {word}.")
        return None


def define(word: str) -> str | None:
    """dictionaryapi.dev is free, no API key, and returns clean JSON --
    unlike who_is/time_in above, this isn't scraping Google's HTML."""
    word = word.strip()
    try:
        resp = requests.get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{requests.utils.quote(word)}", timeout=8)
        if resp.status_code == 404:
            tts.say(f"I couldn't find a definition for {word}.")
            return None
        resp.raise_for_status()
        entry = resp.json()[0]
        meaning = entry["meanings"][0]
        part_of_speech = meaning.get("partOfSpeech", "")
        definition = meaning["definitions"][0]["definition"]
        text = f"{word}, {part_of_speech}: {definition}" if part_of_speech else f"{word}: {definition}"
        tts.say(text)
        return text
    except (requests.RequestException, KeyError, IndexError, ValueError):
        tts.say(f"Sorry, I couldn't look up {word}.")
        return None


def open_website(name: str) -> None:
    name = name.strip().lower()
    if not name:
        tts.say("What website?")
        return
    if not name.startswith(("http://", "https://")):
        if "." not in name:
            name += ".com"
        name = "https://" + name
    tts.say(f"Opening {name}")
    webbrowser.open(name)


def gold_opportunity(
    target_price: float | None = None,
    location: str | None = None,
    carat: str | None = None,
    weight_grams: float | None = None,
) -> str:
    """Evaluates current gold buying opportunities for user location and speaks summary."""
    from nikki.companion.gold_opportunity import gold_opportunity_summary_text
    summary = gold_opportunity_summary_text(
        target_price=target_price,
        location=location,
        carat=carat,
        weight_grams=weight_grams,
    )
    tts.say(summary)
    return summary


def gold_calculate_cost(
    weight_grams: float = 8.0,
    carat: str = "22k",
    location: str | None = None,
    making_charge_pct: float | None = None,
) -> str:
    """Calculates total jewellery purchase cost including making charges and GST, and speaks summary."""
    from nikki.companion.gold_opportunity import calculate_gold_total
    calc = calculate_gold_total(
        weight_grams=weight_grams,
        carat=carat,
        location=location,
        making_charge_pct=making_charge_pct,
    )
    summary = calc["spoken_summary"]
    tts.say(summary)
    return summary


def set_gold_target_price(target_price: float) -> str:
    """Updates user's target gold price alert in config."""
    from nikki.companion.gold_opportunity import save_gold_config
    save_gold_config({"target_price": float(target_price)})
    msg = f"Target gold price alert set to ₹{target_price:,.0f} per gram."
    tts.say(msg)
    return msg


def set_gold_city(location: str) -> str:
    """Updates user's preferred city for gold rates."""
    from nikki.companion.gold_opportunity import save_gold_config
    clean_loc = location.strip().title()
    save_gold_config({"location": clean_loc})
    msg = f"Preferred gold city updated to {clean_loc}."
    tts.say(msg)
    return msg


def open_gold_dashboard() -> None:
    """Opens the local interactive HTML5 Gold Opportunity Dashboard in the default browser."""
    from pathlib import Path
    dashboard_path = Path(__file__).resolve().parent.parent.parent / "gold_dashboard.html"
    if dashboard_path.exists():
        tts.say("Opening the Gold Price Dashboard.")
        webbrowser.open(dashboard_path.as_uri())
    else:
        tts.say("Gold dashboard file not found.")


def currency_rate(from_currency: str, to_currency: str = "INR") -> str | None:
    """Live currency exchange rate via exchangerate.host (free, no API key).
    Example: currency_rate('USD') -> 'One US dollar is 83.4 Indian rupees.'"""
    from_currency = from_currency.strip().upper()
    to_currency = to_currency.strip().upper()
    if not from_currency:
        tts.say("Which currency do you want the rate for?")
        return None
    try:
        resp = requests.get(
            f"https://open.er-api.com/v6/latest/{from_currency}",
            headers=_HEADERS, timeout=8,
        )
        if resp.status_code == 404 or resp.status_code == 422:
            tts.say(f"I don't recognise the currency code {from_currency}.")
            return None
        resp.raise_for_status()
        data = resp.json()
        rate = data.get("rates", {}).get(to_currency)
        if rate is None:
            tts.say(f"I couldn't find a rate for {from_currency} to {to_currency}.")
            return None
        result = f"One {from_currency} is {rate:.2f} {to_currency}."
        tts.say(result)
        return result
    except (requests.RequestException, ValueError, KeyError):
        tts.say("Sorry, the currency lookup failed.")
        return None


def my_ip() -> str | None:
    """Report the machine's public IP address via ipify.org (free, no key)."""
    try:
        resp = requests.get("https://api.ipify.org?format=json", headers=_HEADERS, timeout=6)
        resp.raise_for_status()
        ip = resp.json().get("ip", "").strip()
        if not ip:
            tts.say("I couldn't determine your IP address.")
            return None
        result = f"Your public IP address is {ip}."
        tts.say(result)
        return result
    except (requests.RequestException, ValueError):
        tts.say("Sorry, I couldn't reach the IP lookup service.")
        return None



