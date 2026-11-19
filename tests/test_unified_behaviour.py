"""End-to-end flows through the unified behaviour pipeline:

    user action -> event recognition (social_cues / bus event)
               -> context analysis + emotion update (EmotionEngine)
               -> "emotion_update" -> behaviour decision (character_brain)
               -> avatar gesture / pose (ui_emotion, ui_animation)
               -> voice (the reply, spoken in that same feeling)

Everything runs for real -- a real NikkiState and its emotion engine, the
real EventBus, commands.handle and its intent dispatch, the worker's and
the Bubble's own wiring methods (_wire_emotion), the reaction table, tts's
interruption state -- except the true I/O boundaries: audio playback, the
LLM, the microphone, and Qt geometry (a Bubble built without a window).
Each flow checks that every dependent system moved together: engine,
NikkiState.mood, Bubble.mood, the bus event, the gesture, and the voice.
"""
import queue
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QPoint

from nikki.core.orchestrator import Trace
from nikki.automation import commands
from nikki.avatar import reactions, sprites
from nikki.core import state as state_module
from nikki.core import state_machine
from nikki.core.bus import EventBus
from nikki.core.state import NikkiState
from nikki.interaction import stt, tts
from nikki.ui import bubble as ui
from nikki.ui import ui_reactions

_REAL_SAY = tts.say


class Harness:
    def __init__(self, monkeypatch, hour: int, affection: float):
        self.timeline: list[tuple] = []
        self.moods: list[dict] = []
        self.statuses: list[str] = []
        self.bus = EventBus()

        class _Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 10, 30, hour, 0)

        monkeypatch.setattr(state_module, "datetime", _Clock)
        self.state = NikkiState()
        self.state.bus = self.bus
        self.state.personality = SimpleNamespace(traits=lambda: {})  # deterministic: no rolled traits
        self.state.affection.score = affection

        # The worker's real wiring, in BrowserWorker's order (engine, then availability).
        worker = ui.BrowserWorker.__new__(ui.BrowserWorker)
        worker.bus, worker.state, worker._jobs = self.bus, self.state, queue.Queue()
        worker._last_exchange_at = time.monotonic()
        worker.level_meter = SimpleNamespace(start=lambda: None, stop=lambda: None)
        worker.orchestrator = SimpleNamespace(trace=Trace(), say=lambda text, mood=None, **kw: ui.tts.say(text, mood=mood, **kw), perform=lambda text, emotion=None, **kw: ui.tts.perform(text, emotion, **kw))
        worker._wire_emotion()
        self.state.availability.subscribe_to(self.bus)
        self.worker = worker

        b = ui.Bubble.__new__(ui.Bubble)
        for name, value in dict(
            status="idle", _drag_offset=None, _is_wandering=False, _wander_target=None, _patrol_facing=None,
            _following=False, _cursor_mode=None, _falling=False, _sitting=False, _forced_action=None,
            _forced_until=0.0, _dying_until=0.0, _dancing_until=0.0, _celebrating_until=0.0, _bounce_start=None,
            _bounce_intensity=1.0, _facing=1, _action="idle", _action_frames=[], _frame_index=0,
            _frame_elapsed_ms=0.0, _on_action_done=None, _os_idle_napping=False, _last_gesture_at={},
            _idle_since=0.0, _last_check_at=0.0, _unanswered_checks=0, _last_reaction={},
            _last_ambient_speech_at=0.0, _last_teased_at=0.0, _cursor_follow_enabled=True,
            _personality=self.state.personality, worker=worker, _cursor_play=ui.CursorPlayDetector(),
        ).items():
            setattr(b, name, value)
        b.update = lambda: None
        b._chatter_allowed = lambda: True
        b._face_cursor = lambda: self.timeline.append(("faced_user",))
        b._try_start_follow = lambda forced_mode=None: self.timeline.append(("follow", forced_mode))
        b._say_ambient = lambda line, mood=None: self.timeline.append(("ambient_line", line, mood))
        real_set_action = b._set_action

        def _set_action(name, frames, on_done=None):
            self.timeline.append(("action", name))
            real_set_action(name, frames, on_done)

        b._set_action = _set_action
        self.bubble = b
        # Observers, ahead of the Bubble so they record a change before what it causes.
        self.bus.subscribe("emotion_update", lambda **e: (self.moods.append(e), self.timeline.append(("mood", e["new"], e["cause"]))))
        self.bus.subscribe("state_changed", lambda status, **_: self.statuses.append(status))
        # The Bubble's real wiring: the emotion half, the reaction table, presence.
        b._wire_emotion(self.bus)
        for event in reactions.REACTIONS:
            self.bus.subscribe(event, lambda _e=event, **payload: b._dispatch_reaction(_e, **payload))
        self.bus.subscribe("idle_state", b._on_idle_state)
        self.bus.subscribe("session_locked", b._on_session_locked)
        self.state.mood = "content"  # her startup baseline

    def said(self):
        return [entry for entry in self.timeline if entry[0] == "say"]

    def index(self, entry):
        return self.timeline.index(entry)

    def assert_synced(self):
        """Every reader sees the one emotional state."""
        engine_mood = self.state.emotion.mood
        assert self.state.mood == self.bubble.mood == engine_mood
        if self.moods:
            assert self.moods[-1]["new"] == engine_mood


