from __future__ import annotations

from types import SimpleNamespace

from nikki.agent.adapters import BROWSER_SCHEMAS, BrowserAdapter, WindowsAdapter, to_outcome
from nikki.agent.schemas import AgentAction


class FakeLink:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []
        self.closed = False

    def call(self, tool, args, timeout_s=45.0):
        self.calls.append((tool, args))
        return self.replies.get(tool, {"ok": True, "for_model": f"{tool} ok"})

    def close(self):
        self.closed = True


def test_to_outcome_splits_model_text_from_data():
    out = to_outcome({"ok": True, "for_model": "Shop — https://x", "url": "https://x", "title": "Shop"})
    assert out.ok and out.for_model == "Shop — https://x" and out.data == {"url": "https://x", "title": "Shop"}
    bad = to_outcome({"ok": False, "for_model": "gone", "error": "browser_gone"})
    assert not bad.ok and bad.error == "browser_gone"
    assert to_outcome("garbage").error == "bad_reply"


def test_browser_adapter_inspect_and_context():
    link = FakeLink({
        "browser_inspect": {"ok": True, "for_model": "e3: Place order", "name": "Place order", "origin": "https://x"},
        "browser_status": {"ok": True, "for_model": "", "alive": True, "url": "https://x", "tabs": 1},
    })
    adapter = BrowserAdapter(link)
    element, _ = adapter.inspect("e3")
    assert element["name"] == "Place order"
    assert adapter.context()["alive"] is True
    assert adapter.handles("browser_click") and not adapter.handles("kill_process")
    adapter.close()
    assert link.calls[-1][0] == "browser_close" and link.closed


def test_browser_adapter_reports_missing_elements():
    link = FakeLink({"browser_inspect": {"ok": False, "for_model": "There is no element e9.", "error": "unknown_ref"}})
    element, outcome = BrowserAdapter(link).inspect("e9")
    assert element is None and outcome.error == "unknown_ref"


def test_browser_schemas_never_offer_scripts_or_inspection():
    names = set(BROWSER_SCHEMAS)
    assert "browser_inspect" not in names and "browser_status" not in names
    assert not any("eval" in n or "script" in n for n in names)


def test_windows_adapter_runs_only_its_tools_and_reads_failures():
    calls = []

    def call_tool_sync(name, args, confirmed=False):
        calls.append((name, confirmed))
        if name == "read_file":
            return "Error executing 'read_file': nope"
        return '<tool_output name="search_files" untrusted="true">\nfound 2\n</tool_output>'

    client = SimpleNamespace(call_tool_sync=call_tool_sync, registry=None)
    adapter = WindowsAdapter(client, tools=("search_files", "read_file"))
    assert adapter.call(AgentAction("windows", "search_files", {"query": "x"})).ok
    failed = adapter.call(AgentAction("windows", "read_file", {"path": "x"}))
    assert not failed.ok and failed.error == "failed"
    refused = adapter.call(AgentAction("windows", "kill_process", {"pid": 4}))
    assert not refused.ok and refused.error == "not_available"
    assert calls == [("search_files", False), ("read_file", False)]
    names = [s["function"]["name"] for s in adapter.tool_schemas()]
    assert "move_file" in names and "find_files" in names and "app_open" in names


def test_default_windows_adapter_offers_local_file_and_app_tools():
    adapter = WindowsAdapter()
    assert adapter.tools == ()
    assert not adapter.handles("read_file") and adapter.handles("move_file") and adapter.handles("app_open")
    names = [s["function"]["name"] for s in adapter.tool_schemas()]
    assert "move_file" in names and "recycle_file" in names and "app_click" in names
    assert {"list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys"} <= set(names)
    assert {"browser_scroll", "browser_hover", "browser_wait", "browser_screenshot"} <= set(BROWSER_SCHEMAS)
    assert BROWSER_SCHEMAS["browser_scroll"]["function"]["parameters"]["properties"]["direction"]["enum"] == [
        "down", "up", "top", "bottom"
    ]


