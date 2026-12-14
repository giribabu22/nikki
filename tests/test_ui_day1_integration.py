"""Tests for Day 1 UI integration fixes across voice retry, emotion sync,
state-machine tier gating, PEEK_AT_WINDOW curiosity lines, and body gestures."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from nikki.ai import character, goals
from nikki.avatar import signature_behaviors, sprites
from nikki.core.orchestrator import Trace
from nikki.interaction import stt, tts
from nikki.ui import bubble as ui
from nikki.ui.ui_menu import MenuMixin
from nikki.ui.ui_speech import SpeechMixin


def _make_voice_worker(monkeypatch, scripted):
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
    w.orchestrator = SimpleNamespace(
        trace=Trace(),
        say=lambda text, mood=None, **kw: ui.tts.say(text, mood=mood, **kw),
        perform=lambda text, emotion=None, **kw: ui.tts.perform(text, emotion, **kw),
    )
    queue_items = list(scripted)

    def fake_listen(phrase_time_limit=4, timeout=5, pause_threshold=None):
        listens.append(timeout)
        text, status, conf = queue_items.pop(0) if queue_items else (None, "silence", None)
        ui.stt.last_status = status
        ui.stt.last_confidence = conf
        return text

    monkeypatch.setattr(ui.stt, "listen", fake_listen)
    monkeypatch.setattr(ui, "handle", lambda text, browser, state: handled.append(text))
    monkeypatch.setattr(tts, "say", lambda text, **_k: said.append(text))
    return SimpleNamespace(w=w, handled=handled, said=said, listens=listens, events=events)


def test_unclear_tap_prompts_clarification_and_retries_once(monkeypatch):
    ctx = _make_voice_worker(
        monkeypatch,
        [
            (None, "unclear", None),
            ("what time is it", "heard", "high"),
        ],
    )
    ctx.w._listen_and_respond(browser=None)

    assert ctx.listens[:2] == [ui._TAP_LISTEN_S, ui._TAP_RETRY_S]
    assert ctx.said and ctx.said[0] in ui._CLARIFY_LINES
    assert ctx.handled == ["what time is it"]
    assert ("state_changed", "speaking") in ctx.events
    assert ("state_changed", "listening") in ctx.events
    assert ctx.events[-1] == ("state_changed", "idle")


def test_low_confidence_in_converse_retries_once_instead_of_dropping(monkeypatch):
    ctx = _make_voice_worker(
        monkeypatch,
        [
            ("hello nikki", "heard", "high"),
            ("blurgh mumble", "heard", "low"),
            ("tell me a joke", "heard", "high"),
            (None, "silence", None),
        ],
    )
    ctx.w._listen_and_respond(browser=None)

    assert ctx.handled == ["hello nikki", "tell me a joke"]
    assert len(ctx.said) == 1 and ctx.said[0] in ui._CLARIFY_LINES


def test_on_llm_emotion_maps_inferred_emotions_cleanly():
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._bounce_start = None
    b.worker = SimpleNamespace(state=SimpleNamespace(mood="content"))

    b._on_llm_emotion(emotion="sad")
    assert b.mood == "nervous"
    assert b.worker.state.mood == "nervous"

    b._on_llm_emotion(emotion="empathetic")
    assert b.mood == "grateful"

    b._on_llm_emotion(emotion="thoughtful")
    assert b.mood == "curious"

    b._on_llm_emotion(emotion="concerned")
    assert b.mood == "nervous"

    b._on_llm_emotion(emotion="surprised")
    assert b.mood == "shocked"
    assert b._bounce_start is not None


def test_ambient_gate_blocks_when_chasing_or_petting():
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b._drag_offset = None
    b._cursor_mode = None
    b._petted_this_press = False

    assert b._ambient_gate_open() is True

    b._cursor_mode = "chase"
    assert b._ambient_gate_open() is False

    b._cursor_mode = None
    b._petting = True
    assert b._ambient_gate_open() is False


def test_peek_at_window_preserves_curiosity_signature_line(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr(signature_behaviors, "maybe_signature_line", lambda *_a, **_k: "Ooh, what's that?")

    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "curious"
    b._drag_offset = None
    b._is_wandering = False
    b._falling = False
    b._sitting = False
    b._dancing_until = 0.0
    b._forced_action = None
    b._personality = SimpleNamespace(traits=lambda: {})
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode="normal", current_app="chrome"),
        state=SimpleNamespace(
            needs=SimpleNamespace(snapshot=lambda: {"energy": 0.5, "sleepiness": 0.1, "curiosity": 0.8, "playfulness": 0.5}, idle_ticks=0),
            situation=SimpleNamespace(focus_state="light"),
            affection=SimpleNamespace(level=0.5),
            daily_life=SimpleNamespace(check=lambda *_a, **_k: goals.PEEK_AT_WINDOW),
            user_controls=SimpleNamespace(autonomous_duration_factor=lambda: 1.0),
        ),
    )
    b._chatter_allowed = lambda: True
    b._adopt_activity_mood = lambda _g: None
    spoken = []
    b._say_ambient = lambda line, mood=None: spoken.append(line)

    b._on_daily_life_tick()
    assert len(spoken) == 1
    assert "Ooh, what's that?" in spoken[0]
    assert "Chrome" in spoken[0]


def test_play_performance_body_supports_agree_and_nod(monkeypatch):
    class FakeHost(SpeechMixin):
        def __init__(self):
            self.status = "speaking"
            self._drag_offset = None
            self._is_wandering = False
            self._dancing_until = 0.0
            self._action = "idle"
            self._sitting = False
            self.actions = []

        def _playing_dead(self):
            return False

        def _admit_beat(self, _name, reactive=False):
            return True

        def _settle_sitting(self):
            pass

        def _set_action(self, name, clip, on_done=None):
            self.actions.append((name, clip))

    monkeypatch.setattr(sprites, "BOW", ["bow_0.png"])
    host = FakeHost()
    host._play_performance_body("agree")
    host._play_performance_body("nod")
    assert host.actions == [("bow", ["bow_0.png"]), ("bow", ["bow_0.png"])]

    host3d = FakeHost()
    host3d._avatar_3d = object()
    host3d._play_performance_body("agree")
    host3d._play_performance_body("nod")
    assert host3d.actions == [("agree", ["bow_0.png"]), ("agree", ["bow_0.png"])]


def test_menu_toggle_mute_clears_focus_and_publishes_event(monkeypatch):
    published = []
    said = []
    monkeypatch.setattr(tts, "say", lambda text, **_k: said.append(text))

    owner = SimpleNamespace(
        worker=SimpleNamespace(
            state=SimpleNamespace(muted=False, muted_by_meeting=True, focus_until=object()),
            bus=SimpleNamespace(publish=lambda name, **p: published.append((name, p))),
        ),
        _muted_by_pose=True,
    )
    MenuMixin._toggle_mute(owner)
    assert owner.worker.state.muted is True
    assert owner.worker.state.focus_until is None
    assert published[-1] == ("mute_changed", {"muted": True})

    MenuMixin._toggle_mute(owner)
    assert owner.worker.state.muted is False
    assert owner.worker.state.muted_by_meeting is False
    assert owner._muted_by_pose is False
    assert published[-1] == ("mute_changed", {"muted": False})
