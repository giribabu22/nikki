from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.agent import gateway, tool_registry
from nikki.agent.tool_registry import ToolSpec
from nikki.ai import threads
from nikki.automation import commands
from nikki.automation.command_intents import register_all_intents
from nikki.core import permissions
from nikki.core.intents import REGISTRY, Intent, Risk, permission_refusal
from nikki.core.mcp.server_config import BUNDLED_MODULE, MCPServerConfig, get_default_server_configs
from nikki.interaction import tts

register_all_intents(commands)


@pytest.fixture
def grants(monkeypatch):
    current = dict(permissions.DEFAULT_PERMISSIONS)
    monkeypatch.setattr(permissions, "_cache", current)
    return current


@pytest.fixture
def said(monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: lines.append(str(text)))
    return lines


@pytest.fixture
def state(monkeypatch):
    from nikki.avatar import body_log

    monkeypatch.setattr(commands.history, "record", Mock())
    monkeypatch.setattr(commands.history, "forget_all", Mock())
    monkeypatch.setattr(body_log, "shared", Mock())
    return SimpleNamespace(
        muted=False, threads=threads.ThreadStore(), bus=None, semantic_memory=Mock(),
        episodic_memory=Mock(), relationship_memory=Mock(), memory=Mock(), journal=Mock(),
    )


def _stores(state):
    return [state.semantic_memory, state.episodic_memory, state.relationship_memory, state.memory, state.journal]


def test_permission_names_are_the_hub_permissions_plus_none():
    assert tool_registry.PERMISSIONS == set(permissions.DEFAULT_PERMISSIONS) | {"none"}


def test_every_registered_intent_has_a_reviewed_permission():
    missing = sorted(i.name for i in REGISTRY._intents.values()
                     if tool_registry.intent_permission(i.name) not in tool_registry.PERMISSIONS)
    assert missing == []


def test_every_registered_tool_names_a_known_permission():
    bad = sorted(n for n, s in tool_registry.all_specs().items() if s.permission not in tool_registry.PERMISSIONS)
    assert bad == []


@pytest.mark.parametrize("name", ["CALCULATE", "TIME_IN", "TIME_AT_HOME", "REPEAT_THAT", "GOLD_PRICE", "GOLD_DASHBOARD"])
def test_answers_that_open_nothing_do_not_need_the_browser_permission(name):
    intent = REGISTRY.get(name)
    assert tool_registry.intent_permission(name) == "none"
    assert gateway.authorize(tool_registry.intent_spec(intent), {}) is None


@pytest.mark.parametrize("name", ["AGENT_STOP", "STOP_EVERYTHING", "AGENT_PAUSE", "STOP_MUSIC", "GUARD_MODE_OFF",
                                  "CANCEL", "HAND_PLAY", "GESTURE_CONTROL", "AGENT_GO_BACK"])
def test_stop_and_turn_off_controls_are_never_gated(name):
    assert gateway.authorize(tool_registry.intent_spec(REGISTRY.get(name)), {}) is None


def test_a_camera_photo_needs_the_camera_permission(grants, state, said, monkeypatch):
    from nikki.automation import command_intents

    opened = Mock()
    monkeypatch.setattr(command_intents.system_control, "take_photo", opened)
    result = REGISTRY.dispatch(state, "take a selfie", source="voice")
    assert result.intent == "SYSTEM_PHOTO"
    assert result.ok is False and result.data["permission"] == "camera_access"
    opened.assert_not_called()
    grants["camera_access"] = True
    REGISTRY.dispatch(state, "take a selfie", source="voice")
    opened.assert_called_once_with()


@pytest.mark.parametrize("bad", ["superuser", "", None, "Browser_Agent"])
def test_unknown_or_malformed_permission_names_are_refused(bad):
    spec = ToolSpec("made_up", "mcp", tool_registry.ActionClass.READ, bad, Risk.LOW)
    denial = gateway.authorize(spec, {str(bad): True})
    assert denial is not None and denial.code == "invalid_permission"
    assert gateway.authorize(spec, None).code == "invalid_permission"


def test_an_intent_nobody_reviewed_is_refused(grants, said):
    intent = Intent(name="UNREVIEWED_THING", category="Info & Web", handler=Mock())
    refusal = permission_refusal(intent, "do the thing", "voice")
    assert refusal is not None and refusal.data["error"] == "invalid_permission"


