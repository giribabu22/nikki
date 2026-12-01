"""Tests for nikki/interaction/voice_delivery.py -- Phase 10 (Character 2.0 plan)
voice delivery (speed/gain only, never a different voice)."""
from nikki.interaction import voice_delivery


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
    from nikki.ai import moods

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


# -- intensity (Nikki Performance Controller) ------------------------------


def test_default_intensity_is_full_strength():
    assert voice_delivery.speed_multiplier("excited") == voice_delivery.speed_multiplier("excited", intensity=1.0)


def test_zero_intensity_is_neutral_delivery():
    assert voice_delivery.speed_multiplier("excited", intensity=0.0) == 1.0
    assert voice_delivery.gain_multiplier("sleepy", intensity=0.0) == 1.0


def test_intensity_pulls_speed_toward_neutral():
    full = voice_delivery.speed_multiplier("excited", intensity=1.0)
    mid = voice_delivery.speed_multiplier("excited", intensity=0.5)
    assert full > mid > 1.0


def test_intensity_pulls_slow_moods_back_up_toward_neutral():
    calm = voice_delivery.speed_multiplier("sleepy", intensity=0.2)
    full = voice_delivery.speed_multiplier("sleepy", intensity=1.0)
    assert 1.0 > calm > full


def test_out_of_range_intensity_is_clamped_not_amplified():
    # a stray intensity > 1 must never push delivery past the mood's own
    # multiplier, and a negative one can't overshoot the other side
    assert voice_delivery.speed_multiplier("excited", intensity=2.0) == voice_delivery.speed_multiplier("excited")
    assert voice_delivery.speed_multiplier("sleepy", intensity=-1.0) == 1.0


# -- pitch instructs (tone on top of the cloned identity) -------------------


_VALID_OMNIVOICE_PITCHES = (
    "very low pitch",
    "low pitch",
    "moderate pitch",
    "high pitch",
    "very high pitch",
)


def test_bright_moods_shift_pitch_up():
    for mood in ("happy", "excited", "playful", "silly", "shocked"):
        assert voice_delivery.instruct_for(mood) == "high pitch", mood


def test_drowsy_and_grumbly_moods_shift_pitch_down():
    for mood in ("sleepy", "grumpy", "content"):
        assert voice_delivery.instruct_for(mood) == "low pitch", mood


def test_neutral_moods_keep_the_clones_natural_pitch():
    for mood in ("curious", "proud", "grateful", "nervous"):
        assert voice_delivery.instruct_for(mood) is None, mood


def test_instruct_for_unknown_or_missing_mood_is_none():
    assert voice_delivery.instruct_for(None) is None
    assert voice_delivery.instruct_for("not_a_mood") is None


def test_all_pitch_instructs_are_valid_omnivoice_vocabulary():
    """Every instruct in the table must be a string the model's own
    validator accepts (a typo here would raise inside generate())."""
    from nikki.ai import moods

    for mood in moods.MOODS:
        instruct = voice_delivery.instruct_for(mood)
        if instruct is not None:
            assert instruct in _VALID_OMNIVOICE_PITCHES, mood


def test_mood_delivery_rows_carry_the_instruct_column():
    for mood, (speed, gain, instruct) in voice_delivery._MOOD_DELIVERY.items():
        assert isinstance(speed, float)
        assert isinstance(gain, float)
        assert instruct is None or isinstance(instruct, str)
