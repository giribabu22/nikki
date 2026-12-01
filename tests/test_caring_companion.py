"""Tests for caring companion and true friendship intelligence:
Verifies that Nikki acts like a genuine, empathetic, caring friend:
1. Identifies user emotional well-being cues (tired, stressed, sad, bonding).
2. Reacts with emotional warmth, gratefulness, and genuine presence.
3. Automatically generates caring context signals (late night/pre-dawn check-ins, focus strain, emotional support).
4. Includes caring signature phrases and friendship values in character identity.
5. Injects empathetic caring guidance into the LLM system prompt.
"""
from datetime import datetime


from nikki.ai import character, emotion_rules, llm, social_cues
from nikki.core.state import NikkiState


def test_character_identity_caring_values():
    """Verify that Nikki's permanent character identity embodies true caring friendship."""
    ident = character.identity()
    assert "caring" in ident.core_values
    assert "loyal friend" in ident.core_values
    assert "looking out for you" in ident.likes
    assert "caring" in ident.signature_phrases
    assert len(ident.signature_phrases["caring"]) >= 3
    assert "caring friend" in ident.social_style


def test_social_cues_friendly_bonding_and_care():
    """Verify social cue classification detects user sharing feelings and affirming friendship."""
    assert social_cues.classify("are we friends") == "user_friendly_bonding"
    assert social_cues.classify("you are my best friend") == "user_friendly_bonding"
    assert social_cues.classify("thanks for being here for me") == "user_friendly_bonding"
    assert social_cues.classify("do you care about me") == "user_friendly_bonding"
    assert social_cues.classify("thank you for caring") == "user_friendly_bonding"


def test_social_cues_extended_tired_and_stressed():
    """Verify social cue classification detects expanded natural expressions of fatigue and strain."""
    assert social_cues.classify("i am so sleep deprived") == "user_expressed_tired"
    assert social_cues.classify("hardly slept last night") == "user_expressed_tired"
    assert social_cues.classify("my brain is fried") == "user_expressed_stressed"
    assert social_cues.classify("i am so burnt out") == "user_expressed_stressed"
    assert social_cues.classify("i have a terrible headache") == "user_expressed_stressed"


def test_emotion_rules_for_friendly_bonding():
    """Verify emotion engine gives grateful, happy reaction to friendship bonding."""
    rule = emotion_rules.rule_for("user_friendly_bonding")
    assert rule is not None
    assert rule.reaction in ("grateful", "happy")
    assert rule.mood_bias.get("grateful", 0) > 0


def test_build_context_generates_late_night_caring_signal(monkeypatch):
    """At 4 AM (like pre-dawn work sessions), build_context includes late-night caring advice."""
    state = NikkiState()
    # Mock datetime hour to 4 AM
    class MockDatetime:
        @classmethod
        def now(cls):
            return datetime(2026, 11, 14, 4, 30)

    monkeypatch.setattr(llm, "datetime", MockDatetime)
    ctx = llm.build_context(state)

    assert "caring_signals" in ctx
    caring_str = " ".join(ctx["caring_signals"])
    assert "late night" in caring_str or "pre-dawn" in caring_str
    assert "staying up late" in caring_str or "rest" in caring_str

    formatted = llm._format_context(ctx)
    assert "friendship & care context:" in formatted


def test_build_context_generates_emotional_support_signal(monkeypatch):
    """When user recently sounded tired or stressed, build_context includes empathetic guidance."""
    state = NikkiState()
    state.last_user_cue = "user_expressed_tired"
    state.last_user_cue_at = 1000.0

    monkeypatch.setattr(llm.time, "monotonic", lambda: 1010.0)
    ctx = llm.build_context(state)

    caring_str = " ".join(ctx["caring_signals"])
    assert "tired or worn out" in caring_str
    assert "gentle" in caring_str or "comforting" in caring_str


def test_system_prompt_emphasizes_true_friendship():
    """System prompt instructs Nikki to care about the user like a real friend, rejecting corporate tropes."""
    assert "True Friendship & Deep Care" in llm._SYSTEM_PROMPT
    assert "health" in llm._SYSTEM_PROMPT
    assert "empathy" in llm._SYSTEM_PROMPT
    assert "Validate their feelings" in llm._SYSTEM_PROMPT
    assert "How can I help you?" in llm._SYSTEM_PROMPT  # strictly forbidden list
