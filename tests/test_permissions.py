"""Tests for Windows OS permissions and privacy controls."""
from __future__ import annotations

from nikki.core import permissions
from nikki.ui.ui_permissions_dialog import WindowsPermissionsDialog


def test_default_permissions_granted():
    perms = permissions.get_all_permissions()
    assert "win_control" in perms
    assert "browser_tabs" in perms
    assert "personal_info" in perms
    assert "mic_access" in perms
    assert "camera_access" in perms
    assert "screen_inspection" in perms


def test_permission_toggle(tmp_path, monkeypatch):
    test_file = tmp_path / "test_perms.json"
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", test_file)
    monkeypatch.setattr(permissions, "_cache", None)

    assert permissions.is_granted("win_control") is True

    permissions.set_permission("win_control", False)
    assert permissions.is_granted("win_control") is False

    permissions.set_permission("win_control", True)
    assert permissions.is_granted("win_control") is True


def test_permissions_dialog():
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    dlg = WindowsPermissionsDialog()
    assert dlg is not None
    assert len(dlg._checkboxes) == len(permissions.PERMISSION_METADATA)

    dlg._select_all()
    for chk in dlg._checkboxes.values():
        assert chk.isChecked()

    dlg._deny_optional()
    assert dlg._checkboxes["camera_access"].isChecked() is False
    assert dlg._checkboxes["win_control"].isChecked() is True
    dlg.close()
