"""Windows POC tests. No desktop capture, network, launch or input."""

import asyncio
import base64
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from nikki.agent.policy_file import AgentPolicy
from nikki.perception.win32_windows import WindowInfo

from . import __main__ as cli
from . import planner, runner
from .__main__ import execute
from .driver import ACTIONS, Cua, DriverError, StaleReference, bind_tab
from .plan import plan
from .runner import Session


class Desktop:
    def __init__(self):
        self.calls = []
        self.window = {
            "pid": 31,
            "window_id": 88,
            "title": "Calculator",
            "app_name": "Calculator",
            "bounds": {"x": 0, "y": 0, "width": 240, "height": 160},
        }
        self.value = ""
        self.url = "about:blank"
        self.counter = 0
        self.stale = False
        self.secret = False
        self.name = "Seven"
        self.file = None
        stream = io.BytesIO()
        Image.new("RGB", (240, 160)).save(stream, format="PNG")
        self.image = base64.b64encode(stream.getvalue()).decode()
        self.schemas = {}
        path = os.getenv("CUA_POC_SCHEMAS")
        if path:
            self.schemas = {
                t["name"]: t["inputSchema"] for t in json.loads(Path(path).read_text(encoding="utf8"))["tools"]
            }

    def call(self, tool, **args):
        self.calls.append((tool, args))
        if self.schemas:
            import jsonschema

            jsonschema.validate(args, self.schemas[tool])
        if tool == "list_windows":
            return {"windows": [self.window]}
        if tool == "launch_app":
            if "additional_arguments" in args:
                self.file = Path(args["additional_arguments"][0])
                self.window["title"] = self.file.name + " - Notepad"
            return {"pid": 31}
        if tool == "get_desktop_state":
            return {"_image": self.image}
        if tool == "get_window_state":
            self.counter += 1
            return {
                "_image": self.image,
                "elements": [
                    {
                        "role": "Button",
                        "label": self.name,
                        "element_token": f"s{self.counter:08x}:7",
                        "is_password": self.secret,
                    }
                ],
                "observations": [{"role": "Text", "label": "Result", "value": self.value}],
            }
        if tool == "browser_prepare":
            return {"prepared_pid": 31}
        if tool == "get_browser_state":
            if "pid" in args:
                return {"binding_quality": "exact", "target_id": "target", "tabs": [{"active": True, "tab_id": "t1"}]}
            self.counter += 1
            return {
                "url": self.url,
                "snapshot": {
                    "refs": [
                        {"ref": f"p{self.counter}:1", "name": "Name", "actions": ["type"], "value": self.value},
                        {"ref": f"p{self.counter}:2", "name": "Next", "actions": ["click"]},
                    ]
                },
            }
        if tool == "browser_navigate":
            self.url = args["url"]
        elif tool in ("type_text", "browser_type"):
            self.value = args["text"]
        elif tool == "hotkey" and self.file:
            assert args["keys"] == ["ctrl", "s"]
            self.file.write_text(self.value, encoding="utf8")
        elif tool in ACTIONS:
            if self.stale:
                self.stale = False
                raise StaleReference("stale_revision")
            self.value += "7"
        else:
            pytest.fail(tool)
        return {}

    @property
    def actions(self):
        return [(name, args) for name, args in self.calls if name in ACTIONS]


@pytest.fixture
def session(tmp_path, monkeypatch):
    driver = Desktop()
    monkeypatch.setattr(
        runner.win32_windows,
        "window_info",
        lambda hwnd: WindowInfo(
            hwnd, driver.window["title"], "notepad.exe" if driver.file else "calculator.exe", 31, "App", False
        ),
    )
    monkeypatch.setattr(runner.net_guard, "check_dns", lambda u: (True, ""))
    monkeypatch.setattr(runner, "note_matches", lambda win, path, expected: driver.value == expected)
    monkeypatch.setattr(runner.tempfile, "gettempdir", lambda: str(tmp_path))
    prompts = []
    instance = Session(driver, lambda msg: prompts.append(msg) is None, AgentPolicy())
    instance.prompts = prompts
    try:
        yield instance
    finally:
        instance.close()


