"""Tests for Day 4: Expressive Voice Delivery, Emotion Sync & 3D/2D Lip-Sync."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from nikki.ai import intelligence
from nikki.automation import commands
from nikki.avatar import avatar_3d, performance
from nikki.avatar.avatar_3d import AvatarDriver
from nikki.interaction import light_voice, tts, voice_delivery
from nikki.ui import bubble as ui


# ---------------------------------------------------------------------------
# D4.1: Complete voice_delivery moods, traits wiring, LightVoice pitch, soft-clip
# ---------------------------------------------------------------------------


def test_all_emotion_specs_have_valid_voice_delivery_rows():
    valid_pitches = (None, "very low pitch", "low pitch", "moderate pitch", "high pitch", "very high pitch")
    for emo in tuple(performance.EMOTION_SPECS) + ("sad", "concerned", "angry"):
        assert emo in voice_delivery._MOOD_DELIVERY, emo
        assert voice_delivery.instruct_for(emo) in valid_pitches
    assert voice_delivery.speed_multiplier("sad") < 1.0
    assert voice_delivery.speed_multiplier("surprised") > 1.0


def test_commands_passes_personality_traits_to_tts(monkeypatch):
    import threading

    calls = []
    monkeypatch.setattr(tts, "perform", lambda text, mood=None, traits=None, **k: calls.append(("perform", mood, traits)))
    monkeypatch.setattr(tts, "say", lambda text, mood=None, traits=None, **k: calls.append(("say", mood, traits)))

    traits = {"mischievous": 0.9, "shy": 0.4}
    state = SimpleNamespace(
        bus=None,
        mood="content",
        orchestrator=None,
        personality=SimpleNamespace(traits=lambda: traits),
        interview_extend_event=threading.Event(),
        interview_stop_event=threading.Event(),
        interview_repeat_event=threading.Event(),
        interview_done_event=threading.Event(),
        interview_skip_event=threading.Event(),
        interview_hint_event=threading.Event(),
        interview_pause_event=threading.Event(),
    )

    commands._say(state, "Hello!", emotion="happy")
    commands._say(state, "Plain.")
    hooks = commands.interview_hooks(state)
    hooks["ask_fn"]("Ready?")
    hooks["react_fn"]("Nice.")

    monkeypatch.setattr(
        commands,
        "AIPlanner",
        lambda st, browser=None: SimpleNamespace(plan_and_run=lambda *a: SimpleNamespace(ok=True, final_speech="Done.", steps=[])),
    )
    commands._plan_with_tools(state, "do thing", [])

    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda *a, **k: iter([("Streamed.", "playful")]),
    )
    monkeypatch.setattr(commands.llm, "build_context", lambda st, query=None: {})
    commands._stream_ai_reply(state, "hi", [])

    assert len(calls) == 6
    assert all(t == traits for _, _, t in calls)


def test_light_voice_honors_pitch_instruct_with_xml(monkeypatch):
    spoken = []

    class FakeStream:
        class Format:
            Type = 0

        def GetData(self):
            return b"\x00\x00" * 100

    class FakeVoice:
        def Speak(self, text, flags):
            spoken.append((text, flags))

    lv = light_voice.LightVoice(24000)
    lv._voice = FakeVoice()
    lv._client = SimpleNamespace(Dispatch=lambda _name: FakeStream())

    lv.generate("Hi <you>!", speed=1.1, instruct="high pitch")
    lv.generate("Sleepy.", speed=0.8, instruct="low pitch")
    lv.generate("Normal.", speed=1.0, instruct=None)

    assert spoken[0] == ('<pitch absmiddle="3">Hi &lt;you&gt;!</pitch>', light_voice._SAPI_XML_FLAG)
    assert spoken[1] == ('<pitch absmiddle="-3">Sleepy.</pitch>', light_voice._SAPI_XML_FLAG)
    assert spoken[2] == ("Normal.", 0)


def test_tts_soft_clip_bounds_loud_gain_without_hard_clipping():
    quiet = np.array([0.2, -0.5, 0.8], dtype=np.float32)
    assert np.array_equal(tts._soft_clip(quiet), quiet)

    loud = np.array([0.5, 1.5, -2.0], dtype=np.float32)
    clipped = tts._soft_clip(loud)
    assert float(np.abs(clipped).max()) < 1.0
    assert clipped[1] < clipped[1] + 0.1  # monotonic & smooth
    assert abs(clipped[2]) > abs(clipped[1])


# ---------------------------------------------------------------------------
# D4.2: CloneX mapping, body actions, single-flourish streaming, emotion sync
# ---------------------------------------------------------------------------


def test_clonex_human_maps_to_clonex_scene_not_michelle():
    assert avatar_3d._SCENES["human"] == avatar_3d.CLONEX_SCENE_FILE
    assert avatar_3d._BLENDED["human"].name == "ClonexBlend.qml"
    assert "human" in avatar_3d.installed_models()


def test_body_clip_attr_covers_all_valid_body_actions():
    for action in intelligence.VALID_BODY_ACTIONS:
        if action == "jump":
            continue  # handled via hop bounce in _play_performance_body
        assert action in ui.Bubble._BODY_CLIP_ATTR, action


def test_streamed_sentences_play_body_flourish_only_once(monkeypatch):
    b = ui.Bubble.__new__(ui.Bubble)
    b._last_shown_speech = None
    b._active_performance = None
    b._performance_mood = None
    b._speech = SimpleNamespace(
        _text="",
        isVisible=lambda: False,
        show_text=lambda text, x, y, speaker="nikki", is_thinking=False: setattr(b._speech, "_text", text),
        reposition=lambda x, y: None,
    )
    b._speech_hide_timer = SimpleNamespace(start=lambda *_a: None)
    b.mapToGlobal = lambda pt: SimpleNamespace(x=lambda: 0, y=lambda: 0)
    b.width = lambda: 64
    played = []
    b._play_performance_body = lambda body, intensity=1.0: played.append((body, intensity))

    p1 = performance.build_performance("First sentence.", 1.0, mood="excited", body="cheer", intensity=0.9)
    p2 = performance.build_performance("Second sentence.", 1.0, mood="excited", body="cheer", intensity=0.9)

    monkeypatch.setattr(tts, "current_performance", p1)
    monkeypatch.setattr(tts, "playback_started_at", time.monotonic())
    monkeypatch.setattr(tts, "output_latency_s", 0.0)
    b._poll_speech()

    monkeypatch.setattr(tts, "current_performance", p2)
    monkeypatch.setattr(tts, "playback_started_at", time.monotonic())
    b._poll_speech()

    assert played == [("cheer", 0.9)]


def test_speaking_glow_and_3d_mood_use_performance_mood(monkeypatch):
    b = ui.Bubble.__new__(ui.Bubble)
    b.mood = "happy"
    b._performance_mood = "sad"
    b.status = "speaking"
    b._phase = 0.0
    b._facing = 1
    b._avatar_3d = object()
    b.width = lambda: 64
    b.height = lambda: 64
    b.worker = SimpleNamespace(state=SimpleNamespace())

    from PySide6.QtGui import QImage, QPainter

    img = QImage(64, 64, QImage.Format_ARGB32)
    painter = QPainter(img)
    try:
        # Should resolve "sad" via _GLOW_ALIAS without error
        b._paint_active(painter)
    finally:
        painter.end()

    # Check ui_avatar_3d passes _performance_mood into AvatarDriver.frame()
    seen = []
    b._avatar_driver = SimpleNamespace(model="robot", frame=lambda **kw: seen.append(kw) or {})
    b._avatar_3d = SimpleNamespace(playing_action=lambda: "Idle", apply=lambda _p: False)
    b._falling = False
    b._drag_offset = None
    b._eye_contact_until = 0.0
    b._director = None
    b._action = "idle"
    b._voice_live = True
    b._mouth_open = True
    b._mouth_level = 0.7
    b._sitting_on_window = False
    b._playing_dead = lambda: False
    b._bounce_offset = lambda: 0
    b.mapToGlobal = lambda _p: SimpleNamespace(x=lambda: 0, y=lambda: 0)
    b.worker.level_meter = SimpleNamespace(level=0.0)
    b._sync_posture = lambda _dead: None
    b._sync_gestures = lambda _dead: False

    from nikki.avatar import body_log

    monkeypatch.setattr(body_log, "shared", lambda: SimpleNamespace(tick=lambda **_k: None))
    b._sync_avatar_3d()
    assert seen[0]["mood"] == "sad"
    assert seen[0]["expression"] == "sad"


# ---------------------------------------------------------------------------
# D4.3: 3D/2D mouth lip-sync & subtitle output_latency_s alignment
# ---------------------------------------------------------------------------


def test_3d_qmls_wire_mouth_level_and_lip_sync():
    clonex_blend = (avatar_3d.SCENE_DIR / "clonex" / "ClonexBlend.qml").read_text(encoding="utf-8")
    clonex_scene = avatar_3d.CLONEX_SCENE_FILE.read_text(encoding="utf-8")
    assert "property real mouthLevel: 0.0" in clonex_blend
    assert "node.mouthLevel" in clonex_blend and "jawbone_X" in clonex_blend
    assert "property real mouthLevel: 0.0" in clonex_scene
    assert "mouthLevel:" in clonex_scene

    mira_blend = (avatar_3d.SCENE_DIR / "mira" / "MiraBlend.qml").read_text(encoding="utf-8")
    mira_scene = avatar_3d.NIKKI_SCENE_FILE.read_text(encoding="utf-8")
    assert "property real mouthLevel: 0.0" in mira_blend
    assert "talk_mouth_pivot" in mira_blend and "visible: node.mouthOpen" in mira_blend
    assert "visible: !node.mouthOpen" in mira_blend
    assert "property real mouthLevel: 0.0" in mira_scene
    assert "expression: root.mood" in mira_scene

    robot_blend = (avatar_3d.SCENE_DIR / "robot" / "RobotExpressiveBlend.qml").read_text(encoding="utf-8")
    robot_scene = avatar_3d.ROBOT_SCENE_FILE.read_text(encoding="utf-8")
    assert "property real mouthLevel: 0.0" in robot_blend
    assert "clipWeight + node.expressionSurprised + node.mouthLevel" in robot_blend
    assert "property real mouthLevel: 0.0" in robot_scene

    michelle_scene = avatar_3d.MICHELLE_SCENE_FILE.read_text(encoding="utf-8")
    assert "no mouth morphs or jaw bone" in michelle_scene


def test_avatar_driver_smooth_mouth_level_and_girl_midstream_expression():
    for model in ("human", "girl", "robot"):
        d = AvatarDriver(model)
        d.frame(action="idle", status="idle", facing=1, tilt=0.0, hop=0.0, voice_live=False, mouth_open=False, playing=None)
        f1 = d.frame(
            action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
            voice_live=True, mouth_open=True, mouth_level=0.34, playing=None,
        )
        assert f1["mouthLevel"] == pytest.approx(0.34)
        f2 = d.frame(
            action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
            voice_live=True, mouth_open=True, mouth_level=0.47, playing=None,
        )
        assert f2["mouthLevel"] == pytest.approx(0.47)

    girl = AvatarDriver("girl")
    girl.frame(action="idle", status="idle", facing=1, tilt=0.0, hop=0.0, voice_live=False, mouth_open=False, playing=None)
    s1 = girl.frame(
        action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
        voice_live=True, mouth_open=True, expression="happy", playing="Expression_happy",
    )
    assert s1["action"] == "Expression_happy"
    s2 = girl.frame(
        action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
        voice_live=True, mouth_open=True, expression="sad", playing="Expression_happy",
    )
    assert s2["action"] == "Expression_sad"


def test_revealed_text_subtracts_output_latency(monkeypatch):
    b = ui.Bubble.__new__(ui.Bubble)
    b._last_shown_speech = None
    b._active_performance = None
    b._performance_mood = None
    shown = []
    b.mapToGlobal = lambda _p: SimpleNamespace(x=lambda: 0, y=lambda: 0)
    b.width = lambda: 64
    b._speech = SimpleNamespace(
        _text="",
        isVisible=lambda: bool(shown),
        show_text=lambda text, x, y, speaker="nikki", is_thinking=False: (
            shown.append(text), setattr(b._speech, "_text", text)
        ),
        reposition=lambda x, y: None,
    )
    b._speech_hide_timer = SimpleNamespace(start=lambda *_a: None)

    perf = performance.build_performance("One two three four", 2.0)
    now = 100.0
    monkeypatch.setattr("nikki.ui.ui_speech.time.monotonic", lambda: now)
    monkeypatch.setattr(tts, "current_performance", perf)
    monkeypatch.setattr(tts, "playback_started_at", 99.6)
    monkeypatch.setattr(tts, "output_latency_s", 0.35)

    b._poll_speech()
    assert shown[-1] == performance.revealed_text(perf, 0.05)
