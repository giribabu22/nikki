"""Tests for nikki/avatar/director.py -- the Behavior Director: one mode
for what Nikki is doing, one memory of her beats, and the gate every
flourish asks."""
import random

import pytest

from nikki.ai import goals
from nikki.avatar import director as d
from nikki.avatar.director import BehaviorDirector, DirectorSignals, mode_for


def _director(seed=0):
    return BehaviorDirector(rng=random.Random(seed))


def _settle(director, signals=DirectorSignals(), now=100.0):
    """Into `signals`' mode, long enough ago that nothing is settling."""
    director.observe(signals, now)
    return now + d.SETTLE_S + d.BEAT_GAP_S + 1


# -- modes ---------------------------------------------------------------------


@pytest.mark.parametrize("signals,mode", [
    (DirectorSignals(), d.PRESENT),
    (DirectorSignals(status="listening"), d.CONVERSING),
    (DirectorSignals(voice_live=True), d.CONVERSING),
    (DirectorSignals(dragging=True), d.HANDLED),
    (DirectorSignals(status="reacting"), d.PERFORMING),
    (DirectorSignals(performing=True), d.PERFORMING),
    (DirectorSignals(napping=True), d.ASLEEP),
    (DirectorSignals(goal=goals.NAP), d.ASLEEP),
    (DirectorSignals(focus_mode="music"), d.FOCUS),
    (DirectorSignals(cursor_play=True), d.PLAYING),
    (DirectorSignals(goal=goals.PLAY), d.PLAYING),
    (DirectorSignals(wandering=True), d.EXPLORING),
    (DirectorSignals(sitting=True), d.RESTING),
    (DirectorSignals(goal=goals.REST), d.RESTING),
])
def test_mode_for(signals, mode):
    assert mode_for(signals) == mode


def test_talking_outranks_everything_else():
    assert mode_for(DirectorSignals(status="speaking", dragging=True, napping=True, wandering=True)) == d.CONVERSING


def test_coding_is_not_a_quiet_focus():
    assert mode_for(DirectorSignals(focus_mode="coding")) == d.PRESENT


def test_every_mode_has_a_profile_and_a_place_in_the_order():
    assert set(d.MODE_ORDER) == set(d.PROFILES)


def test_observe_reports_changes_only():
    director = _director()
    assert director.observe(DirectorSignals(wandering=True), 1.0) is True
    assert director.observe(DirectorSignals(wandering=True), 2.0) is False
    assert director.mode == d.EXPLORING and director.mode_since == 1.0


# -- staying with you after a chat ---------------------------------------------


def test_after_talking_she_stays_attentive_then_goes_back_to_her_day():
    director = _director()
    director.observe(DirectorSignals(status="speaking"), 10.0)
    director.observe(DirectorSignals(), 12.0)
    assert director.mode == d.ATTENTIVE
    assert director.faces_user() and not director.may_wander() and not director.may_quip()
    director.observe(DirectorSignals(), 12.0 + d.ATTENTIVE_S + 0.1)
    assert director.mode == d.PRESENT and director.may_wander()


def test_being_put_down_is_attentive_too():
    director = _director()
    director.observe(DirectorSignals(dragging=True), 1.0)
    director.observe(DirectorSignals(), 2.0)
    assert director.mode == d.ATTENTIVE


def test_something_more_urgent_still_outranks_attentive():
    director = _director()
    director.observe(DirectorSignals(status="speaking"), 1.0)
    director.observe(DirectorSignals(status="reacting"), 2.0)
    assert director.mode == d.PERFORMING


# -- beats -----------------------------------------------------------------------


def test_reactive_beats_always_play():
    director = _director()
    director.observe(DirectorSignals(napping=True), 0.0)
    assert director.admit("celebrate", 0.1, reactive=True)
    assert director.admit("celebrate", 0.2, reactive=True)


def test_ambient_beats_must_fit_the_mode():
    director = _director()
    now = _settle(director, DirectorSignals(sitting=True))
    assert director.reason_to_skip("tease", now) == "tease doesn't fit resting"
    assert director.admit(d.STRETCH, now)


def test_a_new_mode_settles_before_ambient_flourishes():
    director = _director()
    director.observe(DirectorSignals(), 50.0)
    director.observe(DirectorSignals(sitting=True), 60.0)
    assert "settling" in director.reason_to_skip(d.GLANCE, 61.0)
    assert director.reason_to_skip(d.GLANCE, 60.0 + d.SETTLE_S) is None


