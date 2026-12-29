from __future__ import annotations

import pytest

from agent_harness import BASE, Harness
from nikki.agent.browser_session import AgentError, safe_filename


@pytest.fixture(scope="module")
def h(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("agent_act")
    harness = Harness(tmp)
    harness.uploads = tmp / "uploads"
    harness.uploads.mkdir()
    harness.browser.upload_roots = [harness.uploads]
    yield harness
    harness.close()


def _ref(h, name, url=None):
    if url:
        h.run(h.browser.open(url))
    snap = h.run(h.browser.snapshot())
    return next(r["ref"] for r in snap["refs"] if r["name"] == name)


def test_fill_verifies_and_never_echoes(h):
    ref = _ref(h, "Full name", f"{BASE}/checkout.html")
    data = h.run(h.browser.fill(ref, "Asha Rao"))
    assert data["verified"] and data["field"] == "Full name"
    assert "Asha Rao" not in str(data)


@pytest.mark.parametrize("field", ["Card number", "CVV"])
def test_fill_refuses_card_fields(h, field):
    ref = _ref(h, field, f"{BASE}/checkout.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.fill(ref, "4111111111111111"))
    assert err.value.code == "secret_field"


def test_fill_refuses_password(h):
    ref = _ref(h, "Password", f"{BASE}/login.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.fill(ref, "hunter2"))
    assert err.value.code == "secret_field"


def test_fill_refuses_non_text(h):
    ref = _ref(h, "Place order", f"{BASE}/checkout.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.fill(ref, "x"))
    assert err.value.code == "not_text_field"


def test_select_option(h):
    ref = _ref(h, "Country", f"{BASE}/checkout.html")
    data = h.run(h.browser.select(ref, "Germany"))
    assert data["selected"] == "Germany" and data["verified"]
    with pytest.raises(AgentError):
        h.run(h.browser.select(ref, "Atlantis"))


def test_click_without_effect_reports_no_change(h):
    ref = _ref(h, "Apply coupon", f"{BASE}/checkout.html")
    data = h.run(h.browser.click(ref))
    assert data["changed"] is False


def test_click_submit_navigates_and_refs_go_stale(h):
    ref = _ref(h, "Place order", f"{BASE}/checkout.html")
    data = h.run(h.browser.click(ref))
    assert data["url_changed"] and data["title"] == "Order confirmed"
    with pytest.raises(AgentError) as err:
        h.run(h.browser.click(ref))
    assert err.value.code == "stale_ref"


def test_press_enter_in_field_submits(h):
    ref = _ref(h, "Full name", f"{BASE}/checkout.html")
    data = h.run(h.browser.press("Enter", ref))
    assert data["url_changed"] and "order.html" in data["url"]
    with pytest.raises(AgentError):
        h.run(h.browser.press("Control+W"))


def test_fingerprint_marks_search_fields(h):
    ref = _ref(h, "Search jobs", f"{BASE}/upload.html")
    assert h.run(h.browser.inspect(ref))["search_form"] is True
    name_ref = _ref(h, "Full name", f"{BASE}/checkout.html")
    assert h.run(h.browser.inspect(name_ref))["search_form"] is False


def test_download_lands_in_downloads_dir(h):
    ref = _ref(h, "Price list", f"{BASE}/index.html")
    data = h.run(h.browser.download(ref))
    assert data["file"] == "download.txt" and data["size"] > 0
    assert str(h.browser.downloads) in data["path"]


def test_executable_download_is_refused(h):
    ref = _ref(h, "Get the helper app", f"{BASE}/upload.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.download(ref))
    assert err.value.code == "blocked_file_type"
    assert not list(h.browser.downloads.glob("setup*.exe"))


def test_upload_allowed_and_refused(h, tmp_path):
    ok_file = h.uploads / "resume.pdf"
    ok_file.write_bytes(b"%PDF-1.4 resume")
    ref = _ref(h, "Resume", f"{BASE}/upload.html")
    assert h.run(h.browser.upload(ref, str(ok_file)))["file"] == "resume.pdf"

    outside = tmp_path / "elsewhere.pdf"
    outside.write_bytes(b"x")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.upload(ref, str(outside)))
    assert err.value.code == "upload_outside_roots"

    secret = h.uploads / ".env"
    secret.write_text("KEY=1")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.upload(ref, str(secret)))
    assert err.value.code == "secret_file"

    with pytest.raises(AgentError) as err:
        h.run(h.browser.upload(ref, str(h.uploads / "missing.pdf")))
    assert err.value.code == "no_file"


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


def test_windows_adapter_snapshot_screenshot_and_send_keys(monkeypatch):
    from nikki.agent import apps
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.schemas import AgentAction

    huge_b64 = "A" * 1024
    monkeypatch.setattr(
        apps,
        "app_snapshot",
        lambda window="": {
            "window": window or "Notepad",
            "app": "Notepad",
            "foreground_app": "notepad",
            "window_title": "Notepad",
            "controls_summary": "- Edit: Text Editor",
            "ocr_text": "hello world",
            "screenshot_b64": huge_b64,
            "image_b64": huge_b64,
            "summary": f"App: Notepad\nControls:\n- Edit: Text Editor\n{huge_b64}",
            "verified": True,
        },
    )
    monkeypatch.setattr(
        apps,
        "app_screenshot",
        lambda window="": {
            "window": window or "Notepad",
            "app": "Notepad",
            "foreground_app": "notepad",
            "window_title": "Notepad",
            "screenshot_b64": huge_b64,
            "image_b64": huge_b64,
            "bytes": 768,
            "verified": True,
        },
    )
    sent_calls = []
    monkeypatch.setattr(
        apps,
        "app_send_keys",
        lambda window, text, press_enter=False: sent_calls.append((window, text, press_enter))
        or {"window": window, "length": len(text), "press_enter": press_enter, "verified": True, "evidence": "UI changed"},
    )

    from nikki.agent import drivers
    monkeypatch.setenv(drivers.BACKEND_ENV, "python")
    drivers.set_driver(None)
    adapter = WindowsAdapter()
    snap = adapter.snapshot("Notepad")
    assert snap.ok is True
    assert snap.data["screenshot_b64"] == huge_b64
    assert snap.data["controls_summary"] == "- Edit: Text Editor"
    assert snap.data["ocr_text"] == "hello world"
    assert snap.data["foreground_app"] == "notepad"
    assert huge_b64 not in snap.for_model

    shot = adapter.screenshot("Notepad")
    assert shot.ok is True
    assert shot.data["screenshot_b64"] == huge_b64
    assert shot.data["foreground_app"] == "notepad"
    assert huge_b64 not in shot.for_model
    assert "768 bytes" in shot.for_model

    sk = adapter.call(AgentAction("windows", "app_send_keys", {"window": "Notepad", "text": "secret-line", "press_enter": True}))
    assert sk.ok is True
    assert sent_calls == [("Notepad", "secret-line", True)]
    assert "secret-line" not in sk.for_model


def test_windows_adapter_mouse_dispatch(monkeypatch):
    from nikki.agent import apps
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.browser_session import AgentError
    from nikki.agent.schemas import AgentAction

    calls = []
    monkeypatch.setattr(
        apps,
        "mouse_click",
        lambda x, y, button="left", clicks=1, window="": calls.append(("click", x, y, button, clicks, window))
        or {"x": x, "y": y, "native_x": 999, "native_y": 888, "hwnd": 123, "button": button, "clicks": clicks, "window": window, "verified": True},
    )
    monkeypatch.setattr(
        apps,
        "mouse_drag",
        lambda x1, y1, x2, y2, window="": calls.append(("drag", x1, y1, x2, y2, window))
        or {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "native_from": [1, 2], "native_to": [3, 4], "window": window, "verified": True},
    )
    monkeypatch.setattr(
        apps,
        "mouse_scroll",
        lambda x, y, delta, window="": calls.append(("scroll", x, y, delta, window))
        or {"x": x, "y": y, "native_x": 500, "native_y": 600, "delta": delta, "window": window, "verified": True},
    )

    from nikki.agent import drivers
    monkeypatch.setenv(drivers.BACKEND_ENV, "python")
    drivers.set_driver(None)
    adapter = WindowsAdapter()
    out_click = adapter.call(AgentAction("windows", "mouse_click", {"x": 100, "y": 200, "button": "right", "window": "Notepad"}))
    assert out_click.ok and "999" not in out_click.for_model and "123" not in out_click.for_model

    out_dbl = adapter.call(AgentAction("windows", "mouse_double_click", {"x": 50, "y": 60, "window": "Notepad"}))
    assert out_dbl.ok and calls[-1] == ("click", 50, 60, "left", 2, "Notepad")

    out_drag = adapter.call(AgentAction("windows", "mouse_drag", {"x1": 10, "y1": 20, "x2": 30, "y2": 40}))
    assert out_drag.ok and "native_from" not in out_drag.for_model

    out_scroll = adapter.call(AgentAction("windows", "mouse_scroll", {"x": 10, "y": 20, "delta": -120}))
    assert out_scroll.ok and "500" not in out_scroll.for_model

    monkeypatch.setattr(apps, "mouse_click", lambda *a, **kw: (_ for _ in ()).throw(AgentError("invalid_coords", "Bad coords")))
    bad = adapter.call(AgentAction("windows", "mouse_click", {"x": -1, "y": 10}))
    assert not bad.ok and bad.error == "invalid_coords"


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


def test_browser_adapter_exposes_phase2_schemas_and_annotate_screenshot():
    from nikki.agent.adapters import BROWSER_SCHEMAS, BrowserAdapter
    from nikki.agent.schemas import AgentAction

    class FakeLink:
        def __init__(self):
            self.calls = []

        def call(self, tool, args, timeout_s=45.0):
            self.calls.append((tool, dict(args)))
            return {"ok": True, "for_model": f"{tool} ok", "url": "https://example.test", "changed": True}

    link = FakeLink()
    adapter = BrowserAdapter(link)
    offered = {s["function"]["name"] for s in adapter.tool_schemas()}
    assert {"browser_click_at", "browser_double_click", "browser_right_click", "browser_drag"} <= offered
    assert {"browser_click_at", "browser_double_click", "browser_right_click", "browser_drag"} <= set(BROWSER_SCHEMAS)

    press_prop = BROWSER_SCHEMAS["browser_press"]["function"]["parameters"]["properties"]["key"]
    assert "enum" not in press_prop
    assert "Control+Enter" in press_prop["description"] and "Shift+Tab" in press_prop["description"]

    shot_props = BROWSER_SCHEMAS["browser_screenshot"]["function"]["parameters"]["properties"]
    assert shot_props["annotate"]["type"] == "boolean"

    shot = adapter.screenshot(annotate=True)
    assert shot.ok and link.calls[-1] == ("browser_screenshot", {"annotate": True})

    assert adapter.call(AgentAction("browser", "browser_click_at", {"x": 120, "y": 240})).ok
    assert link.calls[-1] == ("browser_click_at", {"x": 120, "y": 240})
    assert adapter.call(AgentAction("browser", "browser_double_click", {"ref": "e1"})).ok
    assert link.calls[-1] == ("browser_double_click", {"ref": "e1"})
    assert adapter.call(AgentAction("browser", "browser_right_click", {"ref": "e2"})).ok
    assert link.calls[-1] == ("browser_right_click", {"ref": "e2"})
    assert adapter.call(AgentAction("browser", "browser_drag", {"x1": 10, "y1": 20, "x2": 50, "y2": 60})).ok
    assert link.calls[-1] == ("browser_drag", {"x1": 10, "y1": 20, "x2": 50, "y2": 60})
