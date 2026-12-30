"""Unified Live Computer Session FSM and concise active-operation narration.

Connects Voice, Text, and Visual/Direct inputs under one thread-safe session
state contract without bypassing Nikki's Gateway, ApprovalBroker, or Rust
execution engine. Only non-secret state/event names are kept in history.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Mapping, Optional

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s]+|/(?:home|Users|tmp|var|etc)/[^\s]+")
_SECRET_RE = re.compile(
    r"\b(?:password|passwd|pwd|otp|cvv|cvc|pin|token|secret|api[_ -]?key|bearer)\S*",
    re.IGNORECASE,
)

MAX_NARRATION_CHARS = 80
ALLOWED_MODALITIES = frozenset({"voice", "text", "visual"})


class SessionState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    UNDERSTANDING = "UNDERSTANDING"
    PLANNING = "PLANNING"
    AUTHORIZING = "AUTHORIZING"
    EXECUTING = "EXECUTING"
    OBSERVING = "OBSERVING"
    VERIFYING = "VERIFYING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    CONTINUING = "CONTINUING"
    COMPLETED = "COMPLETED"
    PAUSED = "PAUSED"
    INTERRUPTED = "INTERRUPTED"
    USER_TAKEOVER = "USER_TAKEOVER"
    FAILED = "FAILED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


# Always-allowed safety exits from any active non-IDLE state.
_SAFETY_TARGETS = frozenset({
    SessionState.PAUSED,
    SessionState.INTERRUPTED,
    SessionState.USER_TAKEOVER,
    SessionState.FAILED,
    SessionState.IDLE,
})

SESSION_TRANSITIONS: dict[SessionState, frozenset[SessionState]] = {
    SessionState.IDLE: frozenset({
        SessionState.LISTENING,
        SessionState.UNDERSTANDING,
        SessionState.PLANNING,
        SessionState.AUTHORIZING,
    }),
    SessionState.LISTENING: frozenset({SessionState.UNDERSTANDING, *_SAFETY_TARGETS}),
    SessionState.UNDERSTANDING: frozenset({
        SessionState.PLANNING,
        SessionState.AUTHORIZING,
        SessionState.WAITING_FOR_USER,
        SessionState.COMPLETED,
        *_SAFETY_TARGETS,
    }),
    SessionState.PLANNING: frozenset({
        SessionState.AUTHORIZING,
        SessionState.VERIFYING,
        SessionState.WAITING_FOR_USER,
        SessionState.RECOVERY_REQUIRED,
        SessionState.COMPLETED,
        *_SAFETY_TARGETS,
    }),
    SessionState.AUTHORIZING: frozenset({
        SessionState.EXECUTING,
        SessionState.WAITING_FOR_USER,
        SessionState.CONTINUING,
        *_SAFETY_TARGETS,
    }),
    SessionState.EXECUTING: frozenset({
        SessionState.OBSERVING,
        SessionState.VERIFYING,
        SessionState.RECOVERY_REQUIRED,
        SessionState.COMPLETED,
        *_SAFETY_TARGETS,
    }),
    SessionState.OBSERVING: frozenset({
        SessionState.VERIFYING,
        SessionState.PLANNING,
        SessionState.RECOVERY_REQUIRED,
        *_SAFETY_TARGETS,
    }),
    SessionState.VERIFYING: frozenset({
        SessionState.CONTINUING,
        SessionState.COMPLETED,
        SessionState.RECOVERY_REQUIRED,
        SessionState.WAITING_FOR_USER,
        *_SAFETY_TARGETS,
    }),
    SessionState.WAITING_FOR_USER: frozenset({
        SessionState.AUTHORIZING,
        SessionState.CONTINUING,
        SessionState.UNDERSTANDING,
        *_SAFETY_TARGETS,
    }),
    SessionState.CONTINUING: frozenset({
        SessionState.PLANNING,
        SessionState.AUTHORIZING,
        SessionState.EXECUTING,
        SessionState.OBSERVING,
        SessionState.COMPLETED,
        *_SAFETY_TARGETS,
    }),
    SessionState.PAUSED: frozenset({
        SessionState.CONTINUING,
        SessionState.LISTENING,
        SessionState.UNDERSTANDING,
        SessionState.INTERRUPTED,
        SessionState.USER_TAKEOVER,
        SessionState.FAILED,
        SessionState.IDLE,
    }),
    SessionState.INTERRUPTED: frozenset({
        SessionState.UNDERSTANDING,
        SessionState.LISTENING,
        SessionState.CONTINUING,
        SessionState.IDLE,
        SessionState.FAILED,
    }),
    SessionState.USER_TAKEOVER: frozenset({
        SessionState.CONTINUING,
        SessionState.OBSERVING,
        SessionState.UNDERSTANDING,
        SessionState.INTERRUPTED,
        SessionState.IDLE,
        SessionState.FAILED,
    }),
    SessionState.RECOVERY_REQUIRED: frozenset({
        SessionState.OBSERVING,
        SessionState.PLANNING,
        SessionState.WAITING_FOR_USER,
        SessionState.CONTINUING,
        *_SAFETY_TARGETS,
    }),
    SessionState.COMPLETED: frozenset({SessionState.IDLE, SessionState.LISTENING, SessionState.UNDERSTANDING}),
    SessionState.FAILED: frozenset({SessionState.IDLE, SessionState.LISTENING, SessionState.UNDERSTANDING}),
}


class IllegalSessionTransition(RuntimeError):
    """Raised when a caller requests an invalid LiveComputerSession transition."""


@dataclass(frozen=True)
class SessionInput:
    """Normalized command/correction entering Nikki from Voice, Text, or Visual/Direct."""

    modality: str
    text: str
    target: Mapping[str, Any] = field(default_factory=dict)
    is_correction: bool = False
    ts: float = field(default_factory=time.time)


def normalize_session_input(
    modality: str,
    text: str,
    *,
    target: Optional[Mapping[str, Any]] = None,
    is_correction: bool = False,
) -> SessionInput:
    mod = str(modality or "").strip().lower()
    if mod not in ALLOWED_MODALITIES:
        raise ValueError(f"Unsupported input modality: {modality!r}")
    cleaned = " ".join(str(text or "").split())
    safe_target: dict[str, Any] = {}
    if isinstance(target, Mapping):
        for key in ("hwnd", "pid", "x", "y", "control_type", "role", "app"):
            if key in target and target[key] is not None:
                safe_target[key] = target[key]
    return SessionInput(
        modality=mod,
        text=cleaned,
        target=safe_target,
        is_correction=bool(is_correction),
    )


def _scrub_narration_text(text: str) -> str:
    raw = str(text or "").strip()
    raw = _URL_RE.sub("that page", raw)
    raw = _PATH_RE.sub("that file", raw)
    raw = _SECRET_RE.sub("[hidden]", raw)
    return " ".join(raw.split())


def format_live_narration(event: str, detail: str = "", *, max_chars: int = MAX_NARRATION_CHARS) -> str:
    """Produce a concise, secret-free spoken status line for active desktop operations."""
    kind = str(event or "").strip().lower()
    clean = _scrub_narration_text(detail)
    templates = {
        "listening": "Listening.",
        "planning": "Planning that now.",
        "authorizing": "Checking approval.",
        "waiting_for_user": clean or "Need your confirmation.",
        "executing": f"Working: {clean}." if clean else "Working on it.",
        "app_switched": f"Switched to {clean}." if clean else "Switched apps.",
        "correction_applied": f"Updated: {clean}." if clean else "Updated the plan.",
        "modal_dismissed": "Closed a popup.",
        "modal_blocked": "A dialog needs you.",
        "paused": "Paused.",
        "user_takeover": "All yours. Say resume when ready.",
        "interrupted": "Stopped.",
        "recovery": "Retrying carefully.",
        "completed": clean or "Done.",
        "failed": clean or "I stopped because something went wrong.",
    }
    msg = templates.get(kind, clean or "Working.")
    cap = max(16, int(max_chars))
    if len(msg) > cap:
        msg = msg[: cap - 1].rstrip() + "…"
    return msg


class LiveComputerSession:
    """Thread-safe unified session FSM shared across Voice, Text, and Visual modalities."""

    def __init__(self, *, max_history: int = 64) -> None:
        self._lock = threading.RLock()
        self._state = SessionState.IDLE
        self._modality = "text"
        self._active_app = ""
        self._active_task_id = ""
        self._last_narration = ""
        self._history: deque[dict[str, Any]] = deque(maxlen=max(8, int(max_history)))
        self._listeners: list[Callable[[SessionState, SessionState, str], None]] = []

    @property
    def state(self) -> SessionState:
        with self._lock:
            return self._state

    @property
    def modality(self) -> str:
        with self._lock:
            return self._modality

    @property
    def active_app(self) -> str:
        with self._lock:
            return self._active_app

    @property
    def active_task_id(self) -> str:
        with self._lock:
            return self._active_task_id

    @property
    def last_narration(self) -> str:
        with self._lock:
            return self._last_narration

    def subscribe(self, fn: Callable[[SessionState, SessionState, str], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def unsubscribe(self, fn: Callable[[SessionState, SessionState, str], None]) -> None:
        with self._lock:
            self._listeners = [cb for cb in self._listeners if cb is not fn]

    def history(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._history)

    def set_context(self, *, active_app: Optional[str] = None, task_id: Optional[str] = None, modality: Optional[str] = None) -> None:
        with self._lock:
            if active_app is not None:
                self._active_app = _scrub_narration_text(active_app)[:64]
            if task_id is not None:
                self._active_task_id = str(task_id or "")[:64]
            if modality is not None and str(modality).lower() in ALLOWED_MODALITIES:
                self._modality = str(modality).lower()

    def transition(self, new_state: SessionState, reason: str = "") -> SessionState:
        note = _scrub_narration_text(reason)[:80]
        with self._lock:
            prev = self._state
            if new_state == prev:
                return prev
            allowed = SESSION_TRANSITIONS.get(prev, frozenset())
            if new_state not in allowed:
                raise IllegalSessionTransition(f"{prev.value} -> {new_state.value} is not allowed")
            self._state = new_state
            self._history.append({
                "from": prev.value,
                "to": new_state.value,
                "reason": note,
                "modality": self._modality,
                "active_app": self._active_app,
                "ts": time.time(),
            })
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(prev, new_state, note)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.live_session:312", _nikki_exc)
        return new_state

    def accept_input(self, item: SessionInput) -> SessionState:
        with self._lock:
            self._modality = item.modality
        target = SessionState.UNDERSTANDING
        if self._state in {SessionState.EXECUTING, SessionState.OBSERVING, SessionState.VERIFYING, SessionState.PLANNING}:
            self.transition(SessionState.INTERRUPTED, "live_correction" if item.is_correction else "new_input")
        return self.transition(target, f"{item.modality}:input")

    def request_takeover(self, reason: str = "manual_control") -> SessionState:
        if self._state == SessionState.IDLE:
            return self._state
        msg = format_live_narration("user_takeover")
        with self._lock:
            self._last_narration = msg
        return self.transition(SessionState.USER_TAKEOVER, reason)

    def return_control(self, reason: str = "user_resumed") -> SessionState:
        if self._state != SessionState.USER_TAKEOVER:
            return self._state
        return self.transition(SessionState.CONTINUING, reason)

    def pause(self, reason: str = "user_pause") -> SessionState:
        if self._state in {SessionState.IDLE, SessionState.COMPLETED, SessionState.FAILED, SessionState.PAUSED}:
            return self._state
        msg = format_live_narration("paused")
        with self._lock:
            self._last_narration = msg
        return self.transition(SessionState.PAUSED, reason)

    def resume(self, reason: str = "user_resume") -> SessionState:
        if self._state not in {SessionState.PAUSED, SessionState.USER_TAKEOVER}:
            return self._state
        return self.transition(SessionState.CONTINUING, reason)

    def interrupt(self, reason: str = "stop") -> SessionState:
        if self._state in {SessionState.IDLE, SessionState.COMPLETED, SessionState.FAILED}:
            return self._state
        msg = format_live_narration("interrupted")
        with self._lock:
            self._last_narration = msg
        return self.transition(SessionState.INTERRUPTED, reason)

    def narrate(self, event: str, detail: str = "") -> str:
        msg = format_live_narration(event, detail)
        with self._lock:
            self._last_narration = msg
        return msg

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state.value,
                "modality": self._modality,
                "active_app": self._active_app,
                "active_task_id": self._active_task_id,
                "last_narration": self._last_narration,
                "history_len": len(self._history),
            }


_shared_session: Optional[LiveComputerSession] = None
_shared_lock = threading.Lock()


def shared_session() -> LiveComputerSession:
    global _shared_session
    with _shared_lock:
        if _shared_session is None:
            _shared_session = LiveComputerSession()
        return _shared_session
