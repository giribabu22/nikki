"""P0-T9: pins the said-listener contract -- every spoken line is announced
through ONE hook (tts._notify_said), which is how the conversation history,
the session journal and the agenda learn what Nikki said. The Phase 1 speech
gateway will route all callers through a single door; this is what must keep
holding when it does."""
import queue

import pytest

from nikki.interaction import tts


@pytest.fixture
def heard(monkeypatch):
    """Silent voice (no model): say() announces immediately, like the
    voice-less fallback does. Returns the list of (text, mood, priority)."""
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()
    lines = []
    tts.add_said_listener(lambda text, mood, priority: lines.append((text, mood, priority)))
    return lines


def test_every_say_announces_exactly_once(heard):
    tts.say("Hello there")
    tts.say("Second line", mood="happy")
    assert heard == [("Hello there", None, None), ("Second line", "happy", None)]


def test_perform_announces_with_the_emotions_mood_and_priority(heard):
    from nikki.avatar import performance

    tts.perform("Nice one!", "happy")
    assert heard == [("Nice one!", "happy", performance.priority_for("happy"))]


def test_perform_without_an_emotion_is_a_plain_say(heard):
    tts.perform("Just words")
    assert heard == [("Just words", None, None)]


def test_record_as_replaces_what_the_listeners_receive(heard):
    tts.say("Your private note says hunter2", record_as="read a note aloud")
    assert [text for text, *_ in heard] == ["read a note aloud"]


def test_a_line_with_nothing_speakable_is_not_announced(heard):
    tts.say("   ")
    assert heard == []


def test_an_interrupted_turn_announces_nothing(heard):
    tts._interrupted.set()
    try:
        tts.say("This was cut off")
    finally:
        tts.clear_interrupt()
    assert heard == []


def test_a_broken_listener_costs_neither_the_line_nor_the_other_listeners(heard, capsys):
    def broken(*_a):
        raise RuntimeError("listener bug")

    tts._said_listeners.insert(0, broken)
    tts.say("Still said")
    assert heard == [("Still said", None, None)]
    assert "speech listener failed" in capsys.readouterr().out


def test_with_a_voice_the_announcement_waits_for_playback(monkeypatch):
    """A line that is queued but never plays (dropped, or failed to
    synthesize) must not enter the history: the announcement rides on the
    queued item and is made when playback starts, not at say() time."""
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    monkeypatch.setattr(tts, "_ensure_worker", lambda: None)
    monkeypatch.setattr(tts, "_queue", queue.Queue())
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()
    lines = []
    tts.add_said_listener(lambda *a: lines.append(a))

    done = tts.say("Queued only", mood="calm", priority="ambient", record_as="recorded form", wait=False)

    assert lines == []  # nothing announced yet
    assert done.said == ("Queued only", "recorded form", "calm", "ambient")
    done.set()  # release the in-flight count
