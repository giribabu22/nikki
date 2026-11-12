"""Comprehensive test suite for Milestone 4 (M4 — One Intent Language).

Verifies:
1. Intent registry: registration, priority ordering, risk tiers (LOW, MEDIUM, HIGH).
2. ActionResult and respond(): mood delivery, action_done events, follow_up threads.
3. Confirmation safety gate: non-voice execution of MEDIUM/HIGH risk requires confirmation.
4. Multimodal equivalence: spoken "yes", nod, and confirm pinch reach CONFIRM; spoken "no" and shake reach CANCEL.
5. Nod/shake without cursor movement: cursor is frozen while yes/no thread is open.
6. Context read API: context.snapshot() aggregates sensors, agenda availability, and open threads.
7. Central config: HCI thresholds and env overrides.
8. Table test: help section phrases map to expected intents.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai import context, threads
from nikki.ai.threads import OpenThread, ThreadStore
from nikki.automation import commands
from nikki.core import config
from nikki.core.intents import (
    ActionResult,
    Intent,
    IntentRegistry,
    REGISTRY,
    Risk,
    gesture_to_intent,
    respond,
)
from nikki.perception.gesture_event import (
    GESTURE_CLICK,
    GESTURE_DRAG_END,
    GESTURE_DRAG_START,
    GESTURE_NOD,
    GESTURE_PAUSE,
    GESTURE_RESUME,
    GESTURE_SCROLL,
    GESTURE_SHAKE,
    GESTURE_ZOOM,
    GestureEvent,
    SOURCE_HEAD,
    SOURCE_HAND,
)
from nikki.perception.gestures import GestureController


class _MockBus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))

    def named(self, name):
        return [payload for event, payload in self.events if event == name]


class _MockMouse:
    def __init__(self):
        self.moves = []

    def move_by(self, dx, dy):
        self.moves.append((dx, dy))


# ── 1. Intent Registry & Risk Tiers ──────────────────────────────────────────

def test_intent_registry_priorities_and_matching():
    reg = IntentRegistry()
    reg.register(Intent(name="LOW_PRI", priority=10, matcher=["status"]))
    reg.register(Intent(name="HIGH_PRI", priority=90, matcher=["full status"]))

    matched = reg.match("please give me a full status report")
    assert matched is not None
    assert matched[0].name == "HIGH_PRI"


def test_intent_risk_tiers_exist_and_classified():
    system_time = REGISTRY.get("SYSTEM_TIME")
    assert system_time is not None
    assert system_time.risk == Risk.LOW

    system_lock = REGISTRY.get("SYSTEM_LOCK")
    assert system_lock is not None
    assert system_lock.risk == Risk.MEDIUM

    forget_all = REGISTRY.get("FORGET_ALL_MEMORY")
    assert forget_all is not None
    assert forget_all.risk == Risk.HIGH


# ── 2. ActionResult and respond() ────────────────────────────────────────────

def test_respond_speaks_in_current_mood_and_publishes_action_done(monkeypatch):
    spoken = []
    monkeypatch.setattr(commands.tts, "say", lambda text, mood=None: spoken.append((text, mood)))

    bus = _MockBus()
    state = SimpleNamespace(bus=bus, mood="playful", threads=ThreadStore())

    # Action result with lasting action
    res = ActionResult(
        intent="TEST_ACTION",
        ok=True,
        speech="All done!",
        emotion="happy",
        detail="sample_detail",
        is_action=True,
    )
    respond(state, res)

    assert spoken == [("All done!", "happy")]
    assert bus.named("action_done") == [{"intent": "TEST_ACTION", "detail": "sample_detail", "ok": True}]


def test_respond_opens_follow_up_thread(monkeypatch):
    # respond() speaks result.speech: stub it, or this test loads the real
    # voice model and says "Where?" out loud.
    from nikki.core import intents as intents_mod

    monkeypatch.setattr(intents_mod.tts, "say", lambda *_a, **_k: None)
    bus = _MockBus()
    thread_store = ThreadStore()
    thread_store.attach_bus(bus)
    state = SimpleNamespace(bus=bus, threads=thread_store)

    res = ActionResult(
        intent="ASK_LOCATION",
        speech="Where?",
        follow_up=(threads.WEATHER_PLACE, "Weather where?", {}),
    )
    respond(state, res)

    active = thread_store.active()
    assert active is not None
    assert active.kind == threads.WEATHER_PLACE


# ── 3. Confirmation Safety Gate ──────────────────────────────────────────────

def test_non_voice_execution_of_medium_risk_requires_confirmation(monkeypatch):
    spoken = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **kw: spoken.append(text))

    bus = _MockBus()
    thread_store = ThreadStore()
    thread_store.attach_bus(bus)
    state = SimpleNamespace(bus=bus, threads=thread_store, muted=False)

    # Dispatched from AI or gesture: MEDIUM risk "lock the screen"
    res = REGISTRY.dispatch(state, "lock the screen", source="ai", confirmed=False)

    assert res is not None
    assert res.intent == "CONFIRM_REQUIRED"
    # Thread was opened asking for confirmation
    active = thread_store.active()
    assert active is not None
    assert active.kind == threads.CONFIRM
    assert active.context.get("pending_intent") == "SYSTEM_LOCK"

    # Now confirm it with "yes"
    commands.handle("yes", None, state)
    assert thread_store.active() is None  # Thread resolved


# ── 4. Multimodal Equivalence ────────────────────────────────────────────────

def test_gesture_to_intent_mappings():
    assert gesture_to_intent(GESTURE_NOD) == "CONFIRM"
    assert gesture_to_intent(GESTURE_SHAKE) == "CANCEL"
    assert gesture_to_intent(GESTURE_CLICK) == "CLICK"
    assert gesture_to_intent(GESTURE_PAUSE) == "PAUSE"
    assert gesture_to_intent(GESTURE_RESUME) == "RESUME"
    assert gesture_to_intent(GESTURE_DRAG_START) == "DRAG_START"
    assert gesture_to_intent(GESTURE_DRAG_END) == "DRAG_END"
    assert gesture_to_intent(GESTURE_SCROLL) == "SCROLL"
    assert gesture_to_intent(GESTURE_ZOOM) == "ZOOM"


def test_spoken_yes_and_nod_reach_confirm_intent(monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "perform", lambda text, **kw: said.append(text))
    monkeypatch.setattr(commands.tts, "say", lambda text, **kw: said.append(text))

    bus = _MockBus()
    thread_store = ThreadStore()
    state = SimpleNamespace(bus=bus, threads=thread_store, muted=False)

    # 1. Spoken yes matches CONFIRM
    res_voice = REGISTRY.dispatch(state, "yes", source="voice")
    assert res_voice is not None
    assert res_voice.intent == "CONFIRM"

    # 2. Nod gesture matches CONFIRM
    intent_name = gesture_to_intent(GESTURE_NOD)
    assert intent_name == "CONFIRM"
    res_nod = REGISTRY.dispatch(state, "yes", source="gesture")
    assert res_nod is not None
    assert res_nod.intent == "CONFIRM"


def test_spoken_no_and_shake_reach_cancel_intent(monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **kw: said.append(text))

    bus = _MockBus()
    thread_store = ThreadStore()
    state = SimpleNamespace(bus=bus, threads=thread_store, muted=False)

    # 1. Spoken no matches CANCEL
    res_voice = REGISTRY.dispatch(state, "no", source="voice")
    assert res_voice is not None
    assert res_voice.intent == "CANCEL"

    # 2. Shake gesture matches CANCEL
    intent_name = gesture_to_intent(GESTURE_SHAKE)
    assert intent_name == "CANCEL"
    res_shake = REGISTRY.dispatch(state, "no", source="gesture")
    assert res_shake is not None
    assert res_shake.intent == "CANCEL"


# ── 5. Nod / Shake without Cursor Movement ───────────────────────────────────

def test_nod_and_shake_cursor_frozen_while_yes_no_thread_waiting(monkeypatch):
    mouse = _MockMouse()
    thread_store = ThreadStore()
    bus = _MockBus()
    state = SimpleNamespace(
        bus=bus,
        threads=thread_store,
        muted=False,
        gestures=None,
        interviews=SimpleNamespace(weakest_topic=lambda: "arrays"),
        interview_stop_event=None,
        needs=SimpleNamespace(apply_event=lambda *a: None),
        session=SimpleNamespace(reset=lambda: None),
    )
    controller = GestureController(mouse=mouse, state=state)
    controller.bus = bus
    state.gestures = controller

    # Open a yes/no thread (e.g. break offer)
    thread_store.open(threads.BREAK_OFFER, "Want a break?")
    assert controller._yes_no_thread_waiting() is True
    assert controller._cursor_frozen(now=100.0) is True

    # Feeding cursor angles while thread is waiting must NOT move mouse
    controller._update_cursor(angles=(15.0, 10.0), now=100.1)
    assert mouse.moves == []  # Cursor held still!

    # A nod is handed to the worker queue as the answer "yes" -- never
    # answered on the camera thread itself (BrowserWorker turns head_answer
    # into submit_command).
    nod_event = GestureEvent(source=SOURCE_HEAD, gesture=GESTURE_NOD, timestamp=100.2, confidence=1.0)
    controller._on_head_gesture(nod_event)
    assert bus.named("head_answer") == [{"answer": "yes"}]

    shake_event = GestureEvent(source=SOURCE_HEAD, gesture=GESTURE_SHAKE, timestamp=100.3, confidence=1.0)
    controller._on_head_gesture(shake_event)
    assert bus.named("head_answer")[-1] == {"answer": "no"}


# ── 6. Context Read API ──────────────────────────────────────────────────────

def test_context_snapshot_aggregates_state_and_sensors():
    bus = _MockBus()
    thread_store = ThreadStore()
    thread_store.open(threads.PLAN_TODAY, "What are we starting with?")

    mock_journal = SimpleNamespace(
        tail=lambda limit=5: [{"event": "app_open", "app": "code"}]
    )
    mock_agenda = SimpleNamespace(
        availability=lambda: SimpleNamespace(value="free")
    )

    state = SimpleNamespace(
        bus=bus,
        threads=thread_store,
        journal=mock_journal,
        agenda=mock_agenda,
        mood="focused",
        current_goal="Finish Milestone 4",
    )

    snap = context.snapshot(state=state)
    assert snap.current_goal == "Finish Milestone 4"
    assert snap.mood == "focused"
    assert snap.availability == "free"
    assert snap.active_thread is not None
    assert snap.active_thread.kind == threads.PLAN_TODAY
    assert len(snap.recent_journal) == 1


# ── 7. Central Config HCI Thresholds ─────────────────────────────────────────

def test_central_config_thresholds_and_defaults():
    assert config.HEAD_NOD_CONFIDENCE_THRESHOLD >= 0.5
    assert config.HEAD_SHAKE_CONFIDENCE_THRESHOLD >= 0.5
    assert config.HEAD_NOD_COOLDOWN_STEPS > 0
    assert config.HEAD_SHAKE_COOLDOWN_STEPS > 0
    assert config.INTENT_CONFIRM_TIMEOUT_S > 0


def test_central_config_values_actually_reach_their_consumers():
    """A setting nothing reads is worse than none: it looks tunable and
    isn't. Each value must be the one the consuming module uses."""
    from nikki.perception.eyes import eye_state
    from nikki.perception.head_gestures import nod, shake

    assert nod.NOD_CONFIDENCE_THRESHOLD == config.HEAD_NOD_CONFIDENCE_THRESHOLD
    assert shake.SHAKE_CONFIDENCE_THRESHOLD == config.HEAD_SHAKE_CONFIDENCE_THRESHOLD
    assert eye_state.EAR_OPEN_THRESHOLD == config.EYE_OPEN_THRESHOLD
    assert threads.THREAD_KINDS[threads.CONFIRM][1] == config.INTENT_CONFIRM_TIMEOUT_S


