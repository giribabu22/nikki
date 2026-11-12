"""Tests for the Phase 3 Speak-or-Not Arbiter (nikki/core/speech_arbiter.py)
and the 'Why did you say that?' exit test."""
from types import SimpleNamespace

import pytest

from nikki.ai import character_brain, goals
from nikki.ai.agenda import IMPORTANT, URGENT, Agenda
from nikki.ai.character_brain import AgentSignals, decide_next, hold_reason
from nikki.automation import commands
from nikki.core import speech_arbiter
from nikki.core.bus import EventBus
from nikki.core.orchestrator import CompanionOrchestrator, Trace
from nikki.core.speech_arbiter import SpeechArbiter, SpeechRequest, SpeechSignals
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.ui import bubble as ui


def _assert_one_sentence(text: str) -> None:
    stripped = text.strip()
    assert stripped
    assert stripped[-1] in ".!?"
    # No multi-sentence breaks inside the explanation.
    body = stripped[:-1]
    assert ". " not in body and "? " not in body and "! " not in body


def _disable_real_tts(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()

    orig_notify = tts._notify_said

    def fake_say(text, mood=None, traits=None, body=None, priority=None, intensity=None, **kwargs):
        if not text:
            return None
        tts.last_said = text
        spoken.append(text)
        orig_notify(text, mood, priority)
        return None

    monkeypatch.setattr(tts, "say", fake_say)
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: fake_say(text, mood=emotion, **kw))
    return spoken


# -- SpeechArbiter gate consolidation ----------------------------------------


@pytest.mark.parametrize(
    "kind,sig_overrides,req_overrides,expected_code",
    [
        ("quip", {"tier_ok": False}, {}, "busy"),
        ("quip", {"performing": True}, {}, "performing"),
        ("quip", {"visible": False}, {}, "hidden"),
        ("quip", {"away": True}, {}, "away"),
        ("quip", {"in_meeting": True}, {}, "meeting"),
        ("quip", {"muted": True}, {}, "muted"),
        ("quip", {"focus_mode": "fullscreen"}, {}, "fullscreen"),
        ("quip", {"music_playing": True}, {}, "music_playing"),
        ("quip", {"director_may_quip": False}, {}, "director_mode"),
        ("quip", {"chatter_ok": False}, {}, "user_working"),
        ("quip", {"input_quiet_s": 0.5}, {}, "mid_typing"),
        ("quip", {"since_unprompted_s": 5.0}, {}, "ambient_gap"),
        ("ambient", {"in_meeting": True}, {}, "meeting"),
        ("ambient", {"muted": True}, {}, "muted"),
        ("ambient", {"since_unprompted_s": 5.0}, {}, "ambient_gap"),
        ("agenda", {"tier_ok": False}, {"urgency": 0.5}, "busy"),
        ("agenda", {"now": 10.0}, {"not_before": 20.0, "urgency": 0.5}, "scheduled"),
        ("agenda", {"last_return_at": 5.0}, {"after_away": True, "created_at": 10.0}, "waiting_for_return"),
        ("agenda", {"away": True}, {"requires_presence": True}, "away"),
        ("agenda", {"idle": True}, {"requires_presence": True, "urgency": 0.5}, "idle"),
        ("agenda", {"in_meeting": True}, {"urgency": URGENT}, "meeting"),
        ("agenda", {"muted": True}, {"urgency": 0.5}, "muted"),
        ("agenda", {"focus_mode": "video"}, {"urgency": URGENT}, "fullscreen"),
        ("agenda", {"goal": goals.SUPPORT_FOCUS}, {"urgency": 0.5}, "user_focused"),
        ("agenda", {"input_quiet_s": 0.5}, {"urgency": 0.5}, "mid_typing"),
        ("agenda", {"since_unprompted_s": 5.0}, {"urgency": URGENT}, "spacing"),
        ("agenda", {"question_pending": True}, {"has_thread": True, "urgency": URGENT}, "question_pending"),
        ("agenda", {"chatter_ok": False}, {"urgency": 0.4}, "user_working"),
        ("agenda", {"since_unprompted_s": 30.0}, {"urgency": 0.4}, "chatter_gap"),
    ],
)
def test_arbiter_enforces_every_gate_with_one_sentence_reason(kind, sig_overrides, req_overrides, expected_code):
    arbiter = SpeechArbiter()
    signals = SpeechSignals(**{**{"now": 100.0}, **sig_overrides})
    request = SpeechRequest(kind=kind, text="Hello there.", source="test", **req_overrides)
    verdict = arbiter.evaluate(request, signals)
    assert verdict.allow is False
    assert verdict.code == expected_code
    _assert_one_sentence(verdict.reason)


def test_arbiter_allows_direct_replies_and_reactions_even_when_ambient_gates_close():
    arbiter = SpeechArbiter()
    busy_signals = SpeechSignals(in_meeting=True, muted=True, focus_mode="fullscreen", since_unprompted_s=0.0)
    for kind in ("reply", "direct_reaction"):
        verdict = arbiter.evaluate(
            SpeechRequest(kind=kind, text="Nice win!", source="game_win", cause="I celebrated because you won the game"),
            busy_signals,
        )
        assert verdict.allow is True
        assert verdict.code == "ok"
        _assert_one_sentence(verdict.reason)


