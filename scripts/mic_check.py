"""Which microphone actually hears you? Records a few seconds from each
microphone while you talk, prints how loud each one heard you, then runs one
real speech-recognition test through Nikki's own stt.listen() on the mic
Nikki is set to use (NIKKI_MIC, or the Windows default).

Nothing is saved -- only loudness numbers are computed from the recording.

Usage: python scripts/mic_check.py [--seconds 3]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # runnable from anywhere

import numpy as np
import pyaudio

from nikki.interaction import stt

_SPEECH_ENERGY = 300.0  # a voice at normal distance comfortably clears this


def _inputs(audio):
    """(index, name, is_default) for each microphone, listed once -- via the
    default audio API (MME on Windows), which is what Nikki listens through."""
    default = audio.get_default_input_device_info()["index"]
    api = audio.get_default_host_api_info()["index"]
    found = []
    for i in range(audio.get_device_count()):
        info = audio.get_device_info_by_index(i)
        if info["maxInputChannels"] > 0 and info["hostApi"] == api and not info["name"].startswith("Microsoft Sound Mapper"):
            found.append((i, info["name"], i == default))
    return found


def _levels(audio, index: int, seconds: float) -> tuple[float, float]:
    """(typical, loudest) energy over `seconds`, in the same units as the
    speech threshold Nikki prints at startup."""
    rate = int(audio.get_device_info_by_index(index)["defaultSampleRate"])
    stream = audio.open(format=pyaudio.paInt16, channels=1, rate=rate, input=True, input_device_index=index, frames_per_buffer=1024)
    try:
        energies = [stt._energy(stream.read(1024, exception_on_overflow=False)) for _ in range(max(1, int(seconds * rate / 1024)))]
    finally:
        stream.close()
    return float(np.median(energies)), float(np.max(energies))


def _verdict(loudest: float) -> str:
    if loudest < stt._SILENT_ENERGY:
        return "SILENT -- muted, unplugged, or blocked (Windows Settings > Privacy > Microphone)"
    if loudest < _SPEECH_ENERGY:
        return "too quiet -- speak closer, or raise its level in Windows Sound settings > Recording"
    return "hears you"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seconds", type=float, default=3.0, help="how long to record from each microphone")
    args = parser.parse_args()

    audio = pyaudio.PyAudio()
    try:
        mics = _inputs(audio)
        if not mics:
            print("No microphones found at all.")
            return 1
        print("Microphones:")
        for index, name, is_default in mics:
            print(f"  [{index}] {name}{'   <- Windows default' if is_default else ''}")
        print(f"\nFor each one: keep talking normally ('testing one two three...') for {args.seconds:.0f} seconds.\n")
        for index, name, _ in mics:
            input(f"Press Enter, then talk -- [{index}] {name}")
            try:
                typical, loudest = _levels(audio, index, args.seconds)
            except OSError as exc:
                print(f"     couldn't open it ({exc})\n")
                continue
            print(f"     loudest {loudest:7.1f}  typical {typical:7.1f}  ->  {_verdict(loudest)}\n")
    finally:
        audio.terminate()

    print(f"Nikki listens on: {stt.microphone_name()!r}"
          + (" (set by NIKKI_MIC)" if stt.MIC_DEVICE else " (Windows default -- set NIKKI_MIC in .env to change it)"))
    input("\nRecognition test: press Enter, stay quiet for a moment while it measures the room...")
    stt.calibrate()
    print("Now say a short sentence.")
    text = stt.listen(phrase_time_limit=6, timeout=8)
    explanations = {
        "heard": f"Heard: {text!r}",
        "silence": "Heard nothing -- this microphone didn't pick up your voice at all.",
        "unclear": "Heard a voice but couldn't make out the words -- try speaking closer or more clearly.",
        "network": "Couldn't reach Google's speech service -- check the internet connection.",
        "no_mic": "Couldn't open the microphone.",
    }
    print(explanations.get(stt.last_status, f"Result: {stt.last_status}"))
    return 0 if stt.last_status == "heard" else 1


if __name__ == "__main__":
    sys.exit(main())
