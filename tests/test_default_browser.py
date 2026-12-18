from __future__ import annotations

import types

import pytest

from nikki.agent import browser_session
from nikki.automation import browser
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
def test_windows_known_browsers_map_to_playwright_channels(monkeypatch, prog_id, expected):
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


def test_undrivable_default_falls_back_to_edge_on_windows(monkeypatch):
    monkeypatch.setattr(default_browser.sys, "platform", "win32")
    monkeypatch.setattr(default_browser, "detect", lambda: default_browser.DefaultBrowser("Firefox", None))
    assert default_browser.resolve() == "msedge"
    assert "Firefox" in default_browser.describe() and "msedge" in default_browser.describe()


def test_launch_options_use_executable_path_for_a_browser_exe():
    assert default_browser.launch_options("chrome") == {"channel": "chrome"}
    assert default_browser.launch_options(r"C:\Apps\brave.exe") == {"executable_path": r"C:\Apps\brave.exe"}
    assert default_browser.launch_options(None) == {}


def test_each_browser_keeps_its_own_profile():
    brave = browser.profile_dir(r"C:\Apps\Brave Browser\brave.exe")
    assert brave.name == f"{browser.BROWSER_PROFILE_DIR.name}-brave"
    assert browser.profile_dir("chrome").name == f"{browser.BROWSER_PROFILE_DIR.name}-chrome"


def test_agent_keeps_the_edge_profile_and_gives_others_their_own(monkeypatch):
    monkeypatch.delenv("NIKKI_AGENT_PROFILE_DIR", raising=False)
    edge = browser_session.agent_profile_dir("msedge")
    assert edge == browser_session.agent_profile_dir()
    assert browser_session.agent_profile_dir("chrome") == edge.with_name(f"{edge.name}-chrome")


def test_agent_channel_follows_the_os_default(monkeypatch):
    monkeypatch.setenv("NIKKI_AGENT_BROWSER_CHANNEL", "default")
    monkeypatch.setattr(default_browser, "detect", lambda: default_browser.DefaultBrowser("Google Chrome", "chrome"))
    assert browser_session.agent_channel() == "chrome"


def test_agent_opens_the_exe_with_executable_path(monkeypatch, tmp_path):
    calls = []

    class _Chromium:
        async def launch_persistent_context(self, **opts):
            calls.append(opts)
            return "ctx"

    ab = browser_session.AgentBrowser(profile_dir=tmp_path / "p", downloads=tmp_path / "d", channel=r"C:\Apps\brave.exe")
    ab._pw = types.SimpleNamespace(chromium=_Chromium())
    import asyncio

    assert asyncio.run(ab._open({"user_data_dir": str(tmp_path / "p")}, r"C:\Apps\brave.exe")) == "ctx"
    assert calls[0]["executable_path"] == r"C:\Apps\brave.exe" and "channel" not in calls[0]


def test_real_machine_detection_never_raises():
    found = default_browser.detect()
    assert found is None or isinstance(found, default_browser.DefaultBrowser)
