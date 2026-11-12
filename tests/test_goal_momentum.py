"""Activities that carry on instead of changing on a timer, and stay out of
the way while you work. Live log: DANCE/WANDER/EXPLORE every 2-4 minutes,
always on the 60 s tick, while the user was coding with music on."""
import random

from nikki.ai import goals
from nikki.ai.daily_life import DailyLifeScheduler


def _signals(**overrides):
    base = dict(
        hour=11, mood="content", energy=55.0, sleepiness=50.0, curiosity=60.0, playfulness=65.0,
        focus_mode="normal", affection_level="friend", idle_ticks=0, status="idle", dragging=False,
    )
    base.update(overrides)
    return goals.GoalSignals(**base)


def test_running_goal_can_continue_despite_its_cooldown():
    # EXPLORE's cooldown (300 s) outlasts its duration, so before this it
    # could never be the pick when its time ran out.
    sig = _signals()
    last_fired = {"EXPLORE": 0.0}
    picks = {
        goals.pick_goal(sig, last_fired, now=200.0, rng=random.Random(i), incumbent="EXPLORE").name
        for i in range(40)
    }
    assert "EXPLORE" in picks


def test_moments_do_not_continue():
    sig = _signals(focus_mode="music")
    last_fired = {"DANCE": 0.0}
    picks = {
        goals.pick_goal(sig, last_fired, now=60.0, rng=random.Random(i), incumbent="DANCE").name
        for i in range(40)
    }
    assert "DANCE" not in picks


def test_no_dance_play_or_attention_seeking_while_you_work():
    sig = _signals(focus_mode="music", working=True, idle_ticks=30)
    names = {g.name for g in goals.eligible_goals(sig, {}, now=10_000.0)}
    assert not names & {"DANCE", "PLAY", "GET_ATTENTION"}
    assert "WANDER" in names


def test_carrying_on_publishes_no_change_and_starts_a_fresh_stretch():
    published = []
    sched = DailyLifeScheduler(rng=random.Random(0))
    sched.subscribe_to(type("Bus", (), {"publish": lambda self, *a, **k: published.append(a)})())
    sched._current_goal = "WANDER"
    sched._goal_started_at = 0.0
    sched._current_duration = 60.0
    sig = _signals(curiosity=10.0, playfulness=10.0)  # low curiosity and play: WANDER is the only option
    assert sched.check(sig, now=120.0) is None
    assert published == []
    assert sched._goal_started_at == 120.0


def test_fewer_activity_changes_over_two_hours():
    def changes(seed, **kw):
        sched = DailyLifeScheduler(rng=random.Random(seed))
        sig = _signals(**kw)
        return sum(1 for t in range(1, 121) if sched.check(sig, now=t * 60.0))

    normal = sum(changes(i) for i in range(20)) / 20
    working = sum(changes(i, hour=17, focus_mode="music", working=True) for i in range(20)) / 20
    assert normal < 35  # was ~48 per two hours
    assert working < 15  # was ~31
