"""Tests for nikki/ai/emotion_rules.py -- Phase 2 (Character 2.0 plan)
declarative event -> emotional-response rules."""
from nikki.ai import affection, emotion_rules, needs


def test_rule_for_known_event_returns_rule():
    rule = emotion_rules.rule_for("tap")
    assert rule is not None
    assert rule.mood_bias


def test_rule_for_unknown_event_returns_none():
    assert emotion_rules.rule_for("nonexistent_event") is None


def test_every_rule_has_positive_cooldown_or_explicit_zero():
    for event, rule in emotion_rules.EMOTION_RULES.items():
        assert rule.cooldown_s >= 0.0, event


def test_every_rule_mood_bias_targets_a_real_mood():
    from nikki.ai import moods

    for event, rule in emotion_rules.EMOTION_RULES.items():
        for mood in rule.mood_bias:
            assert mood in moods.MOODS, f"{event} biases unknown mood {mood!r}"


def test_every_rule_has_an_explain_string():
    for event, rule in emotion_rules.EMOTION_RULES.items():
        assert rule.explain, f"{event} has no explanation"


def test_full_effect_merges_needs_and_affection_and_mood():
    effect = emotion_rules.full_effect("tap")
    assert effect["need_delta"] == needs.event_delta("tap")
    assert effect["affection_delta"] == affection.event_delta("tap")
    assert effect["mood_bias"] == {"happy": 0.08, "excited": 0.05}
    assert effect["explain"]


def test_full_effect_unknown_event_has_empty_mood_but_may_still_have_store_deltas():
    effect = emotion_rules.full_effect("took_break")  # known to needs.py, not to emotion_rules
    assert effect["mood_bias"] == {}
    assert effect["behavior_bias"] is None
    assert effect["need_delta"] == needs.event_delta("took_break")


def test_full_effect_fully_unknown_event_is_all_empty():
    effect = emotion_rules.full_effect("totally_made_up")
    assert effect["need_delta"] == {}
    assert effect["affection_delta"] == 0.0
    assert effect["mood_bias"] == {}
