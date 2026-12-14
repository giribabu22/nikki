"""Unit tests for nikki/ai/social_cues.py (English + Hinglish social cue classification)."""
import pytest

from nikki.ai import emotion_rules, social_cues


@pytest.mark.parametrize("phrase,expected", [
    ("hello nikki", "user_greeted"),
    ("hey nikki good morning", "user_greeted"),
    ("good morning how are you", "user_greeted"),
    ("namaste", "user_greeted"),
    ("kaise ho yaar", "user_greeted"),
    ("thank you so much", "user_thanked"),
    ("shukriya nikki", "user_thanked"),
    ("dhanyawad", "user_thanked"),
    ("good night nikki", "user_said_goodnight"),
    ("shubh ratri", "user_said_goodnight"),
    ("bye see you tomorrow", "user_said_goodbye"),
    ("chalta hoon", "user_said_goodbye"),
    ("I finally fixed it!", "user_accomplished"),
    ("kaam ho gaya!", "user_accomplished"),
    ("I'm so tired today", "user_expressed_tired"),
    ("bohot thak gaya", "user_expressed_tired"),
    ("neend aa rahi hai", "user_expressed_tired"),
    ("I'm overwhelmed with too much work", "user_expressed_stressed"),
    ("bahut tension ho rahi hai", "user_expressed_stressed"),
    ("pareshan hoon yaar", "user_expressed_stressed"),
    ("not feeling great today", "user_expressed_sad"),
    ("feeling low", "user_expressed_sad"),
    ("heartbroken", "user_expressed_sad"),
    ("mood off hai", "user_expressed_sad"),
    ("bohot akela lag raha hai", "user_expressed_sad"),
    ("I'm so excited!", "user_expressed_happy"),
    ("ekdum mast!", "user_expressed_happy"),
    ("bohot khush hoon", "user_expressed_happy"),
    ("bore ho raha hai", "user_expressed_bored"),
    ("dimag kharab ho gaya", "user_expressed_frustrated"),
    ("maaf karo yaar", "user_apologized"),
    ("you are my best friend", "user_friendly_bonding"),
])
def test_social_cues_english_and_hinglish(phrase, expected):
    cue = social_cues.classify(phrase)
    assert cue == expected
    assert emotion_rules.rule_for(cue) is not None


def test_earlier_cue_priority_wins():
    assert social_cues.classify("thanks, good night") == "user_said_goodnight"
    assert social_cues.classify("thank you, I passed!") == "user_accomplished"
