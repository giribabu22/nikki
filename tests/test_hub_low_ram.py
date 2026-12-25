from __future__ import annotations

import subprocess
import sys

from PySide6.QtWidgets import QApplication

from nikki.perception import camera


def test_importing_the_hub_does_not_load_opencv():
    code = "import sys, nikki.ui.ui_app_window; print('cv2' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=180)
    assert out.stdout.strip().splitlines()[-1] == "False"


def test_cameras_are_scanned_only_when_devices_opens(monkeypatch):
    QApplication.instance() or QApplication([])
    scans = []
    monkeypatch.setattr(camera, "list_available_cameras", lambda *a, **k: scans.append(1) or [])
    from nikki.ui.ui_app_window import NikkiAppWindow

    win = NikkiAppWindow()
    try:
        assert scans == []
        win.tabs.setCurrentIndex(1)
        assert scans == [1]
        win.tabs.setCurrentIndex(0)
        win.tabs.setCurrentIndex(1)
        assert scans == [1]
    finally:
        win.close()
