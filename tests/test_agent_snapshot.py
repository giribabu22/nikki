from __future__ import annotations


from nikki.agent.agent_common import pick_results
from nikki.agent.danger import danger_reasons


def _by_name(snap, name):
    return next(r for r in snap["refs"] if r["name"] == name)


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
