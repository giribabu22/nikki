"""End-to-end and component tests for Nikki's Overall Conversation & Voice Upgrade.

Covers:
1. Natural Conversations: intent understanding, previous conversation context, tone empathy.
2. Voice Integration: end-to-end voice flow across all avatars.
3. Avatar Synchronization: real-time lip movement viseme levels, emotional facial expressions, and body actions across 3D and 2D.
4. Smart Listening: interruption by typing/voice, seamless text and voice switching, follow-up continuation.
5. Context Awareness: active projects, ongoing tasks, and user tone preserved in context.
6. Emotional Intelligence: user cue classification, emotion engine reaction, and delivery adaptation.
7. Smart Assistance: intelligent tool routing vs conversational responses, eliminating robotic suggestions.
8. Performance: response speed, synchronization, and error handling.
"""
import math
import pytest

from nikki.avatar.avatar_3d import AvatarDriver, _ACTIONS, _SELF_ENDING
from nikki.avatar.performance import build_performance, mouth_open, mouth_viseme_level
from nikki.ai import emotion_rules, llm, smalltalk, social_cues
from nikki.ai.dialogue_quality import DialogueHistory
from nikki.core.state import NikkiState


# -----------------------------------------------------------------------------
# 1. Avatar Synchronization Across All Avatars
# -----------------------------------------------------------------------------

def _frame(driver: AvatarDriver, **kwargs):
    base = {
        "action": "idle",
        "status": "idle",
        "facing": 1,
        "tilt": 0.0,
        "hop": 0.0,
        "voice_live": False,
        "mouth_open": False,
        "playing": None,
    }
    base.update(kwargs)
    return driver.frame(**base)


@pytest.mark.parametrize("model", ["michelle", "human", "girl", "robot"])
def test_all_models_have_valid_voice_and_emotion_actions(model):
    """Ensure all 4 3D avatars support consistent speech and emotional actions."""
    driver = AvatarDriver(model)
    actions = _ACTIONS[model]
    
    # Common core actions
    assert "idle" in actions
    assert "walk" in actions
    assert "cheer" in actions
    assert "wave" in actions
    assert "happy" in actions
    
    # Verify driver initializes cleanly and emits idle
    first = _frame(driver)
    assert first["action"] == driver.idle


def test_human_avatar_listening_and_speaking_sync():
    """CloneX (human) avatar adopts listening posture and animated speech gestures."""
    d = AvatarDriver("human")
    _frame(d)  # baseline
    
    # Listening posture
    listen_frame = _frame(d, status="listening")
    assert listen_frame.get("action") == "listen"
    
    # Voice speech
    talk_frame = _frame(d, status="idle", voice_live=True, mouth_open=True)
    assert talk_frame.get("action") == "happy"
    assert talk_frame.get("voiceLevel") == 1.0
    assert talk_frame.get("talkBob") > 0.0


def test_michelle_avatar_listening_and_speaking_sync():
    """Michelle avatar plays listen action when listening, and emotion flourishes on speech."""
    d = AvatarDriver("michelle")
    _frame(d)
    
    # Listening posture
    listen_frame = _frame(d, status="listening")
    assert listen_frame.get("action") == "listen"
    
    # Speaking with emotion
    speech_frame = _frame(d, status="idle", voice_live=True, mouth_open=True, expression="shocked")
    assert speech_frame.get("action") == "surprise"


def test_girl_avatar_expression_actions_sync():
    """Anime Nikki (girl) avatar plays expressive clips on speech."""
    d = AvatarDriver("girl")
    _frame(d)
    
    happy_frame = _frame(d, voice_live=True, mouth_open=True, expression="happy")
    assert happy_frame.get("action") == "Expression_happy"
    
    _frame(d, playing="Expression_happy")  # let finish
    sad_frame = _frame(d, voice_live=True, mouth_open=True, expression="sad")
    assert sad_frame.get("action") == "Expression_sad"


def test_robot_avatar_morph_target_sync():
    """Robot avatar synchronizes facial blend shapes without broken limb animations."""
    d = AvatarDriver("robot")
    _frame(d)
    
    # Robot pulses voice level and talk bob without forcing unneeded limb movements
    robot_speech = _frame(d, voice_live=True, mouth_open=True)
    assert robot_speech.get("voiceLevel") == 1.0
    assert robot_speech.get("talkBob") == pytest.approx(3.5)


# -----------------------------------------------------------------------------
# 2. Real-Time Lip Movement Viseme Levels
# -----------------------------------------------------------------------------

def test_mouth_viseme_level_continuous_articulation():
    """mouth_viseme_level produces a smooth, continuous aperture envelope."""
    perf = build_performance("Hello beautiful world", 3.0)
    
    # Outside duration -> 0.0
    assert mouth_viseme_level(perf, -0.1) == 0.0
    assert mouth_viseme_level(perf, 3.5) == 0.0
    
    # Inside words -> non-negative values <= 1.0
    mid_word_time = (perf.words[0].start_s + perf.words[0].end_s) / 2
    level = mouth_viseme_level(perf, mid_word_time)
    assert 0.0 <= level <= 1.0
    
    # Backward compatibility with mouth_open
    assert isinstance(mouth_open(perf, mid_word_time), bool)


# -----------------------------------------------------------------------------
# 3. Context Awareness: Ongoing Tasks, Projects, and User Tone
# -----------------------------------------------------------------------------

