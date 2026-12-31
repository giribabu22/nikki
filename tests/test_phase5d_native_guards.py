"""Unit tests for Phase 5D native UIA pattern guards, IME helper, and lock watchdog."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from nikki.agent.drivers.rust_ctl import (
    AgentError,
    MAX_CLIPBOARD_FILES,
    MAX_GRID_COLS,
    MAX_GRID_ROWS,
    MAX_RICH_TEXT_CHARS,
    RustControlClient,
    RustControlDriver,
    _validate_args,
    needs_ime_paste,
)


def test_needs_ime_paste_detects_complex_scripts_and_skips_ascii():
    assert not needs_ime_paste("Hello world 123!")
    assert not needs_ime_paste("café")
    assert needs_ime_paste("नमस्ते")
    assert needs_ime_paste("مرحبا")
    assert needs_ime_paste("日本語")
    assert needs_ime_paste("한국어")
    assert needs_ime_paste("สวัสดี")
    assert needs_ime_paste("👨‍👩‍👧‍👦")
    assert needs_ime_paste("a\u0301")


def test_validate_args_phase5d_ops():
    assert _validate_args("grid_info", {"element_id": "e1"}) == {"element_id": "e1"}
    assert _validate_args("grid_cell", {"element_id": "e1", "row": 2, "column": 3}) == {
        "element_id": "e1",
        "row": 2,
        "column": 3,
    }
    with pytest.raises(AgentError):
        _validate_args("grid_cell", {"element_id": "e1", "row": MAX_GRID_ROWS, "column": 0})
    with pytest.raises(AgentError):
        _validate_args("grid_cell", {"element_id": "e1", "row": 0, "column": MAX_GRID_COLS})

    assert _validate_args("window_pattern_state", {"element_id": "w1"}) == {"element_id": "w1"}
    assert _validate_args("window_pattern_action", {"element_id": "w1", "action": "close"}) == {
        "element_id": "w1",
        "action": "close",
    }
    assert _validate_args(
        "window_pattern_action", {"element_id": "w1", "action": "move", "x": 100, "y": 50}
    ) == {"element_id": "w1", "action": "move", "x": 100, "y": 50}
    assert _validate_args(
        "window_pattern_action", {"element_id": "w1", "action": "resize", "width": 800, "height": 600}
    ) == {"element_id": "w1", "action": "resize", "width": 800, "height": 600}
    with pytest.raises(AgentError):
        _validate_args("window_pattern_action", {"element_id": "w1", "action": "resize", "width": 0, "height": 100})

    assert _validate_args("read_text_selection", {"element_id": "t1"}) == {
        "element_id": "t1",
        "max_chars": MAX_RICH_TEXT_CHARS,
    }
    with pytest.raises(AgentError):
        _validate_args("read_text_selection", {"element_id": "t1", "max_chars": MAX_RICH_TEXT_CHARS + 1})

    assert _validate_args("clipboard_formats", {}) == {}
    with pytest.raises(AgentError):
        _validate_args("clipboard_formats", {"extra": 1})
    assert _validate_args("clipboard_read_files", {}) == {"max_files": MAX_CLIPBOARD_FILES}
    assert _validate_args("clipboard_write_files", {"paths": ["C:\\Users\\me\\a.txt"]}) == {
        "paths": ["C:\\Users\\me\\a.txt"]
    }
    with pytest.raises(AgentError):
        _validate_args("clipboard_write_files", {"paths": []})


class _FakeProc:
    def __init__(self, client: RustControlClient, responder):
        self._client = client
        self._responder = responder
        self.stdin = _FakeStdin(self)
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.pid = 4242

    def poll(self):
        return None


class _FakeStdin:
    def __init__(self, proc: _FakeProc):
        self._proc = proc

    def write(self, data: str) -> int:
        req = json.loads(data)
        resp = self._proc._responder(req)
        if resp is not None:
            with self._proc._client._pending_lock:
                entry = self._proc._client._pending.pop(req["id"], None)
            if entry is not None:
                entry.response = resp
                entry.event.set()
        return len(data)

    def flush(self) -> None:
        return None


def test_watchdog_respawns_after_two_consecutive_busy_responses(monkeypatch):
    client = RustControlClient(Path("/nonexistent/nikki-ctl.exe"))
    terminated = []
    monkeypatch.setattr(client, "terminate_force", lambda: terminated.append(True))

    responses = iter(
        [
            {"code": "busy"},
            {"ok": True},
            {"code": "busy"},
            {"code": "busy"},
        ]
    )

    def responder(req):
        item = next(responses)
        if item.get("ok"):
            return {"id": req["id"], "ok": True, "protocol_version": "1", "result": {"pong": True}}
        return {
            "id": req["id"],
            "ok": False,
            "protocol_version": "1",
            "error": {"code": item["code"], "message": "sidecar busy"},
        }

    client._proc = _FakeProc(client, responder)

    with pytest.raises(AgentError) as exc1:
        client.call("list_windows", {}, auto_start=False)
    assert exc1.value.code == "busy"
    assert terminated == []

    # An ok response resets the consecutive busy streak.
    assert client.call("ping", {}, auto_start=False) == {"pong": True}
    assert terminated == []

    with pytest.raises(AgentError) as exc2:
        client.call("list_windows", {}, auto_start=False)
    assert exc2.value.code == "busy"
    assert terminated == []

    with pytest.raises(AgentError) as exc3:
        client.call("list_windows", {}, auto_start=False)
    assert exc3.value.code == "busy"
    assert len(terminated) == 1


def test_watchdog_respawns_on_second_consecutive_timeout_without_stop_loop(monkeypatch):
    client = RustControlClient(Path("/nonexistent/nikki-ctl.exe"))
    terminated = []
    stop_calls = []
    monkeypatch.setattr(client, "terminate_force", lambda: terminated.append(True))

    def responder(req):
        if req["op"] == "stop_release_inputs":
            stop_calls.append(True)
            return {"id": req["id"], "ok": True, "protocol_version": "1", "result": {}}
        # Simulate a hung blocking Win32/COM call by never setting entry.event.
        return None

    client._proc = _FakeProc(client, responder)

    with pytest.raises(AgentError) as exc1:
        client.call("observe", {"hwnd": 0}, timeout_s=0.1, auto_start=False)
    assert exc1.value.code == "sidecar_timeout"
    assert len(stop_calls) == 1
    assert terminated == []

    with pytest.raises(AgentError) as exc2:
        client.call("observe", {"hwnd": 0}, timeout_s=0.1, auto_start=False)
    assert exc2.value.code == "sidecar_timeout"
    assert len(stop_calls) == 1  # skipped stop_release_inputs and went straight to respawn
    assert len(terminated) == 1


def test_driver_phase5d_methods_fail_closed_when_features_missing():
    calls = []

    class _FakeClient:
        exe_path = Path("/nonexistent/nikki-ctl.exe")
        is_running = True
        restart_epoch = 1

        def __init__(self, features):
            self.features = frozenset(features)

        def call(self, op, args, timeout_s=None):
            calls.append((op, dict(args)))
            return {"ok": True}

    old_driver = RustControlDriver(client=_FakeClient(["scene", "act"]))
    for fn in (
        lambda: old_driver.clipboard_format_summary(),
        lambda: old_driver.clipboard_read_files(),
        lambda: old_driver.clipboard_write_files(["C:\\Users\\me\\a.txt"]),
        lambda: old_driver.grid_info("e1"),
        lambda: old_driver.grid_cell("e1", 0, 1),
        lambda: old_driver.window_pattern_state("w1"),
        lambda: old_driver.window_pattern_action("w1", "maximize"),
        lambda: old_driver.read_text_selection("t1"),
    ):
        with pytest.raises(AgentError) as exc:
            fn()
        assert exc.value.code == "not_supported"
    assert calls == []

    new_driver = RustControlDriver(
        client=_FakeClient(["clipboard_formats", "grid_table", "window_pattern", "text_selection"])
    )
    new_driver.clipboard_format_summary()
    new_driver.clipboard_read_files(max_files=5)
    new_driver.clipboard_write_files(["C:\\Users\\me\\a.txt"])
    new_driver.grid_info("e1")
    new_driver.grid_cell("e1", 1, 2)
    new_driver.window_pattern_state("w1")
    new_driver.window_pattern_action("w1", "resize", width=640, height=480)
    new_driver.read_text_selection("t1", max_chars=200)
    assert [op for op, _ in calls] == [
        "clipboard_formats",
        "clipboard_read_files",
        "clipboard_write_files",
        "grid_info",
        "grid_cell",
        "window_pattern_state",
        "window_pattern_action",
        "read_text_selection",
    ]
