"""How long each stage of a spoken turn takes, for the debug HUD.

Stages: "stt" (captured phrase to text), "llm" (request to first token),
"tts" (text to synthesized audio) and "turn" (the user stopped talking to
Nikki starting to talk back). Each keeps its last value and a rolling mean
over the last few, recorded from whichever thread the stage runs on."""
from __future__ import annotations

import threading
import time
from collections import deque

STAGES = ("stt", "llm", "tts", "turn")
WINDOW = 10
# A phrase that led to no spoken reply must not make the next unrelated
# line (a reminder an hour later) look like a very slow turn.
MAX_TURN_S = 60.0

_samples: dict[str, deque[float]] = {stage: deque(maxlen=WINDOW) for stage in STAGES}
_lock = threading.Lock()
_heard_at: float | None = None


def record(stage: str, seconds: float) -> None:
    with _lock:
        _samples[stage].append(float(seconds))


def heard(now: float | None = None) -> None:
    """The user's phrase just ended; the next line she starts playing closes
    the turn (see playing)."""
    global _heard_at
    with _lock:
        _heard_at = time.monotonic() if now is None else now


def playing(now: float | None = None) -> None:
    """A line started playing. Records the turn if one is open; an unprompted
    line (a reminder, a reaction) closes nothing."""
    global _heard_at
    with _lock:
        if _heard_at is None:
            return
        elapsed = (time.monotonic() if now is None else now) - _heard_at
        _heard_at = None
        if elapsed <= MAX_TURN_S:
            _samples["turn"].append(elapsed)


def summary() -> dict[str, tuple[float, float] | None]:
    """stage -> (last, mean over the window), or None before any sample."""
    with _lock:
        return {
            stage: (values[-1], sum(values) / len(values)) if values else None
            for stage, values in _samples.items()
        }


def describe() -> str:
    """One HUD line: `stt 0.4s/0.5s` is the last value, then the mean."""
    parts = []
    for stage, value in summary().items():
        parts.append(f"{stage} --" if value is None else f"{stage} {value[0]:.1f}s/{value[1]:.1f}s")
    return "  ".join(parts)


def reset() -> None:
    global _heard_at
    with _lock:
        for values in _samples.values():
            values.clear()
        _heard_at = None