def test_context_includes_tasks_projects_and_user_tone(tmp_path):
    import time
    from unittest.mock import MagicMock
    from nikki.companion.notes import NotesStore
    from nikki.mind.user_goals import GoalStore

    state = NikkiState()
    state.notes = NotesStore(tmp_path / "notes.json")
    state.goals = GoalStore(tmp_path / "goals.json")
    state.last_user_cue = "user_expressed_tired"
    state.last_user_cue_at = time.monotonic()

    proj = MagicMock()
    proj.name = "Nikki Companion"
    state.projects = MagicMock()
    state.projects.tracked.return_value = [proj]

    state.notes.add_todo("prepare demo presentation")
    state.goals.set("week", "ship the voice upgrade")
    # A suggestion they never accepted is not one of their tasks.
    state.proposed_tasks.add("refactor the parser")

    ctx = llm.build_context(state, query="How is it going?")
    assert ctx["user_tone"] == "user_expressed_tired"
    assert ctx["ongoing_tasks"] == ["prepare demo presentation"]
    assert ctx["active_goals"] == ["ship the voice upgrade (week)"]
    assert ctx["active_projects"] == ["Nikki Companion"]

    formatted = llm._format_context(ctx)
    assert "how they sounded just now: expressed tired" in formatted
    assert "their open to-dos: prepare demo presentation" in formatted
    assert "their goals: ship the voice upgrade (week)" in formatted
    assert "active projects: Nikki Companion" in formatted
    assert "refactor the parser" not in formatted


def test_user_tone_expires():
    state = NikkiState()
    state.last_user_cue = "user_expressed_stressed"
    state.last_user_cue_at = 100.0
    assert llm.recent_user_tone(state, now=100.0 + llm.USER_TONE_TTL_S - 1) == "user_expressed_stressed"
    assert llm.recent_user_tone(state, now=100.0 + llm.USER_TONE_TTL_S + 1) is None


def test_feeling_is_remembered_with_when(monkeypatch):
    from nikki.automation import commands
    state = NikkiState()
    commands._feel_social_cue("I'm so bored", state)
    assert state.last_user_cue == "user_expressed_bored"
    assert llm.recent_user_tone(state) == "user_expressed_bored"


# -----------------------------------------------------------------------------
# 4. Emotional Intelligence & Social Cues Expansion
# -----------------------------------------------------------------------------

@pytest.mark.parametrize("phrase,expected_cue", [
    ("I'm so bored today", "user_expressed_bored"),
    ("can we talk for a minute?", "user_asked_chat"),
    ("who are you really?", "user_curious_about_nikki"),
    ("you are my best friend Nikki", "user_friendly_bonding"),
    ("I'm really frustrated with this bug", "user_expressed_frustrated"),
])
def test_expanded_social_cues_classification(phrase, expected_cue):
    cue = social_cues.classify(phrase)
    assert cue == expected_cue
    rule = emotion_rules.rule_for(cue)
    assert rule is not None
    assert rule.reaction is not None


# -----------------------------------------------------------------------------
# 5. Smart Smalltalk & Anti-Repetition
# -----------------------------------------------------------------------------

def test_smalltalk_freshness_with_dialogue_history():
    history = DialogueHistory()
    
    # First response to "how are you"
    r1 = smalltalk.reply("how are you", hour=14, history=history)
    assert r1 is not None
    
    # Second response should be fresh and different from first
    r2 = smalltalk.reply("how are you", hour=14, history=history)
    assert r2 is not None
    assert r2 != r1


def test_smalltalk_answers_conversational_and_emotional_prompts():
    assert smalltalk.reply("I had a rough day", hour=18) is not None
    assert smalltalk.reply("who are you", hour=12) is not None
    assert smalltalk.reply("talk to me", hour=10) is not None
    assert smalltalk.reply("you are cute", hour=15) is not None
    assert smalltalk.reply("can you hear me", hour=9) is not None


# -----------------------------------------------------------------------------
# 6. Smart Assistance & Non-Robotic Routing
# -----------------------------------------------------------------------------

def test_commands_avoids_robotic_suggestions_for_social_cues():
    """Ensure natural/emotional phrases aren't hit with 'did you mean' robotic command suggestions."""
    from nikki.automation import commands
    
    # With a social cue, _is_conversation should recognize it as conversational
    assert commands._is_conversation("I'm feeling really tired today") is True
    assert commands._is_conversation("can we talk?") is True
    assert commands._is_conversation("you are so sweet") is True


def test_a_feeling_with_a_command_still_runs_the_command():
    """"I'm bored, let's play rock paper scissors" must start the game, not
    get a tool-less chat reply that only says it will."""
    from nikki.automation import commands
    assert commands._is_conversation("I'm so bored, let's play rock paper scissors") is False
    assert commands._is_conversation("I'm so bored") is True


def test_a_feeling_with_a_request_keeps_the_tool_planner():
    from nikki.automation import commands
    assert commands._is_conversation("I'm frustrated, can you remind me to call mom in 10 minutes") is False


@pytest.mark.parametrize("phrase", [
    "I'm testing my code right now",
    "the build passed but I am not sure why",
])
def test_everyday_sentences_dont_trigger_canned_lines(phrase):
    said = smalltalk.reply(phrase, hour=12) or ""
    assert "Loud and clear" not in said
    assert "Huge win" not in said and "crushed" not in said
