from __future__ import annotations

from nikki.agent import apps
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction
from nikki.automation import active_context
from nikki.core.intents import REGISTRY


def test_clipboard_tools_read_and_write(monkeypatch):
    import os
    import pyperclip
    from nikki.perception.win32_windows import WindowInfo

    buf = {"text": "initial", "seq": 42}
    monkeypatch.setattr(pyperclip, "paste", lambda: buf["text"])

    def _copy(s):
        buf["text"] = s
        buf["seq"] += 1

    monkeypatch.setattr(pyperclip, "copy", _copy)
    monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda: buf["seq"])
    monkeypatch.setattr(
        apps,
        "_clipboard_owner_window",
        lambda: WindowInfo(101, "notes.txt - Notepad", "notepad.exe", 9999, "Notepad", False),
    )

    r = WindowsAdapter().call(AgentAction("windows", "clipboard_read", {}))
    assert r.ok and r.data["text"] == "initial" and r.data["verified"]

    monkeypatch.setattr(
        apps,
        "_clipboard_owner_window",
        lambda: WindowInfo(102, "Nikki", "python.exe", os.getpid(), "Static", False),
    )
    w = WindowsAdapter().call(AgentAction("windows", "clipboard_write", {"text": "copied text"}))
    assert w.ok and w.data["verified"] and buf["text"] == "copied text"

    dec_r = classify(AgentAction("windows", "clipboard_read", {}), policy=AgentPolicy())
    dec_w = classify(AgentAction("windows", "clipboard_write", {"text": "hi"}), policy=AgentPolicy())
    assert dec_r.allowed and dec_r.action_class == ActionClass.READ
    assert dec_w.allowed and dec_w.action_class == ActionClass.INPUT


def test_active_context_detects_sites_and_apps_and_suggests_actions():
    kind, label, _ = active_context.detect_active("msedge.exe", "Believer - YouTube - Microsoft Edge")
    assert kind == "browser" and label == "YouTube"
    actions = active_context.suggest_actions(kind, label)
    labels = [a[0] for a in actions]
    assert any("Search this page" in l for l in labels)
    assert any("YouTube" in l for l in labels)

    kind_c, label_c, _ = active_context.detect_active("code.exe", "task_runner.py - nikki - Visual Studio Code")
    assert kind_c == "code" and label_c == "Code"
    assert any("Explain error" in a[0] for a in active_context.suggest_actions(kind_c, label_c))

    kind_f, label_f, _ = active_context.detect_active("explorer.exe", "Downloads")
    assert kind_f == "files" and label_f == "File Explorer"
    assert any("Tidy Downloads" in a[0] for a in active_context.suggest_actions(kind_f, label_f))


def test_active_find_and_what_can_we_do_here_intents(monkeypatch):
    from nikki.automation import commands  # ensures intents are registered
    from nikki.interaction import tts

    assert commands is not None
    sent = []
    monkeypatch.setattr(active_context, "find_in_active_window", lambda q: (True, f"Searching for {q}"))
    monkeypatch.setattr(tts, "say", lambda *a, **k: None)

    intent, info = REGISTRY.match("search this page for wireless earbuds")
    assert intent.name == "ACTIVE_FIND" and info == {"query": "wireless earbuds"}

    intent2, info2 = REGISTRY.match("find Sam in this window")
    assert intent2.name == "ACTIVE_FIND" and info2 == {"query": "sam"}

    intent3, _ = REGISTRY.match("what can we do in this window?")
    assert intent3.name == "WHAT_CAN_WE_DO_HERE"
