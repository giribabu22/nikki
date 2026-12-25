"""Small, thread-safe, cancellable staged warm-up scheduler.

Runs optional post-ready warm-up stages sequentially on a single daemon thread
so startup UI, worker, and hotkeys become interactive first instead of being
stampede-loaded in parallel.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_log = logging.getLogger("nikki.warmup")


@dataclass(frozen=True)
class WarmupStage:
    name: str
    fn: Callable[[], object]
    skip_if: Callable[[], bool] | None = None


@dataclass
class _StageRecord:
    status: str = "pending"
    duration_ms: float | None = None
    error: str | None = None


class WarmupScheduler:
    """Runs registered ``WarmupStage`` items sequentially on one daemon thread."""

    def __init__(self, *, name: str = "nikki-warmup", delay_seconds: float = 0.0) -> None:
        self._name = name
        self._delay_seconds = max(0.0, float(delay_seconds))
        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._stages: list[WarmupStage] = []
        self._records: dict[str, _StageRecord] = {}
        self._thread: threading.Thread | None = None
        self._started = False
        self._cancelled = False
        self._state = "idle"

    def add(self, stage: WarmupStage) -> WarmupScheduler:
        with self._lock:
            if self._started:
                raise RuntimeError("cannot add warm-up stages after start()")
            if stage.name in self._records:
                raise ValueError(f"duplicate warm-up stage: {stage.name}")
            self._stages.append(stage)
            self._records[stage.name] = _StageRecord()
        return self

    def start(self) -> bool:
        """Start running queued stages once. Safe to call repeatedly/concurrently."""
        with self._lock:
            if self._cancelled or self._started:
                return False
            if self._thread is not None and self._thread.is_alive():
                return False
            self._started = True
            self._state = "running"
            thread = threading.Thread(target=self._run, name=self._name, daemon=True)
            self._thread = thread
            thread.start()
            return True

    def cancel(self) -> None:
        """Request cancellation so pending stages do not run."""
        self._cancel_event.set()
        with self._lock:
            self._cancelled = True
            self._state = "cancelled"
            for rec in self._records.values():
                if rec.status == "pending":
                    rec.status = "cancelled"

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the warm-up worker thread (if started) to finish."""
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        thread.join(timeout=timeout)
        return not thread.is_alive()

    def snapshot(self) -> dict[str, Any]:
        """Return a thread-safe copy of scheduler and per-stage state (no secrets)."""
        with self._lock:
            return {
                "state": self._state,
                "cancelled": self._cancelled,
                "started": self._started,
                "stages": {
                    stage_name: {
                        "status": rec.status,
                        "duration_ms": rec.duration_ms,
                        "error": rec.error,
                    }
                    for stage_name, rec in self._records.items()
                },
            }

    def _mark_remaining_cancelled(self, stages: list[WarmupStage], start_index: int) -> None:
        with self._lock:
            self._state = "cancelled"
            for pending in stages[start_index:]:
                rec = self._records[pending.name]
                if rec.status == "pending":
                    rec.status = "cancelled"

    def _run(self) -> None:
        with self._lock:
            stages = list(self._stages)
        if self._delay_seconds > 0 and self._cancel_event.wait(self._delay_seconds):
            self._mark_remaining_cancelled(stages, 0)
            return

        for idx, stage in enumerate(stages):
            if self._cancel_event.is_set():
                self._mark_remaining_cancelled(stages, idx)
                return

            if stage.skip_if is not None:
                skip_t0 = time.perf_counter()
                try:
                    should_skip = bool(stage.skip_if())
                except Exception as exc:
                    err_name = type(exc).__name__
                    dur_ms = round((time.perf_counter() - skip_t0) * 1000.0, 2)
                    with self._lock:
                        rec = self._records[stage.name]
                        rec.status = "failed"
                        rec.duration_ms = dur_ms
                        rec.error = err_name
                    _log.warning("warmup stage %s skip_if failed (%s)", stage.name, err_name)
                    continue
                if should_skip:
                    with self._lock:
                        rec = self._records[stage.name]
                        rec.status = "skipped"
                        rec.duration_ms = 0.0
                    continue

            if self._cancel_event.is_set():
                self._mark_remaining_cancelled(stages, idx)
                return

            with self._lock:
                self._records[stage.name].status = "running"

            t0 = time.perf_counter()
            try:
                stage.fn()
            except Exception as exc:
                err_name = type(exc).__name__
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                with self._lock:
                    rec = self._records[stage.name]
                    rec.status = "failed"
                    rec.duration_ms = dur_ms
                    rec.error = err_name
                _log.warning("warmup stage %s failed (%s)", stage.name, err_name)
            else:
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                with self._lock:
                    rec = self._records[stage.name]
                    rec.status = "done"
                    rec.duration_ms = dur_ms

        with self._lock:
            self._state = "cancelled" if self._cancel_event.is_set() else "completed"


_hook_lock = threading.Lock()
_brain_prep_hook: Callable[[], object] | None = None


def set_brain_prep_hook(fn: Callable[[], object] | None) -> None:
    """Register the deferred brain/Ollama setup callable from ``main.py``."""
    global _brain_prep_hook
    with _hook_lock:
        _brain_prep_hook = fn


def consume_brain_prep_hook() -> Callable[[], object] | None:
    """Return and clear the registered deferred brain setup callable."""
    global _brain_prep_hook
    with _hook_lock:
        fn = _brain_prep_hook
        _brain_prep_hook = None
        return fn


def clear_brain_prep_hook() -> None:
    set_brain_prep_hook(None)
