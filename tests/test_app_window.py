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
    # Calling list_available_cameras should return a list without crashing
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
    assert win.tabs.count() == 5
    assert "Assistant" in win.tabs.tabText(0)
    assert "Devices" in win.tabs.tabText(1)
    assert "Model Hub" in win.tabs.tabText(2)
    assert "Settings" in win.tabs.tabText(3)
    assert "Guide" in win.tabs.tabText(4)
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
    # Test switching to Ollama preset
    win._llm_provider_combo.setCurrentIndex(0)
    assert "11434" in win._llm_url_input.text()
    assert "llama" in win._llm_model_input.text().lower()

    # Test switching to LM Studio preset
    win._llm_provider_combo.setCurrentIndex(1)
    assert "1234" in win._llm_url_input.text()

    # Test switching to Google Gemini preset
    win._llm_provider_combo.setCurrentIndex(2)
    assert "googleapis" in win._llm_url_input.text()

    # Test saving custom config
    win._llm_provider_combo.setCurrentIndex(0)
    win._llm_model_input.setText("qwen2.5:7b")
    # Call internal save
    win._on_save_llm_config()
    assert os.environ.get("NIKKI_LLM_MODEL") == "qwen2.5:7b"
    assert "11434" in os.environ.get("NIKKI_LLM_BASE_URL", "")
    win.close()


def test_app_window_mic_signals_and_meter():
    _app = _get_app()
    win = NikkiAppWindow()
    # Test tab change to Devices tab (index 1)
    win.tabs.setCurrentIndex(1)
    assert win._tab_level_meter is not None
    assert win._mic_level_timer.isActive()

    # Test mic test signal delivery
    win._test_mic_btn.setEnabled(False)
    win.mic_test_finished.emit("✓ Success! Heard: \"hello\"")
    _app.processEvents()
    assert "Success" in win._test_mic_result.text()
    assert win._test_mic_btn.isEnabled()

    # Test tab change away from Devices tab
    win.tabs.setCurrentIndex(0)
    assert not win._mic_level_timer.isActive()
    win.close()


def test_app_window_model_hub_signals(monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    _app = _get_app()
    win = NikkiAppWindow()
    win._check_all_model_statuses()
    assert win._tts_status_lbl.text() != ""
    assert win._stt_status_lbl.text() != ""

    # Test TTS progress and done signals
    win.tts_progress_updated.emit(45, "Downloading weights...")
    _app.processEvents()
    assert win._tts_progress.value() == 45
    assert "Downloading" in win._tts_status_lbl.text()

    win.tts_finished.emit(True, "Voice synthesis ready!")
    _app.processEvents()
    assert not win._tts_progress.isVisible()
    assert win._tts_download_btn.isEnabled()

    # Test STT progress and done signals
    win.stt_progress_updated.emit(60, "Loading speech model...")
    _app.processEvents()
    assert win._stt_progress.value() == 60

    win.stt_finished.emit(True, "Speech model loaded successfully!")
    _app.processEvents()
    assert not win._stt_progress.isVisible()
    assert win._stt_download_btn.isEnabled()

    # Test Ollama status signal update
    win.ollama_status_checked.emit(True, "● Ollama is Running & Healthy (1 model(s) installed)", ["llama3.2:3b"])
    _app.processEvents()
    assert "Running" in win._ollama_status_lbl.text()
    assert not win._start_ollama_btn.isEnabled()

    # Test Ollama pull progress signals
    win._ollama_dl_progress.setVisible(True)
    win.ollama_pull_progress.emit(75, "downloading layers: 75%")
    _app.processEvents()
    assert win._ollama_dl_progress.value() == 75

    win.ollama_pull_finished.emit(True, "llama3.2:3b: Model ready")
    _app.processEvents()
    assert not win._ollama_dl_progress.isVisible()

    win.close()


def test_ollama_manager():
    from nikki.ai import ollama_manager
    assert len(ollama_manager.RECOMMENDED_MODELS) >= 3
    # Check that find_ollama_executable returns a Path or None without crashing
    exe = ollama_manager.find_ollama_executable()
    assert exe is None or hasattr(exe, "is_file")
    # In offline test environment, is_running is safely False
    assert not ollama_manager.is_running()
    # Test hardware recommendation returns valid dict
    rec = ollama_manager.get_hardware_recommendation()
    assert "recommended_tag" in rec
    assert "title" in rec


def test_system_doctor_and_wizard():
    from nikki.ui.ui_app_window import SystemDoctorDialog, InteractiveSetupWizard
    _app = _get_app()
    doc = SystemDoctorDialog()
    assert doc is not None
    # Test scan results handling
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

    wiz = InteractiveSetupWizard()
    assert wiz is not None
    wiz.close()



