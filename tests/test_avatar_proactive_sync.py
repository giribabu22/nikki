"""Comprehensive test suite for Avatar & Proactive Synchronization.

Verifies:
1. Dynamic proactive communication in character_brain.py:
   - SpeechArbiter availability and focus gating (meetings, fullscreen gaming, rapid typing, mute).
   - Dynamic LLM reasoning deciding whether to speak or remain silent (None when silent).
   - decide_app_focus wiring to evaluate_proactive_opportunity.
2. Dynamic speech delegation in reactions.py:
   - resolve_reaction_speech delegates to LLM and respects autonomous silence decisions.
   - Clean fallback to static pools when offline.
3. Avatar Synchronization across Michelle, CloneX, Anime Nikki, Robot, and 2D sprites:
   - Dynamic emotion and body animation mappings.
   - Morph targets and facial expressions.
   - Mouth-sync and listening nods.
   - Synchronized aura states (thinking=amber, speaking=mood glow, listening=blue).
"""
from unittest.mock import patch

from nikki.ai import intelligence
from nikki.ai.character_brain import BehaviorDecision, BrainSignals, check_user_availability, decide_app_focus, decide_proactive_opportunity
from nikki.avatar import avatar_3d, expressions, performance, reactions


def _brain_signals(**overrides) -> BrainSignals:
    defaults = dict(
        status="idle",
        dragging=False,
        focus_mode="coding",
        app="vs code",
        affection_level="friend",
        curiosity=80.0,
        last_reaction_at=0.0,
        cooldown_s=60.0,
        now=1000.0,
        roll=0.0,
        current_goal=None,
        app_seen_recently=False,
        in_meeting=False,
        muted=False,
        input_quiet_s=None,
        away=False,
        idle=False,
        since_unprompted_s=1e9,
    )
    defaults.update(overrides)
    return BrainSignals(**defaults)


# =========================================================================
# 1. Proactive Synchronization & SpeechArbiter Focus Gating
# =========================================================================

def test_speech_arbiter_gates_user_in_meeting():
    sigs = _brain_signals(in_meeting=True)
    available, reason = check_user_availability(sigs)
    assert available is False
    assert reason == "in_meeting"
    assert decide_app_focus(sigs) is None


def test_speech_arbiter_gates_fullscreen_gaming_or_video():
    sigs_fs = _brain_signals(focus_mode="fullscreen")
    available, reason = check_user_availability(sigs_fs)
    assert available is False
    assert "fullscreen" in reason
    assert decide_app_focus(sigs_fs) is None

    sigs_vid = _brain_signals(focus_mode="video")
    available, reason = check_user_availability(sigs_vid)
    assert available is False
    assert "video" in reason
    assert decide_app_focus(sigs_vid) is None


def test_speech_arbiter_gates_rapid_typing():
    # Typing pause is 2.5s; input 0.8s ago means user is actively typing
    sigs_typing = _brain_signals(input_quiet_s=0.8)
    available, reason = check_user_availability(sigs_typing)
    assert available is False
    assert reason == "mid_typing"
    assert decide_app_focus(sigs_typing) is None


def test_speech_arbiter_gates_muted():
    sigs_muted = _brain_signals(muted=True)
    available, reason = check_user_availability(sigs_muted)
    assert available is False
    assert reason == "muted"
    assert decide_app_focus(sigs_muted) is None


def test_proactive_opportunity_llm_decides_silence():
    sigs = _brain_signals()
    with patch.object(intelligence, "evaluate_proactive_opportunity", return_value=None):
        decision = decide_proactive_opportunity("app_focused", sigs)
        assert decision is None


def test_proactive_opportunity_llm_decides_speech():
    sigs = _brain_signals()
    mock_speech = intelligence.ProactiveSpeech(
        speech="Looks like you're diving back into the codebase!",
        emotion="curious",
        body_action="turn",
    )
    with patch.object(intelligence, "evaluate_proactive_opportunity", return_value=mock_speech):
        decision = decide_proactive_opportunity("app_focused", sigs)
        assert decision is not None
        assert isinstance(decision, BehaviorDecision)
        assert decision.speech_required is True
        assert decision.speech_text == "Looks like you're diving back into the codebase!"
        assert decision.emotion == "curious"
        assert decision.body_action == "turn"


def test_decide_app_focus_uses_dynamic_llm_reasoning():
    sigs = _brain_signals(app="vs code")
    mock_speech = intelligence.ProactiveSpeech(
        speech="VS Code again? Let's squash some bugs!",
        emotion="excited",
        body_action="cheer",
    )
    with patch.object(intelligence, "evaluate_proactive_opportunity", return_value=mock_speech):
        decision = decide_app_focus(sigs)
        assert decision is not None
        assert decision.target == "vs code"
        assert decision.speech_text == "VS Code again? Let's squash some bugs!"
        assert decision.emotion == "excited"
        assert decision.body_action == "cheer"


# =========================================================================
# 2. Dynamic Reaction Speech Delegation in reactions.py
# =========================================================================

def test_resolve_reaction_speech_delegates_to_dynamic_llm():
    entry = reactions.REACTIONS["welcomed_back"][0]
    ctx = {"status": "idle", "now": 1000.0}
    mock_speech = intelligence.ProactiveSpeech(
        speech="Hey welcome back! I missed you while you stepped away.",
        emotion="happy",
        body_action="wave",
    )
    with patch.object(intelligence, "evaluate_proactive_opportunity", return_value=mock_speech):
        line, emotion, body = reactions.resolve_reaction_speech("welcomed_back", entry, ctx)
        assert line == "Hey welcome back! I missed you while you stepped away."
        assert emotion == "happy"
        assert body == "wave"


