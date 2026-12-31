"""Seeing your screen.

On request ("look at my screen", "what is this error?", "help me with this
code"): one picture of the window you are working in -- the topmost window
that isn't Nikki's own, so her bubble and the chat bar never get in the way,
and other windows (chats, mail) stay out of it -- goes to the vision model
with what you asked and the last few turns of the conversation, and she
answers in a sentence or two (commands' VISION_ANALYZE_SCREEN intent).

Privacy: the picture leaves your machine (it goes to the configured cloud
model), is never saved to disk, and is only taken when you ask. The
unprompted monitor below -- which looks every few seconds and comments
when something changed -- is OFF unless NIKKI_PROACTIVE_VISION=true, like
every other sensing feature here, and its remarks go through the same
speak-or-not arbiter as any ambient line (quiet in meetings, fullscreen,
focus, while you type).
"""
from __future__ import annotations

import os
import threading
import time

from PIL import Image, ImageGrab

from nikki.ai import llm
from nikki.core import debug_log, permissions
from nikki.perception import capture

_ORIG_IMAGEGRAB_GRAB = ImageGrab.grab

_ENV = "NIKKI_PROACTIVE_VISION"
_COOLDOWN_S = 300.0
_POLL_INTERVAL_S = 15.0
_MAX_DIM = (1280, 1280)
_MIN_WINDOW_PX = (200, 120)
_CHANGE_BITS = 6

_ASK_PROMPT = (
    "The user said: \"{question}\". This is a picture of the window they're working in. "
    "Answer what they asked, using what you see -- name the actual error, file, line or setting. "
    "If it's code, say in plain words what's wrong and what to change; never read code aloud."
)
_PROACTIVE_PROMPT = (
    "This is the window the user is working in. If there is an obvious error, a failed build, or something "
    "you can clearly help with, say so in one short, friendly sentence. Otherwise answer exactly NO_ACTION."
)


def enabled() -> bool:
    """The unprompted monitor: off unless NIKKI_PROACTIVE_VISION=true. Asking
    her to look at your screen works either way."""
    return os.getenv(_ENV, "false").strip().lower() == "true"


def _list_visible_windows(win32_windows_mod) -> list:
    try:
        return list(win32_windows_mod.list_windows(include_minimized=False, strict=True))
    except TypeError:
        return list(win32_windows_mod.list_windows(include_minimized=False))


def _work_window_rect() -> tuple[int, int, int, int] | None:
    """The window you're working in: the topmost visible window that isn't
    Nikki's and is big enough to be real work. None off Windows or when
    there isn't one or the topmost work window is protected."""
    try:
        from nikki.agent import window_guard
        from nikki.perception import win32_windows
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.proactive_vision:70", _nikki_exc)
        return None
    try:
        for info in _list_visible_windows(win32_windows):
            if getattr(info, "minimized", False) or win32_windows._cloaked(info.hwnd):
                continue
            rect = win32_windows.visible_rect(info.hwnd)
            if not rect:
                continue
            left, top, right, bottom = rect
            if right - left >= _MIN_WINDOW_PX[0] and bottom - top >= _MIN_WINDOW_PX[1]:
                if window_guard.classify_window(info, block_private=True).blocked:
                    return None
                return rect
    except Exception as exc:
        debug_log.log("vision", action="find_window", error=type(exc).__name__)
    return None


def _protected_visible() -> bool:
    """Fail-closed check: True if the foreground window or ANY visible,
    non-minimized, non-cloaked window on any monitor is protected, or if
    inspection/enumeration fails."""
    if _blocked_foreground():
        return True
    try:
        from nikki.agent import window_guard
        from nikki.perception import win32_windows

        for info in _list_visible_windows(win32_windows):
            if getattr(info, "minimized", False):
                continue
            if win32_windows._cloaked(info.hwnd):
                continue
            if window_guard.classify_window(info, block_private=True).blocked:
                return True
        return False
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.proactive_vision:107", _nikki_exc)
        return True


def _grab() -> Image.Image | None:
    if _protected_visible():
        return None
    rect = _work_window_rect()
    if rect is None:
        return None
    if _protected_visible():
        return None
    prefer_pil = ImageGrab.grab is not _ORIG_IMAGEGRAB_GRAB
    return capture.capture_image(rect=rect, image_grab=ImageGrab, prefer_pil=prefer_pil)


