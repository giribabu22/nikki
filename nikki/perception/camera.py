"""One place to open the configured camera (NIKKI_CAMERA_INDEX,
NIKKI_CAMERA_BACKEND) -- face_auth.py, presence.py, gestures.py, and
vision_games.py all open a camera and should all respect the same settings
instead of each hardcoding cv2.VideoCapture(0)."""
from __future__ import annotations

import sys
import threading
from contextlib import contextmanager

import cv2

from nikki.core.config import CAMERA_BACKEND, CAMERA_FPS, CAMERA_HEIGHT, CAMERA_INDEX, CAMERA_WIDTH

_BACKENDS = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "any": cv2.CAP_ANY}


def open_camera() -> cv2.VideoCapture | None:
    configured_backend = _BACKENDS.get(CAMERA_BACKEND)
    cam = None

    # The configured index first -- trying 0 first meant NIKKI_CAMERA_INDEX
    # was silently ignored whenever index 0 opened at all (often the built-in
    # or an IR camera, not the webcam the user pointed it at) -- then the
    # other common indices as a fallback, avoiding duplicates.
    indices_to_try = [CAMERA_INDEX]
    for i in range(0, 5):  # Try up to index 4
        if i not in indices_to_try:
            indices_to_try.append(i)

    print(f"Attempting to open camera with priority order: {indices_to_try}")

    for index in indices_to_try:
        print(f"Trying camera index {index}...")
        cam = None
        if configured_backend is not None and sys.platform == "win32":
            cam = cv2.VideoCapture(index, configured_backend)
        else:
            cam = cv2.VideoCapture(index)

        if cam and cam.isOpened():
            print(f"Successfully opened camera at index {index}.")
            # A request, not a guarantee -- cv2 falls back to the closest
            # mode the driver actually supports if it can't do this exactly.
            cam.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
            cam.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
            cam.set(cv2.CAP_PROP_FPS, CAMERA_FPS)
            return cam
        else:
            print(f"Failed to open camera at index {index}.")
            if cam: # Release the camera if it failed to open but was initialized
                cam.release()

    # No camera could be opened from any index -- return None rather than a
    # guaranteed-invalid VideoCapture(-1), so callers can tell "no camera"
    # apart from "camera opened" instead of spinning on cam.read() forever.
    print("No camera could be opened from available indices after all attempts.")
    return None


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
