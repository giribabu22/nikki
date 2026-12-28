import subprocess

import hashlib
import pytest
import requests

from nikki.ai import llm, local_brain, ollama_manager as om, smol_brain


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    smol_brain._ready.clear()
    monkeypatch.setattr(smol_brain, "_model_name", "")
    monkeypatch.setattr(smol_brain, "_tools_model", "")
    monkeypatch.delenv("NIKKI_TOOLS_MODEL", raising=False)
    monkeypatch.setattr(smol_brain, "_setup_allowed", lambda: True)
    monkeypatch.setattr(smol_brain, "_tell", lambda *a: None)
    monkeypatch.delenv("NIKKI_SMOLLM", raising=False)
    monkeypatch.delenv("NIKKI_SMOLLM_MODEL", raising=False)
    monkeypatch.setattr(smol_brain, "DEFAULT_MODEL", "smollm2:360m")
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "false")
    llm._no_tools_models.clear()
    yield
    smol_brain._ready.clear()


def _fake_ollama(monkeypatch, *, installed=True, models=(), install_ok=True, create_ok=True, detailed=()):
    calls = []
    state = {"installed": installed, "models": list(models)}
    monkeypatch.setattr(om, "list_models_detailed", lambda *a: list(detailed))

    def install(progress=None):
        calls.append("install")
        state["installed"] = install_ok
        return install_ok, "ok" if install_ok else "network down"

    def pull(tag, progress_cb=None):
        calls.append(("pull", tag))
        state["models"].append(tag)
        return True, "ok"

    def create(name, from_tag, params):
        calls.append(("create", name, from_tag, params))
        if create_ok:
            state["models"].append(f"{name}:latest")
        return create_ok, "ok"

    monkeypatch.setattr(om, "is_installed", lambda: state["installed"])
    monkeypatch.setattr(om, "install_ollama", install)
    monkeypatch.setattr(om, "start_ollama", lambda *a: (calls.append("start") or True, "running"))
    monkeypatch.setattr(om, "list_models", lambda *a: list(state["models"]))
    monkeypatch.setattr(om, "pull_model", pull)
    monkeypatch.setattr(om, "create_model", create)
    return calls


def test_a_bare_laptop_gets_ollama_the_model_and_a_big_context(monkeypatch):
    calls = _fake_ollama(monkeypatch, installed=False)
    status = smol_brain.ensure()
    assert calls[:3] == ["install", "start", ("pull", "smollm2:360m")]
    assert calls[3] == ("create", "nikki-smollm2-360m", "smollm2:360m", {"num_ctx": smol_brain.CONTEXT_TOKENS})
    assert smol_brain.ready() and smol_brain.model_id() == "nikki-smollm2-360m"
    assert status.startswith("smollm: ready (nikki-smollm2-360m); no installed model can call tools")


def test_an_already_set_up_laptop_installs_nothing(monkeypatch):
    calls = _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"])
    smol_brain.ensure()
    assert calls == ["start"]
    assert smol_brain.ready()


def test_without_the_bigger_context_copy_it_still_uses_the_plain_model(monkeypatch):
    _fake_ollama(monkeypatch, models=["smollm2:360m"], create_ok=False)
    smol_brain.ensure()
    assert smol_brain.ready() and smol_brain.model_id() == "smollm2:360m"


def test_a_failed_install_leaves_the_other_brains_in_charge(monkeypatch):
    _fake_ollama(monkeypatch, installed=False, install_ok=False)
    status = smol_brain.ensure()
    assert not smol_brain.ready()
    assert "couldn't install Ollama" in status and "network down" in status


def test_it_can_be_turned_off(monkeypatch):
    calls = _fake_ollama(monkeypatch, installed=False)
    monkeypatch.setenv("NIKKI_SMOLLM", "false")
    assert smol_brain.ensure().startswith("smollm: off")
    assert calls == [] and not smol_brain.ready()


def test_another_tag_can_be_chosen(monkeypatch):
    calls = _fake_ollama(monkeypatch)
    monkeypatch.setenv("NIKKI_SMOLLM_MODEL", "smollm2:1.7b")
    smol_brain.ensure()
    assert ("pull", "smollm2:1.7b") in calls
    assert smol_brain.model_id() == "nikki-smollm2-1.7b"


