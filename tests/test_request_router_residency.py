from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.ai import request_router as rr


def _fake_profile(
    *,
    name: str = "balanced",
    low_memory: bool = False,
    max_loaded_models: int = 2,
    router_keep_alive: str = "3m",
    router_num_ctx: int = 8192,
    gpu_free_needed_mb: int = 5500,
    warm_router_on_startup: bool = False,
    allow_cpu_router: bool = True,
) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        low_memory=low_memory,
        max_loaded_models=max_loaded_models,
        router_keep_alive=router_keep_alive,
        router_num_ctx=router_num_ctx,
        gpu_free_needed_mb=gpu_free_needed_mb,
        warm_router_on_startup=warm_router_on_startup,
        allow_cpu_router=allow_cpu_router,
    )


def test_default_keep_alive_constant_is_5m():
    assert rr.KEEP_ALIVE == "5m"


@pytest.mark.parametrize("profile,expected", [("low", "0"), ("balanced", "3m"), ("high", "5m")])
def test_keep_alive_follows_execution_profile(monkeypatch, profile, expected):
    monkeypatch.delenv("NIKKI_ROUTER_KEEP_ALIVE", raising=False)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", profile)
    assert rr.keep_alive() == expected


def test_keep_alive_honors_env_override_and_ignores_blank(monkeypatch):
    monkeypatch.setattr(rr.resources, "execution_profile", lambda: _fake_profile(router_keep_alive="3m"))
    monkeypatch.setenv("NIKKI_ROUTER_KEEP_ALIVE", "90s")
    assert rr.keep_alive() == "90s"
    monkeypatch.setenv("NIKKI_ROUTER_KEEP_ALIVE", "0")
    assert rr.keep_alive() == "0"
    monkeypatch.setenv("NIKKI_ROUTER_KEEP_ALIVE", "   ")
    assert rr.keep_alive() == "3m"


def test_ollama_chat_sends_profile_keep_alive_and_num_ctx(monkeypatch):
    monkeypatch.delenv("NIKKI_ROUTER_KEEP_ALIVE", raising=False)
    monkeypatch.delenv("NIKKI_ROUTER_NUM_CTX", raising=False)
    monkeypatch.setattr(
        rr.resources,
        "execution_profile",
        lambda: _fake_profile(name="low", low_memory=True, router_keep_alive="0", router_num_ctx=6144),
    )
    captured: dict = {}

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "CHAT"}}

    def _fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return _Resp()

    monkeypatch.setattr(rr.requests, "post", _fake_post)

    assert rr._ollama_chat("qwen2.5:7b-instruct", [{"role": "user", "content": "hi"}], [], 3.0) == {"content": "CHAT"}
    assert captured["json"]["keep_alive"] == "0"
    assert captured["json"]["keep_alive"] != "30m"
    assert captured["json"]["options"]["num_ctx"] == 6144


def test_warm_defers_when_startup_warm_disabled_unless_forced(monkeypatch):
    monkeypatch.delenv("NIKKI_ROUTER_KEEP_ALIVE", raising=False)
    monkeypatch.setattr(
        rr.resources,
        "execution_profile",
        lambda: _fake_profile(router_keep_alive="3m", warm_router_on_startup=False),
    )
    posted: list[tuple[str, dict]] = []
    events: list[tuple[str, dict]] = []

    def _fake_post(url, json=None, timeout=None):
        posted.append((url, dict(json or {})))
        return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(rr.requests, "post", _fake_post)
    monkeypatch.setattr(rr.debug_log, "log", lambda category, **fields: events.append((category, fields)))

    assert rr.warm("test-model-defer") is None
    assert posted == []
    assert any(cat == "ai_router" and fields.get("status") == "deferred" for cat, fields in events)

    ev = rr.warm("test-model-defer", force=True)
    assert ev is not None
    assert ev.wait(timeout=2.0)
    assert len(posted) == 1
    assert posted[0][0].endswith("/api/generate")
    assert posted[0][1] == {"model": "test-model-defer", "keep_alive": "3m"}


def test_evict_sends_keep_alive_zero_and_handles_missing_and_errors(monkeypatch):
    posted: list[tuple[str, dict, float]] = []

    class _Resp:
        def raise_for_status(self):
            pass

    def _fake_post(url, json=None, timeout=None):
        posted.append((url, dict(json or {}), timeout))
        return _Resp()

    monkeypatch.setattr(rr.requests, "post", _fake_post)

    assert rr.evict("qwen2.5:7b-instruct", timeout=2.5) is True
    assert posted == [(f"{rr.OLLAMA_URL}/api/generate", {"model": "qwen2.5:7b-instruct", "keep_alive": 0}, 2.5)]

    posted.clear()
    monkeypatch.setattr(rr, "router_model", lambda refresh=False: "")
    assert rr.evict() is False
    assert rr.evict("") is False
    assert posted == []

    def _boom_model(refresh=False):
        raise RuntimeError("no model lookup")

    monkeypatch.setattr(rr, "router_model", _boom_model)
    assert rr.evict() is False

    def _boom_post(url, json=None, timeout=None):
        raise ConnectionError("ollama down")

    monkeypatch.setattr(rr.requests, "post", _boom_post)
    assert rr.evict("qwen2.5:7b-instruct") is False

    class _HttpErr:
        def raise_for_status(self):
            raise RuntimeError("500")

    monkeypatch.setattr(rr.requests, "post", lambda *a, **k: _HttpErr())
    assert rr.evict("qwen2.5:7b-instruct") is False


def test_decide_skips_cpu_llm_routing_when_disallowed_and_no_gpu_room(monkeypatch):
    monkeypatch.setattr(
        rr.resources,
        "execution_profile",
        lambda: _fake_profile(name="low", low_memory=True, gpu_free_needed_mb=5500, allow_cpu_router=False),
    )
    monkeypatch.setattr(rr, "loaded_models", lambda: [])
    monkeypatch.setattr(rr, "gpu_free_mb", lambda: 1024)
    monkeypatch.setattr(rr.requests, "post", lambda *a, **k: pytest.fail("must not call ollama without GPU room"))

    assert rr.decide("do i need an umbrella", model="qwen2.5:7b-instruct", require_loaded=True) is None
    assert rr.recent()[0]["kind"] == "gpu_unavailable"


def test_decide_allows_mocked_chat_fn_even_when_cpu_router_disallowed(monkeypatch):
    monkeypatch.setattr(
        rr.resources,
        "execution_profile",
        lambda: _fake_profile(name="low", low_memory=True, gpu_free_needed_mb=5500, allow_cpu_router=False),
    )
    monkeypatch.setattr(rr, "gpu_free_mb", lambda: 0)
    monkeypatch.setattr(rr, "loaded_models", lambda: [])

    decision = rr.decide(
        "how are you doing",
        model="fake",
        chat_fn=lambda model, messages, tools, timeout: {"content": "CHAT"},
        require_loaded=False,
    )
    assert decision is not None
    assert decision.kind == "chat"
