from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import permissions, windows_privacy
from nikki.core.bus import EventBus
from nikki.ui import ui_hub_shell as shell


@pytest.fixture
def perms(tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(windows_privacy, "status", lambda *_a: windows_privacy.ALLOWED)
    from nikki.interaction import stt

    monkeypatch.setattr(stt, "list_microphones", lambda: [(1, "USB Mic")])


def _window():
    from nikki.ui.ui_app_window import NikkiAppWindow

    QApplication.instance() or QApplication([])
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    return NikkiAppWindow(worker=worker)


def test_mic_state_walks_from_permission_to_windows_to_device(perms, monkeypatch):
    permissions.set_permission("mic_access", False)
    assert shell.mic_state()[2] == "turn_on"
    permissions.set_permission("mic_access", True)
    assert shell.mic_state()[0] == shell.OK
    monkeypatch.setattr(windows_privacy, "is_blocked", lambda _d: True)
    assert shell.mic_state()[2] == "windows"


def test_camera_is_optional_not_an_error(perms):
    permissions.set_permission("camera_access", False)
    level, text, action = shell.camera_state()
    assert level == shell.OFF and "Optional" in text and action == "turn_on"


def test_hub_opens_on_home_with_sidebar_navigation(perms):
    win = _window()
    assert win.tabs.currentIndex() == shell.HOME_INDEX
    assert win.tabs.tabBar().isHidden()
    assert win._page_title.text() == "Home"
    win._nav_buttons[2].click()
    assert win.tabs.currentIndex() == 2
    assert win._page_title.text() == "AI Brain"
    win.tabs.setCurrentIndex(1)
    assert win._nav_buttons[1].isChecked()
    win.deleteLater()


def test_home_cards_fix_with_one_click(perms):
    permissions.set_permission("mic_access", False)
    win = _window()
    shell.refresh_home(win)
    card = win._home_cards["mic"]
    assert card.button.text() == "Turn on"
    card.button.click()
    assert permissions.is_granted("mic_access")
    assert card.button.text() == "Test"
    win._home_cards["brain"].action = "brain"
    win._home_cards["brain"].button.click()
    assert win.tabs.currentIndex() == 2
    win.deleteLater()
