"""Process-local health snapshots. No user text, exception messages or I/O under lock."""

import re
import threading
import uuid
from collections import deque
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_SNAPSHOT_KEYS = ("overall", "components", "running", "failed", "degraded")
_SEQ_TYPES = (tuple, list, set, frozenset)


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


_VALID_STATES = frozenset(s.value for s in State)


def _unavailable_summary() -> dict:
    return {
        "available": False,
        "overall": "unknown",
        "counts": {"total": 0, "running": 0, "degraded": 0, "failed": 0},
        "degraded": [],
        "failed": [],
    }


def _safe_ids(items) -> tuple[list[str], int]:
    if not isinstance(items, _SEQ_TYPES):
        return [], 0
    safe: set[str] = set()
    total = 0
    for item in items:
        if isinstance(item, str) and _SAFE_ID_RE.match(item):
            if item not in safe:
                safe.add(item)
                total += 1
        else:
            total += 1
    return sorted(safe), total


def summarize_snapshot(snapshot) -> dict:
    """Return a JSON-safe, text-free summary of a lifecycle snapshot."""
    if not isinstance(snapshot, Mapping) or not snapshot:
        return _unavailable_summary()
    if not any(k in snapshot for k in _SNAPSHOT_KEYS):
        return _unavailable_summary()
    raw_overall = snapshot.get("overall")
    if isinstance(raw_overall, State):
        overall = raw_overall.value
    elif isinstance(raw_overall, str) and raw_overall in _VALID_STATES:
        overall = raw_overall
    else:
        overall = "unknown"
    degraded_ids, degraded_count = _safe_ids(snapshot.get("degraded"))
    failed_ids, failed_count = _safe_ids(snapshot.get("failed"))
    if overall == State.RUNNING.value and (failed_count or degraded_count):
        overall = State.DEGRADED.value
    components = snapshot.get("components")
    running = snapshot.get("running")
    return {
        "available": True,
        "overall": overall,
        "counts": {
            "total": len(components) if isinstance(components, Mapping) else 0,
            "running": len(running) if isinstance(running, _SEQ_TYPES) else 0,
            "degraded": degraded_count,
            "failed": failed_count,
        },
        "degraded": degraded_ids,
        "failed": failed_ids,
    }


def health_summary(snapshot_getter=None) -> dict:
    """Safely read and summarize lifecycle.snapshot() without raising."""
    try:
        snap = snapshot_getter() if snapshot_getter is not None else lifecycle.snapshot()
        return summarize_snapshot(snap)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.lifecycle:210", _nikki_exc)
        return _unavailable_summary()


lifecycle = Lifecycle()