@pytest.fixture
def make(monkeypatch):
    QCoreApplication.instance() or QCoreApplication([])
    for clip in ("IDLE", "WAVE", "CHEER", "THANK_YOU", "TEASE", "TURN", "STRETCH", "SLEEPY", "HAPPY", "SAD", "BOW", "SIT"):
        monkeypatch.setattr(sprites, clip, [f"{clip.lower()}0", f"{clip.lower()}1"])
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    monkeypatch.setattr(tts, "sd", SimpleNamespace(stop=lambda: None))
    monkeypatch.setattr(ui, "AUTH_REQUIRED", False)
    built = []

    def _make(hour=12, affection=50.0):
        h = Harness(monkeypatch, hour, affection)
        monkeypatch.setattr(tts, "say", lambda text, mood=None, **_k: h.timeline.append(("say", text, mood, h.state.mood)))
        monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **_k: h.timeline.append(("say", text, emotion, h.state.mood)))
        built.append(h)
        return h

    yield _make
    for h in built:
        tts.remove_interrupt_listener(h.worker._on_interrupted)


# -- 1. Greeting -> happy -> wave -> spoken response ------------------------------

def test_greeting_makes_her_happy_waves_then_answers(make):
    h = make()
    commands.handle("hello", None, h.state)
    assert ("mood", "happy", "user_greeted") in h.timeline
    assert ("action", "wave") in h.timeline
    reply = h.said()[0]
    assert reply[1]  # some greeting, whoever wrote it (wording is not pinned)
    # feeling first, then the body, then the voice -- all one moment
    assert h.index(("mood", "happy", "user_greeted")) < h.index(("action", "wave")) < h.index(reply)
    assert reply[3] == "happy"  # the shared state already felt it when she spoke
    h.assert_synced()


def test_a_hello_while_she_is_still_excited_keeps_the_feeling_but_still_gets_a_wave(make):
    h = make(affection=0.0)  # a stranger's hello is milder than a win
    h.bus.publish("game_win")
    commands.handle("hello", None, h.state)
    assert h.state.mood == "excited"  # the hello was too mild to replace it...
    assert ("action", "wave") in h.timeline  # ...but she still answers it
    h.assert_synced()


def test_a_reunion_greeting_is_excited(make):
    h = make()
    h.state.availability.last_absence_s = 3 * 3600.0
    commands.handle("hi nikki", None, h.state)
    assert h.state.mood == "excited"
    h.assert_synced()


# -- 2. Cursor interaction -> playful -> cursor chase ---------------------------------

def test_waving_the_cursor_around_her_makes_her_playful_and_she_gives_chase(make, monkeypatch):
    h = make()
    b = h.bubble
    clock = {"t": 0.0}
    monkeypatch.setattr(ui_reactions, "time", SimpleNamespace(monotonic=lambda: clock["t"]))
    b.mapToGlobal = lambda _p: QPoint(500, 500)
    b.width = b.height = lambda: 100
    for i in range(20):
        clock["t"] = i * 0.1
        offset = 70 if i % 2 else -70
        monkeypatch.setattr(ui_reactions, "QCursor", SimpleNamespace(pos=lambda o=offset: QPoint(500 + o, 500)))
        b._publish_proximity()
    assert ("mood", "playful", "cursor_play") in h.timeline
    assert ("follow", "chase") in h.timeline
    h.assert_synced()


def test_no_play_invitation_while_she_is_being_held(make, monkeypatch):
    h = make()
    b = h.bubble
    b._drag_offset = QPoint(1, 1)  # ATTENTION tier: the ambient gate is closed
    monkeypatch.setattr(ui_reactions, "QCursor", SimpleNamespace(pos=lambda: QPoint(560, 500)))
    b.mapToGlobal = lambda _p: QPoint(500, 500)
    b.width = b.height = lambda: 100
    for _ in range(30):
        b._publish_proximity()
    assert not any(e[0] == "follow" for e in h.timeline)