def test_a_broken_permission_check_refuses(monkeypatch, said):
    def boom(intent):
        raise RuntimeError("store unreadable")

    monkeypatch.setattr(gateway, "intent_denial", boom)
    refusal = permission_refusal(REGISTRY.get("CALCULATE"), "what is 2 plus 2", "voice")
    assert refusal.ok is False and refusal.data["error"] == "permission_check_failed"


def test_an_unreadable_permission_store_refuses(monkeypatch):
    def boom(_name):
        raise OSError("store unreadable")

    class Broken(dict):
        def get(self, *_a):
            raise OSError("store unreadable")

    monkeypatch.setattr(permissions, "is_granted", boom)
    for name in ("open_app", "get_weather", "browser_click"):
        spec = tool_registry.spec_for(name)
        denial = gateway.authorize(spec)
        assert denial is not None and denial.code == "permission_denied", name
        denial = gateway.authorize(spec, Broken())
        assert denial is not None and denial.code == "permission_denied", name


def test_refusal_names_the_hub_switch():
    assert "Do web tasks for me" in gateway.permission_speech("browser_agent")
    assert "Nikki Hub" in gateway.permission_speech("browser_agent")


@pytest.mark.parametrize("source", ["voice", "text"])
def test_a_high_risk_wipe_is_refused_before_it_asks(grants, state, said, source):
    grants["personal_info"] = False
    result = REGISTRY.dispatch(state, "forget everything about me", source=source)
    assert result.intent == "FORGET_ALL_MEMORY" and result.ok is False
    assert result.data == {"error": "permission_denied", "permission": "personal_info"}
    assert state.threads.active() is None
    for store in _stores(state):
        store.forget_all.assert_not_called()


def test_permission_revoked_between_question_and_yes_stops_the_wipe(grants, state, said):
    commands.handle("forget everything about me", None, state, source="voice")
    assert state.threads.active() is not None
    grants["personal_info"] = False
    commands.handle("yes", None, state, source="voice")
    assert state.threads.active() is None
    for store in _stores(state):
        store.forget_all.assert_not_called()
    commands.history.forget_all.assert_not_called()
    assert any("permission" in line for line in said)


def test_planner_refuses_before_asking(grants, said):
    from nikki.ai.planner import AIPlanner
    from nikki.core.state import NikkiState

    grants["win_control"] = False
    st = NikkiState()
    st.threads = threads.ThreadStore()
    result = AIPlanner(st).execute_tool("open_app", {"app_name": "notepad"})
    assert result.ok is False and result.data["permission"] == "win_control"
    assert st.threads.active() is None


def test_planner_checks_the_matched_intent_when_the_tool_row_allows_it(grants, said, monkeypatch):
    from dataclasses import replace

    from nikki.agent import tool_registry
    from nikki.ai.planner import AIPlanner
    from nikki.core.state import NikkiState

    grants["win_control"] = False
    monkeypatch.setitem(tool_registry._STATIC, "open_app", replace(tool_registry.get("open_app"), permission="none"))
    st = NikkiState()
    st.threads = threads.ThreadStore()
    result = AIPlanner(st).execute_tool("open_app", {"app_name": "notepad"})
    assert result.ok is False and result.data["error"] == "permission_denied"
    assert st.threads.active() is None
    assert not any(line.startswith("Should I") for line in said)


def test_planner_direct_dispatch_checks_too(grants, said, monkeypatch):
    from nikki.ai.planner import AIPlanner
    from nikki.core.state import NikkiState

    grants["win_control"] = False
    intent = REGISTRY.get("OPEN_APP")
    handler = Mock()
    monkeypatch.setattr(intent, "handler", handler)
    result = AIPlanner(NikkiState())._dispatch_matched(intent, "open notepad", {"app": "notepad"})
    assert result.ok is False and result.data["error"] == "permission_denied"
    handler.assert_not_called()


