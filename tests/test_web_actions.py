"""Tests for nikki/automation/web_actions.py where the Rust engine doesn't run:
pages open in the default browser. Work inside the open browser is covered by
test_ui_native_integration.py."""
import pytest

from nikki.automation import web_actions


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(web_actions, "_own", lambda: None)
    monkeypatch.setattr(web_actions.webbrowser, "open", lambda url: urls.append(url) or True)
    monkeypatch.setattr(web_actions.tts, "say", lambda *a, **k: None)
    return urls


def test_open_youtube_search_url_encodes_special_characters(opened, network_lookup_permission):
    assert web_actions.open_youtube_search("rock & roll") is True
    assert opened == ["https://www.youtube.com/results?search_query=rock+%26+roll"]


def test_play_song_opens_the_search_and_never_claims_it_is_playing(opened, network_lookup_permission):
    assert web_actions.play_song("play Salt & Pepper's Diner") is False
    assert opened == ["https://music.youtube.com/search?q=Salt+%26+Pepper%27s+Diner"]
    assert web_actions.last_play_result() is False


def test_open_book_search_url_encodes_special_characters(opened, network_lookup_permission):
    assert web_actions.open_book_search("Foo & Bar's Guide") is True
    assert opened == ["https://www.google.com/search?tbm=bks&q=Foo+%26+Bar%27s+Guide"]


def test_nothing_opens_without_the_lookup_permission(opened):
    assert web_actions.open_book_search("Dune") is False
    assert web_actions.play_song("play lofi") is False
    assert opened == []


def test_music_playing_is_unknown_without_the_engine(opened):
    assert web_actions.music_playing(timeout_s=0) is None
