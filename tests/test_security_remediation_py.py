"""Regression tests for Nikki x BUADive Python security remediation (F-01..F-14)."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from nikki.agent import apps, approvals, drivers, policy_file, window_guard
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.browser_session import AgentError
from nikki.agent.drivers.rust_ctl import RustControlDriver
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import AgentAction
from nikki.agent.task_runner import TaskRunner
from nikki.perception import proactive_vision, win32_windows
from nikki.perception.win32_windows import WindowInfo


# --- F-01: Sensitive/admin/shell/password-manager app_open blocklist ---

@pytest.mark.parametrize(
    "alias",
    [
        "Registry Editor",
        "regedit.exe",
        "PowerShell",
        "pwsh.exe",
        "1Password",
        "Bitwarden",
        "KeePass",
        "Tor Browser",
        "consent.exe",
        "cmdkey",
        "runas",
    ],
)
def test_f01_app_open_refuses_sensitive_apps_even_if_allowlisted(alias):
    # Even if a policy explicitly adds the alias, policy.classify must refuse it.
    permissive = AgentPolicy(desktop_needs_approval=False, launch_apps=(alias, "Notepad"))
    dec = classify(AgentAction("windows", "app_open", {"app": alias}), policy=permissive)
    assert dec.allowed is False
    assert dec.category == "app_not_allowed"


@pytest.mark.parametrize(
    "alias",
    [
        "Task Manager",
        "taskmgr",
        "taskmgr.exe",
        "Command Prompt",
        "cmd",
        "cmd.exe",
        "C:\\Windows\\System32\\cmd.exe",
        "Windows Terminal",
        "wt",
        "Git Bash",
    ],
)
def test_f01_app_open_dev_admin_tools_require_high_tier_approval(alias):
    permissive = AgentPolicy(desktop_needs_approval=False, launch_apps=(alias, "Notepad"))
    dec = classify(AgentAction("windows", "app_open", {"app": alias}), policy=permissive)
    assert dec.allowed is True
    assert dec.needs_approval is True
    assert dec.category == "app_open_dev_admin"
    assert dec.tier == "high"


def test_reset_driver_clears_cached_driver_and_calls_shutdown():
    called = []

    class FakeDriver:
        def shutdown(self):
            called.append(True)

    drivers.set_driver(FakeDriver())
    drivers.reset_driver()
    assert called == [True]
    assert drivers._driver is None


def test_f01_default_launch_apps_excludes_sensitive_and_keeps_legit():
    defaults = set(policy_file.DEFAULT_LAUNCH_APPS)
    for bad in ("Task Manager", "Windows Terminal", "Git Bash"):
        assert bad not in defaults
    for good in ("Notepad", "Calculator", "VS Code", "Chrome", "Edge", "File Explorer"):
        assert good in defaults


# --- F-03: TaskRunner.cancel()/pause() trigger stop_release_inputs / terminate_force ---

def _make_active_runner() -> TaskRunner:
    runner = object.__new__(TaskRunner)
    import threading

    runner._cancel = threading.Event()
    runner._pause = threading.Event()
    runner._interrupt = threading.Event()
    runner._wake = threading.Event()
    runner._pause_reason = ""
    runner._thread = SimpleNamespace(is_alive=lambda: True)
    runner.status = None
    return runner


def test_f03_cancel_and_pause_invoke_stop_release_inputs(monkeypatch):
    calls: list[str] = []

    class FakeDriver:
        def stop_release_inputs(self):
            calls.append("stop")

    monkeypatch.setattr(drivers, "get_driver", lambda: FakeDriver())
    runner = _make_active_runner()
    assert runner.pause("user pause") is True
    assert calls == ["stop"]
    assert runner.cancel() is True
    assert calls == ["stop", "stop"]


def test_f03_cancel_falls_back_to_terminate_force_and_never_raises(monkeypatch):
    calls: list[str] = []

    class FakeClient:
        def terminate_force(self):
            calls.append("terminate")

    class FailingDriver:
        client = FakeClient()

        def stop_release_inputs(self):
            calls.append("stop_fail")
            raise AgentError("sidecar_timeout", "stuck")

    monkeypatch.setattr(drivers, "get_driver", lambda: FailingDriver())
    runner = _make_active_runner()
    assert runner.cancel() is True
    assert calls == ["stop_fail", "terminate"]


# --- F-05: Window identity fingerprint, point-in-rect, windows_in_reach, pinned (hwnd, pid) ---

def test_f05_element_fingerprint_includes_window_identity_fields():
    base = {"tag": "window", "type": "notepad.exe", "role": "window", "name": "Notes#10", "hwnd": 10, "pid": 100, "rect": [0, 0, 500, 400], "class_name": "Notepad", "process": "notepad.exe"}
    fp1 = approvals.element_fingerprint(base)
    fp_pid = approvals.element_fingerprint({**base, "pid": 200})
    fp_rect = approvals.element_fingerprint({**base, "rect": [10, 10, 500, 400]})
    fp_cls = approvals.element_fingerprint({**base, "class_name": "OtherClass"})
    assert fp1 != fp_pid
    assert fp1 != fp_rect
    assert fp1 != fp_cls


def test_f05_rust_inspect_click_and_windows_in_reach_use_point_geometry(monkeypatch, tmp_path):
    class GeoClient:
        restart_epoch = 0

        def __init__(self, exe_path):
            self.exe_path = exe_path
            self.calls = []
            self.windows = [
                {"hwnd": 20, "pid": 200, "title": "Vault", "process": "1password", "process_name": "1password.exe", "rect": [500, 0, 900, 400], "is_minimized": False},
                {"hwnd": 10, "pid": 100, "title": "Notes", "process": "notepad", "process_name": "notepad.exe", "rect": [0, 0, 400, 400], "is_minimized": False},
            ]

        def call(self, op, args, **kwargs):
            self.calls.append((op, args))
            if op == "list_windows":
                return {"windows": self.windows}
            if op == "observe":
                # Foreground is Notes even though Vault is at x=600.
                return {"window": self.windows[1], "nodes": []}
            if op == "native_action":
                return {"sent": True, "verified": False, "message": "ok"}
            raise AssertionError(op)

    exe = tmp_path / "nikki-ctl.exe"
    exe.write_bytes(b"")
    client = GeoClient(exe)
    driver = RustControlDriver(client=client)
    monkeypatch.setattr(drivers, "get_driver", lambda: driver)
    adapter = WindowsAdapter()

    # Named window with out-of-bounds click point fails closed.
    bad_fp, bad_out = adapter.inspect_click({"window": "10", "x": 600, "y": 100})
    assert bad_fp is None and bad_out.error == "stale_target"

    # Unnamed click resolves actual window under (600, 100) = Vault, not foreground Notes.
    fp_vault, out_vault = adapter.inspect_click({"x": 600, "y": 100})
    assert out_vault.ok and fp_vault["hwnd"] == 20 and fp_vault["tag"] == "window"

    # Uncovered coordinate fails closed.
    fp_none, out_none = adapter.inspect_click({"x": 2000, "y": 2000})
    assert fp_none is None and out_none.error == "stale_target"

    # windows_in_reach for drag checks both endpoints, catching protected Vault at endpoint 2.
    reach = adapter.windows_in_reach(AgentAction("windows", "mouse_drag", {"x1": 50, "y1": 50, "x2": 600, "y2": 100}))
    assert [w["hwnd"] for w in reach] == [10, 20]
    assert window_guard.first_blocked([], reach).blocked is True

    # point_tools binds native_action strictly to approved (hwnd, pid) without calling observe().
    client.calls.clear()
    action = AgentAction("windows", "mouse_click", {"x": 50, "y": 50, "window": "10"}, point_target={"hwnd": 10, "pid": 100})
    res = adapter._local(action)
    assert res.ok is True
    assert [op for op, _ in client.calls] == ["native_action"]
    assert client.calls[0][1]["hwnd"] == 10 and client.calls[0][1]["pid"] == 100

    # Missing pid on approved point_target fails closed.
    bad_action = AgentAction("windows", "mouse_click", {"x": 50, "y": 50}, point_target={"hwnd": 10})
    bad_res = adapter._local(bad_action)
    assert bad_res.ok is False and bad_res.error == "stale_target"

    # inspect_click validates drag endpoints (x1/y1, x2/y2) inside rect and same window.
    drag_ok, drag_out = adapter.inspect_click({"window": "10", "x1": 10, "y1": 20, "x2": 100, "y2": 200})
    assert drag_ok is not None and drag_out.ok and drag_ok["hwnd"] == 10
    drag_oob, drag_oob_out = adapter.inspect_click({"window": "10", "x1": 10, "y1": 20, "x2": 600, "y2": 100})
    assert drag_oob is None and drag_oob_out.error == "stale_target"
    drag_cross, drag_cross_out = adapter.inspect_click({"x1": 10, "y1": 20, "x2": 600, "y2": 100})
    assert drag_cross is None and drag_cross_out.error == "stale_target"

    # app_scroll, mouse_move, mouse_drag, mouse_scroll all bind strictly to approved (hwnd, pid)
    # without calling observe(), and fail closed with stale_target when missing or partial.
    for tool_name, tool_args, expected_kind in (
        ("app_scroll", {"window": "10", "delta": -3}, "scroll"),
        ("mouse_move", {"window": "10", "x": 50, "y": 50}, "move"),
        ("mouse_drag", {"window": "10", "x1": 10, "y1": 20, "x2": 100, "y2": 200}, "drag"),
        ("mouse_scroll", {"window": "10", "x": 50, "y": 50, "delta": -2}, "scroll"),
    ):
        client.calls.clear()
        ok_res = adapter._local(AgentAction("windows", tool_name, tool_args, point_target={"hwnd": 10, "pid": 100}))
        assert ok_res.ok is True, f"{tool_name} failed: {ok_res}"
        assert [op for op, _ in client.calls] == ["native_action"]
        assert client.calls[0][1]["hwnd"] == 10 and client.calls[0][1]["pid"] == 100
        assert client.calls[0][1]["action"]["kind"] == expected_kind

        client.calls.clear()
        miss_res = adapter._local(AgentAction("windows", tool_name, tool_args))
        assert miss_res.ok is False and miss_res.error == "stale_target"
        assert client.calls == []

        partial_res = adapter._local(AgentAction("windows", tool_name, tool_args, point_target={"hwnd": 10}))
        assert partial_res.ok is False and partial_res.error == "stale_target"
        assert client.calls == []


def test_f05_rust_driver_rejects_partial_expected_target():
    class DummyClient:
        def call(self, op, args, **kwargs):
            raise AssertionError("sidecar must not be called")

    drv = RustControlDriver(client=DummyClient())
    with pytest.raises(AgentError) as exc:
        drv.click_point(10, 10, expected_hwnd=10, expected_pid=None)
    assert exc.value.code == "stale_target"


# --- F-07: Clipboard owner and sequence-number checks ---

def test_f07_clipboard_read_blocks_protected_owner_and_sequence_race(monkeypatch):
    import pyperclip

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(window_guard, "inspect_foreground", lambda block_private=True: window_guard.SensitiveStatus(sensitive=False, blocked=False))
    paste_called = []
    monkeypatch.setattr(pyperclip, "paste", lambda: paste_called.append(True) or "SUPER_SECRET")

    # Protected owner (Bitwarden) blocks before calling paste().
    monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda: 10)
    monkeypatch.setattr(apps, "_clipboard_owner_window", lambda: WindowInfo(5, "Vault", "bitwarden.exe", 555, "Chrome_WidgetWin_1", False))
    with pytest.raises(AgentError) as exc_own:
        apps.clipboard_read()
    assert exc_own.value.code == "blocked_window"
    assert paste_called == []

    # Unverified/null owner blocks before calling paste().
    monkeypatch.setattr(apps, "_clipboard_owner_window", lambda: window_guard._unreadable_window())
    with pytest.raises(AgentError) as exc_null:
        apps.clipboard_read()
    assert exc_null.value.code == "blocked_window"
    assert paste_called == []

    # Sequence change during read discards content and raises blocked_window.
    seqs = iter([10, 11])
    monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda: next(seqs))
    monkeypatch.setattr(apps, "_clipboard_owner_window", lambda: WindowInfo(6, "notes.txt - Notepad", "notepad.exe", 666, "Notepad", False))
    with pytest.raises(AgentError) as exc_race:
        apps.clipboard_read()
    assert exc_race.value.code == "blocked_window"


def test_f07_clipboard_write_skips_readback_on_sequence_change_or_foreign_owner(monkeypatch):
    import pyperclip

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(window_guard, "inspect_foreground", lambda block_private=True: window_guard.SensitiveStatus(sensitive=False, blocked=False))
    monkeypatch.setattr(pyperclip, "copy", lambda s: None)
    paste_called = []
    monkeypatch.setattr(pyperclip, "paste", lambda: paste_called.append(True) or "FOREIGN_SECRET")

    # (a) NULL / unreadable owner (hwnd == 0, pid == 0) skips paste() and returns verified=False.
    seqs = iter([5, 6, 6])
    monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda: next(seqs))
    monkeypatch.setattr(apps, "_clipboard_owner_window", lambda: window_guard._unreadable_window())
    res_null = apps.clipboard_write("hello")
    assert res_null == {"length": 5, "verified": False}
    assert paste_called == []

    # (b) owner.pid == 0, foreign PID, or protected owner skips paste() and returns verified=False.
    for owner in (
        WindowInfo(9, "Notes", "notepad.exe", 0, "Notepad", False),
        WindowInfo(9, "Notes", "notepad.exe", os.getpid() + 123, "Notepad", False),
        WindowInfo(9, "Private - InPrivate", "msedge.exe", os.getpid() + 999, "Chrome_WidgetWin_1", False),
    ):
        seqs = iter([5, 6, 6])
        monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda s=seqs: next(s))
        monkeypatch.setattr(apps, "_clipboard_owner_window", lambda o=owner: o)
        res_own = apps.clipboard_write("hello")
        assert res_own == {"length": 5, "verified": False}
        assert paste_called == []

    # (c) seq_after == seq_before skips paste() and returns verified=False.
    monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda: 5)
    monkeypatch.setattr(apps, "_clipboard_owner_window", lambda: WindowInfo(9, "Nikki", "python.exe", os.getpid(), "Static", False))
    res_same = apps.clipboard_write("hello")
    assert res_same == {"length": 5, "verified": False}
    assert paste_called == []

    # (d) Sequence change before read-back skips paste().
    seqs = iter([5, 6, 7])
    monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda: next(seqs))
    monkeypatch.setattr(apps, "_clipboard_owner_window", lambda: WindowInfo(9, "Nikki", "python.exe", os.getpid(), "Static", False))
    res_seq = apps.clipboard_write("hello")
    assert res_seq == {"length": 5, "verified": False}
    assert paste_called == []

    # (e) Sequence change AFTER read-back discards read-back and returns verified=False.
    seqs = iter([5, 6, 6, 7])
    monkeypatch.setattr(apps, "_clipboard_sequence_number", lambda: next(seqs))
    monkeypatch.setattr(apps, "_clipboard_owner_window", lambda: WindowInfo(9, "Nikki", "python.exe", os.getpid(), "Static", False))
    res_post = apps.clipboard_write("hello")
    assert res_post == {"length": 5, "verified": False}


# --- F-08: window_manage requires approval under desktop_needs_approval=True ---

def test_f08_window_manage_focus_requires_approval_when_strict():
    strict_dec = classify(
        AgentAction("windows", "window_manage", {"app": "Notepad", "action": "focus"}),
        policy=AgentPolicy(desktop_needs_approval=True),
    )
    assert strict_dec.allowed is True and strict_dec.needs_approval is True
    loose_dec = classify(
        AgentAction("windows", "window_manage", {"app": "Notepad", "action": "focus"}),
        policy=AgentPolicy(desktop_needs_approval=False),
    )
    assert loose_dec.allowed is True and loose_dec.needs_approval is False


# --- F-09: verify_control_target fails closed and checks non-numeric window name ---

def test_f09_verify_control_target_fails_closed_and_blocks_cross_window_name(monkeypatch):
    class FakeRust:
        name = "rust"
        client = SimpleNamespace(restart_epoch=0)

        def verify_target(self, **kw):
            raise AssertionError("verify_target must not be called on mismatched/missing cache")

    monkeypatch.setattr(drivers, "get_driver", lambda: FakeRust())
    adapter = WindowsAdapter()

    # Empty cache -> fails closed.
    assert adapter.verify_control_target(AgentAction("windows", "app_click", {"window": "Notepad", "control": "Save"})) == {"status": "not_cached"}

    # Observed VS Code window, request targets Notepad -> fails closed.
    adapter._record_observed({
        "window": {"hwnd": 77, "title": "main.py - Visual Studio Code", "process": "code.exe"},
        "elements": [{"id": "e1", "name": "Save", "role": "btn", "rect": [0, 0, 50, 20]}],
    })
    assert adapter._find_observed_node("Notepad", "Save") is None
    assert adapter.verify_control_target(AgentAction("windows", "app_click", {"window": "Notepad", "control": "Save"})) == {"status": "not_cached"}
    # Matching non-numeric name still locates node.
    assert adapter._find_observed_node("Visual Studio Code", "Save")["id"] == "e1"


# --- F-13: _ocr_fallback and proactive_vision._grab fail closed ---

def test_f13_ocr_fallback_skips_screen_inspector_when_protected_in_view(monkeypatch):
    from nikki.perception import ocr, screen_inspector

    win = WindowInfo(11, "notes.txt - Notepad", "notepad.exe", 888, "Notepad", False)
    monkeypatch.setattr(win32_windows, "visible_rect", lambda hwnd: (0, 0, 500, 400))
    monkeypatch.setattr(apps, "_protected_in_view", lambda w, rect: True)
    monkeypatch.setattr(ocr, "available", lambda: True)
    inspected = []
    monkeypatch.setattr(screen_inspector, "inspect_screen", lambda: inspected.append(True))

    assert apps._ocr_fallback("Notepad", win) == ""
    assert inspected == []


def test_f13_proactive_vision_grab_returns_none_without_work_window(monkeypatch):
    from nikki.perception import capture

    monkeypatch.setattr(proactive_vision, "_protected_visible", lambda: False)
    monkeypatch.setattr(proactive_vision, "_work_window_rect", lambda: None)
    monkeypatch.setattr(capture, "capture_image", lambda **kw: (_ for _ in ()).throw(AssertionError("full-screen capture forbidden")))
    assert proactive_vision._grab() is None


# --- F-14: _default_windows_backend never auto-selects debug/any exe ---

def test_f14_default_windows_backend_is_always_python(monkeypatch, tmp_path):
    from nikki.agent.drivers import rust_ctl

    fake_debug = tmp_path / "target" / "debug" / "nikki-ctl.exe"
    fake_debug.parent.mkdir(parents=True)
    fake_debug.write_bytes(b"")
    monkeypatch.delenv(drivers.BACKEND_ENV, raising=False)
    monkeypatch.setattr(rust_ctl, "default_sidecar_path", lambda: fake_debug)
    assert drivers._default_windows_backend() == "python"
    assert drivers.selected_backend() == "python"


# --- F-15: Clipboard approval policy under desktop_needs_approval=True ---

def _make_clipboard_host(tmp_path, broker=None):
    import threading
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.store import AgentStore
    from nikki.agent.schemas import ToolOutcome, Verification, Verdict

    class _Adapter:
        name = "windows"

        def __init__(self):
            self.calls = []

        def handles(self, tool):
            return tool in ("clipboard_read", "clipboard_write")

        def windows_in_reach(self, action):
            return [{"hwnd": 101, "title": "notes.txt - Notepad", "process": "notepad.exe", "pid": 555}]

        def call(self, action):
            self.calls.append((action.tool, dict(action.args)))
            if action.tool == "clipboard_read":
                return ToolOutcome(True, "Clipboard: secret-free", {"text": "secret-free", "length": 11, "verified": True})
            return ToolOutcome(True, "Copied text.", {"length": len(str(action.args.get("text") or "")), "verified": True})

    class _Verifier:
        def before(self, action):
            return None

        def verify(self, action, outcome, page, before, decision_class=None):
            return Verification(Verdict.VERIFIED, "ok")

    tmp_path.mkdir(parents=True, exist_ok=True)
    adapter = _Adapter()
    store = AgentStore(tmp_path / "agent.db")
    if broker is None:
        broker = ApprovalBroker(store, ttl_s=5.0)
    task_id = store.create_task("clipboard test", "desktop")
    events = []
    host = SimpleNamespace(
        task_id=task_id,
        store=store,
        broker=broker,
        adapters={"windows": adapter},
        verifier=_Verifier(),
        pending_approval=None,
        _cancel=threading.Event(),
        _pause=threading.Event(),
        _interrupt=threading.Event(),
        _set=lambda status, msg="": None,
        _emit=lambda kind, **kw: events.append((kind, kw)),
    )
    return host, adapter, events


def test_f15_clipboard_policy_respects_desktop_needs_approval():
    from nikki.agent.schemas import ActionClass

    strict = AgentPolicy(desktop_needs_approval=True)
    dec_r_strict = classify(AgentAction("windows", "clipboard_read", {}), policy=strict)
    dec_w_strict = classify(AgentAction("windows", "clipboard_write", {"text": "hello"}), policy=strict)
    assert dec_r_strict.allowed and dec_r_strict.needs_approval is True
    assert dec_r_strict.action_class == ActionClass.READ
    assert dec_w_strict.allowed and dec_w_strict.needs_approval is True
    assert dec_w_strict.action_class == ActionClass.INPUT

    # None policy fails closed to strict approval.
    assert classify(AgentAction("windows", "clipboard_read", {}), policy=None).needs_approval is True
    assert classify(AgentAction("windows", "clipboard_write", {"text": "hi"}), policy=None).needs_approval is True

    # Card/digit runs are masked in approval prompt.
    dec_w_card = classify(AgentAction("windows", "clipboard_write", {"text": "card 4111111111111111"}), policy=strict)
    assert "4111111111111111" not in dec_w_card.reason

    lenient = AgentPolicy(desktop_needs_approval=False)
    dec_r_lenient = classify(AgentAction("windows", "clipboard_read", {}), policy=lenient)
    dec_w_lenient = classify(AgentAction("windows", "clipboard_write", {"text": "hello"}), policy=lenient)
    assert dec_r_lenient.allowed and dec_r_lenient.needs_approval is False
    assert dec_r_lenient.category == "clipboard_read"
    assert dec_w_lenient.allowed and dec_w_lenient.needs_approval is False
    assert dec_w_lenient.category == "clipboard_write"


def test_f15_clipboard_read_and_write_require_single_approval_before_access(monkeypatch, tmp_path):
    from nikki.agent import gateway
    from nikki.agent.schemas import ActionRequest
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "is_granted", lambda perm: True)
    host, adapter, events = _make_clipboard_host(tmp_path)
    broker = host.broker
    strict = AgentPolicy(desktop_needs_approval=True)

    # 1. clipboard_read: approval requested exactly once before access.
    order = []

    class _TrackingBroker:
        def __init__(self, inner):
            self._inner = inner
            self.requests = 0

        def was_rejected(self, *a, **kw):
            return self._inner.was_rejected(*a, **kw)

        def request(self, *a, **kw):
            self.requests += 1
            order.append(("request", adapter.calls[:]))
            return self._inner.request(*a, **kw)

        def wait(self, approval_id, cancel=None):
            order.append(("wait", adapter.calls[:]))
            self._inner.decide(approval_id, approved=True, via="test")
            return self._inner.wait(approval_id, cancel=cancel)

        def consume(self, *a, **kw):
            return self._inner.consume(*a, **kw)

        def complete(self, *a, **kw):
            return self._inner.complete(*a, **kw)

        def cancel(self, *a, **kw):
            return self._inner.cancel(*a, **kw)

    t_broker = _TrackingBroker(broker)
    host.broker = t_broker

    res_r = gateway.run_action(
        ActionRequest("clipboard_read", {}, "agent", task_id=host.task_id),
        host,
        policy=strict,
        invoke=lambda a, act: adapter.call(act),
        interrupt=RuntimeError,
    )
    assert res_r.step == gateway.Step.EXECUTED
    assert t_broker.requests == 1
    assert order == [("request", []), ("wait", [])]
    assert adapter.calls == [("clipboard_read", {})]
    assert sum(1 for kind, _ in events if kind == "approval") == 1

    # 2. clipboard_write: approval requested exactly once before modification.
    events.clear()
    adapter.calls.clear()
    order.clear()
    t_broker.requests = 0
    res_w = gateway.run_action(
        ActionRequest("clipboard_write", {"text": "copied"}, "agent", task_id=host.task_id),
        host,
        policy=strict,
        invoke=lambda a, act: adapter.call(act),
        interrupt=RuntimeError,
    )
    assert res_w.step == gateway.Step.EXECUTED
    assert t_broker.requests == 1
    assert order == [("request", []), ("wait", [])]
    assert adapter.calls == [("clipboard_write", {"text": "copied"})]
    assert sum(1 for kind, _ in events if kind == "approval") == 1


def test_f15_clipboard_with_approval_disabled_executes_without_prompt(monkeypatch, tmp_path):
    from nikki.agent import gateway
    from nikki.agent.schemas import ActionRequest
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "is_granted", lambda perm: True)
    host, adapter, events = _make_clipboard_host(tmp_path)
    lenient = AgentPolicy(desktop_needs_approval=False)

    res_r = gateway.run_action(
        ActionRequest("clipboard_read", {}, "agent", task_id=host.task_id),
        host,
        policy=lenient,
        invoke=lambda a, act: adapter.call(act),
        interrupt=RuntimeError,
    )
    res_w = gateway.run_action(
        ActionRequest("clipboard_write", {"text": "ok"}, "agent", task_id=host.task_id),
        host,
        policy=lenient,
        invoke=lambda a, act: adapter.call(act),
        interrupt=RuntimeError,
    )
    assert res_r.step == gateway.Step.EXECUTED
    assert res_w.step == gateway.Step.EXECUTED
    assert not any(kind in ("approval", "approval_closed") for kind, _ in events)
    assert adapter.calls == [("clipboard_read", {}), ("clipboard_write", {"text": "ok"})]


def test_f15_clipboard_denied_and_unavailable_approval_fail_safely(monkeypatch, tmp_path):
    from nikki.agent import gateway
    from nikki.agent.approvals import Outcome
    from nikki.agent.schemas import ActionRequest
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "is_granted", lambda perm: True)
    strict = AgentPolicy(desktop_needs_approval=True)

    # Approval denied -> Step.REJECTED, clipboard never accessed.
    host_d, adapter_d, _ = _make_clipboard_host(tmp_path / "deny")
    broker_deny = host_d.broker
    orig_wait = broker_deny.wait

    def _reject_wait(approval_id, cancel=None):
        broker_deny.decide(approval_id, approved=False, via="test")
        return orig_wait(approval_id, cancel=cancel)

    broker_deny.wait = _reject_wait
    res_deny = gateway.run_action(
        ActionRequest("clipboard_read", {}, "agent", task_id=host_d.task_id),
        host_d,
        policy=strict,
        invoke=lambda a, act: adapter_d.call(act),
        interrupt=RuntimeError,
    )
    assert res_deny.step == gateway.Step.REJECTED
    assert adapter_d.calls == []

    # Approval unavailable (allow_approval=False) -> Step.REFUSED, clipboard never accessed.
    host_u, adapter_u, _ = _make_clipboard_host(tmp_path / "unavail")
    res_unavail = gateway.run_action(
        ActionRequest("clipboard_write", {"text": "blocked"}, "agent", task_id=host_u.task_id),
        host_u,
        policy=strict,
        allow_approval=False,
        invoke=lambda a, act: adapter_u.call(act),
        interrupt=RuntimeError,
    )
    assert res_unavail.step == gateway.Step.REFUSED
    assert adapter_u.calls == []

    # Approval broker timeout/failure -> Step.NO_ANSWER, clipboard never accessed.
    class _TimeoutBroker:
        def was_rejected(self, *a, **kw):
            return False

        def request(self, *a, **kw):
            return SimpleNamespace(approval_id="appr-timeout", site="")

        def wait(self, *a, **kw):
            return Outcome.EXPIRED

    host_t, adapter_t, _ = _make_clipboard_host(tmp_path / "timeout", _TimeoutBroker())
    res_timeout = gateway.run_action(
        ActionRequest("clipboard_read", {}, "agent", task_id=host_t.task_id),
        host_t,
        policy=strict,
        invoke=lambda a, act: adapter_t.call(act),
        interrupt=RuntimeError,
    )
    assert res_timeout.step == gateway.Step.NO_ANSWER
    assert res_timeout.code == Outcome.EXPIRED.value
    assert adapter_t.calls == []


def test_f15_clipboard_gateway_permission_denied_before_approval_or_access(monkeypatch, tmp_path):
    from nikki.agent import gateway
    from nikki.agent.schemas import ActionRequest
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "is_granted", lambda perm: False)
    host, adapter, events = _make_clipboard_host(tmp_path)

    for tool, args in (("clipboard_read", {}), ("clipboard_write", {"text": "nope"})):
        res = gateway.run_action(
            ActionRequest(tool, args, "agent", task_id=host.task_id),
            host,
            policy=AgentPolicy(desktop_needs_approval=True),
            invoke=lambda a, act: adapter.call(act),
            interrupt=RuntimeError,
        )
        assert res.step == gateway.Step.REFUSED
        assert res.code == "permission_denied"
    assert events == []
    assert adapter.calls == []
