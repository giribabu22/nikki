"""Contract/denial tests; these never start a desktop sidecar."""
import pytest

from nikki.agent.agent_common import AgentError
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


def test_screenshot_file_mode_validation_and_forwarding(tmp_path):
    client = Client()
    drv = RustControlDriver(client=client)
    out = drv.screenshot(
        "123",
        mode="full_png_file",
        out_dir=str(tmp_path),
        max_edge=1920,
        quality=82,
        region=(10, 20, 410, 320),
    )
    assert out["verified"] is False
    op, req = client.calls[-1]
    assert op == "native_action"
    assert req["action"] == {
        "kind": "screenshot",
        "mode": "full_png_file",
        "out_dir": str(tmp_path),
        "max_edge": 1920,
        "quality": 82,
        "region": [10, 20, 410, 320],
    }

    for bad_action in (
        {"kind": "screenshot", "mode": "bmp"},
        {"kind": "screenshot", "mode": "full_png_file"},
        {"kind": "screenshot", "mode": "inline_jpeg", "out_dir": str(tmp_path)},
        {"kind": "screenshot", "mode": "auto_file", "out_dir": r"C:\tmp\..\Windows"},
        {"kind": "screenshot", "mode": "auto_file", "out_dir": r"\\server\share\dir"},
        {"kind": "screenshot", "max_edge": 64},
        {"kind": "screenshot", "quality": 99},
        {"kind": "screenshot", "region": [50, 50, 20, 80]},
    ):
        with pytest.raises(AgentError) as exc:
            _validate_args("native_action", {"hwnd": 123, "pid": 321, "action": bad_action})
        assert exc.value.code == "invalid_args"


def test_monitors_for_adaptive_converts_size_to_corners():
    from nikki.agent.drivers.rust_ctl import _monitors_for_adaptive

    converted = _monitors_for_adaptive([
        {
            "index": 0,
            "device": r"\\.\DISPLAY1",
            "is_primary": True,
            "native_rect": [0, 0, 1920, 1080],
            "work_rect": [0, 0, 1920, 1040],
            "logical_rect": [0.0, 0.0, 1536.0, 864.0],
            "scale": 1.25,
        },
        {
            "index": 1,
            "native_rect": [-1920, 0, 0, 1080],
            "logical_rect": [-1920.0, 0.0, 1536.0, 864.0],
            "scale": 1.25,
        },
    ])
    assert converted[0]["logical_rect"] == [0.0, 0.0, 1536.0, 864.0]
    assert converted[1]["logical_rect"] == [-1920.0, 0.0, -384.0, 864.0]
    assert converted[1]["scale"] == 1.25


def test_paint_open_capture_prefers_screenshot_path(tmp_path):
    from PIL import Image
    from nikki.agent.skills import paint

    shot = tmp_path / "shot.png"
    img = Image.new("RGB", (64, 48), (240, 240, 240))
    img.save(shot, format="PNG")
    data = {"screenshot_path": str(shot), "screenshot_size": (64, 48)}
    gray = paint.frame(data)
    rgb = paint._decode_rgb(data)
    assert gray.size == (64, 48)
    assert rgb.size == (64, 48)


def test_middle_click_and_paced_typing_forwarding():
    client = Client()
    drv = RustControlDriver(client=client)
    drv.click_point(5, 6, button="middle", clicks=1, window="123")
    assert client.calls[-1][1]["action"] == {"kind": "click", "x": 5, "y": 6, "button": "middle", "clicks": 1}

    drv.send_keys("123", "hi", press_enter=False, delay_ms=4)
    assert client.calls[-1][1]["action"] == {"kind": "type", "text": "hi", "press_enter": False, "delay_ms": 4}

    with pytest.raises(AgentError) as exc:
        _validate_args("native_action", {"hwnd": 123, "pid": 321, "action": {"kind": "type", "text": "hi", "press_enter": False, "delay_ms": 20}})
    assert exc.value.code == "invalid_args"