def _jpeg(image: Image.Image, quality: int = 80) -> bytes:
    return capture.encode_jpeg(image, max_dim=_MAX_DIM[0], quality=quality)


def _blocked_foreground() -> bool:
    try:
        from nikki.agent import window_guard

        status = window_guard.inspect_foreground(block_private=True)
        return bool(status.blocked)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.proactive_vision:133", _nikki_exc)
        return True


def capture_via_rust(max_edge: int = 1280) -> tuple[bytes, dict] | None:
    """Fast `PrintWindow`-only capture via `nikki-ctl` when `native` backend is opted in.

    Returns `(image_bytes, meta)` with `dhash`, `unchanged`, `dirty_regions`, `encoding`,
    and `guard_mode`, or `None` if native backend is not active or capture refused.
    """
    try:
        from pathlib import Path
        from nikki.agent import drivers
        from nikki.agent.drivers.rust_ctl import _cleanup_shot_file, default_shot_dir

        if not drivers.native_selected():
            return None
        drv = drivers.get_driver()
        shot_dir = default_shot_dir()
        meta = drv.screenshot("", mode="auto_file", out_dir=str(shot_dir), max_edge=int(max_edge))
        shot_path = str(meta.get("path") or "")
        if not shot_path:
            return None
        try:
            data = Path(shot_path).read_bytes()
        finally:
            _cleanup_shot_file(shot_path)
        return (data, meta) if data else None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.proactive_vision:161", _nikki_exc)
        return None


def capture_screen_jpeg() -> bytes:
    """A JPEG of the window you're working in, or b"" when no safe window
    could be found or captured."""
    if not permissions.is_granted("screen_inspection"):
        return b""
    if _protected_visible():
        return b""
    image = _grab()
    return _jpeg(image) if image is not None else b""


def analyze_screen(question: str, history: list[dict] | None = None, jpeg: bytes | None = None, timeout: float = 20.0) -> str | None:
    """What she says about your screen in answer to `question`.

    1. Inspects screen structure (active window, open tabs, terminal output, controls).
    2. If a vision model is available and configured, queries it with JPEG screenshot.
    3. If vision returns None or model is text-only (e.g. local llama3.2), falls back
       to querying the text LLM with the structured screen context.
    4. If the LLM is unreachable, falls back to a deterministic spoken summary.
    """
    if not permissions.is_granted("screen_inspection"):
        return "Screen inspection is disabled in Nikki permissions."
    if _protected_visible():
        return "I won't look at or capture a private or protected window."
    from nikki.perception.screen_inspector import inspect_screen

    structure = inspect_screen()
    captured_jpeg = jpeg

    if llm.vision_available():
        captured_jpeg = capture_screen_jpeg() if captured_jpeg is None else captured_jpeg
        if captured_jpeg:
            try:
                vision_answer = llm.query_vision(
                    captured_jpeg,
                    prompt=_ASK_PROMPT.format(question=question.strip()),
                    history=history,
                    timeout=timeout,
                )
                if vision_answer and vision_answer.strip():
                    return vision_answer.strip()
            except Exception as exc:
                debug_log.log("vision", action="query_vision_failed", error=type(exc).__name__)

    from nikki.perception import ocr as local_ocr
    from nikki.perception.screen_inspector import _find_errors

    if local_ocr.available() and not structure.ocr_text and (len(structure.active_text or "") < 120 or not structure.detected_errors):
        ocr_text = ""
        if captured_jpeg:
            ocr_text = local_ocr.ocr_jpeg(captured_jpeg)
        else:
            img = _grab()
            if img is not None:
                ocr_text = local_ocr.ocr_image(img)
        if ocr_text:
            structure.ocr_text = ocr_text
            for err in _find_errors(ocr_text):
                if err not in structure.detected_errors:
                    structure.detected_errors.append(err)

    prompt = structure.to_prompt(question)
    messages = [
        {"role": "system", "content": (
            "You are Nikki, a friendly and perceptive desktop companion. " + llm.IDENTITY
            + "Answer the user about their screen in 1-3 natural spoken sentences."
        )},
    ]
    if history:
        messages.extend(history[-4:])
    messages.append({"role": "user", "content": prompt})

    try:
        reply = llm.chat(messages, max_tokens=150, temperature=0.7, timeout=timeout)
        if reply and reply.strip():
            return reply.strip()
    except Exception as exc:
        debug_log.log("vision", action="chat_fallback_failed", error=type(exc).__name__)

    return structure.to_spoken_summary(question)