def task(session, text):
    stats = {"completed": 0, "attempted": 0}
    execute(session, text, None, 0, stats)
    assert stats["completed"] == stats["attempted"]


def test_new_note_readback_and_no_overwrite(session):
    goal = 'Open Notepad and write "Research and review, then lunch" and save as notes.txt'
    task(session, goal)
    assert session.note.read_text() == "Research and review, then lunch"
    assert [t for t, _ in session.driver.actions] == ["launch_app", "type_text", "hotkey"]
    assert len(session.prompts) == 4
    with pytest.raises(FileExistsError):
        task(session, goal)


def test_observe_and_folder(session):
    task(session, "observe desktop then create folder Demo")
    assert (session.folder / "Demo").is_dir()
    assert not session.driver.actions


@pytest.mark.parametrize("example", cli.EXAMPLES)
def test_examples_parse(example):
    assert plan(example)


def test_multiline_and_semicolons_preserve_note(session):
    task(session, 'open Calculator; inspect\nopen Notepad and write "A; B" and save as memo.txt; create folder Demo')
    assert session.note.read_text() == "A; B"
    assert (session.folder / "Demo").is_dir()


def test_batch_waits_for_all_commands(session, monkeypatch):
    answers = iter(["batch", "open Calculator", "click Seven", 'verify "7"', "", "exit"])

    def answer(_):
        value = next(answers)
        if value != "exit":
            assert not session.driver.calls
        return value

    monkeypatch.setattr("builtins.input", answer)
    stats = {"completed": 0, "attempted": 0}
    cli.interactive(session, SimpleNamespace(goal=None, model=None, port=1234, planner="auto"), stats)
    assert stats["completed"] == 3
    assert len(session.prompts) == 2


def test_no_execution_on_invalid_tail(session):
    with pytest.raises(ValueError):
        task(session, "open Calculator; run script")
    assert not session.driver.calls


def test_local_nikki_ollama_plan(session, monkeypatch):
    from nikki.ai import llm, local_brain, ollama_manager

    monkeypatch.setattr(local_brain, "enabled", lambda: False)
    monkeypatch.setenv("NIKKI_LLM_MODEL", "gemma3:4b")
    monkeypatch.setattr(ollama_manager, "list_models_detailed", lambda: [{"name": "gemma3:4b"}])

    def complete(endpoint, payload, timeout, action):
        assert endpoint.base_url == "http://127.0.0.1:11434/v1"
        assert endpoint.model == "gemma3:4b"
        assert payload["messages"][1]["content"] == "Please enter seven in Calculator"
        return {"content": json.dumps({"commands": ["open Calculator", "click Seven", 'verify "7"']})}

    monkeypatch.setattr(llm, "_complete_message_at", complete)
    stats = {"completed": 0, "attempted": 0}
    execute(session, "Please enter seven in Calculator", None, 1234, stats, "auto")
    assert stats["completed"] == 3 and len(session.prompts) == 2


def test_local_brain_invalid_output_never_dispatches(session, monkeypatch):
    from nikki.ai import llm, local_brain

    monkeypatch.setattr(local_brain, "enabled", lambda: True)
    monkeypatch.setattr(local_brain, "ready", lambda: True)

    def complete(endpoint, payload, timeout, action):
        assert endpoint.base_url == local_brain.base_url()
        assert "response_format" not in payload
        return {"content": '{"commands":["open Calculator","run_script"]}'}

    monkeypatch.setattr(llm, "_complete_message_at", complete)
    with pytest.raises(DriverError, match="Invalid local plan"):
        execute(session, "open Calculator", None, 1234, {}, "local")
    assert not session.driver.calls


def test_direct_batch_limit():
    with pytest.raises(ValueError):
        planner.direct_plan(";".join(["inspect"] * 21))


