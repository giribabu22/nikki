"""One place to open the configured camera (NIKKI_CAMERA_INDEX,
NIKKI_CAMERA_BACKEND) -- face_auth.py, presence.py, gestures.py, and
vision_games.py all open a camera and should all respect the same settings
instead of each hardcoding cv2.VideoCapture(0)."""
from __future__ import annotations

import os
import sys
import threading
from contextlib import contextmanager

os.environ.setdefault("OPENCV_LOG_LEVEL", "OFF")
os.environ.setdefault("OPENCV_VIDEOIO_DEBUG", "0")

from typing import Any

from nikki.core import debug_log
from nikki.core.config import CAMERA_BACKEND, CAMERA_FPS, CAMERA_HEIGHT, CAMERA_INDEX, CAMERA_WIDTH


class _LazyCV2:
    """Proxy that defers importing cv2 until first used.
    Avoids ~340 ms dependency import on the main thread during startup."""

    def __init__(self) -> None:
        self.__dict__["_real"] = None

    def _load(self):
        real = self.__dict__["_real"]
        if real is None:
            import cv2 as real_cv
            self.__dict__["_real"] = real_cv
            return real_cv
        return real

    def __getattr__(self, name: str):
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value: Any):
        setattr(self._load(), name, value)


cv2: Any = _LazyCV2()

_BACKENDS = {"dshow": 700, "msmf": 1400, "any": 0}


def open_camera(target_index: int | None = None, backend: str | None = None) -> Any | None:
    """Open camera on target_index or configured index, with robust backend fallback."""
    chosen_backend_name = (backend or CAMERA_BACKEND).strip().lower()
    backends_to_try = []
    if sys.platform == "win32":
        if chosen_backend_name in _BACKENDS:
            backends_to_try.append(_BACKENDS[chosen_backend_name])
        for b_name, b_val in [("dshow", cv2.CAP_DSHOW), ("msmf", cv2.CAP_MSMF), ("any", cv2.CAP_ANY)]:
            if b_val not in backends_to_try:
                backends_to_try.append(b_val)
    else:
        backends_to_try.append(cv2.CAP_ANY)

    start_index = CAMERA_INDEX if target_index is None else target_index
    indices_to_try = [start_index]
    for i in range(0, 5):
        if i not in indices_to_try:
            indices_to_try.append(i)

    debug_log.log("camera", action="probing", indices=indices_to_try)

    for b in backends_to_try:
        for index in indices_to_try:
            cam = None
            try:
                cam = cv2.VideoCapture(index, b) if b is not None else cv2.VideoCapture(index)
                if cam and cam.isOpened():
                    debug_log.log("camera", action="opened", index=index, backend=str(b))
                    cam.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
                    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
                    cam.set(cv2.CAP_PROP_FPS, CAMERA_FPS)
                    return cam
            except Exception:
                pass
            if cam:
                cam.release()

    debug_log.log("camera", action="failed_all_indices")
    return None


def list_available_cameras(max_index: int = 2) -> list[dict]:
    """Scan and list available cameras on system with resolution and working backend."""
    found = []
    backends = [("dshow", cv2.CAP_DSHOW), ("msmf", cv2.CAP_MSMF)] if sys.platform == "win32" else [("any", cv2.CAP_ANY)]
    for i in range(max_index + 1):
        idx_found = False
        for b_name, b_val in backends:
            cam = None
            try:
                cam = cv2.VideoCapture(i, b_val)
                if cam and cam.isOpened():
                    ok, frame = cam.read()
                    if ok and frame is not None and frame.size > 0:
                        h, w = frame.shape[:2]
                        found.append({
                            "index": i,
                            "name": f"Camera {i} ({w}x{h})",
                            "backend": b_name,
                            "width": w,
                            "height": h,
                        })
                        idx_found = True
                        break
            except Exception:
                pass
            finally:
                if cam:
                    cam.release()
        if not idx_found and i >= 1 and not found:
            break
    return found


def grab_test_frame(index: int = 0, backend_name: str | None = None) -> tuple[bool, object | None]:
    """Capture a single frame from the specified camera index for previewing."""
    with camera_turn(timeout=2.0) as free:
        if not free:
            return False, None
        cam = open_camera(target_index=index, backend=backend_name)
        if cam is None:
            return False, None
        try:
            ok, frame = cam.read()
            return ok, frame if ok else None
        finally:
            cam.release()


# One user of the camera at a time inside Nikki. The presence scan peeks every
# minute; if the face check opened the camera during a peek, the configured
# index was busy and open_camera() moved on to the next one -- on many
# laptops the infrared Windows Hello camera, where no face ever matches.
_CAMERA_LOCK = threading.Lock()


@contextmanager
def camera_turn(timeout: float = 5.0):
    """Wait (up to `timeout`) for the camera to be free inside Nikki; yields
    whether it was. Hold it around open_camera() ... release()."""
    got = _CAMERA_LOCK.acquire(timeout=timeout)
    try:
        yield got
    finally:
        if got:
            _CAMERA_LOCK.release()
