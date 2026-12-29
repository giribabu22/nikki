"""Regression tests for Phase 6 Python native-automation gaps (G-01..G-10)."""
from __future__ import annotations

import atexit
import io
import json
import logging
import threading
from types import SimpleNamespace

import pytest

from nikki.agent import drivers, results, task_runner, user_browser
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.browser_session import AgentError
from nikki.agent.drivers import rust_ctl
from nikki.agent.schemas import ActionClass, AgentAction, ToolOutcome, Verdict
from nikki.agent.verifier import Verifier


# --- G-01: UserBrowserAdapter registration in both extension and uia modes ---


@pytest.mark.parametrize(
    "mode_val,expected_ext,expected_uia,expected_any,expected_registered",
    [
        ("off", False, False, False, False),
        ("extension", True, False, True, True),
        ("uia", False, True, True, True),
    ],
)
def test_g01_shared_adapters_registers_user_browser_for_extension_and_uia(
    monkeypatch, mode_val, expected_ext, expected_uia, expected_any, expected_registered
):
    monkeypatch.setenv("NIKKI_USER_BROWSER", mode_val)
    assert user_browser.enabled() is expected_ext
    assert user_browser.uia_enabled() is expected_uia
    assert user_browser.any_enabled() is expected_any

    class _DummyBrowser:
        pass

    class _DummyWindows:
        def __init__(self, tools=()):
            self.tools = tools

    adapters = task_runner._shared_adapters(_DummyBrowser, _DummyWindows)
    assert ("user_browser" in adapters) is expected_registered


def test_g01_sync_user_browser_keeps_adapter_in_uia_and_removes_when_off(monkeypatch):
    from nikki.agent import control

    monkeypatch.setenv("NIKKI_USER_BROWSER", "uia")
    runner = SimpleNamespace(adapters={})
    control.sync_user_browser(runner)
    assert "user_browser" in runner.adapters

    # Calling again in uia mode must keep the registered adapter.
    control.sync_user_browser(runner)
    assert "user_browser" in runner.adapters

    closed = []
    runner.adapters["user_browser"].close = lambda: closed.append(True)
    monkeypatch.setenv("NIKKI_USER_BROWSER", "off")
    control.sync_user_browser(runner)
    assert "user_browser" not in runner.adapters
    assert closed == [True]


def test_default_sidecar_path_uses_workspace_target_not_legacy_crate_target(monkeypatch, tmp_path):
    monkeypatch.delenv(rust_ctl.PATH_ENV, raising=False)
    monkeypatch.setattr(rust_ctl.sys, "frozen", False, raising=False)
    monkeypatch.setattr(rust_ctl, "_repo_root", lambda: tmp_path)

    stale = tmp_path / "native" / "nikki-ctl" / "target" / "release" / "nikki-ctl.exe"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"stale")

    # Even if only the stale legacy binary exists, default_sidecar_path must NOT pick it.
    expected_release = tmp_path / "native" / "target" / "release" / "nikki-ctl.exe"
    assert rust_ctl.default_sidecar_path() == expected_release

    expected_debug = tmp_path / "native" / "target" / "debug" / "nikki-ctl.exe"
    expected_debug.parent.mkdir(parents=True)
    expected_debug.write_bytes(b"debug")
    assert rust_ctl.default_sidecar_path() == expected_debug

    expected_release.parent.mkdir(parents=True, exist_ok=True)
    expected_release.write_bytes(b"release")
    assert rust_ctl.default_sidecar_path() == expected_release


# --- G-02: Verifier keeps sent=True/verified=False strictly UNCERTAIN ---


def test_g02_verifier_keeps_unverified_sent_action_uncertain():
    verifier = Verifier()
    action = AgentAction("windows", "mouse_click", {"x": 10, "y": 20, "window": "Notepad"})

    out_unverified = ToolOutcome(True, "sent", {"sent": True, "verified": False})
    check = verifier.step(action, out_unverified, ActionClass.INPUT)
    assert check.verdict == Verdict.UNCERTAIN
    assert "sent" in check.evidence.lower()
    assert "wasn't confirmed" in check.evidence.lower()

    out_verified = ToolOutcome(True, "ok", {"sent": True, "verified": True, "changed": True, "evidence": "Dialog closed."})
    assert verifier.step(action, out_verified, ActionClass.INPUT).verdict == Verdict.VERIFIED

    out_failed = ToolOutcome(True, "nope", {"sent": False, "verified": False})
    assert verifier.step(action, out_failed, ActionClass.INPUT).verdict == Verdict.FAILED


