"""Tests for nikki/ui/ui_drag.py's testable pieces: _react_to_pickup
(drag/teased event debounce), _on_pet_hold, _on_tapped (click/double-click/
speech-interrupt), and the fall physics (_start_fall/_step_fall). The real
Qt event handlers (mousePressEvent etc.) take a QMouseEvent and aren't
driven directly here -- same "construct via __new__, no real Qt widgets"
approach as the other ui_*.py wiring tests, with real QWidget methods
(x/y/move) stubbed out as plain instance attributes."""
from types import SimpleNamespace

from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble(**overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "happy"
    b._drag_offset = None
    b._drag_times = []
    b._annoyed_shown = False
    b._petted_this_press = False
    b._last_tap_time = 0.0
    b._personality = SimpleNamespace(drag_annoy_factor=lambda: 1.0)
    b._wander_timer = SimpleNamespace(start=lambda *_a: None)
    published = []
    recorded = []
    submitted_taps = []
    b.worker = SimpleNamespace(
        bus=SimpleNamespace(publish=lambda name, **payload: published.append((name, payload))),
        state=SimpleNamespace(affection=SimpleNamespace(record=lambda what: recorded.append(what))),
        submit_tap=lambda: submitted_taps.append(True),
    )
    b._published = published
    b._recorded = recorded
    b._submitted_taps = submitted_taps
    # Real QWidget methods -- stubbed since this instance never ran
    # QWidget.__init__, same pattern test_ui_state_priority.py uses for
    # update().
    pos = {"x": 100, "y": 100}
    b.x = lambda: pos["x"]
    b.y = lambda: pos["y"]
    b.move = lambda x, y: pos.update(x=x, y=y)
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


# -- _react_to_pickup --------------------------------------------------------


def test_first_pickup_publishes_drag():
    b = _bare_bubble()
    b._react_to_pickup()
    assert ("drag", {}) in b._published


def test_repeated_pickups_within_the_window_publish_teased_once():
    b = _bare_bubble()
    for _ in range(4):  # _DRAG_ANNOY_THRESHOLD
        b._react_to_pickup()
    assert b._published.count(("drag", {})) == 1
    teased = [p for p in b._published if p[0] == "teased"]
    assert len(teased) == 1
    assert "teased" in b._recorded


def test_teased_does_not_refire_on_further_pickups_in_the_same_burst():
    b = _bare_bubble()
    for _ in range(8):
        b._react_to_pickup()
    teased = [p for p in b._published if p[0] == "teased"]
    assert len(teased) == 1


def test_pickups_outside_the_window_reset_the_drag_burst(monkeypatch):
    b = _bare_bubble()
    clock = [1000.0]
    monkeypatch.setattr(ui.time, "monotonic", lambda: clock[0])
    b._react_to_pickup()  # first pickup -- publishes "drag"
    clock[0] += 1000.0  # far outside _DRAG_WINDOW_S
    b._published.clear()
    b._react_to_pickup()
    assert ("drag", {}) in b._published  # reads as a fresh first pickup again


def test_mischievous_personality_tolerates_more_drags_before_annoyed():
    b = _bare_bubble()
    b._personality = SimpleNamespace(drag_annoy_factor=lambda: 2.0)  # doubles the threshold
    for _ in range(4):
        b._react_to_pickup()
    assert not any(name == "teased" for name, _ in b._published)  # not yet, threshold is now higher


# -- _on_pet_hold -------------------------------------------------------------


def test_on_pet_hold_publishes_petted_while_still_held():
    b = _bare_bubble(_drag_offset=(0, 0))
    b._on_pet_hold()
    assert b._petted_this_press is True
    assert ("petted", {}) in b._published


def test_on_pet_hold_is_a_noop_if_already_released():
    b = _bare_bubble(_drag_offset=None)  # release already cleared this
    b._on_pet_hold()
    assert b._petted_this_press is False
    assert b._published == []


# -- _on_tapped ---------------------------------------------------------------


def test_on_tapped_while_speaking_interrupts_instead_of_tapping(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: True)
    stopped = []
    monkeypatch.setattr(tts, "stop_speaking", lambda: stopped.append(True))
    b = _bare_bubble(status="idle")
    b._on_tapped()
    assert stopped == [True]
    # A tap-to-interrupt still counts as a click/tap for the reaction dispatcher.
    assert any(name == "click" for name, _ in b._published)
    assert any(name == "tap" for name, _ in b._published)
    assert b._submitted_taps == [True]


def test_on_tapped_ignored_when_not_idle_and_not_speaking(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    b = _bare_bubble(status="thinking")
    b._on_tapped()
    assert b._published == []
    assert b._submitted_taps == []


def test_on_tapped_when_idle_publishes_click_and_tap(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    b = _bare_bubble(status="idle")
    b._on_tapped()
    assert ("click", {}) in b._published
    assert ("tap", {}) in b._published
    assert "tap" in b._recorded
    assert b._submitted_taps == [True]


def test_on_tapped_twice_quickly_is_a_double_click(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    clock = [1000.0]
    monkeypatch.setattr(ui.time, "monotonic", lambda: clock[0])
    b = _bare_bubble(status="idle")
    b._on_tapped()
    clock[0] += 0.1  # well within the 0.5s double-click window
    b._on_tapped()
    assert any(name == "double_click" for name, _ in b._published)


def test_on_tapped_slow_second_tap_is_not_a_double_click(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    clock = [1000.0]
    monkeypatch.setattr(ui.time, "monotonic", lambda: clock[0])
    b = _bare_bubble(status="idle")
    b._on_tapped()
    clock[0] += 1.0  # past the 0.5s window
    b._on_tapped()
    assert not any(name == "double_click" for name, _ in b._published)


# -- fall physics (_start_fall / _step_fall) ---------------------------------


def _zones(max_y=500):
    return {"origin_x": 0, "max_x": 1000, "max_y": max_y}


def test_start_fall_sets_falling_state():
    b = _bare_bubble()
    b._start_fall(_zones())
    assert b._falling is True
    assert b._fall_vel == 0.0
    assert b._fall_target_y == 500


def test_start_fall_clamps_x_into_the_allowed_range():
    b = _bare_bubble()
    b.x = lambda: -50  # off the left edge
    b.move = lambda x, y: setattr(b, "_moved_to", (x, y))
    b._start_fall(_zones())
    assert b._moved_to[0] == 0  # clamped to origin_x


def test_step_fall_noop_when_not_falling():
    b = _bare_bubble()
    b._falling = False
    b._step_fall()  # must not raise even with no fall state set up


def test_step_fall_accelerates_until_landing():
    b = _bare_bubble()
    b._start_fall(_zones(max_y=110))
    positions = []
    real_move = b.move
    b.move = lambda x, y: (positions.append(y), real_move(x, y))
    # Repeated ticks -- terminal velocity is capped, so this converges to
    # the target rather than overshooting indefinitely.
    for _ in range(50):
        if not b._falling:
            break
        b._step_fall()
    assert b._falling is False
    assert b.y() == 110  # settled exactly on the target, not past it
    assert positions == sorted(positions)  # monotonically fell downward


def _land(b):
    for _ in range(100):
        if not b._falling:
            break
        b._step_fall()


def test_step_fall_publishes_fell_after_a_real_drop():
    b = _bare_bubble()
    b._start_fall(_zones(max_y=400))  # dropped 300 px above the band
    _land(b)
    assert any(name == "fell" for name, _ in b._published)


def test_short_drop_lands_quietly():
    # Live log: four "she was dropped and fell" shocks in 15 s at startup
    # while the user was just moving her along the taskbar.
    b = _bare_bubble()
    b._start_fall(_zones(max_y=150))  # set down 50 px above the band
    _land(b)
    assert not any(name == "fell" for name, _ in b._published)


def test_cursor_movement_right_after_a_drop_is_not_play():
    b = _bare_bubble()
    b._start_fall(_zones(max_y=400))
    assert b._cursor_busy_with_her()  # falling
    _land(b)
    assert b._cursor_busy_with_her()  # just landed: you're moving on
    b._handled_until = 0.0
    assert not b._cursor_busy_with_her()


def test_on_tapped_unmutes_muted_state():
    b = _bare_bubble()
    b.worker.state.muted = True
    b.worker.state.focus_until = 999
    b.worker.state.muted_by_meeting = False
    b._muted_by_pose = True
    b._on_tapped()
    assert b.worker.state.muted is False
    assert b.worker.state.focus_until is None
    assert b._muted_by_pose is False
    assert b._submitted_taps == [True]


def test_on_tapped_leaves_a_meeting_mute_alone():
    b = _bare_bubble()
    b.worker.state.muted = True
    b.worker.state.focus_until = 999
    b.worker.state.muted_by_meeting = True
    b._on_tapped()
    assert b.worker.state.muted is True
    assert b.worker.state.muted_by_meeting is True
    assert b.worker.state.focus_until == 999


def test_on_tapped_finishes_listen_when_actively_listening(monkeypatch):
    finished = []
    from nikki.interaction import stt
    monkeypatch.setattr(stt, "finish_listen", lambda: finished.append(True))
    b = _bare_bubble()
    b.worker._listening = True
    b._on_tapped()
    assert finished == [True]
    assert b._submitted_taps == []

