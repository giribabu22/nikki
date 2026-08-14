"""Tests for nikki/voice_delivery.py -- Phase 10 (Character 2.0 plan)
voice delivery (speed/gain only, never a different voice)."""
from nikki import voice_delivery


def test_no_mood_is_a_complete_noop():
    assert voice_delivery.speed_multiplier(None) == 1.0
    assert voice_delivery.gain_multiplier(None) == 1.0


def test_no_mood_ignores_traits_too():
    assert voice_delivery.speed_multiplier(None, {"mischievous": 1.0}) == 1.0
    assert voice_delivery.gain_multiplier(None, {"shy": 1.0}) == 1.0


def test_sleepy_is_slower_and_quieter():
    assert voice_delivery.speed_multiplier("sleepy") < 1.0
    assert voice_delivery.gain_multiplier("sleepy") < 1.0


def test_happy_and_excited_are_energetic():
    assert voice_delivery.speed_multiplier("happy") > 1.0
    assert voice_delivery.speed_multiplier("excited") > 1.0
    assert voice_delivery.speed_multiplier("excited") > voice_delivery.speed_multiplier("happy")


def test_unknown_mood_defaults_to_neutral_delivery():
    assert voice_delivery.speed_multiplier("not_a_real_mood") == 1.0
    assert voice_delivery.gain_multiplier("not_a_real_mood") == 1.0


def test_every_real_mood_has_a_delivery_entry():
    from nikki import moods

    for mood in moods.MOODS:
        assert mood in voice_delivery._MOOD_DELIVERY, mood


def test_mischievous_trait_speeds_up_delivery_further():
    plain = voice_delivery.speed_multiplier("content", {})
    mischievous = voice_delivery.speed_multiplier("content", {"mischievous": 1.0})
    assert mischievous > plain


def test_shy_trait_softens_delivery_further():
    plain = voice_delivery.gain_multiplier("content", {})
    shy = voice_delivery.gain_multiplier("content", {"shy": 1.0})
    assert shy < plain


def test_speed_multiplier_clamped_to_bounds():
    # even at max mischievous on top of the already-fastest mood, the
    # result stays inside the documented [0.5, 1.6] band.
    value = voice_delivery.speed_multiplier("excited", {"mischievous": 1.0})
    assert voice_delivery._SPEED_MIN <= value <= voice_delivery._SPEED_MAX


def test_gain_multiplier_clamped_to_bounds():
    value = voice_delivery.gain_multiplier("sleepy", {"shy": 1.0})
    assert voice_delivery._GAIN_MIN <= value <= voice_delivery._GAIN_MAX
