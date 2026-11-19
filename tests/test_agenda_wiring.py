"""Tests for M2's wiring (docs/NIKKI_MASTER_PLAN.md): the Bubble's agenda beat
loop (ui_agenda.py), the meeting lifecycle (worker tracking, quiet mode
on and back off, the check-in), goal-aware quips, and the break-return
follow-up. Same "construct via __new__" approach as the other ui_*.py
tests: no real Qt widgets."""
import json
import time
from types import SimpleNamespace

import pytest

from nikki.ai import goals, threads
from nikki.ai.agenda import Agenda, Availability
from nikki.ai.conversation import ConversationContext
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.companion import meetings
from nikki.ui import bubble as ui
from nikki.ui import ui_agenda


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))

    def subscribe(self, *_a):
        pass


def _bubble(**state_overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._falling = False
    b._dancing_until = 0.0
    b._last_ambient_speech_at = -10_000.0
    state = SimpleNamespace(
        agenda=Agenda(), availability=Availability(), threads=ThreadStore(), meeting=None,
        muted=False, muted_by_meeting=False,
        user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0),
        daily_life=SimpleNamespace(current_goal=None),
    )
    for key, value in state_overrides.items():
        setattr(state, key, value)
    b.worker = SimpleNamespace(state=state, bus=_Bus(), context=SimpleNamespace(focus_mode="normal"))
    b.spoken = []
    b._speak_unprompted = lambda text, mood=None, reason="ambient": b.spoken.append(text)
    b.retries = []
    b._agenda_retry = SimpleNamespace(isActive=lambda: False, start=b.retries.append)
    b.followed = []
    b._try_start_follow = lambda *a, **k: b.followed.append(1)
    return b


# -- the beat loop -------------------------------------------------------------------


def test_a_beat_speaks_the_pick_and_opens_its_question_first():
    b = _bubble()
    b.worker.state.agenda.propose(
        "briefing", "Good morning! What are we starting with?", 0.7, 3600,
        thread=(threads.PLAN_TODAY, {"question": "What are we starting with?"}),
    )
    b._run_agenda()
    assert b.spoken == ["Good morning! What are we starting with?"]
    thread = b.worker.state.threads.active()
    assert (thread.kind, thread.question) == (threads.PLAN_TODAY, "What are we starting with?")
    assert b.worker.state.agenda.pending() == []


def test_nothing_is_said_while_the_screen_is_locked():
    b = _bubble()
    b.worker.state.availability._update("locked", True)
    b.worker.state.agenda.propose("reminder", "Reminder: stretch.", 0.9, 3600, merge_key="reminder",
                                  data={"what": "stretch"})
    b._run_agenda()
    assert b.spoken == []
    assert b.worker.state.agenda.last_holds == {"away": 1}
    b.worker.state.availability._update("locked", False)
    b._run_agenda()  # the unlock event triggers a beat
    assert b.spoken == ["Reminder: stretch."]


def test_meeting_and_mute_signals_reach_the_brain():
    b = _bubble(meeting="Standup")
    b.worker.state.agenda.propose("break_offer", "Want a break?", 0.6, 1200)
    b._run_agenda()
    assert b.spoken == [] and b.worker.state.agenda.last_holds == {"meeting": 1}

    b.worker.state.meeting = None
    b.worker.state.muted = True  # "focus mode for 30 minutes"
    b._run_agenda()
    assert b.spoken == [] and b.worker.state.agenda.last_holds == {"muted": 1}


def test_approach_gesture_walks_over_while_speaking():
    b = _bubble()
    b.worker.state.agenda.propose("long_session", "Your laptop's been on for 6+ hours.", 0.6, 3600,
                                  gesture="approach")
    b._run_agenda()
    assert b.followed == [1]


def test_a_spacing_hold_schedules_another_look():
    b = _bubble()
    b._last_ambient_speech_at = time.monotonic()  # just spoke
    b.worker.state.agenda.propose("briefing", "Good morning!", 0.7, 3600)
    b._run_agenda()
    assert b.spoken == [] and b.retries == [ui_agenda._RETRY_BEAT_MS]


def test_a_finished_conversation_triggers_a_beat():
    b = _bubble()
    b.worker.state.agenda.propose("milestone", "We've played ten games!", 0.4, 3600)
    b._on_status_for_agenda("speaking")
    assert b.spoken == []
    b._on_status_for_agenda("idle")
    assert b.spoken == ["We've played ten games!"]


# -- meetings ------------------------------------------------------------------------


def test_meeting_end_lifts_its_quiet_mode_and_checks_in():
    b = _bubble(muted=True, muted_by_meeting=True)
    b._on_meeting_ended(text="Standup")
    state = b.worker.state
    assert state.muted is False and state.muted_by_meeting is False
    (checkin,) = state.agenda.pending()
    assert checkin.text == "How did Standup go?"
    assert checkin.thread == (threads.MEETING_CHECKIN, {"meeting": "Standup"})


def test_meeting_end_leaves_a_mute_the_user_chose():
    b = _bubble(muted=True, muted_by_meeting=False)
    b._on_meeting_ended(text="Standup")
    assert b.worker.state.muted is True


