"""A light voice: Windows' built-in speech (SAPI), for machines that can't
hold OmniVoice.

OmniVoice needs torch and ~1.5 GB of RAM or VRAM; on an 8 GB laptop that is
the difference between a companion and a machine that swaps. SAPI ships with
Windows, uses a few MB and synthesizes a sentence in milliseconds. She sounds
plainer (no cloned voice, no per-mood pitch), but she speaks.

LightVoice stands in for the OmniVoice model in tts.py's worker: generate()
returns the same thing (a list holding one float32 array at tts's sample
rate), synthesized into memory rather than played, so everything downstream
-- playback, mouth sync, interruption, barge-in, the robot effect -- is the
one existing pipeline, not a second audio path.
"""
from __future__ import annotations

import importlib.util
import sys
from xml.sax.saxutils import escape as _xml_escape

import numpy as np

_FORMAT_FOR_RATE = {16000: 18, 22050: 22, 24000: 26, 32000: 30, 44100: 34, 48000: 38}
_PREFERRED_VOICES = ("zira", "hazel", "aria", "jenny")
_MIN_RATE, _MAX_RATE = -10, 10
_SAPI_XML_FLAG = 8
_INSTRUCT_SAPI_PITCH = {
    "very high pitch": 6,
    "high pitch": 3,
    "moderate pitch": 0,
    "low pitch": -3,
    "very low pitch": -6,
}


def installed() -> bool:
    """Can the light voice be used here (Windows with pywin32), without
    importing anything heavy or touching COM?"""
    if sys.platform != "win32":
        return False
    try:
        return importlib.util.find_spec("win32com") is not None and importlib.util.find_spec("pythoncom") is not None
    except (ImportError, ValueError):
        return False


def rate_for(speed: float) -> int:
    """tts's speed multiplier (1.0 = normal) as a SAPI rate. Each SAPI step
    is roughly 10% faster or slower."""
    try:
        steps = round((float(speed) - 1.0) * 10.0)
    except (TypeError, ValueError):
        steps = 0
    return max(_MIN_RATE, min(_MAX_RATE, steps))


def pick_voice(descriptions: list[tuple[str, str]]) -> int | None:
    """Index of the voice to use from (description, gender) pairs: a known
    pleasant one first, else any female voice, else None (SAPI's default)."""
    lowered = [(text.lower(), gender.lower()) for text, gender in descriptions]
    for wanted in _PREFERRED_VOICES:
        for index, (text, _gender) in enumerate(lowered):
            if wanted in text:
                return index
    for index, (_text, gender) in enumerate(lowered):
        if gender == "female":
            return index
    return None


class LightVoice:
    """The OmniVoice model's stand-in. Used from one thread (tts's worker);
    COM objects are created there, on first use."""

    def __init__(self, sample_rate: int) -> None:
        if sample_rate not in _FORMAT_FOR_RATE:
            raise ValueError(f"no SAPI format for {sample_rate} Hz")
        self.sample_rate = sample_rate
        self._voice = None
        self._client = None

    def _ensure(self):
        if self._voice is None:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            tokens = voice.GetVoices()
            found = []
            for i in range(tokens.Count):
                token = tokens.Item(i)
                try:
                    gender = token.GetAttribute("Gender")
                except Exception:
                    gender = ""
                found.append((token.GetDescription(), gender or ""))
            chosen = pick_voice(found)
            if chosen is not None:
                voice.Voice = tokens.Item(chosen)
            self._client = win32com.client
            self._voice = voice
        return self._voice

    def generate(self, text: str, speed: float = 1.0, instruct: str | None = None, **_omnivoice_only) -> list[np.ndarray]:
        """Synthesize `text` into memory. Honors pitch `instruct` via SAPI XML
        when provided; other OmniVoice-only arguments are accepted and ignored."""
        voice = self._ensure()
        stream = self._client.Dispatch("SAPI.SpMemoryStream")
        stream.Format.Type = _FORMAT_FOR_RATE[self.sample_rate]
        voice.AudioOutputStream = stream
        voice.Rate = rate_for(speed)
        pitch_shift = _INSTRUCT_SAPI_PITCH.get((instruct or "").strip().lower(), 0)
        if pitch_shift:
            xml = f'<pitch absmiddle="{pitch_shift}">{_xml_escape(text)}</pitch>'
            try:
                voice.Speak(xml, _SAPI_XML_FLAG)
            except Exception:
                voice.Speak(text, 0)
        else:
            voice.Speak(text, 0)
        pcm = np.frombuffer(bytes(stream.GetData()), dtype=np.int16)
        return [pcm.astype(np.float32) / 32768.0]
