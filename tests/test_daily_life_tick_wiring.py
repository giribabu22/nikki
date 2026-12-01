"""Regression test: nikki/ui/ui_reactions.py's _on_daily_life_tick (Character
2.0 Phase 3) assembles GoalSignals from live Bubble/worker state, drives
NikkiState.daily_life.check(), and reacts to every goal with a concrete
consequence (GET_ATTENTION -> approach the cursor, DANCE -> the music
flourish, PEEK_AT_WINDOW -> an occasional curiosity line (Phase 9),
REST -> sit in place, NAP -> the sleepy pose, PLAY/STAY_NEAR_USER -> a
forced chase/follow cursor-relational session, EXPLORE/OBSERVE -> an
immediate, curiosity-biased wander) except WANDER, which stays
signal-only since it's the passive wander cycle's own default.

Same "construct via __new__, no real Qt widgets" approach as the other
ui_reactions.py regression tests."""
from types import SimpleNamespace

from nikki.ai import goals
from nikki.ui import bubble as ui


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
    b._sitting = False
    b._cursor_follow_enabled = True
    b._pending_goal_bias = None
    b._personality = SimpleNamespace(traits=lambda: {})
    follow_calls = []
    b._try_start_follow = lambda forced_mode=None: follow_calls.append(forced_mode)
    set_action_calls = []
    b._set_action = lambda name, clip, on_done=None: set_action_calls.append(name)
    spoken = []
    b._say_ambient = lambda text: spoken.append(text) or True
    wander_calls = []
    b._start_new_wander = lambda: wander_calls.append(True)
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
    b._wander_calls = wander_calls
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
    assert b._follow_calls == [None]
    assert b._set_action_calls == []


def test_daily_life_tick_dance_sets_dance_action():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.DANCE)
    b._on_daily_life_tick()
    assert b._set_action_calls == ["dance"]
    assert b._follow_calls == []


def test_daily_life_tick_rest_sits_in_place():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.REST)
    b._on_daily_life_tick()
    assert b._set_action_calls == ["sit_down"]


def test_daily_life_tick_rest_is_a_noop_if_already_sitting():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.REST)
    b._sitting = True
    b._on_daily_life_tick()
    assert b._set_action_calls == []


def test_daily_life_tick_nap_plays_sleepy_pose():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.NAP)
    b._on_daily_life_tick()
    assert b._set_action_calls == ["sleepy"]


def test_daily_life_tick_play_forces_a_chase():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.PLAY)
    b._on_daily_life_tick()
    assert b._follow_calls == ["chase"]


def test_daily_life_tick_stay_near_user_forces_a_follow():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.STAY_NEAR_USER)
    b._on_daily_life_tick()
    assert b._follow_calls == ["follow"]


def test_daily_life_tick_play_and_stay_near_user_respect_cursor_follow_toggle():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.PLAY)
    b._cursor_follow_enabled = False
    b._on_daily_life_tick()
    assert b._follow_calls == []


def test_daily_life_tick_explore_starts_an_immediate_wander_with_bias():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.EXPLORE)
    b._on_daily_life_tick()
    assert b._wander_calls == [True]
    assert b._pending_goal_bias == "explore"


def test_daily_life_tick_observe_starts_an_immediate_wander_with_bias():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.OBSERVE)
    b._on_daily_life_tick()
    assert b._wander_calls == [True]
    assert b._pending_goal_bias == "observe"


def test_daily_life_tick_wander_goal_has_no_visible_effect():
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.WANDER)
    b._on_daily_life_tick()
    assert b._follow_calls == []
    assert b._set_action_calls == []
    assert b._wander_calls == []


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


def test_peek_line_names_the_window_she_is_peeking_at(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_bubble(check=lambda signals, **_kwargs: goals.PEEK_AT_WINDOW)
    b.worker.context.current_app = "chrome"
    b._on_daily_life_tick()
    assert b._spoken and "Chrome" in b._spoken[0]


def test_curiosity_pool_has_no_reply_or_alarm_lines():
    # Live log: "Interesting. Tell me more." / "I'm picking up something
    # unusual." while nobody had said anything.
    from nikki.ai import character
    from nikki.avatar import reactions

    pool = character.NIKKI.signature_phrases["curiosity"]
    assert "Interesting. Tell me more." not in pool
    assert "I'm picking up something unusual." not in pool
    assert "Nope, not today!" not in reactions.RUN_AWAY_LINES
