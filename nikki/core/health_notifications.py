"""Background component failure, degraded-state, and recovery notifications (P7-R3-05).

Monitors ``nikki.core.lifecycle`` snapshots (and repeated ``_background_step``
failures from ``nikki.ui.bubble``) and delivers concise, rate-limited,
non-intrusive toast notifications through ``nikki.ui.ui_toast.post()``.

Design guarantees:
  - Zero new dependencies; lazy imports keep core headless and Qt-optional.
  - Never blocks background execution (only emits a queued Qt signal via
    ``ui_toast.post``).
  - Never exposes exception messages, stack traces, credentials, paths, or
    user text.
  - Deduplicates repeated failures, suppresses rapid failure/recovery flapping
    via per-component cooldowns, caps burst notifications per cycle, and
    resets state cleanly after recovery.
  - Respects ``NIKKI_HEALTH_NOTIFICATIONS`` and defers notifications during
    active conversations, voice listening/speaking, mute, meetings, and deep
    focus instead of interrupting the user.
  - Single daemon monitoring thread with duplicate-start prevention and
    idempotent shutdown registered via ``atexit``.
"""
from __future__ import annotations

import atexit
import logging
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from nikki.core import lifecycle as lifecycle_mod
from nikki.core.redact import redact_sensitive, redact_text

DEFAULT_POLL_INTERVAL_S = 5.0
MIN_POLL_INTERVAL_S = 1.0
MAX_POLL_INTERVAL_S = 60.0
DEFAULT_FAILURE_THRESHOLD = 3
DEFAULT_COOLDOWN_S = 300.0
DEFAULT_RETRY_BACKOFF_S = 15.0
MAX_PER_CYCLE_TOASTS = 2
MAX_TITLE_LEN = 80
MAX_BODY_LEN = 200
MAX_GROUPED_NAMES = 3

SETTING_NAME = "NIKKI_HEALTH_NOTIFICATIONS"

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_CONTROL_WS_RE = re.compile(r"[\r\n\t\x00-\x1f\x7f]+")
_STEP_GATED_PREFIXES = ("reminder_",)

_HEALTHY_STATES = frozenset({"running", "idle", "busy", "paused"})
_BAD_STATES = frozenset({"degraded", "failed"})

_COMPONENT_LABELS: dict[str, str] = {
    "application": "Nikki",
    "worker": "Background worker",
    "scheduler": "Reminder scheduler",
    "housekeeping": "Background housekeeping",
    "local_model": "Local AI model",
    "browser": "Browser helper",
    "agent_browser": "Agent browser",
    "agent_action": "Agent action",
    "computer_use": "Computer use",
    "startup_recovery": "Startup recovery",
    "work_state_recovery": "Work state recovery",
    "music": "Music sense",
    "notifications": "Notification listener",
    "context": "Desktop context",
    "window_watch": "Window watcher",
    "session_watch": "Session watcher",
    "dev_watch": "Developer watcher",
    "weather_watch": "Weather watcher",
    "proactive_vision": "Proactive vision",
    "reminder_recovery": "Reminder recovery",
    "reminder_due": "Reminder check",
    "reminder_retry": "Reminder retry",
    "reminder_missed": "Missed reminder sync",
    "reminder_agenda": "Reminder queue",
    "reminder_restore_ack": "Reminder acknowledgement",
    "reminder_remove_stale": "Reminder cleanup",
    "reminder_startup_missed": "Startup missed reminders",
    "reminder_startup_agenda": "Startup reminder queue",
}

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class NotificationPayload:
    """Immutable, sanitized notification message delivered to the UI."""

    title: str
    text: str
    icon: str
    tone: str
    ms: int
    kind: str  # "failed" | "degraded" | "recovered"
    components: tuple[str, ...]


@dataclass
class _ComponentTracker:
    observed_state: str | None = None
    notified_state: str | None = None  # "degraded" | "failed" | None
    pending_state: str | None = None  # "degraded" | "failed" | None
    pending_recovery: bool = False
    last_alert_at: float | None = None
    last_recovery_at: float | None = None
    next_retry_at: float = 0.0
    consecutive_failures: int = 0
    step_alert_active: bool = False


def sanitize_text(value: Any, *, max_len: int) -> str:
    """Redact secrets/PII, collapse whitespace/control chars, and clamp length."""
    text = str(value or "")
    text = redact_text(text)
    text = redact_sensitive(text)
    text = _CONTROL_WS_RE.sub(" ", text).strip()
    if len(text) > max_len:
        text = text[: max(0, max_len - 1)].rstrip() + "…"
    return text


