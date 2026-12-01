"""Tests for nikki/core/bus.py -- the Phase 0 event bus.

The bus is Qt-backed (a QObject with one internal Signal) so publish() is
thread-safe across the worker/Qt-main-thread split, but these tests only
exercise the public contract: subscribe, publish, unsubscribe, payload
delivery. Same-thread publishes are delivered synchronously (direct Qt
connection), which is all the roadmap's Phase 0 test calls for.
"""
import pytest
from PySide6.QtCore import QCoreApplication

from nikki.core.bus import EventBus


@pytest.fixture
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def bus(app):
    return EventBus()


def test_subscribed_callback_receives_payload(bus):
    received = []

    def handler(**payload):
        received.append(payload)

    bus.subscribe("state_changed", handler)
    bus.publish("state_changed", status="thinking")
    assert received == [{"status": "thinking"}]


def test_unsubscribed_callback_not_called(bus):
    calls = []

    def handler(**payload):
        calls.append(payload)

    bus.subscribe("tap", handler)
    bus.publish("tap")
    bus.unsubscribe("tap", handler)
    bus.publish("tap")
    assert calls == [{}]  # only the publish before unsubscribe


def test_no_payload_event(bus):
    fired = []

    def handler(**payload):
        fired.append(payload)

    bus.subscribe("quit_requested", handler)
    bus.publish("quit_requested")
    assert fired == [{}]


def test_multiple_subscribers_all_receive(bus):
    seen = []
    bus.subscribe("tick", lambda **p: seen.append("a"))
    bus.subscribe("tick", lambda **p: seen.append("b"))
    bus.publish("tick")
    assert seen == ["a", "b"]


def test_different_event_names_do_not_cross(bus):
    received = []

    def handler(**payload):
        received.append(payload)

    bus.subscribe("music", handler)
    bus.publish("presence", present=True)
    assert received == []


def test_unsubscribe_missing_callback_is_safe(bus):
    bus.unsubscribe("never_subscribed", lambda **p: None)  # must not raise


def test_failing_subscriber_does_not_block_the_rest(bus):
    seen = []

    def broken(**_payload):
        raise RuntimeError("boom")

    bus.subscribe("tick", broken)
    bus.subscribe("tick", lambda **p: seen.append("after"))
    bus.publish("tick")  # must not raise out of publish()
    assert seen == ["after"]


def test_failing_subscriber_is_logged(bus):
    from nikki.core import debug_log

    def broken(**_payload):
        raise ValueError("bad payload")

    bus.subscribe("tap", broken)
    bus.publish("tap")
    entry = debug_log.recent_events(1)[-1]
    assert entry["category"] == "bus"
    assert entry["event"] == "tap"
    assert "broken" in entry["handler"]
    assert entry["error"] == "ValueError: bad payload"
