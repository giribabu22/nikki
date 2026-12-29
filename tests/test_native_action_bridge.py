"""Contract/denial tests; these never start a desktop sidecar."""
import pytest

from nikki.agent.browser_session import AgentError
from nikki.agent.drivers.rust_ctl import RustControlDriver, _validate_args


class Client:
    def __init__(self, pid=321):
        self.calls = []
        self.pid = pid

    def call(self, op, args, **kwargs):
        self.calls.append((op, args))
        if op == "observe":
            return {"window": {"hwnd": 123, "pid": self.pid, "title": "Editor"}, "nodes": []}
        if op == "native_action":
            return {"sent": True, "verified": False, "message": "Action sent."}
        raise AssertionError(op)


@pytest.mark.parametrize("method,args,kwargs,kind", [
    ("focus", ("123",), {}, "focus"),
    ("click_point", (1, 2), {"window": "123", "clicks": 2}, "click"),
    ("send_keys", ("123", "hello"), {}, "type"),
    ("hotkey", ("123", ["ctrl", "s"]), {}, "hotkey"),
    ("scroll", (-10, 4, -3), {"window": "123"}, "scroll"),
    ("drag", (1, 2, 3, 4), {"window": "123"}, "drag"),
    ("move", (-1, 2), {"window": "123"}, "move"),
    ("close_app", ("123",), {}, "manage"),
    ("manage_window", ("123", "maximize"), {}, "manage"),
    ("manage_window", ("123", "snap", "left"), {}, "manage"),
    ("screenshot", ("123",), {}, "screenshot"),
])
def test_driver_binds_process_and_reports_unverified_delivery(method, args, kwargs, kind):
    client = Client()
    result = getattr(RustControlDriver(client=client), method)(*args, **kwargs)
    op, request = client.calls[-1]
    assert op == "native_action"
    assert request["hwnd"] == 123 and request["pid"] == 321
    assert request["action"]["kind"] == kind
    assert result["sent"] and result["verified"] is False
    assert result["window"] == result["app"] == "Editor"


@pytest.mark.parametrize("method,args,kwargs,kind", [
    ("open_app", ("Notepad",), {}, "launch"),
    ("open_app", ("Task Manager",), {"approved_dev_admin": True}, "launch"),
    ("screen_info", (), {}, "screen_info"),
    ("clipboard_read", (), {}, "clipboard_read"),
    ("clipboard_write", ("hello",), {}, "clipboard_write"),
])
def test_g03_target_optional_actions_skip_observe_and_send_zero_identity(method, args, kwargs, kind):
    class NoForegroundClient:
        def __init__(self):
            self.calls = []

        def call(self, op, args, **kw):
            if op == "observe":
                raise AssertionError(f"{kind} must not depend on observe()/foreground window")
            self.calls.append((op, args))
            if op == "native_action":
                return {"sent": True, "verified": False, "message": "ok"}
            raise AssertionError(op)

    client = NoForegroundClient()
    result = getattr(RustControlDriver(client=client), method)(*args, **kwargs)
    assert len(client.calls) == 1
    op, request = client.calls[0]
    assert op == "native_action"
    assert request["hwnd"] == 0 and request["pid"] == 0
    assert request["action"]["kind"] == kind
    if kind == "launch" and kwargs.get("approved_dev_admin"):
        assert request["action"]["approved_dev_admin"] is True
    assert result["verified"] is False


@pytest.mark.parametrize("action", [
    {"kind": "launch", "app": "Notepad"},
    {"kind": "screen_info"},
    {"kind": "clipboard_read"},
    {"kind": "clipboard_write", "text": "hi"},
])
def test_g03_target_optional_validation_rejects_partial_and_negative_ids(action):
    assert _validate_args("native_action", {"hwnd": 0, "pid": 0, "action": action})["hwnd"] == 0
    assert _validate_args("native_action", {"hwnd": 123, "pid": 321, "action": action})["hwnd"] == 123
    for hwnd, pid in ((123, 0), (0, 321), (-1, 0), (-1, 321), (True, 0), (0, False)):
        with pytest.raises(AgentError) as exc:
            _validate_args("native_action", {"hwnd": hwnd, "pid": pid, "action": action})
        assert exc.value.code == "invalid_args"


