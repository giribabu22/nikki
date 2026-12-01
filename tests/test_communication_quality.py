"""Unit tests for CommunicationQualityEvaluator in nikki/ai/dialogue_quality.py.

Verifies:
- Sentence opener extraction & repeated opener tracking
- Boilerplate closer detection & tracking
- N-gram and vocabulary overlap tracking
- Repetition score calculation
- Candidate auto-refinement (stripping repetitive openers & closers)
- Dynamic prompt guidance generation
- Backward compatibility (DialogueHistory, pick_fresh, callback_line)
"""
from nikki.ai.dialogue_quality import (
    CommunicationQualityEvaluator,
    DialogueHistory,
    callback_line,
    _extract_opener,
    _is_boilerplate_closer,
)


def test_opener_extraction():
    assert _extract_opener("Oh, that's interesting.") == "Oh"
    assert _extract_opener("Sure thing! Let's get started.") == "Sure Thing"
    assert _extract_opener("I understand your point completely.") == "I Understand"
    assert _extract_opener("Hey! How are you doing?") == "Hey"
    assert _extract_opener("Well, maybe we could try again.") == "Well"
    assert _extract_opener("Quantum computing is fascinating.") is None


def test_boilerplate_closer_detection():
    assert _is_boilerplate_closer("Let me know if you need anything!") is True
    assert _is_boilerplate_closer("Hope this helps.") is True
    assert _is_boilerplate_closer("What do you think?") is True
    assert _is_boilerplate_closer("How about you?") is True
    assert _is_boilerplate_closer("Is there anything else I can do to help?") is True
    assert _is_boilerplate_closer("The sunset today was brilliant.") is False


def test_evaluator_records_and_detects_repeated_openers():
    evaluator = CommunicationQualityEvaluator()
    evaluator.record("Oh, I see what you mean.", role="assistant")
    evaluator.record("Oh, that makes sense too.", role="assistant")

    repeated = evaluator.get_repeated_openers(min_count=2)
    assert "Oh" in repeated

    recent_openers = evaluator.get_recent_openers()
    assert recent_openers == ["Oh", "Oh"]


def test_evaluator_records_and_detects_boilerplate_closers():
    evaluator = CommunicationQualityEvaluator()
    evaluator.record("I updated the configuration. Let me know if you need anything!", role="assistant")
    evaluator.record("The build succeeded. Hope this helps!", role="assistant")

    closers = evaluator.get_recent_closers()
    assert len(closers) == 2
    assert any("Let me know" in c for c in closers)
    assert any("Hope this helps" in c for c in closers)


def test_evaluator_ngram_tracking():
    evaluator = CommunicationQualityEvaluator()
    evaluator.record("The quick brown fox jumps over the lazy dog.", role="assistant")

    bigrams = evaluator.get_recent_ngrams(n=2)
    assert ("quick", "brown") in bigrams
    assert ("brown", "fox") in bigrams

    trigrams = evaluator.get_recent_ngrams(n=3)
    assert ("quick", "brown", "fox") in trigrams


def test_exact_duplicate_scoring():
    evaluator = CommunicationQualityEvaluator()
    evaluator.record("Nikki is testing repetition detection.", role="assistant")

    result = evaluator.evaluate("Nikki is testing repetition detection.")
    assert result.score == 1.0
    assert result.is_repetitive is True
    assert "exact_duplicate" in result.issues


def test_repeated_opener_and_closer_penalty():
    evaluator = CommunicationQualityEvaluator()
    # Populate history with multiple 'Sure thing' openers and boilerplate closers
    evaluator.record("Sure thing! I can help you with that. Hope this helps!", role="assistant")
    evaluator.record("Sure thing! I found the file. Let me know if you need anything else!", role="assistant")

    # Evaluate candidate with the same opener and closer
    candidate = "Sure thing! Here is another update. Hope this helps!"
    result = evaluator.evaluate(candidate)

    assert result.score >= 0.35
    assert result.is_repetitive is True
    assert "repeated_opener" in result.issues
    assert "repeated_closer" in result.issues or "boilerplate_closer" in result.issues


def test_evaluate_and_refine_auto_strips_patterns():
    evaluator = CommunicationQualityEvaluator()
    evaluator.record("Oh, that is quite cool.", role="assistant")
    evaluator.record("Oh, I really enjoy working on this.", role="assistant")
    evaluator.record("The summary is ready. Let me know if you need anything!", role="assistant")

    # Candidate with repeated opener and boilerplate closer
    candidate = "Oh, we have finished the task. Let me know if you need anything!"
    refined, result = evaluator.evaluate_and_refine(candidate, auto_strip=True)

    # Opener 'Oh, ' should be stripped and first char capitalized
    assert not refined.startswith("Oh")
    assert refined.startswith("We have finished the task.")
    # Trailing boilerplate closer should be stripped
    assert "Let me know if you need anything!" not in refined


def test_build_prompt_guidance():
    evaluator = CommunicationQualityEvaluator()
    evaluator.record("Hey, what are you working on?", role="assistant")
    evaluator.record("Hey, here is what I found.", role="assistant")
    evaluator.record("The job finished. Hope this helps!", role="assistant")

    guidance = evaluator.build_prompt_guidance()
    assert "Hey" in guidance
    assert "Do NOT open your response with" in guidance or "Vary how you start" in guidance
    assert "boilerplate" in guidance.lower() or "assistance offers" in guidance.lower()


def test_backward_compatibility_dialogue_history():
    history = DialogueHistory()
    pool = ["Greeting 1", "Greeting 2", "Greeting 3"]

    now = 1000.0
    picked1 = history.pick_fresh(pool, window_s=60.0, now=now)
    assert picked1 in pool
    assert history.recently_said(picked1, window_s=60.0, now=now)

    # Next pick should avoid picked1
    remaining_pool = [line for line in pool if line != picked1]
    picked2 = history.pick_fresh(pool, window_s=60.0, now=now + 1.0)
    assert picked2 in remaining_pool


def test_callback_line_generation():
    facts = [
        {"predicate": "likes", "value": "chocolate"},
        {"predicate": "dislikes", "value": "loud noises"},
        {"predicate": "works_with", "value": "Python"},
    ]
    cb = callback_line(facts)
    assert cb is not None
    assert any(val in cb for val in ["chocolate", "loud noises", "Python"])

    empty_cb = callback_line([])
    assert empty_cb is None
