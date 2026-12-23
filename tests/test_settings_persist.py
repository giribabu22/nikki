from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import keystore, settings
from nikki.core.bus import EventBus
from nikki.core.env_file import read_env
from nikki.perception import camera
from nikki.ui.ui_menu import MenuMixin

_KEYS = (
    "NIKKI_PRESENCE_SCAN", "NIKKI_PROACTIVE_VISION", "NIKKI_CONVERSATION_MODE", "NIKKI_CLOSE_TO_TRAY",
    "NIKKI_STT_BACKEND", "NIKKI_CAMERA_BACKEND", "NIKKI_CAMERA_INDEX", "NIKKI_CURSOR_FOLLOW",
    "NIKKI_WINDOW_SIT", "NIKKI_RESPONSE_LENGTH", "NIKKI_GOLD_FEATURES",
)


@pytest.fixture(autouse=True)
def _clean_keys(monkeypatch):
    for key in _KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NIKKI_STT_BACKEND", "whisper")
    monkeypatch.setattr(camera, "CAMERA_INDEX", camera.CAMERA_INDEX)
    monkeypatch.setattr(camera, "CAMERA_BACKEND", camera.CAMERA_BACKEND)
    from nikki.interaction import stt

    monkeypatch.setattr(stt, "reload_config", lambda: None)


def _saved() -> dict[str, str]:
    return read_env(keystore.ENV_PATH)


def _window(bubble=None):
    from nikki.ui.ui_app_window import NikkiAppWindow

    QApplication.instance() or QApplication([])
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.conversation_mode = True
    return NikkiAppWindow(bubble=bubble, worker=worker)


def test_save_sets_the_value_now_and_in_the_env_file():
    assert settings.save("NIKKI_PRESENCE_SCAN", True)
    assert settings.get_bool("NIKKI_PRESENCE_SCAN") is True
    assert _saved()["NIKKI_PRESENCE_SCAN"] == "true"
    settings.save("NIKKI_CAMERA_BACKEND", "")
    assert "NIKKI_CAMERA_BACKEND" not in os.environ
    assert _saved()["NIKKI_CAMERA_BACKEND"] == ""


def test_save_keeps_the_rest_of_the_env_file():
    keystore.ENV_PATH.write_text("# mine\nNIKKI_OWNER_NAME=prem\nNIKKI_PRESENCE_SCAN=false\n", encoding="utf-8")
    settings.save("NIKKI_PRESENCE_SCAN", True)
    text = keystore.ENV_PATH.read_text(encoding="utf-8")
    assert text.startswith("# mine\nNIKKI_OWNER_NAME=prem\nNIKKI_PRESENCE_SCAN=true")


def test_hub_switches_are_saved_and_shown_again_after_a_restart():
    win = _window()
    for idx in (0, 1, 3):
        win.tabs.setCurrentIndex(idx)
    win._presence_chk.setChecked(True)
    win._proactive_chk.setChecked(True)
    win._tray_close_chk.setChecked(False)
    win._conv_mode_chk.setChecked(False)
    saved = _saved()
    assert saved["NIKKI_PRESENCE_SCAN"] == "true"
    assert saved["NIKKI_PROACTIVE_VISION"] == "true"
    assert saved["NIKKI_CLOSE_TO_TRAY"] == "false"
    assert saved["NIKKI_CONVERSATION_MODE"] == "false"
    assert win._proactive_vision_chk.isChecked()
    win.close()

    again = _window()
    for idx in (0, 1, 3):
        again.tabs.setCurrentIndex(idx)
    assert again._presence_chk.isChecked()
    assert again._proactive_chk.isChecked() and again._proactive_vision_chk.isChecked()
    assert not again._tray_close_chk.isChecked()
    again.close()


