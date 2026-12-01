"""Tests for the M9 planner tools (Phase 6, docs/NIKKI_UI_AUTOMATION_PLAN.md):
offered only when the feature is on, typed text surviving the trip through
the command parser, clicks and typing confirmed first with the intent's own
question, destructive clicks refused outright, and -- the privacy rule --
the model only ever seeing names, types and outcome codes, never field
values, window titles or Notepad tab names."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from nikki.ai import threads
from nikki.ai.planner import AIPlanner, TOOL_DEFINITIONS, tool_definitions, tool_result_content
from nikki.automation import commands, ui_automation, ui_intents
from nikki.automation.command_intents import register_all_intents
from nikki.automation.ui_automation import UIResult
from nikki.core.intents import REGISTRY, ActionResult
from nikki.interaction import tts
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

NOTEPAD = WindowInfo(101, "*card pin 1234 - Notepad", "notepad.exe", 4242, "Notepad", False)
EXPLORER = WindowInfo(102, "Taxes 2026 - File Explorer", "explorer.exe", 4243, "CabinetWClass", False)
CHROME = WindowInfo(103, "bank - Google Chrome", "chrome.exe", 4244, "Chrome_WidgetWin_1", False)


@pytest.fixture(autouse=True)
def _ensure_intents():
    register_all_intents(commands)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "true")
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    monkeypatch.setattr(ui_automation, "available", lambda: True)
    monkeypatch.setattr(win32_windows, "find_windows",
                        lambda q: {"notepad": [NOTEPAD], "explorer": [EXPLORER]}.get(q.lower(), []))
    monkeypatch.setattr(win32_windows, "list_windows", lambda include_minimized=True: [NOTEPAD, EXPLORER, CHROME])
    live = {w.hwnd: w for w in (NOTEPAD, EXPLORER, CHROME)}
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: live.get(hwnd))
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, **_kw: spoken.append(text))
    calls = []

    def fake(name):
        def run(*args, **kwargs):
            calls.append((name, args, kwargs))
            return UIResult(True, "done", True, {"controls": [
                {"name": "card pin 1234. Modified.", "control_type": "TabItem"},
                {"name": "File", "control_type": "MenuItem"},
            ], "value": "secret notes", "window": NOTEPAD.title})
        return run

    for name in ("list_controls", "click_control", "type_into_control", "read_control"):
        monkeypatch.setattr(ui_automation, name, fake(name))
    state = SimpleNamespace(bus=None, threads=threads.ThreadStore(), muted=False, journal=None)
    return SimpleNamespace(state=state, planner=AIPlanner(state), spoken=spoken, calls=calls)


# -- Which tools the model is offered ------------------------------------------


def _names(tools):
    return {t["function"]["name"] for t in tools}


def test_ui_tools_hidden_when_the_feature_is_off(monkeypatch):
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "false")
    offered = _names(tool_definitions())
    assert _names(TOOL_DEFINITIONS) <= offered
    assert not offered & {"list_windows", "inspect_window", "click_control", "type_into_control", "read_control"}


def test_ui_tools_offered_when_on_and_name_the_allowed_apps(on):
    names = _names(tool_definitions())
    assert {"list_windows", "inspect_window", "click_control", "type_into_control"} <= names
    assert "read_control" not in names  # field contents never go to the model
    inspect = next(t for t in tool_definitions() if t["function"]["name"] == "inspect_window")
    assert "code, explorer, notepad" in inspect["function"]["parameters"]["properties"]["app"]["description"]


def test_plan_loop_sends_the_ui_tools(on, monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    reply = MagicMock()
    reply.json.return_value = {"choices": [{"message": {"role": "assistant", "content": "Hi."}}]}
    with patch("requests.post", return_value=reply) as post:
        on.planner.plan_and_run("hello")
    assert "click_control" in _names(post.call_args.kwargs["json"]["tools"])


# -- Typed text survives the command round trip -------------------------------


@pytest.mark.parametrize("text", [
    "Hello World",
    "meet me in the lobby, then go into room 4",
    'she said "hi" to me',
    "line one\nline two",
    "नमस्ते, café ☕",
    "ends with a dot.",
])
def test_typed_text_round_trips(on, text):
    command = on.planner._map_tool_to_command("type_into_control", {"app": "notepad", "text": text})
    intent, _ = REGISTRY.match(command)
    assert intent.name == "UI_TYPE_INTO"
    parsed = ui_intents.parse_type(command)
    assert (parsed["text"], parsed["target"], parsed["window"]) == (text, None, "notepad")


def test_named_field_round_trips(on):
    command = on.planner._map_tool_to_command(
        "type_into_control", {"app": "explorer", "text": "budget", "control": "search box"})
    parsed = ui_intents.parse_type(command)
    assert (parsed["text"], parsed["target"], parsed["window"]) == ("budget", "search box", "explorer")


# -- Clicking and typing are confirmed first ----------------------------------


def test_click_opens_a_confirm_with_the_intents_own_question(on):
    res = on.planner.execute_tool("click_control", {"app": "notepad", "control": "Save"})
    assert res.intent == "CONFIRM_REQUIRED" and not res.ok
    active = on.state.threads.active()
    assert active.kind == threads.CONFIRM
    assert active.question == "Should I click Save in Notepad?"
    assert active.context["source"] == "ai_planner"
    assert on.calls == []


def test_confirmed_planner_click_is_audited_as_the_planner(on, monkeypatch):
    records = []
    on.state.journal = SimpleNamespace(record=lambda kind, summary, data=None, now=None: records.append(data))
    on.planner.execute_tool("click_control", {"app": "notepad", "control": "Save"})
    commands.handle("yes", None, on.state)
    assert [c[0] for c in on.calls] == ["click_control"]
    assert records[-1]["source"] == "ai_planner"


def test_type_opens_a_confirm_quoting_the_text(on):
    on.planner.execute_tool("type_into_control", {"app": "notepad", "text": "Dear team"})
    assert on.state.threads.active().question == 'Should I type "Dear team" into Notepad?'
    assert on.calls == []


@pytest.mark.parametrize("control", ["Delete", "Close Tab", "Don't save", "Empty Recycle Bin"])
def test_destructive_click_is_refused_without_asking(on, control):
    res = on.planner.execute_tool("click_control", {"app": "explorer", "control": control})
    assert not res.ok
    assert tool_result_content(res)["result"]["error"] == "destructive_needs_user"
    assert on.state.threads.active() is None
    assert on.calls == [] and on.spoken == []


def test_click_when_feature_off_explains_instead_of_asking(on, monkeypatch):
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "false")
    res = on.planner.execute_tool("click_control", {"app": "notepad", "control": "Save"})
    assert res.speech == ui_intents.OFF_MESSAGE
    assert on.state.threads.active() is None and on.calls == []


# -- What the model sees --------------------------------------------------------


def test_inspect_result_for_the_model_has_no_values_titles_or_notepad_tabs(on):
    res = on.planner.execute_tool("inspect_window", {"app": "notepad"})
    assert res.ok
    content = json.dumps(tool_result_content(res))
    for private in ("1234", "secret notes", "card pin", NOTEPAD.title):
        assert private not in content
    assert '"File"' in content and "(a tab)" in content


def test_plan_loop_tool_message_is_the_filtered_view(on, monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    first, second = MagicMock(), MagicMock()
    first.json.return_value = {"choices": [{"message": {"role": "assistant", "tool_calls": [{
        "id": "c1", "function": {"name": "inspect_window", "arguments": '{"app": "notepad"}'}}]}}]}
    second.json.return_value = {"choices": [{"message": {"role": "assistant", "content": "Done."}}]}
    with patch("requests.post", side_effect=[first, second]) as post:
        on.planner.plan_and_run("what's in my notepad")
    tool_messages = [m for m in post.call_args_list[1].kwargs["json"]["messages"] if m.get("role") == "tool"]
    assert len(tool_messages) == 1
    assert "1234" not in tool_messages[0]["content"] and "secret" not in tool_messages[0]["content"]


def test_list_windows_gives_app_counts_never_titles(on):
    res = on.planner.execute_tool("list_windows", {})
    content = tool_result_content(res)
    assert content["result"]["apps"] == [{"app": "explorer", "windows": 1}, {"app": "notepad", "windows": 1}]
    flat = json.dumps(content)
    assert "Taxes" not in flat and "card pin" not in flat and "chrome" not in flat


def test_other_tools_still_send_their_speech():
    content = tool_result_content(ActionResult(intent="WEATHER_CURRENT", speech="Sunny, 24 degrees."))
    assert content == {"ok": True, "intent": "WEATHER_CURRENT", "speech": "Sunny, 24 degrees."}


def test_planner_confirm_pins_the_window_it_asked_about(on):
    on.planner.execute_tool("click_control", {"app": "notepad", "control": "Save"})
    pinned = on.state.threads.active().context["match_info"]
    assert pinned["hwnd"] == NOTEPAD.hwnd and pinned["title"] == NOTEPAD.title
