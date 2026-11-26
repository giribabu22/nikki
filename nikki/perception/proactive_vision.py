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

import io
import os
import threading
import time

from PIL import Image, ImageGrab

from nikki.ai import llm
from nikki.core import debug_log

_ENV = "NIKKI_PROACTIVE_VISION"
_COOLDOWN_S = 300.0  # at most one unprompted screen remark per 5 minutes
_POLL_INTERVAL_S = 15.0
_MAX_DIM = (1280, 1280)  # long side; enough to read code and error text
_MIN_WINDOW_PX = (200, 120)  # smaller "windows" are floating widgets, not your work
_CHANGE_BITS = 6  # dHash bits that must differ before an unprompted look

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


def _work_window_rect() -> tuple[int, int, int, int] | None:
    """The window you're working in: the topmost visible window that isn't
    Nikki's and is big enough to be real work. None off Windows or when
    there isn't one."""
    try:
        from nikki.perception import win32_windows
    except Exception:
        return None
    try:
        for info in win32_windows.list_windows(include_minimized=False):
            rect = win32_windows.visible_rect(info.hwnd)
            if not rect:
                continue
            left, top, right, bottom = rect
            if right - left >= _MIN_WINDOW_PX[0] and bottom - top >= _MIN_WINDOW_PX[1]:
                return rect
    except Exception as exc:
        debug_log.log("vision", action="find_window", error=type(exc).__name__)
    return None


def _grab() -> Image.Image | None:
    rect = _work_window_rect()
    try:
        if rect is not None:
            return ImageGrab.grab(bbox=rect, all_screens=True)
        return ImageGrab.grab()
    except Exception as exc:
        debug_log.log("vision", action="capture", error=type(exc).__name__)
        return None


def _jpeg(image: Image.Image, quality: int = 80) -> bytes:
    image = image.convert("RGB")
    image.thumbnail(_MAX_DIM, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def capture_screen_jpeg() -> bytes:
    """A JPEG of the window you're working in (the whole primary screen if
    that can't be found), or b"" when nothing could be captured."""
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
    from nikki.perception.screen_inspector import inspect_screen

    # 1. Inspect Windows screen structure, controls, tabs, and terminal
    structure = inspect_screen()

    # 2. Try multimodal vision query if vision model is available
    if llm.vision_available():
        captured_jpeg = capture_screen_jpeg() if jpeg is None else jpeg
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

    # 3. Vision unavailable or text-only model (e.g. local Ollama / llama3.2):
    # Query text LLM with rich structural screen context
    prompt = structure.to_prompt(question)
    messages = [
        {"role": "system", "content": "You are Nikki, a friendly and perceptive desktop AI companion. Answer the user about their screen in 1-3 natural spoken sentences."},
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

    # 4. Fallback to deterministic spoken summary
    return structure.to_spoken_summary(question)


def _dhash(image: Image.Image, hash_size: int = 8) -> int:
    """Difference hash: a cheap fingerprint to tell whether the screen changed."""
    resized = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
    pixels = list(resized.tobytes())  # one byte per pixel in "L" mode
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
            except Exception as exc:  # one bad look must not end the monitor
                debug_log.log("vision", action="proactive_tick", error=type(exc).__name__)

    def check_once(self, now: float | None = None) -> str | None:
        """One look; returns the remark it published, if any."""
        now = time.monotonic() if now is None else now
        if now - self._last_remark_at < self._cooldown_s or not llm.available():
            return None
        image = _grab()
        if image is None:
            return None
        current = _dhash(image)
        changed = self._last_hash is None or bin(current ^ self._last_hash).count("1") >= _CHANGE_BITS
        self._last_hash = current
        if not changed:
            return None
        remark = llm.query_vision(_jpeg(image, quality=70), prompt=_PROACTIVE_PROMPT, timeout=15.0)
        if not remark or "NO_ACTION" in remark:
            return None
        self._last_remark_at = now
        if self.bus is not None:
            self.bus.publish("proactive_vision_insight", text=remark)
        return remark