# --- G-04: No silent re-observe on cache miss + forward expected_hwnd/pid ---


class _StrictRustClient:
    restart_epoch = 1

    def __init__(self, exe_path):
        self.exe_path = exe_path
        self.calls: list[tuple[str, dict]] = []

    def call(self, op, args, **kwargs):
        self.calls.append((op, dict(args)))
        if op == "native_action":
            return {"sent": True, "verified": False, "message": "Native action sent."}
        if op == "observe":
            raise AssertionError("Silent re-observe must not run on cache miss")
        raise AssertionError(f"Unexpected op: {op}")


def test_g04_app_click_and_app_type_fail_closed_on_cache_miss(monkeypatch, tmp_path):
    exe = tmp_path / "nikki-ctl.exe"
    exe.write_bytes(b"")
    client = _StrictRustClient(exe)
    drv = rust_ctl.RustControlDriver(client=client)

    def _forbid(*_a, **_kw):
        raise AssertionError("Silent fallback to click_control/type_into is forbidden")

    monkeypatch.setattr(drv, "click_control", _forbid)
    monkeypatch.setattr(drv, "type_into", _forbid)
    monkeypatch.setattr(drivers, "get_driver", lambda: drv)

    adapter = WindowsAdapter()
    out_click = adapter._local(AgentAction("windows", "app_click", {"window": "Editor", "control": "Save"}))
    assert out_click.ok is False and out_click.error == "target_not_cached"

    out_type = adapter._local(AgentAction("windows", "app_type", {"window": "Editor", "control": "Input", "text": "hi"}))
    assert out_type.ok is False and out_type.error == "target_not_cached"
    assert client.calls == []


@pytest.mark.parametrize(
    "tool,args,expected_kind",
    [
        ("app_focus", {"app": "Editor"}, "focus"),
        ("app_close", {"app": "Editor"}, "manage"),
        ("window_manage", {"app": "Editor", "action": "minimize"}, "manage"),
        ("app_hotkey", {"window": "Editor", "keys": "ctrl+s"}, "hotkey"),
        ("app_send_keys", {"window": "Editor", "text": "abc"}, "type"),
        ("app_screenshot", {"window": "Editor"}, "screenshot"),
    ],
)
def test_g04_non_pointer_native_actions_forward_known_hwnd_and_pid(monkeypatch, tmp_path, tool, args, expected_kind):
    exe = tmp_path / "nikki-ctl.exe"
    exe.write_bytes(b"")
    client = _StrictRustClient(exe)
    drv = rust_ctl.RustControlDriver(client=client)
    monkeypatch.setattr(drivers, "get_driver", lambda: drv)

    adapter = WindowsAdapter()
    adapter._record_observed({
        "window": {"hwnd": 777, "pid": 888, "title": "Editor - Notepad", "process": "notepad.exe"},
        "elements": [],
    })
    adapter._sync_driver_epoch(drv)

    out = adapter._local(AgentAction("windows", tool, args))
    assert out.ok is True
    assert len(client.calls) == 1
    op, payload = client.calls[0]
    assert op == "native_action"
    assert payload["hwnd"] == 777
    assert payload["pid"] == 888
    assert payload["action"]["kind"] == expected_kind


