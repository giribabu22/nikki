"""Tests for nikki/mood_weighting.py -- the Phase 3 context-driven mood engine."""
import pytest

from nikki import moods
from nikki.mood_weighting import (
    RecentEvents,
    assemble_weights,
    context_summary,
    describe_context,
    event_adjustments,
    needs_adjustments,
    pick_mood,
    startup_mood,
)
from nikki.needs import Needs


@pytest.fixture
def needs(tmp_path):
    return Needs(path=tmp_path / "needs.json")


class _WeightMaxRng:
    """Picks the mood with the highest weight, recording the table it saw --
    so tests can assert the context weights drive the outcome without any
    randomness (rng.choices is given a weighted population either way)."""

    def __init__(self):
        self.seen = None

    def choices(self, population, weights, k=1):
        self.seen = list(zip(population, weights))
        return [max(self.seen, key=lambda pw: pw[1])[0]]


# -- needs -> mood shifts -------------------------------------------------


def test_high_sleepiness_raises_sleepy(needs):
    needs._values["sleepiness"] = 95.0
    adj = needs_adjustments(needs)
    assert adj.get("sleepy", 0.0) > 0
    assert adj.get("excited", 0.0) < 0


def test_high_stress_raises_nervous_and_grumpy(needs):
    needs._values["stress"] = 85.0
    adj = needs_adjustments(needs)
    assert adj.get("nervous", 0.0) > 0
    assert adj.get("grumpy", 0.0) > 0
    assert adj.get("playful", 0.0) < 0


def test_low_energy_raises_sleepy(needs):
    needs._values["energy"] = 10.0
    adj = needs_adjustments(needs)
    assert adj.get("sleepy", 0.0) > 0


def test_high_excitement_raises_excited(needs):
    needs._values["excitement"] = 90.0
    assert needs_adjustments(needs).get("excited", 0.0) > 0


def test_resting_needs_shift_nothing(needs):
    assert needs_adjustments(needs) == {}


# -- event -> mood shifts ------------------------------------------------


def test_music_raises_playful_and_excited():
    adj = event_adjustments({"music"})
    assert adj.get("playful", 0.0) > 0
    assert adj.get("excited", 0.0) > 0


def test_battery_low_raises_nervous():
    adj = event_adjustments({"battery_low"})
    assert adj.get("nervous", 0.0) > 0
    assert adj.get("sleepy", 0.0) > 0


def test_notification_raises_curious():
    adj = event_adjustments({"notification"})
    assert adj.get("curious", 0.0) > 0


def test_unknown_events_are_ignored():
    assert event_adjustments({"spaceship_landing"}) == {}


# -- assembled table -----------------------------------------------------


def test_assemble_weights_shifts_sleepy_up_and_excited_down(needs):
    needs._values["sleepiness"] = 95.0
    weights = assemble_weights(12, needs, set())
    base = moods.weights_for_hour(12)
    assert weights["sleepy"] > base["sleepy"]
    assert weights["excited"] < base["excited"]
    assert len(weights) == len(moods.MOODS)


def test_assemble_weights_music_raises_playful(needs):
    weights = assemble_weights(12, needs, {"music"})
    assert weights["playful"] > moods.weights_for_hour(12)["playful"]


def test_weights_never_go_negative(needs):
    needs._values["sleepiness"] = 0.0  # fully rested: sleepy gets hammered
    needs._values["excitement"] = 0.0
    weights = assemble_weights(12, needs, {"music", "notification", "battery_low"})
    assert all(w >= 0.0 for w in weights.values())


# -- pick / startup consume the context table ----------------------------


def test_pick_mood_prefers_context_bumped_mood(needs):
    # At night (hour 3) sleepy is already favored; the needs bump on top
    # must make it dominate a max-weight pick.
    needs._values["sleepiness"] = 95.0
    rng = _WeightMaxRng()
    picked = pick_mood("happy", 3, needs, set(), rng=rng)
    assert picked == "sleepy"
    seen = dict(rng.seen)
    assert seen["sleepy"] > moods.weights_for_hour(3)["sleepy"]


