"""Tests for nikki/perception/gestures.py. Pure helpers are tested directly;
the per-frame logic (GestureController._update_hand/_update_cursor) is driven
with synthetic MediaPipe-shaped landmarks through a FakeMouse, so clicks,
drags, scrolls and steering are checked as behaviour without a camera or the
real OS cursor. Only _run's camera/MediaPipe plumbing is checked by faking
the camera and trackers, or by source shape where even that can't reach."""
import inspect
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.perception import gestures, vision_games

_REAL_CLICK_BEEP = gestures._click_beep


@pytest.fixture(autouse=True)
def _silent_beeps(monkeypatch):
    # Every click beeps through winsound on Windows -- not from a test run.
    monkeypatch.setattr(gestures, "_click_beep", lambda hz, ms: None)


# -- Synthetic hands ------------------------------------------------------------
#
# A flat, upright, palm-to-camera hand in normalized frame coordinates (y
# grows downward): raised fingers point up, curled ones fold back below their
# own knuckle -- the two things classify_hand() and the fist guard read.
# Fingertip distances relative to hand size are what pinch detection compares
# against _PINCH_ENGAGE_RATIO/_PINCH_RELEASE_RATIO.

_KNUCKLES = {"index": (0.45, 0.60), "middle": (0.50, 0.59), "ring": (0.545, 0.60), "pinky": (0.585, 0.62)}
_FINGER_POINTS = {"index": (5, 6, 7, 8), "middle": (9, 10, 11, 12), "ring": (13, 14, 15, 16), "pinky": (17, 18, 19, 20)}


def _hand(curled=(), thumb_tip=(0.35, 0.61), bent=None):
    """21 landmarks: every finger raised unless named in `curled`; `bent`
    maps a finger to explicit (pip, dip, tip) points, to bend it toward the
    thumb."""
    points = [None] * 21
    points[0] = (0.50, 0.80)
    points[1], points[2], points[3] = (0.44, 0.76), (0.40, 0.70), (0.37, 0.65)
    points[4] = thumb_tip
    for name, (mcp, pip, dip, tip) in _FINGER_POINTS.items():
        x, y = _KNUCKLES[name]
        points[mcp] = (x, y)
        if bent and name in bent:
            points[pip], points[dip], points[tip] = bent[name]
        elif name in curled:
            points[pip], points[dip], points[tip] = (x, y - 0.045), (x, y - 0.02), (x, y + 0.01)
        else:
            points[pip], points[dip], points[tip] = (x, y - 0.08), (x, y - 0.125), (x, y - 0.17)
    return [SimpleNamespace(x=x, y=y, z=0.0) for x, y in points]


def _shift(landmarks, dy):
    """The same hand moved down by dy (negative = raised)."""
    return [SimpleNamespace(x=p.x, y=p.y + dy, z=p.z) for p in landmarks]


OPEN = _hand()  # an open palm -- "paper"
RELAXED = _hand(curled=("ring",))  # no particular shape: the hand at rest between gestures
FIST = _hand(curled=("index", "middle", "ring", "pinky"), thumb_tip=(0.47, 0.60))
PINCH = _hand(thumb_tip=(0.395, 0.535), bent={"index": ((0.43, 0.53), (0.41, 0.50), (0.39, 0.53))})
LIGHT_PINCH = _hand(thumb_tip=(0.45, 0.435))  # thumb up to a straight index -- still reads as "paper"
RIGHT_PINCH = _hand(thumb_tip=(0.405, 0.535), bent={"middle": ((0.47, 0.51), (0.43, 0.50), (0.40, 0.53))})
ZOOM = _hand(thumb_tip=(0.50, 0.625), bent={"pinky": ((0.57, 0.58), (0.53, 0.60), (0.50, 0.62))})
SCROLL = _hand(  # index + middle raised and held together, thumb tucked
    curled=("ring", "pinky"),
    thumb_tip=(0.42, 0.68),
    bent={"index": ((0.46, 0.52), (0.47, 0.475), (0.475, 0.43)), "middle": ((0.50, 0.51), (0.50, 0.465), (0.50, 0.42))},
)
PEACE = _hand(  # the same two fingers spread apart
    curled=("ring", "pinky"),
    thumb_tip=(0.42, 0.68),
    bent={"index": ((0.43, 0.52), (0.415, 0.475), (0.40, 0.44)), "middle": ((0.52, 0.51), (0.54, 0.465), (0.56, 0.42))},
)
GUN = _hand(curled=("middle", "ring", "pinky"), thumb_tip=(0.38, 0.62))

LEVEL = (0.0, 0.0)
RIGHT_TURN = (-10.0, 0.0)  # face toward the image's right edge = the user's right on the mirrored frame


class FakeMouse:
    """Records what GestureController asked the OS to do."""

    def __init__(self):
        self.calls = []

    def move_by(self, dx, dy):
        self.calls.append(("move", dx, dy))

    def press(self):
        self.calls.append(("press",))

    def release(self):
        self.calls.append(("release",))

    def right_click(self):
        self.calls.append(("right_click",))

    def scroll(self, units):
        self.calls.append(("scroll", units))

    def hold_ctrl(self, held):
        self.calls.append(("ctrl", held))

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)

    def values(self, name):
        return [call[1:] for call in self.calls if call[0] == name]


class _Rig:
    """A GestureController on a FakeMouse, with the rig itself as its bus,
    stepped one synthetic 30fps frame at a time."""

    def __init__(self):
        self.mouse = FakeMouse()
        self.controller = gestures.GestureController(mouse=self.mouse)
        self.controller.attach_bus(self)
        self.published = []
        self.now = 100.0

    def publish(self, name, **payload):
        self.published.append((name, payload))

    def hand(self, landmarks, frames=1, head=None):
        """Hand frames (None = no hand found); with `head`, each frame also
        steers with those angles, hand first -- the order _step uses."""
        for _ in range(frames):
            self.now += 1 / 30
            self.controller._update_hand(landmarks, "Right", 0.9, 1.0, self.now)
            if head is not None:
                self.controller._update_cursor(head, self.now)

    def head(self, angles, frames=1):
        for _ in range(frames):
            self.now += 1 / 30
            self.controller._update_cursor(angles, self.now)

    def gesture_events(self):
        return [payload["event"] for name, payload in self.published if name == gestures.GESTURE_EVENT]

    def gestures(self):
        return [event.gesture for event in self.gesture_events()]

    def moved_x(self):
        return sum(dx for dx, _ in self.mouse.values("move"))


def test_synthetic_hands_read_as_intended():
    shapes = {
        name: vision_games.classify_hand(gestures._isotropic(landmarks, 1.0))
        for name, landmarks in (("open", OPEN), ("relaxed", RELAXED), ("fist", FIST), ("scroll", SCROLL), ("peace", PEACE), ("gun", GUN))
    }
    assert shapes == {"open": "paper", "relaxed": None, "fist": "rock", "scroll": "scissors", "peace": "scissors", "gun": "gun"}


def test_clamp_bounds_a_value_to_the_given_range():
    assert gestures._clamp(5, 0, 10) == 5
    assert gestures._clamp(-5, 0, 10) == 0
    assert gestures._clamp(15, 0, 10) == 10



def test_click_beep_is_a_noop_without_winsound(monkeypatch):
    monkeypatch.setattr(gestures, "winsound", None)
    _REAL_CLICK_BEEP(880, 40)  # must not raise even with no audio backend


