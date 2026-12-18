from __future__ import annotations

import json

import pytest

from nikki.agent import search


class Resp:
    def __init__(self, status=200, data=None, bad_json=False):
        self.status_code = status
        self._data = data
        self._bad = bad_json

    def json(self):
        if self._bad:
            raise ValueError("not json")
        return self._data


def recorder(resp):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        if isinstance(resp, Exception):
            raise resp
        return resp

    return get, calls


BRAVE = {"web": {"results": [
    {"title": "NestJS Docker guide", "url": "https://docs.nestjs.com/recipes/docker", "description": "How to  run\nNest"},
    {"title": "Duplicate", "url": "https://docs.nestjs.com/recipes/docker#top", "description": ""},
    {"title": "Router admin", "url": "http://192.168.1.1/admin", "description": "private"},
    {"title": "Local file", "url": "file:///C:/secrets.txt", "description": ""},
    {"title": "Blog", "url": "https://blog.example.com/nest", "description": "x" * 500},
]}}


@pytest.mark.usefixtures("network_lookup_permission")
def test_brave_results_are_filtered_numbered_and_clipped():
    get, calls = recorder(Resp(200, BRAVE))
    out = search.api_search("nestjs docker", search.SearchConfig("brave"), get=get, key="k123")
    assert [r["url"] for r in out] == ["https://docs.nestjs.com/recipes/docker", "https://blog.example.com/nest"]
    assert [r["i"] for r in out] == [1, 2]
    assert out[0]["snippet"] == "How to run Nest"
    assert len(out[1]["snippet"]) == 200
    url, kwargs = calls[0]
    assert url == search.BRAVE_URL
    assert kwargs["headers"]["X-Subscription-Token"] == "k123"
    assert kwargs["params"]["q"] == "nestjs docker"


def test_brave_without_key_says_where_to_add_it():
    get, calls = recorder(Resp(200, BRAVE))
    with pytest.raises(search.SearchError) as err:
        search.api_search("q", search.SearchConfig("brave"), get=get, key="")
    assert err.value.code == "no_key" and "Hub" in err.value.message
    assert not calls


@pytest.mark.parametrize("resp, code", [
    (Resp(401, {}), "search_refused"),
    (Resp(429, {}), "search_limited"),
    (Resp(500, {}), "search_refused"),
    (Resp(200, bad_json=True), "search_bad_reply"),
    (ConnectionError("down"), "search_unreachable"),
])
@pytest.mark.usefixtures("network_lookup_permission")
def test_brave_failures_become_search_errors(resp, code):
    get, _ = recorder(resp)
    with pytest.raises(search.SearchError) as err:
        search.api_search("q", search.SearchConfig("brave"), get=get, key="k")
    assert err.value.code == code


@pytest.mark.usefixtures("network_lookup_permission")
def test_searxng_uses_json_format_on_its_own_address():
    data = {"results": [{"title": "Result", "url": "https://example.org/a", "content": "snippet"}]}
    get, calls = recorder(Resp(200, data))
    out = search.api_search("q", search.SearchConfig("searxng", "http://localhost:8080"), get=get)
    assert out == [{"i": 1, "title": "Result", "url": "https://example.org/a", "snippet": "snippet"}]
    assert calls[0][0] == "http://localhost:8080/search"
    assert calls[0][1]["params"] == {"q": "q", "format": "json"}


def test_searxng_needs_an_address():
    with pytest.raises(search.SearchError) as err:
        search.api_search("q", search.SearchConfig("searxng", ""), get=lambda *a, **k: None)
    assert err.value.code == "no_url"


@pytest.mark.parametrize("raw, kept", [
    ("https://searx.example.org/", "https://searx.example.org"),
    ("http://localhost:8080", "http://localhost:8080"),
    ("http://127.0.0.1:8888/", "http://127.0.0.1:8888"),
    ("http://searx.example.org", ""),
    ("http://192.168.1.5:8080", ""),
    ("ftp://localhost", ""),
    ("", ""),
])
def test_searxng_address_rules(raw, kept):
    assert search.clean_searxng_url(raw) == kept


def test_config_round_trip_and_bad_values(tmp_path):
    path = tmp_path / "search_provider.json"
    assert search.load_config(path) == search.SearchConfig()
    search.save_config(search.SearchConfig("searxng", "https://s.example.org"), path)
    assert search.load_config(path) == search.SearchConfig("searxng", "https://s.example.org")
    path.write_text(json.dumps({"provider": "google", "searxng_url": "http://evil.example"}), encoding="utf-8")
    assert search.load_config(path) == search.SearchConfig("browser", "")
    path.write_text("{not json", encoding="utf-8")
    assert search.load_config(path) == search.SearchConfig()


def test_empty_query_and_browser_provider_are_refused():
    with pytest.raises(search.SearchError):
        search.api_search("  ", search.SearchConfig("brave"), get=lambda *a, **k: None, key="k")
    with pytest.raises(search.SearchError) as err:
        search.api_search("q", search.SearchConfig("browser"), get=lambda *a, **k: None)
    assert err.value.code == "not_api"
