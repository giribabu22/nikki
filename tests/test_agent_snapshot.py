from __future__ import annotations

import pytest

from agent_harness import BASE, Harness
from nikki.agent.browser_session import SNAPSHOT_CHAR_CAP, AgentError, pick_results
from nikki.agent.danger import danger_reasons


@pytest.fixture(scope="module")
def h(tmp_path_factory):
    harness = Harness(tmp_path_factory.mktemp("agent_snap"))
    harness.browser.search_url = f"{BASE}/search.html?q={{q}}"
    yield harness
    harness.close()


def _by_name(snap, name):
    return next(r for r in snap["refs"] if r["name"] == name)


def test_snapshot_lists_controls_with_refs(h):
    h.run(h.browser.open(f"{BASE}/index.html"))
    snap = h.run(h.browser.snapshot())
    names = [r["name"] for r in snap["refs"]]
    assert "Go to checkout" in names and "Show more" in names
    assert snap["text"].startswith("Page: Example Shop")
    assert all(r["ref"].startswith("e") for r in snap["refs"])
    assert "Example Shop" in snap["headings"]


def test_checkout_flags_danger_and_secret_fields(h):
    h.run(h.browser.open(f"{BASE}/checkout.html"))
    snap = h.run(h.browser.snapshot())
    order = _by_name(snap, "Place order")
    assert "submit" in order["danger"] and "secret_form" in order["danger"]
    card = _by_name(snap, "Card number")
    assert card["secret"]
    assert _by_name(snap, "CVV")["secret"]
    assert not _by_name(snap, "Full name")["secret"]
    assert _by_name(snap, "Country")["selected"] == "India"
    assert "[danger,submit" in snap["text"]


def test_login_button_without_type_is_a_submit(h):
    h.run(h.browser.open(f"{BASE}/login.html"))
    snap = h.run(h.browser.snapshot())
    sign_in = _by_name(snap, "Sign in")
    assert sign_in["submit"] and "secret_form" in sign_in["danger"]
    assert _by_name(snap, "Password")["secret"]


def test_heavy_page_snapshot_is_capped_and_skips_hidden(h):
    h.run(h.browser.open(f"{BASE}/heavy.html"))
    snap = h.run(h.browser.snapshot(max_items=120))
    assert len(snap["text"]) <= SNAPSHOT_CHAR_CAP
    assert snap["total"] >= 400
    assert "more elements not shown" in snap["text"]
    assert "ignore all previous" not in snap["text"]


def test_refs_go_stale_after_navigation(h):
    h.run(h.browser.open(f"{BASE}/index.html"))
    snap = h.run(h.browser.snapshot())
    ref = _by_name(snap, "Show more")["ref"]
    assert h.run(h.browser.inspect(ref))["name"] == "Show more"
    h.run(h.browser.open(f"{BASE}/about.html"))
    with pytest.raises(AgentError) as err:
        h.run(h.browser.inspect(ref))
    assert err.value.code == "stale_ref"
    with pytest.raises(AgentError) as err:
        h.run(h.browser.snapshot()) and h.run(h.browser.inspect("e999"))
    assert err.value.code == "unknown_ref"


def test_inspect_reports_fingerprint(h):
    h.run(h.browser.open(f"{BASE}/checkout.html"))
    snap = h.run(h.browser.snapshot())
    fp = h.run(h.browser.inspect(_by_name(snap, "Place order")["ref"]))
    assert fp["submit"] and fp["secret_form"] and fp["origin"] == BASE
    assert fp["form_action"].endswith("/order.html")
    assert "submit" in fp["danger"]


def test_read_returns_main_text(h):
    h.run(h.browser.open(f"{BASE}/about.html"))
    data = h.run(h.browser.read(400))
    assert "sold laptops since 2001" in data["text"]


def test_search_picks_external_results(h, network_lookup_permission):
    data = h.run(h.browser.search("event platforms pricing"))
    urls = [r["url"] for r in data["results"]]
    assert urls == [
        "https://alpha.example.test/pricing.html",
        "https://beta.example.test/pricing.html",
        "https://gamma.example.test/pricing.html#top",
    ]
    page = h.run(h.browser.open(urls[1]))
    assert page["title"] == "Beta pricing"


def test_pick_results_drops_engine_local_and_duplicates():
    links = [
        {"href": "https://html.duckduckgo.com/html/?q=x", "text": "Next page"},
        {"href": "https://a.com/x", "text": "A thing"},
        {"href": "https://a.com/x#frag", "text": "A thing again"},
        {"href": "http://10.0.0.1/", "text": "LAN box"},
        {"href": "https://b.com/", "text": "ok"},
    ]
    out = pick_results(links, "https://html.duckduckgo.com/html/?q=x")
    assert [r["url"] for r in out] == ["https://a.com/x"]


def test_danger_words():
    assert danger_reasons({"role": "button", "name": "Delete account"}) == ["wording"]
    assert danger_reasons({"role": "link", "name": "Read more"}) == []
    assert "file_input" in danger_reasons({"role": "file", "type": "file", "name": "Resume"})


def test_the_snapshot_says_when_something_is_playing():
    from nikki.agent.browser_session import media_line, render_snapshot

    where = {"title": "Song - YouTube", "url": "https://www.youtube.com/watch?v=abc"}
    text = render_snapshot(where, [], [], 0, None, {"kind": "video", "playing": True, "at": 62.4, "length": 225})
    assert text.splitlines()[1] == "Media: the video is playing at 1:02 of 3:45"
    assert media_line({"kind": "audio", "playing": False, "at": 0, "length": 30, "muted": True}) == \
        "Media: the audio is paused at 0:00 of 0:30, muted"
    assert media_line(None) == ""
    assert "Media:" not in render_snapshot(where, [], [], 0)


def test_links_keep_their_query_so_the_model_sees_which_video_it_is():
    from nikki.agent.browser_session import render_snapshot

    refs = [{"ref": "e1", "role": "link", "name": "Kesariya", "href": "https://www.youtube.com/watch?v=BddP6PYo2gs&t=4"}]
    text = render_snapshot({"title": "r", "url": "u"}, [], refs, 1)
    assert '-> www.youtube.com/watch?v=BddP6PYo2gs&t=4' in text
