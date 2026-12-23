"""Tests for lazy Hub tab construction (P5-R4 / P5-F06)."""
from __future__ import annotations

from unittest.mock import MagicMock

import numpy as np
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton, QScrollArea, QWidget

from nikki.core import settings
from nikki.core.bus import EventBus
from nikki.perception import camera
from nikki.ui import ui_hub_shell
from nikki.ui.ui_app_window import NikkiAppWindow


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _worker() -> MagicMock:
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.conversation_mode = True
    return worker


def test_init_does_not_build_tabs_0_to_3_or_probe_cameras(monkeypatch):
    _app()
    built: list[str] = []
    cam_scans: list[int] = []

    monkeypatch.setattr(camera, "list_available_cameras", lambda *a, **k: cam_scans.append(1) or [])
    monkeypatch.setattr(NikkiAppWindow, "_build_assistant_tab", lambda self, _pal: built.append("chat") or QWidget())
    monkeypatch.setattr(NikkiAppWindow, "_build_devices_tab", lambda self, _pal: built.append("devices") or QWidget())
    monkeypatch.setattr(NikkiAppWindow, "_build_models_tab", lambda self, _pal: built.append("brain") or QWidget())
    monkeypatch.setattr(NikkiAppWindow, "_build_settings_tab", lambda self, _pal: built.append("settings") or QWidget())

    win = NikkiAppWindow(worker=_worker())
    try:
        assert built == []
        assert cam_scans == []
        assert win.tabs.currentIndex() == ui_hub_shell.HOME_INDEX
        for idx, expected in (
            (0, "Chat"),
            (1, "Devices"),
            (2, "AI Brain"),
            (3, "Settings"),
            (4, "Help"),
        ):
            assert expected in win.tabs.tabText(idx)
            holder = win.tabs.widget(idx)
            assert isinstance(holder, ui_hub_shell.LazyPage)
            assert holder.page is None
    finally:
        win.close()
        win.deleteLater()


def test_opening_each_tab_materializes_only_that_tab(monkeypatch):
    _app()
    cam_scans: list[int] = []
    monkeypatch.setattr(camera, "list_available_cameras", lambda *a, **k: cam_scans.append(1) or [])

    win = NikkiAppWindow(worker=_worker())
    try:
        for idx in (0, 2, 3, 1):
            assert win.tabs.widget(idx).page is None
            win.tabs.setCurrentIndex(idx)
            assert win.tabs.widget(idx).page is not None
            if idx != 1:
                assert cam_scans == []
        assert cam_scans == [1]
        assert hasattr(win, "_chat_input")
        assert hasattr(win, "_mic_combo")
        assert hasattr(win, "_llm_provider_combo")
        assert hasattr(win, "_tray_close_chk")
        # Re-entering Devices does not re-scan cameras.
        win.tabs.setCurrentIndex(0)
        win.tabs.setCurrentIndex(1)
        assert cam_scans == [1]
    finally:
        win.close()
        win.deleteLater()


def test_lazy_tab_shows_retry_and_recovers_on_error(monkeypatch):
    _app()
    calls = 0

    def flaky_build(self, _pal):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")
        return QLabel("Chat ready")

    monkeypatch.setattr(NikkiAppWindow, "_build_assistant_tab", flaky_build)

    win = NikkiAppWindow(worker=_worker())
    try:
        win.tabs.setCurrentIndex(0)
        holder = win.tabs.widget(0)
        assert calls == 1
        retry = next(btn for btn in holder.page.findChildren(QPushButton) if btn.text() == "Try again")
        retry.click()
        assert calls == 2
        assert isinstance(holder.page, QLabel)
        assert holder.page.text() == "Chat ready"
    finally:
        win.close()
        win.deleteLater()


