"""Tests for nikki/core/debug_log.py -- Phase 0 (Character 2.0 plan) instrumentation.

The in-memory ring buffer (`recent`) is always populated regardless of
NIKKI_DEBUG (cheap, powers the live debug panel); file logging only happens
when the module was imported with NIKKI_DEBUG=true, which is decided once at
import time -- these tests only exercise the always-on ring-buffer/formatting
contract, not the env-gated file handler.
"""
from nikki.core import debug_log


def _clear():
    debug_log.recent.clear()


def test_log_appends_to_recent():
    _clear()
    debug_log.log("mood", old="happy", new="curious", reason="drift")
    assert len(debug_log.recent) == 1
    entry = debug_log.recent[-1]
    assert entry["category"] == "mood"
    assert entry["old"] == "happy"
    assert entry["new"] == "curious"
    assert "ts" in entry


def test_recent_ring_buffer_bounded():
    _clear()
    for i in range(debug_log._RECENT_MAXLEN + 50):
        debug_log.log("need", event=f"tick{i}")
    assert len(debug_log.recent) == debug_log._RECENT_MAXLEN
    # oldest entries were dropped -- the buffer holds only the most recent ones
    assert debug_log.recent[0]["event"] == f"tick{50}"


def test_recent_events_returns_requested_limit_oldest_first():
    _clear()
    for i in range(5):
        debug_log.log("state", old=f"s{i}", new=f"s{i + 1}")
    events = debug_log.recent_events(limit=3)
    assert len(events) == 3
    assert events[0]["old"] == "s2"
    assert events[-1]["old"] == "s4"


def test_format_recent_empty_buffer_message():
    _clear()
    assert "no debug events" in debug_log.format_recent()


def test_format_recent_includes_category_and_fields():
    _clear()
    debug_log.log("affection", event="tap", delta=0.5, old=30.0, new=30.5, level="acquaintance")
    text = debug_log.format_recent()
    assert "affection" in text
    assert "event=tap" in text
    assert "new=30.5" in text


def test_format_recent_respects_limit():
    _clear()
    for i in range(10):
        debug_log.log("reaction", event=f"e{i}", selected=True)
    text = debug_log.format_recent(limit=2)
    assert text.count("reaction:") == 2


def test_last_event_line_empty_buffer():
    _clear()
    assert debug_log.last_event_line() == "(none yet)"


def test_last_event_line_is_the_most_recent_entry():
    _clear()
    debug_log.log("mood", old="happy", new="curious")
    debug_log.log("affection", event="tap", delta=0.5)
    line = debug_log.last_event_line()
    assert line.startswith("affection:")
    assert "event=tap" in line


def test_last_decision_empty_buffer():
    _clear()
    assert debug_log.last_decision() == ("(none yet)", "")


def test_last_decision_finds_most_recent_reasoned_entry():
    _clear()
    debug_log.log("mood", old="happy", new="curious")  # no reason -- skipped
    debug_log.log("reaction", event="app_focused", selected=True, reason="curiosity=80 focus_mode='coding'")
    debug_log.log("need", event="tick")  # no reason -- doesn't shadow the reasoned entry above
    decision, reason = debug_log.last_decision()
    assert decision == "app_focused"
    assert "curiosity=80" in reason


def test_last_decision_falls_back_to_new_or_category_label():
    _clear()
    debug_log.log("goal", old="WANDER", new="OBSERVE", reason="curiosity high")
    decision, reason = debug_log.last_decision()
    assert decision == "OBSERVE"
    assert reason == "curiosity high"
