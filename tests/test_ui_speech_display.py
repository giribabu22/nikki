"""Tests for ui_speech.py's _speech_display_seconds: how long the speech bubble
stays up used to be a flat 4s regardless of text length, so a one-word quip
lingered and a long reply got cut off mid-read. This ties the on-screen time
to how long tts.say() actually takes to speak the text (same
tts._SPEECH_RATE words/minute), within a floor/ceiling. Pure function, no
QWidget/QApplication needed -- importing nikki.ui itself is import-safe
(consistent with how the rest of this module is only sanity-checked, not
UI-tested, elsewhere in the suite)."""
from nikki.interaction import tts
from nikki.ui import ui_speech as ui


def test_short_text_uses_the_floor():
    assert ui._speech_display_seconds("Hi!") == ui._SPEECH_DISPLAY_MIN_S


def test_very_long_text_is_capped_at_the_ceiling():
    long_text = " ".join(["word"] * 200)
    assert ui._speech_display_seconds(long_text) == ui._SPEECH_DISPLAY_MAX_S


def test_medium_text_scales_with_word_count_and_speech_rate():
    text = " ".join(["word"] * 20)
    expected = 20 / tts._SPEECH_RATE * 60 + ui._SPEECH_DISPLAY_PAD_S
    assert ui._SPEECH_DISPLAY_MIN_S < expected < ui._SPEECH_DISPLAY_MAX_S  # sanity: lands strictly between the clamps
    assert ui._speech_display_seconds(text) == expected


def test_longer_text_gets_more_display_time_than_shorter_text():
    short = ui._speech_display_seconds("One two three.")
    longer = ui._speech_display_seconds(" ".join(["word"] * 15))
    assert longer > short
