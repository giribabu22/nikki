"""What Nikki can download during setup, and the one background queue that
fetches it.

Every item is real files from its publisher. Progress is the bytes that have
arrived, and an item is "ready" only when its files are found on disk. The
queue lives outside any window: closing setup does not stop it, pausing keeps
what arrived, and what was still wanted when Nikki closed carries on at the
next start. The interface polls snapshot(); nothing here touches Qt."""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from nikki.core import config
from nikki.core.fetch import DownloadCancelled
from nikki.core.save import load_json, save_json_atomic

IDLE, WAITING, DOWNLOADING, CHECKING, PAUSED, READY, ERROR = (
    "idle", "waiting", "downloading", "checking", "paused", "ready", "error")
ACTIVE = (WAITING, DOWNLOADING, CHECKING)
_SPEED_WINDOW_S = 6.0

OnBytes = Callable[[int, int], None]


@dataclass(frozen=True)
class Item:
    key: str
    title: str
    purpose: str
    size_mb: int
    recommended: bool


@dataclass(frozen=True)
class Progress:
    status: str = IDLE
    done: int = 0
    total: int = 0
    speed: float = 0.0
    error: str = ""

    @property
    def percent(self) -> int:
        return min(100, int(100 * self.done / self.total)) if self.total else 0

    @property
    def seconds_left(self) -> float | None:
        return (self.total - self.done) / self.speed if self.speed > 0 and self.total else None


def catalog() -> list[Item]:
    """The downloads that make sense on this PC."""
    from nikki.ai import brain_download
    from nikki.core import packs
    from nikki.interaction import kokoro_voice, speech_model, stt
    from nikki.mind import embed_model

    items: list[Item] = []
    if kokoro_voice.wanted():
        items.append(Item("voice", "Nikki's voice", "A natural voice that runs on this PC, also without internet.",
                          kokoro_voice.download_size_mb(), True))
    if speech_model.installed():
        online = stt.STT_BACKEND == "google"
        items.append(Item("speech", "Offline hearing",
                          "Lets me understand you when the internet is down." if online
                          else "Turns what you say into text on this PC.",
                          speech_model.size_mb(), not online))
    if embed_model._mode() != "off":
        items.append(Item("memory", "Better memory", "Finds what you told me before, even in other words.",
                          embed_model.SIZE_MB, True))
    if brain_download.fits():
        items.append(Item("brain", "On-device AI brain",
                          "Google's Gemma 4 model, for free conversation that stays on this PC.",
                          brain_download.size_mb(), not brain_download.has_other_brain()))
    items.append(Item("camera", "Camera support", "Needed for camera preview, presence and face unlock.",
                      packs.PACKS["camera"].size_mb, False))
    items.append(Item("gestures", "Hand and head gestures", "Control me with your hands, and play hand games.",
                      packs.PACKS["gestures"].size_mb, False))
    return items


def is_ready(key: str) -> bool:
    """Are the files really on this PC (and, for the brain, in use)?"""
    try:
        if key == "voice":
            from nikki.interaction import kokoro_voice

            return kokoro_voice.files_present()
        if key == "speech":
            from nikki.interaction import speech_model

            return speech_model.local_path() is not None
        if key == "memory":
            from nikki.mind import embed_model

            return embed_model._snapshot() is not None
        if key == "brain":
            from nikki.ai import brain_download, local_brain

            return brain_download.files_present() and local_brain.enabled()
        from nikki.core import packs

        return packs.installed(key)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.setup_downloads:109", _nikki_exc)
        return False


def fetch(key: str, on_bytes: OnBytes) -> None:
    if key == "voice":
        from nikki.interaction import kokoro_voice

        kokoro_voice.download(on_bytes=on_bytes)
    elif key == "speech":
        from nikki.interaction import speech_model

        speech_model.download(on_bytes)
    elif key == "memory":
        from nikki.mind import embed_model

        embed_model.fetch(on_bytes)
        if embed_model._mode() != "off":
            embed_model.install()
    elif key == "brain":
        from nikki.ai import brain_download

        brain_download.download(on_bytes)
        brain_download.turn_on()
    else:
        from nikki.core import packs

        ok, message = packs.install(key, on_bytes=on_bytes)
        if not ok:
            raise RuntimeError(message)


