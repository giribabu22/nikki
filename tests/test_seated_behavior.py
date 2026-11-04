"""Sitting and standing happen once, not in a loop: seated gestures become a
nod, she doesn't sit again right after getting up, and settling back in
moves the one stand-up time instead of stacking timers. Bare Bubbles via
__new__, like the other ui_*.py wiring tests."""
import time
from types import SimpleNamespace

from nikki.avatar import director as director_module
from nikki.ui import bubble as ui
from nikki.ui import ui_wander


def _bare(**overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b._director = director_module.BehaviorDirector()
    nods = []
    b._avatar_driver = SimpleNamespace(nod=lambda now: nods.append(now))
    b._nods = nods
    b._sitting = False
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


def test_seated_a_gesture_is_a_nod_not_a_stand_up():
    b = _bare(_sitting=True)
    assert b._admit_beat("wave", reactive=True) is False
    assert len(b._nods) == 1


def test_seated_an_ambient_flourish_is_simply_skipped():
    b = _bare(_sitting=True)
    assert b._admit_beat("bow") is False
    assert b._nods == []


def test_big_moments_still_get_her_up():
    b = _bare(_sitting=True)
    assert b._admit_beat("celebrate", reactive=True) is True
    assert b._nods == []


def test_standing_gestures_play_normally():
    b = _bare(_sitting=False)
    assert b._admit_beat("wave", reactive=True) is True


def _sitter(monkeypatch, **overrides):
    timers = []
    monkeypatch.setattr(ui_wander.QTimer, "singleShot", staticmethod(lambda ms, fn: timers.append((ms, fn))))
    b = ui.Bubble.__new__(ui.Bubble)
    b._sitting = False
    b._stand_up_at = 0.0
    b._set_action = lambda *a, **k: None
    for key, value in overrides.items():
        setattr(b, key, value)
    return b, timers


def test_a_sit_lasts_minutes_with_one_stand_up_time(monkeypatch):
    b, timers = _sitter(monkeypatch)
    b._settle_sitting()
    first_due = b._stand_up_at
    assert ui_wander._SIT_DURATION_S[0] <= first_due - time.monotonic() <= ui_wander._SIT_DURATION_S[1] + 1
    b._settle_sitting()  # settled back in after a seated moment
    assert b._stand_up_at >= first_due - ui_wander._SIT_DURATION_S[1]
    stood = []
    b._is_idle_tier = lambda: True
    b._activity_style = lambda: SimpleNamespace(stay=False)
    b._set_action = lambda name, frames, on_done=None: stood.append(name)
    b._stand_up_at = time.monotonic() + 60  # the newer sit's time hasn't come
    timers[0][1]()  # the older timer fires
    assert stood == [] and b._sitting is True


def test_she_does_not_sit_again_right_after_getting_up():
    assert ui_wander._SIT_AGAIN_AFTER_S >= 120
