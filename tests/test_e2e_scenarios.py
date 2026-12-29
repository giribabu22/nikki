"""End-to-end scenario tests: full user-interaction flows driven through the
REAL public entry points (commands.handle(), a real EventBus wired the same
way ui.py wires Bubble to it) rather than calling internal Bubble methods
directly the way the other wiring tests do. Matches the brief's own E2E
shape:

    User asks Nikki something
    -> Nikki thinks
    -> response appears
    -> Nikki speaks
    -> avatar reacts
    -> action completes

Only the true I/O boundaries are mocked: the LLM HTTP call, tts.say/perform
(so no model loads or audio plays), and app_launcher/system_control's actual
OS calls. Everything else -- commands.py's intent dispatch, the real
EventBus, ReactionsMixin's declarative table dispatch, and performance.py's
emotion resolution -- runs for real. Failure-path scenarios (LLM
unavailable, an app that doesn't exist) are covered alongside the happy
path, per the brief's "also test failures" note.
"""
from types import SimpleNamespace

from nikki.automation import commands
from nikki.avatar import performance
from nikki.core.bus import EventBus
from nikki.interaction import tts
from nikki.ui import bubble as ui


def _state(**overrides):
    """A NikkiState stand-in covering the fields commands.py's dispatch
    chain and llm.build_context() read, with a real EventBus so published
    events actually reach subscribers instead of going nowhere."""
    base = dict(
        muted=False,
        bus=EventBus(),
        mood="playful",
        conversation=None,
        focus_until=None,
        guard_mode=False,
        needs=SimpleNamespace(snapshot=lambda: {"energy": 50.0, "stress": 10.0, "curiosity": 50.0}),
        memory=SimpleNamespace(events_since=lambda _ts: []),
        affection=SimpleNamespace(level="friend", record=lambda *_a, **_k: None, unlocked_for=lambda *_a: True),
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _wired_bubble(bus: EventBus):
    """A bare Bubble (no real Qt init) wired to `bus` the same way
    bubble.py's Bubble.__init__ wires the real one for reactions: every event
    in reactions.REACTIONS routes to _dispatch_reaction. This is the piece
    that makes these tests genuinely end-to-end rather than unit tests of
    _dispatch_reaction in isolation -- a bus.publish() here exercises the
    real subscription wiring, not a direct method call."""
    from nikki.avatar import reactions

    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._personality = SimpleNamespace(traits=lambda: {})
    b._drag_offset = None
    b._action = "idle"
    b._is_wandering = False
    b._dancing_until = 0.0
    b._last_reaction = {}
    b._bounce_start = None
    b._celebrating_until = 0.0
    b._dying_until = 0.0
    b._last_ambient_speech_at = 0.0
    b.worker = SimpleNamespace(state=SimpleNamespace(muted=False), bus=bus)
    for event in reactions.REACTIONS:
        bus.subscribe(event, lambda _e=event, **payload: b._dispatch_reaction(_e, **payload))
    return b


def test_matched_command_speaks_directly_without_touching_the_llm(monkeypatch):
    spoken = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: spoken.append(text))
    llm_calls = []
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", lambda *a, **k: llm_calls.append(a) or iter([]))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)

    state = _state()
    commands.handle("what time is it", None, state)

    assert llm_calls == []
    assert len(spoken) == 1
    assert "time" in spoken[0].lower() or ":" in spoken[0]


def test_unmatched_phrase_flows_through_ai_to_a_fully_resolved_performance(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    say_calls = []
    monkeypatch.setattr(
        commands.tts,
        "say",
        lambda text, mood=None, traits=None, body=None, priority=None, intensity=1.0, **_k: say_calls.append(
            (text, mood, body, priority, intensity)
        ),
    )
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda *a, **k: iter([("Let's do it!", "excited")]),
    )

    published = []
    state = _state(mood="excited")
    state.bus.subscribe("state_changed", lambda **payload: published.append(("state_changed", payload)))

    commands.handle("i'm feeling tired today", None, state)

    assert ("state_changed", {"status": "thinking"}) in published
    assert len(say_calls) == 1
    text, mood, body, priority, intensity = say_calls[0]
    assert text == "Let's do it!"
    assert mood == "excited"
    assert body == performance.body_for("excited")
    assert priority == performance.priority_for("excited")
    assert intensity == performance.intensity_for("excited")


def test_game_win_reaches_the_avatar_through_the_real_bus(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: spoken.append(text))
    bus = EventBus()
    bubble = _wired_bubble(bus)

    bus.publish("game_win")

    import time

    time.sleep(0.05)
    assert spoken
    assert bubble._bounce_start is not None
    assert bubble._celebrating_until > time.monotonic()


def test_tap_reaction_flows_through_the_real_bus_end_to_end(monkeypatch):
    from nikki.ui import ui_drag

    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    bus = EventBus()
    bubble = _wired_bubble(bus)
    bubble._last_tap_time = 0.0
    bubble.worker.state = SimpleNamespace(affection=SimpleNamespace(record=lambda *_a: None))
    bubble.worker.submit_tap = lambda: None

    assert bubble._bounce_start is None
    ui_drag.DragMixin._on_tapped(bubble)

    assert bubble._bounce_start is not None


def test_unmatched_phrase_with_llm_unavailable_falls_back_gracefully(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    monkeypatch.setattr(commands.llm, "available", lambda: False)

    state = _state()
    commands.handle("tell me something completely unpredictable", None, state)

    assert said


def test_opening_an_app_that_is_not_allowed_or_missing_is_said_clearly(monkeypatch, engine):
    from nikki.agent.agent_common import AgentError

    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda name: False)
    engine.fail["open_app"] = AgentError("target_not_found", "no matching app")

    state = _state()
    commands.handle("open some totally fictional application", None, state)

    assert "isn't on the list of apps" in said[-1]
    assert engine.calls == []
    commands.handle("open notepad", None, state)
    assert "couldn't find" in said[-1].lower()
