"""Regression test: nikki/ui_reactions.py's _on_daily_life_tick (Character
2.0 Phase 3) assembles GoalSignals from live Bubble/worker state, drives
NikkiState.daily_life.check(), and reacts to three goals with a concrete
consequence (GET_ATTENTION -> approach the cursor, DANCE -> the music
flourish, PEEK_AT_WINDOW -> an occasional curiosity line, Phase 9) without
touching sprites/animation directly for anything else.

Same "construct via __new__, no real Qt widgets" approach as the other
ui_reactions.py regression tests."""
from types import SimpleNamespace

from nikki import goals, ui


def _bare_bubble(**daily_life_overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._falling = False
    b._dancing_until = 0.0
    b._action = "idle"
    b._facing = 1
    b._personality = SimpleNamespace(traits=lambda: {})
    follow_calls = []
    b._try_start_follow = lambda: follow_calls.append(True)
    set_action_calls = []
    b._set_action = lambda name, clip, on_done=None: set_action_calls.append(name)
    spoken = []
    b._say_ambient = lambda text: spoken.append(text) or True
    daily_life = SimpleNamespace(current_goal=None, **daily_life_overrides)
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode="normal"),
        state=SimpleNamespace(
            needs=SimpleNamespace(
                snapshot=lambda: {"energy": 55.0, "sleepiness": 50.0, "curiosity": 10.0, "playfulness": 10.0},
                idle_ticks=0,
            ),
            affection=SimpleNamespace(level="friend"),
            daily_life=daily_life,
            user_controls=SimpleNamespace(autonomous_duration_factor=lambda: 1.0),
        ),
    )
    b._follow_calls = follow_calls
    b._set_action_calls = set_action_calls
    b._spoken = spoken
    return b


def test_daily_life_tick_calls_check_with_assembled_signals():
    seen = {}
    b = _bare_bubble(check=lambda signals, **_kwargs: seen.setdefault("signals", signals) or None)
    b._on_daily_life_tick()
    assert seen["signals"].status == "idle"
    assert seen["signals"].focus_mode == "normal"
    assert seen["signals"].curiosity == 10.0


def test_daily_life_tick_get_attention_starts_follow():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.GET_ATTENTION)
    b._on_daily_life_tick()
    assert b._follow_calls == [True]
    assert b._set_action_calls == []


def test_daily_life_tick_dance_sets_dance_action():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.DANCE)
    b._on_daily_life_tick()
    assert b._set_action_calls == ["dance"]
    assert b._follow_calls == []


def test_daily_life_tick_other_goal_has_no_visible_effect():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.EXPLORE)
    b._on_daily_life_tick()
    assert b._follow_calls == []
    assert b._set_action_calls == []


def test_daily_life_tick_no_goal_change_is_a_noop():
    b = _bare_bubble(check=lambda signals, **_kwargs: None)
    b._on_daily_life_tick()
    assert b._follow_calls == []
    assert b._set_action_calls == []


def test_daily_life_tick_skips_visible_consequence_while_wandering():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.GET_ATTENTION)
    b._is_wandering = True
    b._on_daily_life_tick()
    assert b._follow_calls == []


def test_daily_life_tick_peek_at_window_may_speak_a_curiosity_line(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)  # always clears the signature-line chance roll
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.PEEK_AT_WINDOW)
    b._on_daily_life_tick()
    assert b._spoken
    assert b._set_action_calls == []
    assert b._follow_calls == []


def test_daily_life_tick_peek_at_window_silent_above_chance_roll(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.999)  # always fails the signature-line chance roll
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.PEEK_AT_WINDOW)
    b._on_daily_life_tick()
    assert b._spoken == []


def test_daily_life_tick_peek_at_window_silent_while_coding(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.PEEK_AT_WINDOW)
    b.worker.context.focus_mode = "coding"
    b._on_daily_life_tick()
    assert b._spoken == []
