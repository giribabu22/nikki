"""Tests for nikki/avatar/performance.py -- Nikki's speech-performance timeline
(estimated word timings + progressive text reveal). Pure, no Qt/torch."""
import pytest

from nikki.avatar.performance import build_performance, estimate_word_timings, revealed_text


def test_estimate_word_timings_empty_text():
    assert estimate_word_timings("", 3.0) == []


def test_estimate_word_timings_zero_duration():
    assert estimate_word_timings("Hello there", 0.0) == []


def test_estimate_word_timings_negative_duration():
    assert estimate_word_timings("Hello there", -1.0) == []


def test_estimate_word_timings_single_word_spans_full_duration():
    timings = estimate_word_timings("Hello", 2.0)
    assert len(timings) == 1
    assert timings[0].word == "Hello"
    assert timings[0].start_s == 0.0
    assert timings[0].end_s == 2.0


def test_estimate_word_timings_covers_full_duration_exactly():
    timings = estimate_word_timings("Hey Prem I was waiting for you", 3.0)
    assert timings[0].start_s == 0.0
    assert timings[-1].end_s == pytest.approx(3.0)


def test_estimate_word_timings_are_monotonic_and_non_overlapping():
    timings = estimate_word_timings("one two three four five", 5.0)
    for a, b in zip(timings, timings[1:]):
        assert a.end_s == b.start_s
        assert a.start_s < a.end_s


def test_estimate_word_timings_longer_word_gets_more_time():
    timings = estimate_word_timings("a extraordinarily", 2.0)
    short, long_ = timings
    assert (long_.end_s - long_.start_s) > (short.end_s - short.start_s)


def test_estimate_word_timings_preserves_punctuation_in_word_text():
    timings = estimate_word_timings("Hey Prem! I was waiting.", 3.0)
    words = [t.word for t in timings]
    assert words == ["Hey", "Prem!", "I", "was", "waiting."]


# -- revealed_text ----------------------------------------------------------


def test_revealed_text_at_elapsed_zero_shows_first_word():
    # start_s (not end_s) gates reveal, so the first word is visible the
    # instant the performance goes live instead of blanking the bubble for
    # its whole duration -- see performance.py's revealed_text docstring.
    perf = build_performance("Hello there friend", 3.0)
    assert revealed_text(perf, 0.0) == "Hello"


def test_revealed_text_at_exact_word_boundary():
    perf = build_performance("one two three", 3.0)
    second_start = perf.words[1].start_s
    assert revealed_text(perf, second_start) == "one two"


def test_revealed_text_mid_word_reveals_started_words():
    perf = build_performance("one two three", 3.0)
    mid = (perf.words[1].start_s + perf.words[2].start_s) / 2
    assert revealed_text(perf, mid) == "one two"


def test_revealed_text_after_full_duration_is_the_whole_line():
    perf = build_performance("one two three", 3.0)
    assert revealed_text(perf, 3.0) == "one two three"
    assert revealed_text(perf, 999.0) == "one two three"


def test_revealed_text_with_no_words_returns_full_text_immediately():
    perf = build_performance("", 0.0)
    assert revealed_text(perf, 0.0) == ""
    perf2 = build_performance("Hi", 0.0)  # zero duration -- no timings built
    assert revealed_text(perf2, 0.0) == "Hi"


def test_build_performance_carries_mood_through():
    perf = build_performance("Hi!", 1.0, mood="excited")
    assert perf.mood == "excited"