def test_smollm_answers_before_every_other_brain(monkeypatch):
    _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"])
    smol_brain.ensure()
    monkeypatch.setattr(local_brain, "ready", lambda: True)
    monkeypatch.setattr(llm, "_cloud_available", lambda: True)
    monkeypatch.setattr(llm, "_config", lambda: ("https://cloud.example/v1", "m", "key"))
    monkeypatch.setattr(llm, "_cloud_models", lambda: ["cloud-model"])
    endpoints = llm._endpoints()
    assert endpoints[0] == llm._Endpoint(om.DEFAULT_OLLAMA_API_URL, "nikki-smollm2-360m", "ollama", True)
    assert endpoints[1].base_url == local_brain.base_url()
    assert endpoints[2].model == "cloud-model"
    assert llm.available()


class _Resp:
    def __init__(self, status):
        self.status_code = status


def test_a_model_without_tool_support_is_skipped_for_tool_calls(monkeypatch):
    _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"])
    smol_brain.ensure()
    monkeypatch.setattr(llm, "_other_endpoints", lambda: [llm._Endpoint("https://cloud.example/v1", "c", "k", False)])
    tried = []

    def fake_at(endpoint, payload, timeout, action):
        tried.append(endpoint.model)
        if smol_brain.is_endpoint(endpoint.base_url):
            llm._note_http_error(endpoint, requests.HTTPError(response=_Resp(400)), action)
            return None
        return {"content": "done"}

    monkeypatch.setattr(llm, "_complete_message_at", fake_at)
    assert llm.chat_with_tools([], []) == {"content": "done"}
    assert llm.chat_with_tools([], []) == {"content": "done"}
    assert tried == ["nikki-smollm2-360m", "c", "c"]


GB = 1024**3
INSTALLED = [
    {"name": "smollm2:360m", "size_bytes": int(0.7 * GB), "capabilities": ["completion"]},
    {"name": "nikki-smollm2-360m:latest", "size_bytes": int(0.7 * GB), "capabilities": ["completion"]},
    {"name": "qwen2.5:3b", "size_bytes": int(1.9 * GB), "capabilities": ["completion", "tools"]},
    {"name": "qwen2.5:7b-instruct", "size_bytes": int(4.7 * GB), "capabilities": ["completion", "tools"]},
    {"name": "qwen2.5:14b-instruct", "size_bytes": int(9.0 * GB), "capabilities": ["completion", "tools"]},
    {"name": "gemma3:4b", "size_bytes": int(3.3 * GB), "capabilities": ["completion"]},
    {"name": "mxbai-embed-large:latest", "size_bytes": int(0.6 * GB), "capabilities": ["embedding"]},
]


def test_the_tools_model_is_the_largest_fast_one_that_can_call_tools():
    assert om.choose_tools_model(INSTALLED) == "qwen2.5:7b-instruct"
    assert om.choose_tools_model(INSTALLED, "qwen2.5:3b") == "qwen2.5:3b"
    assert om.choose_tools_model(INSTALLED, "llama3.1:8b") == "qwen2.5:7b-instruct"
    assert om.choose_tools_model(INSTALLED[:2]) == ""
    assert om.choose_tools_model([{"name": "qwen2.5:14b-instruct", "size_bytes": 9 * GB, "capabilities": ["tools"]}]) == "qwen2.5:14b-instruct"


def test_an_older_ollama_without_capabilities_is_judged_by_family():
    assert om.can_call_tools({"name": "llama3.1:8b"})
    assert not om.can_call_tools({"name": "smollm2:360m"})
    assert not om.can_call_tools({"name": "qwen2.5:3b", "capabilities": ["completion"]})


def _ready_with_tools(monkeypatch, cloud=()):
    _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"], detailed=INSTALLED)
    status = smol_brain.ensure()
    monkeypatch.setattr(llm, "_other_endpoints", lambda: list(cloud))
    return status


