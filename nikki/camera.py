"""One place to open the configured camera (NIKKI_CAMERA_INDEX,
NIKKI_CAMERA_BACKEND) -- face_auth.py, presence.py, gestures.py, and
vision_games.py all open a camera and should all respect the same settings
instead of each hardcoding cv2.VideoCapture(0)."""
from __future__ import annotations

import sys

import cv2

from .config import CAMERA_BACKEND, CAMERA_INDEX

_BACKENDS = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "any": cv2.CAP_ANY}


def open_camera() -> cv2.VideoCapture:
    configured_backend = _BACKENDS.get(CAMERA_BACKEND)
    cam = None

    # Determine the order of camera indices to try
    indices_to_try = []
    # Always try index 0 first, as it's often the default laptop camera
    indices_to_try.append(0)
    # If CAMERA_INDEX is different from 0, add it as the next priority
    if CAMERA_INDEX != 0:
        indices_to_try.append(CAMERA_INDEX)
    # Add other common indices, avoiding duplicates
    for i in range(1, 5): # Try up to index 4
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
            return cam
        else:
            print(f"Failed to open camera at index {index}.")
            if cam: # Release the camera if it failed to open but was initialized
                cam.release()

    # If no camera could be opened, return a default (likely failed) VideoCapture object
    print("No camera could be opened from available indices after all attempts.")
    return cv2.VideoCapture(-1) # Return a clearly failed VideoCapture object