# ── 8. Table Test: Help Section Phrases Map to Intents ───────────────────────

@pytest.mark.parametrize(
    "phrase,expected_intent",
    [
        ("start interview", "START_INTERVIEW"),
        ("mock interview", "START_INTERVIEW"),
        ("practice my weak topic", "PRACTICE_WEAK_TOPIC"),
        ("revise my last interview", "REVISE_LAST_INTERVIEW"),
        ("interview stats", "INTERVIEW_STATS"),
        ("cancel interview", "STOP_INTERVIEW"),
        ("play trivia", "GAME_TRIVIA"),
        ("word guess", "GAME_WORD_GUESS"),
        ("guess the number", "GAME_GUESS_NUMBER"),
        ("rock paper scissors", "GAME_RPS"),
        ("hide and seek", "GAME_HIDE_AND_SEEK"),
        ("memory cards", "GAME_MEMORY_CARDS"),
        ("reaction time", "GAME_REACTION_TIME"),
        ("quick draw", "GAME_QUICK_DRAW"),
        ("recenter", "GESTURE_RECENTER"),
        ("precision mode", "GESTURE_PRECISION"),
        ("start hand play", "HAND_PLAY"),
        ("stop hand play", "HAND_PLAY"),
        ("play some song", "PLAY_MUSIC"),
        ("stop music", "STOP_MUSIC"),
        ("next track", "MEDIA_NEXT"),
        ("previous track", "MEDIA_PREVIOUS"),
        ("open youtube coding", "YOUTUBE_SEARCH"),
        ("who is Ada Lovelace", "WHO_IS"),
        ("weather in Tokyo", "WEATHER_LOCATION"),
        ("what's the weather", "WEATHER_CURRENT"),
        ("time in London", "TIME_IN"),
        ("news today", "NEWS_TODAY"),
        ("gold price", "GOLD_PRICE"),
        ("calculate 2 + 2", "CALCULATE"),
        ("what's my ip", "MY_IP"),
        ("what time is it", "SYSTEM_TIME"),
        ("what's the date", "SYSTEM_DATE"),
        ("battery", "SYSTEM_BATTERY"),
        ("full system report", "SYSTEM_FULL_REPORT"),
        ("lock the screen", "SYSTEM_LOCK"),
        ("screenshot", "SYSTEM_SCREENSHOT"),
        ("remind me in 10 minutes to stretch", "REMIND_ONESHOT"),
        ("brief me", "MORNING_BRIEFING"),
        ("recap my day", "EVENING_RECAP"),
        ("help", "HELP"),
        ("bye", "BYE"),
    ],
)
def test_help_section_phrases_map_to_intents(phrase, expected_intent):
    matched = REGISTRY.match(phrase)
    assert matched is not None, f"Phrase '{phrase}' did not match any intent"
    intent, _info = matched
    assert intent.name == expected_intent, f"Phrase '{phrase}' matched {intent.name}, expected {expected_intent}"


