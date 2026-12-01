"""Tests for nikki/ai/personality.py -- the Phase 2 birth-chart traits."""
import json

import pytest

from nikki.ai.personality import PRESETS, TRAITS, Personality, factor, preset_name


def test_all_traits_present(tmp_path):
    p = Personality(path=tmp_path / "personality.json", seed=42)
    assert set(p.traits()) == set(TRAITS)
    assert len(TRAITS) == 10


def test_generation_within_bounds(tmp_path):
    for seed in range(25):
        p = Personality(path=tmp_path / f"p{seed}.json", seed=seed)
        for value in p.traits().values():
            assert 0.0 <= value <= 1.0


def test_deterministic_under_fixed_seed(tmp_path):
    a = Personality(path=tmp_path / "a.json", seed=42)
    b = Personality(path=tmp_path / "b.json", seed=42)
    assert a.traits() == b.traits()


def test_different_seeds_differ(tmp_path):
    a = Personality(path=tmp_path / "a.json", seed=1)
    b = Personality(path=tmp_path / "b.json", seed=2)
    assert a.traits() != b.traits()


def test_first_run_writes_file(tmp_path):
    path = tmp_path / "personality.json"
    assert not path.exists()
    Personality(path=path, seed=1)
    assert path.exists()


def test_persistence_round_trip(tmp_path):
    path = tmp_path / "personality.json"
    a = Personality(path=path, seed=7)
    b = Personality(path=path)  # loads the existing chart, does not re-roll
    assert b.traits() == a.traits()


def test_no_public_mutation(tmp_path):
    p = Personality(path=tmp_path / "p.json", seed=42)
    before = p.traits()
    with pytest.raises(AttributeError):
        p.lazy = 0.0  # __slots__: personality has no writable attrs
    p.traits()["lazy"] = 1.0  # mutating the returned copy changes nothing
    assert p.traits() == before


def test_factor_extremes():
    assert factor(0.0, boost=True) == pytest.approx(1.0)
    assert factor(1.0, boost=True) == pytest.approx(2.0)
    assert factor(0.0, boost=False) == pytest.approx(1.0)
    assert factor(1.0, boost=False) == pytest.approx(0.5)


def test_knob_factors_follow_traits(tmp_path):
    p = Personality(path=tmp_path / "p.json", seed=42)
    t = p.traits()
    assert p.sit_chance_factor() == pytest.approx(factor(t["lazy"], boost=True))
    assert p.wander_pause_factor() == pytest.approx(
        factor(t["explorer"], boost=False) * factor(t["lazy"], boost=True)
    )
    assert p.reversal_chance_factor() == pytest.approx(factor(t["mischievous"], boost=True))
    assert p.drag_annoy_factor() == pytest.approx(
        factor(t["mischievous"], boost=True) * factor(t["shy"], boost=False)
    )
    assert p.follow_frequency_factor() == pytest.approx(
        factor(t["curious"], boost=True) * factor(t["shy"], boost=False)
    )


def test_knob_factors_at_extremes(tmp_path):
    """A synthetic all-0 chart biases nothing (every factor 1.0x); an all-1
    chart pushes every boost knob to 2.0x -- and in the wander-pause case
    the two traits' factors cancel: explorer 0.5x * lazy 2.0x = 1.0x."""
    zero_path = tmp_path / "zero.json"
    zero_path.write_text(json.dumps({t: 0.0 for t in TRAITS}), encoding="utf-8")
    one_path = tmp_path / "one.json"
    one_path.write_text(json.dumps({t: 1.0 for t in TRAITS}), encoding="utf-8")
    zero = Personality(path=zero_path)
    one = Personality(path=one_path)

    assert zero.sit_chance_factor() == pytest.approx(1.0)
    assert one.sit_chance_factor() == pytest.approx(2.0)
    assert zero.wander_pause_factor() == pytest.approx(1.0)
    assert one.wander_pause_factor() == pytest.approx(1.0)
    assert zero.reversal_chance_factor() == pytest.approx(1.0)
    assert one.reversal_chance_factor() == pytest.approx(2.0)
    assert zero.drag_annoy_factor() == pytest.approx(1.0)
    # mischievous 2.0x * shy (reduce-style) 0.5x cancel out, same as wander-pause.
    assert one.drag_annoy_factor() == pytest.approx(1.0)
    assert zero.follow_frequency_factor() == pytest.approx(1.0)
    assert one.follow_frequency_factor() == pytest.approx(1.0)