def test_speech_and_camera_choices_are_saved_and_shown_again():
    win = _window()
    for idx in (1, 2):
        win.tabs.setCurrentIndex(idx)
    win._stt_backend_combo.setCurrentIndex(1)
    assert _saved()["NIKKI_STT_BACKEND"] == "google"
    assert win._stt_mode_combo.currentText().startswith("Cloud")
    win._cam_backend_combo.setCurrentIndex(1)
    assert _saved()["NIKKI_CAMERA_BACKEND"] == "msmf"
    assert camera.CAMERA_BACKEND == "msmf"
    win._fill_camera_devices([{"name": "Front", "backend": "dshow", "index": 0},
                              {"name": "USB", "backend": "dshow", "index": 2}])
    win._cam_combo.setCurrentIndex(1)
    assert _saved()["NIKKI_CAMERA_INDEX"] == "2"
    assert camera.CAMERA_INDEX == 2
    win.close()

    again = _window()
    again.tabs.setCurrentIndex(1)
    assert again._stt_backend_combo.currentIndex() == 1
    assert again._cam_backend_combo.currentText().startswith("msmf")
    again._fill_camera_devices([{"name": "Front", "backend": "dshow", "index": 0},
                                {"name": "USB", "backend": "dshow", "index": 2}])
    assert again._cam_combo.currentData() == 2
    again.close()


def test_reply_length_is_saved_when_picked():
    win = _window()
    win.tabs.setCurrentIndex(2)
    win._response_length_combo.setCurrentIndex(2)
    win._response_length_combo.activated.emit(2)
    assert _saved()["NIKKI_RESPONSE_LENGTH"] == "detailed"
    win.close()


def test_presence_switch_starts_and_stops_the_scan_now():
    calls = []
    bubble = MagicMock()
    bubble.set_presence_scan = calls.append
    win = _window(bubble)
    win.tabs.setCurrentIndex(1)
    win._presence_chk.setChecked(True)
    win._presence_chk.setChecked(False)
    assert calls == [True, False]
    win.close()


def test_menu_follow_and_window_sit_are_remembered():
    owner = SimpleNamespace(_follow_action=SimpleNamespace(isChecked=lambda: False), _following=False,
                            _window_sit_action=SimpleNamespace(isChecked=lambda: False), _sitting_on_window=False)
    MenuMixin._toggle_cursor_follow(owner)
    MenuMixin._toggle_window_sit(owner)
    assert owner._cursor_follow_enabled is False and owner._window_sit_enabled is False
    assert _saved()["NIKKI_CURSOR_FOLLOW"] == "false"
    assert _saved()["NIKKI_WINDOW_SIT"] == "false"
    assert settings.get_bool("NIKKI_CURSOR_FOLLOW") is False


def test_follow_and_window_sit_default_on():
    assert settings.get_bool("NIKKI_CURSOR_FOLLOW") is True
    assert settings.get_bool("NIKKI_WINDOW_SIT") is True
    assert settings.get_bool("NIKKI_CLOSE_TO_TRAY") is True


def test_gold_alerts_switch_is_saved():
    from nikki.ui import ui_hub_pages

    ui_hub_pages.GoldPage._set_alerts(SimpleNamespace(), True)
    assert _saved()["NIKKI_GOLD_FEATURES"] == "true"
    assert settings.get_bool("NIKKI_GOLD_FEATURES") is True


def test_menu_and_hub_hands_free_switches_stay_in_step():
    from nikki.ui.ui_app_window import NikkiAppWindow
    from tests.test_hub_menu_pages import _Bubble, _worker

    QApplication.instance() or QApplication([])
    worker = _worker()
    bubble = _Bubble(worker)
    bubble._menu = bubble._build_menu()
    win = NikkiAppWindow(bubble=bubble, worker=worker)
    win.tabs.setCurrentIndex(0)
    win._conv_mode_chk.setChecked(True)
    assert worker.conversation_mode is True and bubble._conversation_action.isChecked()
    bubble._conversation_action.trigger()
    assert worker.conversation_mode is False
    assert not win._conv_mode_chk.isChecked()
    assert _saved()["NIKKI_CONVERSATION_MODE"] == "false"
    win.close()
