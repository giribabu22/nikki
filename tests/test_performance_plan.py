"""Tests for the Nikki Performance Controller (nikki/performance.py) -- the
\"one response = one synchronized performance\" layer: an emotion selects the
voice mood, body action, drawn-face expression, and priority tier together,
and the shared timeline carries the body/priority to the renderer. Pure, no
Qt/torch -- mirrors tests/test_performance.py's conventions.
"""
import pytest

from nikki.ai import moods
from nikki.avatar import reactions
from nikki.avatar.performance import EMOTION_SPECS, body_for, build_performance, expression_for, intensity_for, plan_for, priority_for


# -- the emotion -> performance matrix --------------------------------------


def test_matrix_covers_every_mood():
    """Every mood the pipeline can express has a full performance spec, so
    an emotion can never silently fall back to a partial performance."""
    # (Extra rows are fine: the model may name emotions beyond the mood set.)
    assert set(moods.MOODS) <= set(EMOTION_SPECS)


def test_matrix_rows_have_all_four_columns():
    for emotion, spec in EMOTION_SPECS.items():
        assert set(spec) == {"expression", "body", "priority", "intensity"}, emotion


def test_matrix_intensities_are_in_range():
    for emotion, spec in EMOTION_SPECS.items():
        assert 0.0 <= spec["intensity"] <= 1.0, emotion


def test_happy_selects_the_whole_performance():
    spec = EMOTION_SPECS["happy"]
    assert spec["expression"] == "smile"
    assert spec["body"] == "jump"
    assert spec["priority"] == "ambient"
    assert spec["intensity"] == 0.6


def test_excited_is_a_reacting_flourish():
    spec = EMOTION_SPECS["excited"]
    assert spec["expression"] == "smile"
    assert spec["body"] == "cheer"
    assert spec["priority"] == "reacting"
    assert spec["intensity"] > 0.7


def test_shocked_recoil():
    spec = EMOTION_SPECS["shocked"]
    assert spec["expression"] == "o"
    assert spec["body"] == "jump"
    assert spec["priority"] == "reacting"


def test_grumpy_speaks_with_the_sad_droop():
    spec = EMOTION_SPECS["grumpy"]
    assert spec["expression"] == "frown"
    assert spec["body"] == "sad"


def test_calm_moods_have_no_body_flourish():
    for emotion in ("content", "nervous"):
        assert EMOTION_SPECS[emotion]["body"] is None


def test_calm_moods_are_low_intensity():
    for emotion in ("content", "sleepy"):
        assert EMOTION_SPECS[emotion]["intensity"] < 0.5


def test_unknown_emotion_is_a_safe_noop():
    assert body_for("nonexistent") is None
    assert expression_for("nonexistent") == "neutral"
    assert priority_for("nonexistent") == "ambient"
    assert intensity_for("nonexistent") == 0.5
    assert body_for(None) is None


# -- plan_for ---------------------------------------------------------------


def test_plan_for_carries_text_and_emotion():
    plan = plan_for("Yay! You did it!", "excited")
    assert plan.text == "Yay! You did it!"
    assert plan.emotion == "excited"
    assert plan.expression == "smile"
    assert plan.body == "cheer"
    assert plan.priority == "reacting"
    assert plan.intensity == EMOTION_SPECS["excited"]["intensity"]


def test_plan_for_intensity_override_wins():
    plan = plan_for("Mm.", "content", intensity=0.8)
    assert plan.intensity == 0.8
    assert plan.body is None  # emotion still supplies the rest


def test_plan_for_without_emotion_is_neutral():
    plan = plan_for("Hi there.")
    assert plan.emotion is None
    assert plan.body is None
    assert plan.expression == "neutral"


def test_plan_for_body_override_wins():
    plan = plan_for("Bye!", "happy", body="wave")
    assert plan.body == "wave"
    assert plan.expression == "smile"


def test_plan_for_priority_override_wins():
    plan = plan_for("Whoa.", "happy", priority="reacting")
    assert plan.priority == "reacting"


# -- the timeline carries the plan ------------------------------------------


def test_performance_carries_body_priority_and_intensity():
    perf = build_performance("Hi", 1.0, mood="happy", body="jump", priority="ambient", intensity=0.6)
    assert perf.mood == "happy"
    assert perf.body == "jump"
    assert perf.priority == "ambient"
    assert perf.intensity == 0.6


def test_performance_defaults_are_noops():
    perf = build_performance("Hi", 1.0)
    assert perf.body is None
    assert perf.priority is None
    assert perf.intensity is None


def test_body_and_priority_do_not_change_text_timing():
    plain = build_performance("one two three", 3.0)
    dressed = build_performance("one two three", 3.0, mood="excited", body="cheer", priority="reacting", intensity=0.9)
    assert [w.start_s for w in plain.words] == [w.start_s for w in dressed.words]
    assert [w.end_s for w in plain.words] == [w.end_s for w in dressed.words]


# -- reaction table integrity -----------------------------------------------


def test_reaction_emotions_are_valid_moods():
    """Every reaction entry's emotion must be a real mood, so the matrix
    can always supply the body/expression and voice delivery never sees an
    unknown mood."""
    for event, entries in reactions.REACTIONS.items():
        for entry in entries:
            mood = entry.get("mood")
            assert mood is None or mood in moods.MOODS, f"{event} -> {mood!r}"


def test_key_reactions_carry_matching_emotions():
    """The drift this whole controller fixes: a celebrating win speaks
    excited, a sulk speaks grumpy, a startled double-click speaks shocked --
    never the ambient mood."""
    assert reactions.REACTIONS["game_win"][0]["mood"] == "excited"
    assert reactions.REACTIONS["game_win"][0]["animation"] == "celebrate"
    assert reactions.REACTIONS["ignored"][0]["mood"] == "grumpy"
    assert reactions.REACTIONS["double_click"][0]["mood"] == "shocked"
    assert reactions.REACTIONS["build_failure"][0]["mood"] == "grumpy"
    assert reactions.REACTIONS["welcomed_back"][0]["mood"] == "happy"
