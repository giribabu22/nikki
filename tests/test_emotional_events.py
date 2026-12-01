"""Tests for nikki/ai/emotional_events.py -- Phase 2 (Character 2.0 plan)
event -> mood-bias engine. Pure/clock-injectable, no Qt bus needed except
for the one subscribe_to wiring test."""
import pytest
from PySide6.QtCore import QCoreApplication

from nikki.core import debug_log
from nikki.core.bus import EventBus
from nikki.ai.emotional_events import EmotionalEventTracker


def test_apply_known_event_accepted():
    tracker = EmotionalEventTracker()
    assert tracker.apply_event("tap", now=0.0) is True


def test_apply_unknown_event_rejected():
    tracker = EmotionalEventTracker()
    assert tracker.apply_event("not_a_real_event", now=0.0) is False


def test_apply_event_respects_cooldown():
    tracker = EmotionalEventTracker()
    assert tracker.apply_event("praise", now=0.0) is True  # cooldown_s=30
    assert tracker.apply_event("praise", now=5.0) is False  # too soon
    assert tracker.apply_event("praise", now=31.0) is True  # cooldown elapsed


def test_bias_weights_reflects_accepted_event():
    tracker = EmotionalEventTracker()
    tracker.apply_event("tap", now=0.0)
    weights = tracker.bias_weights(now=0.0)
    assert weights["happy"] == pytest.approx(0.08)
    assert weights["excited"] == pytest.approx(0.05)


def test_bias_weights_decays_over_the_window():
    tracker = EmotionalEventTracker(window_s=100.0)
    tracker.apply_event("tap", now=0.0)
    full = tracker.bias_weights(now=0.0)["happy"]
    half = tracker.bias_weights(now=50.0)["happy"]
    assert half < full
    assert half == pytest.approx(full * 0.5, rel=0.01)


def test_bias_weights_expires_fully_after_window():
    tracker = EmotionalEventTracker(window_s=100.0)
    tracker.apply_event("tap", now=0.0)
    assert tracker.bias_weights(now=200.0) == {}


def test_bias_weights_combines_multiple_active_events():
    tracker = EmotionalEventTracker()
    tracker.apply_event("tap", now=0.0)
    tracker.apply_event("praise", now=1.0)
    weights = tracker.bias_weights(now=1.0)
    # both tap and praise bias "happy" -- combined, not overwritten
    assert weights["happy"] == pytest.approx(0.08 + 0.06, rel=0.05)


def test_rejected_event_does_not_affect_bias_weights():
    tracker = EmotionalEventTracker()
    tracker.apply_event("nonexistent", now=0.0)
    assert tracker.bias_weights(now=0.0) == {}


def test_apply_event_logs_to_debug_log():
    debug_log.recent.clear()
    tracker = EmotionalEventTracker()
    tracker.apply_event("teased", now=0.0)
    entries = [e for e in debug_log.recent if e.get("reason") == "emotional_event"]
    assert entries
    assert entries[-1]["event"] == "teased"
    assert entries[-1]["explain"]


@pytest.fixture
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_subscribe_to_wires_bus_events(app):
    tracker = EmotionalEventTracker()
    bus = EventBus()
    tracker.subscribe_to(bus)
    bus.publish("tap")
    assert tracker.bias_weights()["happy"] > 0.0
