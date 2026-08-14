"""Speech-to-text via the SpeechRecognition package (Google Web Speech backend,
same as before). No changes needed here for the Selenium swap -- this part of
the original project never touched a browser."""
from __future__ import annotations

import speech_recognition as sr

from . import tts
from .config import OWNER_NAME

_recognizer = sr.Recognizer()


def listen(phrase_time_limit: float = 4, timeout: float = 5) -> str | None:
    """Listen on the default microphone and return recognized text, or None.

    `timeout` bounds how long we wait for speech to *start* (phrase_time_limit
    only caps the phrase once it begins). Without a timeout a silent room
    would hold the microphone -- and the pet's "listening" state -- open
    forever; with one, a quiet tap returns None after a few seconds and the
    pet settles back to idle. Voice mini-games rely on this too.
    """
    try:
        with sr.Microphone() as source:
            # Calibrate against ambient noise once per listen so a noisy
            # room doesn't translate into a permanently wrong energy
            # threshold (the previous code never adjusted it). Short
            # duration keeps the added latency small.
            _recognizer.adjust_for_ambient_noise(source, duration=0.4)
            audio = _recognizer.listen(source, phrase_time_limit=phrase_time_limit, timeout=timeout)
        return _recognizer.recognize_google(audio)
    except sr.UnknownValueError:
        return None
    except sr.WaitTimeoutError:
        return None
    except sr.RequestError:
        tts.say(f"{OWNER_NAME}, network error, check your wifi")
        return None
    except OSError as exc:
        # No microphone connected/available -- sr.Microphone()'s constructor
        # (PyAudio underneath) raises this instead of one of SpeechRecognition's
        # own exceptions, so it fell through uncaught before and crashed the
        # worker thread. Degrades the same way UnknownValueError/WaitTimeoutError
        # do (silent None, no TTS) rather than one-time-speaking it, since this
        # can fire many times in a row (e.g. every turn of a voice game) and a
        # missing mic can't be fixed by anything Nikki can say.
        print(f"Nikki: no microphone available ({exc})", flush=True)
        return None
