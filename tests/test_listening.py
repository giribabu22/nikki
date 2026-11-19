"""Talking without a tap per sentence: the follow-up listening loop
(nikki/interaction/follow_up.py + BrowserWorker._listen_and_respond) and
the talk hotkey (nikki/interaction/talk_hotkey.py), with a scripted fake
microphone -- and the hotkey against the real Win32 API on Windows."""
import ctypes
import os
import threading
from types import SimpleNamespace

import pytest

from nikki.core.orchestrator import Trace
from nikki.interaction import follow_up, talk_hotkey, tts
from nikki.ui import bubble as ui
from nikki.ui.ui_menu import MenuMixin

# -- Closing phrases ------------------------------------------------------------------


@pytest.mark.parametrize("text", ["that's all", "That's all, Nikki.", "never mind", "stop listening", "nothing"])
def test_quiet_closers(text):
    assert follow_up.is_quiet_closer(text)


@pytest.mark.parametrize("text", ["what's the weather", "that's all the tabs I need opened", "nothing works"])
def test_not_quiet_closers(text):
    assert not follow_up.is_quiet_closer(text)


@pytest.mark.parametrize("text, ends", [
    ("bye", True), ("bye Nikki", True), ("okay, thanks", True), ("good night", True),
    ("thanks, and what's the weather?", False), ("open notepad", False), ("say bye to mom later", False),
])
def test_endings(text, ends):
    assert follow_up.ends_conversation(text) is ends


def test_on_by_default_and_switchable(monkeypatch):
    monkeypatch.delenv(follow_up.ENV, raising=False)
    assert follow_up.enabled_by_default()
    monkeypatch.setenv(follow_up.ENV, "false")
    assert not follow_up.enabled_by_default()


# -- The conversation loop ----------------------------------------------------------------


@pytest.fixture
def worker(monkeypatch):
    """A BrowserWorker with a scripted microphone: `heard` is what each
    listen returns, in order (None = silence)."""
    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    events, handled, said, listens = [], [], [], []
    w.bus = SimpleNamespace(publish=lambda name, **p: events.append((name, p.get("status"))))
    w.state = SimpleNamespace(
        muted=False,
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
        relationship_memory=SimpleNamespace(note_conversation=lambda: None),
    )
    w.level_meter = SimpleNamespace(start=lambda: None, stop=lambda: None)
    w._needs_reauth = lambda: False
    w._should_greet = lambda: False
    w.conversation_mode = True
    w._in_conversation = False
    w.orchestrator = SimpleNamespace(trace=Trace(), say=lambda text, mood=None, **kw: ui.tts.say(text, mood=mood, **kw), perform=lambda text, emotion=None, **kw: ui.tts.perform(text, emotion, **kw))
    heard = []

    def fake_listen(phrase_time_limit=4, timeout=5, pause_threshold=None):
        listens.append(timeout)
        text = heard.pop(0) if heard else None
        ui.stt.last_status = "heard" if text else "silence"
        return text

    def fake_handle(text, browser, state):
        handled.append(text)
        if text == "mute":
            state.muted = True

    monkeypatch.setattr(ui.stt, "listen", fake_listen)
    monkeypatch.setattr(ui, "handle", fake_handle)
    monkeypatch.setattr(tts, "say", lambda text, **_k: said.append(text))
    return SimpleNamespace(w=w, heard=heard, handled=handled, said=said, listens=listens, events=events)


def _talk(ctx, *heard):
    ctx.heard.extend(heard)
    ctx.w._listen_and_respond(browser=None)


def test_one_tap_carries_a_back_and_forth(worker):
    _talk(worker, "what time is it", "and the date", "should I take a break")
    assert worker.handled == ["what time is it", "and the date", "should I take a break"]
    assert worker.listens == [ui._TAP_LISTEN_S, follow_up.FOLLOW_UP_WAIT_S, follow_up.FOLLOW_UP_WAIT_S, follow_up.FOLLOW_UP_WAIT_S]
    assert worker.said == []  # the closing silence is quiet: no "I didn't hear anything"
    assert worker.events[-1] == ("state_changed", "idle")
    assert worker.w._in_conversation is False


def test_answering_her_question_needs_no_second_tap(worker):
    _talk(worker, "click save in notepad", "yes")
    assert worker.handled == ["click save in notepad", "yes"]


def test_silence_after_a_tap_gets_one_nudge_then_ends_quietly(worker):
    # Live logs: "I didn't hear anything." after 7 of ~22 taps, often from
    # someone who just hadn't started talking within 5 s.
    _talk(worker)
    assert worker.handled == [] and worker.said == ["I'm listening."]
    assert worker.listens == [ui._TAP_LISTEN_S, ui._TAP_RETRY_S]