def test_tool_calls_and_agent_work_go_to_the_tools_model_and_chat_stays_on_smollm(monkeypatch):
    cloud = llm._Endpoint("https://cloud.example/v1", "c", "k", False)
    status = _ready_with_tools(monkeypatch, [cloud])
    assert status.endswith("tools: qwen2.5:7b-instruct")
    tools = [e.model for e in llm._work_endpoints("tools")]
    work = [e.model for e in llm._work_endpoints("work")]
    assert tools == ["qwen2.5:7b-instruct", "c"]
    assert work == ["qwen2.5:7b-instruct", "c", "nikki-smollm2-360m"]
    assert llm._endpoints()[0].model == "nikki-smollm2-360m"


def test_the_tools_model_gets_the_full_prompt_not_smollms(monkeypatch):
    _ready_with_tools(monkeypatch)
    seen = []

    def fake_at(endpoint, payload, timeout, action):
        seen.append((endpoint.model, payload["messages"][0]["content"], action))
        return {"content": "ok"}

    monkeypatch.setattr(llm, "_complete_message_at", fake_at)
    system = [{"role": "system", "content": llm._STRUCTURED_SYSTEM_PROMPT + " tail"}]
    llm.chat_with_tools(system, [])
    llm.chat(system, work=True)
    llm.chat(system)
    assert seen[0] == ("qwen2.5:7b-instruct", system[0]["content"], "tools")
    assert seen[1] == ("qwen2.5:7b-instruct", system[0]["content"], "work")
    assert seen[2][0] == "nikki-smollm2-360m" and seen[2][1].startswith(llm._SMALL_SYSTEM_PROMPT)


def test_an_ollama_model_in_the_cloud_slot_that_refuses_tools_is_skipped(monkeypatch):
    slot = llm._Endpoint(om.DEFAULT_OLLAMA_API_URL, "smollm2:360m", "local", False)
    _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"])
    smol_brain.ensure()
    monkeypatch.setattr(llm, "_other_endpoints", lambda: [slot])
    llm._note_http_error(slot, requests.HTTPError(response=_Resp(400)), "tools")
    assert "smollm2:360m" in llm._no_tools_models
    assert [e.model for e in llm._work_endpoints("tools")] == ["nikki-smollm2-360m"]


def test_tools_are_available_only_through_a_brain_other_than_smollm(monkeypatch):
    _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"])
    smol_brain.ensure()
    monkeypatch.setattr(llm, "_other_endpoints", lambda: [])
    assert not llm.tools_available()
    monkeypatch.setattr(smol_brain, "_tools_model", "qwen2.5:3b")
    assert llm.tools_available()


def test_a_dead_ollama_is_routed_around(monkeypatch):
    _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"])
    smol_brain.ensure()
    monkeypatch.setattr(smol_brain, "_setup_allowed", lambda: False)
    local_marks = []
    monkeypatch.setattr(local_brain, "mark_unhealthy", lambda: local_marks.append(True))
    llm._mark_local_unhealthy(llm._Endpoint(om.DEFAULT_OLLAMA_API_URL, "x", "ollama", True))
    assert not smol_brain.ready() and local_marks == []


def test_prepare_brain_reports_smollm_first(monkeypatch):
    _fake_ollama(monkeypatch, models=["smollm2:360m", "nikki-smollm2-360m:latest"])
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://cloud.example/v1")
    status = om.prepare_brain()
    assert status.startswith("brain: Ollama ready with nikki-smollm2-360m first")


