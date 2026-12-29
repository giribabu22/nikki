from __future__ import annotations

import types

import pytest

from nikki.core import default_browser


class _Key:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_winreg(values: dict[str, str]):
    module = types.SimpleNamespace(HKEY_CURRENT_USER="HKCU", HKEY_CLASSES_ROOT="HKCR")

    def open_key(root, path):
        key = f"{root}\\{path}"
        if key not in values:
            raise OSError(key)
        return _Key(values[key])

    module.OpenKey = open_key
    module.QueryValueEx = lambda handle, name: (handle.value, 1)
    return module


_USER_CHOICE = r"HKCU\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"


@pytest.mark.parametrize(
    ("prog_id", "expected"),
    [
        ("ChromeHTML", default_browser.DefaultBrowser("Google Chrome", "chrome")),
        ("MSEdgeHTM", default_browser.DefaultBrowser("Microsoft Edge", "msedge")),
    ],
)
def test_windows_known_browsers_are_named(monkeypatch, prog_id, expected):
    monkeypatch.setitem(__import__("sys").modules, "winreg", _fake_winreg({_USER_CHOICE: prog_id}))
    assert default_browser._windows() == expected


def test_windows_chromium_based_browser_is_driven_by_its_exe(monkeypatch, tmp_path):
    exe = tmp_path / "brave.exe"
    exe.write_bytes(b"")
    values = {_USER_CHOICE: "BraveHTML", r"HKCR\BraveHTML\shell\open\command": f'"{exe}" --single-argument %1'}
    monkeypatch.setitem(__import__("sys").modules, "winreg", _fake_winreg(values))
    assert default_browser._windows() == default_browser.DefaultBrowser("Brave", str(exe))


def test_windows_firefox_is_reported_but_not_driven(monkeypatch):
    values = {
        _USER_CHOICE: "FirefoxURL-308046B0AF4A39CB",
        r"HKCR\FirefoxURL-308046B0AF4A39CB\shell\open\command": r'"C:\Program Files\Mozilla Firefox\firefox.exe" -osint -url "%1"',
    }
    monkeypatch.setitem(__import__("sys").modules, "winreg", _fake_winreg(values))
    found = default_browser._windows()
    assert found.name == "Firefox" and not found.drivable


def test_real_machine_detection_never_raises():
    found = default_browser.detect()
    assert found is None or isinstance(found, default_browser.DefaultBrowser)
