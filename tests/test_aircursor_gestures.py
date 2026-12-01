from types import SimpleNamespace


from nikki.perception import gestures
from nikki.perception.eyes.eye_landmarks import LEFT_EYE_EAR_POINTS, REFINED_LANDMARK_COUNT, RIGHT_EYE_EAR_POINTS
from nikki.perception.gesture_event import GESTURE_SHAKE, SOURCE_HEAD, GestureEvent


class FakeMouse:
    def __init__(self):
        self.calls = []
        self._pos = (500, 500)

    def move_by(self, dx, dy):
        self.calls.append(("move", dx, dy))
        self._pos = (self._pos[0] + dx, self._pos[1] + dy)

    def position(self):
        return self._pos

    def press(self):
        self.calls.append(("press",))

    def release(self):
        self.calls.append(("release",))

    def right_click(self):
        self.calls.append(("right_click",))

    def double_click(self):
        self.calls.append(("double_click",))

    def scroll(self, units):
        self.calls.append(("scroll", units))

    def hold_ctrl(self, held):
        self.calls.append(("ctrl", held))

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)


def _eye_coords(points, cx, cy, width, height):
    outer, upper_outer, upper_inner, inner, lower_inner, lower_outer = points
    return {
        outer: (cx - width / 2, cy),
        inner: (cx + width / 2, cy),
        upper_outer: (cx - width / 4, cy - height / 2),
        lower_outer: (cx - width / 4, cy + height / 2),
        upper_inner: (cx + width / 4, cy - height / 2),
        lower_inner: (cx + width / 4, cy + height / 2),
    }


def _synthetic_face_landmarks(left_height=0.03, right_height=0.03, width=0.10):
    lm = [SimpleNamespace(x=0.5, y=0.5, z=0.0) for _ in range(REFINED_LANDMARK_COUNT)]
    coords = {}
    coords.update(_eye_coords(LEFT_EYE_EAR_POINTS, 0.35, 0.5, width, left_height))
    coords.update(_eye_coords(RIGHT_EYE_EAR_POINTS, 0.65, 0.5, width, right_height))
    for idx, (x, y) in coords.items():
        lm[idx] = SimpleNamespace(x=x, y=y, z=0.0)
    return lm


def test_dwell_click_fires_on_head_steady():
    mouse = FakeMouse()
    gc = gestures.GestureController(mouse=mouse)
    gc.aircursor_settings.dwell_duration_s = 0.5
    gc.aircursor_settings.dwell_radius_px = 30

    # User keeps head steady at angles (0, 0)
    now = 100.0
    for _ in range(25):
        gc._update_cursor((0.0, 0.0), now)
        now += 1 / 30

    # Dwell click should have fired (press + release)
    assert mouse.count("press") >= 1
    assert mouse.count("release") >= 1


def test_head_tilt_scrolls():
    mouse = FakeMouse()
    gc = gestures.GestureController(mouse=mouse)
    gc.aircursor_settings.tilt_scroll_pitch_deg = 10.0
    gc.aircursor_settings.tilt_scroll_interval_s = 0.05

    # Upward pitch (looking UP = +20 deg)
    gc._update_cursor((0.0, 20.0), now=10.0)
    assert mouse.count("scroll") == 1
    call = [c for c in mouse.calls if c[0] == "scroll"][0]
    assert call[1] > 0  # scrolled up


def test_head_shake_toggles_tracking_pause():
    mouse = FakeMouse()
    gc = gestures.GestureController(mouse=mouse)
    assert not gc._tracking_paused_by_gesture

    # Fire head shake event
    ev = GestureEvent(source=SOURCE_HEAD, gesture=GESTURE_SHAKE, timestamp=10.0, confidence=0.9)
    gc._on_head_gesture(ev)

    assert gc._tracking_paused_by_gesture is True

    # While paused, head cursor updates should halt
    gc._update_cursor((15.0, 0.0), now=11.0)
    assert mouse.count("move") == 0

    # Second shake resumes tracking
    gc._on_head_gesture(ev)
    assert gc._tracking_paused_by_gesture is False


def test_wink_in_update_gaze_triggers_clicks():
    mouse = FakeMouse()
    gc = gestures.GestureController(mouse=mouse)
    gc.aircursor_settings.wink_min_s = 0.15
    gc.aircursor_settings.wink_max_s = 0.60

    # 1. Both open
    face_open = _synthetic_face_landmarks(left_height=0.03, right_height=0.03)
    gc._update_gaze(face_open, now=1.0)

    # 2. Right eye closes (right_height=0.002, left_height=0.03) for 0.3s
    face_right_wink = _synthetic_face_landmarks(left_height=0.03, right_height=0.002)
    gc._update_gaze(face_right_wink, now=1.1)
    gc._update_gaze(face_right_wink, now=1.2)
    gc._update_gaze(face_right_wink, now=1.35)

    # 3. Eye re-opens at 1.40s
    gc._update_gaze(face_open, now=1.40)

    # Right eye wink -> Left click (press + release)
    assert mouse.count("press") == 1
    assert mouse.count("release") == 1

    # 4. Left eye closes (left_height=0.002, right_height=0.03) for 0.25s
    face_left_wink = _synthetic_face_landmarks(left_height=0.002, right_height=0.03)
    gc._update_gaze(face_left_wink, now=2.0)
    gc._update_gaze(face_left_wink, now=2.15)
    gc._update_gaze(face_left_wink, now=2.25)

    # Re-open
    gc._update_gaze(face_open, now=2.30)

    # Left eye wink -> Right click
    assert mouse.count("right_click") == 1