def test_latest_frame_is_none_before_anything_is_captured():
    controller = gestures.GestureController()
    assert controller.latest_frame() is None


def test_latest_frame_returns_a_copy_not_the_cached_object():
    import numpy as np

    controller = gestures.GestureController()
    original = np.zeros((2, 2, 3), dtype="uint8")
    controller._last_frame = original
    returned = controller.latest_frame()
    assert returned is not original
    returned[0, 0, 0] = 255
    assert original[0, 0, 0] == 0  # mutating the returned copy must not affect the cached frame


def test_publish_hand_frame_is_a_noop_with_no_bus_attached():
    controller = gestures.GestureController()
    controller._publish_hand_frame(present=False)  # must not raise


def test_attach_bus_makes_publish_hand_frame_call_bus_publish():
    controller = gestures.GestureController()
    published = []

    class FakeBus:
        def publish(self, event_name, **payload):
            published.append((event_name, payload))

    controller.attach_bus(FakeBus())
    controller._publish_hand_frame(
        present=True, shape="rock", handedness="Right", confidence=0.9, position=(0.5, 0.5), velocity=(0.0, 0.0)
    )

    assert len(published) == 1
    event_name, payload = published[0]
    assert event_name == gestures.HAND_FRAME_EVENT
    frame = payload["frame"]
    assert frame.present is True
    assert frame.shape == "rock"
    assert frame.handedness == "Right"
    assert frame.confidence == 0.9
    assert frame.position == (0.5, 0.5)


def test_publish_hand_frame_present_false_uses_defaults():
    controller = gestures.GestureController()
    published = []

    class FakeBus:
        def publish(self, event_name, **payload):
            published.append(payload["frame"])

    controller.attach_bus(FakeBus())
    controller._publish_hand_frame(present=False)

    frame = published[0]
    assert frame.present is False
    assert frame.landmarks is None
    assert frame.shape is None
    assert frame.position is None


def test_publish_gesture_event_is_a_noop_with_no_bus_attached():
    controller = gestures.GestureController()
    controller._publish_gesture_event(gestures.GESTURE_DRAG_START)  # must not raise


def test_publish_gesture_event_logs_even_with_no_bus_attached():
    # Logging (debug_log's ring buffer) must not depend on a bus being
    # attached -- it's developer-facing tracing, not a UI-only feature.
    from nikki.core import debug_log

    controller = gestures.GestureController()
    controller._publish_gesture_event(gestures.GESTURE_ZOOM, confidence=0.85, hand="Left")

    entry = debug_log.recent[-1]
    assert entry["category"] == "gesture"
    assert entry["source"] == gestures.SOURCE_HAND
    assert entry["gesture"] == gestures.GESTURE_ZOOM
    assert entry["confidence"] == 0.85
    assert entry["hand"] == "Left"


def test_publish_gesture_event_never_logs_hand_frame_style_per_frame_noise():
    # Regression-shape guard: _publish_gesture_event must only be called from
    # the discrete-action sites in _run (drag start/end, right-click,
    # scroll, zoom, pause/resume), never inside the per-frame hand_frame
    # publish path -- logging every processed frame would be the "30
    # logs/sec" anti-pattern debug_log's own FPS throttling exists to avoid.
    import inspect

    source = inspect.getsource(gestures.GestureController._publish_hand_frame)
    assert "_publish_gesture_event" not in source


def test_attach_bus_makes_publish_gesture_event_call_bus_publish():
    controller = gestures.GestureController()
    published = []

    class FakeBus:
        def publish(self, event_name, **payload):
            published.append((event_name, payload))

    controller.attach_bus(FakeBus())
    controller._publish_gesture_event(
        gestures.GESTURE_DRAG_START, confidence=0.9, position=(0.5, 0.5), hand="Right"
    )

    assert len(published) == 1
    event_name, payload = published[0]
    assert event_name == gestures.GESTURE_EVENT
    event = payload["event"]
    assert event.source == gestures.SOURCE_HAND
    assert event.gesture == gestures.GESTURE_DRAG_START
    assert event.confidence == 0.9
    assert event.position == (0.5, 0.5)
    assert event.hand == "Right"


# -- T019: click-vs-drag classification, reaction -> GestureEvent mapping --


def test_is_click_duration_true_at_and_below_the_threshold():
    assert gestures._is_click_duration(0.0) is True
    assert gestures._is_click_duration(gestures._CLICK_DURATION_S) is True


def test_is_click_duration_false_above_the_threshold():
    assert gestures._is_click_duration(gestures._CLICK_DURATION_S + 0.01) is False


def test_gesture_reaction_to_gesture_event_mapping():
    assert gestures._GESTURE_REACTION_TO_GESTURE_EVENT == {
        "gesture_fist": gestures.GESTURE_FIST,
        "gesture_point": gestures.GESTURE_POINT,
    }


# -- T020: shared confidence integration ------------------------------------


def test_pinch_detection_score_is_one_at_zero_distance():
    assert gestures._pinch_detection_score(0.0, 1.0) == 1.0


def test_pinch_detection_score_is_zero_at_the_engage_boundary():
    boundary = gestures._PINCH_ENGAGE_RATIO * 1.0
    assert gestures._pinch_detection_score(boundary, 1.0) == 0.0


def test_pinch_detection_score_is_clamped_beyond_the_boundary():
    # A fingertip distance well past the engage ratio (not actually
    # pinched) must not go negative.
    far = gestures._PINCH_ENGAGE_RATIO * 1.0 * 5
    assert gestures._pinch_detection_score(far, 1.0) == 0.0


def test_pinch_detection_score_decreases_monotonically_with_distance():
    hand_scale = 1.0
    distances = [0.0, 0.05, 0.1, 0.15, gestures._PINCH_ENGAGE_RATIO]
    scores = [gestures._pinch_detection_score(d, hand_scale) for d in distances]
    assert scores == sorted(scores, reverse=True)


def test_pinch_detection_score_zero_hand_scale_is_zero():
    assert gestures._pinch_detection_score(0.0, 0.0) == 0.0


def test_pinch_confidence_high_detection_and_stable_movement_is_high():
    confidence = gestures._pinch_confidence(
        dist=0.0, hand_scale=1.0, streak_frames=gestures._CONFIDENCE_TARGET_FRAMES, velocity=(0.0, 0.0)
    )
    assert confidence > 0.9


def test_pinch_confidence_high_detection_but_unstable_movement_is_lower():
    stable = gestures._pinch_confidence(
        dist=0.0, hand_scale=1.0, streak_frames=gestures._CONFIDENCE_TARGET_FRAMES, velocity=(0.0, 0.0)
    )
    unstable = gestures._pinch_confidence(
        dist=0.0,
        hand_scale=1.0,
        streak_frames=gestures._CONFIDENCE_TARGET_FRAMES,
        velocity=(gestures._CONFIDENCE_MAX_VELOCITY * 2, 0.0),
    )
    assert unstable < stable


def test_pinch_confidence_low_detection_is_low():
    confidence = gestures._pinch_confidence(
        dist=gestures._PINCH_ENGAGE_RATIO,  # right at the boundary -- zero detection score
        hand_scale=1.0,
        streak_frames=0,
        velocity=(0.0, 0.0),
    )
    assert confidence < 0.5


