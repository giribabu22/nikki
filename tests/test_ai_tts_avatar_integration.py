"""Integration test for the AI response -> text -> speech -> emotion ->
body-action chain: commands._stream_ai_reply() (the free-form-follow-up
path) consumes llm.stream_complete_with_history()'s (sentence, emotion)
stream and calls tts.perform() per sentence, which is the single place
that resolves an emotion into the shared NikkiPerformance timeline (voice
mood, body action, priority tier, intensity) that tts.py/ui_speech.py/
ui_animation.py all read off together -- see nikki/avatar/performance.py.

Only the two real I/O boundaries are mocked: the LLM HTTP call itself
(replaced by a canned stream) and tts.say (replaced by a recorder) so no
model loads and no audio plays. Everything in between -- commands.py's
sentence-by-sentence dispatch, tts.perform()'s emotion resolution, and
performance.py's matrix -- runs for real.
"""
from types import SimpleNamespace

from nikki.automation import commands
from nikki.avatar import performance


def _state(mood="playful"):
    return SimpleNamespace(
        bus=None,
        mood=mood,
        needs=SimpleNamespace(snapshot=lambda: {"energy": 50.0, "stress": 10.0, "curiosity": 50.0}),
        memory=SimpleNamespace(events_since=lambda _ts: []),
        affection=SimpleNamespace(level="friend"),
        conversation=None,
    )


def test_ai_reply_flows_through_to_a_fully_resolved_performance(monkeypatch):
    say_calls = []
    monkeypatch.setattr(
        commands.tts,
        "say",
        lambda text, mood=None, traits=None, body=None, priority=None, intensity=1.0, **_k: say_calls.append(
            (text, mood, body, priority, intensity)
        ),
    )
    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda *a, **k: iter([("Yay, let's do it!", "excited"), ("Have fun!", None)]),
    )

    state = _state(mood="excited")
    handled = commands._stream_ai_reply(state, "let's play a game", history_msgs=[])

    assert handled is True
    assert [call[0] for call in say_calls] == ["Yay, let's do it!", "Have fun!"]
    # Every sentence goes through tts.perform(sentence, emotion=state.mood)
    # -- so each say() call must carry the SAME fully-resolved body/
    # priority/intensity from performance.py's matrix for that mood, not
    # something commands.py or tts.py re-derives independently.
    expected_body = performance.body_for("excited")
    expected_priority = performance.priority_for("excited")
    expected_intensity = performance.intensity_for("excited")
    for _text, mood, body, priority, intensity in say_calls:
        assert mood == "excited"
        assert body == expected_body
        assert priority == expected_priority
        assert intensity == expected_intensity


def test_ai_reply_with_no_generator_falls_back_cleanly(monkeypatch):
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", lambda *a, **k: None)
    state = _state()
    assert commands._stream_ai_reply(state, "hello", history_msgs=[]) is False


def test_ai_reply_publishes_the_final_emotion_on_the_bus(monkeypatch):
    published = []

    class _FakeBus:
        def publish(self, name, **payload):
            published.append((name, payload))

    monkeypatch.setattr(commands.tts, "say", lambda text, *a, **k: published.append(("say", text, k.get("mood"))))
    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda *a, **k: iter([("", "happy"), ("Hi there, you!", None), ("See you soon then.", None)]),
    )
    state = _state()
    state.bus = _FakeBus()
    commands._stream_ai_reply(state, "hi", history_msgs=[])

    assert ("state_changed", {"status": "thinking"}) in published
    # The reply's emotion (llm.py asks for it first) is published once,
    # BEFORE the first sentence is voiced -- so her face changes as she
    # starts talking, not after she's finished -- and every sentence is
    # spoken in it.
    assert published[1:] == [
        ("llm_emotion", {"emotion": "happy"}),
        ("say", "Hi there, you!", "happy"),
        ("say", "See you soon then.", "happy"),
    ]
