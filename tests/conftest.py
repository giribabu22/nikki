"""Suite-wide isolation from the real data/ directory.

Every store (history, needs, user controls, habits, reminders, ...) binds
its file path from nikki.core.config.DATA_DIR at import time, so the
override has to be in the environment before any nikki module is imported
-- which is why this lives at conftest import time rather than in a
fixture. Without it, tests that drive commands.handle() or construct the
real stores append test phrases to the user's history and overwrite their
saved preferences.
"""
import atexit
import os
import shutil
import tempfile

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="nikki-test-data-")
os.environ["NIKKI_DATA_DIR"] = _TEST_DATA_DIR
# Speech recognition would otherwise load (on a first run, download) the local
# model the moment a test touches stt. Tests use the Google path, which they
# stub, unless they install a fake model themselves.
os.environ["NIKKI_STT_BACKEND"] = "google"
# The embedding model is a ~10 s load that swaps a process-wide embedder; the
# tests that want it install it themselves.
os.environ["NIKKI_EMBED_MODEL"] = "off"
atexit.register(shutil.rmtree, _TEST_DATA_DIR, ignore_errors=True)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _mediapipe_counts_as_installed(monkeypatch):
    """mediapipe is an optional extra; the camera tests drive fake trackers,
    so whether the real package is installed on this machine mustn't decide
    whether they run. Tests of the missing-package path patch it back."""
    from nikki.perception import gestures

    monkeypatch.setattr(gestures, "mediapipe_installed", lambda: True)


@pytest.fixture(autouse=True)
def _no_real_voice(monkeypatch):
    """No test may load the voice model or speak aloud: tts.say takes its
    no-model path (still sets last_said and notifies said-listeners, so
    speech-recording tests keep working). Tests of the playback worker
    drive tts._worker directly with their own mocks."""
    from nikki.interaction import tts

    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_LIGHT_VOICE", False)  # nor Windows' built-in voice
    monkeypatch.setattr(tts, "_KOKORO_VOICE", False)  # nor Kokoro (or its first-run download)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled in tests", raising=False)
    monkeypatch.setattr(tts, "last_said", tts.last_said)
    # An interrupt in one test (stop_speaking) must not silence the next.
    tts.clear_interrupt()
    yield
    tts.clear_interrupt()


# nikki.core.config runs load_dotenv() at import, so without this every test
# inherits the user's real .env -- and any test that didn't stub the model
# sent its prompts to their real LLM provider, with their key.
_LLM_ENV = (
    "NIKKI_LLM_API_KEY", "NIKKI_LLM_BASE_URL", "NIKKI_LLM_MODEL", "NIKKI_LLM_ALLOW_HTTP",
    "NIKKI_LLM_BACKEND", "NIKKI_LOCAL_LLM_MODEL", "NIKKI_LOCAL_LLM_DEVICE", "NIKKI_LOCAL_LLM_PORT",
)


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """No test reaches a real server: the AI starts unconfigured (a test
    that wants it sets a fake key), and a real HTTP request fails like a
    dropped connection -- then fails the test, so a new leak is caught
    rather than silently degrading to an offline fallback. Tests that fake
    requests.post/get themselves are unaffected; their fake sits above this."""
    import requests

    for name in _LLM_ENV:
        monkeypatch.delenv(name, raising=False)
    attempts = []

    def _blocked(self, method, url, *args, **kwargs):
        attempts.append(f"{method} {url}")
        raise requests.ConnectionError(f"tests are offline: {method} {url}")

    monkeypatch.setattr(requests.Session, "request", _blocked)
    yield
    assert not attempts, f"test made real HTTP requests: {attempts}"


@pytest.fixture(autouse=True)
def _no_ai_tool_planner(monkeypatch):
    """Tests that force llm.available() exercise the plain conversational
    path; the tool planner would otherwise make real HTTP calls first.
    Planner tests opt back in by setting commands.AI_TOOLS."""
    from nikki.automation import commands

    monkeypatch.setattr(commands, "AI_TOOLS", False)


@pytest.fixture(autouse=True)
def _clean_session_watch(monkeypatch):
    from nikki.companion import session_watch

    # The real event log would leak this machine's last wake into tests.
    monkeypatch.setattr(session_watch, "os_last_unlock_time", lambda: None)
    # Never turn the real system's other apps down during a test listen.
    from nikki.interaction import audio_duck

    monkeypatch.setattr(audio_duck, "enabled", lambda: False)
    session_watch.reset_screen_session_for_tests()
    try:
        session_watch.SCREEN_SESSION_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    yield
    session_watch.reset_screen_session_for_tests()
    try:
        session_watch.SCREEN_SESSION_FILE.unlink(missing_ok=True)
    except Exception:
        pass



@pytest.fixture(autouse=True)
def _no_real_input_idle(monkeypatch):
    """Nikki holds unprompted remarks while you're typing
    (session_watch.idle_seconds, read by ui_speech/ui_agenda) -- tests must
    not depend on whether someone is moving the real mouse while they run.
    None = unknown, which never holds anything; tests that exercise the
    typing pause pass input_quiet_s / patch it themselves."""
    from nikki.companion import session_watch

    monkeypatch.setattr(session_watch, "idle_seconds", lambda: None)


@pytest.fixture(autouse=True)
def _never_lock_the_screen(monkeypatch):
    """No test may lock the PC, whatever path it takes to the lock intent."""
    from nikki.interaction import system_control

    monkeypatch.setattr(system_control, "lock_screen", lambda *a, **k: None)
