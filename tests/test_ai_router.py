from __future__ import annotations

import pytest

from nikki.ai import llm, ollama_client, router

LOCAL = router.Endpoint("http://127.0.0.1:9379/v1", "gemma4-e2b", "local", True)
CLOUD = router.Endpoint("https://api.example/v1", "cloud-pro", "k", False)


@pytest.fixture
def tools_model(monkeypatch):
    monkeypatch.setattr(ollama_client, "tools_model", lambda: "qwen2.5:1.5b")


def test_router_picks_tools_model_first_for_tools_and_research(tools_model):
    def models(role, **kw):
        return [e.model for e in router.endpoints_for(role, other_endpoints=[LOCAL, CLOUD], **kw)]

    assert models("chat") == ["gemma4-e2b", "cloud-pro"]
    assert models("tools") == models("research") == ["qwen2.5:1.5b", "gemma4-e2b", "cloud-pro"]
    assert models("tools", allow_cloud=False) == ["qwen2.5:1.5b", "gemma4-e2b"]
    assert router.pick("cloud", other_endpoints=[LOCAL, CLOUD]) == CLOUD


def test_router_respects_no_tools_and_keep_alive(tools_model):
    from nikki.core import resources

    prof = resources.execution_profile()
    assert not router.tools_available(other_endpoints=[], no_tools_models={"qwen2.5:1.5b"})
    assert router.keep_alive_for("chat") == prof.chat_keep_alive
    assert router.keep_alive_for("tools") == prof.tools_keep_alive
    assert router.keep_alive_for("research") == prof.tools_keep_alive


def test_llm_delegates_to_router(tools_model, monkeypatch):
    monkeypatch.setattr(llm, "_other_endpoints", lambda: [LOCAL])
    assert [e.model for e in llm._endpoints()] == ["gemma4-e2b"]
    assert [e.model for e in llm._work_endpoints("tools")] == ["qwen2.5:1.5b", "gemma4-e2b"]
    assert llm.tools_available()


def test_the_one_model_limit_follows_low_memory_mode(monkeypatch):
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "true")
    assert router.one_model_limit() is True
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "false")
    assert router.one_model_limit() is False


def test_cloud_escalation_is_off_until_the_user_turns_it_on(monkeypatch):
    monkeypatch.delenv("NIKKI_AGENT_CLOUD_ESCALATE", raising=False)
    assert router.cloud_escalation_allowed() is False
    monkeypatch.setenv("NIKKI_AGENT_CLOUD_ESCALATE", "true")
    assert router.cloud_escalation_allowed() is True