def test_pinch_confidence_increases_with_streak_length_up_to_the_target():
    confidences = [
        gestures._pinch_confidence(dist=0.0, hand_scale=1.0, streak_frames=streak, velocity=(0.0, 0.0))
        for streak in range(0, gestures._CONFIDENCE_TARGET_FRAMES + 1)
    ]
    assert confidences == sorted(confidences)


def test_pinch_confidence_short_unstable_pinch_scores_lower_than_a_held_one():
    held = gestures._pinch_confidence(
        dist=0.0, hand_scale=1.0, streak_frames=gestures._CONFIDENCE_TARGET_FRAMES, velocity=(0.0, 0.0)
    )
    short_and_shaky = gestures._pinch_confidence(
        dist=0.02, hand_scale=1.0, streak_frames=1, velocity=(gestures._CONFIDENCE_MAX_VELOCITY, 0.0)
    )
    assert short_and_shaky < held


def test_pinch_confidence_is_always_within_zero_one():
    for dist in (0.0, 0.1, 1.0, 10.0):
        for streak in (0, 3, 100):
            for velocity in ((0.0, 0.0), (1.0, 1.0), (-5.0, 5.0)):
                confidence = gestures._pinch_confidence(dist, 1.0, streak, velocity)
                assert 0.0 <= confidence <= 1.0


def test_shape_confidence_high_detection_and_streak_is_high():
    confidence = gestures._shape_confidence(
        detection=1.0, hold_streak=gestures._GESTURE_REACTION_FRAMES, velocity=(0.0, 0.0)
    )
    assert confidence > 0.9


def test_shape_confidence_low_detection_is_low():
    confidence = gestures._shape_confidence(detection=0.0, hold_streak=0, velocity=(0.0, 0.0))
    assert confidence < 0.3


def test_shape_confidence_unstable_movement_lowers_confidence():
    stable = gestures._shape_confidence(
        detection=1.0, hold_streak=gestures._GESTURE_REACTION_FRAMES, velocity=(0.0, 0.0)
    )
    unstable = gestures._shape_confidence(
        detection=1.0,
        hold_streak=gestures._GESTURE_REACTION_FRAMES,
        velocity=(gestures._CONFIDENCE_MAX_VELOCITY * 3, 0.0),
    )
    assert unstable < stable


def test_pinch_active_engages_below_the_tight_ratio():
    hand_scale = 1.0
    dist = gestures._PINCH_ENGAGE_RATIO * hand_scale * 0.9  # just inside engage threshold
    assert gestures._pinch_active(False, dist, hand_scale) is True


def test_pinch_active_does_not_engage_between_engage_and_release_ratios():
    # A distance in the hysteresis gap must not START a pinch, only sustain
    # one that's already active -- this is the whole point of the gap.
    hand_scale = 1.0
    mid = hand_scale * (gestures._PINCH_ENGAGE_RATIO + gestures._PINCH_RELEASE_RATIO) / 2
    assert gestures._pinch_active(False, mid, hand_scale) is False
    assert gestures._pinch_active(True, mid, hand_scale) is True


def test_pinch_active_releases_only_past_the_loose_ratio():
    hand_scale = 1.0
    just_past_release = gestures._PINCH_RELEASE_RATIO * hand_scale * 1.1
    assert gestures._pinch_active(True, just_past_release, hand_scale) is False


def test_pinch_active_prevents_boundary_flicker():
    # A distance sitting exactly at the old single fixed threshold used to
    # flicker on/off every frame from tremor -- with hysteresis, once
    # engaged it must stay engaged at that same distance.
    hand_scale = 1.0
    boundary = gestures._PINCH_ENGAGE_RATIO * hand_scale
    active = gestures._pinch_active(False, boundary * 0.9, hand_scale)  # engages
    assert active is True
    for _ in range(5):
        active = gestures._pinch_active(active, boundary, hand_scale)  # hovers at the old boundary
        assert active is True  # never flickers off


def test_shape_hold_event_fires_once_after_the_debounce_threshold():
    held, streak, announced, event = None, 0, None, None
    for _ in range(gestures._GESTURE_REACTION_FRAMES - 1):
        held, streak, announced, event = gestures._shape_hold_event("rock", held, streak, announced)
        assert event is None  # not yet at threshold
    held, streak, announced, event = gestures._shape_hold_event("rock", held, streak, announced)
    assert event == "gesture_fist"


def test_shape_hold_event_does_not_refire_while_still_held():
    held, streak, announced = None, 0, None
    event = None
    for _ in range(gestures._GESTURE_REACTION_FRAMES + 5):
        held, streak, announced, event = gestures._shape_hold_event("gun", held, streak, announced)
    # Only the one frame that crossed the threshold should have fired --
    # by the time the loop ends (well past threshold), event must be None.
    assert event is None


def test_shape_hold_event_resets_streak_on_a_shape_change():
    held, streak, announced, _ = gestures._shape_hold_event("rock", None, 0, None)
    held, streak, announced, event = gestures._shape_hold_event("paper", held, streak, announced)
    assert streak == 1
    assert event is None  # "paper" has no assigned reaction event


def test_shape_hold_event_paper_and_scissors_never_fire():
    for shape in ("paper", "scissors"):
        held, streak, announced, event = None, 0, None, None
        for _ in range(gestures._GESTURE_REACTION_FRAMES + 2):
            held, streak, announced, event = gestures._shape_hold_event(shape, held, streak, announced)
        assert event is None


def test_shape_hold_event_a_new_shape_after_a_fired_one_can_fire_again():
    held, streak, announced = None, 0, None
    for _ in range(gestures._GESTURE_REACTION_FRAMES):
        held, streak, announced, event = gestures._shape_hold_event("rock", held, streak, announced)
    assert event == "gesture_fist"
    for _ in range(gestures._GESTURE_REACTION_FRAMES):
        held, streak, announced, event = gestures._shape_hold_event("gun", held, streak, announced)
    assert event == "gesture_point"


# -- _smooth_delta ------------------------------------------------------


def test_smooth_delta_with_no_history_returns_raw_unchanged():
    assert gestures._smooth_delta(None, (0.01, -0.02)) == (0.01, -0.02)


def test_smooth_delta_blends_toward_the_new_raw_value():
    prev = (0.0, 0.0)
    raw = (0.1, 0.1)
    smoothed = gestures._smooth_delta(prev, raw, alpha=0.5)
    assert smoothed == pytest.approx((0.05, 0.05))


def test_smooth_delta_alpha_one_is_no_smoothing():
    prev = (0.0, 0.0)
    raw = (0.1, -0.1)
    assert gestures._smooth_delta(prev, raw, alpha=1.0) == pytest.approx(raw)


def test_smooth_delta_dampens_a_single_noisy_spike():
    alpha = 0.55
    smoothed = None
    for raw in [(0.001, 0.001)] * 5:
        smoothed = gestures._smooth_delta(smoothed, raw, alpha=alpha)
    spike = gestures._smooth_delta(smoothed, (0.5, 0.5), alpha=alpha)
    assert spike[0] < 0.5
    assert spike[1] < 0.5



# -- _OneEuroFilter -------------------------------------------------------


def test_one_euro_filter_first_call_returns_raw():
    f = gestures._OneEuroFilter()
    assert f.filter(1.5) == pytest.approx(1.5)


