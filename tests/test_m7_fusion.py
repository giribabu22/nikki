"""M7 multimodal fusion: look-then-pinch, and voice + gaze ("click this",
"move the cursor here", "switch to this window", "what am I looking at").
Ambiguity is rejected rather than guessed."""
import inspect
from types import SimpleNamespace

import pytest

from nikki.automation import commands
from nikki.core import config
from nikki.perception import fusion, gestures
from nikki.perception.eyes.calibration import CalibrationPoint, GazeCalibration
from nikki.perception.fusion import GazeMemory

NOW = 1000.0


def _calibrated():
    return GazeCalibration([CalibrationPoint(0.1, 0.1, 0.3, 0.3), CalibrationPoint(0.9, 0.9, 0.7, 0.7),
                            CalibrationPoint(0.5, 0.5, 0.5, 0.5)])


# -- the pure rules -------------------------------------------------------------------


def test_look_then_pinch_targets_a_far_dwell():
    memory = GazeMemory()
    memory.note_dwell(1500, 200, 0.9, NOW)
    assert fusion.pinch_target(memory, (300, 800), NOW + 0.2, calibrated=True) == (1500, 200)


@pytest.mark.parametrize("why, dwell_at, pinch_at, cursor, calibrated", [
    ("not calibrated", NOW, NOW + 0.2, (300, 800), False),
    ("dwell too old", NOW, NOW + 0.8, (300, 800), True),
    ("near the cursor: an ordinary click", NOW, NOW + 0.2, (1400, 250), True),
    ("cursor unknown", NOW, NOW + 0.2, None, True),
])
def test_pinch_stays_an_ordinary_click(why, dwell_at, pinch_at, cursor, calibrated):
    memory = GazeMemory()
    memory.note_dwell(1500, 200, 0.9, dwell_at)
    assert fusion.pinch_target(memory, cursor, pinch_at, calibrated) is None, why


def test_this_means_the_last_steady_gaze_within_the_lookback():
    memory = GazeMemory()
    memory.note_steady(640, 360, 0.9, NOW)
    assert fusion.deictic_point(memory, NOW + 3.0, calibrated=True) == (640, 360)
    assert fusion.deictic_point(memory, NOW + fusion.DEICTIC_LOOKBACK_S + 0.1, calibrated=True) is None
    assert fusion.deictic_point(memory, NOW + 1.0, calibrated=False) is None


def test_low_confidence_gaze_is_never_remembered():
    memory = GazeMemory()
    memory.note_steady(640, 360, 0.4, NOW)
    memory.note_dwell(640, 360, 0.4, NOW)
    assert memory.steady_since(NOW, 10) is None and memory.dwell_since(NOW, 10) is None


# -- gesture control wiring ------------------------------------------------------------


class _Mouse:
    def __init__(self, at=(300, 800)):
        self.at, self.events = at, []

    def position(self):
        return self.at

    def move_to(self, x, y):
        self.events.append(("move_to", x, y))

    def move_by(self, dx, dy):
        self.events.append(("move_by", dx, dy))

    def press(self):
        self.events.append(("press",))

    def release(self):
        self.events.append(("release",))


def _controller(monkeypatch, tracking=True):
    monkeypatch.setattr(gestures, "GAZE_TRACKING", tracking)
    c = gestures.GestureController(mouse=_Mouse())
    c._gaze_calibration = _calibrated()
    return c


def test_a_pinch_after_a_far_dwell_moves_there_first(monkeypatch):
    c = _controller(monkeypatch)
    c._gaze_memory.note_dwell(1500, 200, 0.9, NOW)
    c._redirect_pinch_to_gaze(NOW + 0.1)
    assert c._mouse.events == [("move_to", 1500, 200)]


def test_no_redirect_with_eye_tracking_off(monkeypatch):
    c = _controller(monkeypatch, tracking=False)
    c._gaze_memory.note_dwell(1500, 200, 0.9, NOW)
    c._redirect_pinch_to_gaze(NOW + 0.1)
    assert c._mouse.events == []


def test_the_redirect_happens_right_before_the_press():
    source = inspect.getsource(gestures.GestureController._update_hand)
    assert source.index("self._redirect_pinch_to_gaze(now)") < source.index("self._mouse.press()")


def test_click_at_moves_then_clicks(monkeypatch):
    c = _controller(monkeypatch)
    assert c.click_at((700, 400))
    assert c._mouse.events == [("move_to", 700, 400), ("press",), ("release",)]


# -- voice + gaze --------------------------------------------------------------------------


@pytest.fixture
def voice(monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(config, "GAZE_TRACKING", True)
    calls = []
    g = SimpleNamespace(
        running=True, gaze_calibrated=True, gaze_point=lambda: (700, 400),
        click_at=lambda p: calls.append(("click", p)) or True,
        move_cursor_to=lambda p: calls.append(("move", p)) or True,
    )
    state = SimpleNamespace(muted=False, bus=None, gestures=g)
    return SimpleNamespace(said=said, calls=calls, state=state, g=g)


def test_click_this(voice):
    commands.handle("click this", None, voice.state)
    assert voice.calls == [("click", (700, 400))] and voice.said == ["Clicked."]


def test_move_the_cursor_here(voice):
    commands.handle("move the cursor here", None, voice.state)
    assert voice.calls == [("move", (700, 400))]


def test_switch_to_this_window(voice, monkeypatch):
    from nikki.automation import command_intents

    focused = []
    monkeypatch.setattr(command_intents.win32_windows, "window_at_point", lambda x, y: (42, "Visual Studio Code"))
    monkeypatch.setattr(command_intents.win32_windows, "focus_window", lambda h: focused.append(h) or True)
    commands.handle("switch to this window", None, voice.state)
    assert focused == [42] and voice.said == ["Switched to Visual Studio Code."]


def test_what_am_i_looking_at(voice, monkeypatch):
    from nikki.automation import command_intents

    monkeypatch.setattr(command_intents.win32_windows, "window_at_point", lambda x, y: (7, "Inbox - Outlook"))
    commands.handle("what am I looking at", None, voice.state)
    assert voice.said == ["That's Inbox - Outlook."]


@pytest.mark.parametrize("setup, fragment", [
    (lambda v: setattr(v.g, "running", False), "gesture control on"),
    (lambda v: setattr(config, "GAZE_TRACKING", False), "Eye tracking is off"),
    (lambda v: setattr(v.g, "gaze_calibrated", False), "calibrate your eyes"),
    (lambda v: setattr(v.g, "gaze_point", lambda: None), "not sure where you're looking"),
])
def test_says_what_is_missing_instead_of_guessing(voice, setup, fragment):
    setup(voice)
    commands.handle("click this", None, voice.state)
    assert voice.calls == [] and fragment in voice.said[0]


def test_ordinary_phrases_are_not_taken_as_gaze_commands(voice):
    from nikki.core.intents import REGISTRY

    for phrase in ("open chrome", "what time is it", "play some music", "go to sleep"):
        matched = REGISTRY.match(phrase)
        assert matched is None or not matched[0].name.startswith("GAZE_"), phrase