# -- 3. User interruption -> stop speech -> listening ------------------------------------

def test_tapping_mid_reply_stops_the_rest_and_she_turns_to_listen(make, monkeypatch):
    h = make()
    h.bubble._is_wandering = True
    spoken = []

    def perform(text, emotion=None, **_k):
        spoken.append(text)
        if len(spoken) == 1:
            tts.stop_speaking()  # the tap lands during the first sentence

    monkeypatch.setattr(tts, "perform", perform)
    monkeypatch.setattr(commands.llm, "build_context", lambda _s, **_k: {})
    monkeypatch.setattr(
        commands.llm, "stream_complete_with_history",
        lambda *_a, **_k: iter([("Once upon a time.", None), ("There was a spider.", None), ("The end.", None)]),
    )
    commands._stream_ai_reply(h.state, "tell me a story", [])
    assert spoken == ["Once upon a time."]  # the rest of the reply is dropped, not voiced after the cut
    assert tts.interrupted()
    assert ("mood", "curious", "user_interrupted") in h.timeline
    assert h.bubble._is_wandering is False and ("faced_user",) in h.timeline  # stops and pays attention
    assert h.worker._jobs.empty()  # a tap queues its own listen (ui_drag.py)

    # Anything else said in the interrupted turn is dropped too.
    before = tts.last_said
    _REAL_SAY("and another thing")
    assert tts.last_said == before

    # The tap's listen job: the interrupt clears and she listens.
    monkeypatch.setattr(stt, "listen", lambda **_k: None)
    h.worker._run_job(None, "tap", [])
    assert "listening" in h.statuses
    assert not tts.interrupted()


def test_talking_over_her_queues_a_listen(make):
    h = make()
    tts.stop_speaking(source="voice")
    assert h.worker._jobs.get_nowait() == ("tap",)
    assert h.state.mood == "curious"


# -- 4. Goodnight -> sleepy -> yawn -> sleep -------------------------------------------------

def test_good_night_makes_her_sleepy_she_yawns_and_falls_asleep(make):
    h = make(hour=23)
    b = h.bubble
    commands.handle("good night", None, h.state)
    assert ("mood", "sleepy", "user_said_goodnight") in h.timeline
    assert ("action", "stretch") in h.timeline  # the yawn
    reply = h.said()[0]
    assert reply[1] and reply[3] == "sleepy"  # wording varies; the shared state already felt it
    assert h.state.muted
    b._on_action_done()  # the yawn clip finishes
    assert b._os_idle_napping and b._action == "sleepy"

    b._sync_action()
    assert b._action == "sleepy"  # the nap holds on the next tick
    b.status = "speaking"
    b._sync_action()
    assert b._action == "idle"  # never asleep while talking
    b.status = "idle"
    b._sync_action()
    assert b._action == "sleepy"  # and back to sleep after

    b._on_llm_emotion(emotion="happy")  # a happy-tagged reply can't stomp being sleepy
    assert h.state.mood == "sleepy"
    h.assert_synced()


def test_good_night_mid_afternoon_is_just_a_goodbye_wave(make):
    h = make(hour=15)
    commands.handle("good night", None, h.state)
    assert h.state.mood == "content"
    assert ("action", "wave") in h.timeline
    assert not h.bubble._os_idle_napping


# -- 5. User returns -> recognition -> excited greeting -----------------------------------------

def test_coming_back_after_hours_wakes_her_with_a_stretch_and_an_excited_welcome(make):
    h = make()
    b = h.bubble
    b._os_idle_napping = True
    b._unanswered_checks = 2
    h.state.availability.idle = True
    h.state.availability.left_at = time.time() - 2 * 3600
    h.bus.publish("idle_state", idle=False)
    assert h.state.availability.last_absence_s > 3600  # recognized: a long absence
    assert ("action", "stretch") in h.timeline
    assert ("mood", "excited", "welcomed_back") in h.timeline
    assert h.index(("action", "stretch")) < h.index(("mood", "excited", "welcomed_back"))
    lines = [e for e in h.timeline if e[0] == "ambient_line"]
    assert lines and lines[0][1] in reactions.WELCOME_BACK_LINES
    assert b._bounce_start is not None  # the happy hop
    assert b._unanswered_checks == 0 and not b._os_idle_napping
    h.assert_synced()


