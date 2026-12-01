"""Tests for nikki/interaction/tts.py's Nikki-performance-sync additions (is_speaking/
stop_speaking, and the current_performance/playback_started_at module
state) -- driven directly against the module-level state, monkeypatching
sd.stop so nothing touches real audio or loads the model."""
from nikki.avatar import performance
from nikki.interaction import tts


def _reset():
    tts.current_performance = None
    tts.playback_started_at = None


def test_is_speaking_false_with_no_performance():
    _reset()
    assert tts.is_speaking() is False


def test_is_speaking_false_when_playback_not_started():
    _reset()
    tts.current_performance = performance.build_performance("Hi", 2.0)
    assert tts.is_speaking() is False


def test_is_speaking_true_while_within_duration():
    _reset()
    tts.current_performance = performance.build_performance("Hi there", 5.0)
    tts.playback_started_at = tts.time.monotonic()
    assert tts.is_speaking() is True


def test_is_speaking_false_once_duration_elapses():
    _reset()
    tts.current_performance = performance.build_performance("Hi", 0.5)
    tts.playback_started_at = tts.time.monotonic() - 10.0  # started 10s ago, 0.5s line
    assert tts.is_speaking() is False


def test_stop_speaking_calls_sd_stop_and_clears_playback_started_at(monkeypatch):
    _reset()
    calls = []
    monkeypatch.setattr(tts.sd, "stop", lambda: calls.append(True))
    tts.current_performance = performance.build_performance("Hi", 3.0)
    tts.playback_started_at = tts.time.monotonic()
    tts.stop_speaking()
    assert calls == [True]
    assert tts.playback_started_at is None
    assert tts.is_speaking() is False


def test_stop_speaking_is_a_safe_noop_when_nothing_playing(monkeypatch):
    _reset()
    calls = []
    monkeypatch.setattr(tts.sd, "stop", lambda: calls.append(True))
    tts.stop_speaking()  # must not raise
    assert calls == [True]  # sd.stop() is still called -- harmless when idle
    assert tts.playback_started_at is None


# -- stop_speaking(generation) -- the voice-interrupt stale-trigger guard --


def _reset_generation():
    with tts._generation_lock:
        tts._playback_generation = 0


def test_stop_speaking_with_no_generation_always_acts(monkeypatch):
    """A direct call (e.g. tap-to-interrupt) passes no generation and must
    always stop the current line, exactly like before this guard existed."""
    _reset()
    _reset_generation()
    calls = []
    monkeypatch.setattr(tts.sd, "stop", lambda: calls.append(True))
    tts.current_performance = performance.build_performance("Hi", 3.0)
    tts.playback_started_at = tts.time.monotonic()
    tts.stop_speaking()
    assert calls == [True]
    assert tts.playback_started_at is None


def test_stop_speaking_with_matching_generation_acts(monkeypatch):
    _reset()
    _reset_generation()
    calls = []
    monkeypatch.setattr(tts.sd, "stop", lambda: calls.append(True))
    with tts._generation_lock:
        tts._playback_generation = 5
    tts.current_performance = performance.build_performance("Hi", 3.0)
    tts.playback_started_at = tts.time.monotonic()
    tts.stop_speaking(generation=5)
    assert calls == [True]
    assert tts.playback_started_at is None


def test_stop_speaking_with_stale_generation_is_a_noop(monkeypatch):
    """The race this guards against: a voice-interrupt trigger detected
    during line N's listen window only actually fires (on its own thread)
    after the worker has already moved on to line N+1. Without the
    generation check, that stale trigger would cut off the new,
    unrelated line instead of being dropped."""
    _reset()
    _reset_generation()
    calls = []
    monkeypatch.setattr(tts.sd, "stop", lambda: calls.append(True))
    with tts._generation_lock:
        tts._playback_generation = 5  # line 5 (a NEW line) is now playing
    tts.current_performance = performance.build_performance("New line", 3.0)
    tts.playback_started_at = tts.time.monotonic()
    tts.stop_speaking(generation=4)  # a stale trigger from line 4's window
    assert calls == []  # never touched -- the new line keeps playing
    assert tts.playback_started_at is not None


# -- perform() -- the one full-performance call -----------------------------


def _record_say(calls):
    return lambda text, mood=None, traits=None, body=None, priority=None, intensity=None: calls.append(
        (text, mood, traits, body, priority, intensity)
    )


def test_perform_resolves_the_full_performance_from_the_emotion(monkeypatch):
    """One emotion in, four fields out -- the caller never re-derives
    voice/body/priority/intensity from the matrix itself."""
    calls = []
    monkeypatch.setattr(tts, "say", _record_say(calls))
    tts.perform("Yay!", "excited")
    assert calls == [("Yay!", "excited", None, "cheer", "reacting", 0.9)]


def test_perform_body_override_wins_over_the_matrix(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "say", _record_say(calls))
    tts.perform("Bye!", "happy", body="wave")
    assert calls == [("Bye!", "happy", None, "wave", "ambient", 0.6)]


def test_perform_without_emotion_is_exactly_plain_say(monkeypatch):
    """No emotion -> the old say() exactly: no body, no tier, neutral
    delivery -- a mood passed for pacing only must never imply a body."""
    calls = []
    monkeypatch.setattr(tts, "say", _record_say(calls))
    tts.perform("Hi there.")
    assert calls == [("Hi there.", None, None, None, None, None)]


def test_perform_passes_traits_through(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "say", _record_say(calls))
    tts.perform("Mm.", "content", traits={"shy": 0.4})
    assert calls == [("Mm.", "content", {"shy": 0.4}, None, "ambient", 0.3)]
