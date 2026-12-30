from __future__ import annotations

from types import SimpleNamespace

from nikki.agent.adapters import BROWSER_SCHEMAS, WindowsAdapter, to_outcome
from nikki.agent.schemas import AgentAction


def test_to_outcome_splits_model_text_from_data():
    out = to_outcome({"ok": True, "for_model": "Shop — https://x", "url": "https://x", "title": "Shop"})
    assert out.ok and out.for_model == "Shop — https://x" and out.data == {"url": "https://x", "title": "Shop"}
    bad = to_outcome({"ok": False, "for_model": "gone", "error": "browser_gone"})
    assert not bad.ok and bad.error == "browser_gone"
    assert to_outcome("garbage").error == "bad_reply"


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


def test_windows_adapter_formats_controls_inspects_target_and_calls_new_app_tools(engine):
    from nikki.agent.agent_common import AgentError
    from nikki.agent.drivers import Observation

    window = {"hwnd": 42, "pid": 7, "title": "Untitled - Notepad", "process": "notepad", "process_name": "notepad.exe"}
    engine.result.update(
        query_controls={"window": window, "controls": [{"name": "Save"}], "summary": "Controls in Notepad: Save [Button]"},
        list_windows={"windows": [window], "summary": "1 window: Notepad"},
        observe=Observation(window=window["title"], hwnd=42, elements=({"id": "e1", "name": "Edit", "role": "edit", "rect": [0, 0, 9, 9]},), raw={"window": window, "window_title": window["title"], "hwnd": 42,
                                 "elements": [{"id": "e1", "name": "Edit", "role": "edit", "rect": [0, 0, 9, 9]}]}),
    )
    sent = []
    engine.client.call = lambda op, args: sent.append((op, args)) or {"verified": True}
    adapter = WindowsAdapter()

    def use(tool, **args):
        return adapter.call(AgentAction("windows", tool, args))

    assert use("app_controls", window="Notepad").for_model == "Controls in Notepad: Save [Button]"
    assert use("app_snapshot", window="Notepad").ok
    assert use("app_type", window="Notepad", control="Edit", text="hi", replace=True).ok
    assert sent == [("set_value", {"element_id": "e1", "expected_role": "edit", "expected_name": "Edit",
                                   "expected_rect": [0, 0, 9, 9], "value": "hi"})]
    assert use("list_windows").ok
    assert use("window_manage", app="Notepad", action="snap", side="left").ok
    assert use("app_hotkey", window="Notepad", keys="ctrl+s").ok
    assert use("app_send_keys", window="Notepad", text="hello").ok
    assert {"manage_window", "hotkey", "send_keys"} <= {c[0] for c in engine.calls}

    fp, out = adapter.inspect("Notepad")
    assert out.ok and fp["hwnd"] == 42 and "Untitled - Notepad" in fp["name"]
    engine.fail["observe"] = AgentError("no_window", "I couldn't find an open window for 'MissingApp'.")
    missing, err = adapter.inspect("MissingApp")
    assert missing is None and not err.ok


def test_a_missing_engine_is_named_instead_of_blaming_windows():
    out = WindowsAdapter().call(AgentAction("windows", "app_controls", {"window": "Notepad"}))
    assert out.error == "sidecar_missing" and "nikki-ctl.exe" in out.for_model
