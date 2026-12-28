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
    debug_log.log("mood", old="happy", new="curious")
    debug_log.log("reaction", event="app_focused", selected=True, reason="curiosity=80 focus_mode='coding'")
    debug_log.log("need", event="tick")
    decision, reason = debug_log.last_decision()
    assert decision == "app_focused"
    assert "curiosity=80" in reason


def test_last_decision_falls_back_to_new_or_category_label():
    _clear()
    debug_log.log("goal", old="WANDER", new="OBSERVE", reason="curiosity high")
    decision, reason = debug_log.last_decision()
    assert decision == "OBSERVE"
    assert reason == "curiosity high"


def test_debug_log_limits_are_bounded():
    assert debug_log.DEBUG_LOG_MAX_BYTES == 1024 * 1024
    assert debug_log.DEBUG_LOG_BACKUP_COUNT == 3


def test_debug_log_rotates_and_caps_backup_count_and_storage(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    log_file = log_dir / "debug.log"
    unrelated = log_dir / "keep_me.txt"
    log_dir.mkdir(parents=True)
    unrelated.write_text("important", encoding="utf-8")
    monkeypatch.setattr(debug_log, "ENABLED", True)
    try:
        handler = debug_log._configure_file_handler(log_file, max_bytes=300, backup_count=2)
        assert handler is not None
        for i in range(40):
            debug_log.log("state", seq=i, payload="x" * 60)
        debug_log.shutdown()
        rotated = sorted(p.name for p in log_dir.glob("debug.log*"))
        assert rotated == ["debug.log", "debug.log.1", "debug.log.2"]
        total = sum((log_dir / name).stat().st_size for name in rotated)
        assert total <= 3 * 450
        assert unrelated.read_text(encoding="utf-8") == "important"
    finally:
        debug_log.shutdown()


def test_debug_log_handles_unicode_and_redacts_secrets(tmp_path, monkeypatch):
    log_file = tmp_path / "debug.log"
    monkeypatch.setattr(debug_log, "ENABLED", True)
    secret = "sk-proj-SYNTHETICsecretVALUE0123456789"
    try:
        debug_log._configure_file_handler(log_file, max_bytes=4096, backup_count=1)
        debug_log.log("speech", text="नमस्ते 👋 తెలుగు", token=secret, note=f"password={secret}")
        debug_log.shutdown()
        text = log_file.read_text(encoding="utf-8")
        assert "नमस्ते" in text and "తెలుగు" in text
        assert secret not in text
    finally:
        debug_log.shutdown()


def test_debug_log_creates_missing_directory(tmp_path, monkeypatch):
    log_file = tmp_path / "nested" / "sub" / "debug.log"
    monkeypatch.setattr(debug_log, "ENABLED", True)
    try:
        assert debug_log._configure_file_handler(log_file, max_bytes=1024, backup_count=1) is not None
        debug_log.log("mood", old="calm", new="happy")
        debug_log.shutdown()
        assert log_file.is_file()
        assert "new=happy" in log_file.read_text(encoding="utf-8")
    finally:
        debug_log.shutdown()


def test_debug_log_unwritable_directory_does_not_crash(tmp_path, monkeypatch):
    blocker = tmp_path / "file_blocker"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(debug_log, "ENABLED", True)
    _clear()
    try:
        assert debug_log._configure_file_handler(blocker / "sub" / "debug.log") is None
        debug_log.log("need", event="still_works")
        assert debug_log.recent[-1]["event"] == "still_works"
    finally:
        debug_log.shutdown()


def test_debug_log_shutdown_is_idempotent(tmp_path, monkeypatch):
    log_file = tmp_path / "debug.log"
    monkeypatch.setattr(debug_log, "ENABLED", True)
    debug_log._configure_file_handler(log_file, max_bytes=1024, backup_count=1)
    debug_log.log("mood", event="bye")
    debug_log.shutdown()
    debug_log.shutdown()
    assert not any(getattr(h, "_nikki_debug_log", False) for h in debug_log._logger.handlers)
