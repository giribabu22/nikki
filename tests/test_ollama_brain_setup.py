"""Startup brain preparation for a local Ollama (ollama_manager.prepare_brain)."""
from __future__ import annotations

from nikki.ai import ollama_manager as om

GB = 1024**3
INSTALLED = [
    {"name": "gemma3:4b", "size_bytes": int(3.3 * GB)},
    {"name": "mistral:7b-instruct", "size_bytes": int(4.1 * GB)},
    {"name": "qwen2.5:7b-instruct", "size_bytes": int(4.7 * GB)},
    {"name": "qwen2.5:14b-instruct", "size_bytes": int(9.0 * GB)},
    {"name": "mxbai-embed-large:latest", "size_bytes": int(0.7 * GB)},
]


def test_is_ollama_url():
    assert om.is_ollama_url("http://127.0.0.1:11434/v1")
    assert om.is_ollama_url("http://localhost:11434")
    assert not om.is_ollama_url("https://openrouter.ai/api/v1")
    assert not om.is_ollama_url("http://127.0.0.1:1234/v1")  # LM Studio


def test_installed_configured_models_are_kept_in_order():
    assert om.choose_models(["mistral:7b-instruct", "gemma3:4b"], INSTALLED) == ["mistral:7b-instruct", "gemma3:4b"]


def test_untagged_name_matches_latest():
    assert om.choose_models(["llama3.2"], [{"name": "llama3.2:latest", "size_bytes": GB}]) == ["llama3.2"]


def test_missing_model_falls_back_to_largest_fast_chat_model():
    # llama3.2 isn't pulled: the 7B (under the size cap) wins over the 14B; embed models never chat
    assert om.choose_models(["llama3.2"], INSTALLED) == ["qwen2.5:7b-instruct"]


def test_only_big_models_picks_smallest():
    big = [{"name": "a:70b", "size_bytes": 40 * GB}, {"name": "b:14b", "size_bytes": 9 * GB}]
    assert om.choose_models([], big) == ["b:14b"]


def test_nothing_that_can_chat():
    assert om.choose_models(["llama3.2"], [{"name": "mxbai-embed-large:latest", "size_bytes": GB}]) == []


def test_prepare_brain_swaps_env_model(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "cloud")
    monkeypatch.setenv("NIKKI_LLM_MODEL", "llama3.2")
    monkeypatch.setattr(om, "start_ollama", lambda base: (True, "ok"))
    monkeypatch.setattr(om, "list_models_detailed", lambda base: INSTALLED)
    status = om.prepare_brain()
    assert "using qwen2.5:7b-instruct" in status
    assert om.os.environ["NIKKI_LLM_MODEL"] == "qwen2.5:7b-instruct"


def test_prepare_brain_skips_non_ollama(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setattr(om, "start_ollama", lambda base: (_ for _ in ()).throw(AssertionError("must not start")))
    assert om.prepare_brain() == "brain: not using Ollama"


def test_prepare_brain_never_raises(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "cloud")
    monkeypatch.setattr(om, "start_ollama", lambda base: 1 / 0)
    assert "failed" in om.prepare_brain()
