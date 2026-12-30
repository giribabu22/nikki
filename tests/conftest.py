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
os.environ["NIKKI_STT_BACKEND"] = "google"
os.environ["NIKKI_STT_LANGUAGE"] = "en"
os.environ["NIKKI_STT_DEVICE"] = "cpu"
os.environ["NIKKI_EMBED_MODEL"] = "off"
os.environ["NIKKI_LLM_PROVIDER"] = ""
atexit.register(shutil.rmtree, _TEST_DATA_DIR, ignore_errors=True)

import sys
from pathlib import Path

WINDOWS_ONLY = Path(__file__).with_name("windows_only.txt")


def windows_only_tests() -> list[str]:
    if not WINDOWS_ONLY.is_file():
        return []
    return [line.strip() for line in WINDOWS_ONLY.read_text(encoding="utf-8").splitlines() if line.strip()]


collect_ignore = [] if sys.platform == "win32" else windows_only_tests()


import pytest


@pytest.fixture(autouse=True)
def _no_real_env_file(monkeypatch, tmp_path):
    from nikki.core import keystore

    monkeypatch.setattr(keystore, "ENV_PATH", tmp_path / ".env")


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
    monkeypatch.setattr(tts, "_LIGHT_VOICE", False)
    monkeypatch.setattr(tts, "_KOKORO_VOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled in tests", raising=False)
    monkeypatch.setattr(tts, "last_said", tts.last_said)
    tts.clear_interrupt()
    yield
    tts.clear_interrupt()


@pytest.fixture(autouse=True)
def _no_real_microphone(monkeypatch):
    """No test may open the real microphone: opening sr.Microphone or a
    sounddevice input stream raises OSError, the no-device path every
    listener already handles. Mic tests install their own fakes on top."""
    import sounddevice
    import speech_recognition as sr

    def _no_mic(*args, **kwargs):
        raise OSError("no microphone in tests")

    monkeypatch.setattr(sr.Microphone, "__enter__", _no_mic)
    monkeypatch.setattr(sounddevice, "InputStream", _no_mic)


_LLM_ENV = (
    "NIKKI_LLM_API_KEY", "NIKKI_LLM_BASE_URL", "NIKKI_LLM_MODEL", "NIKKI_LLM_ALLOW_HTTP",
    "NIKKI_LLM_BACKEND", "NIKKI_LOCAL_LLM_MODEL", "NIKKI_LOCAL_LLM_DEVICE", "NIKKI_LOCAL_LLM_PORT",
)
_RUNTIME_SETTINGS_ENV = (
    "NIKKI_OWNER_NAME",
    "NIKKI_HOME_LOCATION",
    "NIKKI_MIC",
    "NIKKI_AMBIENT_SPEECH_GAP_S",
    "NIKKI_APP_AWARENESS",
    "NIKKI_PASSIVE_MEMORY",
    "NIKKI_DUCK_WHILE_LISTENING",
)


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """No test reaches a real server: the AI starts unconfigured (a test
    that wants it sets a fake key), and a real HTTP request fails like a
    dropped connection -- then fails the test, so a new leak is caught
    rather than silently degrading to an offline fallback. Tests that fake
    requests.post/get themselves are unaffected; their fake sits above this."""
    import os
    import requests

    for name in _LLM_ENV + ("NIKKI_ACTIVITY_INSIGHTS",):
        monkeypatch.delenv(name, raising=False)
    saved_runtime = {name: os.environ.get(name) for name in _RUNTIME_SETTINGS_ENV}
    for name in _RUNTIME_SETTINGS_ENV:
        os.environ.pop(name, None)
    attempts = []

    def _blocked(self, method, url, *args, **kwargs):
        attempts.append(f"{method} {url}")
        raise requests.ConnectionError(f"tests are offline: {method} {url}")

    monkeypatch.setattr(requests.Session, "request", _blocked)
    try:
        yield
    finally:
        for name, prev in saved_runtime.items():
            if prev is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = prev
    assert not attempts, f"test made real HTTP requests: {attempts}"


@pytest.fixture(autouse=True)
def _no_ai_tool_planner(monkeypatch):
    """Tests that force llm.available() exercise the plain conversational
    path; the tool planner would otherwise make real HTTP calls first.
    Planner tests opt back in by setting commands.AI_TOOLS."""
    from nikki.automation import commands

    monkeypatch.setattr(commands, "AI_TOOLS", False)


@pytest.fixture(autouse=True)
def _no_ai_first_router(monkeypatch):
    monkeypatch.setenv("NIKKI_AI_FIRST", "false")
    monkeypatch.setenv("NIKKI_ACTION_CHECKS", "false")
    monkeypatch.delenv("NIKKI_ROUTER_MODEL", raising=False)


@pytest.fixture(autouse=True)
def _clean_session_watch(monkeypatch):
    from nikki.companion import session_watch

    monkeypatch.setattr(session_watch, "os_last_unlock_time", lambda: None)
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
def _no_real_foreground_window(monkeypatch):
    if "1" in (os.getenv("NIKKI_UI_LIVE_TESTS"), os.getenv("NIKKI_LIVE_E2E")):
        return
    from nikki.agent import window_guard

    monkeypatch.setattr(window_guard, "foreground_window", lambda: None)


