"""Tests for nikki/ai/needs.py -- the Phase 1 needs vector."""
import json

import pytest

from nikki.ai.needs import NEED_NAMES, Needs, _DRIFT_PER_TICK, _EVENT_DELTAS, _IDLE_GRACE_TICKS, _RESTING, _SLEEPY_MAX, describe_needs


@pytest.fixture
def needs(tmp_path):
    return Needs(path=tmp_path / "needs.json")


def test_all_needs_present(needs):
    assert set(needs.snapshot()) == set(NEED_NAMES)
    assert len(NEED_NAMES) == 7


def test_defaults_are_resting_levels(needs):
    assert needs.snapshot() == _RESTING


def test_tick_moves_high_value_down(needs):
    needs._values["energy"] = 90.0
    needs.tick()
    assert needs.get("energy") == pytest.approx(90.0 - _DRIFT_PER_TICK)


def test_tick_moves_low_value_up(needs):
    needs._values["sleepiness"] = 40.0
    needs.tick()
    assert needs.get("sleepiness") == pytest.approx(40.0 + _DRIFT_PER_TICK)


def test_tick_converges_to_baseline_over_ticks(needs):
    needs._values["stress"] = 0.0
    for _ in range(100):
        needs.tick()
    assert needs.get("stress") == pytest.approx(_RESTING["stress"])


def test_tick_does_not_overshoot_baseline(needs):
    needs._values["energy"] = _RESTING["energy"] + 0.5  # less than one full step
    needs.tick()
    assert needs.get("energy") == pytest.approx(_RESTING["energy"])


def test_clamps_upper_bound(needs):
    needs._values["excitement"] = 99.0
    needs.apply_event("tap")  # +10 -> 109, clamped to 100
    assert needs.get("excitement") == 100.0


def test_clamps_lower_bound(needs):
    needs._values["stress"] = 2.0
    needs.apply_event("tap")  # -5 -> -3, clamped to 0
    assert needs.get("stress") == 0.0


def test_event_delta_mappings(needs):
    # tap -> +Excitement / -Stress
    needs.apply_event("tap")
    assert needs.get("excitement") == pytest.approx(_RESTING["excitement"] + _EVENT_DELTAS["tap"]["excitement"])
    assert needs.get("stress") == pytest.approx(_RESTING["stress"] + _EVENT_DELTAS["tap"]["stress"])

    # ignored-timeout -> +Stress
    needs.apply_event("ignored")
    assert needs.get("stress") == pytest.approx(
        _RESTING["stress"] + _EVENT_DELTAS["tap"]["stress"] + _EVENT_DELTAS["ignored"]["stress"]
    )

    # drag / teased -> +Stress
    needs.apply_event("drag")
    needs.apply_event("teased")
    assert needs.get("stress") == pytest.approx(
        _RESTING["stress"]
        + _EVENT_DELTAS["tap"]["stress"]
        + _EVENT_DELTAS["ignored"]["stress"]
        + _EVENT_DELTAS["drag"]["stress"]
        + _EVENT_DELTAS["teased"]["stress"]
    )

    # game_win -> +Confidence
    needs.apply_event("game_win")
    assert needs.get("confidence") == pytest.approx(_RESTING["confidence"] + _EVENT_DELTAS["game_win"]["confidence"])


def test_sleepiness_creeps_up_while_idle(needs):
    """Left alone past the grace period, sleepiness climbs above its resting
    level -- the sleepy flavor (describe_needs, mood bias) needs a real signal
    to react to, and plain drift toward rest would keep it pinned at 70."""
    for _ in range(_IDLE_GRACE_TICKS + 15):
        needs.tick()
    assert needs.get("sleepiness") > _RESTING["sleepiness"]


def test_sleepiness_idle_climb_is_bounded(needs):
    for _ in range(200):
        needs.tick()
    assert needs.get("sleepiness") == pytest.approx(_SLEEPY_MAX)