def test_browser_adapter_screenshot_keeps_base64_out_of_for_model():
    b64 = "aGVsbG8=" * 20
    link = FakeLink({
        "browser_screenshot": {
            "ok": True,
            "for_model": f"data:image/jpeg;base64,{b64}",
            "image_b64": b64,
            "mime_type": "image/jpeg",
            "url": "https://example.test",
            "title": "Example",
        },
    })
    out = BrowserAdapter(link).screenshot(full_page=True)
    assert out.ok
    assert out.data["image_b64"] == b64
    assert out.data["mime_type"] == "image/jpeg"
    assert b64 not in out.for_model and "data:image" not in out.for_model
    assert link.calls == [("browser_screenshot", {"full_page": True})]


def test_windows_adapter_formats_controls_inspects_target_and_calls_new_app_tools(monkeypatch):
    from nikki.agent import apps

    calls = []
    monkeypatch.setattr(
        apps, "app_controls",
        lambda w: {"window": w, "controls": [{"name": "Save"}], "count": 1, "summary": "Controls in Notepad: Save [Button]"},
        raising=False,
    )
    monkeypatch.setattr(
        apps, "app_type",
        lambda w, c, t, replace=False: (calls.append(("type", w, c, t, replace)), {"window": w, "control": c, "verified": True})[1],
        raising=False,
    )
    monkeypatch.setattr(
        apps, "list_windows",
        lambda: {"windows": [{"title": "Notepad", "process": "notepad"}], "summary": "1 window: Notepad"},
        raising=False,
    )
    monkeypatch.setattr(
        apps, "app_inspect",
        lambda w, include_ocr=True: {"window": w, "summary": f"Text in {w}: hello", "verified": True},
        raising=False,
    )
    monkeypatch.setattr(
        apps, "window_manage",
        lambda app, action, side="": {"app": app, "action": action, "summary": f"{action} {app}", "verified": True},
        raising=False,
    )
    monkeypatch.setattr(
        apps, "app_hotkey",
        lambda w, keys: (calls.append(("hotkey", w, keys)), {"window": w, "summary": f"Pressed {keys}"})[1],
        raising=False,
    )
    monkeypatch.setattr(
        apps, "app_send_keys",
        lambda w, text: (calls.append(("send_keys", w, text)), {"window": w, "summary": f"Sent to {w}"})[1],
        raising=False,
    )
    monkeypatch.setattr(
        apps, "inspect_target",
        lambda w: {"hwnd": 42, "title": "Untitled - Notepad", "process": "notepad"} if "note" in w.lower() else None,
        raising=False,
    )

    adapter = WindowsAdapter()
    assert adapter.call(AgentAction("windows", "app_controls", {"window": "Notepad"})).for_model == "Controls in Notepad: Save [Button]"
    assert adapter.call(AgentAction("windows", "app_type", {"window": "Notepad", "control": "Edit", "text": "hi", "replace": True})).ok
    assert ("type", "Notepad", "Edit", "hi", True) in calls
    assert adapter.call(AgentAction("windows", "list_windows", {})).for_model == "1 window: Notepad"
    assert adapter.call(AgentAction("windows", "app_inspect", {"window": "Notepad"})).for_model == "Text in Notepad: hello"
    assert adapter.call(AgentAction("windows", "window_manage", {"app": "Notepad", "action": "snap", "side": "left"})).for_model == "snap Notepad"
    assert adapter.call(AgentAction("windows", "app_hotkey", {"window": "Notepad", "keys": "ctrl+s"})).ok
    assert adapter.call(AgentAction("windows", "app_send_keys", {"window": "Notepad", "text": "hello"})).ok

    fp, out = adapter.inspect("Notepad")
    assert out.ok and fp["hwnd"] == 42 and fp["type"] == "notepad" and "Untitled - Notepad" in fp["name"]
    missing, err = adapter.inspect("MissingApp")
    assert missing is None and not err.ok and err.error == "window_not_found"