def test_one_euro_filter_converges_toward_stable_value():
    f = gestures._OneEuroFilter(freq=30.0, min_cutoff=1.0, beta=0.0)
    val = 10.0
    for _ in range(60):
        out = f.filter(val)
    assert out == pytest.approx(val, abs=0.5)


def test_one_euro_filter_reset_discards_history():
    f = gestures._OneEuroFilter()
    for _ in range(10):
        f.filter(1.0)
    f.reset()
    # After reset, next call should return the raw value (no history to blend)
    assert f.filter(99.0) == pytest.approx(99.0)


def test_one_euro_filter_smooths_jitter_at_rest():
    # A steady value with a one-frame spike -- output should stay close to
    # the stable value, not jump to the spike.
    f = gestures._OneEuroFilter(freq=30.0, min_cutoff=1.0, beta=0.0)
    for _ in range(30):
        f.filter(0.5)
    after_spike = f.filter(5.0)  # one wild outlier
    assert after_spike < 2.0  # smoothed well below the raw spike


def test_one_euro_filter_passes_fast_moves_with_low_latency():
    # With high beta, a sustained fast jump (saccade-like) should converge
    # quickly -- within a few frames the output should be near the new target.
    f = gestures._OneEuroFilter(freq=30.0, min_cutoff=1.0, beta=3.0)
    f.filter(0.0)
    for _ in range(6):
        out = f.filter(1.0)
    # 6 frames at 30fps = 200ms -- high beta should have converged
    assert out > 0.85


# -- gesture -> click pipeline (recorded landmark fixtures) -------------
#
# _run itself owns a live camera + OS cursor and isn't driven directly (see
# the module docstring); these replay a synthetic sequence of MediaPipe-
# shaped hand landmarks through the SAME pure functions _run composes
# (_dist) to pin the end-to-end pinch-click math without touching
# cv2/mediapipe/pyautogui.


def _landmarks(wrist=(0.5, 0.9), middle_mcp=(0.5, 0.6), thumb=(0.5, 0.5), index=(0.5, 0.4), middle=(0.55, 0.5)):
    """A 21-point MediaPipe-shaped landmark list with only the 5 points
    gestures.py actually reads (0=wrist, 9=middle_mcp, 4=thumb, 8=index,
    12=middle) populated; the rest are filler so indexing by position
    matches the real landmark list shape."""
    lm = [SimpleNamespace(x=0.0, y=0.0) for _ in range(21)]
    lm[0] = SimpleNamespace(x=wrist[0], y=wrist[1])
    lm[9] = SimpleNamespace(x=middle_mcp[0], y=middle_mcp[1])
    lm[4] = SimpleNamespace(x=thumb[0], y=thumb[1])
    lm[8] = SimpleNamespace(x=index[0], y=index[1])
    lm[12] = SimpleNamespace(x=middle[0], y=middle[1])
    return lm


def test_recorded_sustained_pinch_crosses_the_click_debounce_threshold():
    # thumb+index held close together (within pinch_threshold) for
    # _DEBOUNCE_FRAMES consecutive frames -- same streak-counting shape
    # _run uses for left_pinch_streak -- must cross the click threshold;
    # a hand held with fingers apart must never come close to it.
    pinched_frames = [_landmarks(thumb=(0.5, 0.5), index=(0.51, 0.5))] * gestures._DEBOUNCE_FRAMES
    streak = 0
    active = False
    for lm in pinched_frames:
        wrist, middle_mcp, thumb, index = lm[0], lm[9], lm[4], lm[8]
        hand_scale = max(gestures._dist(wrist, middle_mcp), 1e-4)
        active = gestures._pinch_active(active, gestures._dist(thumb, index), hand_scale)
        streak = streak + 1 if active else 0
    assert streak >= gestures._DEBOUNCE_FRAMES

    open_hand_frames = [_landmarks(thumb=(0.2, 0.5), index=(0.8, 0.4))] * gestures._DEBOUNCE_FRAMES
    streak = 0
    active = False
    for lm in open_hand_frames:
        wrist, middle_mcp, thumb, index = lm[0], lm[9], lm[4], lm[8]
        hand_scale = max(gestures._dist(wrist, middle_mcp), 1e-4)
        active = gestures._pinch_active(active, gestures._dist(thumb, index), hand_scale)
        streak = streak + 1 if active else 0
    assert streak == 0



# -- T021: hand gesture state machine integration ---------------------------


def test_drag_state_dragging_takes_priority():
    state = gestures._drag_state(
        dragging=True, left_pinch_active=True, left_pinch_streak=5, now=10.0, last_click_time=9.99
    )
    assert state == gestures.DragState.DRAGGING


def test_drag_state_cooldown_after_a_recent_release():
    state = gestures._drag_state(
        dragging=False, left_pinch_active=False, left_pinch_streak=0, now=10.0, last_click_time=9.9
    )
    assert state == gestures.DragState.COOLDOWN


def test_drag_state_cooldown_expires_after_click_cooldown_elapses():
    state = gestures._drag_state(
        dragging=False,
        left_pinch_active=False,
        left_pinch_streak=0,
        now=10.0,
        last_click_time=10.0 - gestures._CLICK_COOLDOWN - 0.01,
    )
    assert state != gestures.DragState.COOLDOWN


def test_drag_state_candidate_while_pinch_builds_streak():
    state = gestures._drag_state(
        dragging=False,
        left_pinch_active=True,
        left_pinch_streak=1,
        now=10.0,
        last_click_time=10.0 - gestures._CLICK_COOLDOWN - 0.01,
    )
    assert state == gestures.DragState.CANDIDATE


def test_drag_state_idle_when_nothing_is_happening():
    state = gestures._drag_state(
        dragging=False,
        left_pinch_active=False,
        left_pinch_streak=0,
        now=10.0,
        last_click_time=10.0 - gestures._CLICK_COOLDOWN - 0.01,
    )
    assert state == gestures.DragState.IDLE


def test_drag_state_full_lifecycle_sequence():
    # PINCH -> DRAG_CANDIDATE -> DRAG_START(=DRAGGING) -> DRAGGING ->
    # PINCH_RELEASE(=COOLDOWN) -> IDLE, the exact sequence T021's brief
    # describes -- driven purely by the same locals _run maintains, one
    # frame at a time.
    t = 0.0
    dt = 1 / 30
    # frame 1: pinch just engaged, streak 1 -- CANDIDATE
    t += dt
    assert gestures._drag_state(False, True, 1, t, -999.0) == gestures.DragState.CANDIDATE
    # frame 2: streak 2, still below debounce -- still CANDIDATE
    t += dt
    assert gestures._drag_state(False, True, 2, t, -999.0) == gestures.DragState.CANDIDATE
    # frame 3: debounce threshold crossed -- dragging becomes True this frame
    t += dt
    assert gestures._drag_state(True, True, 3, t, -999.0) == gestures.DragState.DRAGGING
    # held for a while
    for _ in range(10):
        t += dt
        assert gestures._drag_state(True, True, 3, t, -999.0) == gestures.DragState.DRAGGING
    # release: dragging goes False, last_click_time updates to now
    release_time = t
    t += dt
    assert gestures._drag_state(False, False, 0, t, release_time) == gestures.DragState.COOLDOWN
    # cooldown elapses
    t = release_time + gestures._CLICK_COOLDOWN + 0.01
    assert gestures._drag_state(False, False, 0, t, release_time) == gestures.DragState.IDLE