def component_label(component_id: Any) -> str:
    """Return a concise, safe user-facing label for a lifecycle component ID."""
    if not isinstance(component_id, str) or not _SAFE_ID_RE.match(component_id):
        return "Background component"
    known = _COMPONENT_LABELS.get(component_id)
    if known:
        return known
    pretty = component_id.replace("_", " ").replace("-", " ").replace(".", " ").strip().capitalize()
    return sanitize_text(pretty or "Background component", max_len=48)


def _safe_comp_key(component_id: Any) -> str:
    if isinstance(component_id, str) and _SAFE_ID_RE.match(component_id):
        return component_id
    return "background_component"


def _clamp_interval(value: float) -> float:
    try:
        val = float(value)
    except (TypeError, ValueError):
        return DEFAULT_POLL_INTERVAL_S
    if val <= 0 or val != val:
        return DEFAULT_POLL_INTERVAL_S
    return min(MAX_POLL_INTERVAL_S, max(MIN_POLL_INTERVAL_S, val))


def _default_enabled() -> bool:
    try:
        from nikki.core import settings

        return bool(settings.get_bool(SETTING_NAME, True))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.health_notifications:161", _nikki_exc)
        return True


def _default_notify(title: str, text: str, icon: str, tone: str, ms: int) -> bool:
    try:
        from nikki.ui import ui_toast

        return bool(ui_toast.post(title, text, icon=icon, tone=tone, ms=ms))
    except Exception as exc:
        _LOG.warning("health_notification_delivery_error: %s", type(exc).__name__)
        return False


def _default_snapshot() -> dict[str, Any]:
    return lifecycle_mod.lifecycle.snapshot()


def _format_grouped_names(component_ids: list[str]) -> str:
    labels: list[str] = []
    seen: set[str] = set()
    for cid in component_ids:
        label = component_label(cid)
        if label not in seen:
            seen.add(label)
            labels.append(label)
    shown = labels[:MAX_GROUPED_NAMES]
    extra = len(labels) - len(shown)
    text = ", ".join(shown)
    return f"{text} (+{extra} more)" if extra > 0 else text


def _build_payload(kind: str, component_ids: list[str]) -> NotificationPayload:
    ids = tuple(component_ids)
    if len(ids) == 1:
        label = component_label(ids[0])
        if kind == "failed":
            title = f"{label} failed"
            text = "A background error occurred. Open Nikki Hub → Runtime to check health."
            icon, tone, ms = "warning", "red", 7000
        elif kind == "degraded":
            title = f"{label} degraded"
            text = "This component is having trouble. Open Nikki Hub → Runtime to check health."
            icon, tone, ms = "warning", "orange", 6000
        else:
            title = f"{label} recovered"
            text = "This component is working normally again."
            icon, tone, ms = "check", "green", 5000
    else:
        names = _format_grouped_names(list(ids))
        if kind == "failed":
            title = f"{len(ids)} background components failed"
            text = f"{names}. Open Nikki Hub → Runtime to check health."
            icon, tone, ms = "warning", "red", 7500
        elif kind == "degraded":
            title = f"{len(ids)} background components degraded"
            text = f"{names}. Open Nikki Hub → Runtime to check health."
            icon, tone, ms = "warning", "orange", 6500
        else:
            title = f"{len(ids)} background components recovered"
            text = f"{names} are working normally again."
            icon, tone, ms = "check", "green", 5000
    return NotificationPayload(
        title=sanitize_text(title, max_len=MAX_TITLE_LEN),
        text=sanitize_text(text, max_len=MAX_BODY_LEN),
        icon=icon,
        tone=tone,
        ms=ms,
        kind=kind,
        components=ids,
    )


def should_defer_for_worker(worker: Any, *, now: datetime | None = None, tts_mod: Any = None) -> bool:
    """Return True when delivering a toast would interrupt an active conversation or quiet state."""
    if worker is not None:
        try:
            if getattr(worker, "_in_conversation", False) or getattr(worker, "_listening", False):
                return True
            typed_pending = getattr(worker, "_typed_pending", None)
            if callable(typed_pending) and typed_pending():
                return True
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.health_notifications:243", _nikki_exc)
        state = getattr(worker, "state", None)
        if state is not None:
            try:
                if (
                    getattr(state, "muted", False)
                    or getattr(state, "muted_by_meeting", False)
                    or getattr(state, "meeting", None)
                ):
                    return True
                focus_until = getattr(state, "focus_until", None)
                if focus_until is not None and (datetime.now() if now is None else now) < focus_until:
                    return True
                focus_mode = getattr(state, "focus_mode", None) or getattr(
                    getattr(state, "context", None), "focus_mode", None
                )
                if focus_mode in ("fullscreen", "video"):
                    return True
                situation = getattr(state, "situation", None)
                if situation is not None and getattr(situation, "focus_state", None) == "deep":
                    return True
                availability = getattr(state, "availability", None)
                if availability is not None and getattr(availability, "away", False):
                    return True
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.health_notifications:268", _nikki_exc)
    try:
        mod = tts_mod if tts_mod is not None else sys.modules.get("nikki.interaction.tts")
        if mod is not None and (
            getattr(mod, "is_speaking", lambda: False)() or getattr(mod, "is_busy", lambda: False)()
        ):
            return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.health_notifications:276", _nikki_exc)
    return False


