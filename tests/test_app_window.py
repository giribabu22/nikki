"""Tests for NikkiAppWindow and control center integration."""
from __future__ import annotations

import os
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from nikki.core.bus import EventBus
from nikki.perception import camera
from nikki.ui.ui_app_window import NikkiAppWindow


def _get_app():
    return QApplication.instance() or QApplication([])


def test_camera_list_available_cameras():
    cams = camera.list_available_cameras(max_index=1)
    assert isinstance(cams, list)


def test_app_window_instantiation():
    _app = _get_app()
    bus = EventBus()
    worker_mock = MagicMock()
    worker_mock.bus = bus
    worker_mock.state.appearance.avatar_3d_model = "girl"
    worker_mock.state.appearance.skin_name = "original"
    worker_mock.state.appearance.size_scale = 1.0
    worker_mock.state.muted = False
    worker_mock.state.gestures.running = False
    worker_mock.conversation_mode = True

    win = NikkiAppWindow(worker=worker_mock)
    assert win is not None
    assert win.tabs.count() == 13
    assert [win.tabs.tabText(i) for i in range(9, 13)] == ["Today", "Interview", "Gold", "History"]
    assert "Home" in win.tabs.tabText(5)
    assert "Tasks" in win.tabs.tabText(6)
    assert win.tabs.currentIndex() == 5
    assert "Chat" in win.tabs.tabText(0)
    assert "Devices" in win.tabs.tabText(1)
    assert "AI Brain" in win.tabs.tabText(2)
    assert "Settings" in win.tabs.tabText(3)
    assert "Help" in win.tabs.tabText(4)
    assert all("&" not in win.tabs.tabText(i).replace("&&", "") for i in range(win.tabs.count()))
    win.close()


def test_app_window_avatar_visibility_toggle():
    _app = _get_app()
    bubble_mock = MagicMock()
    bubble_mock.isVisible.return_value = True
    win = NikkiAppWindow.get_instance(bubble=bubble_mock)
    win._toggle_avatar_visibility()
    bubble_mock.set_avatar_visible.assert_called_with(False)
    win.close()


