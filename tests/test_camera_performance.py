"""Camera loops: full CPU speed while they run (nikki/core/power.py), and a
dead camera never spins a core."""
from __future__ import annotations

import sys
import threading
import time

import pytest

from nikki.core import power
from nikki.perception import gestures, hand_play


@pytest.fixture
def throttling(monkeypatch):
    """Record opt-out (True) / hand-back (False) calls instead of making them."""
    calls: list[bool] = []

    def fake(opt_out):
        calls.append(opt_out)
        return True

    monkeypatch.setattr(power, "_set_throttling", fake)
    monkeypatch.setattr(power, "CAMERA_FULL_SPEED", True)
    monkeypatch.setattr(power, "_holders", 0)
    monkeypatch.setattr(power, "_failed", False)
    return calls


def test_full_speed_opts_out_once_and_hands_back_after_the_last_holder(throttling):
    with power.full_speed():
        with power.full_speed():  # hand play started while gesture control runs
            assert throttling == [True]
        assert throttling == [True]  # one loop still running
    assert throttling == [True, False]


def test_full_speed_from_two_threads(throttling):
    inside = threading.Barrier(3)
    leave = threading.Event()

    def loop():
        with power.full_speed():
            inside.wait()
            leave.wait()

    threads = [threading.Thread(target=loop) for _ in range(2)]
    for t in threads:
        t.start()
    inside.wait()
    assert throttling == [True]
    leave.set()
    for t in threads:
        t.join()
    assert throttling == [True, False]


def test_full_speed_hands_back_even_when_the_loop_raises(throttling):
    with pytest.raises(RuntimeError):
        with power.full_speed():
            raise RuntimeError("camera thread died")
    assert throttling == [True, False]


def test_full_speed_can_be_turned_off(throttling, monkeypatch):
    monkeypatch.setattr(power, "CAMERA_FULL_SPEED", False)
    with power.full_speed():
        pass
    assert throttling == []


def test_an_unsupported_windows_is_tried_once_then_left_alone(monkeypatch):
    calls = []
    monkeypatch.setattr(power, "_set_throttling", lambda opt_out: calls.append(opt_out) or False)
    monkeypatch.setattr(power, "CAMERA_FULL_SPEED", True)
    monkeypatch.setattr(power, "_holders", 0)
    monkeypatch.setattr(power, "_failed", False)
    with power.full_speed():
        pass
    with power.full_speed():
        pass
    assert calls == [True]  # no hand-back for a setting that never applied, no retries


@pytest.mark.skipif(sys.platform != "win32", reason="Windows power throttling API")
def test_the_real_setting_applies_and_reverts():
    assert power._set_throttling(True) is True
    assert power._set_throttling(False) is True


# -- The loops use it ---------------------------------------------------------------


class _Session:
    def close(self):
        pass


def test_gesture_control_runs_at_full_speed(throttling, monkeypatch):
    monkeypatch.setattr(gestures, "_make_hands", _Session)
    monkeypatch.setattr(gestures, "_make_face_mesh", _Session)
    monkeypatch.setattr(gestures, "open_camera", lambda: None)
    monkeypatch.setattr(gestures, "_CAMERA_OPEN_ATTEMPTS", 1)
    gestures.GestureController(mouse=object())._run()  # no camera: opens, gives up, stops
    assert throttling == [True, False]


class _DeadCamera:
    def __init__(self):
        self.reads = 0

    def read(self):
        self.reads += 1
        return False, None

    def release(self):
        pass


def test_hand_play_on_a_dead_camera_doesnt_spin_a_core(throttling, monkeypatch):
    cam = _DeadCamera()
    monkeypatch.setattr(hand_play, "open_camera", lambda: cam)
    monkeypatch.setattr(hand_play, "_make_hands", lambda _n: _Session())
    controller = hand_play.HandPlayController()
    controller.start()
    time.sleep(0.3)
    controller.stop()
    # Paced at _READ_RETRY_S (30 ms): about ten reads, not hundreds of thousands.
    assert 0 < cam.reads <= 0.3 / hand_play._READ_RETRY_S + 5
    assert throttling == [True, False]
