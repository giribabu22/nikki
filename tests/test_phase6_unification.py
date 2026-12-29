"""Regression tests for Phase 6 — voice, window_controller, web_actions & Hub UI Rust unification."""
from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from nikki.agent import drivers
from nikki.agent.browser_session import AgentError
from nikki.automation import ui_automation, ui_intents, web_actions, window_controller
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo
from nikki.ui.ui_agent_mcp_settings import AgentMCPSettings


class _FakeRustDriver:
    name = "rust"
    available = True

    def __init__(self, *, fail: Exception | None = None):
        self.calls: list[tuple] = []
        self.fail = fail

    def _hit(self, *args):
        self.calls.append(args)
        if self.fail is not None:
            raise self.fail

    def focus(self, app):
        self._hit("focus", app)
        return {"app": app}

    def manage_window(self, app, action, side=""):
        self._hit("manage_window", app, action, side)
        return {"app": app}

    def close_app(self, app):
        self._hit("close_app", app)
        return {"app": app}

    def hotkey(self, win, keys):
        self._hit("hotkey", win, keys)
        return {"sent": True}

    def send_keys(self, win, text, press_enter=False):
        self._hit("send_keys", win, text, press_enter)
        return {"sent": True}

    def list_browser_tabs(self, win):
        self._hit("list_browser_tabs", win)
        return {"tabs": [{"title": "Docs"}, {"title": "GitHub"}]}

    def activate_browser_tab(self, win, query):
        self._hit("activate_browser_tab", win, query)
        return {"tab": {"title": query}}

    def observe(self, win):
        self._hit("observe", win)
        return SimpleNamespace(
            window="notes.txt - Notepad",
            elements=[{"id": "e1", "name": "Save", "role": "Button", "automation_id": "btnSave", "is_protected": False}],
        )

    def click_control(self, win, control):
        self._hit("click_control", win, control)
        return {"control": control, "window": "notes.txt - Notepad", "verified": True}

    def type_into(self, win, control, text, replace=False):
        self._hit("type_into", win, control, text, replace)
        return {"control": control, "verified": True}


def test_window_controller_routes_all_ops_through_rust_without_pyautogui_fallback(monkeypatch):
    win = WindowInfo(101, "Docs - Google Chrome", "chrome.exe", 555, "Chrome_WidgetWin_1", False)
    fake = _FakeRustDriver()
    drivers.set_driver(fake)
    try:
        monkeypatch.setattr(win32_windows, "find_windows", lambda _q: [win])
        monkeypatch.setattr(window_controller.time, "sleep", lambda _s: None)
        # Fail if legacy pyautogui path is ever imported/called.
        from nikki.interaction import system_control

        monkeypatch.setattr(system_control, "pyautogui", None)

        assert window_controller.focus_target("chrome")[0] is True
        assert window_controller.minimize_target("chrome")[0] is True
        assert window_controller.maximize_target("chrome")[0] is True
        assert window_controller.restore_target("chrome")[0] is True
        assert window_controller.snap_target("chrome", "right")[0] is True
        assert window_controller.close_target("chrome")[0] is True
        assert window_controller.switch_browser_tab("GitHub")[0] is True
        ok_tabs, tabs, _ = window_controller.list_browser_tabs()
        assert ok_tabs and tabs == ["Docs", "GitHub"]
        assert window_controller.new_browser_tab("example.com")[0] is True
        assert window_controller.close_browser_tab()[0] is True
        assert window_controller.refresh_browser()[0] is True
        assert window_controller.navigate_browser("example.com")[0] is True
        assert window_controller.reopen_browser_tab()[0] is True
        assert window_controller.zoom_browser("in")[0] is True
        assert window_controller.zoom_browser("out")[0] is True
        assert window_controller.zoom_browser("reset")[0] is True
        assert window_controller.next_browser_tab()[0] is True
        assert window_controller.previous_browser_tab()[0] is True
        assert window_controller.browser_go_back()[0] is True
        assert window_controller.browser_go_forward()[0] is True

        ops = [c[0] for c in fake.calls]
        assert "activate_browser_tab" in ops
        assert "list_browser_tabs" in ops
        assert "manage_window" in ops
        assert "close_app" in ops
        assert ("hotkey", "101", "alt+left") in fake.calls
        assert ("hotkey", "101", "alt+right") in fake.calls
        assert ("hotkey", "101", "ctrl+r") in fake.calls
        assert ("hotkey", "101", "ctrl+w") in fake.calls

        # Private/incognito browser window must be blocked before calling Rust driver.
        priv = WindowInfo(102, "Secret - InPrivate - Microsoft Edge", "msedge.exe", 556, "Chrome_WidgetWin_1", False)
        monkeypatch.setattr(win32_windows, "find_windows", lambda _q: [priv])
        fake.calls.clear()
        ok, msg = window_controller.close_browser_tab()
        assert ok is False and fake.calls == []
        assert msg

        # Native error must fail closed (never silently fall back to pyautogui).
        monkeypatch.setattr(win32_windows, "find_windows", lambda _q: [win])
        err_drv = _FakeRustDriver(fail=AgentError("sidecar_stopped", "bridge down"))
        drivers.set_driver(err_drv)
        ok, msg = window_controller.refresh_browser()
        assert ok is False and "bridge down" in msg
    finally:
        drivers.set_driver(None)


