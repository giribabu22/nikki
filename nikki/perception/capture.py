"""Unified fast screen/window capture with WGC / DXcam -> mss -> PIL.ImageGrab fallback.

Used by proactive vision and desktop observation tools so screen capture
avoids slow legacy GDI paths whenever faster GPU/desktop-duplication backends
are available, while degrading gracefully on headless/restricted systems.
"""
from __future__ import annotations

import importlib
import io
import sys
import threading
from typing import Any

from PIL import Image, ImageGrab

from nikki.core import debug_log
from nikki.perception import win32_windows

_DXCAM_LOCK = threading.Lock()
_dxcam_camera: Any = None
_dxcam_failed = False


def _valid_rect(rect: tuple[int, int, int, int] | None) -> tuple[int, int, int, int] | None:
    if rect is None or len(rect) != 4:
        return None
    left, top, right, bottom = (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    if right <= left or bottom <= top:
        return None
    return (left, top, right, bottom)


def _resolve_rect(
    hwnd: int | None = None,
    rect: tuple[int, int, int, int] | None = None,
) -> tuple[bool, tuple[int, int, int, int] | None]:
    """Resolve target rect. Returns (valid, rect_or_none)."""
    if rect is not None:
        clean = _valid_rect(rect)
        return (clean is not None, clean)
    if hwnd is not None:
        try:
            win_rect = win32_windows.visible_rect(int(hwnd))
        except Exception:
            win_rect = None
        if win_rect is not None:
            clean = _valid_rect(win_rect)
            return (clean is not None, clean)
    return (True, None)


def _grab_wgc(
    hwnd: int | None = None,
    rect: tuple[int, int, int, int] | None = None,
) -> Image.Image | None:
    """Try Windows Graphics Capture via `windows_capture` if installed."""
    if sys.platform != "win32" and "windows_capture" not in sys.modules:
        return None
    try:
        wc_mod = sys.modules.get("windows_capture") or importlib.import_module("windows_capture")
    except ImportError:
        return None

    WindowsCapture = getattr(wc_mod, "WindowsCapture", None)
    if WindowsCapture is None:
        return None

    try:
        window_name = None
        if hwnd is not None:
            info = win32_windows.window_info(int(hwnd))
            if info and info.title:
                window_name = info.title

        captured: dict[str, Image.Image | None] = {"img": None}
        done = threading.Event()
        kwargs: dict[str, Any] = {"cursor_capture": False, "draw_border": False}
        if window_name:
            kwargs["window_name"] = window_name

        capture_session = WindowsCapture(**kwargs)

        @capture_session.event
        def on_frame_arrived(frame: Any, capture_control: Any) -> None:
            try:
                buf = getattr(frame, "frame_buffer", None)
                if buf is not None:
                    # BGRA -> RGB PIL Image
                    h, w = buf.shape[:2]
                    img = Image.frombytes("RGB", (w, h), buf[:, :, [2, 1, 0]].tobytes())
                    if rect is not None and not window_name:
                        img = img.crop(rect)
                    captured["img"] = img
            finally:
                try:
                    capture_control.stop()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("perception.capture:98", _nikki_exc)
                done.set()

        @capture_session.event
        def on_closed() -> None:
            done.set()

        start_fn = getattr(capture_session, "start_free_threaded", None) or getattr(capture_session, "start", None)
        if start_fn is None:
            return None
        start_fn()
        done.wait(timeout=1.0)
        return captured["img"]
    except Exception as exc:
        debug_log.log("vision", action="capture_wgc", error=type(exc).__name__)
        return None


def _get_dxcam_camera() -> Any:
    global _dxcam_camera, _dxcam_failed
    if _dxcam_failed:
        return None
    if _dxcam_camera is not None:
        return _dxcam_camera
    with _DXCAM_LOCK:
        if _dxcam_failed:
            return None
        if _dxcam_camera is not None:
            return _dxcam_camera
        try:
            dxcam_mod = sys.modules.get("dxcam") or importlib.import_module("dxcam")
        except ImportError:
            return None
        try:
            _dxcam_camera = dxcam_mod.create(output_color="RGB")
            return _dxcam_camera
        except Exception as exc:
            _dxcam_failed = True
            debug_log.log("vision", action="dxcam_init", error=type(exc).__name__)
            return None


def _grab_dxcam(rect: tuple[int, int, int, int] | None = None) -> Image.Image | None:
    """Try DXGI Desktop Duplication via `dxcam` if installed."""
    if sys.platform != "win32" and "dxcam" not in sys.modules:
        return None
    cam = _get_dxcam_camera()
    if cam is None:
        return None
    try:
        frame = cam.grab(region=rect) if rect is not None else cam.grab()
        if frame is None:
            return None
        img = Image.fromarray(frame)
        return img if img.mode == "RGB" else img.convert("RGB")
    except Exception as exc:
        debug_log.log("vision", action="capture_dxcam", error=type(exc).__name__)
        return None


def _grab_mss(rect: tuple[int, int, int, int] | None = None) -> Image.Image | None:
    """Fast cross-platform capture via `mss` if installed."""
    try:
        mss_mod = sys.modules.get("mss") or importlib.import_module("mss")
    except ImportError:
        return None
    try:
        mss_cls = mss_mod.MSS if hasattr(mss_mod, "MSS") else mss_mod.mss
        with mss_cls() as sct:
            if rect is not None:
                left, top, right, bottom = rect
                monitor = {
                    "left": left,
                    "top": top,
                    "width": right - left,
                    "height": bottom - top,
                }
            else:
                monitors = getattr(sct, "monitors", [])
                if len(monitors) > 1:
                    monitor = monitors[1]
                elif monitors:
                    monitor = monitors[0]
                else:
                    return None
            shot = sct.grab(monitor)
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    except Exception as exc:
        debug_log.log("vision", action="capture_mss", error=type(exc).__name__)
        return None


def _grab_pil(
    rect: tuple[int, int, int, int] | None = None,
    *,
    image_grab: Any = None,
) -> Image.Image | None:
    """Last-resort fallback via PIL.ImageGrab."""
    grabber = image_grab if image_grab is not None else ImageGrab
    try:
        if rect is not None:
            try:
                return grabber.grab(bbox=rect, all_screens=True)
            except TypeError:
                return grabber.grab(bbox=rect)
        return grabber.grab()
    except Exception as exc:
        debug_log.log("vision", action="capture_pil", error=type(exc).__name__)
        return None


def encode_jpeg(
    image: Image.Image,
    *,
    max_dim: int = 1280,
    quality: int = 80,
) -> bytes:
    """Encode a PIL Image as RGB JPEG, downscaling if larger than `max_dim`."""
    work = image.convert("RGB")
    if max_dim and max_dim > 0:
        work.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def capture_image(
    hwnd: int | None = None,
    rect: tuple[int, int, int, int] | None = None,
    *,
    image_grab: Any = None,
    prefer_pil: bool = False,
) -> Image.Image | None:
    """Capture a window (`hwnd`), bounding `rect`, or primary screen as a PIL Image.

    Backend priority: WGC (`windows_capture`) -> DXcam (`dxcam`) -> `mss` -> `PIL.ImageGrab`.
    """
    ok, target_rect = _resolve_rect(hwnd=hwnd, rect=rect)
    if not ok:
        return None

    if prefer_pil:
        return _grab_pil(target_rect, image_grab=image_grab)

    for fn in (
        lambda: _grab_wgc(hwnd=hwnd, rect=target_rect),
        lambda: _grab_dxcam(target_rect),
        lambda: _grab_mss(target_rect),
        lambda: _grab_pil(target_rect, image_grab=image_grab),
    ):
        img = fn()
        if img is not None:
            return img
    return None


def capture_region(
    hwnd: int | None = None,
    max_dim: int = 1280,
    *,
    rect: tuple[int, int, int, int] | None = None,
    quality: int = 80,
    image_grab: Any = None,
    prefer_pil: bool = False,
) -> bytes:
    """Capture a window or screen region and return JPEG bytes (or b"" on failure)."""
    image = capture_image(
        hwnd=hwnd,
        rect=rect,
        image_grab=image_grab,
        prefer_pil=prefer_pil,
    )
    if image is None:
        return b""
    try:
        return encode_jpeg(image, max_dim=max_dim, quality=quality)
    except Exception as exc:
        debug_log.log("vision", action="encode_jpeg", error=type(exc).__name__)
        return b""


def available_backends() -> list[str]:
    """Return installed/importable screen capture backend names in priority order."""
    found: list[str] = []
    for mod_name, label in (
        ("windows_capture", "wgc"),
        ("dxcam", "dxcam"),
        ("mss", "mss"),
    ):
        try:
            if mod_name in sys.modules or importlib.util.find_spec(mod_name) is not None:
                found.append(label)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("perception.capture:291", _nikki_exc)
    found.append("pil")
    return found