def _extract_component_states(snapshot: Any) -> dict[str, str] | None:
    """Safely extract ``{safe_component_id: state_value}`` from a lifecycle snapshot."""
    if not isinstance(snapshot, Mapping) or not snapshot:
        return None
    states: dict[str, str] = {}
    has_recognized = False
    raw_components = snapshot.get("components")
    if isinstance(raw_components, Mapping):
        has_recognized = True
        for comp_id, comp in raw_components.items():
            key = _safe_comp_key(comp_id)
            raw_state = getattr(comp, "state", None)
            if raw_state is None and isinstance(comp, Mapping):
                raw_state = comp.get("state")
            value = raw_state.value if isinstance(raw_state, lifecycle_mod.State) else raw_state
            if isinstance(value, str):
                lower = value.strip().lower()
                if lower in _HEALTHY_STATES or lower in _BAD_STATES:
                    # Never let a malformed ID overwrite a real failed state.
                    prev = states.get(key)
                    if prev == "failed" or (prev == "degraded" and lower != "failed"):
                        continue
                    states[key] = lower
    for bucket in ("degraded", "failed"):
        items = snapshot.get(bucket)
        if isinstance(items, (tuple, list, set, frozenset)):
            has_recognized = True
            for comp_id in items:
                key = _safe_comp_key(comp_id)
                if states.get(key) != "failed":
                    states[key] = bucket
    if not has_recognized and "overall" not in snapshot and "running" not in snapshot:
        return None
    return states


def _is_step_gated(comp_id: str) -> bool:
    return any(comp_id.startswith(prefix) for prefix in _STEP_GATED_PREFIXES)


