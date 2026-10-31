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
atexit.register(shutil.rmtree, _TEST_DATA_DIR, ignore_errors=True)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_real_voice(monkeypatch):
    """No test may load the voice model or speak aloud: tts.say takes its
    no-model path (still sets last_said and notifies said-listeners, so
    speech-recording tests keep working). Tests of the playback worker
    drive tts._worker directly with their own mocks."""
    from nikki.interaction import tts

    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled in tests", raising=False)
    monkeypatch.setattr(tts, "last_said", tts.last_said)
    # An interrupt in one test (stop_speaking) must not silence the next.
    tts.clear_interrupt()
    yield
    tts.clear_interrupt()


@pytest.fixture(autouse=True)
def _no_ai_tool_planner(monkeypatch):
    """Tests that force llm.available() exercise the plain conversational
    path; the tool planner would otherwise make real HTTP calls first.
    Planner tests opt back in by setting commands.AI_TOOLS."""
    from nikki.automation import commands

    monkeypatch.setattr(commands, "AI_TOOLS", False)