def test_gesture_controller_drag_state_defaults_to_idle():
    controller = gestures.GestureController()
    assert controller.drag_state == gestures.DragState.IDLE


def test_gesture_controller_right_click_state_defaults_to_idle():
    controller = gestures.GestureController()
    assert controller.right_click_state == gestures.GestureState.IDLE


def test_right_click_uses_shared_gesture_state_machine():
    # T021: right-click is discrete and edge-triggered (unlike drag), so it
    # reuses the shared GestureStateMachine rather than a bespoke enum --
    # pin that GestureController actually owns one.
    controller = gestures.GestureController()
    assert isinstance(controller._right_click_machine, gestures.GestureStateMachine)


def test_right_click_machine_reaches_action_at_full_confidence():
    machine = gestures.GestureStateMachine()
    assert machine.step(present=True, confidence=1.0) == gestures.GestureState.ACTION


# -- _head_angle_speed --------------------------------------------------------


def test_head_angle_speed_is_zero_inside_deadzone():
    assert gestures._head_angle_speed(0.0) == 0.0
    assert gestures._head_angle_speed(gestures._HEAD_DEADZONE_DEG) == 0.0
    assert gestures._head_angle_speed(-gestures._HEAD_DEADZONE_DEG) == 0.0


def test_head_angle_speed_preserves_sign():
    assert gestures._head_angle_speed(5.0) > 0
    assert gestures._head_angle_speed(-5.0) < 0


def test_head_angle_speed_caps_at_and_beyond_max_angle():
    cap = gestures._head_angle_speed(gestures._HEAD_MAX_DEG)
    assert cap == pytest.approx(gestures._HEAD_MAX_SPEED)
    assert gestures._head_angle_speed(90.0) == pytest.approx(gestures._HEAD_MAX_SPEED)


def test_head_angle_speed_increases_monotonically():
    low, high = gestures._HEAD_DEADZONE_DEG, gestures._HEAD_MAX_DEG
    step = (high - low) / 20
    angles = [low + i * step for i in range(21)]
    speeds = [gestures._head_angle_speed(a) for a in angles]
    assert speeds == sorted(speeds)


def test_head_angle_speed_is_slow_just_past_the_deadzone():
    # Precision near center: a slight turn should creep, not lurch -- with a
    # fast top speed, a curve rising steeply off the deadzone makes a small
    # button impossible to land on.
    speed = gestures._head_angle_speed(gestures._HEAD_DEADZONE_DEG + 0.5)
    assert 0 < speed < gestures._HEAD_MAX_SPEED * 0.02


def test_head_angle_speed_symmetry():
    angle = 8.0
    assert gestures._head_angle_speed(angle) == pytest.approx(-gestures._head_angle_speed(-angle))


# -- _HeadCursorController ----------------------------------------------------


def _calibrated_controller(center_yaw: float = 0.0, center_pitch: float = 0.0) -> gestures._HeadCursorController:
    ctrl = gestures._HeadCursorController()
    for _ in range(10):
        ctrl.update(center_yaw, center_pitch)
    return ctrl


def test_head_controller_calibrates_initial_pose_as_center():
    ctrl = gestures._HeadCursorController()
    for _ in range(gestures._CALIBRATION_FRAMES - 1):
        assert ctrl.update(5.0, 10.0) == (0, 0)
    assert ctrl.update(5.0, 10.0) == (0, 0)
    assert ctrl._center_yaw == pytest.approx(5.0, abs=0.5)
    assert ctrl._center_pitch == pytest.approx(10.0, abs=0.5)


def test_head_controller_deadzone_produces_zero_movement():
    ctrl = _calibrated_controller(0.0, 0.0)
    for _ in range(10):
        assert ctrl.update(gestures._HEAD_DEADZONE_DEG * 0.6, -gestures._HEAD_DEADZONE_DEG * 0.5) == (0, 0)


def test_head_controller_right_turn_moves_cursor_right():
    ctrl = _calibrated_controller(0.0, 0.0)
    # Negative yaw = face toward the image's right edge = the user's right on the mirrored frame
    assert sum(ctrl.update(-10.0, 0.0)[0] for _ in range(15)) > 0


def test_head_controller_left_turn_moves_cursor_left():
    ctrl = _calibrated_controller(0.0, 0.0)
    assert sum(ctrl.update(10.0, 0.0)[0] for _ in range(15)) < 0


def test_head_controller_pitch_up_moves_cursor_up():
    ctrl = _calibrated_controller(0.0, 0.0)
    # Looking up is positive pitch (head_pose's convention) -> cursor up (negative screen y)
    assert sum(ctrl.update(0.0, 10.0)[1] for _ in range(15)) < 0


def test_head_controller_pitch_down_moves_cursor_down():
    ctrl = _calibrated_controller(0.0, 0.0)
    assert sum(ctrl.update(0.0, -10.0)[1] for _ in range(15)) > 0


def test_head_controller_velocity_ramping_smooths_start_and_stop():
    ctrl = _calibrated_controller(0.0, 0.0)
    # First frame of a hard turn should not jump immediately to max speed
    dx_first, _ = ctrl.update(-15.0, 0.0)
    assert 0 <= dx_first < gestures._HEAD_MAX_SPEED * gestures._NOMINAL_DT

    # Sustained turn reaches higher speed
    for _ in range(15):
        dx_sustained, _ = ctrl.update(-15.0, 0.0)
    assert dx_sustained > dx_first


def test_head_controller_precision_mode_reduces_speed():
    ctrl = _calibrated_controller(0.0, 0.0)
    ctrl.set_precision(True)
    assert ctrl.precision is True
    per_frame_cap = gestures._HEAD_MAX_SPEED * gestures._PRECISION_SPEED_SCALE * gestures._NOMINAL_DT
    assert max(ctrl.update(-30.0, 0.0)[0] for _ in range(30)) <= int(per_frame_cap) + 1


def test_head_controller_reset_clears_all_state():
    ctrl = _calibrated_controller(10.0, 10.0)
    for _ in range(10):
        ctrl.update(20.0, 20.0)
    ctrl.reset()
    assert ctrl._center_yaw is None
    assert ctrl._center_pitch is None
    assert ctrl.offsets is None
    assert ctrl._vel_x == 0.0
    assert ctrl._vel_y == 0.0
    assert ctrl._frac_x == 0.0
    assert ctrl._frac_y == 0.0


def test_head_controller_keeps_moving_through_a_held_turn():
    # Regression: auto-recentering also ran during a held turn, dragging the
    # center toward the turned head -- the cursor slowed to a stop within a
    # couple of seconds of holding a turn.
    ctrl = _calibrated_controller()
    moves = [ctrl.update(-8.0, 0.0)[0] for _ in range(120)]  # 4 s at 30fps
    assert sum(moves[-15:]) >= sum(moves[15:30]) * 0.95


def test_head_controller_does_not_creep_back_after_a_long_turn():
    # ...and once the head came back to where center used to be, the moved
    # center made the cursor crawl the opposite way.
    ctrl = _calibrated_controller()
    for _ in range(120):
        ctrl.update(-8.0, 0.0)
    moves = [ctrl.update(0.0, 0.0) for _ in range(30)]
    assert all(dx >= 0 for dx, _ in moves)
    assert moves[-20:] == [(0, 0)] * 20


