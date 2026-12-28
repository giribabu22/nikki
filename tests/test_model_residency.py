"""P5-R5 tests: unified hardware signal, Ollama residency, router keep-alive, SmolLM preload guard."""
from __future__ import annotations

import pytest
import requests

from nikki.ai import local_brain, ollama_manager as om, router, smol_brain
from nikki.core import resources


class _FakeResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code


@pytest.mark.parametrize(
    ("ram_gb", "free_gb", "expected"),
    [
        (8.0, 4.0, True),
        (10.0, 6.0, False),
        (16.0, 8.0, False),
        (32.0, 16.0, False),
    ],
)
def test_low_memory_follows_execution_profile_ram_tiers(monkeypatch, ram_gb, free_gb, expected):
    monkeypatch.delenv("NIKKI_LOW_MEMORY", raising=False)
    monkeypatch.delenv("NIKKI_PERFORMANCE_PROFILE", raising=False)
    monkeypatch.setattr(resources, "total_ram_gb", lambda: ram_gb)
    monkeypatch.setattr(resources, "available_ram_gb", lambda: free_gb)
    assert om.low_memory() is expected


def test_low_memory_honors_env_override(monkeypatch):
    monkeypatch.delenv("NIKKI_PERFORMANCE_PROFILE", raising=False)
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 32.0)
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 16.0)
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "true")
    assert om.low_memory() is True

    monkeypatch.setattr(resources, "total_ram_gb", lambda: 8.0)
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 4.0)
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "false")
    assert om.low_memory() is False


def test_server_env_sets_max_loaded_models_and_honors_override(monkeypatch):
    monkeypatch.delenv("NIKKI_LOW_MEMORY", raising=False)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "high")
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 6.0)
    env = om.server_env({})
    assert env["OLLAMA_NUM_PARALLEL"] == "1"
    assert env["OLLAMA_MAX_LOADED_MODELS"] == "1"

    overridden = om.server_env({"OLLAMA_MAX_LOADED_MODELS": "3", "OLLAMA_NUM_PARALLEL": "2"})
    assert overridden["OLLAMA_MAX_LOADED_MODELS"] == "3"
    assert overridden["OLLAMA_NUM_PARALLEL"] == "2"

    # Explicit custom profile value is propagated when user does not override.
    custom = resources.execution_profile_for(32.0, 16.0, forced_profile="high")
    monkeypatch.setattr(resources, "execution_profile", lambda: resources.ExecutionProfile(
        **{**custom.__dict__, "max_loaded_models": 2},
    ))
    assert om.server_env({})["OLLAMA_MAX_LOADED_MODELS"] == "2"
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "true")
    assert om.server_env({})["OLLAMA_MAX_LOADED_MODELS"] == "1"


def test_unload_model_success_strips_v1_and_sends_keep_alive_zero(monkeypatch):
    calls = []

    def fake_post(url, json=None, timeout=None):
        calls.append((url, json, timeout))
        return _FakeResponse(200)

    monkeypatch.setattr(om.requests, "post", fake_post)
    assert om.unload_model("qwen2.5:3b", base_url="http://127.0.0.1:11434/v1/", timeout=2.5) is True
    assert calls == [("http://127.0.0.1:11434/api/generate", {"model": "qwen2.5:3b", "keep_alive": 0}, 2.5)]


def test_unload_model_handles_http_error_exception_and_empty_name(monkeypatch):
    called = []

    def fake_http_error(url, json=None, timeout=None):
        called.append(url)
        return _FakeResponse(500)

    monkeypatch.setattr(om.requests, "post", fake_http_error)
    assert om.unload_model("qwen2.5:3b") is False
    assert len(called) == 1

    def fake_boom(url, json=None, timeout=None):
        raise requests.ConnectionError("ollama down")

    monkeypatch.setattr(om.requests, "post", fake_boom)
    assert om.unload_model("qwen2.5:3b") is False

    called.clear()
    monkeypatch.setattr(om.requests, "post", fake_http_error)
    assert om.unload_model("") is False
    assert om.unload_model("   ") is False
    assert called == []


@pytest.mark.parametrize(
    ("profile_name", "chat_ka", "tools_ka"),
    [
        ("low", "2m", "1m"),
        ("balanced", "5m", "3m"),
        ("high", "15m", "5m"),
    ],
)
def test_router_keep_alive_for_tracks_execution_profile(monkeypatch, profile_name, chat_ka, tools_ka):
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", profile_name)
    assert router.keep_alive_for("chat") == chat_ka
    assert router.keep_alive_for("chat") != "30m"
    assert router.keep_alive_for("tools") == tools_ka
    assert router.keep_alive_for("work") == tools_ka
    assert router.keep_alive_for("research") == tools_ka
    assert router.keep_alive_for("unknown") == "5m"


def test_router_one_model_limit_tracks_profile_and_override(monkeypatch):
    monkeypatch.delenv("NIKKI_LOW_MEMORY", raising=False)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "high")
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 6.0)
    assert router.one_model_limit() is True

    custom = resources.execution_profile_for(32.0, 16.0, forced_profile="high")
    monkeypatch.setattr(resources, "execution_profile", lambda: resources.ExecutionProfile(
        **{**custom.__dict__, "max_loaded_models": 2},
    ))
    assert router.one_model_limit() is False

    monkeypatch.setenv("NIKKI_LOW_MEMORY", "true")
    assert router.one_model_limit() is True
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "false")
    assert router.one_model_limit() is False


@pytest.mark.parametrize(
    ("mode", "is_ready", "smol_on", "expected"),
    [
        ("local", True, True, False),
        ("local", False, True, True),
        ("cloud", True, True, True),
        ("cloud", False, True, True),
        ("hybrid", True, True, True),
        ("hybrid", False, True, True),
        ("cloud", False, False, False),
    ],
)
def test_smol_brain_should_preload(monkeypatch, mode, is_ready, smol_on, expected):
    monkeypatch.setattr(local_brain, "mode", lambda: mode)
    monkeypatch.setattr(local_brain, "ready", lambda: is_ready)
    monkeypatch.setattr(smol_brain, "enabled", lambda: smol_on)
    assert smol_brain.should_preload() is expected


def test_smol_brain_recheck_skips_ollama_start_when_local_brain_healthy(monkeypatch):
    monkeypatch.setattr(local_brain, "mode", lambda: "local")
    monkeypatch.setattr(local_brain, "ready", lambda: True)
    started = []
    smol_brain._ready.clear()

    ticks = iter([True, False])
    monkeypatch.setattr(smol_brain, "enabled", lambda: next(ticks))
    monkeypatch.setattr(smol_brain.time, "sleep", lambda _s: None)
    monkeypatch.setattr(om, "start_ollama", lambda *a, **k: started.append(True) or (True, "ok"))

    smol_brain._recheck()
    assert started == []
    assert not smol_brain._ready.is_set()
