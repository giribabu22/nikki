"""Camera-based gesture reading for Rock Paper Scissors and Quick Draw --
reuses the same MediaPipe Hands + cv2 pattern as nikki/perception/gestures.py (hand-
gesture mouse control), just classifying a static hand SHAPE per frame
instead of tracking fingertip position for cursor movement.

classify_hand() is pure (a plain function over MediaPipe's 21-point hand
landmark list) so it's unit-testable without a camera; read_gesture()/
watch_for_gesture() are the only camera-touching bits, run inline on
whichever thread calls them (the BrowserWorker worker thread, during a game
turn -- blocking there is fine, exactly like stt.listen() already does for
every other game).
"""
from __future__ import annotations

import time

cv2 = None


def _get_cv2():
    global cv2
    if cv2 is None:
        import cv2 as _cv2
        cv2 = _cv2
    return cv2


# mediapipe loads lazily when a game's tracker is built (see below).

from nikki.perception.camera import open_camera

# (tip, pip) landmark indices per non-thumb finger, MediaPipe's hand model.
# The thumb is deliberately left out -- it doesn't fold the same way the
# other four do, and rock/paper/scissors/gun are already fully distinguished
# by these four alone (0 extended / 4 extended / index+middle / index only).
_FINGERS = {
    "index": (8, 6),
    "middle": (12, 10),
    "ring": (16, 14),
    "pinky": (20, 18),
}

# True while a camera game is actively reading frames -- checked by
# presence.py's ambient scan (via its skip_if gate, wired in ui.py) so a
# background presence check doesn't fight a game for the one webcam.
camera_busy = False


def _dist(a, b) -> float:
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5


def _finger_extended(lm, tip_idx: int, pip_idx: int) -> bool:
    """A finger reads as extended when its tip sits farther from the wrist
    than its own middle knuckle does -- curled fingers fold the tip back
    toward the wrist, extended ones don't. Scale-free (a ratio of two
    distances from the same reference point), same idea gestures.py uses
    for its scale-invariant pinch detection."""
    wrist = lm[0]
    return _dist(lm[tip_idx], wrist) > _dist(lm[pip_idx], wrist)


def classify_hand(lm) -> str | None:
    """rock (fist, 0 fingers extended) / paper (open palm, 4) / scissors
    (index+middle only) / gun (index only, a pointing/finger-gun shape) --
    or None for anything else (a mid-transition frame, a shape that isn't
    one of these four). The four shapes are mutually exclusive by
    construction, so this one classifier serves both games."""
    extended = {name: _finger_extended(lm, tip, pip) for name, (tip, pip) in _FINGERS.items()}
    count = sum(extended.values())
    if count == 0:
        return "rock"
    if count == 4:
        return "paper"
    if extended["index"] and extended["middle"] and not extended["ring"] and not extended["pinky"]:
        return "scissors"
    if extended["index"] and not extended["middle"] and not extended["ring"] and not extended["pinky"]:
        return "gun"
    return None


class _CameraSession:
    """Opens VideoCapture(0) + Hands once and releases both in close(),
    regardless of how the read loop exits -- shared by both capture
    functions below so neither duplicates the setup/teardown."""

    def __init__(self) -> None:
        from nikki.perception.gestures import _mediapipe

        self._hands = _mediapipe().solutions.hands.Hands(
            max_num_hands=1, min_detection_confidence=0.7, min_tracking_confidence=0.7
        )
        self._cam = open_camera()

    def read_shape(self) -> str | None:
        if self._cam is None:
            return None
        ok, frame = self._cam.read()
        if not ok:
            return None
        _cv = _get_cv2()
        frame = _cv.flip(frame, 1)
        rgb = _cv.cvtColor(frame, _cv.COLOR_BGR2RGB)
        result = self._hands.process(rgb)
        if not result.multi_hand_landmarks:
            return None
        return classify_hand(result.multi_hand_landmarks[0].landmark)

    def close(self) -> None:
        if self._cam is not None:
            self._cam.release()
        self._hands.close()


def read_gesture(timeout_s: float = 6.0, stable_frames: int = 4, now_fn=None) -> str | None:
    """Rock Paper Scissors: watches until the SAME shape holds for
    stable_frames consecutive frames (debounced against a noisy single-frame
    misread, same idea as gestures.py's click debounce) or timeout_s
    elapses. Returns the settled shape, or None on timeout."""
    global camera_busy
    from nikki.perception.gestures import mediapipe_installed

    if not mediapipe_installed():  # an optional extra: the caller asks by voice instead
        return None
    now = now_fn or time.monotonic
    session = _CameraSession()
    camera_busy = True
    try:
        deadline = now() + timeout_s
        streak_shape: str | None = None
        streak = 0
        while now() < deadline:
            shape = session.read_shape()
            if shape is not None and shape == streak_shape:
                streak += 1
            else:
                streak_shape, streak = shape, 1 if shape is not None else 0
            if shape is not None and streak >= stable_frames:
                return streak_shape
        return None
    finally:
        session.close()
        camera_busy = False


def watch_for_gesture(max_wait_s: float = 3.0, target: str = "gun", now_fn=None) -> float | None:
    """Quick Draw: watches for `target` to first appear -- a single clean
    frame is enough (timing precision matters more than noise-rejection for
    a reaction-time game) -- and returns the elapsed seconds from the call,
    or None if it never appears within max_wait_s."""
    global camera_busy
    from nikki.perception.gestures import mediapipe_installed

    if not mediapipe_installed():
        return None
    now = now_fn or time.monotonic
    session = _CameraSession()
    camera_busy = True
    try:
        start = now()
        deadline = start + max_wait_s
        while now() < deadline:
            if session.read_shape() == target:
                return now() - start
        return None
    finally:
        session.close()
        camera_busy = False
