"""Which browser Nikki drives: the installed Edge on Windows (no download),
its own profile folder, and Playwright's Chromium as the fallback."""
from __future__ import annotations

import sys
import types

import pytest

from nikki.automation import browser
from nikki.core import default_browser


@pytest.mark.parametrize(
    ("env", "platform", "expected"),
    [
        ("", "win32", "msedge"),
        ("", "linux", None),
        ("default", "win32", "msedge"),
        ("chrome", "win32", "chrome"),
        ("CHROMIUM", "win32", None),
        ("bundled", "win32", None),
        ("msedge-beta", "linux", "msedge-beta"),
        (r"C:\Apps\Brave\brave.exe", "win32", r"C:\Apps\Brave\brave.exe"),
    ],
)
def test_browser_channel(monkeypatch, env, platform, expected):
    monkeypatch.setenv("NIKKI_BROWSER_CHANNEL", env)
    monkeypatch.setattr(default_browser.sys, "platform", platform)
    monkeypatch.setattr(default_browser, "detect", lambda: None)
    assert browser.browser_channel() == expected


def test_empty_follows_the_os_default_browser(monkeypatch):
    monkeypatch.setenv("NIKKI_BROWSER_CHANNEL", "")
    monkeypatch.setattr(default_browser, "detect", lambda: default_browser.DefaultBrowser("Google Chrome", "chrome"))
    assert browser.browser_channel() == "chrome"


def test_an_explicit_choice_beats_the_os_default(monkeypatch):
    monkeypatch.setenv("NIKKI_BROWSER_CHANNEL", "msedge")
    monkeypatch.setattr(default_browser, "detect", lambda: default_browser.DefaultBrowser("Google Chrome", "chrome"))
    assert browser.browser_channel() == "msedge"


def test_each_channel_gets_its_own_profile_and_chromium_keeps_the_original():
    assert browser.profile_dir(None) == browser.BROWSER_PROFILE_DIR
    edge = browser.profile_dir("msedge")
    assert edge != browser.BROWSER_PROFILE_DIR
    assert edge.parent == browser.BROWSER_PROFILE_DIR.parent
    assert edge.name == f"{browser.BROWSER_PROFILE_DIR.name}-msedge"


class _FakeChromium:
    def __init__(self, fail_channels=()):
        self.calls: list[dict] = []
        self._fail = set(fail_channels)

    def launch_persistent_context(self, **options):
        self.calls.append(options)
        if options.get("channel", "bundled") in self._fail:
            raise RuntimeError(f"no {options.get('channel', 'bundled')} here")
        return types.SimpleNamespace(pages=[], new_page=lambda: "page", close=lambda: None)


class _FakePlaywright:
    def __init__(self, chromium):
        self.chromium = chromium
        self.stopped = False

    def stop(self):
        self.stopped = True


def _install(monkeypatch, chromium):
    pw = _FakePlaywright(chromium)
    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.sync_playwright = lambda: types.SimpleNamespace(start=lambda: pw)
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)
    return pw


def test_launches_the_installed_edge_with_its_own_profile(monkeypatch):
    monkeypatch.setenv("NIKKI_BROWSER_CHANNEL", "msedge")
    chromium = _FakeChromium()
    _install(monkeypatch, chromium)
    b = browser.Browser()
    assert b.channel == "msedge"
    assert len(chromium.calls) == 1
    call = chromium.calls[0]
    assert {k: v for k, v in call.items() if k != "env"} == {
        "user_data_dir": str(browser.profile_dir("msedge")),
        "headless": False,
        "viewport": None,
        "channel": "msedge",
    }
    assert isinstance(call.get("env"), dict)


def test_falls_back_to_playwrights_chromium_when_edge_will_not_start(monkeypatch):
    monkeypatch.setenv("NIKKI_BROWSER_CHANNEL", "msedge")
    chromium = _FakeChromium(fail_channels={"msedge"})
    _install(monkeypatch, chromium)
    b = browser.Browser()
    assert b.channel is None
    assert [c.get("channel") for c in chromium.calls] == ["msedge", None]
    assert chromium.calls[1]["user_data_dir"] == str(browser.BROWSER_PROFILE_DIR)


def test_when_nothing_starts_the_error_reaches_the_caller_and_playwright_stops(monkeypatch):
    monkeypatch.setenv("NIKKI_BROWSER_CHANNEL", "msedge")
    chromium = _FakeChromium(fail_channels={"msedge", "bundled"})
    pw = _install(monkeypatch, chromium)
    with pytest.raises(RuntimeError, match="no bundled"):
        browser.Browser()
    assert pw.stopped is True


def test_the_bundled_build_is_used_directly_when_asked_for(monkeypatch):
    monkeypatch.setenv("NIKKI_BROWSER_CHANNEL", "chromium")
    chromium = _FakeChromium()
    _install(monkeypatch, chromium)
    assert browser.Browser().channel is None
    assert len(chromium.calls) == 1 and "channel" not in chromium.calls[0]