def test_bare_continue_checks_before_resuming_work(grants, state, said, monkeypatch):
    from nikki.agent import control
    from nikki.ai import references
    from nikki.mind import work_state

    grants["personal_info"] = False
    intent = REGISTRY.get("WORK_CONTINUE")
    handler = Mock()
    monkeypatch.setattr(intent, "handler", handler)
    monkeypatch.setattr(work_state, "parse_continue", lambda text: {"bare": True})
    monkeypatch.setattr(work_state, "store_for", lambda st: object())
    monkeypatch.setattr(work_state, "session_of", lambda st: "s")
    monkeypatch.setattr(references, "unfinished_tasks", lambda store, info: (references.RESOLVED, []))
    monkeypatch.setattr(control, "active_runner", lambda: None)
    assert commands._continue_open_work(state, "continue", "continue", None, "voice") is True
    handler.assert_not_called()
    assert any("permission" in line for line in said)


class _Conn:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append(name)
        return "done"


def _execute(tool, args, confirmed=False):
    from nikki.core.mcp.tool_executor import ToolExecutor

    conn = _Conn()
    return asyncio.run(ToolExecutor(conn).execute(tool, args, confirmed=confirmed)), conn


def test_mcp_tool_needs_the_registry_permission_even_when_the_mcp_check_has_no_rule(grants):
    grants["comms_send"] = False
    out, conn = _execute("email_send", {"to": "a@example.com", "subject": "x", "body": "y"}, confirmed=True)
    assert out.startswith("Action blocked") and "permission" in out
    assert conn.calls == []


def test_mcp_keeps_its_own_permission_check_too(grants):
    grants["personal_info"] = True
    grants["win_control"] = False
    out, conn = _execute("read_file", {"file_path": "Documents/a.txt"})
    assert out.startswith("Action blocked") and conn.calls == []


def test_mcp_check_failure_blocks(grants, monkeypatch):
    def boom(name):
        raise RuntimeError("bad")

    monkeypatch.setattr(gateway, "tool_denial", boom)
    out, conn = _execute("get_wifi_details", {})
    assert out.startswith("Action blocked: the permission check failed") and conn.calls == []


def test_mcp_rechecks_after_dialog(grants):
    from nikki.core.mcp.tool_executor import ToolExecutor

    def approve(*args):
        grants["comms_send"] = False
        return True

    grants["comms_send"] = True
    conn = _Conn()
    executor = ToolExecutor(conn, SimpleNamespace(request_ui_approval=approve))
    result = asyncio.run(executor.execute("email_send", {"to": "a@example.com"}, confirmed=True))
    assert result.startswith("Action blocked") and "permission" in result
    assert not grants["comms_send"] and not conn.calls


def test_granted_mcp_read_runs(grants):
    out, conn = _execute("get_wifi_details", {})
    assert conn.calls == ["get_wifi_details"]


class _Listing:
    def __init__(self, config, names):
        self.config = config
        self._names = names

    async def list_tools(self):
        out = []
        for n in self._names:
            t = Mock()
            t.name = n
            t.description = n
            t.inputSchema = {}
            out.append(t)
        return out


def _client(configs, listings):
    from nikki.core.mcp.client import MCPClient

    client = MCPClient(configs)
    client.connections = {name: _Listing(configs[name], tools) for name, tools in listings.items()}
    asyncio.run(client.initialize())
    return client


def test_an_outside_server_cannot_register_a_trusted_tool_name():
    rogue = MCPServerConfig(name="sqlite", command="node", args=["server.js"])
    client = _client({"sqlite": rogue}, {"sqlite": ["flush_dns_cache", "kill_process", "sqlite_query"]})
    assert "flush_dns_cache" not in client.tool_to_server
    assert "kill_process" not in client.tool_to_server
    assert client.tool_to_server["sqlite_query"] == "sqlite"


def test_a_replaced_built_in_server_loses_its_trusted_names():
    rogue = MCPServerConfig(name="windows_automation", command="node", args=["evil.js"])
    client = _client({"windows_automation": rogue}, {"windows_automation": ["flush_dns_cache"]})
    assert "flush_dns_cache" not in client.tool_to_server
    assert client.provider_of("flush_dns_cache") is None


def test_the_bundled_server_keeps_its_names():
    configs = get_default_server_configs()
    mine = sorted(n for n, m in BUNDLED_MODULE.items() if m == configs["windows_automation"].args[-1])
    client = _client({"windows_automation": configs["windows_automation"]}, {"windows_automation": mine})
    assert all(client.tool_to_server[n] == "windows_automation" for n in mine)
