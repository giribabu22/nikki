"""Entry point. Launches the floating tap-to-talk bubble (nikki/ui.py) --
Nikki's only interface now. The earlier always-listening console loop is
gone: that design polled the microphone in a loop forever, which is why the
mic-in-use indicator used to flicker on/off every few seconds. Tap-to-talk
means the mic only opens for the few seconds after you click the bubble.
"""
from __future__ import annotations

import os
import sys

def _reexec_venv_if_needed() -> None:
    """Hand over to the project's .venv when started with another Python.
    Compares paths only: the old check imported torch here, which cost ~2.5 s
    on the main thread before any window could appear."""
    if getattr(sys, "frozen", False):
        return
    base_dir = os.path.dirname(os.path.abspath(__file__))
    venv_dir = os.path.join(base_dir, ".venv")
    venv_py = os.path.join(venv_dir, "Scripts", "python.exe")
    if not os.path.isfile(venv_py) or os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(venv_dir):
        return
    import subprocess
    sys.exit(subprocess.call([venv_py] + sys.argv))

_reexec_venv_if_needed()

# Ensure venv site-packages precedes root directory in sys.path to avoid root collision
_base_dir = os.path.dirname(os.path.abspath(__file__))
_site_packages = os.path.join(_base_dir, ".venv", "Lib", "site-packages")
if os.path.isdir(_site_packages):
    if _site_packages in sys.path:
        sys.path.remove(_site_packages)
    sys.path.insert(0, _site_packages)
if "" in sys.path:
    sys.path.remove("")
    sys.path.append("")
if _base_dir in sys.path:
    sys.path.remove(_base_dir)
    sys.path.append(_base_dir)

# Suppress Qt's benign Windows DPI context warning when Win32/OpenCV initialized first
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")

try:
    from PySide6.QtGui import QSurfaceFormat
    _fmt = QSurfaceFormat()
    _fmt.setAlphaBufferSize(8)
    _fmt.setDepthBufferSize(24)
    _fmt.setStencilBufferSize(8)
    QSurfaceFormat.setDefaultFormat(_fmt)
except Exception:
    pass

from nikki.ai import local_brain
from nikki.core import app_log, crash_reporter, keystore, single_instance
from nikki.ui.bubble import run


def main() -> None:
    if "--local-brain-server" in sys.argv or ("-m" in sys.argv and "nikki.ai.local_llm_server" in sys.argv):
        from nikki.ai import local_llm_server
        args = [a for a in sys.argv[1:] if a not in ("--local-brain-server", "-m", "nikki.ai.local_llm_server")]
        sys.exit(local_llm_server.main(args))

    single_instance.acquire_or_exit()
    app_log.setup()
    crash_reporter.get_reporter().install()
    keystore.migrate_env_key()  # a plaintext key in .env moves to the encrypted store
    keystore.load_into_environ()
    # First, so the model loads (a few seconds, in its own process) while
    # face auth and the UI come up. A no-op unless NIKKI_LLM_BACKEND=local.
    local_brain.start()

    # Pre-warm STT (Whisper) and TTS (OmniVoice) in parallel background threads
    # so weights are loaded concurrently while Qt and 3D assets initialize.
    try:
        from nikki.interaction import stt, tts
        stt.preload()
        tts._ensure_worker()
    except Exception:
        pass

    run()


if __name__ == "__main__":
    main()