def test_character_brain_hold_reason_matches_speech_arbiter():
    agenda = Agenda()
    p = agenda.propose("reminder", "Drink water", IMPORTANT, 600.0, now=100.0)
    signals = AgentSignals(
        now=100.0,
        tier_ok=True,
        away=False,
        idle=False,
        in_meeting=False,
        focus_mode="normal",
        since_unprompted_s=1000.0,
        goal=goals.SUPPORT_FOCUS,
    )
    assert hold_reason(p, signals) == "user_focused"
    verdict = SpeechArbiter().evaluate(
        character_brain.proposal_request(p),
        character_brain.to_speech_signals(signals),
    )
    assert verdict.allow is False and verdict.code == "user_focused"
    _assert_one_sentence(verdict.reason)


# -- "Why did you say that?" exit test ---------------------------------------


def test_why_did_you_say_that_before_any_speech_is_honest(monkeypatch):
    spoken = _disable_real_tts(monkeypatch)
    state = NikkiState()
    orch = CompanionOrchestrator(state=state, bus=EventBus())
    state.orchestrator = orch
    try:
        commands.handle("why did you say that", browser=None, state=state)
        assert len(spoken) == 1
        _assert_one_sentence(spoken[0])
        assert "haven't said anything yet" in spoken[0].lower()
    finally:
        orch.close()


def test_why_did_you_say_that_explains_last_command_reply(monkeypatch):
    spoken = _disable_real_tts(monkeypatch)
    state = NikkiState()
    orch = CompanionOrchestrator(state=state, bus=EventBus())
    state.orchestrator = orch
    try:
        orch.trace.begin("tap")
        orch.trace.heard("what time is it", "heard")
        commands.handle("what time is it", browser=None, state=state)
        orch.trace.end()

        orch.trace.begin("tap")
        orch.trace.heard("why did you say that", "heard")
        commands.handle("why did you say that", browser=None, state=state)
        orch.trace.end()

        answer = spoken[-1]
        _assert_one_sentence(answer)
        assert "what time is it" in answer.lower()
    finally:
        orch.close()


def test_why_did_you_say_that_explains_agenda_reminder(monkeypatch):
    spoken = _disable_real_tts(monkeypatch)
    state = NikkiState()
    orch = CompanionOrchestrator(state=state, bus=EventBus())
    state.orchestrator = orch
    try:
        state.agenda.propose("reminder", "Reminder: drink water.", URGENT, 600.0, data={"what": "drink water"})
        proposals = state.agenda.pending()
        signals = AgentSignals(
            now=proposals[0].created_at + 1.0,
            tier_ok=True,
            away=False,
            idle=False,
            in_meeting=False,
            focus_mode="normal",
            since_unprompted_s=1000.0,
        )
        delivery, _ = decide_next(signals, proposals)
        cause = speech_arbiter.agenda_cause(list(delivery.proposals), signals.now, 0.0)
        verdict = orch.arbiter.evaluate(
            SpeechRequest(kind="reply", text=delivery.text, source="reminder", cause=cause),
            SpeechSignals(),
        )
        assert verdict.allow
        tts.perform(delivery.text, delivery.mood)

        commands.handle("why did you say that", browser=None, state=state)
        answer = spoken[-1]
        _assert_one_sentence(answer)
        assert "drink water" in answer.lower()
        assert "reminder" in answer.lower()
    finally:
        orch.close()


def test_why_did_you_say_that_explains_ambient_reaction_and_followup_question(monkeypatch):
    spoken = _disable_real_tts(monkeypatch)
    state = NikkiState()
    bus = EventBus()
    orch = CompanionOrchestrator(state=state, bus=bus)
    state.orchestrator = orch

    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "happy"
    b._drag_offset = None
    b._is_wandering = False
    b._dancing_until = 0.0
    b._last_ambient_speech_at = 0.0
    b._personality = SimpleNamespace(traits=lambda: {})
    b._playing_dead = lambda: False
    b.isVisible = lambda: True
    b.worker = SimpleNamespace(
        state=state,
        bus=bus,
        context=SimpleNamespace(focus_mode="normal", music_playing=False),
        orchestrator=orch,
    )
    b._speak_unprompted = lambda text, mood=None, reason="ambient": tts.perform(text, mood or b.mood)

    try:
        b._queue_ambient_cause("proximity", "I greeted you because your cursor lingered right over me.")
        assert b._say_ambient("Oh, hi there!") is True

        commands.handle("what made you say that", browser=None, state=state)
        first_answer = spoken[-1]
        _assert_one_sentence(first_answer)
        assert "cursor" in first_answer.lower()

        # Asking a second time explains why she just gave the explanation.
        commands.handle("why did you say that", browser=None, state=state)
        second_answer = spoken[-1]
        _assert_one_sentence(second_answer)
        assert "asked" in second_answer.lower()
    finally:
        orch.close()


def test_direct_tts_without_arbiter_still_produces_honest_one_sentence_reason(monkeypatch):
    _disable_real_tts(monkeypatch)
    orch = CompanionOrchestrator(state=None, bus=None)
    try:
        tts.say("Unattributed line.")
        answer = orch.explain_last_utterance()
        _assert_one_sentence(answer)
        assert "directly" in answer.lower()
    finally:
        orch.close()