def test_control_state_idempotent_toggle_and_expand():
    class StateClient:
        def __init__(self, states):
            self.states = list(states)
            self.idx = 0
            self.calls = []

        def call(self, op, args, **kw):
            self.calls.append((op, args))
            if op == "observe":
                cur = self.states[min(self.idx, len(self.states) - 1)]
                return {
                    "window": {"hwnd": 123, "pid": 321, "title": "Settings"},
                    "nodes": [{"id": "e1", "role": "chk", "name": "Dark mode", "rect": [0, 0, 50, 20], "state": cur}],
                }
            if op in ("toggle", "select", "expand"):
                self.idx += 1
                return {"used_pattern": True, "verified": True}
            raise AssertionError(op)

    c_same = StateClient(["on"])
    res_same = RustControlDriver(client=c_same).control_state("123", "Dark mode", "checked")
    assert res_same["verified"] is True and res_same["changed"] is False
    assert [op for op, _ in c_same.calls] == ["observe"]

    c_tog = StateClient(["off", "on"])
    res_tog = RustControlDriver(client=c_tog).control_state("123", "Dark mode", "on")
    assert res_tog["verified"] is True and res_tog["changed"] is True
    assert res_tog["state"] == "on"
    assert [op for op, _ in c_tog.calls] == ["observe", "toggle", "observe"]

    c_exp = StateClient(["collapsed", "expanded"])
    res_exp = RustControlDriver(client=c_exp).control_state("123", "Dark mode", "expanded")
    assert res_exp["verified"] is True and res_exp["changed"] is True
    assert [op for op, _ in c_exp.calls] == ["observe", "expand", "observe"]


@pytest.mark.parametrize("change", ["hwnd", "pid", "runtime_id", "role", "rect"])
@pytest.mark.parametrize("after_input", [False, True])
def test_control_state_rejects_changed_identity(change, after_input):
    original_win = {"hwnd": 123, "pid": 321, "title": "Settings"}
    original_node = {"id": "e1", "name": "Dark mode", "role": "chk", "rect": [0, 0, 50, 20], "runtime_id": [42, 7]}

    class ChangingClient:
        def __init__(self):
            self.sent = False

        def call(self, op, args, **kw):
            if op == "toggle":
                self.sent = True
                return {"used_pattern": True}
            assert op == "observe"
            win = dict(original_win)
            node = dict(original_node, state="on" if self.sent else "off")
            if not after_input or self.sent:
                if change in ("hwnd", "pid"):
                    win[change] += 1
                else:
                    node[change] = {"runtime_id": [42, 8], "role": "btn", "rect": [1, 0, 51, 20]}[change]
            return {"window": win, "nodes": [node]}

    client = ChangingClient()
    expected = {**original_win, **original_node}
    with pytest.raises(AgentError) as exc:
        RustControlDriver(client=client).control_state("123", "Dark mode", "checked", expected_target=expected)
    assert exc.value.code == "stale_target"
    assert client.sent is after_input


def test_control_state_never_toggles_disabled_control():
    class DisabledClient:
        def call(self, op, args, **kw):
            assert op == "observe", "Disabled control must not receive input"
            return {"window": {"hwnd": 123, "pid": 321}, "nodes": [{"id": "e1", "name": "Option", "state": "off", "is_enabled": False}]}

    with pytest.raises(AgentError) as exc:
        RustControlDriver(client=DisabledClient()).control_state("123", "Option", "checked")
    assert exc.value.code == "disabled_control"


def test_adaptive_focus_loss_has_recoverable_reason(monkeypatch):
    from nikki.agent import window_guard
    from nikki.agent.nuace import Pending

    monkeypatch.setattr(window_guard, "foreground_window", lambda: None)
    with pytest.raises(Pending) as exc:
        RustControlDriver(client=Client()).adaptive_scene("mspaint.exe")
    assert exc.value.reason == "not_foreground"


