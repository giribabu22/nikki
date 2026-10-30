"""Tests for M5's user calibration flow (G010): the pure CalibrationSession,
saving/loading, GestureController's wiring (overlay events, frozen cursor,
saved result), the "calibrate my eyes" intent, and the spoken outcome."""
from types import SimpleNamespace

import pytest

from nikki.automation import commands
from nikki.perception.eyes import calibration as cal
from nikki.perception.eyes.calibration import CALIBRATION_TARGETS, CalibrationSession, GazeCalibration
from nikki.perception.gestures import GestureController
from nikki.ui import bubble, ui_gaze_calibration


def _true_gaze(tx, ty):
    """A camera that sees eye position as a squeezed, shifted copy of where
    you look -- what calibration has to undo."""
    return 0.3 + 0.4 * tx, 0.35 + 0.3 * ty


def _run(session, gaze_for, confidence=0.9, fps=30, seconds=20.0):
    outcomes, t = [], 0.0
    while t < seconds and not session.finished:
        current = session.current
        gx, gy = gaze_for(current[1], current[2])
        out = session.add_sample(gx, gy, confidence, t)
        if out:
            outcomes.append(out)
        t += 1.0 / fps
    return outcomes


def test_a_clean_session_calibrates_and_maps_targets_back():
    session = CalibrationSession()
    outcomes = _run(session, _true_gaze)
    assert outcomes == ["next"] * 4 + ["done"]
    result = session.result()
    for _name, tx, ty in CALIBRATION_TARGETS:
        x, y = result.map_to_screen(*_true_gaze(tx, ty), 1000, 1000)
        assert abs(x - tx * 1000) <= 2 and abs(y - ty * 1000) <= 2


def test_samples_during_the_settle_time_are_ignored():
    """While the eyes travel to a new dot (first 0.8s) they look somewhere
    else entirely; the fit must be unaffected."""
    session, t, fps = CalibrationSession(), 0.0, 30
    while not session.finished and t < 20:
        _name, tx, ty = session.current
        settling = session._target_started is None or t - session._target_started < 0.7
        gaze = (0.0, 1.0) if settling else _true_gaze(tx, ty)
        session.add_sample(*gaze, 0.9, t)
        t += 1 / fps
    result = session.result()
    x, y = result.map_to_screen(*_true_gaze(0.1, 0.1), 1000, 1000)
    assert abs(x - 100) <= 2 and abs(y - 100) <= 2


def test_a_dot_without_confident_samples_is_retried_then_fails():
    session = CalibrationSession()
    assert _run(session, _true_gaze, confidence=0.1) == ["retry", "failed"]
    assert session.failed == "center" and session.result() is None


def test_no_face_at_all_still_ends_the_session():
    session = CalibrationSession()
    outcomes = _run(session, lambda tx, ty: (0.0, 0.0), confidence=0.0)
    assert outcomes[-1] == "failed"


def test_eyes_that_never_move_are_rejected():
    session = CalibrationSession()
    assert _run(session, lambda tx, ty: (0.5, 0.5))[-1] == "failed"
    assert session.failed == "no_eye_movement"


def test_save_and_load_round_trip(tmp_path):
    session = CalibrationSession()
    _run(session, _true_gaze)
    path = tmp_path / "gaze.json"
    cal.save_calibration(session.result(), path)
    loaded = cal.load_calibration(path)
    assert loaded.is_calibrated
    assert loaded.map_to_screen(*_true_gaze(0.9, 0.1), 1000, 1000) == session.result().map_to_screen(*_true_gaze(0.9, 0.1), 1000, 1000)


def test_missing_or_corrupt_file_means_uncalibrated(tmp_path):
    assert not cal.load_calibration(tmp_path / "none.json").is_calibrated
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2", encoding="utf-8")
    assert not cal.load_calibration(bad).is_calibrated


# -- GestureController wiring ------------------------------------------------------


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))


class _Mouse:
    def __init__(self):
        self.moves = []

    def move_by(self, dx, dy):
        self.moves.append((dx, dy))


@pytest.fixture
def controller(monkeypatch, tmp_path):
    saved = []
    monkeypatch.setattr("nikki.perception.gestures.save_calibration", lambda c: saved.append(c))
    c = GestureController(mouse=_Mouse())
    c.bus = _Bus()
    c.saved = saved
    return c


def test_calibration_drives_the_overlay_and_saves_the_result(controller):
    controller.start_gaze_calibration()
    assert controller.bus.events[0] == ("gaze_calibration_target", {"index": 0, "total": 5, "x": 0.5, "y": 0.5})
    t = 0.0
    while controller._calibration_session is not None and t < 20:
        session = controller._calibration_session
        _n, tx, ty = session.current
        controller._feed_calibration(*_true_gaze(tx, ty), 0.9, t)
        t += 1 / 30
    targets = [p for n, p in controller.bus.events if n == "gaze_calibration_target"]
    assert [p["index"] for p in targets] == [0, 1, 2, 3, 4]
    assert controller.bus.events[-1] == ("gaze_calibration_done", {"ok": True, "reason": None})
    assert controller.saved and controller._gaze_calibration is controller.saved[0]


def test_the_cursor_holds_still_while_calibrating(controller):
    controller.start_gaze_calibration()
    assert controller._cursor_frozen(now=100.0) is True
    controller._update_cursor(angles=(20.0, 10.0), now=100.1)
    assert controller._mouse.moves == []


def test_a_failed_calibration_keeps_the_old_one(controller):
    old = controller._gaze_calibration
    controller.start_gaze_calibration()
    t = 0.0
    while controller._calibration_session is not None and t < 20:
        controller._feed_calibration(0.5, 0.5, 0.1, t)
        t += 1 / 30
    assert controller.bus.events[-1] == ("gaze_calibration_done", {"ok": False, "reason": "center"})
    assert controller._gaze_calibration is old and controller.saved == []


def test_cancel(controller):
    controller.start_gaze_calibration()
    controller.cancel_gaze_calibration()
    assert controller._calibration_session is None
    assert controller.bus.events[-1] == ("gaze_calibration_done", {"ok": False, "reason": "cancelled"})


# -- the voice command and the spoken result --------------------------------------


def _intent_state(running):
    order = []
    gestures = SimpleNamespace(running=running, start_gaze_calibration=lambda: order.append("start"))
    return SimpleNamespace(muted=False, bus=None, gestures=gestures, hand_play=SimpleNamespace(running=False)), order


def test_calibrate_needs_gesture_control_running(monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state, order = _intent_state(running=False)
    commands.handle("calibrate my eyes", None, state)
    assert order == [] and "start gesture control" in said[0]


def test_calibrate_explains_first_then_starts(monkeypatch):
    events = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: events.append("say"))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state, order = _intent_state(running=True)
    state.gestures.start_gaze_calibration = lambda: events.append("start")
    commands.handle("calibrate my eyes", None, state)
    assert events == ["say", "start"]


@pytest.mark.parametrize("ok, reason, fragment", [
    (True, None, "calibrated"),
    (False, "cancelled", "stopped"),
    (False, "no_eye_movement", "better light"),
    (False, "top_left", "lost sight"),
])
def test_result_lines(ok, reason, fragment):
    assert fragment in bubble._gaze_calibration_line(ok, reason)


def test_target_pixel():
    assert ui_gaze_calibration.target_pixel(0.1, 0.9, 1920, 1080) == (192, 972)