class HealthNotificationMonitor:
    """Thread-safe monitor turning lifecycle health transitions into concise toasts."""

    def __init__(
        self,
        *,
        snapshot_getter: Callable[[], Any] | None = None,
        notifier: Callable[[str, str, str, str, int], Any] | None = None,
        is_enabled: Callable[[], bool] | None = None,
        is_busy: Callable[[], bool] | None = None,
        interval_s: float = DEFAULT_POLL_INTERVAL_S,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        retry_backoff_s: float = DEFAULT_RETRY_BACKOFF_S,
        clock: Callable[[], float] | None = None,
        stop_event: threading.Event | None = None,
        lifecycle_instance: Any | None = None,
    ) -> None:
        self._snapshot_getter = _default_snapshot if snapshot_getter is None else snapshot_getter
        self._notifier = _default_notify if notifier is None else notifier
        self._is_enabled = _default_enabled if is_enabled is None else is_enabled
        self._is_busy = (lambda: False) if is_busy is None else is_busy
        self._interval_s = _clamp_interval(interval_s)
        self._failure_threshold = max(1, int(failure_threshold))
        self._cooldown_s = max(0.0, float(cooldown_s))
        self._retry_backoff_s = max(0.0, float(retry_backoff_s))
        self._clock = time.monotonic if clock is None else clock
        self._stop_event = threading.Event() if stop_event is None else stop_event
        self._lifecycle = lifecycle_mod.lifecycle if lifecycle_instance is None else lifecycle_instance

        self._lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._trackers: dict[str, _ComponentTracker] = {}

    @property
    def interval_s(self) -> float:
        return self._interval_s

    def configure(
        self,
        *,
        is_busy: Callable[[], bool] | None = None,
        is_enabled: Callable[[], bool] | None = None,
    ) -> None:
        """Attach runtime callbacks (conversation/focus check, preference check)."""
        with self._lock:
            if is_busy is not None:
                self._is_busy = is_busy
            if is_enabled is not None:
                self._is_enabled = is_enabled

    def is_running(self) -> bool:
        with self._state_lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        """Start the single daemon monitoring thread if not already running."""
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            thread = threading.Thread(
                target=self._loop,
                name="nikki-health-monitor",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return True

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the monitoring thread to stop and wait cleanly for exit."""
        with self._state_lock:
            thread = self._thread
            self._stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, float(timeout)))
        with self._state_lock:
            if self._thread is thread and (thread is None or not thread.is_alive()):
                self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self.check_now()
            if self._stop_event.wait(self._interval_s):
                break

    def _preferences_allow(self) -> bool:
        try:
            return bool(self._is_enabled())
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.health_notifications:412", _nikki_exc)
            return True

    def _conversation_busy(self) -> bool:
        try:
            return bool(self._is_busy())
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.health_notifications:418", _nikki_exc)
            return False

    def _can_send_alert(self, tracker: _ComponentTracker, target_state: str, now: float) -> bool:
        if tracker.notified_state == target_state:
            return False
        # Escalating degraded -> failed is a new worse state and notifies right away.
        if tracker.notified_state == "degraded" and target_state == "failed":
            return True
        if tracker.notified_state == "failed" and target_state == "degraded":
            return False
        if tracker.last_alert_at is not None and (now - tracker.last_alert_at) < self._cooldown_s:
            return False
        return True

    def _apply_observation_locked(self, comp_id: str, new_state: str, now: float) -> None:
        tracker = self._trackers.setdefault(comp_id, _ComponentTracker())
        tracker.observed_state = new_state

        if new_state in _BAD_STATES:
            tracker.pending_recovery = False
            if tracker.notified_state is None:
                if self._can_send_alert(tracker, new_state, now):
                    tracker.pending_state = new_state
            elif tracker.notified_state == "degraded" and new_state == "failed":
                tracker.pending_state = "failed"
            else:
                # Already notified for this (or worse) state; clear any stale pending alert.
                tracker.pending_state = None
            return

        # Healthy state observed.
        tracker.pending_state = None
        if tracker.notified_state in _BAD_STATES:
            tracker.pending_recovery = True
        else:
            tracker.pending_recovery = False

    def _collect_batches_locked(self, now: float) -> list[NotificationPayload]:
        failed: list[str] = []
        degraded: list[str] = []
        recovered: list[str] = []

        for comp_id in sorted(self._trackers):
            tracker = self._trackers[comp_id]
            if now < tracker.next_retry_at:
                continue
            if tracker.pending_state == "failed":
                failed.append(comp_id)
            elif tracker.pending_state == "degraded":
                degraded.append(comp_id)
            elif tracker.pending_recovery:
                recovered.append(comp_id)

        payloads: list[NotificationPayload] = []
        for kind, ids in (("failed", failed), ("degraded", degraded), ("recovered", recovered)):
            if not ids:
                continue
            if len(ids) > MAX_PER_CYCLE_TOASTS:
                payloads.append(_build_payload(kind, ids))
            else:
                for cid in ids:
                    payloads.append(_build_payload(kind, [cid]))
        return payloads

    def _deliver_payloads(self, payloads: list[NotificationPayload]) -> int:
        delivered = 0
        for payload in payloads:
            ok = False
            raised = False
            try:
                result = self._notifier(payload.title, payload.text, payload.icon, payload.tone, payload.ms)
                ok = True if result is None else bool(result)
            except Exception as exc:
                raised = True
                _LOG.warning("health_notification_delivery_failed: %s", type(exc).__name__)
            now = self._clock()
            with self._lock:
                for comp_id in payload.components:
                    tracker = self._trackers.setdefault(comp_id, _ComponentTracker())
                    if ok:
                        tracker.next_retry_at = 0.0
                        if payload.kind in _BAD_STATES:
                            if tracker.pending_state == payload.kind:
                                tracker.notified_state = payload.kind
                                tracker.pending_state = None
                                tracker.last_alert_at = now
                        elif payload.kind == "recovered":
                            if tracker.pending_recovery:
                                tracker.notified_state = None
                                tracker.pending_recovery = False
                                tracker.last_recovery_at = now
                    elif raised:
                        tracker.next_retry_at = now + self._retry_backoff_s
            if ok:
                delivered += 1
        return delivered

    def check_now(self) -> int:
        """Poll lifecycle state once and deliver any due notifications. Returns count sent."""
        try:
            snap = self._snapshot_getter()
        except Exception as exc:
            _LOG.debug("health_notification_snapshot_unavailable: %s", type(exc).__name__)
            return 0

        states = _extract_component_states(snap)
        if states is None:
            return 0

        now = self._clock()
        enabled = self._preferences_allow()
        busy = self._conversation_busy() if enabled else False

        with self._lock:
            for comp_id, state_val in states.items():
                if _is_step_gated(comp_id):
                    tracker = self._trackers.get(comp_id)
                    if state_val == "degraded" or (
                        state_val == "failed" and tracker is not None and tracker.step_alert_active
                    ):
                        # Treat step-gated failures as degraded so transient
                        # lifecycle.operation() exits never escalate mid-step.
                        self._apply_observation_locked(comp_id, "degraded", now)
                    elif state_val in _HEALTHY_STATES and tracker is not None and tracker.notified_state is not None:
                        self._apply_observation_locked(comp_id, state_val, now)
                    continue
                self._apply_observation_locked(comp_id, state_val, now)

            if not enabled:
                # Clear pending notifications when the user disabled alerts so
                # stale alerts do not fire later, while keeping observed state.
                for tracker in self._trackers.values():
                    tracker.pending_state = None
                    tracker.pending_recovery = False
                return 0

            if busy:
                # Keep pending transitions queued until the conversation ends.
                return 0

            payloads = self._collect_batches_locked(now)

        if not payloads:
            return 0
        return self._deliver_payloads(payloads)

    def record_step_failure(self, component_id: str, error: BaseException | None = None) -> bool:
        """Track a repeated background step failure; mark DEGRADED and notify at threshold."""
        key = _safe_comp_key(component_id)
        now = self._clock()
        reached = False
        with self._lock:
            tracker = self._trackers.setdefault(key, _ComponentTracker())
            tracker.consecutive_failures += 1
            if tracker.consecutive_failures >= self._failure_threshold:
                reached = True
                tracker.step_alert_active = True
                self._apply_observation_locked(key, "degraded", now)

        if reached:
            try:
                if self._lifecycle is not None:
                    self._lifecycle.set(key, lifecycle_mod.State.DEGRADED, error=error)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.health_notifications:582", _nikki_exc)
            if not self._preferences_allow():
                with self._lock:
                    tracker = self._trackers.get(key)
                    if tracker is not None:
                        tracker.pending_state = None
                        tracker.pending_recovery = False
                return False
            if self._conversation_busy():
                return False
            with self._lock:
                tracker = self._trackers.get(key)
                if tracker is None or tracker.pending_state != "degraded" or now < tracker.next_retry_at:
                    return False
            payload = _build_payload("degraded", [key])
            return self._deliver_payloads([payload]) > 0
        return False

    def record_step_success(self, component_id: str) -> bool:
        """Reset consecutive failure count and notify recovery if previously alerted."""
        key = _safe_comp_key(component_id)
        now = self._clock()
        should_flush = False
        with self._lock:
            tracker = self._trackers.get(key)
            if tracker is None:
                return False
            tracker.consecutive_failures = 0
            was_active = tracker.step_alert_active or tracker.notified_state is not None
            tracker.step_alert_active = False
            if was_active:
                self._apply_observation_locked(key, "idle", now)
                should_flush = tracker.pending_recovery

        if not should_flush:
            return False
        if not self._preferences_allow():
            with self._lock:
                tracker = self._trackers.get(key)
                if tracker is not None:
                    tracker.pending_recovery = False
            return False
        if self._conversation_busy():
            return False
        payload = _build_payload("recovered", [key])
        return self._deliver_payloads([payload]) > 0


_SINGLETON_LOCK = threading.Lock()
_SINGLETON: HealthNotificationMonitor | None = None


def get_monitor() -> HealthNotificationMonitor:
    """Return the process-wide shared ``HealthNotificationMonitor`` (does not auto-start)."""
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = HealthNotificationMonitor()
        return _SINGLETON


def start_monitor(
    *,
    is_busy: Callable[[], bool] | None = None,
    is_enabled: Callable[[], bool] | None = None,
) -> HealthNotificationMonitor:
    """Configure and start the shared background health notification monitor."""
    monitor = get_monitor()
    monitor.configure(is_busy=is_busy, is_enabled=is_enabled)
    monitor.start()
    return monitor


def stop_monitor(timeout: float = 2.0) -> None:
    """Stop the shared background health notification monitor cleanly."""
    with _SINGLETON_LOCK:
        monitor = _SINGLETON
    if monitor is not None:
        monitor.stop(timeout=timeout)


def record_step_failure(component_id: str, error: BaseException | None = None) -> bool:
    """Convenience helper for ``_background_step`` failure tracking."""
    try:
        return get_monitor().record_step_failure(component_id, error=error)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.health_notifications:668", _nikki_exc)
        return False


def record_step_success(component_id: str) -> bool:
    """Convenience helper for ``_background_step`` recovery tracking."""
    try:
        return get_monitor().record_step_success(component_id)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.health_notifications:676", _nikki_exc)
        return False


atexit.register(stop_monitor)
