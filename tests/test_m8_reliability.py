"""M8 reliability (docs/NIKKI_MASTER_PLAN.md): a second person in view pauses
gesture control; a camera that drops out is reconnected instead of
switching control off; Nikki says what happened (rate-limited); the debug
HUD shows the camera's cost."""
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.perception import gestures
from nikki.ui import bubble as ui
from nikki.ui import ui_menu


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))

    def named(self):
        return [n for n, _ in self.events]


class _Mouse:
    def __init__(self):
        self.moves, self.downs = [], 0

    def move_by(self, dx, dy):
        self.moves.append((dx, dy))

    def press(self):
        self.downs += 1

    def release(self):
        pass

    def right_click(self):
        pass

    def scroll(self, *_a):
        pass


class _Faces:
    """A FaceMesh stand-in reporting `count` faces (landmarks never used
    once two are seen; for one face we return none, i.e. 'no face')."""

    def __init__(self, counts):
        self.counts = list(counts)
        self.closed = False

    def process(self, _rgb):
        n = self.counts.pop(0) if self.counts else 1
        faces = [SimpleNamespace(landmark=None)] * n if n > 1 else None
        return SimpleNamespace(multi_face_landmarks=faces, multi_hand_landmarks=None, multi_handedness=None)

    def close(self):
        self.closed = True


class _NoHands(_Faces):
    def __init__(self):
        super().__init__([])

    def process(self, _rgb):
        return SimpleNamespace(multi_hand_landmarks=None, multi_handedness=None)


# -- the bystander guard ------------------------------------------------------------


@pytest.mark.parametrize("faces, expected", [
    ([2, 2, 2], True),               # three double frames in a row
    ([2, 2, 1, 2, 2], False),        # never three in a row: a flicker, not a person
    ([2, 2, 2] + [1] * 14, True),    # not yet back long enough
    ([2, 2, 2] + [1] * 15, False),   # back to one face
])
def test_crowd_hysteresis(faces, expected):
    crowded, multi, single = False, 0, 0
    for n in faces:
        crowded, multi, single = gestures._crowd_step(crowded, multi, single, n)
    assert crowded is expected


def test_a_second_person_pauses_all_control_and_says_so():
    controller = gestures.GestureController(mouse=_Mouse())
    controller.bus = _Bus()
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    face_mesh, hands = _Faces([2, 2, 2] + [1] * 15), _NoHands()
    results = [controller._step(frame, hands, face_mesh, 100.0 + i / 30) for i in range(18)]

    assert results[2] == (None, None) and controller.paused_for_others is False  # resumed by the end
    assert controller.bus.named().count("gesture_paused") == 1
    assert controller.bus.named().count("gesture_resumed") == 1
    assert controller._mouse.moves == []


def test_while_paused_the_cursor_is_never_steered(monkeypatch):
    controller = gestures.GestureController(mouse=_Mouse())
    controller.bus = _Bus()
    steered = []
    monkeypatch.setattr(controller, "_update_cursor", lambda angles, now: steered.append(angles))
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    face_mesh = _Faces([2] * 10)
    for i in range(10):
        controller._step(frame, _NoHands(), face_mesh, 100.0 + i / 30)
    assert controller.paused_for_others
    assert set(steered[2:]) == {None}  # no head angles once paused


# -- camera recovery -----------------------------------------------------------------


class _Camera:
    def __init__(self, frames, controller=None):
        self.frames, self.controller, self.released = frames, controller, False

    def read(self):
        if self.frames == 0:
            return False, None
        self.frames -= 1
        if self.frames == 0 and self.controller is not None:
            self.controller._stop_event.set()  # end the run after the good frames
        return True, np.zeros((48, 64, 3), dtype=np.uint8)

    def release(self):
        self.released = True


def test_a_dropped_camera_is_reconnected_and_control_continues(monkeypatch):
    controller = gestures.GestureController(mouse=_Mouse())
    controller.bus = _Bus()
    dead, good = _Camera(0), _Camera(3, controller)
    cams = iter([dead, None, good])
    monkeypatch.setattr(gestures, "open_camera", lambda: next(cams))
    monkeypatch.setattr(gestures, "_make_hands", _NoHands)
    monkeypatch.setattr(gestures, "_make_face_mesh", lambda: _Faces([]))
    monkeypatch.setattr(gestures, "_MAX_READ_FAILURES", 3)
    monkeypatch.setattr(gestures, "_READ_RETRY_S", 0.0)
    monkeypatch.setattr(gestures, "_RECOVERY_RETRY_S", 0.0)
    controller._run()
    names = controller.bus.named()
    assert names.index("camera_lost") < names.index("camera_recovered")
    assert dead.released and good.released
    assert controller.bus.events[-1] == (gestures.GESTURE_CONTROL_STOPPED_EVENT, {"reason": "stopped"})


def test_stopping_during_recovery_ends_quietly(monkeypatch):
    controller = gestures.GestureController(mouse=_Mouse())
    controller.bus = _Bus()
    monkeypatch.setattr(gestures, "open_camera", lambda: _Camera(0))
    monkeypatch.setattr(gestures, "_make_hands", _NoHands)
    monkeypatch.setattr(gestures, "_make_face_mesh", lambda: _Faces([]))
    monkeypatch.setattr(gestures, "_MAX_READ_FAILURES", 2)
    monkeypatch.setattr(gestures, "_READ_RETRY_S", 0.0)
    def stop_while_waiting(_timeout):  # "stop" arrives while waiting to retry
        controller._stop_event.set()
        return True

    monkeypatch.setattr(controller._stop_event, "wait", stop_while_waiting)
    controller._run()
    assert controller.bus.events[-1] == (gestures.GESTURE_CONTROL_STOPPED_EVENT, {"reason": "stopped"})


# -- what Nikki says, and the HUD ------------------------------------------------------


def _bubble(monkeypatch, running=True, paused=False):
    said = []
    monkeypatch.setattr(ui_menu.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(ui_menu.threading, "Thread",
                        lambda target, args=(), **_k: SimpleNamespace(start=lambda: target(*args)))
    b = ui.Bubble.__new__(ui.Bubble)
    g = SimpleNamespace(running=running, paused_for_others=paused, stats={"fps": 28.4, "step_ms": 21.2, "faces": 1})
    b.worker = SimpleNamespace(state=SimpleNamespace(gestures=g))
    return b, said


def test_notices_are_spoken_once_a_minute_at_most(monkeypatch):
    b, said = _bubble(monkeypatch)
    b._on_gesture_notice("gesture_paused")
    b._on_gesture_notice("gesture_paused")
    b._on_gesture_notice("camera_lost")
    assert said == [ui_menu._GESTURE_NOTICES["gesture_paused"], ui_menu._GESTURE_NOTICES["camera_lost"]]


def test_camera_hud_lines(monkeypatch):
    b, _ = _bubble(monkeypatch, paused=True)
    lines = b._camera_hud_lines()
    assert lines[0].startswith("Camera: 28 fps  21 ms/frame  faces 1  PAUSED")
    assert lines[1].startswith("Nikki CPU: ")
    off, _ = _bubble(monkeypatch, running=False)
    assert off._camera_hud_lines() == ["Camera: off"]