def test_interaction_wakes_pet_up(needs):
    for _ in range(20):
        needs.tick()  # left alone -> sleepy
    sleepy = needs.get("sleepiness")
    assert sleepy > _RESTING["sleepiness"]
    needs.apply_event("tap")  # any interaction resets the idle clock
    for _ in range(15):
        needs.tick()  # drifts back down toward its resting level
    assert needs.get("sleepiness") < sleepy


def test_unknown_event_is_noop(needs):
    before = needs.snapshot()
    needs.apply_event("does_not_exist")
    assert needs.snapshot() == before


def test_persistence_round_trip(tmp_path):
    path = tmp_path / "needs.json"
    a = Needs(path=path)
    a.apply_event("tap")
    a.apply_event("game_win")
    b = Needs(path=path)
    assert b.snapshot() == a.snapshot()


def test_corrupt_file_falls_back_to_defaults(tmp_path):
    path = tmp_path / "needs.json"
    path.write_text("{not json", encoding="utf-8")
    n = Needs(path=path)
    assert n.snapshot() == _RESTING


def test_json_has_expected_shape(tmp_path):
    path = tmp_path / "needs.json"
    Needs(path=path).apply_event("tap")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == set(NEED_NAMES)


def test_describe_needs_calm_at_rest(needs):
    assert "balanced" in describe_needs(needs)


def test_describe_needs_resting_energy_is_not_low(needs):
    # Regression: a rested pet (energy 55) must NOT report "low on energy".
    assert "low on energy" not in describe_needs(needs)


def test_describe_needs_mentions_sleepiness(needs):
    needs._values["sleepiness"] = 85.0
    text = describe_needs(needs)
    assert "sleepy" in text
    assert text.count("sleepy") == 1  # one phrase per need, not two


def test_describe_needs_reachable_via_idle(needs):
    # Regression for the reviewer's dead-flavor note: after enough idle ticks
    # the pet really is sleepy enough that describe_needs says so -- no need
    # to poke _values directly in production.
    for _ in range(_IDLE_GRACE_TICKS + 6):  # 70 + 6 climb -> 76 >= 74
        needs.tick()
    assert "sleepy" in describe_needs(needs)


def test_describe_needs_mentions_stress(needs):
    needs._values["stress"] = 70.0
    assert "stressed" in describe_needs(needs)


def test_describe_needs_low_energy_only_when_low(needs):
    needs._values["energy"] = 20.0
    assert "low on energy" in describe_needs(needs)
    needs._values["energy"] = 80.0
    assert "low on energy" not in describe_needs(needs)


def test_describe_needs_mentions_multiple(needs):
    needs._values["sleepiness"] = 85.0
    needs._values["stress"] = 70.0
    needs._values["excitement"] = 80.0
    text = describe_needs(needs)
    assert "sleepy" in text
    assert "stressed" in text
    assert "excited" in text


def test_bus_subscription_drives_needs(tmp_path):
    """End-to-end: publishing Phase 0 events through the real EventBus must
    move the Needs vector the way the roadmap's event->delta table says."""
    from PySide6.QtCore import QCoreApplication

    from nikki.core.bus import EventBus

    QCoreApplication.instance() or QCoreApplication([])
    bus = EventBus()
    needs = Needs(path=tmp_path / "needs.json")
    needs.subscribe_to(bus)

    bus.publish("tap")
    assert needs.get("excitement") > _RESTING["excitement"]
    assert needs.get("stress") < _RESTING["stress"]

    bus.publish("drag")
    bus.publish("teased")
    assert needs.get("stress") > _RESTING["stress"]

    bus.publish("game_win")
    assert needs.get("confidence") > _RESTING["confidence"]

    # The 60s background tick drives drift: raise energy above resting, tick,
    # and it should come back down toward baseline.
    bus.publish("background_tick")  # no-op-ish first tick from resting levels
    needs._values["energy"] = 90.0
    bus.publish("background_tick")
    assert needs.get("energy") < 90.0