def test_status_and_refresh_methods_tolerate_unbuilt_tabs(monkeypatch):
    _app()
    bubble = MagicMock()
    bubble.isVisible.return_value = True
    monkeypatch.setattr(camera, "list_available_cameras", lambda *a, **k: [])

    win = NikkiAppWindow(bubble=bubble, worker=_worker())
    try:
        # All primary tabs remain unbuilt.
        assert all(win.tabs.widget(i).page is None for i in range(4))

        win._sync_states_from_companion()
        win._sync_switches()
        win._refresh_device_lists()
        win._refresh_mic_devices()
        win._refresh_speaker_devices()
        win._refresh_camera_devices()
        win._fill_camera_devices([{"name": "Cam", "backend": "dshow", "index": 0}])
        win._refresh_permissions()
        win._refresh_lookup_status()
        win._refresh_windows_privacy()
        win._apply_model_statuses({
            "voice": (True, "kokoro"),
            "embed": False,
            "stt": True,
            "local_brain": False,
            "ollama": True,
            "llm": False,
        })
        assert "Local:" in win._header_brain_pill.text()
        win._on_ollama_status_updated(True, "Ollama is Running", ["llama3.2:3b"])
        win._on_speech_status_changed("listening")
        win._poll_mic_level()
        win._on_speech_status_changed("idle")
        win._stop_mic_monitoring()
        win._stop_camera_preview()
        win._on_camera_frame_ready(np.zeros((2, 2, 3), dtype=np.uint8))
        win._append_chat_message("nikki", "Hello while chat is lazy")
        win._toggle_avatar_visibility()
        bubble.set_avatar_visible.assert_called_with(False)

        # Calling helpers must NOT have materialized tabs 0..3.
        assert all(win.tabs.widget(i).page is None for i in range(4))

        # Opening AI Brain applies the cached model statuses immediately (even before a re-probe).
        monkeypatch.setattr(win, "_check_all_model_statuses", lambda: None)
        win.tabs.setCurrentIndex(2)
        assert "Voice ready" in win._tts_status_lbl.text()
        assert "Speech recognition ready" in win._stt_status_lbl.text()
    finally:
        win.close()
        win.deleteLater()


def test_settings_menu_rows_move_into_scroll_body_when_opened(monkeypatch):
    _app()
    bubble = QWidget()
    menu = QMenu(bubble)
    settings_menu = menu.addMenu("Settings")
    action = settings_menu.addAction("Sit on windows")
    action.setCheckable(True)
    action.setChecked(True)
    bubble._menu = menu
    bubble.worker = _worker()

    win = NikkiAppWindow(bubble=bubble, worker=bubble.worker)
    try:
        holder = win.tabs.widget(ui_hub_shell.SETTINGS_INDEX)
        assert isinstance(holder, ui_hub_shell.LazyPage)
        assert holder.page is None
        assert holder.layout().count() == 0

        win.tabs.setCurrentIndex(ui_hub_shell.SETTINGS_INDEX)
        assert isinstance(holder.page, QScrollArea)
        inner = holder.page.widget()
        assert inner is not None
        assert any(lbl.text() == "Sit on windows" for lbl in inner.findChildren(QLabel))
    finally:
        win.close()
        win.deleteLater()
        bubble.deleteLater()


def test_close_event_outside_pytest_reads_setting_when_settings_unbuilt(monkeypatch):
    _app()
    monkeypatch.setattr(settings, "get_bool", lambda key: key == "NIKKI_CLOSE_TO_TRAY")

    win = NikkiAppWindow(worker=_worker())
    try:
        assert win.tabs.widget(ui_hub_shell.SETTINGS_INDEX).page is None
        # Simulate non-pytest close path without actually quitting the app.
        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        event = MagicMock()
        win.closeEvent(event)
        event.ignore.assert_called_once()
        assert win.tabs.widget(ui_hub_shell.SETTINGS_INDEX).page is None
    finally:
        monkeypatch.setenv("PYTEST_CURRENT_TEST", "restore")
        win.close()
        win.deleteLater()