@pytest.mark.parametrize("action", [
    {"kind": "focus"},
    {"kind": "click", "x": 1, "y": 2, "button": "left", "clicks": 1},
    {"kind": "move", "x": 1, "y": 2},
    {"kind": "scroll", "x": 1, "y": 2, "delta": 1},
    {"kind": "drag", "x1": 0, "y1": 0, "x2": 10, "y2": 10},
    {"kind": "type", "text": "hi", "press_enter": False},
    {"kind": "hotkey", "keys": "ctrl+s"},
    {"kind": "manage", "action": "minimize"},
    {"kind": "screenshot"},
])
def test_g03_target_requiring_actions_reject_zero_identity(action):
    with pytest.raises(AgentError) as exc:
        _validate_args("native_action", {"hwnd": 0, "pid": 0, "action": action})
    assert exc.value.code == "invalid_args"


@pytest.mark.parametrize("action", [
    {"kind": "focus", "extra": True},
    {"kind": "click", "x": True, "y": 2, "button": "left", "clicks": 1},
    {"kind": "click", "x": 1, "y": 2, "button": "left", "clicks": 4},
    {"kind": "scroll", "x": 1, "y": 2, "delta": -(2**31)},
    {"kind": "type", "text": "secret\0", "press_enter": False},
    {"kind": "type", "text": "x", "press_enter": 1},
    {"kind": "hotkey", "keys": ["ctrl", "s"]},
    {"kind": "manage", "action": "shell"},
])
def test_native_schema_denials(action):
    with pytest.raises(AgentError) as exc:
        _validate_args("native_action", {"hwnd": 1, "pid": 1, "action": action})
    assert exc.value.code == "invalid_args"


def test_missing_process_identity_never_sends_action():
    client = Client(pid=None)
    with pytest.raises(AgentError):
        RustControlDriver(client=client).focus("123")
    assert [op for op, _ in client.calls] == ["observe"]


def test_invalid_coordinates_rejected_before_observation():
    client = Client()
    with pytest.raises(AgentError):
        RustControlDriver(client=client).click_point(float("nan"), 1)
    assert not client.calls


class AdapterClient(Client):
    restart_epoch = 0

    def __init__(self, exe_path, pid=321):
        super().__init__(pid=pid)
        self.exe_path = exe_path

    def call(self, op, args, **kwargs):
        if op == "query_controls":
            self.calls.append((op, args))
            return {"window": {"hwnd": 123, "title": "Editor"}, "controls": [{"id": "e1", "role": "btn", "name": "OK"}]}
        return super().call(op, args, **kwargs)