def test_beats_from_different_systems_are_spaced():
    director = _director()
    now = _settle(director)
    director.admit("thank_you", now, reactive=True)  # e.g. praise
    assert director.reason_to_skip(d.GLANCE, now + 1) == "too soon after the last beat"  # e.g. a fidget
    assert director.reason_to_skip(d.GLANCE, now + d.BEAT_GAP_S) is None


def test_the_same_flourish_does_not_repeat_soon():
    director = _director()
    now = _settle(director)
    assert director.admit("bow", now)
    later = now + d.BEAT_GAP_S + 1
    assert director.reason_to_skip("bow", later) == "bow just happened"
    assert director.reason_to_skip("bow", now + d.REPEAT_S) is None


def test_a_trick_is_the_least_recent_one():
    director = _director()
    director.admit("spin", 1.0, reactive=True)
    director.admit("wave", 2.0, reactive=True)
    assert director.least_recent(["spin", "wave", "dance"]) == "dance"
    director.admit("dance", 3.0, reactive=True)
    assert director.least_recent(["spin", "wave", "dance"]) == "spin"


# -- fidgets ---------------------------------------------------------------------


def _due(director, now, mood="content", traits=None):
    """The first fidget at or after `now` (stepping a second at a time)."""
    for t in range(int(now), int(now) + 400):
        fidget = director.fidget_due(mood, float(t), traits)
        if fidget is not None:
            return fidget, float(t)
    return None, None


def test_still_modes_never_fidget():
    for signals in (DirectorSignals(status="speaking"), DirectorSignals(napping=True), DirectorSignals(wandering=True)):
        director = _director()
        director.observe(signals, 0.0)
        assert _due(director, 1.0) == (None, None)


def test_fidgets_come_at_the_modes_pace_and_fit_it():
    director = _director()
    director.observe(DirectorSignals(sitting=True), 0.0)
    fidget, at = _due(director, 0.0)
    low, high = d.PROFILES[d.RESTING].fidget_s
    assert low <= at <= high + 1
    assert fidget in d.PROFILES[d.RESTING].fidgets


def test_the_same_fidget_does_not_come_twice_running():
    director = _director(seed=3)
    director.observe(DirectorSignals(cursor_play=True), 0.0)
    picks, now = [], 0.0
    while len(picks) < 6:
        fidget, now = _due(director, now + 1)
        picks.append(fidget)
    assert all(a != b for a, b in zip(picks, picks[1:]))


def test_mood_and_personality_lean_the_choice():
    def tally(mood, traits):
        counts = {}
        for seed in range(150):
            director = _director(seed)
            director.observe(DirectorSignals(), 0.0)
            fidget, _ = _due(director, 0.0, mood, traits)
            counts[fidget] = counts.get(fidget, 0) + 1
        return counts

    assert tally("playful", {"mischievous": 1.0}).get(d.HOP, 0) > tally("sleepy", {"lazy": 1.0}).get(d.HOP, 0)
    assert tally("sleepy", {"lazy": 1.0}).get(d.STRETCH, 0) > tally("playful", {}).get(d.STRETCH, 0)


def test_fidget_scale_quickens_the_rhythm():
    slow, fast = _director(1), _director(1)
    fast.fidget_scale = 4.0
    slow.observe(DirectorSignals(), 0.0)
    fast.observe(DirectorSignals(), 0.0)
    assert _due(fast, 0.0)[1] < _due(slow, 0.0)[1]


def test_arriving_somewhere_she_looks_over_at_you_first():
    director = _director()
    director.observe(DirectorSignals(wandering=True), 0.0)
    director.arrived(10.0)
    director.observe(DirectorSignals(), 10.0)  # the walk ended: a new mode, still settling
    fidget, at = _due(director, 10.0)
    assert fidget == d.LOOK_AT_USER
    assert 10.0 + d.ARRIVE_LOOK_S[0] - 1 <= at <= 10.0 + d.ARRIVE_LOOK_S[1] + 1


def test_recent_beats_are_kept_short():
    director = _director()
    for i in range(30):
        director.admit("hop", float(i), reactive=True)
    assert len(director.recent) == 12 and director.recent[-1] == (29.0, "hop", True)


def test_wave_fidget_is_mood_and_trait_weighted():
    def wave_count(mood, traits):
        count = 0
        for seed in range(150):
            director = _director(seed)
            director.observe(DirectorSignals(), 0.0)
            fidget, _ = _due(director, 0.0, mood, traits)
            if fidget == d.WAVE:
                count += 1
        return count

    assert wave_count("happy", {"talkative": 1.0}) > wave_count("grumpy", {"shy": 1.0})
    for mode in (d.ATTENTIVE, d.PLAYING, d.PRESENT):
        assert d.WAVE in d.PROFILES[mode].fidgets
        assert d.WAVE in d.PROFILES[mode].flourishes