def test_head_controller_follows_posture_slowly_while_resting():
    deadzone = gestures._HEAD_DEADZONE_DEG
    ctrl = _calibrated_controller()
    for _ in range(150):  # 5 s resting just inside the deadzone
        assert ctrl.update(0.8 * deadzone, 0.0) == (0, 0)
    # The center has followed the rest pose, so a turn that's outside the
    # deadzone from the OLD center is still inside it from the new one.
    assert all(ctrl.update(1.6 * deadzone, 0.0) == (0, 0) for _ in range(10))


def test_head_controller_speed_is_per_second_not_per_frame():
    # Regression: speed used to be px/frame, so a 15fps camera -- or the idle
    # frame skip halving the processing rate -- moved the cursor at half speed.
    def distance(fps):
        ctrl = gestures._HeadCursorController()
        t, total = 0.0, 0
        for _ in range(fps):  # 1 s settling on center
            t += 1 / fps
            ctrl.update(0.0, 0.0, t)
        for _ in range(2 * fps):  # 2 s of a held turn
            t += 1 / fps
            total += ctrl.update(-12.0, 0.0, t)[0]
        return total

    assert distance(15) == pytest.approx(distance(30), rel=0.1)


def test_head_controller_recenter_makes_the_current_pose_center():
    ctrl = _calibrated_controller()
    ctrl.recenter()
    assert ctrl.offsets is None
    for _ in range(gestures._CALIBRATION_FRAMES + 10):
        ctrl.update(-10.0, 0.0)
    assert abs(ctrl.offsets[0]) < gestures._HEAD_DEADZONE_DEG


def test_one_euro_filter_uses_timestamps_for_irregular_frame_rates():
    # The same step, observed for the same 200 ms at 15 or 30 fps, should be
    # smoothed by about the same amount when the filter knows the real timing.
    def settle(fps):
        f = gestures._OneEuroFilter(freq=30.0, min_cutoff=1.0, beta=0.0)
        t = 0.0
        f.filter(0.0, t)
        for _ in range(fps // 5):
            t += 1 / fps
            out = f.filter(1.0, t)
        return out

    assert settle(15) == pytest.approx(settle(30), abs=0.05)


# -- Small pure helpers ------------------------------------------------------


def test_isotropic_rescales_y_into_x_units():
    (point,) = gestures._isotropic([SimpleNamespace(x=0.2, y=0.5, z=0.1)], 480 / 640)
    assert (point.x, point.y, point.z) == pytest.approx((0.2, 0.375, 0.1))


def test_joystick_rate_is_zero_in_the_deadzone_signed_and_capped():
    assert gestures._joystick_rate(gestures._HAND_JOY_DEADZONE, 100.0) == 0.0
    assert gestures._joystick_rate(0.1, 100.0) > 0 > gestures._joystick_rate(-0.1, 100.0)
    assert gestures._joystick_rate(1.0, 100.0) == pytest.approx(100.0)


def test_pinch_debounce_engages_fast_and_lets_go_slowly():
    pinch = gestures._Pinch()
    assert [pinch.update(True) for _ in range(gestures._DEBOUNCE_FRAMES)][-1] is True
    assert [pinch.update(False) for _ in range(gestures._RELEASE_FRAMES - 1)][-1] is True
    assert pinch.update(False) is False


def test_os_mouse_lets_go_even_while_the_failsafe_would_refuse_it(monkeypatch):
    # Regression: the fail-safe recovery called pyautogui.mouseUp() with the
    # cursor still in the corner -- which the fail-safe refuses, raising
    # again inside the except block and killing the thread with the button
    # stuck down.
    seen = []
    monkeypatch.setattr(gestures.pyautogui, "mouseUp", lambda: seen.append(gestures.pyautogui.FAILSAFE))
    monkeypatch.setattr(gestures.pyautogui, "keyUp", lambda key: seen.append((key, gestures.pyautogui.FAILSAFE)))
    gestures._OsMouse().release()
    gestures._OsMouse().hold_ctrl(False)
    assert seen == [False, ("ctrl", False)]
    assert gestures.pyautogui.FAILSAFE is True


# -- Clicks, drags, right-clicks -------------------------------------------------


def test_quick_pinch_presses_and_releases_once_and_reports_a_click():
    rig = _Rig()
    rig.hand(RELAXED, 3)
    rig.hand(PINCH, 3)
    rig.hand(RELAXED, gestures._RELEASE_FRAMES)
    assert rig.mouse.count("press") == 1
    assert rig.mouse.count("release") == 1
    assert rig.gestures() == [gestures.GESTURE_DRAG_START, gestures.GESTURE_DRAG_END, gestures.GESTURE_CLICK]


def test_a_pinch_needs_the_debounce_frames_before_pressing():
    rig = _Rig()
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES - 1)
    assert rig.mouse.count("press") == 0
    assert rig.controller.drag_state == gestures.DragState.CANDIDATE
    rig.hand(PINCH)
    assert rig.mouse.count("press") == 1
    assert rig.controller.drag_state == gestures.DragState.DRAGGING  # on the very frame of the press


def test_holding_a_pinch_drags_until_it_opens():
    rig = _Rig()
    rig.hand(PINCH, 20)
    assert rig.mouse.count("press") == 1 and rig.mouse.count("release") == 0
    rig.hand(RELAXED, gestures._RELEASE_FRAMES)
    assert rig.mouse.count("release") == 1
    assert gestures.GESTURE_CLICK not in rig.gestures()  # held well past _CLICK_DURATION_S


def test_pinch_event_confidence_is_blended_not_the_raw_handedness_score():
    rig = _Rig()
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    (start,) = rig.gesture_events()
    assert start.gesture == gestures.GESTURE_DRAG_START
    assert start.confidence != 0.9 and 0.0 <= start.confidence <= 1.0
    assert start.hand == "Right"
    assert start.position == (PINCH[8].x, PINCH[8].y)


def test_one_open_frame_mid_drag_does_not_drop_it():
    # Regression: a single landmark frame reading the fingers apart used to
    # mouseUp immediately, dropping whatever was being dragged.
    rig = _Rig()
    rig.hand(PINCH, 10)
    rig.hand(RELAXED, 1)
    rig.hand(PINCH, 10)
    assert rig.mouse.count("press") == 1
    assert rig.mouse.count("release") == 0


def test_a_hand_vanishing_briefly_mid_drag_is_waited_for():
    rig = _Rig()
    rig.hand(PINCH, 10)
    rig.hand(None, gestures._HAND_LOSS_GRACE_FRAMES)
    rig.hand(PINCH, 5)
    assert rig.mouse.count("release") == 0
    rig.hand(None, gestures._HAND_LOSS_GRACE_FRAMES + 1)
    assert rig.mouse.count("release") == 1
    assert rig.gestures()[-1] == gestures.GESTURE_DRAG_END  # the drag's end is reported, not just done
    assert rig.controller.drag_state == gestures.DragState.IDLE


def test_a_fist_never_touches_the_mouse():
    # Regression: in a fist the thumb rests right against the curled index
    # and middle fingertips -- inside the pinch distance -- so making a fist
    # used to mouseDown and start a drag.
    rig = _Rig()
    rig.hand(FIST, 30)
    assert rig.mouse.calls == []