def test_resolve_reaction_speech_respects_llm_silence():
    entry = reactions.REACTIONS["proximity"][0]
    ctx = {"status": "idle", "now": 1000.0}
    with patch.object(intelligence, "evaluate_proactive_opportunity", return_value=None):
        # When LLM decides silence (None), resolve_reaction_speech returns fallback
        # or when explicitly instructed should_speak: False
        silent_speech = {"should_speak": False}
        with patch.object(intelligence, "evaluate_proactive_opportunity", return_value=silent_speech):
            line, emotion, body = reactions.resolve_reaction_speech("proximity", entry, ctx)
            assert line is None


def test_resolve_reaction_speech_offline_fallback():
    entry = reactions.REACTIONS["game_win"][0]
    ctx = {"status": "idle", "now": 1000.0}
    with patch.object(intelligence, "evaluate_proactive_opportunity", side_effect=Exception("LLM offline")):
        line, emotion, body = reactions.resolve_reaction_speech("game_win", entry, ctx)
        assert line in reactions.GAME_WIN_LINES
        assert emotion == "excited"
        assert body == "celebrate"


# =========================================================================
# 3. Avatar Synchronization across 3D Models & 2D Sprites
# =========================================================================

def test_avatar_3d_actions_all_models_support_llm_body_cues():
    models = ["michelle", "human", "girl", "robot"]
    llm_actions = ["nod", "agree", "jump", "bounce", "celebrate", "sulk", "shrug", "wave", "cheer", "dance"]

    for model_name in models:
        driver = avatar_3d.AvatarDriver(model_name)
        for act in llm_actions:
            resolved = driver.action_for(act)
            assert resolved, f"Model {model_name} failed to resolve action {act}"
            # Ensure it didn't fall back to idle for known gestures
            if act in ("nod", "jump", "bounce", "celebrate", "wave", "cheer"):
                assert resolved != driver.idle, f"Model {model_name} gave idle for {act}"


def test_avatar_3d_morph_targets_for_transient_emotions():
    # Robot morph targets follow mood & transient emotion
    props_surprised = expressions.scene_properties("surprised")
    assert props_surprised["expressionSurprised"] > 0.5
    assert props_surprised["expressionAngry"] == 0.0

    props_grumpy = expressions.scene_properties("grumpy")
    assert props_grumpy["expressionAngry"] > 0.5

    props_thoughtful = expressions.scene_properties("thoughtful")
    assert "expressionSurprised" in props_thoughtful


def test_avatar_3d_mouth_sync_and_listening_nods():
    driver = avatar_3d.AvatarDriver("michelle")
    now = 100.0

    # User starts speaking loudly
    driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle",
        mic_level=0.5, now=now,
    )
    # User continues speaking for 0.9s (LISTEN_MIN_TALK_S is 0.8s)
    driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle",
        mic_level=0.5, now=now + 0.9,
    )
    # User pauses for 0.6s (LISTEN_PAUSE_S is 0.5s) -> listening nod triggered!
    res = driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle",
        mic_level=0.0, now=now + 1.5,
    )
    assert driver._nods >= 1
    assert res.get("nodCount", 0) >= 1

    # While Nikki speaks: voiceLevel and talkBob follow mouth_level
    res_speech = driver.frame(
        action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
        voice_live=True, mouth_open=True, mouth_level=0.8, playing="idle",
        mic_level=0.0, now=now + 2.0,
    )
    assert res_speech["avatarStatus"] == "idle"  # speech glows via voiceLevel, not a status
    assert res_speech["voiceLevel"] > 0.5
    assert res_speech["talkBob"] > 0.0


def test_avatar_3d_aura_synchronization():
    driver = avatar_3d.AvatarDriver("michelle")
    now = 100.0

    # Listening -> avatarStatus is "listening"
    res_listen = driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle", now=now,
    )
    assert res_listen["avatarStatus"] == "listening"

    # Thinking -> avatarStatus is "thinking"
    res_think = driver.frame(
        action="idle", status="thinking", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle", now=now + 1.0,
    )
    assert res_think["avatarStatus"] == "thinking"

    # Speaking -> avatarStatus is "speaking"
    res_speak = driver.frame(
        action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
        voice_live=True, mouth_open=True, playing="idle", now=now + 2.0,
    )
    assert res_speak["avatarStatus"] == "idle"  # speech glows via voiceLevel, not a status


def test_performance_plan_for_expanded_emotions_and_body_actions():
    # Thoughtful
    p1 = performance.plan_for("Hmm, that is an intriguing problem.", emotion="thoughtful")
    assert p1.expression == "neutral"
    assert p1.body == "turn"
    assert p1.intensity == 0.5

    # Empathetic
    p2 = performance.plan_for("I understand how you feel.", emotion="empathetic")
    assert p2.expression == "smile"
    assert p2.body == "thank_you"
    assert p2.intensity == 0.6

    # Explicit body action with alias mapping
    p3 = performance.plan_for("Great job!", emotion="happy", body="celebrate")
    assert p3.body == "cheer"  # mapped from celebrate
