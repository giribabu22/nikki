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


# -- Scenario 1: matched fast-path command never reaches the AI -------------


def test_matched_command_speaks_directly_without_touching_the_llm(monkeypatch):
    spoken = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: spoken.append(text))
    llm_calls = []
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", lambda *a, **k: llm_calls.append(a) or iter([]))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)

    state = _state()
    commands.handle("what time is it", None, state)

    assert llm_calls == []  # the exact guarantee: a matched phrase stays on the fast path
    assert len(spoken) == 1
    assert "time" in spoken[0].lower() or ":" in spoken[0]  # system_control.say_current_time()'s output


# -- Scenario 2: full AI conversation -- think, respond, speak with emotion -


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

    # A phrase that matches no known intent at all (confirmed elsewhere in
    # this suite, e.g. test_llm.py's own unmatched-fallback regression
    # tests) -- "let's play a game" matches the number-guessing game intent
    # instead, which isn't what this scenario is testing.
    commands.handle("i'm feeling tired today", None, state)

    # "Nikki thinks": a thinking status was published before any reply.
    assert ("state_changed", {"status": "thinking"}) in published
    # "Nikki speaks" with the response, fully resolved through
    # performance.py's emotion matrix -- not re-derived ad hoc by
    # commands.py or left at defaults.
    assert len(say_calls) == 1
    text, mood, body, priority, intensity = say_calls[0]
    assert text == "Let's do it!"
    assert mood == "excited"
    assert body == performance.body_for("excited")
    assert priority == performance.priority_for("excited")
    assert intensity == performance.intensity_for("excited")


# -- Scenario 3: avatar reacts through the REAL bus, not a direct call ------


def test_game_win_reaches_the_avatar_through_the_real_bus(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: spoken.append(text))
    bus = EventBus()
    bubble = _wired_bubble(bus)

    # This is the "action completes -> avatar reacts" leg: nothing calls
    # bubble._dispatch_reaction directly, only bus.publish() -- exactly
    # what a real game-win event does in the running app.
    bus.publish("game_win")

    import time

    time.sleep(0.05)  # the reaction line is spoken on a daemon thread
    assert spoken  # Nikki spoke a reaction line
    assert bubble._bounce_start is not None  # and the avatar animated
    assert bubble._celebrating_until > time.monotonic()


# -- Scenario 4: full loop -- a tap dispatches through the SAME real bus ----


def test_tap_reaction_flows_through_the_real_bus_end_to_end(monkeypatch):
    from nikki.ui import ui_drag

    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    bus = EventBus()
    bubble = _wired_bubble(bus)
    bubble._last_tap_time = 0.0
    bubble.worker.state = SimpleNamespace(affection=SimpleNamespace(record=lambda *_a: None))
    bubble.worker.submit_tap = lambda: None

    assert bubble._bounce_start is None
    ui_drag.DragMixin._on_tapped(bubble)  # publishes "click" on the real bus

    # "click"'s reaction table entry is deliberately animation-only, no
    # spoken line (reactions.py: "click->jump is visual only, no line") --
    # the observable end-to-end effect of a tap reaching the real bus is
    # the jump animation firing, not speech.
    assert bubble._bounce_start is not None


# -- Failure scenario: AI unavailable still resolves the interaction --------


def test_unmatched_phrase_with_llm_unavailable_falls_back_gracefully(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    monkeypatch.setattr(commands.llm, "available", lambda: False)

    state = _state()
    commands.handle("tell me something completely unpredictable", None, state)

    # The interaction still completes -- Nikki says SOMETHING, never hangs
    # or raises, even with no AI backend configured.
    assert said


# -- Failure scenario: a requested app that doesn't exist ---------------


def test_open_missing_app_completes_with_a_clear_spoken_failure(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda name: False)
    monkeypatch.setattr(commands.app_launcher, "open_app", lambda name: False)

    state = _state()
    commands.handle("open some totally fictional application", None, state)

    assert said
    assert "couldn't find" in said[-1].lower()