def test_a_held_fist_fires_its_reaction_once():
    rig = _Rig()
    rig.hand(FIST, gestures._GESTURE_REACTION_FRAMES + 10)
    assert [name for name, _ in rig.published if name == "gesture_fist"] == ["gesture_fist"]
    (event,) = rig.gesture_events()
    assert event.gesture == gestures.GESTURE_FIST
    assert event.confidence == pytest.approx(gestures._shape_confidence(0.9, gestures._GESTURE_REACTION_FRAMES, (0.0, 0.0)))


def test_a_finger_gun_fires_the_point_reaction():
    rig = _Rig()
    rig.hand(GUN, gestures._GESTURE_REACTION_FRAMES)
    assert ("gesture_point", {}) in rig.published
    assert rig.gestures() == [gestures.GESTURE_POINT]
    assert rig.mouse.calls == []


def test_right_pinch_right_clicks_once_however_long_it_is_held():
    # Regression: a held right pinch fired another right-click every time
    # the cooldown expired.
    rig = _Rig()
    rig.hand(RIGHT_PINCH, 60)
    assert rig.mouse.count("right_click") == 1
    assert rig.mouse.count("press") == 0
    rig.hand(RELAXED, gestures._RELEASE_FRAMES)
    rig.hand(RIGHT_PINCH, gestures._DEBOUNCE_FRAMES)
    assert rig.mouse.count("right_click") == 2
    assert rig.gestures().count(gestures.GESTURE_RIGHT_CLICK) == 2


def test_two_quick_pinches_press_twice_inside_a_double_click_window():
    # Regression: the old 0.35-0.4 s lockout delayed or swallowed the second
    # pinch, so double-clicking (opening a file, selecting a word) was
    # impossible.
    rig = _Rig()
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    first_press = rig.now
    rig.hand(RELAXED, gestures._RELEASE_FRAMES + 2)
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    assert rig.mouse.count("press") == 2
    assert rig.now - first_press < 0.5  # Windows' default double-click time


# -- Pause -------------------------------------------------------------------------


def test_open_palm_pauses_and_a_pinch_inside_the_pause_does_nothing():
    rig = _Rig()
    rig.hand(OPEN, gestures._PAUSE_DEBOUNCE_FRAMES)
    assert rig.controller.telemetry["paused"] is True
    assert rig.gestures() == [gestures.GESTURE_PAUSE]
    rig.hand(LIGHT_PINCH, 10)  # the thumb brushes a fingertip while the palm stays open
    assert rig.mouse.count("press") == 0
    rig.hand(RELAXED)  # closing the hand resumes
    assert rig.gestures()[-1] == gestures.GESTURE_RESUME
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    assert rig.mouse.count("press") == 1


def test_a_pinch_made_with_the_other_fingers_up_drags_without_pausing():
    # Same "paper" shape as an open palm, but with the thumb on the index
    # it's a pinch -- and must not turn into a pause mid-drag.
    rig = _Rig()
    rig.hand(LIGHT_PINCH, 30)
    assert rig.mouse.count("press") == 1 and rig.mouse.count("release") == 0
    assert gestures.GESTURE_PAUSE not in rig.gestures()


# -- Scroll and zoom -----------------------------------------------------------------


def test_relaxed_open_hands_and_fists_never_scroll():
    # Regression: scrolling used to engage whenever the index and middle
    # fingertips were close -- true of a relaxed hand and a fist alike --
    # and then scrolled by how far the hand sat from mid-frame.
    for pose in (RELAXED, OPEN, FIST):
        rig = _Rig()
        for dy in (-0.2, 0.0, 0.2):
            rig.hand(_shift(pose, dy), 10)
        assert rig.mouse.count("scroll") == 0


def test_two_spread_fingers_do_not_scroll():
    rig = _Rig()
    for dy in (0.0, -0.15):
        rig.hand(_shift(PEACE, dy), 10)
    assert rig.mouse.count("scroll") == 0


def test_scroll_is_a_joystick_anchored_where_it_engages():
    rig = _Rig()
    rig.hand(_shift(SCROLL, 0.05), 10)  # wherever it engages is neutral
    assert rig.mouse.count("scroll") == 0
    rig.hand(_shift(SCROLL, -0.10), 15)  # raised from there -> scroll up
    up = [units for (units,) in rig.mouse.values("scroll")]
    assert up and all(units > 0 for units in up)
    rig.hand(_shift(SCROLL, 0.20), 15)  # lowered past it -> scroll down
    down = [units for (units,) in rig.mouse.values("scroll")][len(up):]
    assert down and all(units < 0 for units in down)
    assert set(rig.gestures()) == {gestures.GESTURE_SCROLL}


def test_zoom_holds_ctrl_and_steps_in_whole_notches():
    rig = _Rig()
    rig.hand(_shift(ZOOM, 0.05), 5)
    assert rig.mouse.values("ctrl") == [(True,)]
    rig.hand(_shift(ZOOM, -0.15), 30)  # raised -> zoom in
    steps = [units for (units,) in rig.mouse.values("scroll")]
    assert steps and all(units > 0 and units % gestures._WHEEL_NOTCH == 0 for units in steps)
    assert gestures.GESTURE_ZOOM in rig.gestures()
    rig.hand(RELAXED, gestures._RELEASE_FRAMES)
    assert rig.mouse.values("ctrl") == [(True,), (False,)]


def test_a_hand_lost_mid_zoom_lets_go_of_ctrl_after_the_grace_frames():
    rig = _Rig()
    rig.hand(ZOOM, 5)
    rig.hand(None, gestures._HAND_LOSS_GRACE_FRAMES)
    assert rig.mouse.values("ctrl") == [(True,)]
    rig.hand(None)
    assert rig.mouse.values("ctrl") == [(True,), (False,)]


# -- Head steering through the controller ------------------------------------------


def test_head_turn_steers_the_cursor_once_calibrated():
    rig = _Rig()
    rig.head(LEVEL, gestures._CALIBRATION_FRAMES)
    assert rig.mouse.count("move") == 0
    rig.head(RIGHT_TURN, 15)
    assert rig.moved_x() > 0


def test_the_cursor_holds_still_while_fingers_close_for_a_click():
    rig = _Rig()
    rig.head(LEVEL, gestures._CALIBRATION_FRAMES)
    rig.head(RIGHT_TURN, 15)
    moves_before = rig.mouse.count("move")
    assert moves_before > 0
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES, head=RIGHT_TURN)  # closing, then the press
    rig.hand(PINCH, 3, head=RIGHT_TURN)  # settling just after the press
    assert rig.mouse.count("move") == moves_before
    rig.hand(PINCH, 10, head=RIGHT_TURN)  # still held = dragging: the head moves it again
    assert rig.mouse.count("move") > moves_before


def test_the_cursor_holds_still_while_scrolling():
    rig = _Rig()
    rig.head(LEVEL, gestures._CALIBRATION_FRAMES)
    rig.hand(SCROLL, 3)
    rig.hand(SCROLL, 15, head=RIGHT_TURN)
    assert rig.mouse.count("move") == 0
    rig.hand(RELAXED, gestures._RELEASE_FRAMES, head=RIGHT_TURN)
    rig.head(RIGHT_TURN, 15)
    assert rig.moved_x() > 0  # the turn itself does steer once scrolling stops


def test_a_brief_face_dropout_keeps_the_calibrated_center():
    # Regression: a single frame without a face reset calibration, so the
    # pose a moment later became "center" and the cursor ignored it.
    rig = _Rig()
    rig.head(LEVEL, gestures._CALIBRATION_FRAMES)
    rig.head(None, 3)
    rig.head(RIGHT_TURN, 10)
    assert rig.moved_x() > 0


