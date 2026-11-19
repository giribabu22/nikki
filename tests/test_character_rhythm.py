"""Nikki behaves like a character rather than a dice roll: her day pulls her
toward different activities (goals.RHYTHM), an activity shapes what she
does for as long as it lasts (goals.STYLES, read by ui_wander.py), and her
mood holds instead of switching on a timer, never landing on grumpy/
nervous/... without a reason (mood_weighting.drift_mood)."""
import random
import tempfile
from pathlib import Path
from types import SimpleNamespace

from nikki.ai import goals, mood_weighting
from nikki.ai.needs import Needs
from nikki.ui import bubble as ui
from nikki.ui import ui_wander


def _needs():
    return Needs(path=Path(tempfile.mkdtemp()) / "needs.json")


# -- her day -----------------------------------------------------------------

def _signals(hour, **overrides):
    values = dict(
        hour=hour, mood="happy", energy=30.0, sleepiness=80.0, curiosity=70.0, playfulness=70.0,
        focus_mode="normal", affection_level="best friend", idle_ticks=0, status="idle", dragging=False,
    )
    values.update(overrides)
    return goals.GoalSignals(**values)


def _share(goal, hour, trials=3000):
    rng = random.Random(7)
    picks = [goals.pick_goal(_signals(hour), {}, 1e9, rng=rng).name for _ in range(trials)]
    return picks.count(goal) / trials


def test_nights_are_for_napping_and_mornings_for_exploring():
    assert _share(goals.NAP, hour=1) > 2 * _share(goals.NAP, hour=9)
    assert _share(goals.EXPLORE, hour=9) > 2 * _share(goals.EXPLORE, hour=1)


def test_evenings_pull_her_near_you():
    assert _share(goals.STAY_NEAR_USER, hour=19) > 1.5 * _share(goals.STAY_NEAR_USER, hour=9)


def test_the_post_lunch_lull():
    assert goals.rhythm_weight(goals.NAP, 14) > goals.rhythm_weight(goals.NAP, 12)


def test_every_goal_has_a_style():
    assert all(name in goals.STYLES for name in goals._BY_NAME)
    assert goals.style_for(None) == goals.style_for("SOMETHING_NEW") == goals.STYLES[goals.WANDER]


# -- moods with reasons --------------------------------------------------------

def test_drift_never_picks_a_caused_mood_without_a_cause():
    rng = random.Random(3)
    picks = {mood_weighting.drift_mood("happy", 12, _needs(), set(), rng=rng) for _ in range(500)}
    assert not picks & mood_weighting.CAUSED_MOODS


def test_a_cause_still_can():
    rng = random.Random(3)
    picks = [
        mood_weighting.drift_mood("happy", 12, _needs(), set(), rng=rng, extra_bias={"grumpy": 5.0})
        for _ in range(200)
    ]
    assert "grumpy" in picks


def test_ordinary_moods_tend_to_hold_and_caused_ones_resolve():
    rng = random.Random(5)
    held = sum(mood_weighting.drift_mood("curious", 12, _needs(), set(), rng=rng) == "curious" for _ in range(500))
    assert held > 250
    assert all(mood_weighting.drift_mood("grumpy", 12, _needs(), set(), rng=rng) != "grumpy" for _ in range(100))


# -- an activity shapes what she does ---------------------------------------

def _bubble(goal, mood="happy"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.mood = mood
    b.status = "idle"
    b._sitting = False
    b._falling = False
    b._forced_action = None
    b._os_idle_napping = False
    b._drag_offset = None
    b._playing_dead = lambda: False
    b._is_idle_tier = lambda: True
    b.isVisible = lambda: True
    b._actions, b._timer_ms, b._walks = [], [], []
    b._set_action = lambda name, clip, on_done=None: b._actions.append(name)
    b._wander_timer = SimpleNamespace(start=b._timer_ms.append)
    b._begin_walk_to_new_target = lambda: b._walks.append(True)
    b._maybe_fire_apology = lambda *_a: None
    b._mood_timer = SimpleNamespace(start=lambda _ms: None)
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode="normal"),
        state=SimpleNamespace(
            mood=mood,
            daily_life=SimpleNamespace(current_goal=goal),
            needs=_needs(),
            recent_events=SimpleNamespace(active=lambda: set()),
            emotional_events=SimpleNamespace(bias_weights=lambda: {}),
        ),
    )
    return b


def test_resting_means_staying_put(monkeypatch):
    monkeypatch.setattr(ui.sprites, "SIT", ["s0", "s1"])
    b = _bubble(goals.REST)
    b._start_new_wander()
    assert b._walks == []
    assert b._actions == ["sit_down"]
    assert b._timer_ms == [ui_wander._ACTIVITY_RECHECK_MS]


def test_wandering_still_walks():
    b = _bubble(goals.WANDER)
    b._start_new_wander()
    assert b._walks == [True]


def test_an_activity_brings_its_mood_and_keeps_it():
    b = _bubble(goals.NAP)
    b._adopt_activity_mood(goals.NAP)
    assert b.mood == b.worker.state.mood == "sleepy"
    b._change_mood()
    assert b.mood == "sleepy"


def test_a_caused_mood_isnt_overridden_by_an_activity():
    b = _bubble(goals.PLAY, mood="grumpy")
    b._adopt_activity_mood(goals.PLAY)
    assert b.mood == "grumpy"
