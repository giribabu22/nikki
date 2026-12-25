from __future__ import annotations

from nikki.agent.skills import play_media, site_search


def test_site_search_skill_opens_search_url(network_lookup_permission):
    opened = []
    ok, speech = site_search.run("amazon", "earbuds", kind="site_search", open_url=opened.append)
    assert ok
    assert opened == ["https://www.amazon.in/s?k=earbuds"]
    assert "Amazon" in speech and "earbuds" in speech


def test_site_search_skill_opens_home_for_open():
    opened = []
    ok, speech = site_search.run("flipkart", kind="open", open_url=opened.append)
    assert ok
    assert opened == ["https://www.flipkart.com"]
    assert "Flipkart" in speech


def test_play_media_skill_routes_youtube_and_yt_music(monkeypatch, network_lookup_permission):
    from nikki.automation import web_actions

    called = []
    monkeypatch.setattr(web_actions, "play_song", lambda b, q: called.append(("ytm", q)))
    monkeypatch.setattr(web_actions, "open_youtube_search", lambda b, q: called.append(("yt", q)))

    ok1, _, spoke1 = play_media.run("youtube music", "believer")
    ok2, _, spoke2 = play_media.run("youtube", "believer")
    assert ok1 and spoke1 and ok2 and spoke2
    assert called == [("ytm", "believer"), ("yt", "believer")]
