"""Tests for structural screen inspection (Windows controls, tabs, terminal buffer)."""
from __future__ import annotations



from nikki.ai import llm
from nikki.automation.ui_automation import UIResult
from nikki.perception import proactive_vision as pv
from nikki.perception import screen_inspector
from nikki.perception.screen_inspector import ScreenInspection, _clean_ansi, _find_errors
from nikki.perception.win32_windows import WindowInfo


def test_clean_ansi():
    raw = "\x1b[31mError:\x1b[0m Failed to connect to \x1b[1mserver\x1b[0m"
    assert _clean_ansi(raw) == "Error: Failed to connect to server"


def test_find_errors():
    sample = """
    Traceback (most recent call last):
      File "test.py", line 12, in <module>
    ImportError: cannot import name 'foobar' from 'nikki'
    npm ERR! code ELIFECYCLE
    Process finished with exit code 1
    """
    errors = _find_errors(sample)
    assert len(errors) >= 3
    assert any("ImportError" in e for e in errors)
    assert any("npm ERR!" in e for e in errors)
    assert any("exit code 1" in e for e in errors)


def test_screen_inspection_to_prompt():
    insp = ScreenInspection(
        active_title="proactive_vision.py - nikki - Visual Studio Code",
        active_process="code.exe",
        active_app="VS Code",
        active_text="def analyze_screen(): pass",
        active_tabs=["proactive_vision.py", "screen_inspector.py"],
        open_windows=[("Windows Terminal", "PowerShell"), ("Google Chrome", "GitHub")],
        terminal_info=("PowerShell", "pytest passed in 1.2s"),
        browser_tabs=["GitHub", "Google Docs"],
        controls=["Button: Run", "Button: Debug"],
        detected_errors=[],
    )
    prompt = insp.to_prompt("What is on my screen?")
    assert "Active Application: VS Code (code.exe)" in prompt
    assert 'Active Window Title: "proactive_vision.py - nikki - Visual Studio Code"' in prompt
    assert "proactive_vision.py, screen_inspector.py" in prompt
    assert "pytest passed in 1.2s" in prompt
    assert "GitHub, Google Docs" in prompt
    assert "Button: Run, Button: Debug" in prompt


def test_screen_inspection_to_spoken_summary():
    insp = ScreenInspection(
        active_title="proactive_vision.py - nikki",
        active_process="code.exe",
        active_app="VS Code",
        active_tabs=["proactive_vision.py", "screen_inspector.py"],
        open_windows=[("Windows Terminal", "PowerShell")],
        terminal_info=("PowerShell", "Build successful"),
        browser_tabs=["GitHub"],
    )

    summary = insp.to_spoken_summary("Look at my screen and tell me what you see")
    assert "VS Code" in summary
    assert "proactive_vision.py" in summary

    tabs_summary = insp.to_spoken_summary("What tabs do I have open?")
    assert "proactive_vision.py" in tabs_summary or "GitHub" in tabs_summary

    term_summary = insp.to_spoken_summary("What is in my terminal?")
    assert "PowerShell" in term_summary
    assert "Build successful" in term_summary

    insp.detected_errors = ["ImportError: No module named request"]
    err_summary = insp.to_spoken_summary("What is this error?")
    assert "ImportError" in err_summary


def test_inspect_screen_with_mocked_windows(monkeypatch):
    mock_active = WindowInfo(
        hwnd=1001,
        title="Admin: Windows PowerShell",
        process="powershell.exe",
        pid=1234,
        class_name="ConsoleWindowClass",
        minimized=False,
    )
    mock_editor = WindowInfo(
        hwnd=1002,
        title="main.py - VS Code",
        process="code.exe",
        pid=5678,
        class_name="Chrome_WidgetWin_1",
        minimized=False,
    )

    monkeypatch.setattr(screen_inspector, "get_foreground_window", lambda: mock_active)
    monkeypatch.setattr(
        screen_inspector.win32_windows, "list_windows", lambda include_minimized=False: [mock_active, mock_editor]
    )

    def fake_inspect_window(win, limit=15):
        if win.process == "powershell.exe":
            return UIResult(
                True,
                "ok",
                data={
                    "tabs": ["PowerShell"],
                    "text": "PS C:\\Users> python test.py\nSyntaxError: invalid syntax",
                    "controls": ["Button: Close"],
                },
            )
        return UIResult(True, "ok", data={"tabs": ["main.py"], "text": "print('hello')", "controls": []})

    monkeypatch.setattr(screen_inspector.ui_automation, "inspect_window", fake_inspect_window)
    monkeypatch.setattr(screen_inspector.ui_automation, "available", lambda: True)

    insp = screen_inspector.inspect_screen()
    assert insp.active_process == "powershell.exe"
    assert "SyntaxError: invalid syntax" in insp.active_text
    assert len(insp.detected_errors) > 0
    assert "SyntaxError" in insp.detected_errors[0]
    assert insp.terminal_info is not None
    assert "SyntaxError" in insp.terminal_info[1]