def test_notepad_reuses_process(session, monkeypatch):
    original = session.driver.call

    def forwarded(tool, **args):
        result = original(tool, **args)
        return {"pid": 12345} if tool == "launch_app" else result

    monkeypatch.setattr(session.driver, "call", forwarded)
    task(session, 'open Notepad and write "Hello, I am Nikki!" and save as demo.txt')
    assert session.note.read_text() == "Hello, I am Nikki!"
    assert session.driver.actions[1][1]["pid"] == 31
    assert session.driver.actions[1][1]["delay_ms"] > 0


def test_notepad_refuses_already_open_name(session):
    session.driver.window["title"] = "*demo.txt - Notepad"
    with pytest.raises(DriverError, match="already"):
        task(session, 'open Notepad and write "Hi" and save as demo.txt')
    assert not session.driver.actions


def test_notepad_wont_save_changed_text(session, monkeypatch):
    checks = iter([True, False])
    monkeypatch.setattr(runner, "note_matches", lambda *args: next(checks))
    with pytest.raises(DriverError, match="Save cancelled"):
        task(session, 'open Notepad and write "Hi" and save as demo.txt')
    assert session.note.read_text() == ""
    assert all(name != "hotkey" for name, _ in session.driver.actions)


def test_interactive_misplaced_answers_and_decline(session, monkeypatch, capsys):
    session.confirm = lambda _: False
    answers = iter(
        [
            "yes",
            "maximize then minimize then restore",
            "open Calculator then click Seven",
            "examples",
            "list windows",
            "exit",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    stats = {"completed": 0, "attempted": 0}
    cli.interactive(session, SimpleNamespace(goal=None, model=None, port=1234), stats)
    output = capsys.readouterr().out
    assert "No approval pending" in output and "Choose a window" in output
    assert "open Calculator then inspect" in output
    assert stats == {"completed": 1, "attempted": 3}
    assert not session.driver.actions


def test_task_at_approval_does_not_execute(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    answers = iter(["open Calculator", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert cli.confirm("Test") is False


@pytest.mark.parametrize(
    "text",
    [
        "open cmd",
        "run script",
        "open Notepad and write hi",
        "browse https://localhost",
        "browse file:///tmp",
        "create folder ../oops",
        "create folder CON",
        'open Notepad and type "hello" and save as C:\\secret.txt',
    ],
)
def test_fail_closed(text):
    with pytest.raises(ValueError):
        plan(text)


def test_approval_denied(session):
    session.confirm = lambda _: False
    with pytest.raises(DriverError, match="declined"):
        task(session, "inspect Calculator then click Seven")
    assert not session.driver.actions


def test_disallowed_app(session):
    session.policy = AgentPolicy(launch_apps=())
    with pytest.raises(DriverError):
        task(session, "open Calculator")
    assert not session.prompts and not session.driver.actions


def test_sensitive_field(session):
    session.driver.secret = True
    with pytest.raises(DriverError, match="Sensitive"):
        task(session, 'inspect Calculator then fill "Seven" with "bad"')
    assert not session.driver.actions


def test_changed_target(session):
    def change(_):
        session.driver.name = "Delete"
        return True

    session.confirm = change
    with pytest.raises(DriverError, match="changed"):
        task(session, "inspect Calculator then click Seven")
    assert not session.driver.actions


def test_recovery_gets_fresh_approval_and_token(session):
    session.driver.stale = True
    task(session, 'inspect Calculator then click Seven then verify "7"')
    first, second = session.driver.actions
    assert first[1]["element_token"] != second[1]["element_token"]
    assert len(session.prompts) == 2


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("drag 10,10 to 40,50", "drag"),
        ("double-click 40,40", "double_click"),
        ("right click Seven", "right_click"),
        ("scroll down at 50,50", "scroll"),
        ("press ctrl+a", "hotkey"),
        ("press tab", "press_key"),
        ("click 20,20", "click"),
    ],
)
def test_inputs(session, command, expected):
    task(session, "inspect Calculator then " + command)
    assert session.driver.actions[0][0] == expected


def test_bounds(session):
    with pytest.raises(DriverError, match="outside"):
        task(session, "inspect Calculator then click 240,80")
    assert not session.driver.actions


def test_browser(session):
    task(session, 'browse https://example.org then fill "Name" with "Nikki" then click Next then verify "Nikki7"')
    prepare, navigate, fill, click = session.driver.actions
    assert prepare[1]["profile"] == {"mode": "isolated_new"}
    assert navigate[1]["target_id"] == "target"
    assert fill[1]["ref"] != click[1]["ref"] and click[1]["tab_id"] == "t1"
    assert len(session.prompts) == 4


def test_browser_binding_requires_exact():
    with pytest.raises(DriverError):
        bind_tab({"binding_quality": "heuristic", "target_id": "a"})


def test_window_management_and_move(session, monkeypatch):
    state = SimpleNamespace(minimized=False, maximized=False)

    def show(hwnd, code):
        assert hwnd == 88
        state.minimized, state.maximized = code == 6, code == 3

    api = SimpleNamespace(ShowWindow=show, GetCursorPos=lambda: (40, 30), GetForegroundWindow=lambda: 88)
    monkeypatch.setitem(sys.modules, "win32gui", api)
    monkeypatch.setattr(runner.win32_windows, "window_geometry", lambda hwnd: state)
    monkeypatch.setattr(runner.win32_windows, "root_window_at", lambda x, y: 88)
    task(session, "switch to Calculator then maximize then minimize then restore then move to 40,30")
    assert len(session.prompts) == 5
    assert session.driver.actions[-1] == ("move_cursor", {"x": 40, "y": 30, "scope": "desktop"})


def test_model_gets_image_and_can_only_suggest_commands(session, monkeypatch):
    commands = iter(["inspect Calculator", "click Seven", 'verify "7"'])
    requests = []

    class Connection:
        status = 200

        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1"

        def request(self, method, path, body, headers):
            requests.append(json.loads(body))

        def getresponse(self):
            return self

        def read(self, limit):
            return json.dumps({"choices": [{"message": {"content": json.dumps({"command": next(commands)})}}]})

        def close(self):
            pass

    monkeypatch.setattr(cli.http.client, "HTTPConnection", Connection)
    stats = {"completed": 0, "attempted": 0}
    execute(session, "enter the number seven", "local", 1234, stats)
    assert requests[1]["messages"][1]["content"][1]["type"] == "image_url"
    assert stats["completed"] == 3
    assert len(session.prompts) == 1


def test_changed_window_is_refused(session, monkeypatch):
    task(session, "inspect Calculator")
    monkeypatch.setattr(runner.win32_windows, "window_info", lambda hwnd: None)
    with pytest.raises(DriverError, match="identity"):
        task(session, "click Seven")
    assert not session.driver.actions


def test_reject_ambiguous_target(session, monkeypatch):
    monkeypatch.setattr(session, "windows", lambda: [session.driver.window] * 2)
    with pytest.raises(DriverError, match="found 2"):
        task(session, "focus Calculator")
    assert not session.driver.actions


def test_denied_folder_leaves_no_files(session):
    session.confirm = lambda desc: False
    with pytest.raises(DriverError):
        task(session, "create folder demo")
    assert not session.folder.exists()


def test_unverified_input_never_replayed(session, monkeypatch):
    original = session.driver.call

    def no_effect(tool, **kwargs):
        if tool == "click":
            session.driver.calls.append((tool, kwargs))
            return {}
        return original(tool, **kwargs)

    monkeypatch.setattr(session.driver, "call", no_effect)
    original_until = runner.until
    monkeypatch.setattr(runner, "until", lambda read, matches: original_until(read, matches, 0))
    with pytest.raises(DriverError, match="verify"):
        task(session, "inspect Calculator then click Seven")
    assert len(session.driver.actions) == 1


def test_sdk_detects_errors_and_limits_surface():
    async def result(tool, args):
        return SimpleNamespace(is_error=True, error_code="bad_target")

    driver = object.__new__(Cua)
    driver.sdk = SimpleNamespace(call_tool=result)
    driver.schemas = {"click": {"properties": {}}}
    driver.timings = []
    with asyncio.Runner() as driver.runner:
        with pytest.raises(DriverError, match="Unknown"):
            driver.call("run_script")
        with pytest.raises(DriverError, match="bad_target"):
            driver.call("click")