def test_screen_lock_needs_the_whole_words():
    # It runs on voice without asking first, so "clock", "unlock",
    # "screenshot" or "upcoming" must never lock the PC.
    lock = REGISTRY.get("SYSTEM_LOCK")
    for text in ("lock the screen", "lock my pc", "please lock my computer", "lock the laptop"):
        assert lock.matcher(text), text
    for text in ("set an alarm clock on my computer", "unlock my screen", "take a screenshot and lock it",
                 "my upcoming block of meetings", "what's on my calendar at 5 o'clock, upcoming"):
        assert not lock.matcher(text), text


def test_respond_speaks_through_the_orchestrator_when_state_has_one():
    """BrowserWorker attaches state.orchestrator (nikki/ui/bubble.py); once
    it's there, respond() must use its say() gateway instead of calling
    tts directly -- so Phase 2's speak-or-not gate (added to that one
    method) covers every intent's reply, not just the ones still calling
    tts by hand."""
    calls = []
    orchestrator = SimpleNamespace(say=lambda text, mood=None, **kw: calls.append((text, mood, kw)))
    state = SimpleNamespace(bus=None, mood="playful", threads=ThreadStore(), orchestrator=orchestrator)

    respond(state, ActionResult(intent="TEST_ACTION", speech="All done!", emotion="happy"))
    respond(state, ActionResult(intent="TEST_PRIVATE", speech="hunter2", record_as="read a note aloud"))

    assert calls == [
        ("All done!", "happy", {}),
        ("hunter2", "playful", {"record_as": "read a note aloud"}),  # no emotion override: falls back to state.mood
    ]


def test_respond_falls_back_to_plain_tts_without_an_orchestrator(monkeypatch):
    from nikki.core import intents as intents_mod

    spoken = []
    monkeypatch.setattr(intents_mod.tts, "say", lambda text, **kw: spoken.append((text, kw)))
    state = SimpleNamespace(bus=None, mood="playful", threads=ThreadStore())  # no .orchestrator

    respond(state, ActionResult(intent="TEST_ACTION", speech="All done!", emotion="happy"))

    assert spoken == [("All done!", {"mood": "happy"})]