def test_exact_audio_actions_skip_observe_and_validate():
    class NoFgAudioClient:
        def __init__(self):
            self.calls = []

        def call(self, op, args, **kw):
            if op == "observe":
                raise AssertionError("audio actions must not require foreground window")
            self.calls.append((op, args))
            return {"sent": op == "native_action", "verified": True, "volume": 40, "muted": False}

    client = NoFgAudioClient()
    drv = RustControlDriver(client=client)
    assert drv.set_volume(40)["verified"] is True
    assert client.calls[-1] == ("native_action", {"hwnd": 0, "pid": 0, "action": {"kind": "set_volume", "percent": 40}})

    assert drv.set_mute(True)["verified"] is True
    assert client.calls[-1] == ("native_action", {"hwnd": 0, "pid": 0, "action": {"kind": "set_mute", "muted": True}})

    assert drv.audio_state()["verified"] is True
    assert client.calls[-1] == ("native_action", {"hwnd": 0, "pid": 0, "action": {"kind": "audio_state"}})

    for bad in (
        {"kind": "set_volume", "percent": 101},
        {"kind": "set_volume", "percent": -1},
        {"kind": "set_volume", "percent": True},
        {"kind": "set_mute", "muted": "yes"},
    ):
        with pytest.raises(AgentError) as exc:
            _validate_args("native_action", {"hwnd": 0, "pid": 0, "action": bad})
        assert exc.value.code == "invalid_args"


def test_ocr_window_and_find_text_validation_and_forwarding():
    client = Client()
    drv = RustControlDriver(client=client)

    drv.ocr_window("123", region=(0, 0, 400, 300), max_chars=800)
    assert client.calls[-1] == (
        "native_action",
        {
            "hwnd": 123,
            "pid": 321,
            "action": {"kind": "ocr_window", "region": [0, 0, 400, 300], "max_chars": 800},
        },
    )

    drv.find_text_on_window("123", "Save", region=(10, 20, 300, 200), max_matches=5)
    assert client.calls[-1] == (
        "native_action",
        {
            "hwnd": 123,
            "pid": 321,
            "action": {"kind": "find_text_on_window", "query": "Save", "region": [10, 20, 300, 200], "max_matches": 5},
        },
    )

    for bad_hwnd, bad_pid, bad_action in (
        (0, 0, {"kind": "ocr_window"}),
        (123, 321, {"kind": "ocr_window", "max_chars": 9000}),
        (123, 321, {"kind": "ocr_window", "region": [10, 10, 5, 20]}),
        (123, 321, {"kind": "find_text_on_window", "query": "   "}),
        (123, 321, {"kind": "find_text_on_window", "query": "Save", "max_matches": 50}),
    ):
        with pytest.raises(AgentError) as exc:
            _validate_args("native_action", {"hwnd": bad_hwnd, "pid": bad_pid, "action": bad_action})
        assert exc.value.code == "invalid_args"


def test_phase5_layout_actions_and_clipboard_meta():
    client = Client()
    drv = RustControlDriver(client=client)
    for act in ("snap_top_left", "snap_bottom_right", "center", "pin_top", "unpin_top"):
        drv.manage_window("123", act)
        assert client.calls[-1][1]["action"] == {"kind": "manage", "action": act}

    drv.manage_window("123", "snap", "top_right")
    assert client.calls[-1][1]["action"] == {"kind": "manage", "action": "snap_top_right"}

    class NoFgMetaClient:
        def __init__(self):
            self.calls = []

        def call(self, op, args, **kw):
            if op == "observe":
                raise AssertionError("clipboard_meta must not require foreground window")
            self.calls.append((op, args))
            return {"sequence": 42, "owner_hwnd": 123, "has_text": True, "verified": True}

    mc = NoFgMetaClient()
    res = RustControlDriver(client=mc).clipboard_meta()
    assert res["sequence"] == 42 and res["has_text"] is True
    assert mc.calls[-1] == ("native_action", {"hwnd": 0, "pid": 0, "action": {"kind": "clipboard_meta"}})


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

    for name in ("app_snapshot", "click_target"):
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
    assert not out_state.ok and out_state.error == "control_not_found"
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

    for name in ("app_snapshot", "click_target"):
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
    assert target is None and not state_out.ok and state_out.error == "control_not_found"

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