def test_back_from_a_few_minutes_away_is_a_calmer_hello(make):
    h = make()
    h.bubble._os_idle_napping = True
    h.state.availability.idle = True
    h.state.availability.left_at = time.time() - 120
    h.bus.publish("idle_state", idle=False)
    assert h.state.mood == "happy"
    assert h.moods[-1]["intensity"] < 0.5


# -- 6. Task completion -> proud -> celebration ----------------------------------------------------

def test_finishing_something_makes_her_proud_and_she_celebrates(make):
    h = make()
    b = h.bubble
    commands.handle("I finally finished my essay", None, h.state)
    assert ("mood", "proud", "user_accomplished") in h.timeline
    assert b._celebrating_until > time.monotonic() and b._bounce_start is not None
    assert ("action", "cheer") in h.timeline
    assert h.said()[0][3] == "proud"  # whatever she says next, she says it proud
    assert b.status == "idle"  # a gesture never takes over the conversation tier
    h.assert_synced()


def test_a_reply_without_its_own_emotion_is_voiced_in_her_current_feeling(make, monkeypatch):
    h = make()
    h.state.emotion.feel("user_praised")
    monkeypatch.setattr(commands.llm, "build_context", lambda _s, **_k: {})
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", lambda *_a, **_k: iter([("Thank you!", None)]))
    commands._stream_ai_reply(h.state, "you're the best", [])
    assert h.said()[-1][1:3] == ("Thank you!", "proud")


# -- 7. Simultaneous events -> priority resolution -------------------------------------------------

def test_mid_conversation_an_ambient_gesture_waits_but_a_conversational_one_plays(make):
    h = make()
    b = h.bubble
    b.status = "thinking"
    h.bus.publish("ignored")
    assert h.state.mood == "grumpy"  # she still feels it...
    assert ("faced_user",) not in h.timeline  # ...but the AMBIENT look waits
    assert not any(e[0] == "ambient_line" for e in h.timeline)  # and so does the sulk line
    commands.handle("thank you", None, h.state)
    assert h.state.mood == "grateful"
    assert ("action", "thank_you") in h.timeline  # CONVERSATION tier: allowed
    h.assert_synced()


def test_a_celebration_in_progress_is_not_interrupted_by_a_lower_tier_gesture(make):
    h = make()
    h.bubble.status = "reacting"
    commands.handle("hello", None, h.state)
    assert h.state.mood == "happy"
    assert ("action", "wave") not in h.timeline


def test_strong_feelings_hold_drift_waits_and_decay_settles_home(make):
    h = make()
    engine = h.state.emotion
    h.bus.publish("game_win")
    assert h.state.mood == "excited"
    h.bus.publish("user_interrupted", source="tap")  # weaker: can't stomp it
    assert h.state.mood == "excited"
    h.bubble._set_baseline_mood("sleepy", "drift")  # the drift timer, mid-reaction
    assert h.state.mood == "excited" and engine.state.baseline == "sleepy"
    now = time.monotonic()
    engine.tick(now=now + 10_000)
    assert h.state.mood == "happy"  # excited settles through happy...
    engine.tick(now=now + 20_000)
    assert h.state.mood == "sleepy"  # ...then home to the baseline
    assert [m["new"] for m in h.moods][-3:] == ["excited", "happy", "sleepy"]
    h.assert_synced()


def test_a_teasing_sulk_ends_with_an_apology_when_it_resolves(make, monkeypatch):
    h = make(affection=0.0)  # a stranger: teasing isn't banter
    h.bubble._last_teased_at = time.monotonic()
    h.bus.publish("teased")
    assert h.state.mood == "grumpy"
    h.state.emotion.tick(now=time.monotonic() + 10_000)
    lines = [e[1] for e in h.timeline if e[0] == "ambient_line"]
    assert any(line in ui_reactions.APOLOGY_LINES for line in lines)


def test_while_you_are_idle_she_checks_on_you_and_backs_off(make):
    h = make()
    b = h.bubble
    h.state.availability.idle = True
    b._idle_since = time.monotonic() - 3600
    b._os_idle_napping = True
    h.bus.publish("background_tick")
    assert ("faced_user",) in h.timeline and b._unanswered_checks == 1
    h.timeline.clear()
    h.bus.publish("background_tick")  # straight away again: backing off
    assert ("faced_user",) not in h.timeline
    h.bus.publish("tap")  # you're there: the slate is clean
    assert b._unanswered_checks == 0