def test_g04_does_not_pin_unrelated_cached_window(monkeypatch, tmp_path):
    exe = tmp_path / "nikki-ctl.exe"
    exe.write_bytes(b"")

    class _ObsClient:
        restart_epoch = 1

        def __init__(self, exe_path):
            self.exe_path = exe_path
            self.calls: list[tuple[str, dict]] = []

        def call(self, op, args, **kwargs):
            self.calls.append((op, dict(args)))
            if op == "list_windows":
                return {"windows": [{"hwnd": 999, "pid": 111, "title": "Calc", "process": "calc.exe"}]}
            if op == "observe":
                return {"window": {"hwnd": 999, "pid": 111, "title": "Calc", "process": "calc.exe"}, "nodes": []}
            if op == "native_action":
                return {"sent": True, "verified": False, "message": "ok"}
            raise AssertionError(op)

    client = _ObsClient(exe)
    drv = rust_ctl.RustControlDriver(client=client)
    monkeypatch.setattr(drivers, "get_driver", lambda: drv)

    adapter = WindowsAdapter()
    adapter._record_observed({
        "window": {"hwnd": 777, "pid": 888, "title": "Editor", "process": "notepad.exe"},
        "elements": [],
    })
    out = adapter._local(AgentAction("windows", "app_focus", {"app": "Calc"}))
    assert out.ok is True
    op, payload = client.calls[-1]
    assert op == "native_action"
    assert payload["hwnd"] == 999 and payload["pid"] == 111


# --- G-05: Byte-length stdout framing cap ---


def test_g05_stdout_loop_enforces_byte_limit_on_multibyte_utf8(tmp_path):
    # 30,000 3-byte chars = 90,000 UTF-8 bytes (> 65,536), even though len(chars) < 65,536.
    big_utf8 = (json.dumps({"id": "1", "ok": True, "result": {"t": "é" * 40_000}}) + "\n").encode("utf-8")
    assert len(big_utf8) > rust_ctl.MAX_LINE_BYTES

    raw_bytes = io.BytesIO(big_utf8)
    wrapper = io.TextIOWrapper(raw_bytes, encoding="utf-8")
    terminated: list[bool] = []

    client = rust_ctl.RustControlClient(exe_path=tmp_path / "nikki-ctl.exe")
    proc = SimpleNamespace(
        stdout=wrapper,
        stdin=None,
        stderr=None,
        poll=lambda: None,
        terminate=lambda: terminated.append(True),
        kill=lambda: None,
        wait=lambda timeout=None: 0,
    )
    client._proc = proc
    pending = rust_ctl._PendingCall(event=threading.Event())
    client._pending["1"] = pending

    client._stdout_loop(proc)
    assert pending.event.is_set()
    assert pending.error is not None and pending.error.code == "sidecar_protocol_error"
    assert client.protocol_error_count == 1
    assert terminated == [True]


def test_g05_stdout_loop_rejects_invalid_utf8(tmp_path):
    bad_utf8 = io.BytesIO(b"\xff\xfe\xfd\n")
    wrapper = io.TextIOWrapper(bad_utf8, encoding="utf-8")
    terminated: list[bool] = []

    client = rust_ctl.RustControlClient(exe_path=tmp_path / "nikki-ctl.exe")
    proc = SimpleNamespace(
        stdout=wrapper,
        stdin=None,
        stderr=None,
        poll=lambda: None,
        terminate=lambda: terminated.append(True),
        kill=lambda: None,
        wait=lambda timeout=None: 0,
    )
    client._proc = proc
    pending = rust_ctl._PendingCall(event=threading.Event())
    client._pending["1"] = pending

    client._stdout_loop(proc)
    assert pending.event.is_set()
    assert pending.error is not None and pending.error.code == "sidecar_protocol_error"
    assert terminated == [True]


# --- G-06: UTF-8 byte-length name_hint validation ---


def test_g06_name_hint_checked_in_utf8_bytes():
    ok_ascii = "a" * rust_ctl.MAX_NAME_HINT_LEN
    assert rust_ctl._validate_args("query_controls", {"name_hint": ok_ascii})["name_hint"] == ok_ascii

    # 41 x 3-byte euro signs = 123 UTF-8 bytes (> 120), but only 41 codepoints.
    euro_hint = "€" * 41
    assert len(euro_hint) < rust_ctl.MAX_NAME_HINT_LEN
    assert len(euro_hint.encode("utf-8")) > rust_ctl.MAX_NAME_HINT_LEN
    with pytest.raises(AgentError) as exc:
        rust_ctl._validate_args("query_controls", {"name_hint": euro_hint})
    assert exc.value.code == "invalid_args"
    assert "UTF-8 bytes" in exc.value.message


