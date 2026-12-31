"""Live microphone amplitude meter, used only to drive the bubble's waveform
animation while listening -- it has nothing to do with speech recognition
itself. Runs its own short-lived `sounddevice` input stream alongside
SpeechRecognition's separate PyAudio stream; Windows shared-mode audio allows
both to read the same input device at once, so this doesn't compete with or
alter the actual speech capture, it just samples volume for the visual.
"""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from nikki.core import permissions
from nikki.interaction import audio_lock

if TYPE_CHECKING:
    import sounddevice as _sd_t

_MISSING = object()


class _LazySoundDevice:
    """Proxy that defers importing sounddevice until first used.
    Avoids ~186 ms PortAudio import/probe during startup."""

    def __init__(self) -> None:
        self.__dict__["_real"] = None

    def _load(self) -> Any:
        real = self.__dict__["_real"]
        if real is None:
            import sounddevice as real_sd

            self.__dict__["_real"] = real_sd
            return real_sd
        return real

    def __getattr__(self, name: str) -> Any:
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        real = self._load()
        originals = self.__dict__.setdefault("_originals", {})
        if name not in originals:
            originals[name] = getattr(real, name, _MISSING)
        setattr(real, name, value)

    def __delattr__(self, name: str) -> None:
        real = self._load()
        original = self.__dict__.setdefault("_originals", {}).pop(name, _MISSING)
        if original is _MISSING:
            delattr(real, name)
        else:
            setattr(real, name, original)


sd: Any = _LazySoundDevice()


class LevelMeter:
    def __init__(self) -> None:
        self._level = 0.0
        self._lock = threading.Lock()
        self._stream: _sd_t.InputStream | None = None
        self._np: Any = None

    def _get_np(self) -> Any:
        np_mod = self._np
        if np_mod is None:
            import numpy as np_mod

            self._np = np_mod
        return np_mod

    def _callback(self, indata, frames, time_info, status) -> None:
        np_mod = self._np
        if np_mod is None:
            np_mod = self._get_np()
        rms = float(np_mod.sqrt(np_mod.mean(np_mod.square(indata))))
        with self._lock:
            self._level = min(rms * 15.0, 1.0)

    def start(self, device: int | str | None = None) -> None:
        if not permissions.is_granted("mic_access"):
            return
        with audio_lock.LOCK:
            if self._stream is not None:
                return
            try:
                self._get_np()
                input_stream_cls = sd.InputStream
            except Exception:
                self._stream = None
                return
            for target in (device, None) if device is not None else (None,):
                stream = None
                try:
                    stream = input_stream_cls(device=target, channels=1, samplerate=16_000, callback=self._callback)
                    stream.start()
                    self._stream = stream
                    return
                except Exception:
                    if stream is not None:
                        try:
                            stream.close(ignore_errors=True)
                        except Exception as _nikki_exc:
                            from nikki.core.app_log import report_error as _nikki_report_error
                            _nikki_report_error("perception.audio_level:106", _nikki_exc)
            self._stream = None

    def stop(self) -> None:
        with audio_lock.LOCK:
            stream, self._stream = self._stream, None
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("perception.audio_level:117", _nikki_exc)
        with self._lock:
            self._level = 0.0

    @property
    def is_running(self) -> bool:
        return self._stream is not None

    @property
    def level(self) -> float:
        with self._lock:
            return self._level