def test_windows_adapter_routes_rust_operations_without_python_fallback(monkeypatch, tmp_path):
    from nikki.agent import apps
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.drivers import base as drivers_base
    from nikki.agent.schemas import AgentAction

    def _forbid(*args, **kwargs):
        raise AssertionError("Python apps.* fallback must not be called when Rust driver is active")

    for name in ("app_controls", "app_control_state", "app_inspect", "app_screenshot", "mouse_click", "mouse_move", "mouse_right_click", "mouse_triple_click", "app_scroll"):
        monkeypatch.setattr(apps, name, _forbid)

    fake_exe = tmp_path / "nikki-ctl.exe"
    fake_exe.write_bytes(b"")
    client = AdapterClient(fake_exe)
    driver = RustControlDriver(client=client)
    monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda: driver)
    adapter = WindowsAdapter()

    out_ctrl = adapter._local(AgentAction("windows", "app_controls", {"window": "123"}))
    assert out_ctrl.ok and out_ctrl.data["count"] == 1

    out_insp = adapter._local(AgentAction("windows", "app_inspect", {"window": "123"}))
    assert out_insp.ok

    out_shot = adapter._local(AgentAction("windows", "app_screenshot", {"window": "123"}))
    assert out_shot.ok

    approved = {"hwnd": 123, "pid": 321}
    out_move = adapter._local(AgentAction("windows", "mouse_move", {"window": "123", "x": 10, "y": 20}, point_target=approved))
    assert out_move.ok

    out_rclick = adapter._local(AgentAction("windows", "mouse_right_click", {"window": "123", "x": 10, "y": 20}, point_target=approved))
    assert out_rclick.ok

    out_scroll = adapter._local(AgentAction("windows", "app_scroll", {"window": "123", "delta": -3}, point_target=approved))
    assert out_scroll.ok

    out_tclick = adapter._local(AgentAction("windows", "mouse_triple_click", {"window": "123", "x": 10, "y": 20}, point_target=approved))
    assert out_tclick.ok and client.calls[-1][1]["action"]["clicks"] == 3

    out_state = adapter._local(AgentAction("windows", "app_click", {"window": "123", "control": "Save", "desired_state": "checked"}))
    assert not out_state.ok and out_state.error == "not_supported"
    assert isinstance(driver, drivers_base.ComputerDriver) or hasattr(driver, "observe")


def test_wait_for_control_and_diff_observations():
    from nikki.agent.drivers.base import Observation

    client = AdapterClient(exe_path=None)
    driver = RustControlDriver(client=client)
    res = driver.wait_for_control("123", "OK", timeout_s=0.5)
    assert res["ready"] is True and res["verified"] is True

    before = Observation(window="Editor", hwnd=123, elements=({"id": "e1", "role": "btn", "name": "OK", "rect": [0, 0, 10, 10]},))
    after = Observation(window="Editor", hwnd=123, elements=({"id": "e2", "role": "btn", "name": "Done", "rect": [0, 0, 10, 10]},))
    diff = RustControlDriver.diff_observations(before, after)
    assert diff["changed"] is True and diff["elements_added"] == 1 and diff["elements_removed"] == 1


def test_proactive_vision_blocks_private_foreground_window(monkeypatch):
    from nikki.agent import window_guard
    from nikki.perception import proactive_vision

    monkeypatch.setattr(proactive_vision.permissions, "is_granted", lambda perm: True)
    monkeypatch.setattr(
        window_guard,
        "inspect_foreground",
        lambda block_private=True: window_guard.SensitiveStatus(
            sensitive=True, category="private_browsing", app="Chrome", reason="Incognito", blocked=True
        ),
    )
    assert proactive_vision.capture_screen_jpeg() == b""
    assert proactive_vision._grab() is None
    assert "private or protected" in proactive_vision.analyze_screen("what's on my screen?").lower()


def test_proactive_vision_grab_blocks_non_foreground_protected_and_fails_closed(monkeypatch):
    from nikki.agent import window_guard
    from nikki.perception import capture, proactive_vision, win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setattr(proactive_vision.permissions, "is_granted", lambda perm: True)
    monkeypatch.setattr(
        window_guard,
        "inspect_foreground",
        lambda block_private=True: window_guard.SensitiveStatus(sensitive=False, blocked=False),
    )
    monkeypatch.setattr(capture, "capture_image", lambda **kw: (_ for _ in ()).throw(AssertionError("capture must not run")))
    monkeypatch.setattr(win32_windows, "_cloaked", lambda hwnd: False)
    monkeypatch.setattr(win32_windows, "visible_rect", lambda hwnd: (0, 0, 800, 600))

    # Non-foreground visible password manager on another monitor / behind work window
    monkeypatch.setattr(
        win32_windows,
        "list_windows",
        lambda include_minimized=False, strict=False: [
            WindowInfo(1, "Editor", "code.exe", 111, "Chrome_WidgetWin_1", False),
            WindowInfo(2, "Vault", "1password.exe", 222, "Qt", False),
        ],
    )
    assert proactive_vision._grab() is None
    assert proactive_vision.capture_screen_jpeg() == b""

    # Non-foreground incognito window
    monkeypatch.setattr(
        win32_windows,
        "list_windows",
        lambda include_minimized=False, strict=False: [
            WindowInfo(1, "Editor", "code.exe", 111, "Chrome_WidgetWin_1", False),
            WindowInfo(3, "Bank - InPrivate", "msedge.exe", 333, "Chrome_WidgetWin_1", False),
        ],
    )
    assert proactive_vision._grab() is None

    # Enumeration error fails closed
    def boom(**kw):
        raise OSError("enum failed")

    monkeypatch.setattr(win32_windows, "list_windows", boom)
    assert proactive_vision._grab() is None
    assert proactive_vision.capture_screen_jpeg() == b""


