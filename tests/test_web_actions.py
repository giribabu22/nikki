"""Tests for nikki/web_actions.py -- the tracked-page song-change counter
(poll_song_change/reset_music_session) that drives the "long_listening"
comment. Playwright itself isn't exercised here -- these are pure logic
tests against a fake page-like object."""
import pytest

from nikki import web_actions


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
    web_actions.poll_song_change(browser=None)  # seed baseline
    for i, title in enumerate(["Song B", "Song C", "Song D"], start=1):
        page._title = f"{title} - YouTube Music"
        fired = web_actions.poll_song_change(browser=None)
        if i < web_actions._LONG_LISTENING_SONGS:
            assert fired is False
        assert web_actions._songs_played == i % web_actions._LONG_LISTENING_SONGS


def test_threshold_crossing_fires_and_resets_counter():
    page = _FakePage(title="Song A - YouTube Music")
    web_actions._music_page = page
    web_actions.poll_song_change(browser=None)  # seed baseline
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
    # Next poll re-seeds rather than counting a "change" against the old title.
    page._title = "Song C - YouTube Music"
    assert web_actions.poll_song_change(browser=None) is False
    assert web_actions._songs_played == 0
