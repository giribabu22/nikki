"""OS-notification reactions: opt-in, best-effort, Windows-only -- the pet
comments when a new toast notification (email, chat message, ...) shows up
while it's idle.

This is exactly the feature the top-level README used to list as "not
implemented" because there's no clean cross-app event source on Windows
without a helper process or accessibility APIs. The honest version of that
statement is: there IS one, `winrt.windows.ui.notifications.management.
UserNotificationListener`, but it comes with real friction that a plain
`pip install` can't paper over:

  - It needs the `winrt-Windows.UI.Notifications.Management` /
    `winrt-Windows.Foundation` packages, which aren't in the core
    requirements.txt (see the comment there) -- this module imports them
    lazily so their absence never breaks anything else.
  - The FIRST time it runs, Windows pops its own "let this app access your
    notifications" consent prompt (Settings > Privacy > Notifications) --
    silently returns AccessStatus != Allowed if you say no, and this module
    then just stays quiet rather than nagging on every tick.
  - It only sees notifications that go through the modern Action Center
    (WNS/toast), not every possible app-specific popup.

Same degrade-gracefully shape as music_sense.py: `available()` gates
platform+import, everything else is best-effort and never raises out of the
monitor thread.
"""
from __future__ import annotations

import os
import threading

_POLL_INTERVAL_S = 3.0
_MAX_TEXT_LEN = 120


def enabled() -> bool:
    return os.getenv("NIKKI_NOTIFICATIONS", "false").strip().lower() == "true"


def available() -> bool:
    return os.name == "nt"


def _make_listener():
    """Lazily builds and requests access for a UserNotificationListener.
    Returns None on any missing dependency, platform mismatch, or denied/
    unsupported access -- callers treat that the same as "nothing to do"."""
    if not available():
        return None
    try:
        from winrt.windows.ui.notifications.management import (
            UserNotificationListener,
            UserNotificationListenerAccessStatus,
        )
    except ImportError:
        return None
    try:
        listener = UserNotificationListener.get_current()
        status = listener.request_access_async().get()
        if status != UserNotificationListenerAccessStatus.ALLOWED:
            return None
        return listener
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.notifications:63", _nikki_exc)
        return None


def _extract_text(notification) -> str | None:
    """Pulls the toast's visible text out of a UserNotification's XML toast
    binding. Returns None if the shape isn't what's expected (a different
    notification kind, or the app changed its template) -- best-effort, not
    a hard requirement."""
    try:
        binding = notification.notification.visual.bindings[0]
        parts = [el.text for el in binding.get_text_elements() if el.text]
        return " -- ".join(p.strip() for p in parts if p and p.strip())[:_MAX_TEXT_LEN] or None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.notifications:76", _nikki_exc)
        return None


class NotificationMonitor:
    """Background thread that polls for new toast notifications and keeps a
    thread-safe queue of short "app: text" summaries. Call start() from the
    UI; the pet drains pending() to decide whether to react. Uses a thread
    (like MusicMonitor) so WinRT calls never block Qt's main thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: list[str] = []
        self._seen_ids: set[int] = set()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def pop_one(self) -> str | None:
        """Pops and returns the oldest queued notification summary, or None
        if the queue is empty. One-at-a-time (rather than draining the whole
        queue) so a UI-side reaction cooldown can space reactions out over
        several ticks instead of only ever reacting to the newest of a
        burst and losing the rest."""
        with self._lock:
            return self._pending.pop(0) if self._pending else None

    def start(self) -> None:
        if self._thread is not None or not enabled():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def _run(self) -> None:
        try:
            from comtypes import CoInitialize, CoUninitialize

            CoInitialize()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.notifications:120", _nikki_exc)
        listener = _make_listener()
        if listener is None:
            return
        try:
            while not self._stop.wait(_POLL_INTERVAL_S):
                self._poll_once(listener)
        finally:
            try:
                from comtypes import CoUninitialize

                CoUninitialize()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.notifications:133", _nikki_exc)

    def _poll_once(self, listener) -> None:
        try:
            from winrt.windows.ui.notifications.management import NotificationKinds

            notifications = listener.get_notifications_async(NotificationKinds.TOAST).get()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.notifications:141", _nikki_exc)
            return
        new_summaries = []
        current_ids = set()
        try:
            for notification in notifications:
                current_ids.add(notification.id)
                if notification.id in self._seen_ids:
                    continue
                text = _extract_text(notification)
                if text:
                    new_summaries.append(text)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.notifications:153", _nikki_exc)
            return
        self._seen_ids = current_ids
        if new_summaries:
            with self._lock:
                self._pending.extend(new_summaries)