def test_the_hud_and_log_explain_every_transition(make):
    from nikki.core import debug_log

    h = make()
    commands.handle("you're amazing", None, h.state)
    kinds = [(e.get("category"), e.get("kind")) for e in debug_log.recent_events(50)]
    assert ("emotion", "reaction") in kinds
    behaviour = [e for e in debug_log.recent_events(50) if e.get("category") == "behaviour"]
    assert behaviour and behaviour[-1]["event"] == "user_praised" and behaviour[-1]["reason"]
    assert state_machine.STATUS_TIER["speaking"] == state_machine.CONVERSATION


# -- avatar sync: the body and mouth follow the voice ----------------------------------------

def test_the_mouth_moves_only_while_her_voice_is_playing(monkeypatch):
    from nikki.avatar import performance

    b = ui.Bubble.__new__(ui.Bubble)
    b._active_performance = None
    b._last_shown_speech = None
    b._performance_mood = None
    b._speech_hide_timer = SimpleNamespace(start=lambda _ms: None)
    b._update_speech_text = lambda *_a, **_k: None
    b._play_performance_body = lambda *_a, **_k: None
    perf = performance.build_performance("Hello there friend", 1.5, mood="happy")
    monkeypatch.setattr(tts, "current_performance", perf)
    shapes = set()
    for step in range(1, 15):
        monkeypatch.setattr(tts, "playback_started_at", time.monotonic() - step * 0.1)
        b._poll_speech()
        assert b._voice_live
        shapes.add(b._mouth_open)
    assert shapes == {True, False}  # it opens and closes with the words
    monkeypatch.setattr(tts, "playback_started_at", None)
    b._speech = SimpleNamespace(isVisible=lambda: False)
    b._poll_speech()
    assert not b._voice_live and not b._mouth_open


# -- conversation knows why she feels what she feels ------------------------------------------

def test_the_ai_is_told_what_caused_her_mood(make):
    from nikki.ai import llm

    h = make()
    # Frozen clock: the praise reaction peaks at exactly the 0.7 "strongly"
    # threshold and decays in real time, so a slow run used to read it a few
    # seconds late as plain "proud".
    h.state.emotion._clock = lambda: 1_000.0
    assert "why:" not in llm._format_context(llm.build_context(h.state))  # an ordinary mood has no cause
    commands.handle("you're amazing", None, h.state)
    context = llm._format_context(llm.build_context(h.state))
    assert "Nikki's mood: proud (strongly) -- why: the user complimented her" in context


def test_her_own_replys_tone_is_not_reported_as_a_cause(make):
    from nikki.ai import llm

    h = make()
    h.bubble._on_llm_emotion(emotion="curious")
    assert h.state.mood == "curious"
    assert "why:" not in llm._format_context(llm.build_context(h.state))


# -- feelings are remembered, recapped and visible -----------------------------------------------

def test_fresh_feelings_are_journaled_but_settling_and_her_own_tone_are_not(make, tmp_path):
    from nikki.ai import session_journal

    h = make()
    # Its own folder: the default one is shared by every NikkiState the suite builds,
    # so feelings journaled by earlier tests would be loaded in here.
    h.state.journal = session_journal.SessionJournal(directory=tmp_path)
    h.state.journal.subscribe_to(h.bus)
    commands.handle("I finally finished my essay", None, h.state)
    h.bubble._on_llm_emotion(emotion="happy")  # her reply's tone: not a moment
    h.state.emotion.tick(now=time.monotonic() + 10_000)  # settling down: not a moment
    feelings = [e for e in h.state.journal.recent(50, kinds=("feeling",))]
    assert [e.summary for e in feelings] == ["felt proud: you finished something"]
    assert h.state.journal.today_summary()["feelings"] == [{"mood": "proud", "cause": "user_accomplished"}]


def test_the_evening_recap_mentions_the_warmest_moment_of_the_day():
    from nikki.companion import daily

    assert daily._feeling_recap_line([
        {"mood": "proud", "cause": "user_accomplished"},
        {"mood": "grumpy", "cause": "teased"},
        {"mood": "proud", "cause": "build_success"},
        {"mood": "proud", "cause": "user_praised"},
    ]) == "I was really proud of you for getting things done."
    assert daily._feeling_recap_line([{"mood": "grumpy", "cause": "teased"}]) is None  # never recaps the bad bits
    assert daily._feeling_recap_line([]) is None


def test_the_debug_hud_shows_the_live_feeling_and_why(make):
    h = make()
    assert "baseline" in h.bubble._feeling_hud_line()
    commands.handle("thank you", None, h.state)
    line = h.bubble._feeling_hud_line()
    assert "grateful" in line and "s left" in line and "you thanked her" in line
