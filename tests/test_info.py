"""Tests for nikki/companion/info.py's who_is() -- rewritten to use Wikipedia's REST
summary API (stable, documented, no key) instead of scraping Google's
search-result HTML for a CSS class Google renames often enough that lookup
was effectively broken more often than not."""
import pytest
import requests

from nikki.companion import info
from nikki.interaction import tts


class _FakeResponse:
    def __init__(self, status_code=200, json_data=None):
        self.status_code = status_code
        self._json_data = json_data or {}

    def raise_for_status(self):
        if self.status_code >= 400 and self.status_code != 404:
            raise requests.HTTPError(f"status {self.status_code}")

    def json(self):
        return self._json_data


def _say_recorder(monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text: said.append(text))
    monkeypatch.setattr(info, "tts", tts)
    return said


@pytest.mark.usefixtures("network_lookup_permission")
def test_who_is_speaks_the_extract_on_success(monkeypatch):
    said = _say_recorder(monkeypatch)
    monkeypatch.setattr(
        info.requests,
        "get",
        lambda *a, **kw: _FakeResponse(200, {"type": "standard", "extract": "Mars is the fourth planet."}),
    )
    result = info.who_is("mars")
    assert result == "Mars is the fourth planet."
    assert said == ["Mars is the fourth planet."]


@pytest.mark.usefixtures("network_lookup_permission")
def test_who_is_not_found_speaks_a_clear_miss(monkeypatch):
    said = _say_recorder(monkeypatch)
    monkeypatch.setattr(info.requests, "get", lambda *a, **kw: _FakeResponse(404))
    result = info.who_is("qwzxnotarealperson")
    assert result is None
    assert "couldn't find" in said[0].lower()


@pytest.mark.usefixtures("network_lookup_permission")
def test_who_is_disambiguation_asks_to_be_more_specific(monkeypatch):
    said = _say_recorder(monkeypatch)
    monkeypatch.setattr(
        info.requests,
        "get",
        lambda *a, **kw: _FakeResponse(200, {"type": "disambiguation", "extract": ""}),
    )
    result = info.who_is("mercury")
    assert result is None
    assert "more specific" in said[0].lower()


@pytest.mark.usefixtures("network_lookup_permission")
def test_who_is_empty_query_does_not_call_the_network(monkeypatch):
    said = _say_recorder(monkeypatch)

    def _boom(*a, **kw):
        raise AssertionError("should not make a request for an empty query")

    monkeypatch.setattr(info.requests, "get", _boom)
    result = info.who_is("   ")
    assert result is None
    assert said == ["Who?"]


@pytest.mark.usefixtures("network_lookup_permission")
def test_who_is_network_failure_is_graceful(monkeypatch):
    said = _say_recorder(monkeypatch)

    def _raise(*a, **kw):
        raise requests.ConnectionError("no network")

    monkeypatch.setattr(info.requests, "get", _raise)
    result = info.who_is("mars")
    assert result is None
    assert "failed" in said[0].lower()


class _FakeTranslator:
    def __init__(self, result=None, exc=None):
        self._result = result
        self._exc = exc

    def __call__(self, source, target):
        return self

    def translate(self, word):
        if self._exc is not None:
            raise self._exc
        return self._result


@pytest.mark.usefixtures("network_lookup_permission")
def test_translate_speaks_the_result_on_success(monkeypatch):
    said = _say_recorder(monkeypatch)
    monkeypatch.setattr(info, "GoogleTranslator", _FakeTranslator(result="Hola"))
    result = info.translate("hello")
    assert result == "Hola"
    assert said == ["Hola"]


@pytest.mark.usefixtures("network_lookup_permission")
def test_translate_empty_word_does_not_call_the_service(monkeypatch):
    said = _say_recorder(monkeypatch)

    def _boom(*a, **kw):
        raise AssertionError("should not call the translator for an empty word")

    monkeypatch.setattr(info, "GoogleTranslator", _boom)
    result = info.translate("   ")
    assert result is None
    assert said == ["Translate what?"]


@pytest.mark.usefixtures("network_lookup_permission")
def test_translate_network_failure_has_a_distinct_actionable_message(monkeypatch):
    said = _say_recorder(monkeypatch)
    monkeypatch.setattr(
        info, "GoogleTranslator", _FakeTranslator(exc=requests.exceptions.ConnectionError("no network"))
    )
    result = info.translate("hello")
    assert result is None
    assert "connection" in said[0].lower()


@pytest.mark.usefixtures("network_lookup_permission")
def test_translate_service_failure_gets_a_generic_but_distinct_message(monkeypatch):
    said = _say_recorder(monkeypatch)
    monkeypatch.setattr(info, "GoogleTranslator", _FakeTranslator(exc=ValueError("unsupported language")))
    result = info.translate("hello")
    assert result is None
    assert "couldn't translate" in said[0].lower()
    assert "connection" not in said[0].lower()


@pytest.mark.usefixtures("network_lookup_permission")
def test_translate_empty_result_speaks_a_clear_miss(monkeypatch):
    said = _say_recorder(monkeypatch)
    monkeypatch.setattr(info, "GoogleTranslator", _FakeTranslator(result=""))
    result = info.translate("hello")
    assert result is None
    assert "couldn't translate" in said[0].lower()
