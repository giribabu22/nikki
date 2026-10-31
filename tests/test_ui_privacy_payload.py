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
from nikki.automation.ui_automation import UIResult
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

VALUE = "SYNTHVALUE7731"  # a field's contents
TAB = "SYNTHTAB4512"  # an unsaved Notepad tab's first line
NOTEPAD_TITLE = "SYNTHTITLE9090"
FOLDER = "SYNTHFOLDER2026"  # Explorer's window title is the folder name
USER = "SYNTHUSER5150"  # the Windows user name, part of every path under the profile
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
def world(monkeypatch):
    register_all_intents(commands)
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "true")
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "synthetic-test-key")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://127.0.0.1:9")  # unroutable, if all else failed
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
    # What Explorer really exposes (measured live, 2026-10-31): the folder name
    # again in the tab, Refresh and Search, and the whole path as breadcrumbs.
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

    monkeypatch.setattr(ui_automation, "list_controls", lambda win, **k: UIResult(
        True, "listed", True, {"window": win.title, "controls": controls_for(win), "truncated": False}))
    monkeypatch.setattr(ui_automation, "read_control", lambda win, name=None: UIResult(
        True, "Read Text editor.", True, {"window": win.title, "value": f"pin is {VALUE}",
                                          "control": {"name": "Text editor", "control_type": "Document"}}))
    monkeypatch.setattr(ui_automation, "click_control", lambda win, name, **k: UIResult(
        True, f"Clicked {name}.", True, {"window": win.title, "title_after": win.title,
                                         "control": {"name": name, "control_type": "MenuItem"}}))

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
    tts.add_said_listener(state.record_spoken)  # as bubble.py does: spoken lines -> history
    yield SimpleNamespace(state=state, sent=sent, replies=replies)
    tts.remove_said_listener(state.record_spoken)


def _assert_clean(payload, where):
    flat = json.dumps(payload, ensure_ascii=False)
    for marker in MARKERS:
        assert marker not in flat, f"{marker} leaked into {where}"


def test_no_private_content_reaches_any_model_request(world):
    state = world.state
    # 1. Voice, no model involved: she reads the field aloud and lists Notepad.
    for said in ("read what's in notepad", "what can I click in notepad", "what can I click in file explorer"):
        commands.handle(said, None, state)
    assert tts.last_said is not None

    # 2. A confirmed voice click.
    commands.handle("click save in notepad", None, state)
    commands.handle("yes", None, state)

    # 3. An AI turn that uses every UI tool, with history and context.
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

    # The same history and context the streamed-reply path (commands._ai_reply) sends.
    _assert_clean(state.conversation.build_history(), "conversation history")
    _assert_clean(llm._format_context(llm.build_context(state)), "the model's context line")

    # And the checks really saw the data flow (not a vacuous pass):
    everything = json.dumps(world.sent, ensure_ascii=False)
    assert "(read the text in Notepad aloud)" in everything  # history kept the fact, not the value
    tool_results = [json.loads(m["content"]) for m in world.sent[-1]["messages"] if m.get("role") == "tool"]
    listed = [c["name"] for r in tool_results for c in r.get("result", {}).get("controls", [])]
    assert "File" in listed and "(a tab)" in listed  # the filtered control list reached the model
    assert "budget.xlsx" in listed  # by design: names in a folder listing are visible (see the audit)
    assert 'Refresh "(this window)" (F5)' in listed and "(user) (pinned)" in listed
    assert "AppData" not in listed  # breadcrumbs left out entirely
    assert {"app": "notepad", "windows": 1} in tool_results[0]["result"]["apps"]
    assert "Should I click File in Notepad?" in json.dumps(state.conversation.build_history())


def test_the_local_journal_never_stores_a_read_back_value(world):
    commands.handle("read what's in notepad", None, world.state)
    journal = getattr(world.state, "journal", None)
    assert journal is not None
    entries = json.dumps([(e.kind, e.summary, e.data) for e in journal.recent(200)], ensure_ascii=False)
    assert VALUE not in entries
