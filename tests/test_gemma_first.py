"""Gemma, the on-device brain, answers chat first; a cloud brain is the fallback."""
from __future__ import annotations

import pytest

from nikki.ai import llm, local_brain


@pytest.mark.parametrize("mode, expected", [("local", ["gemma4-e2b", "cloud-pro"]), ("cloud", ["cloud-pro"])])
def test_gemma_answers_first_when_the_on_device_brain_is_on(monkeypatch, mode, expected):
    monkeypatch.setenv("NIKKI_LLM_BACKEND", mode)
    monkeypatch.setenv("NIKKI_LOCAL_LLM_MODEL", "gemma4-e2b")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://api.example/v1")
    monkeypatch.setenv("NIKKI_LLM_MODEL", "cloud-pro")
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "k")
    monkeypatch.setattr(local_brain, "ready", lambda: mode == "local")
    assert [e.model for e in llm._endpoints()] == expected
