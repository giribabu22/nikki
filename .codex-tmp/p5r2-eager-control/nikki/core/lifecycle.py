"""Process-local health snapshots. No user text, exception messages or I/O under lock."""

import threading
import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum


class State(str, Enum):
    NEW = "not_initialized"
    INITIALIZING = "initializing"
    RUNNING = "running"
    IDLE = "idle"
    BUSY = "busy"
    PAUSED = "paused"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"
    RECOVERING = "recovering"
    DEGRADED = "degraded"


@dataclass(frozen=True)
class Component:
    component_id: str
    state: State = State.NEW
    revision: int = 0
    initialized: datetime | None = None
    changed: datetime | None = None
    last_success: datetime | None = None
    last_error: str | None = None
    recovery: str = "none"

    @property
    def name(self):
        return self.component_id.replace("_", " ").title()

    @property
    def health(self):
        if self.state in (State.FAILED, State.DEGRADED):
            return self.state.value
        if self.state in (State.RUNNING, State.IDLE, State.BUSY, State.PAUSED):
            return "healthy"
        return "unknown"


@dataclass(frozen=True)
class Event:
    event_id: str
    component_id: str
    previous: State
    state: State
    timestamp: datetime
    correlation_id: str
    error: str | None
    revision: int
    event_type: str = "state_changed"


class Lifecycle:
    def __init__(self):
        self._lock = threading.Lock()
        self._components = {}
        self._events = deque(maxlen=512)
        self._revision = 0

    def get(self, key):
        with self._lock:
            return self._components.get(key, Component(key))

    def snapshot(self):
        with self._lock:
            rows = self._components.copy()
            events = tuple(self._events)
        app = rows.get("application", Component("application")).state
        failed = tuple(k for k, v in rows.items() if v.state == State.FAILED)
        degraded = tuple(k for k, v in rows.items() if v.state == State.DEGRADED)
        active = (State.RUNNING, State.BUSY, State.RECOVERING, State.INITIALIZING)
        return dict(
            overall=State.DEGRADED if app == State.RUNNING and (failed or degraded) else app,
            components=rows,
            running=tuple(k for k, v in rows.items() if v.state in active),
            failed=failed,
            degraded=degraded,
            events=events,
        )

    def set(self, key, state, *, expected=None, correlation="", error=None):
        with self._lock:
            old = self._components.get(key, Component(key))
            if expected is not None and expected != old.revision:
                return None
            now = datetime.now(timezone.utc)
            success = state in (State.RUNNING, State.IDLE)
            failed = state in (State.FAILED, State.DEGRADED)
            recovery = old.recovery
            if state == State.RECOVERING:
                recovery = "recovering"
            elif failed:
                recovery = "failed" if recovery == "recovering" else "needed"
            elif success and recovery in ("recovering", "needed", "failed"):
                recovery = "recovered"
            initialized = now if state == State.INITIALIZING else old.initialized or now
            message = type(error).__name__ if error is not None else ("OperationFailed" if failed else None)
            self._revision += 1
            self._components[key] = Component(
                key,
                state,
                self._revision,
                initialized,
                now,
                now if success else old.last_success,
                None if success else message or old.last_error,
                recovery,
            )
            self._events.append(
                Event(uuid.uuid4().hex, key, old.state, state, now, correlation, message, self._revision)
            )
            return self._revision

    @contextmanager
    def operation(self, key, start=State.BUSY, end=State.IDLE, correlation=""):
        if start == State.INITIALIZING and self.get(key).state in (State.FAILED, State.DEGRADED):
            start = State.RECOVERING
        revision = self.set(key, start, correlation=correlation)
        try:
            yield
        except BaseException as exc:
            self.set(key, State.FAILED, expected=revision, correlation=correlation, error=exc)
            raise
        else:
            self.set(key, end, expected=revision, correlation=correlation)


lifecycle = Lifecycle()
