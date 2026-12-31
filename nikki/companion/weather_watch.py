"""Weather-driven visuals & ambient reactions -- "opens a tiny umbrella when
it's raining" / "wears sunglasses on sunny days" -- built on the same
wttr.in fetch nikki/companion/info.py's morning-briefing weather lookup already uses,
just polled in the background and classified into a condition Nikki can
react to visually, instead of weather only ever being a spoken lookup on
request.

Same background-thread shape as the other watchers, but on a much slower
cadence (weather doesn't change minute to minute, and wttr.in is a shared
free service with no key -- no reason to hammer it): default 30 minutes,
configurable via NIKKI_WEATHER_POLL_MINUTES for manual testing. Effectively
opt-in: NIKKI_HOME_LOCATION must be set (the same requirement the morning
briefing already has) or there's nothing to look up and the watcher never
starts.

Events published (on a condition change only):
  - "weather_state"                {"condition": "rain"|"snow"|"sunny"|None}
  - "weather_rain"/"weather_snow"/"weather_sunny"   no payload, fired once
    per newly-entered condition (skipped for None/unclassified conditions
    like "cloudy" -- there's no accessory or line for those)
"""
from __future__ import annotations

import os
import threading

from nikki.core import config
from nikki.core.config import HOME_LOCATION

_INITIAL_HOME_LOCATION = HOME_LOCATION

_POLL_MIN_DEFAULT = 30.0
_UNSET = object()

_RAIN_WORDS = ("rain", "drizzle", "shower", "thunderstorm", "sleet")
_SNOW_WORDS = ("snow", "blizzard", "flurr")
_SUNNY_WORDS = ("sunny", "clear")


def poll_minutes() -> float:
    return float(os.getenv("NIKKI_WEATHER_POLL_MINUTES", str(_POLL_MIN_DEFAULT)))


def classify_condition(text: str) -> str | None:
    """Maps a wttr.in condition string (e.g. "Light rain", "Sunny", "Partly
    cloudy") to "rain"/"snow"/"sunny", or None for anything else (cloudy,
    overcast, fog, mist... no accessory or line for those). Pure so tests
    can drive every wording variant directly, no network involved."""
    text_l = (text or "").strip().lower()
    if not text_l:
        return None
    if any(word in text_l for word in _RAIN_WORDS):
        return "rain"
    if any(word in text_l for word in _SNOW_WORDS):
        return "snow"
    if any(word in text_l for word in _SUNNY_WORDS):
        return "sunny"
    return None


def _fetch_condition(place: str) -> str | None:
    """wttr.in's %C format -- a short plain-text condition description,
    e.g. "Sunny", "Light rain". None on any network problem (never raises;
    the watcher just tries again next poll)."""
    import requests

    from nikki.companion.info import lookup_allowed

    if not lookup_allowed() or not place.strip():
        return None
    try:
        resp = requests.get(f"https://wttr.in/{requests.utils.quote(place)}?format=%C", timeout=8)
        resp.raise_for_status()
        return resp.text.strip()
    except requests.RequestException:
        return None


class WeatherWatcher:
    """Background thread publishing weather_state / weather_<condition>.
    First poll seeds silently -- a restart never fires a reaction for
    whatever the weather already happened to be."""

    def __init__(
        self,
        bus=None,
        place: str | None = None,
        poll_min: float | None = None,
        fetch_fn=_fetch_condition,
    ) -> None:
        self._bus = bus
        self._place_override = place
        self._place = HOME_LOCATION if place is None else place
        self._poll_s = (poll_min if poll_min is not None else poll_minutes()) * 60.0
        self._fetch_fn = fetch_fn
        self._condition = _UNSET
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _active_place(self) -> str:
        if self._place_override is not None:
            return self._place_override
        if self._place != _INITIAL_HOME_LOCATION:
            return self._place
        if HOME_LOCATION != _INITIAL_HOME_LOCATION:
            return HOME_LOCATION
        return config.home_location()

    def subscribe_to(self, bus) -> None:
        self._bus = bus

    def start(self) -> None:
        if self._thread is not None or not self._active_place():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def check(self) -> None:
        place = self._active_place()
        if not place:
            return
        text = self._fetch_fn(place)
        if text is None:
            return
        condition = classify_condition(text)
        if condition == self._condition:
            return
        seeded = self._condition is not _UNSET
        self._condition = condition
        if not seeded:
            return
        if self._bus is None:
            return
        self._bus.publish("weather_state", condition=condition)
        if condition is not None:
            self._bus.publish(f"weather_{condition}")

    def _run(self) -> None:
        while not self._stop.wait(self._poll_s):
            try:
                self.check()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.weather_watch:149", _nikki_exc)
