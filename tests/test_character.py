"""Tests for nikki/ai/character.py -- Phase 1 (Character 2.0 plan) identity.

Unlike personality.py's per-install randomized birth chart, CharacterIdentity
is fixed: these tests mostly pin that fact (same object, same fields, no
randomization in identity() itself) plus the small pure helpers around it.
"""
import random

from nikki.ai import character


def test_identity_is_stable_across_calls():
    a = character.identity()
    b = character.identity()
    assert a is b
    assert a.name == "Nikki"


def test_identity_fields_are_non_empty():
    who = character.identity()
    assert who.core_values
    assert who.likes
    assert who.dislikes
    assert who.quirks
    assert who.favorite_behaviors
    assert who.social_style
    assert who.boundaries


def test_identity_is_frozen():
    who = character.identity()
    try:
        who.name = "Not Nikki"  # type: ignore[misc]
        assert False, "CharacterIdentity should be immutable"
    except AttributeError:
        pass


def test_is_like_matches_case_insensitively():
    assert character.is_like("Games")
    assert character.is_like("games")
    assert not character.is_like("spreadsheets")


def test_is_dislike_matches_case_insensitively():
    assert character.is_dislike("being ignored for very long periods")
    assert not character.is_dislike("games")


def test_signature_phrase_returns_line_from_named_category():
    line = character.signature_phrase("greeting")
    assert line in character.NIKKI.signature_phrases["greeting"]


def test_signature_phrase_unknown_category_returns_none():
    assert character.signature_phrase("nonexistent") is None


def test_signature_phrase_is_deterministic_with_injected_rng():
    rng = random.Random(0)
    pool = character.NIKKI.signature_phrases["thinking"]
    expected = rng.choice(pool)
    line = character.signature_phrase("thinking", rng=random.Random(0))
    assert line == expected


def test_all_signature_phrase_categories_cover_signature_behavior_set():
    # Phase 9 (Signature Character Behaviors) names these five categories --
    # pin that identity's phrase pools are ready for it ahead of time.
    for category in ("greeting", "goodbye", "thinking", "surprise", "curiosity"):
        assert character.signature_phrase(category) is not None