def test_windows_adapter_inspect_paths_never_call_python_when_rust_active(monkeypatch, tmp_path):
    from nikki.agent import apps
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.schemas import AgentAction

    def _forbid(*args, **kwargs):
        raise AssertionError("Python apps.* path must not be called when Rust driver is active")

    for name in ("inspect_target", "click_target", "windows_under", "app_control_state", "_active_window"):
        monkeypatch.setattr(apps, name, _forbid)

    class FullClient(AdapterClient):
        def call(self, op, args, **kwargs):
            if op == "list_windows":
                self.calls.append((op, args))
                return {"windows": [{"hwnd": 123, "pid": 321, "title": "Editor", "process": "notepad", "process_name": "notepad.exe", "rect": [0, 0, 800, 600]}]}
            if op == "observe":
                self.calls.append((op, args))
                return {"window": {"hwnd": 123, "pid": 321, "title": "Editor", "process": "notepad", "process_name": "notepad.exe", "rect": [0, 0, 800, 600]}, "nodes": []}
            return super().call(op, args, **kwargs)

    fake_exe = tmp_path / "nikki-ctl.exe"
    fake_exe.write_bytes(b"")
    driver = RustControlDriver(client=FullClient(fake_exe))
    monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda: driver)
    adapter = WindowsAdapter()

    fp, out = adapter.inspect("123")
    assert out.ok and fp["hwnd"] == 123

    target, state_out = adapter.inspect_state({"window": "123", "control": "CB", "desired_state": "checked"})
    assert target is None and not state_out.ok and state_out.error == "not_supported"

    click_fp, click_out = adapter.inspect_click({"window": "123", "x": 10, "y": 20})
    assert click_out.ok and click_fp["hwnd"] == 123 and click_fp["tag"] == "window"

    click_fg, click_fg_out = adapter.inspect_click({"x": 10, "y": 20})
    assert click_fg_out.ok and click_fg["hwnd"] == 123

    # Missing process identity on window under click point fails closed
    class BadIdentityClient(AdapterClient):
        def call(self, op, args, **kwargs):
            if op == "list_windows":
                self.calls.append((op, args))
                return {"windows": [{"hwnd": 123, "pid": 321, "title": "Editor", "rect": [0, 0, 800, 600]}]}
            return super().call(op, args, **kwargs)

    bad_driver = RustControlDriver(client=BadIdentityClient(fake_exe))
    monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda: bad_driver)
    bad_fp, bad_out = adapter.inspect_click({"x": 10, "y": 20})
    assert bad_fp is None and not bad_out.ok and bad_out.error == "stale_target"
    monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda: driver)

    reach_named = adapter.windows_in_reach(AgentAction("windows", "mouse_click", {"window": "123", "x": 1, "y": 2}))
    assert reach_named and reach_named[0]["hwnd"] == 123

    reach_mouse = adapter.windows_in_reach(AgentAction("windows", "mouse_click", {"x": 1, "y": 2}))
    assert reach_mouse and reach_mouse[0]["hwnd"] == 123

    reach_fg = adapter.windows_in_reach(AgentAction("windows", "clipboard_read", {}))
    assert reach_fg and reach_fg[0]["hwnd"] == 123