def test_pick_mood_music_prefers_playful_in_evening(needs):
    # Evening already leans playful; music playing pushes it over the top.
    rng = _WeightMaxRng()
    assert pick_mood("happy", 19, needs, {"music"}, rng=rng) == "playful"


def test_pick_mood_excludes_current(needs):
    needs._values["stress"] = 95.0
    rng = _WeightMaxRng()
    assert pick_mood("nervous", 12, needs, set(), rng=rng) != "nervous"


def test_startup_mood_valid_with_context(needs):
    needs._values["stress"] = 95.0
    for hour in range(24):
        assert startup_mood(hour, needs, {"battery_low"}) in moods.MOODS


# -- RecentEvents bus tracking -------------------------------------------


def test_recent_events_tracks_music_state_playing():
    # Audit fix: the mood engine now listens to the sensor truth
    # ("music_state" with a playing payload), not the gated "music"
    # dance-reaction event.
    from PySide6.QtCore import QCoreApplication

    from nikki.bus import EventBus

    QCoreApplication.instance() or QCoreApplication([])
    bus = EventBus()
    events = RecentEvents()
    events.subscribe_to(bus)
    assert events.active() == set()
    bus.publish("music_state", playing=True)
    assert "music" in events.active()


def test_recent_events_ignores_music_stopped():
    # A stopped song (playing=False) must not start the mood window.
    from PySide6.QtCore import QCoreApplication

    from nikki.bus import EventBus

    QCoreApplication.instance() or QCoreApplication([])
    bus = EventBus()
    events = RecentEvents()
    events.subscribe_to(bus)
    bus.publish("music_state", playing=False)
    assert "music" not in events.active()


def test_recent_events_ignores_old_dance_reaction_event():
    # Negative regression guard (audit fix): the "music" event is the
    # gated dance-reaction event for the Phase 9 table, NOT the sensor
    # truth -- it must never start the mood engine's music window.
    from PySide6.QtCore import QCoreApplication

    from nikki.bus import EventBus

    QCoreApplication.instance() or QCoreApplication([])
    bus = EventBus()
    events = RecentEvents()
    events.subscribe_to(bus)
    bus.publish("music")  # the old (now-unsubscribed) event name
    assert "music" not in events.active()


def test_recent_events_still_tracks_other_sensor_events():
    from PySide6.QtCore import QCoreApplication

    from nikki.bus import EventBus

    QCoreApplication.instance() or QCoreApplication([])
    bus = EventBus()
    events = RecentEvents()
    events.subscribe_to(bus)
    bus.publish("notification")
    bus.publish("battery_low")
    assert {"notification", "battery_low"} <= events.active()


def test_recent_events_window_expires(monkeypatch):
    import nikki.mood_weighting as mw

    now = 1000.0
    monkeypatch.setattr(mw.time, "monotonic", lambda: now)
    events = RecentEvents()
    events._note("music")  # recorded at t=1000, music window is 600s
    assert events.active() == {"music"}
    now = 1601.0  # just past the window
    assert events.active() == set()


# -- surfacing recent context to the user -----------------------------------


def test_context_summary_empty_when_nothing_recent():
    events = RecentEvents()
    assert context_summary(events) == ""
    assert describe_context(events) is None


def test_context_summary_labels_active_events():
    events = RecentEvents()
    events._note("music")
    events._note("battery_low")
    assert context_summary(events) == "battery low, music"


def test_describe_context_mentions_active_events():
    events = RecentEvents()
    events._note("music")
    events._note("notification")
    text = describe_context(events)
    assert "music" in text
    assert "notification" in text


def test_describe_context_mentions_battery():
    events = RecentEvents()
    events._note("battery_low")
    assert "battery" in describe_context(events)