# -- previously-reserved traits (talkative/funny/helpful/competitive) ------


def test_previously_reserved_factors_follow_traits(tmp_path):
    p = Personality(path=tmp_path / "p.json", seed=42)
    t = p.traits()
    assert p.talkative_quip_interval_factor() == pytest.approx(factor(t["talkative"], boost=False))
    assert p.helpful_break_interval_factor() == pytest.approx(factor(t["helpful"], boost=False))
    assert p.competitive_threshold_factor() == pytest.approx(factor(t["competitive"], boost=False))
    assert p.funny_joke_chance() == pytest.approx(0.15 + 0.35 * t["funny"])
    assert p.app_reaction_cooldown_factor() == pytest.approx(factor(t["smart"], boost=False))


def test_previously_reserved_factors_at_extremes(tmp_path):
    zero_path = tmp_path / "zero.json"
    zero_path.write_text(json.dumps({t: 0.0 for t in TRAITS}), encoding="utf-8")
    one_path = tmp_path / "one.json"
    one_path.write_text(json.dumps({t: 1.0 for t in TRAITS}), encoding="utf-8")
    zero = Personality(path=zero_path)
    one = Personality(path=one_path)

    # "reduce" style factors: 1.0x at trait 0, down to 0.5x at trait 1.
    assert zero.talkative_quip_interval_factor() == pytest.approx(1.0)
    assert one.talkative_quip_interval_factor() == pytest.approx(0.5)
    assert zero.helpful_break_interval_factor() == pytest.approx(1.0)
    assert one.helpful_break_interval_factor() == pytest.approx(0.5)
    assert zero.competitive_threshold_factor() == pytest.approx(1.0)
    assert one.competitive_threshold_factor() == pytest.approx(0.5)
    assert zero.app_reaction_cooldown_factor() == pytest.approx(1.0)
    assert one.app_reaction_cooldown_factor() == pytest.approx(0.5)

    # funny_joke_chance is its own small range, not a knob multiplier.
    assert zero.funny_joke_chance() == pytest.approx(0.15)
    assert one.funny_joke_chance() == pytest.approx(0.50)


# -- personality presets (NIKKI_PERSONALITY_PRESET) -------------------------


def test_preset_name_unset_is_none(monkeypatch):
    monkeypatch.delenv("NIKKI_PERSONALITY_PRESET", raising=False)
    assert preset_name() is None


def test_preset_name_unrecognized_is_none(monkeypatch):
    monkeypatch.setenv("NIKKI_PERSONALITY_PRESET", "grumpy-wizard")
    assert preset_name() is None


def test_preset_name_recognized_lowercased(monkeypatch):
    monkeypatch.setenv("NIKKI_PERSONALITY_PRESET", "Lazy")
    assert preset_name() == "lazy"


def test_new_chart_pins_preset_traits(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_PERSONALITY_PRESET", "lazy")
    p = Personality(path=tmp_path / "personality.json", seed=1)
    t = p.traits()
    assert t["lazy"] == PRESETS["lazy"]["lazy"]
    assert t["explorer"] == PRESETS["lazy"]["explorer"]
    # "lazy" doesn't define shy -- it's still a normal rolled value in bounds.
    assert "shy" not in PRESETS["lazy"]
    assert 0.0 <= t["shy"] <= 1.0


def test_preset_never_overrides_an_existing_chart(tmp_path, monkeypatch):
    path = tmp_path / "personality.json"
    Personality(path=path, seed=1)  # first run: pure random, no preset
    original = Personality(path=path).traits()
    monkeypatch.setenv("NIKKI_PERSONALITY_PRESET", "lazy")
    reloaded = Personality(path=path).traits()
    assert reloaded == original  # a persisted chart never changes, preset or not


def test_no_preset_env_var_is_pure_random(tmp_path, monkeypatch):
    monkeypatch.delenv("NIKKI_PERSONALITY_PRESET", raising=False)
    p = Personality(path=tmp_path / "personality.json", seed=1)
    assert set(p.traits()) == set(TRAITS)


def test_corrupt_file_regenerates(tmp_path):
    path = tmp_path / "personality.json"
    path.write_text("{not json", encoding="utf-8")
    p = Personality(path=path)
    assert set(p.traits()) == set(TRAITS)
    for value in p.traits().values():
        assert 0.0 <= value <= 1.0
