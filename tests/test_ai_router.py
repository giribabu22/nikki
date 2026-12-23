from __future__ import annotations

from nikki.ai import llm, router, smol_brain


def test_router_picks_tools_model_first_for_tools_and_research(monkeypatch):
    monkeypatch.setattr(smol_brain, "ready", lambda: True)
    monkeypatch.setattr(smol_brain, "base_url", lambda: "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(smol_brain, "model_id", lambda: "nikki-smollm2-360m")
    monkeypatch.setattr(smol_brain, "tools_model", lambda: "qwen2.5:1.5b")

    cloud = router.Endpoint("https://api.example/v1", "cloud-pro", "k", False)

    chat_list = router.endpoints_for("chat", other_endpoints=[cloud])
    assert [e.model for e in chat_list] == ["nikki-smollm2-360m", "cloud-pro"]

    tools_list = router.endpoints_for("tools", other_endpoints=[cloud])
    assert [e.model for e in tools_list] == ["qwen2.5:1.5b", "cloud-pro"]

    research_list = router.endpoints_for("research", other_endpoints=[cloud])
    assert [e.model for e in research_list] == ["qwen2.5:1.5b", "cloud-pro", "nikki-smollm2-360m"]

    assert router.pick("cloud", other_endpoints=[cloud]) == cloud
    assert router.pick("tools", other_endpoints=[cloud], allow_cloud=False).model == "qwen2.5:1.5b"


def test_router_respects_no_tools_and_keep_alive(monkeypatch):
    from nikki.core import resources

    monkeypatch.setattr(smol_brain, "ready", lambda: True)
    monkeypatch.setattr(smol_brain, "base_url", lambda: "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(smol_brain, "model_id", lambda: "nikki-smollm2-360m")
    monkeypatch.setattr(smol_brain, "tools_model", lambda: "bad-model")

    prof = resources.execution_profile()
    assert not router.tools_available(other_endpoints=[], no_tools_models={"bad-model"})
    assert router.keep_alive_for("chat") == prof.chat_keep_alive
    assert router.keep_alive_for("tools") == prof.tools_keep_alive
    assert router.keep_alive_for("research") == prof.tools_keep_alive


def test_llm_delegates_to_router(monkeypatch):
    monkeypatch.setattr(smol_brain, "ready", lambda: True)
    monkeypatch.setattr(smol_brain, "base_url", lambda: "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(smol_brain, "model_id", lambda: "nikki-smollm2-360m")
    monkeypatch.setattr(smol_brain, "tools_model", lambda: "qwen2.5:1.5b")
    monkeypatch.setattr(llm, "_other_endpoints", lambda: [])

    assert [e.model for e in llm._endpoints()] == ["nikki-smollm2-360m"]
    assert [e.model for e in llm._work_endpoints("tools")] == ["qwen2.5:1.5b"]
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