def test_speaking_after_the_nudge_is_heard(worker):
    _talk(worker, None, "what's the weather")
    assert worker.handled[0] == "what's the weather"
    assert worker.said[0] == "I'm listening."


def test_thats_all_ends_without_a_command(worker):
    _talk(worker, "what's the weather", "that's all, Nikki", "this is never heard")
    assert worker.handled == ["what's the weather"]
    assert worker.said == ["Okay."]


def test_a_goodbye_is_answered_then_listening_stops(worker):
    _talk(worker, "open notepad", "okay bye", "this is never heard")
    assert worker.handled == ["open notepad", "okay bye"]
    assert len(worker.listens) == 2


def test_muting_stops_listening(worker):
    _talk(worker, "mute", "this is never heard")
    assert worker.handled == ["mute"] and len(worker.listens) == 1


def test_off_means_one_listen_per_tap(worker):
    worker.w.conversation_mode = False
    _talk(worker, "what time is it", "this is never heard")
    assert worker.handled == ["what time is it"] and len(worker.listens) == 1


def test_follow_ups_are_capped(worker):
    _talk(worker, *["again"] * 30)
    assert len(worker.handled) == 1 + follow_up.MAX_FOLLOW_UPS


def test_talking_over_her_mid_conversation_adds_no_stray_listen(worker):
    queued = []
    worker.w.submit_tap = lambda: queued.append("tap")
    worker.w._in_conversation = True
    worker.w._on_interrupted("voice")
    assert queued == []
    worker.w._in_conversation = False
    worker.w._on_interrupted("voice")
    assert queued == ["tap"]  # outside a conversation, talking over her still starts a listen


# -- Menu toggle and the hotkey's handler -----------------------------------------------------


def test_menu_toggle_switches_it_for_the_session():
    owner = SimpleNamespace(worker=SimpleNamespace(conversation_mode=True),
                            _conversation_action=SimpleNamespace(isChecked=lambda: False))
    MenuMixin._toggle_conversation_mode(owner)
    assert owner.worker.conversation_mode is False


def test_hotkey_does_what_a_tap_does_and_shows_her_if_hidden():
    calls = []
    fake = SimpleNamespace(isVisible=lambda: False, show=lambda: calls.append("show"),
                           bring_to_top=lambda: calls.append("top"), _on_tapped=lambda: calls.append("tap"))
    ui.Bubble._on_talk_hotkey(fake)
    assert calls == ["show", "top", "tap"]  # back above any window covering her


# -- The hotkey itself --------------------------------------------------------------------------


@pytest.mark.parametrize("spec, expected", [
    ("ctrl+alt+n", (0x3, ord("N"))),
    ("Ctrl + Shift + Space", (0x6, 0x20)),
    ("alt+f9", (0x1, 0x78)),
    ("win+`", (0x8, 0xC0)),
    ("n", None),  # no modifier: would swallow a letter everywhere
    ("ctrl+alt", None),
    ("ctrl+alt+n+m", None),
    ("ctrl+banana", None),
])
def test_parse(spec, expected):
    assert talk_hotkey.parse(spec) == expected


def test_display_and_env(monkeypatch):
    assert talk_hotkey.display("ctrl+alt+n") == "Ctrl+Alt+N"
    monkeypatch.delenv(talk_hotkey.ENV, raising=False)
    assert talk_hotkey.spec_from_env() == "ctrl+alt+n"
    monkeypatch.setenv(talk_hotkey.ENV, "off")
    assert talk_hotkey.spec_from_env() is None


def test_off_or_invalid_never_registers():
    assert not talk_hotkey.TalkHotkey(lambda: None, None).start()
    bad = talk_hotkey.TalkHotkey(lambda: None, "ctrl+banana")
    assert not bad.start() and bad.status.startswith("invalid")


@pytest.mark.skipif(os.name != "nt", reason="Win32 RegisterHotKey")
def test_real_registration_press_and_conflict():
    spec = "ctrl+alt+shift+f24"  # nobody's real shortcut
    pressed = threading.Event()
    first = talk_hotkey.TalkHotkey(pressed.set, spec)
    if not first.start():
        pytest.skip(f"RegisterHotKey not available: {first.status}")
    try:
        assert first.status == "on: Ctrl+Alt+Shift+F24"
        second = talk_hotkey.TalkHotkey(lambda: None, spec)
        assert not second.start()
        assert second.status.startswith("taken by another app")
        # What Windows sends when the keys are pressed.
        ctypes.windll.user32.PostThreadMessageW(first._thread_id, talk_hotkey._WM_HOTKEY,
                                                talk_hotkey._HOTKEY_ID, 0)
        assert pressed.wait(timeout=3)
    finally:
        first.stop()
    assert not first._thread.is_alive()
    again = talk_hotkey.TalkHotkey(lambda: None, spec)  # released on stop
    assert again.start()
    again.stop()


