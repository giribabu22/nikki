"""Streaming clause-level speech listener (early-start + live mid-task interrupts).

Reads ``NIKKI_STREAM_CLAUSES`` (default ``True``). Supports:
- Direct raw PCM chunk ingestion via ``feed_audio_chunk(pcm_bytes, sample_rate=16000)``
  for deterministic unit testing and external audio pipelines.
- Non-blocking live ``sounddevice.InputStream`` capture via ``start()`` / ``stop()``
  that monitors RMS energy in memory when idle, skips whenever ``stt._mic_lock``
  is held by a foreground ``stt.listen()`` call (never deadlocking or starving
  the main mic), and transcribes clauses on speech-pause boundaries.
- Emits ``bus.publish("stt_partial_clause", text=..., clause_index=..., is_final=...)``
  and calls ``on_clause(text, clause_idx, is_final)`` plus fast-path
  ``on_interrupt(text)`` for ``"stop"``, ``"pause"``, ``"undo that"``, and ``"go back"``.
"""
from __future__ import annotations

import os
import queue
import threading
from collections import deque
from typing import Any, Callable

import numpy as np
import speech_recognition as sr

from nikki.core import permissions
from nikki.interaction import audio_lock, follow_up, stt

ENV = "NIKKI_STREAM_CLAUSES"
DEFAULT_SAMPLE_RATE = 16_000
DEFAULT_PAUSE_MS = 350.0
DEFAULT_FINAL_PAUSE_MS = 900.0
DEFAULT_MIN_SPEECH_MS = 140.0
DEFAULT_MAX_CLAUSE_MS = 6500.0
DEFAULT_ENERGY_THRESHOLD = 300.0
DEFAULT_PREROLL_MS = 200.0


