"""Integration tests for time-of-day routines, simulation actions, and night sleep."""
from __future__ import annotations

import queue
import random
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from nikki.ai import goals, llm, moods, routine, semantic_memory, threads
from nikki.avatar import appearance, avatar_3d, director, sprites
from nikki.companion import daily
from nikki.core import config
from nikki.core.bus import EventBus
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.ui import bubble as ui


def _qt_app():
    return QApplication.instance() or QApplication([])


def _headless_bubble(monkeypatch, tmp_path):
    _qt_app()
    bus = EventBus()
    state = NikkiState()
    state.bus = bus
    state.personality = SimpleNamespace(
        traits=lambda: {},
        follow_frequency_factor=lambda: 1.0,
        fidget_chance_factor=lambda: 1.0,
    )

    worker = ui.BrowserWorker.__new__(ui.BrowserWorker)
    worker.bus = bus
    worker.state = state
    worker._jobs = queue.Queue()
    worker._last_exchange_at = time.monotonic()
    worker.context = SimpleNamespace(
        current_app=None,
        focus_mode="normal",
        music_playing=False,
        poll_battery=lambda: None,
    )
    worker.level_meter = SimpleNamespace(level=0.0, start=lambda: None, stop=lambda: None)

    b = ui.Bubble.__new__(ui.Bubble)
    for name, value in dict(
        status="idle",
        mood="happy",
        _drag_offset=None,
        _is_wandering=False,
        _wander_target=None,
        _patrol_facing=None,
        _turning=False,
        _walk_origin=None,
        _reversed=False,
        _reverse_roll=None,
        _following=False,
        _follow_until=0.0,
        _cursor_mode=None,
        _peeking_icons=False,
        _pending_window_sit=False,
        _pending_window_peek=False,
        _sitting_on_window=False,
        _pending_quiet_sit=False,
        _sitting_quiet=False,
        _quiet_sit_reason=None,
        _focus_mode="normal",
        _focus_mode_since=time.monotonic(),
        _falling=False,
        _sitting=False,
        _forced_action=None,
        _forced_clip=None,
        _forced_until=0.0,
        _muted_by_pose=False,
        _dying_until=0.0,
        _dancing_until=0.0,
        _celebrating_until=0.0,
        _bounce_start=None,
        _bounce_intensity=1.0,
        _facing=1,
        _action="idle",
        _action_frames=list(sprites.IDLE),
        _frame_index=0,
        _frame_elapsed_ms=0.0,
        _on_action_done=None,
        _os_idle_napping=False,
        _night_sleeping=False,
        _sim_action=None,
        _sim_until=0.0,
        _sim_seq_token=0,
        _sim_sequence_name=None,
        _sim_step_caption=None,
        _last_gesture_at={},
        _idle_since=0.0,
        _last_check_at=0.0,
        _unanswered_checks=0,
        _last_reaction={},
        _last_ambient_speech_at=0.0,
        _last_teased_at=0.0,
        _cursor_follow_enabled=True,
        _personality=state.personality,
        worker=worker,
        _voice_live=False,
        _mouth_open=False,
        _avatar_3d=None,
        _avatar_driver=None,
        _wander_timer=SimpleNamespace(start=lambda *_: None, stop=lambda: None),
        _cursor_play=ui.CursorPlayDetector(),
    ).items():
        setattr(b, name, value)

    b.update = lambda: None
    b.isVisible = lambda: True
    b.x = lambda: 200
    b.y = lambda: 200
    b.width = lambda: 180
    b.height = lambda: 240
    b.mapToGlobal = lambda pt: pt
    b._face_cursor = lambda: None
    b._try_start_follow = lambda forced_mode=None: False
    b._say_ambient = lambda line, mood=None: None
    b._cancel_hop = lambda: None
    b._set_follow_rate = lambda fast=False: None
    b._perch_token = 0
    b._perch_hwnd = None
    b._director = director.BehaviorDirector()

    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    return state, worker, b


def test_sync_action_holds_simulation_clip_without_immediate_cancellation(monkeypatch, tmp_path):
    _, _, b = _headless_bubble(monkeypatch, tmp_path)
    sent_props = []
    b._avatar_3d = SimpleNamespace(
        playing_action=lambda: "sim_dance",
        apply=lambda props: sent_props.append(dict(props)) or True,
    )
    b._avatar_driver = avatar_3d.AvatarDriver("michelle")
    b._trigger_sim_action("sim_dance")
    assert b._action == "sim_dance"
    assert b._sim_action == "sim_dance"
    assert any(p.get("action") == "sim_dance" for p in sent_props)

    # Simulate multiple 33ms _sync_action ticks; clip must hold instead of reverting to idle.
    for _ in range(5):
        b._sync_action()
        assert b._action == "sim_dance"

    # Once the simulation window expires, _sync_action cleanly returns to normal idle clip.
    b._sim_until = time.monotonic() - 1.0
    b._sync_action()
    assert b._sim_action is None
    assert b._action != "sim_dance"


