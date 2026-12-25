"""Targeted regression tests for stability, brevity mode, local LLM speed,
tool-call completion, MCP read_file/threading, and frozen packaging fixes.
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests

from nikki.ai import intelligence, llm, planner
from nikki.automation import command_intents, commands
from nikki.core import intents
from nikki.core.mcp import client as mcp_client_mod
from nikki.core.mcp import server_config
from nikki.core.mcp.security.permission_manager import PermissionManager
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode
from nikki.core.mcp.servers import windows_automation_server
from nikki.core.state import NikkiState
from nikki.perception import window_watch


def test_short_response_mode_is_default_and_configurable(monkeypatch):
    monkeypatch.delenv("NIKKI_RESPONSE_LENGTH", raising=False)
    assert llm.response_length_mode() == "short"
    assert llm.conversation_max_tokens() == 130

    msgs_short = llm.conversation_messages("what is python?", {"mood": "content"}, [])
    assert "1-2 brief sentences" in msgs_short[0]["content"]

    msgs_detailed_ask = llm.conversation_messages("explain python in detail", {"mood": "content"}, [])
    assert "1-2 brief sentences" not in msgs_detailed_ask[0]["content"]

    assert llm.conversation_max_tokens("tell me the complete history of ai like a story") == 450

    monkeypatch.setenv("NIKKI_RESPONSE_LENGTH", "detailed")
    assert llm.response_length_mode() == "detailed"
    assert llm.conversation_max_tokens() == 450


def test_read_timeout_does_not_waste_a_second_retry(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    timeout_calls = []

    def _timeout(*_a, **_kw):
        timeout_calls.append(1)
        raise requests.ReadTimeout("slow local model")

    monkeypatch.setattr(requests, "post", _timeout)
    assert llm.chat([{"role": "user", "content": "hi"}]) is None
    assert len(timeout_calls) == 1

    conn_calls = []

    def _conn_err(*_a, **_kw):
        conn_calls.append(1)
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(requests, "post", _conn_err)
    assert llm.chat([{"role": "user", "content": "hi"}]) is None
    assert len(conn_calls) == llm._MAX_TRANSPORT_RETRIES + 1


def test_interactive_turn_suppresses_proactive_llm(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)
    state = NikkiState()
    assert llm.is_interactive_busy() is False
    with llm.interactive_turn():
        assert llm.is_interactive_busy() is True
        assert intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "code", "cooldown_s": 0}) is None
    assert llm.is_interactive_busy() is False


def test_composite_system_metrics_route_to_full_report():
    command_intents.register_all_intents(commands)

    m_multi = intents.REGISTRY.match("check my CPU, RAM and battery percentage")
    assert m_multi is not None
    assert m_multi[0].name == "SYSTEM_FULL_REPORT"

    m_batt = intents.REGISTRY.match("what is my battery percentage")
    assert m_batt is not None
    assert m_batt[0].name == "SYSTEM_BATTERY"

    m_cpu = intents.REGISTRY.match("check cpu and ram usage")
    assert m_cpu is not None
    assert m_cpu[0].name == "SYSTEM_STATUS"


def test_wants_action_excludes_meta_chat_and_allows_file_tasks():
    assert commands._wants_action("nikki give me very short answers") is False
    assert commands._wants_action("what can you do") is False
    assert commands._wants_action("tell me about yourself") is False

    assert commands._wants_action("can you play his new song") is True
    assert commands._wants_action("read this file and summarize it") is True
    assert commands._wants_action("remind me in 5 minutes to drink water") is True


@pytest.mark.usefixtures("network_lookup_permission")
def test_planner_handles_dict_args_and_text_tool_calls(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    state = NikkiState()
    p = planner.AIPlanner(state)

    executed = []
    monkeypatch.setattr(
        p,
        "execute_tool",
        lambda name, args: executed.append((name, args)) or intents.ActionResult(intent="OK", ok=True, speech="Sunny 20C"),
    )

    # Case 1: arguments already decoded as dict
    r1 = MagicMock(status_code=200)
    r1.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "tool_calls": [{"id": "c1", "function": {"name": "get_weather", "arguments": {"city": "Paris"}}}],
            }
        }]
    }
    r2 = MagicMock(status_code=200)
    r2.json.return_value = {"choices": [{"message": {"role": "assistant", "content": "It's sunny and 20C in Paris."}}]}

    with patch("requests.post", side_effect=[r1, r2]):
        res = p.plan_and_run("weather in Paris")
    assert res.ok is True
    assert executed == [("get_weather", {"city": "Paris"})]
    assert "20C" in res.final_speech

    # Case 2: local model embeds <tool_call>{...}</tool_call> in content
    executed.clear()
    r3 = MagicMock(status_code=200)
    r3.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": '<tool_call>{"name": "get_weather", "arguments": {"city": "Tokyo"}}</tool_call>',
            }
        }]
    }
    r4 = MagicMock(status_code=200)
    r4.json.return_value = {"choices": [{"message": {"role": "assistant", "content": "Tokyo is sunny."}}]}

    with patch("requests.post", side_effect=[r3, r4]):
        res2 = p.plan_and_run("weather in Tokyo")
    assert executed == [("get_weather", {"city": "Tokyo"})]
    assert res2.final_speech == "Tokyo is sunny."


def test_clean_for_conversation_ux_strips_leaked_tool_json():
    raw = 'Let me check that. json {"name": "run code", "arguments": {"file_path": "foo.txt"}}'
    cleaned, _ = intelligence.clean_for_conversation_ux(raw)
    assert '"name"' not in cleaned
    assert '"arguments"' not in cleaned
    assert "Let me check that." in cleaned

    tagged = '<tool_call>{"name": "bad", "arguments": {}}</tool_call>'
    cleaned_tag, _ = intelligence.clean_for_conversation_ux(tagged)
    assert cleaned_tag == ""


def test_safe_mcp_read_file_and_security_gates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    sample = tmp_path / "notes.txt"
    sample.write_text("Hello Nikki test summary.", encoding="utf-8")
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET=123", encoding="utf-8")

    ok_allow, _ = PermissionManager.validate_tool_call("read_file", {"file_path": "notes.txt"})
    assert ok_allow is True
    ok_trav, _ = PermissionManager.validate_tool_call("read_file", {"file_path": "../../Windows/win.ini"})
    assert ok_trav is False
    assert RiskEngine.evaluate("read_file", {}) == RiskMode.READ_ONLY

    out = windows_automation_server.read_file("notes.txt")
    assert "Hello Nikki test summary." in out

    blocked_env = windows_automation_server.read_file(".env")
    assert "Cannot access or find file" in blocked_env


def test_typed_command_never_opens_mic_and_clears_pending_question(monkeypatch):
    from nikki.ui import bubble as ui

    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    w.state = SimpleNamespace(muted=False)
    w.bus = SimpleNamespace(publish=lambda *_a, **_k: None)
    w._in_conversation = False
    w._question_pending = False
    w._typed_waiting = 0
    w._last_auth_time = time.monotonic()
    w._away_since_auth = False

    listens = []
    w._needs_reauth = lambda: False
    w._listen_once = lambda timeout=0: listens.append(timeout) or "accidental mic noise"

    def _respond_with_q(phrase, browser):
        w._question_pending = True

    w._respond = _respond_with_q
    w._current_command_typed = True
    w._run_command(browser=None, phrase="why?")

    assert listens == []
    assert w._question_pending is False


def test_speak_unprompted_resets_speaking_status_on_error(monkeypatch):
    from nikki.interaction import tts
    from nikki.ui import ui_speech

    class _Dummy(ui_speech.SpeechMixin):
        pass

    d = _Dummy()
    events = []
    d.status = "idle"
    d.mood = "content"
    d._personality = SimpleNamespace(traits=lambda: {})

    def _pub(name, **kw):
        events.append((name, kw))
        if name == "state_changed" and "status" in kw:
            d.status = kw["status"]

    d.worker = SimpleNamespace(
        state=SimpleNamespace(agenda=None),
        bus=SimpleNamespace(publish=_pub),
    )

    monkeypatch.setattr(tts, "perform", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("audio lost")))
    d._speak_unprompted("hi")
    deadline = time.monotonic() + 2.0
    while d.status == "speaking" and time.monotonic() < deadline:
        time.sleep(0.02)

    assert d.status == "idle"
    assert events[-1] == ("state_changed", {"status": "idle"})


def test_mcp_client_cross_thread_sync_uses_single_loop(monkeypatch):
    client = mcp_client_mod.MCPClient(server_configs={})
    loops_seen = []

    async def _fake_async(name, arguments, confirmed=False):
        import asyncio
        loops_seen.append(id(asyncio.get_running_loop()))
        return f"ok:{name}"

    monkeypatch.setattr(client, "call_tool_async", _fake_async)

    results = []

    def _call():
        results.append(client.call_tool_sync("ping_host", {"host": "example.com"}))

    t1 = threading.Thread(target=_call)
    t2 = threading.Thread(target=_call)
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)
    client.close_sync()

    assert results == ["ok:ping_host", "ok:ping_host"]
    assert len(set(loops_seen)) == 1


def test_frozen_mcp_configs_and_spec_validity(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\Nikki\Nikki.exe")
    cfgs = server_config.get_default_server_configs()
    assert "windows_automation" in cfgs
    assert "dev_tools" in cfgs
    assert cfgs["windows_automation"].args == ["--mcp-server", "nikki.core.mcp.servers.windows_automation_server"]
    assert cfgs["dev_tools"].args == ["--mcp-server", "nikki.core.mcp.servers.dev_tools_server"]

    from nikki import main as main_mod
    called = []
    monkeypatch.setattr(sys, "argv", ["Nikki.exe", "--mcp-server", "nikki.core.mcp.servers.windows_automation_server"])
    import runpy
    monkeypatch.setattr(runpy, "run_module", lambda mod, run_name=None, alter_sys=False: called.append((mod, run_name)))
    assert main_mod._dispatch_headless_subprocess() == 0
    assert called == [("nikki.core.mcp.servers.windows_automation_server", "__main__")]

    root = Path(__file__).resolve().parents[1]
    full_spec = (root / "packaging" / "nikki.spec").read_text(encoding="utf-8")
    before_excludes, _, excludes_part = full_spec.partition("excludes =")
    assert "omnivoice" not in before_excludes
    assert "phonemizer" not in before_excludes
    assert "espeakng_loader" not in before_excludes
    assert "espeakng_loader" in excludes_part and "phonemizer" in excludes_part
    assert "litert_lm" in full_spec
    assert "nikki/assets/3d/michelle" in full_spec

    slim_spec = (root / "packaging" / "nikki_slim.spec").read_text(encoding="utf-8")
    assert '"faster_whisper"' in slim_spec
    assert ("collect_data_files" in slim_spec or "_safe_collect_data" in slim_spec)


def test_window_watch_stop_joins_thread():
    w = window_watch.WindowMoveWatcher(snap_fn=lambda: {})
    w.start()
    assert w._thread is not None and w._thread.is_alive()
    w.stop()
    assert w._thread is None


def test_app_focused_accepts_extra_project_kwarg(monkeypatch):
    from nikki.ui import bubble as ui
    monkeypatch.setattr("random.random", lambda: 1.0)
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b._drag_offset = None
    b._personality = SimpleNamespace(app_reaction_cooldown_factor=lambda: 1.0)
    b._last_app_reaction = 0.0
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode="coding"),
        state=SimpleNamespace(
            affection=SimpleNamespace(level="friend"),
            needs=SimpleNamespace(get=lambda _name: 50.0),
            reminders=SimpleNamespace(check_app_trigger=lambda _app: []),
            daily_life=SimpleNamespace(current_goal=None),
        ),
    )
    b._say_ambient = lambda _t, **_k: True
    b._on_app_focused(app="code", project="nikki")


def test_move_app_to_side_matches_window_snap():
    command_intents.register_all_intents(commands)
    m1 = intents.REGISTRY.match("Nikki, can you move the edge to the left side?")
    assert m1 is not None
    assert m1[0].name == "WINDOW_SNAP"
    assert m1[1]["target"] == "edge"
    assert m1[1]["side"] == "left"

    m2 = intents.REGISTRY.match("snap chrome window to the right half")
    assert m2 is not None
    assert m2[0].name == "WINDOW_SNAP"
    assert m2[1]["target"] == "chrome"
    assert m2[1]["side"] == "right"


def test_planner_deduplicates_repeated_identical_tool_calls(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    state = NikkiState()
    p = planner.AIPlanner(state)
    executed = []
    monkeypatch.setattr(
        p,
        "execute_tool",
        lambda name, args: executed.append((name, args))
        or intents.ActionResult(intent="WINDOW_SNAP", ok=True, data={"for_model": "Snapped chrome to the right."}),
    )

    msg1 = {"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "snap_window", "arguments": '{"app_name": "chrome", "side": "right"}'}}]}}]}
    msg2 = {"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "snap_window", "arguments": '{"app_name": "chrome", "side": "right"}'}}]}}]}
    msg3 = {"choices": [{"message": {"role": "assistant", "content": "Snapped Chrome to the right."}}]}

    resps = [MagicMock(status_code=200, json=lambda m=m: m) for m in (msg1, msg2, msg3)]
    with patch("requests.post", side_effect=resps):
        res = p.plan_and_run("snap chrome to the right")

    assert res.ok is True
    assert len(executed) == 1
    assert len(res.steps) == 1


def test_all_planner_tools_route_to_valid_intents_and_sim_walk_maps():
    from nikki.automation import learning_intents, planning_intents
    from nikki.avatar import avatar_3d
    from nikki.core.mcp.security.confirmation_manager import ConfirmationManager

    command_intents.register_all_intents(commands)
    learning_intents.register(commands)
    planning_intents.register(commands)
    p = planner.AIPlanner(NikkiState())

    assert intents.REGISTRY.match(p._map_tool_to_command("list_reminders", {})) is not None
    assert intents.REGISTRY.match(p._map_tool_to_command("start_interview", {"topic": "python"})) is not None
    assert intents.REGISTRY.match(p._map_tool_to_command("system_status", {})) is not None
    assert avatar_3d._ACTIONS["michelle"]["sim_walk"] == "sim_walk"

    cm = ConfirmationManager()
    orig_import = __import__

    def _broken_import(name, *a, **kw):
        if name == "nikki.ui.ui_confirmation_dialog":
            raise RuntimeError("broken dialog")
        return orig_import(name, *a, **kw)

    import builtins
    old = builtins.__import__
    builtins.__import__ = _broken_import
    try:
        assert cm.request_ui_approval("kill_process", {"pid": 123}, RiskMode.DESTRUCTIVE) is False
    finally:
        builtins.__import__ = old


def test_distress_detection_and_emotion_fallback(monkeypatch):
    from nikki.interaction import tts

    assert llm.detect_distress("I'm stressed about a bug") is None
    assert llm.detect_distress("I can't do this anymore, I feel like giving up") == "crisis"
    assert llm.detect_distress("Nothing matters anymore to me") == "distress"

    assert llm.infer_emotion("Yay that is amazing!") == "excited"
    assert llm.infer_emotion("What do you think?") == "curious"

    spoken = []
    monkeypatch.setattr(tts, "perform", lambda text, *_a, **_k: spoken.append(text))
    monkeypatch.setattr(tts, "say", lambda text, *_a, **_k: spoken.append(text))

    state = NikkiState()
    state.muted = False
    commands.handle("I can't do this anymore", browser=None, state=state, source="typed")
    assert spoken and "14416" in spoken[-1]



