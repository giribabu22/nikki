"""Live microphone amplitude meter, used only to drive the bubble's waveform
animation while listening -- it has nothing to do with speech recognition
itself. Runs its own short-lived `sounddevice` input stream alongside
SpeechRecognition's separate PyAudio stream; Windows shared-mode audio allows
both to read the same input device at once, so this doesn't compete with or
alter the actual speech capture, it just samples volume for the visual.
"""
from __future__ import annotations

import threading

import numpy as np
import sounddevice as sd


class LevelMeter:
    def __init__(self) -> None:
        self._level = 0.0
        self._lock = threading.Lock()
        self._stream: sd.InputStream | None = None

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002 (sounddevice callback signature)
        rms = float(np.sqrt(np.mean(np.square(indata))))
        with self._lock:
            self._level = min(rms * 15.0, 1.0)

    def start(self, device: int | str | None = None) -> None:
        if self._stream is not None:
            return
        try:
            self._stream = sd.InputStream(device=device, channels=1, samplerate=16_000, callback=self._callback)
            self._stream.start()
        except Exception:
            try:
                self._stream = sd.InputStream(channels=1, samplerate=16_000, callback=self._callback)
                self._stream.start()
            except Exception:
                self._stream = None

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        with self._lock:
            self._level = 0.0

    @property
    def is_running(self) -> bool:
        return self._stream is not None

    @property
    def level(self) -> float:
        with self._lock:
            return self._level
