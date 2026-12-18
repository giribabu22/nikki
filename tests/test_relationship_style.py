"""Tests for nikki/ai/affection.py's Phase 5 (Character 2.0 plan)
RELATIONSHIP_STYLE / style_for -- the declarative per-tier behavioral-
difference reference table."""
from nikki.ai import affection


def test_style_for_every_real_tier():
    for level in ("stranger", "acquaintance", "friend", "close friend", "best friend"):
        style = affection.style_for(level)
        assert "formality" in style
        assert "teasing_chance" in style
        assert "personal_references" in style
        assert "celebration_intensity" in style


def test_style_for_unknown_level_falls_back_to_stranger():
    assert affection.style_for("nonexistent") == affection.style_for("stranger")


def test_style_for_returns_a_copy_not_the_shared_dict():
    style = affection.style_for("friend")
    style["formality"] = "mutated"
    assert affection.RELATIONSHIP_STYLE["friend"]["formality"] != "mutated"


def test_teasing_chance_increases_with_relationship_tier():
    tiers = ["stranger", "acquaintance", "friend", "close friend", "best friend"]
    chances = [affection.style_for(t)["teasing_chance"] for t in tiers]
    assert chances == sorted(chances)


def test_stranger_has_no_teasing_and_no_personal_references():
    style = affection.style_for("stranger")
    assert style["teasing_chance"] == 0.0
    assert style["personal_references"] is False


def test_best_friend_has_strongest_celebration():
    assert affection.style_for("best friend")["celebration_intensity"] == "strongest"
