"""Music controls press the YouTube Music tab's own buttons, and fall back
cleanly when Nikki isn't driving a tab."""
from playwright.sync_api import TimeoutError as PWTimeoutError

from nikki.automation import web_actions


class _Locator:
    def __init__(self, page, selector):
        self.page, self.selector = page, selector
        self.first = self

    def click(self, timeout=None):
        if self.selector in self.page.broken:
            raise PWTimeoutError("nope")
        self.page.clicked.append(self.selector)


class _Page:
    def __init__(self, broken=()):
        self.broken, self.clicked, self.keys = set(broken), [], []
        self.keyboard = self

    def is_closed(self):
        return False

    def bring_to_front(self):
        pass

    def press(self, key):
        self.keys.append(key)

    def locator(self, selector):
        return _Locator(self, selector)


def test_skip_track_presses_the_players_buttons(monkeypatch):
    page = _Page()
    monkeypatch.setattr(web_actions, "_music_page", page)
    assert web_actions.skip_track(object(), "next") is True
    assert web_actions.skip_track(object(), "previous") is True
    assert page.clicked == [".next-button", ".previous-button"]


def test_skip_track_reports_false_without_a_tracked_tab_or_button(monkeypatch):
    monkeypatch.setattr(web_actions, "_music_page", None)
    assert web_actions.skip_track(object()) is False  # never touches the browser
    monkeypatch.setattr(web_actions, "_music_page", _Page(broken={".next-button"}))
    assert web_actions.skip_track(object()) is False


def test_toggle_playback_clicks_the_button_and_falls_back_to_space(monkeypatch):
    page = _Page()
    monkeypatch.setattr(web_actions, "_music_page", page)
    web_actions.toggle_playback(object())
    assert page.clicked == ["#play-pause-button"] and page.keys == []
    page = _Page(broken={"#play-pause-button"})
    monkeypatch.setattr(web_actions, "_music_page", page)
    web_actions.toggle_playback(object())
    assert page.keys == ["Space"]