def test_apps_security_hardening_fail_closed(monkeypatch):
    from nikki.agent import apps, window_guard
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    # _protected_in_view blocks when target win itself is protected or enumeration fails
    secret_win = WindowInfo(10, "Vault", "1password.exe", 555, "Qt", False)
    assert apps._protected_in_view(secret_win, (0, 0, 100, 100)) is True

    notepad_win = WindowInfo(11, "Notes", "notepad.exe", 556, "Notepad", False)
    monkeypatch.setattr(win32_windows, "list_windows", lambda **kw: (_ for _ in ()).throw(OSError("boom")))
    assert apps._protected_in_view(notepad_win, (0, 0, 100, 100)) is True

    # _check_point_target fails closed when window_info returns None
    monkeypatch.setattr(win32_windows, "window_at_point", lambda x, y: (999, "Dialog"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: None)
    with pytest.raises(AgentError) as exc_pt:
        apps._check_point_target(10, 10)
    assert exc_pt.value.code == "blocked"

    # inspect_target never leaks raw title/process for protected windows
    cred_win = WindowInfo(12, "Enter your PIN", "explorer.exe", 557, "Credential Dialog Xaml Host", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [cred_win])
    redacted = apps.inspect_target("PIN")
    assert redacted["title"] == "" and redacted["process"] == ""
    assert window_guard.classify_window(redacted, block_private=True).blocked is True

    # clipboard_write refuses on protected foreground window
    monkeypatch.setattr(
        window_guard,
        "inspect_foreground",
        lambda block_private=True: window_guard.SensitiveStatus(
            sensitive=True, category="password_manager", app="1Password", reason="Blocked", blocked=True
        ),
    )
    with pytest.raises(AgentError) as exc_cb:
        apps.clipboard_write("hello")
    assert exc_cb.value.code == "blocked_window"

    # windows_under fails closed when no valid coordinate pair is supplied
    unreadable = apps.windows_under({"x": "bad", "y": "bad"})
    assert window_guard.first_blocked([], unreadable).blocked is True


def test_app_open_verification_async_uwp_single_instance_and_timeout(monkeypatch, tmp_path):
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.schemas import AgentAction, Verdict
    from nikki.agent.verifier import Verifier

    class _LaunchDriver:
        name = "rust"

        def __init__(self, snapshots):
            self.snapshots = list(snapshots)
            self.idx = 0
            self.client = type("C", (), {"restart_epoch": 0})()

        @property
        def available(self):
            return True

        def list_windows(self, limit=100):
            s = self.snapshots[min(self.idx, len(self.snapshots) - 1)]
            self.idx += 1
            return {"windows": s, "count": len(s)}

        def open_app(self, app, **kw):
            return {"app": app, "sent": True, "verified": False, "hwnd": 0, "message": "sent"}

    adapter = WindowsAdapter()
    verifier = Verifier()

    # 1. Async UWP window appears on 2nd poll -> VERIFIED.
    drv_uwp = _LaunchDriver([
        [],  # pre-launch
        [],  # poll 1 (still starting)
        [{"hwnd": 777, "pid": 4444, "title": "Calculator", "process": "applicationframehost", "process_name": "ApplicationFrameHost.exe", "is_foreground": True}],
    ])
    monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda: drv_uwp)
    monkeypatch.setattr("nikki.agent.adapters.time.sleep", lambda s: None)
    out_uwp = adapter._local(AgentAction("windows", "app_open", {"app": "Calculator"}))
    assert out_uwp.ok and out_uwp.data["verified"] is True and out_uwp.data["window_ready"] is True
    assert out_uwp.data["hwnd"] == 777 and out_uwp.data["pid"] == 4444
    assert verifier._local_adapter(AgentAction("windows", "app_open", {"app": "Calculator"}), out_uwp, None).verdict == Verdict.VERIFIED

    # 2. Single-instance existing window brought to foreground -> VERIFIED.
    drv_single = _LaunchDriver([
        [{"hwnd": 555, "pid": 3333, "title": "Untitled - Notepad", "process": "notepad", "process_name": "Notepad.exe", "is_foreground": False}],
        [{"hwnd": 555, "pid": 3333, "title": "Untitled - Notepad", "process": "notepad", "process_name": "Notepad.exe", "is_foreground": True}],
    ])
    monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda: drv_single)
    out_single = adapter._local(AgentAction("windows", "app_open", {"app": "Notepad"}))
    assert out_single.data["verified"] is True

    # 3. Window never appears before timeout -> stays honestly UNCERTAIN (verified=False).
    drv_miss = _LaunchDriver([[]])
    monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda: drv_miss)
    t_vals = iter([0.0, 0.0, 10.0])
    monkeypatch.setattr("nikki.agent.adapters.time.monotonic", lambda: next(t_vals, 10.0))
    out_miss = adapter._local(AgentAction("windows", "app_open", {"app": "Paint"}))
    assert out_miss.ok and out_miss.data["verified"] is False and out_miss.data["window_ready"] is False
    assert verifier._local_adapter(AgentAction("windows", "app_open", {"app": "Paint"}), out_miss, None).verdict == Verdict.UNCERTAIN


