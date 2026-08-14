"""Tests for nikki/stt.py -- specifically that a missing/unavailable
microphone degrades gracefully (returns None, same as every other listen
failure mode) instead of raising and crashing the worker thread. PyAudio
(underneath sr.Microphone) can raise OSError either from the constructor or
from __enter__ (when it actually opens the audio stream), depending on the
backend/driver -- both are covered."""
import speech_recognition as sr

from nikki import stt


class _NoDeviceOnEnter:
    """No mic present: sr.Microphone() constructs fine, but opening the
    stream in __enter__ is where PyAudio actually fails."""

    def __enter__(self):
        raise OSError("No Default Input Device Available")

    def __exit__(self, *exc_info):
        return False


def _broken_microphone_ctor(*_args, **_kwargs):
    raise OSError("No Default Input Device Available")


def test_listen_returns_none_when_stream_open_fails(monkeypatch, capsys):
    monkeypatch.setattr(sr, "Microphone", lambda: _NoDeviceOnEnter())
    assert stt.listen() is None
    assert "no microphone" in capsys.readouterr().out.lower()


def test_listen_returns_none_when_microphone_constructor_fails(monkeypatch, capsys):
    monkeypatch.setattr(sr, "Microphone", _broken_microphone_ctor)
    assert stt.listen() is None
    assert "no microphone" in capsys.readouterr().out.lower()
