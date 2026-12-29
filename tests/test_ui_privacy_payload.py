"""Synthetic-data privacy check for M9 (docs/NIKKI_UI_AUTOMATION_PLAN.md) --
run before any real-model testing.

Plants marker strings everywhere UI automation could leak them -- a field
value read aloud, a Notepad tab name, window titles, an Explorer folder --
then drives a real NikkiState through voice commands (with the real
said-listener feeding conversation history, as bubble.py wires it) and the
real planner loop. Every request body that would go to the AI provider is
captured and searched for the markers.

No network: the provider URL is an unroutable local address, the key is
fake, requests.post is replaced by a recorder, and any other HTTP call
fails the test.
"""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

from nikki.ai import llm
from nikki.ai.planner import AIPlanner
from nikki.automation import commands, ui_automation
from nikki.automation.command_intents import register_all_intents
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

VALUE = "SYNTHVALUE7731"
TAB = "SYNTHTAB4512"
NOTEPAD_TITLE = "SYNTHTITLE9090"
FOLDER = "SYNTHFOLDER2026"
USER = "SYNTHUSER5150"
MARKERS = (VALUE, TAB, NOTEPAD_TITLE, FOLDER, USER)

NOTEPAD = WindowInfo(201, f"*{NOTEPAD_TITLE} - Notepad", "notepad.exe", 5001, "Notepad", False)
EXPLORER = WindowInfo(202, f"{FOLDER} - File Explorer", "explorer.exe", 5002, "CabinetWClass", False)


def _model_reply(message):
    reply = MagicMock()
    reply.json.return_value = {"choices": [{"message": {"role": "assistant", **message}}]}
    return reply


def _tool_call(call_id, name, args):
    return {"id": call_id, "function": {"name": name, "arguments": json.dumps(args)}}


@pytest.fixture
def world(monkeypatch, engine):
    register_all_intents(commands)
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "true")
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "synthetic-test-key")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("USERNAME", USER)
    monkeypatch.setattr(ui_automation, "available", lambda: True)
    windows = {"notepad": [NOTEPAD], "file explorer": [EXPLORER], "explorer": [EXPLORER]}
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: windows.get(q.lower(), []))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: {201: NOTEPAD, 202: EXPLORER}.get(hwnd))
    monkeypatch.setattr(win32_windows, "list_windows", lambda include_minimized=True: [NOTEPAD, EXPLORER])

    notepad_controls = [
        {"name": f"{TAB}. Modified.", "control_type": "TabItem"},
        {"name": "File", "control_type": "MenuItem"},
        {"name": "Text editor", "control_type": "Document"},
    ]
    crumb = "FileExplorerExtensions.BreadcrumbBarItemControl"
    explorer_controls = [
        {"name": "Back", "control_type": "Button"},
        {"name": FOLDER, "control_type": "TabItem", "class_name": "ListViewItem"},
        {"name": f'Refresh "{FOLDER}" (F5)', "control_type": "Button"},
        {"name": f" Search {FOLDER}", "control_type": "Edit"},
        {"name": USER, "control_type": "SplitButton", "class_name": crumb},
        {"name": "AppData", "control_type": "SplitButton", "class_name": crumb},
        {"name": FOLDER, "control_type": "SplitButton", "class_name": crumb},
        {"name": f"{USER} (pinned)", "control_type": "TreeItem"},
        {"name": "budget.xlsx", "control_type": "ListItem"},
    ]

    def controls_for(win):
        return notepad_controls if win.process == "notepad.exe" else explorer_controls

    roles = {"Button": "btn", "MenuItem": "menu", "TabItem": "tab", "ListItem": "item", "TreeItem": "item",
             "Edit": "edit", "Document": "doc", "SplitButton": "ctrl"}

    def observe(hwnd=""):
        win = EXPLORER if str(hwnd) == str(EXPLORER.hwnd) else NOTEPAD
        nodes = [{"id": f"e{i}", "name": c["name"], "role": roles[c["control_type"]]}
                 for i, c in enumerate(controls_for(win))]
        return SimpleNamespace(window=win.title, hwnd=win.hwnd, elements=nodes,
                               raw={"window": {"title": win.title, "process": win.process}, "nodes": nodes})

    engine.observe = observe
    monkeypatch.setattr("nikki.core.permissions.is_granted", lambda _key: True)

    sent = []

    def fake_post(url, **kwargs):
        sent.append(kwargs.get("json"))
        return replies.pop(0)

    def no_other_http(*_a, **_k):
        raise AssertionError("unexpected HTTP request")

    replies: list = []
    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(requests.Session, "request", no_other_http)

    state = NikkiState()
    tts.add_said_listener(state.record_spoken)
    yield SimpleNamespace(state=state, sent=sent, replies=replies)
    tts.remove_said_listener(state.record_spoken)


def _assert_clean(payload, where):
    flat = json.dumps(payload, ensure_ascii=False)
    for marker in MARKERS:
        assert marker not in flat, f"{marker} leaked into {where}"


def test_no_private_content_reaches_any_model_request(world):
    state = world.state
    for said in ("read what's in notepad", "what can I click in notepad", "what can I click in file explorer"):
        commands.handle(said, None, state)
    assert tts.last_said is not None

    commands.handle("click save in notepad", None, state)
    commands.handle("yes", None, state)

    world.replies.extend([
        _model_reply({"tool_calls": [_tool_call("1", "list_windows", {}),
                                     _tool_call("2", "inspect_window", {"app": "notepad"}),
                                     _tool_call("3", "inspect_window", {"app": "file explorer"})]}),
        _model_reply({"tool_calls": [_tool_call("4", "click_control", {"app": "notepad", "control": "File"})]}),
        _model_reply({"content": "I've asked you about the File menu."}),
    ])
    history = state.conversation.build_history()
    AIPlanner(state).plan_and_run("what's on my screen?", history=history)

    assert len(world.sent) == 3
    for i, payload in enumerate(world.sent):
        _assert_clean(payload, f"model request {i + 1}")

    _assert_clean(state.conversation.build_history(), "conversation history")
    _assert_clean(llm._format_context(llm.build_context(state)), "the model's context line")

    tool_results = [json.loads(m["content"]) for m in world.sent[-1]["messages"] if m.get("role") == "tool"]
    listed = [c["name"] for r in tool_results for c in r.get("result", {}).get("controls", [])]
    assert "File" in listed and "(a tab)" in listed
    assert "budget.xlsx" in listed
    assert 'Refresh "(this window)" (F5)' in listed and "(user) (pinned)" in listed
    assert "AppData" not in listed
    assert {"app": "notepad", "windows": 1} in tool_results[0]["result"]["apps"]
    assert "Should I click File in Notepad?" in json.dumps(state.conversation.build_history())


def test_the_local_journal_never_stores_a_read_back_value(world):
    commands.handle("read what's in notepad", None, world.state)
    journal = getattr(world.state, "journal", None)
    assert journal is not None
    entries = json.dumps([(e.kind, e.summary, e.data) for e in journal.recent(200)], ensure_ascii=False)
    assert VALUE not in entries


def test_a_desktop_task_never_shows_private_names_to_the_model(world, engine):
    from nikki.agent.drivers.rust_ctl import _format_snapshot_summary

    notes = _format_snapshot_summary(engine.observe(NOTEPAD.hwnd).raw)
    folder = _format_snapshot_summary(engine.observe(EXPLORER.hwnd).raw)
    _assert_clean([notes, folder.replace(FOLDER, "", 1)], "the desktop task's snapshot")
    assert "(a tab)" in notes and "'File'" in notes
    assert "budget.xlsx" in folder and "AppData" not in folder
