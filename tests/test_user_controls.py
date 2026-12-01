"""Tests for nikki/interaction/user_controls.py -- Phase 13 (Character 2.0 plan) user
experience controls."""
import pytest

from nikki.interaction.user_controls import PRESETS, UserControls


@pytest.fixture
def controls(tmp_path):
    return UserControls(path=tmp_path / "user_controls.json")


def test_defaults_match_balanced_preset(controls):
    assert controls.current_preset() == "balanced"
    assert controls.quip_interval_factor() == PRESETS["balanced"]["speech_frequency"]


def test_apply_preset_quiet_sets_all_three_knobs(controls):
    assert controls.apply_preset("quiet") is True
    assert controls.quip_interval_factor() == PRESETS["quiet"]["speech_frequency"]
    assert controls.fidget_chance_factor() == PRESETS["quiet"]["interaction_frequency"]
    assert controls.autonomous_duration_factor() == PRESETS["quiet"]["autonomous_behavior"]
    assert controls.current_preset() == "quiet"


def test_apply_unknown_preset_returns_false_and_does_not_change_anything(controls):
    before = controls.current_preset()
    assert controls.apply_preset("not_a_real_preset") is False
    assert controls.current_preset() == before


def test_quiet_is_less_frequent_than_very_social():
    quiet = PRESETS["quiet"]
    social = PRESETS["very_social"]
    assert quiet["speech_frequency"] > social["speech_frequency"]  # higher = longer delay = less frequent
    assert quiet["interaction_frequency"] < social["interaction_frequency"]
    assert quiet["autonomous_behavior"] < social["autonomous_behavior"]


def test_hand_tuning_a_knob_clears_current_preset(controls):
    controls.apply_preset("playful")
    controls.set_speech_frequency(1.23)
    assert controls.current_preset() is None


def test_setters_clamp_to_bounds(controls):
    controls.set_speech_frequency(999.0)
    assert controls.quip_interval_factor() <= 3.0
    controls.set_interaction_frequency(-5.0)
    assert controls.fidget_chance_factor() >= 0.2


def test_persists_across_instances(tmp_path):
    path = tmp_path / "user_controls.json"
    a = UserControls(path=path)
    a.apply_preset("playful")
    b = UserControls(path=path)
    assert b.current_preset() == "playful"


def test_corrupt_value_falls_back_to_default(tmp_path):
    path = tmp_path / "user_controls.json"
    path.write_text('{"speech_frequency": "not_a_number"}', encoding="utf-8")
    controls = UserControls(path=path)
    assert controls.quip_interval_factor() == PRESETS["balanced"]["speech_frequency"]


def test_every_preset_has_all_three_knobs():
    for name, values in PRESETS.items():
        assert set(values) == {"speech_frequency", "interaction_frequency", "autonomous_behavior"}, name
