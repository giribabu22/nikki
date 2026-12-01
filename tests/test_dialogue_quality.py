"""Tests for nikki/ai/dialogue_quality.py -- Phase 11 (Character 2.0 plan)
dialogue quality (repetition avoidance + memory callbacks)."""
import random

from nikki.ai.dialogue_quality import DialogueHistory, callback_line


def test_recently_said_false_for_never_said_line():
    history = DialogueHistory()
    assert history.recently_said("Hello!") is False


def test_recently_said_true_within_window():
    history = DialogueHistory()
    history.record("Hello!", now=0.0)
    assert history.recently_said("Hello!", window_s=100.0, now=50.0) is True


def test_recently_said_false_after_window_elapses():
    history = DialogueHistory()
    history.record("Hello!", now=0.0)
    assert history.recently_said("Hello!", window_s=100.0, now=200.0) is False


def test_pick_fresh_avoids_recently_said_lines():
    history = DialogueHistory()
    history.record("A", now=0.0)
    history.record("B", now=0.0)
    # "C" is the only one not recently said -- must be picked deterministically.
    chosen = history.pick_fresh(["A", "B", "C"], window_s=1000.0, now=10.0, rng=random.Random(0))
    assert chosen == "C"


def test_pick_fresh_falls_back_to_full_pool_when_all_recent():
    history = DialogueHistory()
    history.record("A", now=0.0)
    history.record("B", now=0.0)
    chosen = history.pick_fresh(["A", "B"], window_s=1000.0, now=10.0, rng=random.Random(0))
    assert chosen in ("A", "B")  # never returns nothing


def test_pick_fresh_records_the_pick():
    history = DialogueHistory()
    history.pick_fresh(["A"], now=5.0)
    assert history.recently_said("A", window_s=100.0, now=6.0)


def test_pick_fresh_single_item_pool():
    history = DialogueHistory()
    assert history.pick_fresh(["Only"], now=0.0) == "Only"


# -- callback_line --------------------------------------------------------


def test_callback_line_empty_facts_returns_none():
    assert callback_line([]) is None


def test_callback_line_uses_known_predicate_template():
    facts = [{"predicate": "likes", "value": "pizza"}]
    line = callback_line(facts, rng=random.Random(0))
    assert "pizza" in line
    assert "like" in line.lower()


def test_callback_line_unknown_predicate_falls_back_to_note_template():
    facts = [{"predicate": "totally_unknown", "value": "something"}]
    line = callback_line(facts, rng=random.Random(0))
    assert "something" in line


def test_callback_line_missing_value_returns_none():
    facts = [{"predicate": "likes", "value": ""}]
    assert callback_line(facts, rng=random.Random(0)) is None


def test_callback_line_picks_among_multiple_facts():
    facts = [{"predicate": "likes", "value": "pizza"}, {"predicate": "works_with", "value": "react"}]
    seen = set()
    for seed in range(20):
        line = callback_line(facts, rng=random.Random(seed))
        seen.add(line)
    assert len(seen) > 1  # both facts get picked across enough draws