def test_app_window_llm_config(monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    _app = _get_app()
    win = NikkiAppWindow()
    win.tabs.setCurrentIndex(2)
    win._llm_provider_combo.setCurrentIndex(0)
    assert "11434" in win._llm_url_input.text()
    assert "llama" in win._llm_model_input.text().lower()

    win._llm_provider_combo.setCurrentIndex(1)
    assert "1234" in win._llm_url_input.text()

    win._llm_provider_combo.setCurrentIndex(2)
    assert "googleapis" in win._llm_url_input.text()

    win._llm_provider_combo.setCurrentIndex(0)
    win._llm_model_input.setText("qwen2.5:7b")
    win._on_save_llm_config()
    assert os.environ.get("NIKKI_LLM_MODEL") == "qwen2.5:7b"
    assert "11434" in os.environ.get("NIKKI_LLM_BASE_URL", "")
    win.close()


def test_app_window_keeps_the_api_key_when_the_encrypted_store_is_missing(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox

    from nikki.core import keystore
    from nikki.core.env_file import read_env

    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    for name in ("NIKKI_LLM_API_KEY", "NIKKI_LLM_BASE_URL", "NIKKI_LLM_MODEL", "NIKKI_LLM_BACKEND", "NIKKI_RESPONSE_LENGTH"):
        monkeypatch.setenv(name, "")
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    monkeypatch.setattr(keystore, "ENV_PATH", env)
    _app = _get_app()
    win = NikkiAppWindow()
    win.tabs.setCurrentIndex(2)
    win._api_key_input.setText("test-key-1")

    monkeypatch.setattr(keystore, "set_secret", lambda *a, **k: True)
    win._on_save_llm_config()
    assert not read_env(env).get("NIKKI_LLM_API_KEY")

    monkeypatch.setattr(keystore, "set_secret", lambda *a, **k: False)
    win._on_save_llm_config()
    assert read_env(env).get("NIKKI_LLM_API_KEY") == "test-key-1"
    win.close()


def test_app_window_mic_signals_and_meter():
    _app = _get_app()
    win = NikkiAppWindow()
    win.tabs.setCurrentIndex(1)
    assert win._tab_level_meter is not None
    assert win._mic_level_timer.isActive()

    win._test_mic_btn.setEnabled(False)
    win.mic_test_finished.emit("✓ Success! Heard: \"hello\"")
    _app.processEvents()
    assert "Success" in win._test_mic_result.text()
    assert win._test_mic_btn.isEnabled()

    win.tabs.setCurrentIndex(0)
    assert not win._mic_level_timer.isActive()
    win.close()


def test_app_window_model_hub_signals(monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    _app = _get_app()
    win = NikkiAppWindow()
    win.tabs.setCurrentIndex(2)
    win._check_all_model_statuses()
    assert win._tts_status_lbl.text() != ""
    assert win._stt_status_lbl.text() != ""

    win.tts_progress_updated.emit(45, "Downloading weights...")
    _app.processEvents()
    assert win._tts_progress.value() == 45
    assert "Downloading" in win._tts_status_lbl.text()

    win.tts_finished.emit(True, "Voice synthesis ready!")
    _app.processEvents()
    assert not win._tts_progress.isVisible()
    assert win._tts_download_btn.isEnabled()

    win.stt_progress_updated.emit(60, "Loading speech model...")
    _app.processEvents()
    assert win._stt_progress.value() == 60

    win.stt_finished.emit(True, "Speech model loaded successfully!")
    _app.processEvents()
    assert not win._stt_progress.isVisible()
    assert win._stt_download_btn.isEnabled()

    win.ollama_status_checked.emit(True, "● Ollama is Running & Healthy (1 model(s) installed)", ["llama3.2:3b"])
    _app.processEvents()
    assert "Running" in win._ollama_status_lbl.text()
    assert not win._start_ollama_btn.isEnabled()

    win._ollama_dl_progress.setVisible(True)
    win.ollama_pull_progress.emit(75, "downloading layers: 75%")
    _app.processEvents()
    assert win._ollama_dl_progress.value() == 75

    win.ollama_pull_finished.emit(True, "llama3.2:3b: Model ready")
    _app.processEvents()
    assert not win._ollama_dl_progress.isVisible()

    win.close()


def test_quick_download_starts_ollama_off_the_ui_thread(monkeypatch):
    import threading
    import time

    from PySide6.QtWidgets import QMessageBox

    from nikki.ui import ui_app_window

    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args[2]))
    app = _get_app()
    win = NikkiAppWindow()
    win.tabs.setCurrentIndex(2)
    ui_thread = threading.get_ident()
    started_on = []

    def fake_start(*_a, **_k):
        started_on.append(threading.get_ident())
        return False, "not installed"

    monkeypatch.setattr(ui_app_window.ollama_manager, "is_running", lambda *a, **k: False)
    monkeypatch.setattr(ui_app_window.ollama_manager, "start_ollama", fake_start)
    win._on_quick_download_model("llama3.2:3b")
    assert not win._btn_dl_llama.isEnabled()
    deadline = time.monotonic() + 5
    while not warnings and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert started_on and started_on[0] != ui_thread
    assert "Ollama isn't running" in warnings[0]
    assert win._btn_dl_llama.isEnabled()


def test_ollama_manager():
    from nikki.ai import ollama_manager
    assert len(ollama_manager.RECOMMENDED_MODELS) >= 3
    exe = ollama_manager.find_ollama_executable()
    assert exe is None or hasattr(exe, "is_file")
    assert not ollama_manager.is_running()
    rec = ollama_manager.get_hardware_recommendation()
    assert "recommended_tag" in rec
    assert "title" in rec


def test_system_doctor_and_wizard():
    from nikki.ui.ui_app_window import SystemDoctorDialog
    _app = _get_app()
    doc = SystemDoctorDialog()
    assert doc is not None
    doc.scan_finished.emit({
        "mic": (True, "Ready"),
        "voice": (True, "Ready"),
        "stt": (True, "Ready"),
        "brain": (True, "Online"),
        "cam": (True, "Ready"),
        "pc": (True, "16GB RAM"),
    })
    _app.processEvents()
    assert "green" in doc._status_summary.text()
    doc.close()

    from nikki.ui.ui_onboarding import OnboardingWizard
    wiz = OnboardingWizard(ask=lambda *_a: False)
    assert wiz._stack.count() == len(OnboardingWizard.PAGE_TITLES)
    wiz.deleteLater()


def test_app_window_mute_sync_and_companion_status(monkeypatch):
    from datetime import datetime, timedelta
    from nikki.core import settings

    app = _get_app()
    bus = EventBus()
    worker_mock = MagicMock()
    worker_mock.bus = bus
    worker_mock.state.appearance.avatar_3d_model = "girl"
    worker_mock.state.appearance.skin_name = "original"
    worker_mock.state.appearance.size_scale = 1.0
    worker_mock.state.muted = False
    worker_mock.state.muted_by_meeting = True
    worker_mock.state.focus_until = datetime.now() + timedelta(minutes=10)
    worker_mock.state.mood = "curious"
    worker_mock.state.gestures.running = False
    worker_mock.conversation_mode = True

    win = NikkiAppWindow(worker=worker_mock)
    win.tabs.setCurrentIndex(0)
    assert "Curious" in win._companion_mood_lbl.text()

    win._mute_chk.setChecked(True)
    app.processEvents()
    assert worker_mock.state.muted is True
    assert worker_mock.state.focus_until is None
    assert "Muted" in win._companion_mood_lbl.text()

    worker_mock.state.muted = False
    bus.publish("mute_changed", muted=False)
    app.processEvents()
    assert win._mute_chk.isChecked() is False

    worker_mock.state.mood = "happy"
    bus.publish("emotion_update")
    bus.publish("state_changed", status="listening")
    app.processEvents()
    assert "Happy" in win._companion_mood_lbl.text()
    assert "Listening" in win._companion_mood_lbl.text()

    saved = []
    monkeypatch.setattr(settings, "save", lambda k, v: saved.append((k, v)))
    win.tabs.setCurrentIndex(3)
    win._thinking_sounds_chk.setChecked(not win._thinking_sounds_chk.isChecked())
    assert saved and saved[-1][0] == "NIKKI_THINKING_SOUNDS"
    win.close()



