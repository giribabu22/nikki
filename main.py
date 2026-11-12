"""Entry point. Launches the floating tap-to-talk bubble (nikki/ui.py) --
Nikki's only interface now. The earlier always-listening console loop is
gone: that design polled the microphone in a loop forever, which is why the
mic-in-use indicator used to flicker on/off every few seconds. Tap-to-talk
means the mic only opens for the few seconds after you click the bubble.
"""
from __future__ import annotations

import os

# Suppress Qt's benign Windows DPI context warning when Win32/OpenCV initialized first
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")

from nikki.ai import local_brain
from nikki.core import crash_reporter, keystore, single_instance
from nikki.interaction import face_auth, stt, tts
from nikki.core.config import AUTH_REQUIRED
from nikki.ui.bubble import run


def main() -> None:
    single_instance.acquire_or_exit()
    crash_reporter.get_reporter().install()
    keystore.migrate_env_key()  # a plaintext key in .env moves to the encrypted store
    keystore.load_into_environ()
    # First, so the model loads (a few seconds, in its own process) while
    # face auth and the UI come up. A no-op unless NIKKI_LLM_BACKEND=local.
    local_brain.start()

    if AUTH_REQUIRED:
        stt.calibrate()  # before the passphrase fallback's listen -- see stt.calibrate
        tts.say("Let me see who's there.")
        name = face_auth.identify_or_passphrase(stt.listen)
        if not name:
            tts.say("I couldn't recognize you, and no passphrase matched. Shutting down.")
            return
        tts.say(f"Hello, {name}! Good to see you.")
    run()


if __name__ == "__main__":
    main()
