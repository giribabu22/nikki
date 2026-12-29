from __future__ import annotations


from nikki.agent.agent_common import safe_filename


def test_safe_filename():
    assert safe_filename("../../evil.txt") == "evil.txt"
    assert safe_filename('a<b>:c?.pdf') == "a_b__c_.pdf"
    assert safe_filename("CON.txt").startswith("download_")


def test_windows_adapter_schemas_include_wave2_tools_and_press_enter():
    from nikki.agent.adapters import LOCAL_SCHEMAS, WindowsAdapter

    send_keys_props = LOCAL_SCHEMAS["app_send_keys"]["function"]["parameters"]["properties"]
    assert send_keys_props["press_enter"]["type"] == "boolean"

    expected = {
        "app_snapshot",
        "app_screenshot",
        "mouse_click",
        "mouse_double_click",
        "mouse_drag",
        "mouse_scroll",
        "write_file",
        "edit_file",
        "shell_exec",
    }
    adapter = WindowsAdapter()
    schema_names = {s["function"]["name"] for s in adapter.tool_schemas()}
    assert expected.issubset(LOCAL_SCHEMAS.keys())
    assert expected.issubset(schema_names)
    for tool_name in expected:
        assert adapter.handles(tool_name)


def test_windows_adapter_file_write_edit_and_shell_exec(tmp_path, monkeypatch):
    import sys
    from nikki.agent import files, shell
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.schemas import AgentAction

    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    proj = tmp_path / "projects" / "app"
    proj.mkdir(parents=True)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")
    monkeypatch.setenv("NIKKI_PROJECTS_DIR", str(tmp_path / "projects"))

    adapter = WindowsAdapter()
    written = adapter.call(AgentAction("windows", "write_file", {"path": "Documents/note.txt", "content": "SECRET_BODY_TOKEN\nline2"}))
    assert written.ok and written.data["verified"] is True
    assert "SECRET_BODY_TOKEN" not in written.for_model
    assert written.data["undo_id"] not in written.for_model

    blocked_ow = adapter.call(AgentAction("windows", "write_file", {"path": "Documents/note.txt", "content": "new"}))
    assert not blocked_ow.ok and blocked_ow.error == "file_exists"

    edited = adapter.call(AgentAction("windows", "edit_file", {"path": "Documents/note.txt", "old_text": "line2", "new_text": "line_two"}))
    assert edited.ok and edited.data["verified"] is True
    assert "line_two" in (home / "Documents" / "note.txt").read_text(encoding="utf-8")
    assert "SECRET_BODY_TOKEN" not in edited.for_model

    py = f'"{sys.executable}"'
    sh_ok = adapter.call(AgentAction("windows", "shell_exec", {"command": f'{py} -c "print(123)"', "cwd": str(proj)}))
    assert sh_ok.ok and sh_ok.data["exit_code"] == 0 and sh_ok.data["verified"] is True
    assert "123" in sh_ok.for_model

    sh_fail = adapter.call(AgentAction("windows", "shell_exec", {"command": f'{py} -c "import sys; sys.exit(4)"', "cwd": str(proj)}))
    assert not sh_fail.ok and sh_fail.data["exit_code"] == 4

    monkeypatch.setattr(
        shell,
        "shell_exec",
        lambda command, cwd="", timeout_s=30: {
            "ok": False,
            "exit_code": -1,
            "stdout": "",
            "stderr": "",
            "cwd": cwd,
            "timed_out": True,
            "verified": False,
            "error": "Command timed out after 1s.",
        },
    )
    sh_to = adapter.call(AgentAction("windows", "shell_exec", {"command": "echo hi", "cwd": str(proj), "timeout_s": 1}))
    assert not sh_to.ok and sh_to.data["timed_out"] is True and sh_to.error == "timeout"


def test_browser_adapter_offers_only_looking_things_up(monkeypatch):
    from nikki.agent import open_browser
    from nikki.agent.adapters import BrowserAdapter
    from nikki.agent.schemas import AgentAction, ToolOutcome

    asked = []
    monkeypatch.setattr(open_browser, "agent_tool", lambda tool, args: asked.append((tool, args)) or ToolOutcome(True, "ok"))
    adapter = BrowserAdapter()
    assert {s["function"]["name"] for s in adapter.tool_schemas()} == {"browser_open", "browser_search", "browser_read"}
    assert not adapter.handles("browser_click")
    assert adapter.call(AgentAction("browser", "browser_search", {"query": "lamps"})).ok
    assert asked == [("browser_search", {"query": "lamps"})]