class _Download:
    headers = {"content-length": "6"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield b"abc"
        yield b"def"


def test_install_ollama_runs_the_installer_silently(monkeypatch, tmp_path):
    import nikki.core.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(om.sys, "platform", "win32")
    monkeypatch.setattr(om.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    found = iter([False, True])
    monkeypatch.setattr(om, "is_installed", lambda: next(found))
    monkeypatch.setattr(om.requests, "get", lambda *a, **k: _Download())
    monkeypatch.setattr(om, "published_sha256", lambda name: hashlib.sha256(b"abcdef").hexdigest())
    monkeypatch.setattr(om, "windows_signature", lambda path: (True, ""))
    ran = []

    def fake_run(cmd, **kw):
        ran.append(cmd)
        assert (tmp_path / "downloads" / "OllamaSetup.exe").read_bytes() == b"abcdef"
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(om.subprocess, "run", fake_run)
    progress = []
    ok, msg = om.install_ollama(lambda pct, text: progress.append(pct))
    assert ok, msg
    assert ran[0][1:] == ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]
    assert 100 in progress
    assert not (tmp_path / "downloads" / "OllamaSetup.exe").exists()


def test_install_ollama_reports_a_failed_installer(monkeypatch, tmp_path):
    import nikki.core.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(om.sys, "platform", "win32")
    monkeypatch.setattr(om, "is_installed", lambda: False)
    monkeypatch.setattr(om.requests, "get", lambda *a, **k: _Download())
    monkeypatch.setattr(om, "published_sha256", lambda name: hashlib.sha256(b"abcdef").hexdigest())
    monkeypatch.setattr(om, "windows_signature", lambda path: (True, ""))
    monkeypatch.setattr(om.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 5))
    ok, msg = om.install_ollama()
    assert not ok and "code 5" in msg


def test_the_default_brain_is_the_q8_build_with_a_4k_window(monkeypatch):
    monkeypatch.undo()
    assert smol_brain.DEFAULT_MODEL == "smollm2:360m-instruct-q8_0"
    assert smol_brain.CONTEXT_TOKENS == 4096


def test_low_memory_follows_ram_and_the_override(monkeypatch):
    from nikki.core import resources

    monkeypatch.delenv("NIKKI_LOW_MEMORY", raising=False)
    monkeypatch.delenv("NIKKI_PERFORMANCE_PROFILE", raising=False)
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 8.0)
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 4.0)
    assert om.low_memory()
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 32.0)
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 16.0)
    assert not om.low_memory()
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "true")
    assert om.low_memory()
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 8.0)
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 4.0)
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "off")
    assert not om.low_memory()


def test_on_8_gb_the_tools_model_must_fit_a_third_of_ram(monkeypatch):
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "true")
    monkeypatch.setattr(om, "total_ram_bytes", lambda: 8 * GB)
    assert om.tools_model_ceiling() == int(8 * GB * 0.3)
    assert om.choose_tools_model(INSTALLED) == "qwen2.5:3b"
    assert om.choose_tools_model(INSTALLED, "qwen2.5:7b-instruct") == "qwen2.5:7b-instruct"


def test_nikkis_own_model_copies_are_never_picked_for_tools():
    copies = INSTALLED + [
        {"name": "nikki-cpu-qwen2.5-7b-instruct:latest", "size_bytes": int(5.0 * GB), "capabilities": ["tools"]},
    ]
    assert om.choose_tools_model(copies) == "qwen2.5:7b-instruct"
    assert om.choose_tools_model(copies, "nikki-cpu-qwen2.5-7b-instruct") == "nikki-cpu-qwen2.5-7b-instruct:latest"


def test_the_ollama_nikki_starts_keeps_one_request_and_on_8_gb_one_model(monkeypatch):
    from nikki.core import resources

    monkeypatch.setattr(resources, "available_ram_gb", lambda: 6.0)
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "false")
    env = om.server_env({})
    assert env == {"OLLAMA_NUM_PARALLEL": "1", "OLLAMA_MAX_LOADED_MODELS": "1"}
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "true")
    env = om.server_env({"OLLAMA_NUM_PARALLEL": "2"})
    assert env == {"OLLAMA_NUM_PARALLEL": "2", "OLLAMA_MAX_LOADED_MODELS": "1"}


def test_smollm_is_off_by_default_on_a_tiny_machine(monkeypatch):
    from nikki.core import resources

    monkeypatch.delenv("NIKKI_SMOLLM", raising=False)
    monkeypatch.setattr(resources, "tiny_machine", lambda: True)
    assert smol_brain.enabled() is False
    monkeypatch.setenv("NIKKI_SMOLLM", "true")
    assert smol_brain.enabled() is True


def test_smollm_stays_on_by_default_on_a_bigger_machine(monkeypatch):
    from nikki.core import resources

    monkeypatch.delenv("NIKKI_SMOLLM", raising=False)
    monkeypatch.setattr(resources, "tiny_machine", lambda: False)
    assert smol_brain.enabled() is True
