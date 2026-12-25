"""Tests for nikki/ai/routine.py -- the Phase 7 daily routine scheduler and choreography."""
from nikki.ai.routine import (
    ROUTINE_PHASES,
    ROUTINE_PLANS,
    RoutineScheduler,
    _QUIPS,
    _fake_hour,
    ambient_step_for,
    bucket_for_hour,
    care_prompt_for,
    day_tour_steps,
    normalize_phase,
    phase_for_hour,
    routine_plan_for,
    simulate_day_schedule,
    transition_quip,
)


class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


def test_bucket_for_hour_boundaries():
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


def test_first_check_is_silent_seed():
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 8)
    s.check()
    assert bus.events == []


def test_exactly_one_event_per_boundary_crossing():
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 0)
    transitions = []
    for hour in (5, 5, 6, 7, 11, 16, 17):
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
    s = RoutineScheduler(bus=bus, now_fn=lambda: 10)
    s.check()
    bus.events.clear()
    for _ in range(10):
        s.check()
    assert bus.events == []


def test_wraparound_night_boundary():
    """23 -> 0 stays night (no false transition at midnight); 5 -> 6 is the
    real night->morning crossing."""
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 23)
    s.check()
    bus.events.clear()
    s._now_fn = lambda: 0
    s.check()
    assert bus.events == []
    s._now_fn = lambda: 6
    s.check()
    assert bus.events == [("routine_transition", {"from_bucket": "night", "to_bucket": "morning"})]


def test_check_returns_current_bucket():
    s = RoutineScheduler(bus=_FakeBus(), now_fn=lambda: 14)
    assert s.check() == "midday"


def test_transition_quip_membership():
    for bucket in ("morning", "midday", "evening", "late_evening", "night"):
        assert transition_quip(bucket) in _QUIPS[bucket]


def test_transition_quip_unknown_bucket_has_fallback():
    assert isinstance(transition_quip("unknown"), str)


def test_fake_hour_env_override(monkeypatch):
    monkeypatch.setenv("NIKKI_FAKE_HOUR", "14")
    assert _fake_hour() == 14
    monkeypatch.setenv("NIKKI_FAKE_HOUR", "not-a-number")
    assert _fake_hour() is None
    monkeypatch.delenv("NIKKI_FAKE_HOUR")
    assert _fake_hour() is None


def test_phase_for_hour_covers_morning_lunch_afternoon_evening_and_night():
    for h in range(6, 12):
        assert phase_for_hour(h) == "morning"
    for h in (12, 13):
        assert phase_for_hour(h) == "lunch"
    for h in (14, 15, 16):
        assert phase_for_hour(h) == "afternoon"
    for h in (17, 18, 19, 20):
        assert phase_for_hour(h) == "evening"
    for h in (21, 22):
        assert phase_for_hour(h) == "late_evening"
    for h in (23, 0, 1, 2, 3, 4, 5):
        assert phase_for_hour(h) == "night"


def test_routine_plans_exist_and_have_distinct_actions():
    assert set(ROUTINE_PHASES) == set(ROUTINE_PLANS)
    morning_actions = [s.action for s in routine_plan_for("morning").steps]
    lunch_actions = [s.action for s in routine_plan_for("lunch").steps]
    evening_actions = [s.action for s in routine_plan_for("evening").steps]
    night_plan = routine_plan_for("night")
    night_actions = [s.action for s in night_plan.steps]

    assert "stretch" in morning_actions and "wave" in morning_actions and "sim_jump" in morning_actions
    assert "sim_balance" in lunch_actions and "sit" in lunch_actions
    assert "sim_dance" in evening_actions and "ball" in evening_actions and "sim_land_soft" in evening_actions
    assert night_plan.sleep_mode is True
    assert night_actions[-1] == "sleep"
    assert normalize_phase("lunchtime") == "lunch"
    assert normalize_phase("bedtime") == "night"


def test_scheduler_check_phase_publishes_phase_crossings_without_altering_check():
    bus = _FakeBus()
    s = RoutineScheduler(bus=bus, now_fn=lambda: 10)
    assert s.check_phase() == "morning"
    assert bus.events == []
    for hour in (11, 12, 13, 14, 18, 21, 23, 2, 6):
        s._now_fn = lambda h=hour: h
        s.check_phase()
    phase_events = [e for e in bus.events if e[0] == "routine_phase_changed"]
    assert phase_events == [
        ("routine_phase_changed", {"from_phase": "morning", "to_phase": "lunch"}),
        ("routine_phase_changed", {"from_phase": "lunch", "to_phase": "afternoon"}),
        ("routine_phase_changed", {"from_phase": "afternoon", "to_phase": "evening"}),
        ("routine_phase_changed", {"from_phase": "evening", "to_phase": "late_evening"}),
        ("routine_phase_changed", {"from_phase": "late_evening", "to_phase": "night"}),
        ("routine_phase_changed", {"from_phase": "night", "to_phase": "morning"}),
    ]
    assert s.claim_phase_beat("lunch", "2026-12-02") is True
    assert s.claim_phase_beat("lunch", "2026-12-02") is False
    assert s.claim_phase_beat("lunch", "2026-12-03") is True


def test_care_prompt_and_day_simulation_helpers():
    lunch_msg = care_prompt_for("lunch", user_name="Durga", water_today=0)
    assert "Durga" in lunch_msg
    assert "water" in lunch_msg.lower()

    tour = day_tour_steps()
    assert tour and tour[-1].action == "sleep"
    assert any(s.action == "sim_balance" for s in tour)
    assert any(s.action == "sim_dance" for s in tour)

    timeline = simulate_day_schedule()
    phases = [entry["phase"] for entry in timeline]
    assert phases == ["morning", "lunch", "afternoon", "evening", "late_evening", "night"]
    assert timeline[-1]["sleep_mode"] is True
    assert ambient_step_for("evening").action in {s.action for s in ROUTINE_PLANS["evening"].micro_actions}


def test_evening_routine_plan_has_valid_suggestion_context():
    evening = routine_plan_for("evening")
    assert evening.helper_thread == "suggestion"
    assert evening.helper_thread_ctx.get("kind") == "reschedule_offer"
    assert evening.helper_thread_ctx.get("suggestion") == "routine_evening"
    assert evening.helper_thread_ctx.get("question")