# -- Answering her own questions without a tap -------------------------------------------------

import queue  # noqa: E402

from nikki.ai import threads  # noqa: E402
from nikki.ai.threads import ThreadStore  # noqa: E402
from nikki.core.bus import EventBus  # noqa: E402


@pytest.fixture
def asking(worker, monkeypatch):
    """The worker fixture plus a job queue, an open question, and her voice
    (tts.is_busy) scripted: `speaking` is how many more polls she's still
    talking for."""
    for name in ("QUESTION_START_WAIT_S", "AFTER_QUESTION_PAUSE_S"):
        monkeypatch.setattr(follow_up, name, 0.0)
    w = worker.w
    w._jobs = queue.Queue()
    open_question = {"active": SimpleNamespace(kind="break_offer")}
    w.state.threads = SimpleNamespace(active=lambda: open_question["active"])
    speaking = {"polls": 0}

    def busy():
        if speaking["polls"] > 0:
            speaking["polls"] -= 1
            return True
        return False

    monkeypatch.setattr(tts, "is_busy", busy)
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    worker.speaking, worker.open_question = speaking, open_question
    return worker


def test_her_question_queues_a_listen_for_the_answer(asking):
    asking.w._on_thread_opened(thread="break_offer", question="Want a break?")
    assert asking.w._jobs.get_nowait() == ("answer",)


@pytest.mark.parametrize("blocker", ["in_conversation", "muted", "mode_off"])
def test_no_answer_listen_when(asking, blocker):
    if blocker == "in_conversation":
        asking.w._in_conversation = True  # the follow-up listen already covers it
    elif blocker == "muted":
        asking.w.state.muted = True
    else:
        asking.w.conversation_mode = False
    asking.w._on_thread_opened(thread="break_offer")
    assert asking.w._jobs.empty()


def test_answer_is_heard_and_the_conversation_continues(asking):
    asking.heard.extend(["yes please", "and remind me in an hour"])
    asking.w._listen_for_answer(browser=None)
    assert asking.handled == ["yes please", "and remind me in an hour"]
    assert asking.listens[0] == follow_up.FOLLOW_UP_WAIT_S
    assert asking.said == []
    assert asking.events[-1] == ("state_changed", "idle")
    assert asking.w._in_conversation is False


def test_mic_opens_only_after_she_finishes_asking(asking, monkeypatch):
    asking.speaking["polls"] = 3
    def listen_after_question(**kwargs):
        assert not tts.is_busy(), "listened while she was still asking"
        return None
    monkeypatch.setattr(ui.stt, "listen", lambda phrase_time_limit=6, timeout=5, pause_threshold=None:
                        listen_after_question())
    asking.w._listen_for_answer(browser=None)
    assert asking.speaking["polls"] == 0


def test_silence_closes_it_quietly(asking):
    asking.w._listen_for_answer(browser=None)
    assert asking.handled == [] and asking.said == []
    assert len(asking.listens) == 1


def test_already_answered_question_does_not_open_the_mic(asking):
    asking.open_question["active"] = None
    asking.w._listen_for_answer(browser=None)
    assert asking.listens == []
    assert asking.events == []  # no listening/idle flicker either


def test_unverified_user_gets_no_answer_listen(asking):
    asking.w._needs_reauth = lambda: True
    asking.w._listen_for_answer(browser=None)
    assert asking.listens == []


def test_question_from_a_typed_command_expects_a_typed_answer(asking, monkeypatch):
    def handle_opening_a_question(text, browser, state):
        asking.w._on_thread_opened(thread="confirm", question="Should I click Save in Notepad?")
    monkeypatch.setattr(ui, "handle", handle_opening_a_question)
    asking.w._run_command(browser=None, phrase="click save in notepad")
    assert asking.w._jobs.empty()


def test_real_question_store_and_bus_reach_the_worker(asking):
    bus = EventBus()
    bus.subscribe("thread_opened", asking.w._on_thread_opened)
    store = ThreadStore()
    store.attach_bus(bus)
    store.open(threads.BREAK_OFFER, "You've been at it a while. Want a break?")
    assert asking.w._jobs.get_nowait() == ("answer",)


def test_tap_while_muted_unmutes_and_listens(worker):
    worker.w.state.muted = True
    worker.w.state.focus_until = 12345
    worker.w.state.muted_by_meeting = False
    _talk(worker, "tell me a joke")
    assert worker.w.state.muted is False
    assert worker.w.state.focus_until is None
    assert worker.handled == ["tell me a joke"]


def test_tap_during_a_meeting_keeps_the_meeting_mute(worker):
    worker.w.state.muted = True
    worker.w.state.muted_by_meeting = True
    _talk(worker, "tell me a joke")
    assert worker.w.state.muted is True
    assert worker.w.state.muted_by_meeting is True
