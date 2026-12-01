"""Dev utility: `python -m nikki.perception.camera_probe` -- opens each camera index in
turn and shows a live preview window labeled with its index, so you can see
which index is actually your external webcam (vs. the laptop's built-in one)
before setting NIKKI_CAMERA_INDEX in .env. Not imported by the app itself.

Tries both OpenCV's default backend and CAP_DSHOW per index -- on Windows,
external USB webcams sometimes only enumerate correctly under DirectShow
even when the default (MSMF) backend silently opens the wrong device (or
opens successfully but never delivers a real frame) at that same index.
"""
from __future__ import annotations

import sys

import cv2

_MAX_INDEX = 5  # probe 0..5; more than almost anyone will ever have plugged in
_PREVIEW_SECONDS = 4  # per index, per backend -- long enough to glance and compare


def _try_open(index: int, backend, backend_name: str) -> None:
    cam = cv2.VideoCapture(index, backend) if backend is not None else cv2.VideoCapture(index)
    if not cam.isOpened():
        print(f"  index {index} ({backend_name}): could not open")
        cam.release()
        return
    ok, frame = cam.read()
    if not ok or frame is None:
        print(f"  index {index} ({backend_name}): opened but no frame -- likely not a real camera here")
        cam.release()
        return
    h, w = frame.shape[:2]
    print(f"  index {index} ({backend_name}): OK, {w}x{h} -- showing preview, press any key or wait to move on")
    window = f"Camera index {index} ({backend_name}) -- press any key for next"
    deadline_frames = _PREVIEW_SECONDS * 30
    for _ in range(deadline_frames):
        ok, frame = cam.read()
        if not ok:
            break
        cv2.putText(
            frame, f"index={index} backend={backend_name}", (10, 25),
            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2,
        )
        cv2.imshow(window, frame)
        if cv2.waitKey(33) != -1:
            break
    cam.release()
    cv2.destroyWindow(window)


def main() -> None:
    print(f"Probing camera indices 0..{_MAX_INDEX} (default backend, then DSHOW on Windows).")
    print("A window pops up for each one that actually opens -- look at it to tell built-in vs. external apart.\n")
    for index in range(_MAX_INDEX + 1):
        _try_open(index, None, "default")
        if sys.platform == "win32":
            _try_open(index, cv2.CAP_DSHOW, "dshow")
    print("\nDone. Set NIKKI_CAMERA_INDEX in .env to whichever index showed your external webcam's view.")


if __name__ == "__main__":
    main()
