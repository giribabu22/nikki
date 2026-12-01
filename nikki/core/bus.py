"""App-wide event bus (Phase 0 of the living-companion roadmap).

Generalizes ui.py's old `_Signals(QObject)` pattern into named events with
keyword payloads: ``publish("state_changed", status="thinking")`` /
``subscribe("state_changed", callback)``. One underlying Qt signal carries
(name, payload) and ``_dispatch`` routes it to the registered callbacks, so
the bus keeps the exact threading property the old signals had: publish() is
safe to call from the worker thread, and Qt delivers the event to the bus's
owning thread (the Qt main thread) via its normal queued-connection rule.
Callbacks therefore always run on the thread that owns the bus -- the same
guarantee the old state_changed signal gave Bubble._apply_status.

Subscriptions are expected to be registered at startup on the main thread; a
small lock still guards the subscriber dict so an out-of-band subscribe or
unsubscribe can't corrupt an in-flight dispatch.

Phase 0 events:
  - "state_changed"   payload {"status": "idle"|"listening"|"thinking"}
  - "quit_requested"  no payload
  - "proximity" / "music" / "presence"  (idle reactions, published by
    Bubble's per-tick checks *in addition to* their existing direct behavior;
    "notification" was folded into DesktopContext in Phase 4 -- see below)
  - "tap" (bubble tapped), "drag" / "teased" (picked up; repeated pickups)
  - "background_tick" (every 60s worker tick) / "ignored" (ignored-decay
    applied on a tick)
  - "game_win" / "game_loss" (published by commands.py's _play_game after
    every mini-game, win or lose/tie -- drives the celebrate/troll reactions
    in reactions.py)
  - "battery_low" (Phase 4: published by DesktopContext.poll_battery on the
    60s worker tick when BatteryMonitor._low_warned changes -- a wrap, since
    battery.py stays as-is -- so the mood engine can lean toward
    nervous/sleepy)
  - "music_state" / "presence_state" / "app_focused" (Phase 4: DesktopContext
    republishes each sensor's state change, deduplicated, on its ~3s poll)
  - "notification" (Phase 4: now published by DesktopContext when the
    NotificationMonitor queue has a new toast, instead of Bubble polling)
  - "habit_detected" (Phase 5: MemoryStore fires when a learned routine
    recurs or its usual hour rolls around; payload {"event", "value",
    "hour"})
  - "routine_transition" (Phase 7: RoutineScheduler fires once per daily
    hour-bucket boundary crossing -- night/morning/midday/evening/
    late_evening, the same buckets moods.py uses; payload {"from_bucket",
    "to_bucket"}. Bubble speaks a wake/sleep quip for it.)
  - "click" / "double_click" (Phase 9: a tap on the pet, or two taps within
    half a second -- the reaction registry's visual flourishes, jump and
    surprised)
  - "meeting_started" (Phase 9: a scheduled meeting's window opened and
    Nikki joined it; payload {"text": meeting name}. The reaction registry
    switches the pet to quiet mode.)
  - "window_moved" (Phase 12: WindowMoveWatcher fires when a visible window
    moves or resizes; payload {"title"}. The reaction registry plays the
    lose-balance/slide flourish.)

Phase 9: the reaction *response* events (proximity/music/presence/
notification/drag/teased/click/double_click/meeting_started) are consumed by
one dispatcher in ui.py that consults the declarative table in
nikki/avatar/reactions.py -- later phases add rows to that table, never new
if-branches in ui.py.
"""
from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from nikki.core import debug_log


class EventBus(QObject):
    _event = Signal(str, object)

    def __init__(self) -> None:
        super().__init__()
        self._subscribers: dict[str, list[Callable]] = defaultdict(list)
        self._lock = threading.Lock()
        self._event.connect(self._dispatch)

    def subscribe(self, event_name: str, callback: Callable) -> None:
        with self._lock:
            self._subscribers[event_name].append(callback)

    def unsubscribe(self, event_name: str, callback: Callable) -> None:
        with self._lock:
            try:
                self._subscribers[event_name].remove(callback)
            except ValueError:
                pass

    def publish(self, event_name: str, **payload) -> None:
        """Fire an event. Thread-safe: from the worker thread this emits the
        underlying Qt signal, which Qt delivers queued onto the bus's owning
        (main) thread; from the main thread it's a direct synchronous call."""
        self._event.emit(event_name, payload)

    def _dispatch(self, event_name: str, payload: dict) -> None:
        with self._lock:
            callbacks = list(self._subscribers.get(event_name, ()))
        for callback in callbacks:
            # One failing subscriber must not starve the others subscribed to
            # the same event, or raise out of publish() / Qt's signal delivery.
            try:
                callback(**payload)
            except Exception as exc:
                handler = getattr(callback, "__qualname__", repr(callback))
                error = f"{type(exc).__name__}: {exc}"
                print(f"Nikki: a {event_name!r} handler failed ({handler}: {error})", flush=True)
                debug_log.log("bus", event=event_name, handler=handler, error=error)