def stream_clauses_enabled() -> bool:
    """Return True when streaming clause STT is enabled (default True)."""
    try:
        from nikki.core import settings

        if ENV in settings.SETTINGS:
            return settings.get_bool(ENV)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.streaming_stt:45", _nikki_exc)
    raw = os.getenv(ENV)
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _to_pcm16_bytes(chunk: bytes | bytearray | memoryview | np.ndarray) -> bytes:
    if isinstance(chunk, (bytes, bytearray, memoryview)):
        raw = bytes(chunk)
        usable = len(raw) - (len(raw) % 2)
        return raw[:usable]
    arr = np.asarray(chunk)
    if arr.size == 0:
        return b""
    if np.issubdtype(arr.dtype, np.floating):
        mono = arr.astype(np.float32).reshape(len(arr), -1)[:, 0] if arr.ndim > 1 else arr.astype(np.float32)
        return (np.clip(mono, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    mono = arr.reshape(len(arr), -1)[:, 0] if arr.ndim > 1 else arr
    return mono.astype("<i2").tobytes()


def _pcm16_rms(pcm_bytes: bytes) -> float:
    if len(pcm_bytes) < 2:
        return 0.0
    samples = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float64)
    return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0


def _default_transcribe(pcm_bytes: bytes, sample_rate: int) -> str | None:
    if not pcm_bytes:
        return None
    audio = sr.AudioData(pcm_bytes, int(sample_rate), 2)
    return stt._transcribe(audio)


class ClauseStreamListener:
    """Detects speech-pause clause boundaries and emits partial clauses + fast interrupts."""

    def __init__(
        self,
        on_clause: Callable[[str, int, bool], Any] | None = None,
        on_interrupt: Callable[[str], Any] | None = None,
        bus: Any = None,
        enabled_fn: Callable[[], bool] | None = None,
        *,
        transcribe_fn: Callable[[bytes, int], str | None] | None = None,
        on_speech_start: Callable[[], Any] | None = None,
        pause_ms: float = DEFAULT_PAUSE_MS,
        final_pause_ms: float = DEFAULT_FINAL_PAUSE_MS,
        min_speech_ms: float = DEFAULT_MIN_SPEECH_MS,
        max_clause_ms: float = DEFAULT_MAX_CLAUSE_MS,
        energy_threshold: float = DEFAULT_ENERGY_THRESHOLD,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        preroll_ms: float = DEFAULT_PREROLL_MS,
    ) -> None:
        self._on_clause = on_clause
        self._on_interrupt = on_interrupt
        self._bus = bus
        self._enabled_fn = enabled_fn or stream_clauses_enabled
        self._transcribe_fn = transcribe_fn or _default_transcribe
        self._on_speech_start = on_speech_start
        self._pause_ms = max(40.0, float(pause_ms))
        self._final_pause_ms = max(self._pause_ms, float(final_pause_ms))
        self._min_speech_ms = max(20.0, float(min_speech_ms))
        self._max_clause_ms = max(self._min_speech_ms, float(max_clause_ms))
        self._energy_threshold = max(1.0, float(energy_threshold))
        self._sample_rate = max(8000, int(sample_rate))
        self._preroll_ms = max(0.0, float(preroll_ms))

        self._lock = threading.Lock()
        self._speech_buf = bytearray()
        self._preroll_chunks: deque[tuple[bytes, float]] = deque()
        self._preroll_dur_ms = 0.0
        self._in_speech = False
        self._speech_ms = 0.0
        self._silence_ms = 0.0
        self._clause_index = 0
        self._buf_rate = self._sample_rate

        self._stream: Any = None
        self._queue: queue.Queue[tuple[bytes, int] | None] = queue.Queue(maxsize=256)
        self._worker: threading.Thread | None = None
        self._stop_ev = threading.Event()
        self._active_speech_flag = threading.Event()
        self._idle_preroll: deque[tuple[bytes, int]] = deque(maxlen=12)

    @property
    def running(self) -> bool:
        return self._stream is not None and not self._stop_ev.is_set()

    def is_enabled(self) -> bool:
        try:
            return bool(self._enabled_fn())
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.streaming_stt:140", _nikki_exc)
            return True

    def reset(self) -> None:
        with self._lock:
            self._speech_buf.clear()
            self._preroll_chunks.clear()
            self._preroll_dur_ms = 0.0
            self._in_speech = False
            self._speech_ms = 0.0
            self._silence_ms = 0.0
            self._clause_index = 0
        self._active_speech_flag.clear()
        self._idle_preroll.clear()

    def _append_preroll_locked(self, raw: bytes, chunk_ms: float) -> None:
        if self._preroll_ms <= 0 or not raw:
            return
        self._preroll_chunks.append((raw, chunk_ms))
        self._preroll_dur_ms += chunk_ms
        while self._preroll_chunks and self._preroll_dur_ms > self._preroll_ms:
            _old, old_ms = self._preroll_chunks.popleft()
            self._preroll_dur_ms = max(0.0, self._preroll_dur_ms - old_ms)

    def _emit_segment(self, pcm_bytes: bytes, sample_rate: int, is_final: bool) -> dict[str, Any] | None:
        if not pcm_bytes:
            return None
        try:
            raw_text = self._transcribe_fn(pcm_bytes, sample_rate)
        except Exception:
            raw_text = None
        text = (raw_text or "").strip()
        if not text:
            if is_final:
                with self._lock:
                    self._clause_index = 0
            return None

        with self._lock:
            idx = self._clause_index
            self._clause_index = 0 if is_final else (idx + 1)

        if self._bus is not None:
            try:
                self._bus.publish("stt_partial_clause", text=text, clause_index=idx, is_final=bool(is_final))
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.streaming_stt:185", _nikki_exc)

        if self._on_clause is not None:
            try:
                self._on_clause(text, idx, bool(is_final))
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.streaming_stt:191", _nikki_exc)

        try:
            from nikki.agent.live_session import IllegalSessionTransition, shared_session

            sess = shared_session()
            sess.set_context(modality="voice")
            if follow_up.is_live_interrupt(text):
                try:
                    if "pause" in text.lower():
                        sess.pause("voice_interrupt")
                    else:
                        sess.interrupt("voice_interrupt")
                except IllegalSessionTransition:
                    pass
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.streaming_stt:207", _nikki_exc)

        if self._on_interrupt is not None and follow_up.is_live_interrupt(text):
            try:
                self._on_interrupt(text)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.streaming_stt:213", _nikki_exc)

        return {"text": text, "clause_index": idx, "is_final": bool(is_final)}

    def feed_audio_chunk(
        self,
        pcm_bytes: bytes | bytearray | memoryview | np.ndarray,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        *,
        finalize: bool = False,
    ) -> list[dict[str, Any]]:
        """Ingest a PCM16 audio chunk, emit any completed clauses, and return them."""
        if not self.is_enabled():
            return []

        raw = _to_pcm16_bytes(pcm_bytes)
        rate = max(8000, int(sample_rate or self._sample_rate))
        if not raw:
            if finalize:
                item = self.flush(is_final=True)
                return [item] if item is not None else []
            return []

        rms = _pcm16_rms(raw)
        chunk_ms = (len(raw) / 2.0) / float(rate) * 1000.0
        speech_started = False
        pending_segments: list[tuple[bytes, int, bool]] = []

        with self._lock:
            self._buf_rate = rate
            is_speech = rms >= self._energy_threshold
            if is_speech:
                if not self._in_speech:
                    self._in_speech = True
                    speech_started = True
                    for pre_bytes, _pre_ms in self._preroll_chunks:
                        self._speech_buf.extend(pre_bytes)
                    self._preroll_chunks.clear()
                    self._preroll_dur_ms = 0.0
                self._speech_buf.extend(raw)
                self._speech_ms += chunk_ms
                self._silence_ms = 0.0
                if self._speech_ms >= self._max_clause_ms:
                    pending_segments.append((bytes(self._speech_buf), rate, bool(finalize)))
                    self._speech_buf.clear()
                    self._in_speech = False
                    self._speech_ms = 0.0
                    self._silence_ms = 0.0
            else:
                if self._in_speech:
                    self._speech_buf.extend(raw)
                    self._silence_ms += chunk_ms
                    if self._silence_ms >= self._pause_ms:
                        if self._speech_ms >= self._min_speech_ms:
                            seg_final = bool(finalize or self._silence_ms >= self._final_pause_ms)
                            pending_segments.append((bytes(self._speech_buf), rate, seg_final))
                        self._speech_buf.clear()
                        self._in_speech = False
                        self._speech_ms = 0.0
                        self._silence_ms = 0.0
                else:
                    self._append_preroll_locked(raw, chunk_ms)

            if finalize and self._speech_buf:
                if self._speech_ms >= self._min_speech_ms:
                    pending_segments.append((bytes(self._speech_buf), rate, True))
                self._speech_buf.clear()
                self._in_speech = False
                self._speech_ms = 0.0
                self._silence_ms = 0.0

            if not self._in_speech:
                self._active_speech_flag.clear()
            else:
                self._active_speech_flag.set()

        if speech_started and self._on_speech_start is not None:
            try:
                self._on_speech_start()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.streaming_stt:293", _nikki_exc)

        emitted: list[dict[str, Any]] = []
        for seg_bytes, seg_rate, seg_final in pending_segments:
            item = self._emit_segment(seg_bytes, seg_rate, seg_final)
            if item is not None:
                emitted.append(item)
        return emitted

    def flush(self, *, is_final: bool = True) -> dict[str, Any] | None:
        """Flush any buffered speech segment immediately."""
        if not self.is_enabled():
            return None
        seg_bytes = b""
        seg_rate = self._sample_rate
        with self._lock:
            if self._speech_buf and self._speech_ms >= self._min_speech_ms:
                seg_bytes = bytes(self._speech_buf)
                seg_rate = self._buf_rate
            self._speech_buf.clear()
            self._in_speech = False
            self._speech_ms = 0.0
            self._silence_ms = 0.0
            if is_final and not seg_bytes:
                self._clause_index = 0
        self._active_speech_flag.clear()
        if not seg_bytes:
            return None
        return self._emit_segment(seg_bytes, seg_rate, is_final)

    def _audio_callback(self, indata, frames, time_info, status) -> None:
        """PortAudio callback: lightweight RMS gate, never touches stt._mic_lock."""
        if self._stop_ev.is_set() or not self.is_enabled():
            return
        if stt._mic_lock.locked():
            self._active_speech_flag.clear()
            self._idle_preroll.clear()
            return
        raw = _to_pcm16_bytes(indata)
        if not raw:
            return
        rms = _pcm16_rms(raw)
        if rms >= self._energy_threshold or self._active_speech_flag.is_set():
            if not self._active_speech_flag.is_set():
                self._active_speech_flag.set()
                while self._idle_preroll:
                    pre_raw, pre_rate = self._idle_preroll.popleft()
                    try:
                        self._queue.put_nowait((pre_raw, pre_rate))
                    except queue.Full:
                        break
            try:
                self._queue.put_nowait((raw, self._sample_rate))
            except queue.Full:
                pass
        else:
            self._idle_preroll.append((raw, self._sample_rate))

    def _worker_loop(self) -> None:
        while not self._stop_ev.is_set():
            try:
                item = self._queue.get(timeout=0.15)
            except queue.Empty:
                continue
            if item is None:
                break
            raw, rate = item
            try:
                self.feed_audio_chunk(raw, sample_rate=rate)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.streaming_stt:363", _nikki_exc)

    def start(self) -> bool:
        """Open a non-blocking sounddevice InputStream for live clause streaming."""
        if not self.is_enabled() or not permissions.is_granted("mic_access"):
            return False
        if self._stream is not None:
            return True

        try:
            from nikki.interaction import voice_interrupt
            from nikki.interaction.tts import sd

            device = voice_interrupt._resolve_input_device()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.streaming_stt:378", _nikki_exc)
            return False

        self._stop_ev.clear()
        self._queue = queue.Queue(maxsize=256)
        self._worker = threading.Thread(target=self._worker_loop, name="nikki-stream-stt", daemon=True)
        self._worker.start()

        blocksize = max(160, int(0.04 * self._sample_rate))
        with audio_lock.LOCK:
            targets = (device, None) if device is not None else (None,)
            for target_dev in targets:
                stream = None
                try:
                    kw: dict[str, Any] = {
                        "channels": 1,
                        "samplerate": self._sample_rate,
                        "blocksize": blocksize,
                        "callback": self._audio_callback,
                    }
                    if target_dev is not None:
                        kw["device"] = target_dev
                    stream = sd.InputStream(**kw)
                    stream.start()
                    self._stream = stream
                    return True
                except Exception:
                    if stream is not None:
                        try:
                            stream.close(ignore_errors=True)
                        except Exception as _nikki_exc:
                            from nikki.core.app_log import report_error as _nikki_report_error
                            _nikki_report_error("interaction.streaming_stt:408", _nikki_exc)

        self._stop_ev.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        if self._worker is not None and self._worker is not threading.current_thread():
            self._worker.join(timeout=1.0)
        self._worker = None
        return False

    def stop(self) -> None:
        self._stop_ev.set()
        stream, self._stream = self._stream, None
        if stream is not None:
            with audio_lock.LOCK:
                try:
                    stream.stop()
                    stream.close()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("interaction.streaming_stt:429", _nikki_exc)
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        worker, self._worker = self._worker, None
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=1.5)
        self.reset()
