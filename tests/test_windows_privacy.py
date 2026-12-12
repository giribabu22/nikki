from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import permissions, windows_privacy as wp

_BASE = wp._KEY + "\\microphone"


def _reader(values: dict):
    return lambda hive, subkey: values.get((hive, subkey))


@pytest.mark.parametrize(("values", "expected"), [
    ({}, wp.ALLOWED),
    ({("HKLM", _BASE): "Allow", ("HKCU", _BASE): "Allow", ("HKCU", _BASE + "\\NonPackaged"): "Allow"}, wp.ALLOWED),
    ({("HKLM", _BASE): "Deny"}, wp.BLOCKED_DEVICE),
    ({("HKCU", _BASE): "Deny"}, wp.BLOCKED_USER),
    ({("HKCU", _BASE + "\\NonPackaged"): "Deny"}, wp.BLOCKED_DESKTOP_APPS),
])
def test_status_reads_the_three_windows_switches(values, expected):
    assert wp.status(wp.MICROPHONE, _reader(values)) == expected


def test_unreadable_registry_is_unknown_not_blocked():
    def broken(_hive, _subkey):
        raise RuntimeError("no registry")

    assert wp.status(wp.MICROPHONE, broken) == wp.UNKNOWN
    assert not wp.is_blocked(wp.MICROPHONE, broken)


def test_explanations_name_the_switch_to_flip():
    assert "Let desktop apps access your microphone" in wp.explain(wp.MICROPHONE, wp.BLOCKED_DESKTOP_APPS)
    assert "Camera access" in wp.explain(wp.CAMERA, wp.BLOCKED_USER)
    assert "administrator" in wp.explain(wp.MICROPHONE, wp.BLOCKED_DEVICE)


def test_listen_reports_blocked_without_opening_the_mic(monkeypatch):
    from nikki.interaction import stt

    monkeypatch.setattr(permissions, "is_granted", lambda _k: True)
    monkeypatch.setattr(wp, "is_blocked", lambda _d: True)
    monkeypatch.setattr(stt, "_microphone", lambda: pytest.fail("mic must not be opened"))
    assert stt.listen(timeout=0.1) is None
    assert stt.last_status == "blocked"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    from nikki.ui import ui_onboarding

    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(ui_onboarding, "ONBOARDING_MARKER", tmp_path / "onboarding_done.json")
    QApplication.instance() or QApplication([])


def test_wizard_offers_windows_settings_when_windows_blocks_the_mic(isolated, monkeypatch):
    from nikki.interaction import stt
    from nikki.ui.ui_onboarding import OnboardingWizard

    monkeypatch.setattr(stt, "list_microphones", lambda: [])
    popups, opened = [], []

    def ask(_parent, title, _text, *buttons):
        popups.append((title, buttons))
        return True

    wiz = OnboardingWizard(ask=ask, windows_status=lambda d: wp.BLOCKED_DESKTOP_APPS if d == wp.MICROPHONE else wp.ALLOWED,
                           open_windows_settings=opened.append)
    wiz._go(1)
    assert popups[0][0].startswith("Nikki would like to use your microphone")
    assert popups[1] == ("Windows is blocking the microphone", ("Open Windows Settings", "Later"))
    assert opened == [wp.MICROPHONE]
    assert not wiz._mic_win_row[1].isHidden()
    assert "desktop apps" in wiz._mic_win_row[0].text()
    wiz._go(3)
    assert wiz._cam_win_row[1].isHidden()
    wiz.deleteLater()


def test_wizard_stays_quiet_when_windows_allows(isolated, monkeypatch):
    from nikki.interaction import stt
    from nikki.ui.ui_onboarding import OnboardingWizard

    monkeypatch.setattr(stt, "list_microphones", lambda: [])
    popups = []
    wiz = OnboardingWizard(ask=lambda _p, title, *_r: popups.append(title) or True,
                           windows_status=lambda _d: wp.ALLOWED, open_windows_settings=lambda _d: pytest.fail("opened"))
    wiz._go(1)
    assert len(popups) == 1
    assert wiz._mic_win_row[1].isHidden()
    wiz.deleteLater()


def test_hub_settings_show_windows_privacy_state(monkeypatch):
    from unittest.mock import MagicMock

    from nikki.core.bus import EventBus
    from nikki.ui.ui_app_window import NikkiAppWindow

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(wp, "status", lambda d, *_r: wp.BLOCKED_USER if d == wp.CAMERA else wp.ALLOWED)
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    win = NikkiAppWindow(worker=worker)
    mic_lbl, mic_btn = win._win_privacy_rows[wp.MICROPHONE]
    cam_lbl, cam_btn = win._win_privacy_rows[wp.CAMERA]
    assert mic_btn.isHidden() and "allows" in mic_lbl.text()
    assert not cam_btn.isHidden() and "Camera access" in cam_lbl.text()
    win.deleteLater()