def test_analyze_screen_falls_back_to_text_llm_when_vision_model_cannot_see(monkeypatch):
    monkeypatch.setattr(llm, "vision_available", lambda: True)
    monkeypatch.setattr(llm, "query_vision", lambda *a, **k: None)
    monkeypatch.setattr(pv, "capture_screen_jpeg", lambda: b"\xff\xd8fake")

    mock_insp = ScreenInspection(
        active_title="app.py - VS Code",
        active_process="code.exe",
        active_app="VS Code",
        active_text="x = 10",
        active_tabs=["app.py"],
        open_windows=[("Windows Terminal", "PowerShell")],
        terminal_info=("PowerShell", "Server running on port 8000"),
    )
    monkeypatch.setattr(screen_inspector, "inspect_screen", lambda: mock_insp)

    called_chat = []

    def fake_chat(messages, max_tokens=150, temperature=0.7, timeout=20.0):
        called_chat.append(messages)
        return "You're currently editing app.py in VS Code with your server running in PowerShell."

    monkeypatch.setattr(llm, "chat", fake_chat)

    result = pv.analyze_screen("Look at my screen and tell me what you see")
    assert result == "You're currently editing app.py in VS Code with your server running in PowerShell."
    assert len(called_chat) == 1
    prompt_sent = called_chat[0][-1]["content"]
    assert "VS Code" in prompt_sent
    assert "app.py" in prompt_sent
    assert "Server running on port 8000" in prompt_sent


def test_analyze_screen_falls_back_to_summary_if_llm_chat_fails(monkeypatch):
    monkeypatch.setattr(llm, "vision_available", lambda: False)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: None)

    mock_insp = ScreenInspection(
        active_title="notes.txt - Notepad",
        active_process="notepad.exe",
        active_app="Notepad",
        active_tabs=["notes.txt"],
        open_windows=[("Chrome", "Google Search")],
    )
    monkeypatch.setattr(screen_inspector, "inspect_screen", lambda: mock_insp)

    result = pv.analyze_screen("What is on my screen?")
    assert "Notepad" in result
    assert "notes.txt" in result


def test_screen_inspection_structured_elements_and_redaction(monkeypatch):
    from nikki.automation import ui_automation as ui
    from nikki.perception.screen_inspector import UIElementNode

    class FakeControl:
        def __init__(self, kind, name, rect=None, automation_id="", enabled=True, patterns=None):
            self.ControlTypeName = f"{kind}Control"
            self.Name = name
            self.AutomationId = automation_id
            self.IsEnabled = enabled
            self.IsPassword = False
            self.ClassName = ""
            self.BoundingRectangle = rect
            self._patterns = patterns or {}

        def GetPattern(self, pid):
            return self._patterns.get(pid)

    class FakeUIA:
        class PatternId:
            InvokePattern = "Invoke"
            TogglePattern = "Toggle"
            SelectionItemPattern = "SelectionItem"
            ExpandCollapsePattern = "ExpandCollapse"
            ValuePattern = "Value"
            TextPattern = "Text"

        def __init__(self, controls):
            self._controls = controls

        def UIAutomationInitializerInThread(self):
            import contextlib
            return contextlib.nullcontext()

        def ControlFromHandle(self, hwnd):
            return object()

        def WalkControl(self, root, includeTop=False, maxDepth=30):
            for c in self._controls:
                yield c, 1

    monkeypatch.setenv("USERNAME", "SecretUser99")
    win = WindowInfo(
        hwnd=202,
        title="*SecretNote.txt - Notepad",
        process="notepad.exe",
        pid=4242,
        class_name="Notepad",
        minimized=False,
    )
    fake_controls = [
        FakeControl("TabItem", "SecretNote.txt", rect=(10, 5, 110, 35)),
        FakeControl(
            "Button",
            "Save for SecretUser99",
            rect=(200, 40, 280, 72),
            automation_id="btnSave",
            patterns={"Invoke": object()},
        ),
    ]
    monkeypatch.setattr(ui, "_uia", lambda: FakeUIA(fake_controls))
    monkeypatch.setattr(ui, "available", lambda: True)
    monkeypatch.setattr(screen_inspector.win32_windows, "window_info", lambda hwnd: win)
    monkeypatch.setattr(screen_inspector.win32_windows, "list_windows", lambda include_minimized=False: [win])
    monkeypatch.setattr(screen_inspector, "get_foreground_window", lambda: win)

    insp = screen_inspector.inspect_screen()
    assert len(insp.elements) == 2
    assert isinstance(insp.elements[1], UIElementNode)
    save_el = insp.find_element("Save for SecretUser99", control_type="Button")
    assert save_el is not None
    assert save_el.rect == (200, 40, 280, 72)
    assert save_el.center == (240, 56)
    assert save_el.automation_id == "btnSave"
    assert save_el.patterns == ("Invoke",)

    scrubbed = insp.to_model_elements()
    assert scrubbed[0]["name"] == "(a tab)"
    assert "SecretUser99" not in scrubbed[1]["name"]
    assert "(user)" in scrubbed[1]["name"]
    assert scrubbed[1]["rect"] == [200, 40, 280, 72]

