"""Detects when music/audio is actually playing on the system, via pycaw's
audio-session enumeration (Windows only), so the pet can perk up and dance
when a song comes on.

Deliberate design choices:
  - The whole pycaw dependency is imported lazily inside the poll function,
    so on non-Windows machines (or a box without pycaw) this module imports
    cleanly and `available()` reports False -- the pet just never dances.
  - `playing()` is driven by *any* non-system audio session with a recent
    peak above a small threshold. System-sound sessions (the "system"
    mixer / "Microsoft Sound Mapper") are excluded by name so Windows
    notification pings don't count as music.
  - The threshold and poll interval are tuned for "a song is playing", not
    for precise metering -- a missed blip is fine, a wrong dance is worse.
"""
from __future__ import annotations

import os
import threading

_POLL_INTERVAL_S = 2.0
_PEAK_THRESHOLD = 0.02
_SYSTEM_SESSION_NAMES = {"system", "microsoft sound mapper", "audio", ""}


def available() -> bool:
    return os.name == "nt"


def _sessions():
    """Yield (display_name, peak) for each active audio session. Lazily
    imports pycaw; yields nothing on any platform/problem. Our own process
    (the pet's voice) is excluded by PID so the pet never dances to itself."""
    if not available():
        return
    try:
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    except ImportError:
        return
    own_pid = os.getpid()
    try:
        for session in AudioUtilities.GetAllSessions():
            try:
                proc = session.Process
                if proc is None or proc.pid == own_pid:
                    continue
                name = (proc.name() or "system").replace(".exe", "").lower()
                if name in _SYSTEM_SESSION_NAMES:
                    continue
                meter = session._ctl.QueryInterface(IAudioMeterInformation)
                peak = meter.GetPeakValue()
                yield name, peak
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.music_sense:53", _nikki_exc)
                continue
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.music_sense:55", _nikki_exc)
        return


class MusicMonitor:
    """Background thread that polls audio sessions and keeps a `playing`
    boolean. Call start() from the UI; the pet reads playing() to decide
    whether to react. Uses a thread so pycaw's COM calls never block Qt's
    main thread."""

    def __init__(self) -> None:
        self._playing = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def playing(self) -> bool:
        with self._lock:
            return self._playing

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def _poll_once(self) -> bool:
        """One poll of the audio sessions; True if anything non-system is
        currently producing sound above the threshold. Separated from the
        loop so tests can drive it directly."""
        for _name, peak in _sessions():
            if peak > _PEAK_THRESHOLD:
                return True
        return False

    def _run(self) -> None:
        try:
            from comtypes import CoInitialize, CoUninitialize

            CoInitialize()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.music_sense:103", _nikki_exc)
        active_count = 0
        try:
            while not self._stop.wait(_POLL_INTERVAL_S):
                sample = self._poll_once()
                if sample:
                    active_count = min(active_count + 1, 3)
                else:
                    active_count = max(active_count - 1, 0)
                with self._lock:
                    if active_count >= 2:
                        self._playing = True
                    elif active_count == 0:
                        self._playing = False
        finally:
            try:
                from comtypes import CoUninitialize

                CoUninitialize()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.music_sense:123", _nikki_exc)
