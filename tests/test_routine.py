"""Tests for nikki/ai/routine.py -- the Phase 7 daily routine scheduler."""
from nikki.ai.routine import RoutineScheduler, _QUIPS, _fake_hour, bucket_for_hour, transition_quip


class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


# -- bucket boundaries mirror moods.py exactly ------------------------------

def test_bucket_for_hour_boundaries():
    # Same boundaries as moods.weights_for_hour(): night 23-5, morning 6-10,
    # midday 11-16, evening 17-20, late_evening 21-22.
    assert bucket_for_hour(0) == "night"
    assert bucket_for_hour(5) == "night"
    assert bucket_for_hour(6) == "morning"
    assert bucket_for_hour(10) == "morning"
    assert bucket_for_hour(11) == "midday"
    assert bucket_for_hour(16) == "midday"
    assert bucket_for_hour(17) == "evening"
    assert bucket_for_hour(20) == "evening"
    assert bucket_for_hour(21) == "late_evening"
    assert bucket_for_hour(22) == "late_evening"
    assert bucket_for_hour(23) == "night"


def test_buckets_match_moods_partition():
    """The roadmap says reuse moods.py's hour-bucket concept, don't invent
    new ones -- so every hour that moods.weights_for_hour groups together
    must land in the same routine bucket, and no two different mood tables
    may share a routine bucket."""
    from nikki.ai import moods

    hour_to_mood_table = {h: tuple(sorted(moods.weights_for_hour(h).items())) for h in range(24)}
    mood_groups = {}
    for h, table in hour_to_mood_table.items():
        mood_groups.setdefault(table, []).append(h)
    for hours in mood_groups.values():
        buckets = {bucket_for_hour(h) for h in hours}
        assert len(buckets) == 1, f"mood group {hours} splits across buckets {buckets}"
    bucket_hours = {}
    for h in range(24):
        bucket_hours.setdefault(bucket_for_hour(h), []).append(h)
    assert sorted(bucket_hours.values()) == sorted(mood_groups.values())


# -- exactly one event per boundary crossing --------------------------------

def test_first_check_is_silent_seed():
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 8)  # morning
    s.check()
    assert bus.events == []


def test_exactly_one_event_per_boundary_crossing():
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 0)
    transitions = []
    for hour in (5, 5, 6, 7, 11, 16, 17):  # 5=night, 6=morning, 11=midday, 17=evening
        s._now_fn = lambda h=hour: h
        s.check()
        transitions.extend(e for e in bus.events if e[0] == "routine_transition")
        bus.events.clear()
    assert transitions == [
        ("routine_transition", {"from_bucket": "night", "to_bucket": "morning"}),
        ("routine_transition", {"from_bucket": "morning", "to_bucket": "midday"}),
        ("routine_transition", {"from_bucket": "midday", "to_bucket": "evening"}),
    ]


def test_no_duplicate_events_within_same_bucket():
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 10)  # morning
    s.check()  # seed
    bus.events.clear()
    for _ in range(10):  # ten ticks, same bucket
        s.check()
    assert bus.events == []


def test_wraparound_night_boundary():
    """23 -> 0 stays night (no false transition at midnight); 5 -> 6 is the
    real night->morning crossing."""
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 23)
    s.check()
    bus.events.clear()
    s._now_fn = lambda: 0  # still night
    s.check()
    assert bus.events == []
    s._now_fn = lambda: 6  # morning
    s.check()
    assert bus.events == [("routine_transition", {"from_bucket": "night", "to_bucket": "morning"})]


def test_check_returns_current_bucket():
    s = RoutineScheduler(bus=_FakeBus(), now_fn=lambda: 14)
    assert s.check() == "midday"


# -- quips ------------------------------------------------------------------

def test_transition_quip_membership():
    for bucket in ("morning", "midday", "evening", "late_evening", "night"):
        assert transition_quip(bucket) in _QUIPS[bucket]


def test_transition_quip_unknown_bucket_has_fallback():
    assert isinstance(transition_quip("unknown"), str)


# -- fake hour debug clock --------------------------------------------------

def test_fake_hour_env_override(monkeypatch):
    monkeypatch.setenv("NIKKI_FAKE_HOUR", "14")
    assert _fake_hour() == 14
    monkeypatch.setenv("NIKKI_FAKE_HOUR", "not-a-number")
    assert _fake_hour() is None
    monkeypatch.delenv("NIKKI_FAKE_HOUR")
    assert _fake_hour() is None
