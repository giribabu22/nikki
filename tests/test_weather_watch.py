"""Tests for nikki/companion/weather_watch.py -- weather-driven visuals (umbrella on
rain, sunglasses on sunny days) and the ambient reaction events.

Covers the pure classification (classify_condition), the watcher's seeding
behavior (no replay of whatever the weather already was), condition-change
publishing, and the no-configured-location gate."""
from nikki.companion.weather_watch import WeatherWatcher, classify_condition


# -- pure classification -----------------------------------------------------

def test_classify_condition_rain_words():
    for text in ("Light rain", "RAIN", "Heavy drizzle", "Thunderstorm", "Sleet showers"):
        assert classify_condition(text) == "rain", text


def test_classify_condition_snow_words():
    for text in ("Snow", "Light snow flurries", "Blizzard"):
        assert classify_condition(text) == "snow", text


def test_classify_condition_sunny_words():
    for text in ("Sunny", "Clear", "Clear sky"):
        assert classify_condition(text) == "sunny", text


def test_classify_condition_unclassified_or_empty():
    assert classify_condition("Partly cloudy") is None
    assert classify_condition("Overcast") is None
    assert classify_condition("") is None
    assert classify_condition(None) is None


# -- watcher: seeding / publishing --------------------------------------------

class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


def test_no_location_never_starts(monkeypatch):
    watcher = WeatherWatcher(bus=_FakeBus(), place="", fetch_fn=lambda place: "Sunny")
    watcher.start()
    assert watcher._thread is None


def test_first_check_seeds_silently():
    bus = _FakeBus()
    watcher = WeatherWatcher(bus, place="London", fetch_fn=lambda place: "Sunny")
    watcher.check()
    assert bus.events == []


def test_condition_change_publishes_state_and_specific_event():
    bus = _FakeBus()
    box = {"text": "Cloudy"}
    watcher = WeatherWatcher(bus, place="London", fetch_fn=lambda place: box["text"])
    watcher.check()  # seed: unclassified
    box["text"] = "Heavy rain"
    watcher.check()
    assert ("weather_state", {"condition": "rain"}) in bus.events
    assert ("weather_rain", {}) in bus.events


def test_unchanged_condition_publishes_nothing():
    bus = _FakeBus()
    watcher = WeatherWatcher(bus, place="London", fetch_fn=lambda place: "Sunny")
    watcher.check()  # seed
    watcher.check()
    assert bus.events == []


def test_transition_to_unclassified_publishes_state_but_no_specific_event():
    bus = _FakeBus()
    box = {"text": "Sunny"}
    watcher = WeatherWatcher(bus, place="London", fetch_fn=lambda place: box["text"])
    watcher.check()  # seed: sunny
    box["text"] = "Overcast"
    watcher.check()
    assert ("weather_state", {"condition": None}) in bus.events
    assert all(name not in ("weather_rain", "weather_snow", "weather_sunny") for name, _ in bus.events)


def test_failed_fetch_publishes_nothing():
    bus = _FakeBus()
    watcher = WeatherWatcher(bus, place="London", fetch_fn=lambda place: None)
    watcher.check()
    watcher.check()
    assert bus.events == []


def test_poll_minutes_default_and_override(monkeypatch):
    from nikki.companion import weather_watch

    monkeypatch.delenv("NIKKI_WEATHER_POLL_MINUTES", raising=False)
    assert weather_watch.poll_minutes() == 30.0
    monkeypatch.setenv("NIKKI_WEATHER_POLL_MINUTES", "5")
    assert weather_watch.poll_minutes() == 5.0


# -- start()/stop() lifecycle -------------------------------------------


def test_stop_resets_thread_so_a_later_start_actually_restarts():
    # Regression: stop() used to set the shutdown Event but never reset
    # self._thread to None or join it -- a later start() call saw
    # self._thread is not None and silently no-opped.
    watcher = WeatherWatcher(place="London", poll_min=0.001, fetch_fn=lambda place: None)
    watcher.start()
    assert watcher._thread is not None
    first_thread = watcher._thread
    watcher.stop()
    assert watcher._thread is None
    assert not first_thread.is_alive()
    watcher.start()
    assert watcher._thread is not None
    assert watcher._thread.is_alive()
    watcher.stop()
