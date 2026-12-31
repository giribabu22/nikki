"""Ambient room-presence detection: a low-frequency, *face-detection-only*
scan of the camera to notice whether anyone is in the room, so the pet can
react when you come back after being away.

Privacy design (important):
  - Detection only. The frames are never stored, saved, uploaded, or even
    shown -- the moment a face is (or isn't) found, the frame is gone.
  - It reuses the same face-detection approach as face_auth (OpenCV Haar
    cascade) but never loads the recognition model and never reads the
    enrolled identity files.
  - It's opt-in: the default is OFF unless NIKKI_PRESENCE_SCAN=true is set
    in .env, because an ambient camera polling loop is the kind of thing a
    pet should ask for, not sneak in. The scan interval is deliberately
    slow (60s) so the camera LED doesn't blink constantly when it is on.
  - While a face scan runs it only reads a few frames every N seconds and
    releases the camera immediately after, so it never fights gesture
    control or the face gate for the camera for long.

Reaction: the UI polls presence() on its own schedule and greets you when
you appear after the room was empty for a while -- see ui.py.
"""
from __future__ import annotations

import os
import threading

from nikki.perception.camera import camera_turn, list_available_cameras, open_camera

_SCAN_INTERVAL_S = 60.0
_SCAN_FRAMES = 5


def enabled() -> bool:
    return os.getenv("NIKKI_PRESENCE_SCAN", "false").strip().lower() == "true"


def _detect_face_once(gestures=None) -> bool:
    """Read a few camera frames and return whether a face was seen in any
    of them. Best-effort: any camera/OpenCV problem returns False rather
    than raising into the polling loop.

    gestures: the app's GestureController (nikki/perception/gestures.py), or None.
    When it's actively running, this borrows its already-open camera's
    latest frame (GestureController.latest_frame()) and runs face detection
    on that, instead of opening a second cv2.VideoCapture on the same
    device -- most webcam drivers don't support two concurrent readers
    cleanly, which used to mean this scan skipped entirely for as long as
    gesture control was on (see bubble.py's PresenceMonitor construction). If
    gesture control hasn't produced a cached frame yet, this cycle just
    reports no-face-seen rather than falling through to opening a second
    camera handle -- the next 60s scan will very likely have one."""
    try:
        import cv2
    except ImportError:
        return False
    if gestures is not None and gestures.running:
        frame = gestures.latest_frame()
        if frame is None:
            return False
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5, minSize=(80, 80))
        return len(faces) > 0

    cams = list_available_cameras()
    if not cams:
        return False

    with camera_turn(timeout=0.5) as free:
        if not free:
            return False
        preferred = cams[0]
        cam = open_camera(target_index=preferred.get("index"), backend=preferred.get("backend"))
        if cam is None:
            return False
        try:
            if not cam.isOpened():
                return False
            cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            seen = False
            for _ in range(_SCAN_FRAMES):
                ok, frame = cam.read()
                if not ok:
                    break
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                faces = cascade.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5, minSize=(80, 80))
                if len(faces) > 0:
                    seen = True
                    break
            return seen
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("perception.presence:91", _nikki_exc)
            return False
        finally:
            try:
                cam.release()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("perception.presence:96", _nikki_exc)


class PresenceMonitor:
    """Background thread that periodically peeks at the camera (detection
    only) and exposes a `present` boolean. Call start() from the UI.

    `skip_if` is a zero-arg callable that, when truthy, makes the current
    scan skip without touching the camera -- used so the pet never grabs
    the camera while gesture control is already using it."""

    def __init__(self, detector=_detect_face_once, skip_if=None) -> None:
        self._detector = detector
        self._skip_if = skip_if or (lambda: False)
        self._present = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def present(self) -> bool:
        with self._lock:
            return self._present

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=3)
        self._thread = None
        with self._lock:
            self._present = False

    def _run(self) -> None:
        while not self._stop.wait(_SCAN_INTERVAL_S):
            if self._skip_if():
                continue
            seen = self._detector()
            with self._lock:
                self._present = seen
