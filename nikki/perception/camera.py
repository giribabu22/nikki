"""One place to open the configured camera (NIKKI_CAMERA_INDEX,
NIKKI_CAMERA_BACKEND) -- face_auth.py, presence.py, gestures.py, and
vision_games.py all open a camera and should all respect the same settings
instead of each hardcoding cv2.VideoCapture(0)."""
from __future__ import annotations

import os
import sys
import threading
import time
from contextlib import contextmanager

os.environ.setdefault("OPENCV_LOG_LEVEL", "OFF")
os.environ.setdefault("OPENCV_VIDEOIO_DEBUG", "0")

from typing import Any

from nikki.core import debug_log, permissions
from nikki.core.config import CAMERA_BACKEND, CAMERA_FPS, CAMERA_HEIGHT, CAMERA_INDEX, CAMERA_WIDTH


_MISSING = object()


class _LazyCV2:
    """Proxy that defers importing cv2 until first used.
    Avoids ~340 ms dependency import on the main thread during startup."""

    def __init__(self) -> None:
        self.__dict__["_real"] = None

    def _load(self):
        real = self.__dict__["_real"]
        if real is None:
            from nikki.core import packs

            packs.activate()
            import cv2 as real_cv
            self.__dict__["_real"] = real_cv
            return real_cv
        return real

    def __getattr__(self, name: str):
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value: Any):
        real = self._load()
        originals = self.__dict__.setdefault("_originals", {})
        if name not in originals:
            originals[name] = getattr(real, name, _MISSING)
        setattr(real, name, value)

    def __delattr__(self, name: str):
        real = self._load()
        original = self.__dict__.setdefault("_originals", {}).pop(name, _MISSING)
        if original is _MISSING:
            delattr(real, name)
        else:
            setattr(real, name, original)


cv2: Any = _LazyCV2()

_BACKENDS = {"dshow": 700, "msmf": 1400, "any": 0}
DEFAULT_CAMERA_CACHE_TTL_S = 60.0
_CACHE_LOCK = threading.Lock()
_PROBE_LOCK = threading.Lock()
_CAMERA_CACHE: dict[str, Any] = {
    "ts": 0.0,
    "max_index": -1,
    "cameras": None,
    "gen": 0,
}


def clear_camera_cache() -> None:
    """Invalidate cached camera discovery results."""
    with _CACHE_LOCK:
        _CAMERA_CACHE["ts"] = 0.0
        _CAMERA_CACHE["max_index"] = -1
        _CAMERA_CACHE["cameras"] = None
        _CAMERA_CACHE["gen"] += 1


def _safe_release(cam: Any) -> None:
    if cam is None:
        return
    try:
        cam.release()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.camera:90", _nikki_exc)


def _cached_cameras_locked(max_index: int, ttl_s: float) -> list[dict] | None:
    cached = _CAMERA_CACHE["cameras"]
    if cached is None or ttl_s <= 0:
        return None
    if _CAMERA_CACHE["max_index"] < max_index:
        return None
    if (time.monotonic() - _CAMERA_CACHE["ts"]) >= ttl_s:
        return None
    return [dict(c) for c in cached if c["index"] <= max_index]


def use(index: int | None = None, backend: str | None = None) -> None:
    global CAMERA_INDEX, CAMERA_BACKEND
    if index is not None:
        CAMERA_INDEX = int(index)
    if backend is not None:
        CAMERA_BACKEND = backend.strip().lower()


def open_camera(target_index: int | None = None, backend: str | None = None) -> Any | None:
    """Open camera on target_index or configured index, with robust backend fallback."""
    if not permissions.is_granted("camera_access"):
        debug_log.log("camera", action="blocked", reason="camera_access_denied")
        return None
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
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("perception.camera:148", _nikki_exc)
            _safe_release(cam)

    debug_log.log("camera", action="failed_all_indices")
    return None


def _probe_available_cameras(max_index: int) -> list[dict]:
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
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("perception.camera:178", _nikki_exc)
            finally:
                _safe_release(cam)
        if not idx_found and i >= 1 and not found:
            break
    return found


def list_available_cameras(
    max_index: int = 2,
    *,
    refresh: bool = False,
    ttl_s: float = DEFAULT_CAMERA_CACHE_TTL_S,
) -> list[dict]:
    """Scan and list available cameras on system with resolution and working backend.

    Results are cached in a thread-safe TTL cache (default 60s) to avoid repeated
    OpenCV probing across Hub and presence checks. Pass ``refresh=True`` or call
    ``clear_camera_cache()`` to force a fresh probe.
    """
    if not permissions.is_granted("camera_access"):
        return []
    if not refresh:
        with _CACHE_LOCK:
            cached = _cached_cameras_locked(max_index, ttl_s)
        if cached is not None:
            return cached
    with _PROBE_LOCK:
        if not refresh:
            with _CACHE_LOCK:
                cached = _cached_cameras_locked(max_index, ttl_s)
            if cached is not None:
                return cached
        with _CACHE_LOCK:
            gen = _CAMERA_CACHE["gen"]
        found = _probe_available_cameras(max_index)
        with _CACHE_LOCK:
            if _CAMERA_CACHE["gen"] == gen:
                _CAMERA_CACHE["ts"] = time.monotonic()
                _CAMERA_CACHE["max_index"] = max_index
                _CAMERA_CACHE["cameras"] = [dict(c) for c in found]
        return [dict(c) for c in found]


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