def _dhash(image: Image.Image, hash_size: int = 8) -> int:
    """Difference hash: a cheap fingerprint to tell whether the screen changed."""
    resized = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
    pixels = list(resized.tobytes())
    value = 0
    for row in range(hash_size):
        for col in range(hash_size):
            if pixels[row * (hash_size + 1) + col] > pixels[row * (hash_size + 1) + col + 1]:
                value |= 1 << (row * hash_size + col)
    return value


class ProactiveVisionMonitor:
    """The opt-in unprompted look (NIKKI_PROACTIVE_VISION=true): every
    _POLL_INTERVAL_S, if the work window changed visibly and the cooldown
    has passed, ask the model whether there's something worth saying, and
    publish it as "proactive_vision_insight" -- the pet speaks it through
    the ambient arbiter (ui_reactions.py), which decides if now is okay."""

    def __init__(self, bus, cooldown_s: float = _COOLDOWN_S) -> None:
        self.bus = bus
        self._cooldown_s = cooldown_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_remark_at = float("-inf")
        self._last_hash: int | None = None

    def start(self) -> None:
        if not enabled() or (self._thread is not None and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="nikki-vision", daemon=True)
        self._thread.start()
        debug_log.log("vision", action="monitor", status="started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.wait(_POLL_INTERVAL_S):
            try:
                self.check_once()
            except Exception as exc:
                debug_log.log("vision", action="proactive_tick", error=type(exc).__name__)

    def check_once(self, now: float | None = None) -> str | None:
        """One look; returns the remark it published, if any."""
        if not permissions.is_granted("screen_inspection"):
            return None
        if _protected_visible():
            return None
        now = time.monotonic() if now is None else now
        if now - self._last_remark_at < self._cooldown_s:
            return None
        has_vision = bool(llm.vision_available())
        has_text = bool(llm.available())
        if not has_vision and not has_text:
            return None
        image = _grab()
        if image is None:
            return None
        current = _dhash(image)
        changed = self._last_hash is None or bin(current ^ self._last_hash).count("1") >= _CHANGE_BITS
        self._last_hash = current
        if not changed:
            return None

        remark: str | None = None
        if has_vision:
            try:
                remark = llm.query_vision(_jpeg(image, quality=70), prompt=_PROACTIVE_PROMPT, timeout=15.0)
            except Exception as exc:
                debug_log.log("vision", action="proactive_query_vision_failed", error=type(exc).__name__)
                remark = None

        if not remark and has_text:
            from nikki.perception import ocr as local_ocr

            ocr_text = ""
            if local_ocr.available():
                try:
                    ocr_text = local_ocr.ocr_image(image, max_chars=1200)
                except Exception as exc:
                    debug_log.log("vision", action="proactive_ocr_failed", error=type(exc).__name__)
            if ocr_text and ocr_text.strip():
                messages = [
                    {"role": "system", "content": (
                        "You are Nikki, a helpful desktop companion. " + llm.IDENTITY
                        + "If there is an obvious error, a failed build, or something you can clearly help with, "
                        "say so in one short, friendly sentence. Otherwise answer exactly NO_ACTION."
                    )},
                    {"role": "user", "content": (
                        f"On-screen OCR text from the active window:\n```\n{ocr_text[:1000].strip()}\n```\n"
                        + _PROACTIVE_PROMPT
                    )},
                ]
                try:
                    remark = llm.chat(messages, max_tokens=100, temperature=0.4, timeout=15.0)
                except Exception as exc:
                    debug_log.log("vision", action="proactive_chat_fallback_failed", error=type(exc).__name__)
                    remark = None

        if not remark or "NO_ACTION" in remark:
            return None
        remark = remark.strip()
        self._last_remark_at = now
        if self.bus is not None:
            self.bus.publish("proactive_vision_insight", text=remark)
        return remark