def test_quiet_mode_only_claims_a_mute_it_switched_on():
    entry = {"action": "quiet_mode"}
    b = _bubble()
    b._say_ambient = lambda *_a, **_k: False
    b._set_action = lambda *_a, **_k: None
    b._execute_reaction(entry, {})
    assert (b.worker.state.muted, b.worker.state.muted_by_meeting) == (True, True)

    b2 = _bubble(muted=True)  # already muted by the user
    b2._say_ambient = lambda *_a, **_k: False
    b2._execute_reaction(entry, {})
    assert b2.worker.state.muted_by_meeting is False


def test_ambient_remarks_stay_silent_in_a_meeting(monkeypatch):
    b = _bubble(meeting="Standup")
    del b._speak_unprompted  # use the real path
    spoken = []
    monkeypatch.setattr(ui.SpeechMixin, "_speak_unprompted", lambda self, text, mood=None, reason="": spoken.append(text))
    assert b._say_ambient("Ooh, nice song!") is False
    assert spoken == []


def _worker(state):
    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    w.state = state
    w.bus = _Bus()
    return w


def test_worker_tracks_the_meeting_window(monkeypatch):
    w = _worker(SimpleNamespace(meeting=None))
    now_playing = {"name": "Standup"}
    monkeypatch.setattr(ui, "current_meeting", lambda: now_playing["name"])

    w._track_meeting(joined="Standup")
    assert w.state.meeting == "Standup"
    assert w.bus.events == [("meeting_started", {"text": "Standup"})]

    now_playing["name"] = None  # the scheduled end passed
    w._track_meeting(joined=None)
    assert w.state.meeting is None
    assert w.bus.events[-1] == ("meeting_ended", {"text": "Standup"})


def test_current_meeting_reads_the_schedule(monkeypatch, tmp_path):
    from datetime import datetime

    path = tmp_path / "meetings.json"
    path.write_text(json.dumps([
        {"name": "standup", "start": "09:30", "end": "09:45", "link": "https://meet.google.com/x"},
        {"name": "broken", "start": "nope", "end": "10:00", "link": "x"},
    ]), encoding="utf-8")
    monkeypatch.setattr(meetings, "MEETINGS_FILE", path)
    assert meetings.current_meeting(datetime(2026, 10, 30, 9, 40)) == "standup"
    assert meetings.current_meeting(datetime(2026, 10, 30, 9, 50)) is None


# -- goal-aware quips ------------------------------------------------------------------


@pytest.mark.parametrize(
    "goal, pool",
    [(goals.NAP, "sleepy"), (goals.REST, "sleepy"), (goals.PLAY, "playful"), (goals.EXPLORE, "curious"),
     (goals.WANDER, "content"), (None, "content")],
)
def test_quips_follow_what_she_is_doing(goal, pool):
    b = _bubble(daily_life=SimpleNamespace(current_goal=goal))
    assert b._quip_pool() == pool


# -- answers that schedule or record ----------------------------------------------------


@pytest.fixture
def answering(monkeypatch):
    said = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))
    episodes = []
    state = SimpleNamespace(
        muted=False, bus=_Bus(), level_meter=None, conversation=ConversationContext(),
        threads=ThreadStore(), agenda=Agenda(),
        needs=SimpleNamespace(apply_event=lambda _e: None), session=SimpleNamespace(reset=lambda: None),
        episodic_memory=SimpleNamespace(record=lambda kind, summary, **_k: episodes.append((kind, summary))),
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
    )
    return SimpleNamespace(state=state, said=said, episodes=episodes)


def test_taking_a_break_schedules_a_welcome_back_for_after_you_return(answering):
    answering.state.threads.open(threads.BREAK_OFFER, "Want a break?")
    commands.handle("yes", None, answering.state)
    (welcome,) = answering.state.agenda.pending()
    assert welcome.source == "break_return" and welcome.after_away is True


def test_the_meeting_check_in_answer_is_remembered(answering):
    answering.state.threads.open(threads.MEETING_CHECKIN, "How did Standup go?", {"meeting": "Standup"})
    commands.handle("pretty good, we shipped it", None, answering.state)
    assert answering.episodes == [("meeting", "after Standup you said: pretty good, we shipped it")]
    assert answering.said == ["Got it, thanks for telling me."]


def test_a_new_question_waits_while_the_last_one_is_fresh():
    b = _bubble()
    state = b.worker.state
    state.threads.open(threads.BREAK_OFFER, "Want a break?", now=time.time() - 30)
    state.agenda.propose("meeting_checkin", "How did Standup go?", 0.6, 1800,
                         thread=(threads.MEETING_CHECKIN, {"meeting": "Standup"}))
    b._run_agenda()
    assert b.spoken == [] and state.agenda.last_holds == {"question_pending": 1}
    assert b.retries == [ui_agenda._RETRY_BEAT_MS]

    state.threads.clear()
    state.threads.open(threads.BREAK_OFFER, "Want a break?", now=time.time() - 600)  # long unanswered: move on
    b._run_agenda()
    assert b.spoken == ["How did Standup go?"]