def test_web_actions_browse_scroll_uses_rust_driver_when_native(monkeypatch):
    win = WindowInfo(201, "Docs - Google Chrome", "chrome.exe", 777, "Chrome_WidgetWin_1", False)
    fake = _FakeRustDriver()
    drivers.set_driver(fake)
    try:
        from nikki.agent import window_guard

        monkeypatch.setattr(web_actions, "active_browse_page", lambda *_a, **_kw: None)
        monkeypatch.setattr(window_guard, "foreground_window", lambda: win)
        assert web_actions.browse_scroll(None, "down") is True
        assert ("hotkey", "201", "pagedown") in fake.calls

        # Blocked foreground window must refuse scrolling.
        priv = WindowInfo(202, "1Password", "1password.exe", 778, "Chrome_WidgetWin_1", False)
        monkeypatch.setattr(window_guard, "foreground_window", lambda: priv)
        fake.calls.clear()
        assert web_actions.browse_scroll(None, "down") is False
        assert fake.calls == []
    finally:
        drivers.set_driver(None)


def test_ui_intents_route_through_rust_driver_without_legacy_uia(monkeypatch):
    win = WindowInfo(301, "notes.txt - Notepad", "notepad.exe", 888, "Notepad", False)
    fake = _FakeRustDriver()
    drivers.set_driver(fake)
    try:
        monkeypatch.setattr(ui_automation, "enabled", lambda: True)
        monkeypatch.setattr(ui_automation, "available", lambda: False)  # prove Python uiautomation not required
        monkeypatch.setattr(win32_windows, "find_windows", lambda _q: [win])
        monkeypatch.setattr(win32_windows, "window_info", lambda _h: win)
        monkeypatch.setattr(ui_intents.ui_policy, "check", lambda *_a, **_kw: None)
        # Fail immediately if legacy ui_automation functions are called.
        monkeypatch.setattr(ui_automation, "list_controls", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("legacy")))
        monkeypatch.setattr(ui_automation, "click_control", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("legacy")))
        monkeypatch.setattr(ui_automation, "type_into_control", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("legacy")))
        monkeypatch.setattr(ui_automation, "read_control", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("legacy")))

        st = SimpleNamespace(journal=None)
        r_list = ui_intents._handle_list(st, "what can I click in notepad")
        assert r_list.ok is True and "Save" in r_list.speech

        r_click = ui_intents._handle_click(st, "click Save in notepad", match_info={"hwnd": 301, "title": win.title})
        assert r_click.ok is True and ("click_control", "301", "Save") in fake.calls

        r_type = ui_intents._handle_type(st, "type hello into notepad", match_info={"hwnd": 301, "title": win.title})
        assert r_type.ok is True and ("type_into", "301", "", "hello", False) in fake.calls

        r_read = ui_intents._handle_read(st, "read text in notepad")
        assert r_read.ok is False and "native Rust engine" in r_read.speech
    finally:
        drivers.set_driver(None)


def test_hub_ui_exposes_and_saves_desktop_engine_and_user_browser_mode(monkeypatch, tmp_path):
    QApplication.instance() or QApplication([])
    monkeypatch.setenv("NIKKI_COMPUTER_BACKEND", "python")
    monkeypatch.setenv("NIKKI_USER_BROWSER", "off")
    saved = []
    panel = AgentMCPSettings(
        config_path=tmp_path / "mcp_servers.json",
        save_setting=lambda key, value: saved.append((key, value)) or True,
    )
    try:
        panel.desktop_backend_combo.setCurrentIndex(panel.desktop_backend_combo.findData("native"))
        panel.user_browser_combo.setCurrentIndex(panel.user_browser_combo.findData("uia"))
        save = next(b for b in panel.findChildren(type(panel.save_server_btn)) if b.text() == "Save agent settings")
        save.click()

        assert ("NIKKI_COMPUTER_BACKEND", "native") in saved
        assert ("NIKKI_USER_BROWSER", "uia") in saved

        # Probe missing binary fails honestly in UI label.
        from nikki.agent.drivers import rust_ctl

        monkeypatch.setattr(rust_ctl, "default_sidecar_path", lambda: tmp_path / "missing_nikki_ctl.exe")
        panel.check_rust_engine()
        assert "Missing" in panel.ctl_status_label.text()
    finally:
        panel.deleteLater()