# --- G-07: atexit unregistered on close() ---


def test_g07_close_unregisters_atexit(monkeypatch, tmp_path):
    unregistered: list[object] = []
    monkeypatch.setattr(atexit, "unregister", lambda fn: unregistered.append(fn))

    client = rust_ctl.RustControlClient(exe_path=tmp_path / "nikki-ctl.exe")
    client._atexit_registered = True
    client.close()
    assert client._atexit_registered is False
    assert unregistered == [client.close]

    # Calling close() a second time is a no-op.
    client.close()
    assert unregistered == [client.close]


# --- G-08: _KillOnCloseJob logs warnings on failure ---


def test_g08_kill_on_close_job_warns_on_assign_failure(monkeypatch, caplog):
    job = object.__new__(rust_ctl._KillOnCloseJob)
    job._handle = 12345
    monkeypatch.setattr(rust_ctl.sys, "platform", "win32")

    class _FakeK32:
        @staticmethod
        def AssignProcessToJobObject(_job, _proc):
            return 0

    monkeypatch.setattr(rust_ctl.ctypes, "windll", SimpleNamespace(kernel32=_FakeK32), raising=False)
    proc = SimpleNamespace(_handle=999)
    with caplog.at_level(logging.WARNING, logger=rust_ctl.log.name):
        ok = job.assign(proc)
    assert ok is False
    assert any(rec.levelno == logging.WARNING and "AssignProcessToJobObject" in rec.message for rec in caplog.records)


# --- G-09: _stderr_tail redacts secrets ---


def test_g09_stderr_tail_redacts_secrets(tmp_path):
    client = rust_ctl.RustControlClient(exe_path=tmp_path / "nikki-ctl.exe")
    secret = "sk-1234567890abcdefghijklmnopqrstuvwxyz"
    proc = SimpleNamespace(stderr=io.StringIO(f"auth failed for api_key={secret}\n"))
    client._stderr_loop(proc)
    assert len(client.stderr_tail) == 1
    assert secret not in client.stderr_tail[0]


# --- G-10: results.py preserves sidecar/driver error codes ---


@pytest.mark.parametrize(
    "raw_error,expected_status,expected_code",
    [
        ("blocked_window", results.Status.FAILED, "blocked_window"),
        ("protected_field", results.Status.FAILED, "protected_field"),
        ("target_not_cached", results.Status.FAILED, "target_not_cached"),
        ("pattern_unavailable", results.Status.FAILED, "pattern_unavailable"),
        ("sidecar_missing", results.Status.FAILED, "sidecar_missing"),
        ("sidecar_start_failed", results.Status.FAILED, "sidecar_start_failed"),
        ("sidecar_crashed", results.Status.FAILED, "sidecar_crashed"),
        ("sidecar_stopped", results.Status.FAILED, "sidecar_stopped"),
        ("sidecar_protocol_error", results.Status.FAILED, "sidecar_protocol_error"),
        ("sidecar_timeout", results.Status.TIMED_OUT, "timeout"),
        ("window_not_found", results.Status.FAILED, "window_not_found"),
        ("control_not_found", results.Status.FAILED, "control_not_found"),
        ("ambiguous_control", results.Status.FAILED, "ambiguous"),
        ("value_exists", results.Status.FAILED, "value_exists"),
        ("tab_not_found", results.Status.FAILED, "tab_not_found"),
        ("not_a_browser", results.Status.FAILED, "not_a_browser"),
        ("cv_error", results.Status.FAILED, "cv_error"),
        ("uia_error", results.Status.FAILED, "uia_error"),
        ("capture_failed", results.Status.FAILED, "capture_failed"),
    ],
)
def test_g10_results_maps_sidecar_and_driver_error_codes(raw_error, expected_status, expected_code):
    receipt = results.Receipt("a1", "t1", "app_click")
    outcome = ToolOutcome(False, "failed", {}, raw_error)
    check = results.Verification(Verdict.FAILED, "")
    receipt.finish(outcome, check)
    assert receipt.status == expected_status
    assert receipt.error_code == expected_code