def test_windows_in_reach_g03_clipboard_allows_no_fg_but_keeps_blocks():
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.schemas import AgentAction

    adapter = WindowsAdapter()

    class _NoFgRust:
        name = "rust"
        client = type("C", (), {"restart_epoch": 0})()

        def observe(self, window=""):
            raise AgentError("no_foreground_window", "No active foreground window is available.")

    # Unbound clipboard ops defer to Rust sidecar's F-07 owner checks when no foreground window exists.
    driver_nofg = _NoFgRust()
    import nikki.agent.drivers as drivers_mod
    orig_get = drivers_mod.get_driver
    try:
        drivers_mod.get_driver = lambda: driver_nofg
        assert adapter.windows_in_reach(AgentAction("windows", "clipboard_read", {})) == []
        assert adapter.windows_in_reach(AgentAction("windows", "clipboard_write", {"text": "x"})) == []
        # Target-requiring op still fails closed with unreadable window!
        res_target = adapter.windows_in_reach(AgentAction("windows", "app_type", {"text": "x"}))
        assert res_target and getattr(res_target[0], "hwnd", 0) == 0

        # Blocked/timeout error on observe still fails closed even for clipboard!
        class _BlockedRust:
            name = "rust"
            client = type("C", (), {"restart_epoch": 0})()

            def observe(self, window=""):
                raise AgentError("blocked_window", "1Password")

        drivers_mod.get_driver = lambda: _BlockedRust()
        res_blocked = adapter.windows_in_reach(AgentAction("windows", "clipboard_read", {}))
        assert res_blocked and getattr(res_blocked[0], "hwnd", 0) == 0
    finally:
        drivers_mod.get_driver = orig_get


def test_tool_selection_schema_and_mcp_error_detection(monkeypatch):
    from nikki.agent.adapters import LOCAL_SCHEMAS, WindowsAdapter
    from nikki.agent.schemas import AgentAction

    desc = LOCAL_SCHEMAS["app_open"]["function"]["description"].lower()
    assert "notepad" in desc and "calculator" in desc and "open_editor_file" in desc and ".exe" in desc

    class _FakeMcp:
        def provider_of(self, tool):
            return "nikki-dev-tools"

        def call_tool_sync(self, tool, args, confirmed=False):
            return '<tool_output name="open_editor_file" untrusted="true">Error executing tool open_editor_file: notepad.exe is an app, not a file. To start an app, use app_open.</tool_output>'

    monkeypatch.setattr("nikki.core.mcp.server_config.bundled_provider", lambda tool, prov: True)
    adapter = WindowsAdapter(client=_FakeMcp(), tools=("open_editor_file",))
    out = adapter.call(AgentAction("windows", "open_editor_file", {"file_path": "notepad.exe"}))
    assert out.ok is False and out.error == "wrong_tool"