def test_night_sleep_goal_director_and_avatar_pose():
    day_sig = goals.GoalSignals(
        hour=12, mood="content", energy=60.0, sleepiness=30.0, curiosity=50.0,
        playfulness=50.0, focus_mode="normal", affection_level="friend",
        idle_ticks=0, status="idle", dragging=False,
    )
    night_sig = goals.GoalSignals(
        hour=23, mood="content", energy=60.0, sleepiness=45.0, curiosity=50.0,
        playfulness=50.0, focus_mode="normal", affection_level="friend",
        idle_ticks=4, status="idle", dragging=False,
    )
    assert not goals.goal_for(goals.SLEEP).eligible(day_sig)
    assert goals.goal_for(goals.SLEEP).eligible(night_sig)
    assert goals.rhythm_weight(goals.SLEEP, 23) > goals.rhythm_weight(goals.PLAY, 23)
    assert moods.weights_for_hour(23)["sleepy"] > 0.4

    assert director.mode_for(director.DirectorSignals(goal=goals.SLEEP)) == director.ASLEEP

    d = avatar_3d.AvatarDriver("michelle")
    frame = d.frame(action="sleepy", status="idle", facing=1, tilt=0.0, hop=0.0, voice_live=False, mouth_open=False, playing="idle")
    assert frame["action"] == "sit_sleep"
    assert frame["hasChair"] is True


@pytest.mark.parametrize("model", appearance.AVATAR_3D_MODELS)
def test_all_routine_steps_map_valid_3d_actions_for_every_model(model):
    driver = avatar_3d.AvatarDriver(model)
    steps = list(routine.day_tour_steps())
    for plan in routine.ROUTINE_PLANS.values():
        steps.extend(plan.steps)
    for step in steps:
        assert step.action in avatar_3d._ACTIONS[model]
        mapped = driver.action_for(step.action)
        assert isinstance(mapped, str) and mapped


def test_routine_phase_changed_proposes_helpful_checkin_and_night_sleep(monkeypatch, tmp_path):
    state, _, b = _headless_bubble(monkeypatch, tmp_path)
    state.semantic_memory = semantic_memory.SemanticMemoryStore(tmp_path / "sem.json")
    state.semantic_memory.remember("name", "Durga")

    b._on_routine_phase_changed(from_phase="morning", to_phase="lunch")
    items = state.agenda.pending()
    assert len(items) == 1
    assert items[0].source == "routine"
    assert "lunch" in items[0].text.lower()
    assert items[0].thread is not None and items[0].thread[0] == threads.BREAK_OFFER

    # Transitioning into night enters calm sleep state & cancels active sim when woken
    b._run_routine_simulation("night", announce=False)
    b._play_sim_sequence("night", [], sleep_after=True)
    assert b._night_sleeping is True
    assert b._action == "sleepy"
    b._sync_action()
    assert b._action == "sleepy"

    b._wake_up()
    assert b._night_sleeping is False


def test_phase_checkin_message_uses_real_state_and_llm_context(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    state = NikkiState()
    state.semantic_memory = semantic_memory.SemanticMemoryStore(tmp_path / "sem.json")
    state.semantic_memory.remember("name", "Durga")
    msg = daily.phase_checkin_message(state, "lunch", now=datetime(2026, 12, 2, 12, 30))
    assert "Durga" in msg
    assert "lunch" in msg.lower()
    assert "water" in msg.lower()

    class _LunchClock:
        @classmethod
        def now(cls):
            return datetime(2026, 12, 2, 12, 30)

    monkeypatch.setattr(llm, "datetime", _LunchClock)
    ctx = llm.build_context(state)
    assert ctx["routine_phase"] == "lunch"
    assert any("lunchtime" in s for s in ctx["caring_signals"])


def test_command_intents_trigger_routine_simulations_and_night_sleep(monkeypatch):
    from nikki.automation import commands
    from nikki.core.intents import REGISTRY

    spoken = []
    events = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: spoken.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: spoken.append(text))

    state = NikkiState()
    state.bus = EventBus()
    state.bus.subscribe("companion_request", lambda **kw: events.append(kw))

    for phrase, expected_mode in (
        ("morning routine", "routine_morning"),
        ("lunch routine", "routine_lunch"),
        ("evening routine", "routine_evening"),
        ("night routine", "routine_night"),
        ("simulate daily routine", "routine_day_tour"),
    ):
        res = REGISTRY.dispatch(state, phrase)
        assert res is not None and res.is_action is True
        events.clear()
        commands.handle(phrase, None, state)
        assert any(e.get("mode") == expected_mode for e in events)

    events.clear()
    commands.handle("go to sleep", None, state)
    assert state.muted is True
    assert any(e.get("mode") == "sleep" for e in events)
    events.clear()
    commands.handle("wake up nikki", None, state)
    assert state.muted is False
    assert any(e.get("mode") == "wake_up" for e in events)
    assert len(spoken) >= 5


def test_preview_3d_routine_simulation_controls():
    pytest.importorskip("PySide6.QtQuick3D")
    from scripts import preview_3d

    _qt_app()
    win = preview_3d.PreviewWindow()
    try:
        win._start_routine_simulation("lunch")
        assert "Lunch Break" in win.lbl_status.text()
        win._stop_routine_simulation()
        assert win.lbl_status.text() == "Action: Idle (Looping)"
    finally:
        win.close()
