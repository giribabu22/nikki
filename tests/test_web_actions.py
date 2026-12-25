"""Tests for nikki/automation/web_actions.py -- the tracked-page song-change counter
(poll_song_change/reset_music_session) that drives the "long_listening"
comment. Playwright itself isn't exercised here -- these are pure logic
tests against a fake page-like object."""
import pytest

from nikki.automation import web_actions


class _FakePage:
    def __init__(self, title="Song A - Topic - YouTube Music", closed=False):
        self._title = title
        self._closed = closed

    def title(self):
        return self._title

    def is_closed(self):
        return self._closed


@pytest.fixture(autouse=True)
def _reset_module_state():
    """The tracked page/song/counter are module globals (mirroring the one
    real YouTube Music tab Nikki drives) -- reset them so tests don't leak
    into each other."""
    web_actions._music_page = None
    web_actions._current_song = None
    web_actions._last_seen_title = None
    web_actions._songs_played = 0
    yield
    web_actions._music_page = None
    web_actions._current_song = None
    web_actions._last_seen_title = None
    web_actions._songs_played = 0


def test_poll_song_change_no_tracked_page_is_false():
    assert web_actions.poll_song_change(browser=None) is False


class _RecordingPage:
    def __init__(self):
        self.urls = []

    def goto(self, url):
        self.urls.append(url)

    def locator(self, _selector):
        return self

    @property
    def first(self):
        return self

    def click(self, timeout=None):
        from playwright.sync_api import TimeoutError as PWTimeoutError

        raise PWTimeoutError("no match")

    def wait_for(self, state=None, timeout=None):
        from playwright.sync_api import TimeoutError as PWTimeoutError

        raise PWTimeoutError("no match")

    def get_attribute(self, name, timeout=None):
        from playwright.sync_api import TimeoutError as PWTimeoutError

        raise PWTimeoutError("no match")

    def is_closed(self):
        return False


class _RecordingBrowser:
    def __init__(self, page):
        self._page = page

    def new_page(self, url=None):
        if url is not None:
            self._page.goto(url)
        return self._page


def test_open_youtube_search_url_encodes_special_characters(monkeypatch, network_lookup_permission):
    monkeypatch.setattr(web_actions.tts, "say", lambda *a, **k: None)
    page = _RecordingPage()
    browser = _RecordingBrowser(page)
    web_actions.open_youtube_search(browser, "rock & roll")
    assert page.urls == ["https://www.youtube.com/results?search_query=rock+%26+roll"]


def test_play_song_url_encodes_special_characters(monkeypatch, network_lookup_permission):
    monkeypatch.setattr(web_actions.tts, "say", lambda *a, **k: None)
    page = _RecordingPage()
    browser = _RecordingBrowser(page)
    web_actions.play_song(browser, "play Salt & Pepper's Diner")
    assert page.urls == ["https://music.youtube.com/search?q=Salt+%26+Pepper%27s+Diner"]


def test_open_book_search_url_encodes_special_characters(monkeypatch, network_lookup_permission):
    monkeypatch.setattr(web_actions.tts, "say", lambda *a, **k: None)
    page = _RecordingPage()
    browser = _RecordingBrowser(page)
    web_actions.open_book_search(browser, "Foo & Bar's Guide")
    assert page.urls == ["https://www.google.com/search?tbm=bks&q=Foo+%26+Bar%27s+Guide"]


def test_poll_song_change_closed_page_is_false():
    web_actions._music_page = _FakePage(closed=True)
    assert web_actions.poll_song_change(browser=None) is False


def test_first_observation_seeds_baseline_without_counting():
    web_actions._music_page = _FakePage(title="Song A - YouTube Music")
    assert web_actions.poll_song_change(browser=None) is False
    assert web_actions._songs_played == 0


def test_title_changes_count_toward_the_threshold_without_firing_early():
    page = _FakePage(title="Song A - YouTube Music")
    web_actions._music_page = page
    web_actions.poll_song_change(browser=None)
    for i, title in enumerate(["Song B", "Song C", "Song D"], start=1):
        page._title = f"{title} - YouTube Music"
        fired = web_actions.poll_song_change(browser=None)
        if i < web_actions._LONG_LISTENING_SONGS:
            assert fired is False
        assert web_actions._songs_played == i % web_actions._LONG_LISTENING_SONGS


def test_threshold_crossing_fires_and_resets_counter():
    page = _FakePage(title="Song A - YouTube Music")
    web_actions._music_page = page
    web_actions.poll_song_change(browser=None)
    fired = False
    for i in range(web_actions._LONG_LISTENING_SONGS):
        page._title = f"Song {i} - YouTube Music"
        fired = web_actions.poll_song_change(browser=None)
    assert fired is True
    assert web_actions._songs_played == 0


def test_unchanged_title_does_not_count():
    page = _FakePage(title="Song A - YouTube Music")
    web_actions._music_page = page
    web_actions.poll_song_change(browser=None)
    web_actions.poll_song_change(browser=None)
    web_actions.poll_song_change(browser=None)
    assert web_actions._songs_played == 0


def test_reset_music_session_clears_baseline_and_counter():
    page = _FakePage(title="Song A - YouTube Music")
    web_actions._music_page = page
    web_actions.poll_song_change(browser=None)
    page._title = "Song B - YouTube Music"
    web_actions.poll_song_change(browser=None)
    assert web_actions._songs_played == 1

    web_actions.reset_music_session()
    assert web_actions._songs_played == 0
    assert web_actions._last_seen_title is None
    page._title = "Song C - YouTube Music"
    assert web_actions.poll_song_change(browser=None) is False
    assert web_actions._songs_played == 0


class _TrackListPage(_RecordingPage):
    def get_attribute(self, name, timeout=None):
        return "watch?v=abc123"


def test_play_song_reports_failure_when_nothing_can_be_played(monkeypatch, network_lookup_permission):
    said = []
    monkeypatch.setattr(web_actions.tts, "say", lambda text, *a, **k: said.append(text))
    assert web_actions.play_song(_RecordingBrowser(_RecordingPage()), "play lofi") is False
    assert said[-1] == 'I couldn\'t find "lofi" on YouTube Music.'


def test_play_song_falls_back_to_the_first_track_link(monkeypatch, network_lookup_permission):
    monkeypatch.setattr(web_actions.tts, "say", lambda *a, **k: None)
    page = _TrackListPage()
    assert web_actions.play_song(_RecordingBrowser(page), "play lofi") is True
    assert page.urls[-1] == "https://music.youtube.com/watch?v=abc123"


def test_music_playing_is_unknown_without_a_tab():
    assert web_actions.music_playing(timeout_s=0) is None


def test_book_search_reports_whether_a_book_opened(monkeypatch):
    monkeypatch.setattr(web_actions.tts, "say", lambda *a, **k: None)
    assert web_actions.open_book_search(_RecordingBrowser(_RecordingPage()), "Dune") is False
    assert web_actions.last_book_opened() is False