def plain_error(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "disk space" in low or "no space" in low:
        return "There isn't enough free disk space."
    if "checksum" in low:
        return "The file arrived damaged and was thrown away. Try again."
    if any(word in low for word in ("connection", "resolve", "timed out", "timeout", "getaddrinfo", "max retries",
                                    "urlopen")):
        return "Couldn't reach the download server. Check your internet and try again."
    return text[:200] or type(exc).__name__


class Downloads:
    def __init__(self, fetcher: Callable[[str, OnBytes], None] = fetch,
                 ready: Callable[[str], bool] = is_ready, state_file: Path | None = None) -> None:
        self._fetch = fetcher
        self._ready = ready
        self._state_file = state_file or config.DATA_DIR / "setup_downloads.json"
        self._lock = threading.RLock()
        self._queue: deque[str] = deque()
        self._progress: dict[str, Progress] = {}
        self._samples: deque[tuple[float, int]] = deque()
        self._pause = threading.Event()
        self._thread: threading.Thread | None = None
        self.on_result: Callable[[str, bool, str], None] | None = None

    def start(self, keys: list[str]) -> None:
        with self._lock:
            self._pause.clear()
            for key in keys:
                now = self._progress.get(key, Progress())
                if now.status in ACTIVE and key in self._queue:
                    continue
                if now.status in (DOWNLOADING, CHECKING) and self._running():
                    continue
                self._queue.append(key)
                self._progress[key] = replace(now, status=WAITING, speed=0.0, error="")
            self._remember()
            if self._queue and not self._running():
                self._thread = threading.Thread(target=self._work, name="setup-downloads", daemon=True)
                self._thread.start()

    def pause(self) -> None:
        with self._lock:
            self._pause.set()
            for key in self._queue:
                self._progress[key] = replace(self._progress[key], status=PAUSED)
            self._queue.clear()
            self._remember()

    def resume(self) -> None:
        self.start([key for key, p in self.snapshot().items() if p.status == PAUSED])

    def resume_from_last_time(self) -> list[str]:
        saved = load_json(self._state_file, default=None)
        wanted = saved.get("wanted", []) if isinstance(saved, dict) else []
        known = {"voice", "speech", "memory", "brain", "camera", "gestures"}
        keys = [key for key in wanted if key in known and not self._ready(key)]
        if keys:
            self.start(keys)
        return keys

    def snapshot(self) -> dict[str, Progress]:
        with self._lock:
            out = dict(self._progress)
            if self._samples and time.monotonic() - self._samples[-1][0] > _SPEED_WINDOW_S:
                out = {k: replace(p, speed=0.0) if p.status == DOWNLOADING else p for k, p in out.items()}
            return out

    def busy(self) -> bool:
        return any(p.status in ACTIVE for p in self.snapshot().values())

    def wait(self, timeout: float | None = None) -> bool:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return not self._running()

    def _running(self) -> bool:
        return self._thread is not None

    def _remember(self) -> None:
        wanted = [k for k, p in self._progress.items() if p.status in ACTIVE]
        try:
            save_json_atomic(self._state_file, {"wanted": wanted})
        except OSError:
            pass

    def _set(self, key: str, progress: Progress) -> None:
        with self._lock:
            self._progress[key] = progress

    def _report(self, key: str, done: int, total: int) -> None:
        if self._pause.is_set():
            raise DownloadCancelled("paused")
        now = time.monotonic()
        with self._lock:
            self._samples.append((now, done))
            while self._samples and now - self._samples[0][0] > _SPEED_WINDOW_S:
                self._samples.popleft()
            first_t, first_b = self._samples[0]
            speed = max(0.0, (done - first_b) / (now - first_t)) if now - first_t > 0.2 else 0.0
            status = CHECKING if total and done >= total else DOWNLOADING
            self._progress[key] = Progress(status, done, total, speed)

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._thread = None
                    return
                key = self._queue.popleft()
                self._samples.clear()
                self._progress[key] = replace(self._progress[key], status=DOWNLOADING, speed=0.0)
            ok, message = False, ""
            try:
                if not self._ready(key):
                    self._fetch(key, lambda done, total, k=key: self._report(k, done, total))
                    if not self._ready(key):
                        raise RuntimeError("The download finished but its files aren't there. Try again.")
                ok = True
                total = self._progress[key].total
                self._set(key, Progress(READY, total, total))
            except DownloadCancelled:
                self._set(key, replace(self._progress[key], status=PAUSED, speed=0.0))
                self._remember()
                continue
            except Exception as exc:
                message = plain_error(exc)
                self._set(key, replace(self._progress[key], status=ERROR, speed=0.0, error=message))
            self._remember()
            if self.on_result is not None:
                try:
                    self.on_result(key, ok, message)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("core.setup_downloads:276", _nikki_exc)


_manager: Downloads | None = None


def manager() -> Downloads:
    global _manager
    if _manager is None:
        _manager = Downloads()
    return _manager