@pytest.fixture(autouse=True)
def _no_real_desktop_engine(monkeypatch, tmp_path):
    """No test may start the real Rust engine, which moves the real mouse
    and types into real windows: it counts as not installed, and tests
    install their own stand-in with drivers.set_driver."""
    if "1" in (os.getenv("NIKKI_UI_LIVE_TESTS"), os.getenv("NIKKI_LIVE_E2E")):
        yield
        return
    from nikki.agent import drivers

    monkeypatch.setenv("NIKKI_CTL_PATH", str(tmp_path / "no-nikki-ctl.exe"))
    drivers.set_driver(None)
    yield
    drivers.set_driver(None)


class FakeEngine:
    """Stands in for the Rust engine: records each call and answers from `result`,
    or raises what `fail` holds for it."""
    name = "rust"
    platform = "Windows"
    available = True

    def __init__(self):
        from types import SimpleNamespace

        self.calls, self.result, self.fail = [], {}, {}
        self.client = SimpleNamespace(restart_epoch=0)

    def __getattr__(self, op):
        if op.startswith("_"):
            raise AttributeError(op)

        def run(*args, **kwargs):
            self.calls.append((op, args, kwargs))
            if op in self.fail:
                raise self.fail[op]
            given = self.result.get(op, {})
            return {"sent": True, "verified": True, **given} if isinstance(given, dict) else given

        return run


@pytest.fixture
def engine(_no_real_desktop_engine):
    from nikki.agent import drivers

    fake = FakeEngine()
    drivers.set_driver(fake)
    return fake


@pytest.fixture(autouse=True)
def _never_lock_the_screen(monkeypatch):
    """No test may lock the PC, whatever path it takes to the lock intent."""
    from nikki.interaction import system_control

    monkeypatch.setattr(system_control, "lock_screen", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _cleanup_qt_windows():
    """Stop timers and tear down NikkiAppWindow singletons between tests so
    multi-file Qt suites never crash during Windows PySide6 teardown."""
    yield
    app_mod = sys.modules.get("nikki.ui.ui_app_window")
    if app_mod is not None:
        cls = getattr(app_mod, "NikkiAppWindow", None)
        if cls is not None:
            cls._instance = None
    qt_mod = sys.modules.get("PySide6.QtWidgets")
    if qt_mod is not None:
        qapp_cls = getattr(qt_mod, "QApplication", None)
        app = qapp_cls.instance() if qapp_cls is not None else None
        if app is not None and hasattr(app, "topLevelWidgets"):
            from PySide6.QtCore import QTimer

            for widget in list(app.topLevelWidgets()):
                if not hasattr(widget, "findChildren"):
                    continue
                try:
                    timers = widget.findChildren(QTimer)
                except (AttributeError, RuntimeError):
                    timers = []
                for timer in timers:
                    try:
                        timer.stop()
                    except (AttributeError, RuntimeError):
                        pass
                try:
                    widget.close()
                    widget.deleteLater()
                except (AttributeError, RuntimeError):
                    pass
            try:
                app.processEvents()
            except RuntimeError:
                pass


@pytest.fixture
def web_task_permission(monkeypatch):
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "_cache", {**permissions.get_all_permissions(), "browser_agent": True})
    monkeypatch.setattr(permissions, "_cache_path", permissions.PERMISSIONS_FILE)
    monkeypatch.setattr(permissions, "_cache_sig", permissions._file_sig(permissions.PERMISSIONS_FILE))


@pytest.fixture
def camera_permission(monkeypatch):
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "_cache", {**permissions.get_all_permissions(), "camera_access": True})
    monkeypatch.setattr(permissions, "_cache_path", permissions.PERMISSIONS_FILE)
    monkeypatch.setattr(permissions, "_cache_sig", permissions._file_sig(permissions.PERMISSIONS_FILE))


@pytest.fixture
def network_lookup_permission(monkeypatch):
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "_cache", {**permissions.get_all_permissions(), "network_lookup": True})
    monkeypatch.setattr(permissions, "_cache_path", permissions.PERMISSIONS_FILE)
    monkeypatch.setattr(permissions, "_cache_sig", permissions._file_sig(permissions.PERMISSIONS_FILE))


@pytest.fixture
def reviewed_intents(monkeypatch):
    from nikki.agent import tool_registry

    def review(*names, permission="none"):
        for name in names:
            monkeypatch.setitem(tool_registry._INTENT_PERMISSIONS, name, permission)

    return review


@pytest.fixture(autouse=True)
def _no_offline_speech_model(monkeypatch):
    """Whether this machine has a speech model downloaded mustn't decide
    what a test sees when the internet is "down"."""
    from nikki.interaction import speech_model

    monkeypatch.setattr(speech_model, "local_path", lambda name=None: None)
