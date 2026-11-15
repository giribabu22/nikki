"""Tests for Phase 3 Track 1: PyInstaller/MSIX packaging validation, frozen
paths, GUI Model Downloader, Auto-Updater, and Opt-In Crash Reporter."""
import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from nikki.automation import commands
from nikki.core import config, crash_reporter, updater, version
from nikki.core.bus import EventBus
from nikki.core.model_downloader import ModelDownloader, ModelSpec
from nikki.core.state import NikkiState
from nikki.interaction import tts


def _disable_tts(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()
    orig_notify = tts._notify_said

    def fake_say(text, mood=None, traits=None, body=None, priority=None, intensity=None, **kw):
        if not text:
            return None
        tts.last_said = text
        spoken.append(text)
        orig_notify(text, mood, priority)
        return None

    monkeypatch.setattr(tts, "say", fake_say)
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: fake_say(text, mood=emotion, **kw))
    return spoken


# -- Packaging validation & frozen path resolution ---------------------------


def test_packaging_spec_and_msix_manifest_validate():
    from scripts.build_package import main as pkg_main, validate_packaging_files

    assert validate_packaging_files() == []
    assert pkg_main(["--format", "check"]) == 0


def test_frozen_bundle_and_writable_roots(tmp_path, monkeypatch):
    meipass = tmp_path / "meipass"
    local_app = tmp_path / "LocalAppData"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))

    assert config.is_frozen() is True
    assert config.bundle_root() == meipass
    assert config.writable_root() == local_app / "Nikki"

    # Fallback to _internal when _MEIPASS is absent
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    fake_exe = tmp_path / "app" / "Nikki.exe"
    internal_dir = tmp_path / "app" / "_internal"
    internal_dir.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    assert config.bundle_root() == internal_dir


# -- GUI Model Downloader ----------------------------------------------------


def test_model_downloader_tracks_progress_failures_and_persistence(tmp_path):
    state_file = tmp_path / "models_ready.json"
    specs = (
        ModelSpec("stt", "Speech", "Offline STT", 150, required=True),
        ModelSpec("tts", "Voice", "Local TTS", 650, required=True),
    )
    attempts = {"tts": 0}

    def ok_stt(cb):
        cb(50, "Halfway")
        cb(100, "Done")

    def flaky_tts(cb):
        attempts["tts"] += 1
        if attempts["tts"] == 1:
            raise RuntimeError("network hiccup")
        cb(100, "Done")

    events = []
    dl = ModelDownloader(specs=specs, fetchers={"stt": ok_stt, "tts": flaky_tts}, state_path=state_file)
    assert dl.all_ready() is False

    assert dl.download_all(on_progress=lambda k, s, p, m: events.append((k, s, p))) is False
    assert dl.statuses["stt"]["status"] == "ready"
    assert dl.statuses["tts"]["status"] == "error"
    assert dl.all_ready() is False

    # Retry succeeds and persists ready state across instances.
    assert dl.download_all() is True
    assert dl.all_ready() is True
    reloaded = ModelDownloader(specs=specs, fetchers={"stt": ok_stt, "tts": flaky_tts}, state_path=state_file)
    assert reloaded.all_ready() is True
    assert any(e[0] == "stt" and e[2] == 50 for e in events)


def test_download_models_intent_opens_gui_downloader(monkeypatch):
    spoken = _disable_tts(monkeypatch)
    bus = EventBus()
    opened = []
    bus.subscribe("open_model_downloader", lambda **_k: opened.append(True))
    state = NikkiState()
    state.bus = bus

    commands.handle("download models", browser=None, state=state)
    assert opened == [True]
    assert "downloader" in spoken[-1].lower()


# -- Auto-Updater ------------------------------------------------------------


def test_version_comparison_and_update_check(tmp_path, monkeypatch):
    assert version.is_newer("0.4.0", "0.3.0") is True
    assert version.is_newer("v0.3.1", "0.3.0") is True
    assert version.is_newer("0.3.0", "0.3.0") is False
    assert version.is_newer("0.2.9", "0.3.0") is False

    monkeypatch.setattr(updater, "UPDATER_STATE_FILE", tmp_path / "updater.json")
    assert updater.check_for_update("") is None

    monkeypatch.setattr(
        updater.requests,
        "get",
        lambda url, timeout=5.0: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"version": "0.4.0", "url": "https://example.com/NikkiSetup.exe", "sha256": "abc", "notes": "Faster startup"},
        ),
    )
    info = updater.check_for_update("https://example.com/update.json", current_version="0.3.0")
    assert info is not None
    assert info.version == "0.4.0"
    assert info.notes == "Faster startup"


def test_download_update_verifies_sha256_and_requires_https(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "UPDATER_STATE_FILE", tmp_path / "updater.json")
    payload = b"nikki-installer-bytes"
    good_sha = hashlib.sha256(payload).hexdigest()

    with pytest.raises(ValueError, match="https://"):
        updater.download_update(updater.UpdateInfo("0.4.0", "http://insecure.example/x.exe"), tmp_path)

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size=65536):
            yield payload

    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: _Resp())

    with pytest.raises(ValueError, match="Checksum mismatch"):
        updater.download_update(updater.UpdateInfo("0.4.0", "https://example.com/NikkiSetup.exe", sha256="0" * 64), tmp_path)
    assert not (tmp_path / "NikkiSetup.exe").exists()

    dest = updater.download_update(
        updater.UpdateInfo("0.4.0", "https://example.com/NikkiSetup.exe", sha256=good_sha),
        tmp_path,
    )
    assert dest.read_bytes() == payload
    assert updater.pending_installer(tmp_path / "updater.json") == dest


def test_check_for_updates_intent_speaks_status(tmp_path, monkeypatch):
    spoken = _disable_tts(monkeypatch)
    monkeypatch.setattr(updater, "UPDATE_URL", "")
    state = NikkiState()
    commands.handle("check for updates", browser=None, state=state)
    assert version.APP_VERSION in spoken[-1]


# -- Opt-In Crash Reporting --------------------------------------------------


def test_crash_reporter_scrubs_secrets_and_respects_opt_in(tmp_path, monkeypatch):
    posted = []
    monkeypatch.setattr(
        crash_reporter.requests,
        "post",
        lambda url, json=None, timeout=5: posted.append((url, json)),
    )

    rep = crash_reporter.CrashReporter(prefs_path=tmp_path / "prefs.json", crash_dir=tmp_path / "crashes")
    assert rep.opt_in is False

    try:
        raise RuntimeError(r"Failed opening C:\Users\alice\secret with sk-secret1234567890")
    except RuntimeError as exc:
        report_path = rep.capture(type(exc), exc, exc.__traceback__, endpoint="https://errors.example.com/crash")

    # Saved locally, scrubbed, and NOT uploaded while opt_in=False.
    assert posted == []
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert "alice" not in saved["exc_message"]
    assert "sk-secret1234567890" not in saved["exc_message"]
    assert "<user>" in saved["exc_message"]
    assert "<redacted>" in saved["exc_message"]

    # When opted in, scrubbed payload is posted to https:// endpoint.
    assert rep.set_opt_in(True) is True
    try:
        raise ValueError("Bearer my-token-xyz failed")
    except ValueError as exc:
        rep.capture(type(exc), exc, exc.__traceback__, endpoint="https://errors.example.com/crash")

    assert len(posted) == 1
    assert "<redacted>" in posted[0][1]["exc_message"]
    assert len(rep.recent_reports()) == 2
    assert rep.clear_reports() == 2
