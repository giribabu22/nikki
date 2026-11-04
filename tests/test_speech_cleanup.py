"""Tests for tts._clean_for_speech: what she says aloud, not what she does."""
import pytest

from nikki.interaction import tts


@pytest.mark.parametrize("text,spoken", [
    ("*peeks up at you* Hey, pal!", "Hey, pal!"),
    ("*stretches* Ahh, that's better.", "Ahh, that's better."),
    ("*hums a little tune*", ""),  # all action, nothing to say: her body plays it
    ("I�m just chilling", "I'm just chilling"),
    ("Hello_World and/or that", "Hello World and or that"),
    ("Nice 🎉 one", "Nice one"),
])
def test_clean_for_speech(text, spoken):
    assert tts._clean_for_speech(text) == spoken


def test_a_lone_asterisk_is_not_a_stage_direction():
    assert tts._clean_for_speech("5 * 3 is fifteen") == "5 3 is fifteen"