def test_a_long_face_absence_recalibrates_on_return():
    rig = _Rig()
    rig.head(LEVEL, gestures._CALIBRATION_FRAMES)
    rig.head(None, gestures._FACE_LOSS_GRACE_FRAMES + 1)
    rig.head(RIGHT_TURN, gestures._CALIBRATION_FRAMES + 10)  # this pose becomes the new center
    assert rig.mouse.count("move") == 0


def test_recenter_makes_the_current_pose_the_center():
    rig = _Rig()
    rig.head(LEVEL, gestures._CALIBRATION_FRAMES)
    rig.controller.recenter()
    rig.head(RIGHT_TURN, gestures._CALIBRATION_FRAMES + 10)
    assert rig.mouse.count("move") == 0


# -- Bus output and telemetry -----------------------------------------------------


def test_every_processed_hand_frame_publishes_hand_frame():
    rig = _Rig()
    rig.hand(OPEN)
    rig.hand(None)
    frames = [payload["frame"] for name, payload in rig.published if name == gestures.HAND_FRAME_EVENT]
    assert [frame.present for frame in frames] == [True, False]
    assert frames[0].shape == "paper"
    assert frames[0].landmarks is OPEN


def test_telemetry_reports_pinch_ratios_and_state():
    rig = _Rig()
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    telemetry = rig.controller.telemetry
    assert telemetry["dragging"] is True
    assert telemetry["engaged"]["left"] is True
    assert telemetry["pinch_ratios"]["left"] < gestures._PINCH_ENGAGE_RATIO


def test_publish_stopped_reports_the_reason():
    rig = _Rig()
    rig.controller._publish_stopped("camera_lost")
    assert rig.published == [(gestures.GESTURE_CONTROL_STOPPED_EVENT, {"reason": "camera_lost"})]


# -- Camera loop -----------------------------------------------------------------------


class _FakeTracker:
    """Stands in for a MediaPipe Hands/FaceMesh session that never finds anything."""

    def __init__(self):
        self.calls = 0
        self.closed = False

    def process(self, rgb):
        self.calls += 1
        return SimpleNamespace(multi_hand_landmarks=None, multi_handedness=None, multi_face_landmarks=None)

    def close(self):
        self.closed = True


class _DeadCamera:
    def __init__(self):
        self.released = False

    def read(self):
        return False, None

    def release(self):
        self.released = True


def test_step_skips_hand_inference_when_idle_but_never_face_tracking():
    # Regression: the idle skip used to skip whole frames, FaceMesh
    # included -- halving head steering whenever no hand was in view, which
    # is most of the time.
    controller = gestures.GestureController(mouse=FakeMouse())
    hands, face_mesh = _FakeTracker(), _FakeTracker()
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    frames = gestures._IDLE_HAND_FRAMES + 20
    for i in range(frames):
        controller._step(frame, hands, face_mesh, 100.0 + i / 30)
    assert face_mesh.calls == frames
    assert gestures._IDLE_HAND_FRAMES < hands.calls < frames


def test_run_without_a_camera_reports_why_and_cleans_up(monkeypatch):
    trackers = []

    def make_tracker():
        trackers.append(_FakeTracker())
        return trackers[-1]

    monkeypatch.setattr(gestures, "_make_hands", make_tracker)
    monkeypatch.setattr(gestures, "_make_face_mesh", make_tracker)
    monkeypatch.setattr(gestures, "open_camera", lambda: None)
    monkeypatch.setattr(gestures, "_CAMERA_RETRY_S", 0.0)
    rig = _Rig()
    rig.controller._run()
    assert (gestures.GESTURE_CONTROL_STOPPED_EVENT, {"reason": "no_camera"}) in rig.published
    assert len(trackers) == 2 and all(tracker.closed for tracker in trackers)


def test_run_stops_with_camera_lost_when_frames_stop_coming(monkeypatch):
    # Regression: a camera that stopped delivering frames left _run spinning
    # a CPU core on failed reads forever.
    camera = _DeadCamera()
    monkeypatch.setattr(gestures, "_make_hands", _FakeTracker)
    monkeypatch.setattr(gestures, "_make_face_mesh", _FakeTracker)
    monkeypatch.setattr(gestures, "open_camera", lambda: camera)
    monkeypatch.setattr(gestures, "_MAX_READ_FAILURES", 3)
    monkeypatch.setattr(gestures, "_READ_RETRY_S", 0.0)
    # M8: it now tries to reconnect first -- keep that window tiny. The dead
    # camera keeps "reopening" but never delivers a frame, which must not
    # restart the window (it used to loop forever).
    monkeypatch.setattr(gestures, "_RECOVERY_WINDOW_S", 0.05)
    monkeypatch.setattr(gestures, "_RECOVERY_RETRY_S", 0.0)
    rig = _Rig()
    rig.controller._run()
    assert camera.released
    assert ("camera_lost", {}) in rig.published
    assert ("camera_recovered", {}) not in rig.published
    assert (gestures.GESTURE_CONTROL_STOPPED_EVENT, {"reason": "camera_lost"}) in rig.published


def test_opening_the_camera_is_retried_while_the_device_frees_up(monkeypatch):
    attempts = iter([None, None, "camera"])
    monkeypatch.setattr(gestures, "open_camera", lambda: next(attempts))
    monkeypatch.setattr(gestures, "_CAMERA_RETRY_S", 0.0)
    assert gestures.GestureController()._open_camera() == "camera"


def test_run_source_catches_failsafeexception_around_the_frame_body():
    # Regression: a FailSafeException from pyautogui (cursor hit a real
    # screen corner) used to be unhandled, killing the whole background
    # thread with a traceback and silently leaving state.gestures.running
    # False. Can't drive a live failsafe in a test, so this pins the source
    # shape instead.
    source = inspect.getsource(gestures.GestureController._run_camera)  # the loop body; _run adds full_speed()
    assert "except pyautogui.FailSafeException" in source
    assert "self._release_all(" in source.split("except pyautogui.FailSafeException")[1]


# -- G002: iris landmarks enabled on the one FaceMesh session -----------------------


def test_face_mesh_enables_refine_landmarks_for_iris():
    source = inspect.getsource(gestures._make_face_mesh)
    assert "refine_landmarks=True" in source
    assert "refine_landmarks=False" not in source


def test_gesture_control_still_owns_exactly_one_facemesh_session():
    # G001/G002: eye/iris perception must never spin up a second FaceMesh
    # session -- pin that the module constructs exactly one, once per run.
    assert inspect.getsource(gestures).count("mp.solutions.face_mesh.FaceMesh(") == 1
    assert inspect.getsource(gestures.GestureController._run_camera).count("_make_face_mesh()") == 1


def test_a_scroll_ends_when_the_two_finger_shape_does():
    # Index and middle tips stay close in a relaxed hand or a fist too -- so
    # dropping the two-finger shape, not just spreading the fingers, must
    # end a scroll.
    for after in (RELAXED, FIST):
        rig = _Rig()
        rig.hand(SCROLL, 5)
        assert rig.controller.telemetry["engaged"]["scroll"] is True
        rig.hand(after, gestures._RELEASE_FRAMES)
        assert rig.controller.telemetry["engaged"]["scroll"] is False
