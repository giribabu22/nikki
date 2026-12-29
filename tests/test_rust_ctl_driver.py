"""Unit and integration tests for the Rust sidecar client (`rust_ctl.py`).

Unit tests use a small inline Python mock sidecar script speaking the exact
`nikki-ctl` JSON-lines protocol (protocol_version="1"), so they validate real
subprocess spawning, stdin/stdout framing, concurrency, crashes, timeouts,
malformed output, unknown IDs, and shutdown without touching live desktop UI.

Live tests against the compiled `nikki-ctl.exe` run only when the binary exists
and are marked explicitly so callers can inspect real vs. mocked coverage.
"""
from __future__ import annotations

import json
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from nikki.agent import drivers
from nikki.agent.agent_common import AgentError
from nikki.agent.drivers.base import DRIVER_OPERATIONS, ComputerDriver, Observation
from nikki.agent.drivers.rust_ctl import (
    MAX_EXPECTED_NAME_LEN,
    MAX_EXPECTED_ROLE_LEN,
    MAX_TAB_QUERY_LEN,
    MAX_VALUE_LEN,
    PROTOCOL_VERSION,
    RustControlClient,
    RustControlDriver,
    _validate_args,
    default_sidecar_path,
)

MOCK_SIDECAR = textwrap.dedent(
    """
    import json
    import sys
    import time

    mode = sys.argv[1] if len(sys.argv) > 1 else "normal"
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        rid = req.get("id")
        op = req.get("op")
        args = req.get("args") or {}

        if op == "shutdown":
            sys.stdout.write(json.dumps({
                "id": rid, "ok": True, "protocol_version": "1",
                "result": {"shutting_down": True},
            }) + "\\n")
            sys.stdout.flush()
            break
        if mode == "crash" and op == "ping":
            sys.exit(42)
        if mode == "malformed" and op == "ping":
            sys.stdout.write("NOT VALID JSON\\n")
            sys.stdout.flush()
            continue
        if mode == "bad_version" and op == "ping":
            sys.stdout.write(json.dumps({
                "id": rid, "ok": True, "protocol_version": "99", "result": {},
            }) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "slow" and op == "observe":
            time.sleep(2.0)
            sys.stdout.write(json.dumps({
                "id": rid, "ok": True, "protocol_version": "1",
                "result": {"window": {"hwnd": 1, "title": "Late", "process": "x"}, "nodes": [], "open_windows_count": 1, "captured_ms": 2000, "is_sparse": True},
            }) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "unknown_id" and op == "ping":
            sys.stdout.write(json.dumps({
                "id": "stale-unknown-id", "ok": True, "protocol_version": "1", "result": {"pong": True},
            }) + "\\n")
            sys.stdout.flush()
            # Then send the real reply.
        if mode == "err" and op == "observe":
            sys.stdout.write(json.dumps({
                "id": rid, "ok": False, "protocol_version": "1",
                "error": {"code": "blocked_window", "message": "Protected window"},
            }) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "no_foreground" and op in (
            "observe", "query_controls", "query_focused",
            "list_browser_tabs", "activate_browser_tab", "cv_wait_transition",
        ):
            sys.stdout.write(json.dumps({
                "id": rid, "ok": False, "protocol_version": "1",
                "error": {"code": "no_foreground_window", "message": "No active foreground window."},
            }) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "blocked_tabs" and op in ("list_browser_tabs", "activate_browser_tab"):
            sys.stdout.write(json.dumps({
                "id": rid, "ok": False, "protocol_version": "1",
                "error": {"code": "blocked_window", "message": "blocked_private_window"},
            }) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "not_a_browser" and op == "list_browser_tabs":
            sys.stdout.write(json.dumps({
                "id": rid, "ok": False, "protocol_version": "1",
                "error": {"code": "not_a_browser", "message": "Window is not a supported browser."},
            }) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "tab_not_found" and op == "activate_browser_tab":
            sys.stdout.write(json.dumps({
                "id": rid, "ok": False, "protocol_version": "1",
                "error": {"code": "tab_not_found", "message": "No matching tab found."},
            }) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "verify_stale":
            if op == "verify_target":
                sys.stdout.write(json.dumps({
                    "id": rid, "ok": True, "protocol_version": "1",
                    "result": {"status": "stale", "reason": "Element bounds changed."},
                }) + "\\n")
                sys.stdout.flush()
                continue
            if op == "invoke_control":
                sys.stdout.write(json.dumps({
                    "id": rid, "ok": False, "protocol_version": "1",
                    "error": {"code": "stale_target", "message": "Element bounds changed."},
                }) + "\\n")
                sys.stdout.flush()
                continue
        if mode == "verify_protected":
            if op == "verify_target":
                sys.stdout.write(json.dumps({
                    "id": rid, "ok": True, "protocol_version": "1",
                    "result": {"status": "protected", "reason": "Protected credential field."},
                }) + "\\n")
                sys.stdout.flush()
                continue
            if op == "invoke_control":
                sys.stdout.write(json.dumps({
                    "id": rid, "ok": False, "protocol_version": "1",
                    "error": {"code": "protected_field", "message": "Protected credential field."},
                }) + "\\n")
                sys.stdout.flush()
                continue
        if mode == "verify_not_cached":
            if op == "verify_target":
                sys.stdout.write(json.dumps({
                    "id": rid, "ok": True, "protocol_version": "1",
                    "result": {"status": "not_cached"},
                }) + "\\n")
                sys.stdout.flush()
                continue
            if op == "invoke_control":
                sys.stdout.write(json.dumps({
                    "id": rid, "ok": False, "protocol_version": "1",
                    "error": {"code": "target_not_cached", "message": "Target element is not cached."},
                }) + "\\n")
                sys.stdout.flush()
                continue
        if mode in ("pattern_unavailable", "pattern_stale", "pattern_protected") and op in (
            "set_value", "toggle", "select", "expand", "focus", "scroll",
        ):
            code_map = {
                "pattern_unavailable": ("pattern_unavailable", "Required UIA pattern is unavailable."),
                "pattern_stale": ("stale_target", "Element bounds changed."),
                "pattern_protected": ("protected_field", "Protected credential field."),
            }
            code, msg = code_map[mode]
            sys.stdout.write(json.dumps({
                "id": rid, "ok": False, "protocol_version": "1",
                "error": {"code": code, "message": msg},
            }) + "\\n")
            sys.stdout.flush()
            continue

        if op == "ping":
            res = {"pong": True, "version": "0.1.0-mock", "protocol_version": "1", "held_keys": 0, "held_buttons": 0}
        elif op == "list_windows":
            res = {
                "count": 1,
                "windows": [{
                    "hwnd": 1234, "title": "Untitled - Notepad", "process_name": "notepad.exe",
                    "process": "notepad", "rect": [0, 0, 800, 600],
                    "is_minimized": False, "is_maximized": False, "is_foreground": True,
                }],
            }
        elif op == "observe":
            if mode == "observe_fields":
                nodes = [
                    {
                        "id": "e_empty", "role": "edit", "name": "Search",
                        "rect": [10, 20, 200, 50], "actions": ["val"],
                        "has_focus": False, "is_enabled": True, "is_protected": False, "has_value": False,
                    },
                    {
                        "id": "e_filled", "role": "edit", "name": "Draft",
                        "rect": [10, 60, 200, 90], "actions": ["val"],
                        "has_focus": True, "is_enabled": True, "is_protected": False, "has_value": True,
                    },
                    {
                        "id": "e_secret", "role": "edit", "name": "PasswordBox",
                        "rect": [10, 100, 200, 130], "actions": ["val"],
                        "has_focus": False, "is_enabled": True, "is_protected": True, "has_value": False,
                    },
                    {
                        "id": "e_dup1", "role": "edit", "name": "Notes",
                        "rect": [10, 140, 200, 170], "actions": ["val"],
                        "has_focus": False, "is_enabled": True, "is_protected": False, "has_value": False,
                    },
                    {
                        "id": "e_dup2", "role": "edit", "name": "Notes",
                        "rect": [10, 180, 200, 210], "actions": ["val"],
                        "has_focus": False, "is_enabled": True, "is_protected": False, "has_value": False,
                    },
                ]
            else:
                nodes = [{
                    "id": "e1", "role": "edit", "name": "[protected]",
                    "rect": [10, 20, 100, 50], "actions": ["val"],
                    "has_focus": True, "is_enabled": True, "is_protected": True, "has_value": True,
                }]
            res = {
                "window": {
                    "hwnd": args.get("hwnd") or 1234, "title": "Untitled - Notepad",
                    "process_name": "notepad.exe", "process": "notepad",
                    "rect": [0, 0, 800, 600], "is_minimized": False,
                    "is_maximized": False, "is_foreground": True,
                },
                "nodes": nodes,
                "open_windows_count": 1,
                "captured_ms": 12,
                "is_sparse": False,
            }
        elif op == "query_controls":
            res = {
                "window": {"hwnd": args.get("hwnd") or 1234, "title": "Untitled - Notepad", "process": "notepad"},
                "count": 1,
                "controls": [{"id": "q1", "role": "btn", "name": "Save", "is_protected": False, "has_value": False}],
            }
        elif op == "query_focused":
            res = {
                "window": {"hwnd": 1234, "title": "Untitled - Notepad", "process": "notepad"},
                "focused": {"id": "qf0", "role": "edit", "name": "Text Editor", "is_protected": False, "has_value": True},
            }
        elif op == "list_browser_tabs":
            target_hwnd = args.get("hwnd") or 2468
            res = {
                "window": {
                    "hwnd": target_hwnd, "title": "Docs - Google Chrome",
                    "process_name": "chrome.exe", "process": "chrome",
                    "rect": [0, 0, 1280, 720],
                    "is_minimized": False, "is_maximized": False, "is_foreground": True,
                },
                "count": 2,
                "tabs": [
                    {"title": "Docs", "is_selected": True, "hwnd": target_hwnd, "process_name": "chrome.exe"},
                    {"title": "Inbox", "is_selected": False, "hwnd": target_hwnd, "process_name": "chrome.exe"},
                ],
            }
        elif op == "activate_browser_tab":
            target_hwnd = args.get("hwnd") or 2468
            res = {
                "activated": True,
                "tab": {
                    "title": args.get("query", "Docs"),
                    "is_selected": True,
                    "hwnd": target_hwnd,
                    "process_name": "chrome.exe",
                },
            }
        elif op == "verify_target":
            res = {"status": "matched", "center": [120, 45]}
        elif op == "invoke_control":
            has_expected = any(k in args for k in ("expected_role", "expected_name", "expected_rect"))
            res = {
                "used_pattern": True,
                "message": "Invoked verified target." if has_expected else "Invoked target.",
                "center": [120, 45],
            }
        elif op == "cv_wait_transition":
            res = {
                "changed": True,
                "settled": True,
                "onset_ms": 140,
                "total_ms": 340,
                "changed_tiles": 7,
                "window_switched": False,
                "frames_sampled": 12,
            }
        elif op == "set_value":
            res = {
                "used_pattern": True,
                "verified": True,
                "message": "Set value on element via UIA ValuePattern.",
                "center": [105, 35],
            }
        elif op == "toggle":
            res = {"used_pattern": True, "verified": True, "message": "Toggled element.", "center": [105, 35]}
        elif op == "select":
            res = {"used_pattern": True, "verified": True, "message": "Selected element.", "center": [105, 35]}
        elif op == "expand":
            verb = "Expanded" if args.get("expand", True) else "Collapsed"
            res = {"used_pattern": True, "verified": True, "message": f"{verb} element.", "center": [105, 35]}
        elif op == "focus":
            res = {"used_pattern": True, "verified": True, "message": "Focused element.", "center": [105, 35]}
        elif op == "scroll":
            res = {
                "used_pattern": True,
                "verified": True,
                "message": f"Scrolled element {args.get('direction')}.",
                "center": [105, 35],
            }
        elif op == "stop_release_inputs":
            res = {"stopped": True, "cancel_generation": 1, "released_keys": 0, "released_buttons": 0}
        else:
            sys.stdout.write(json.dumps({
                "id": rid, "ok": False, "protocol_version": "1",
                "error": {"code": "unknown_op", "message": "Unsupported op"},
            }) + "\\n")
            sys.stdout.flush()
            continue

        sys.stdout.write(json.dumps({
            "id": rid, "ok": True, "protocol_version": "1", "result": res,
        }) + "\\n")
        sys.stdout.flush()
    """
)


class _ScriptedClient(RustControlClient):
    def __init__(self, script_path: Path, mode: str = "normal", **kw):
        super().__init__(script_path, **kw)
        self._mode = mode

    def _build_cmd(self) -> list[str]:
        return [sys.executable, "-u", str(self.exe_path), self._mode]


@pytest.fixture
def mock_script(tmp_path: Path) -> Path:
    p = tmp_path / "mock_nikki_ctl.py"
    p.write_text(MOCK_SIDECAR, encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def _reset_driver():
    drivers.set_driver(None)
    yield
    drivers.set_driver(None)


def test_windows_always_uses_the_rust_engine(monkeypatch, tmp_path: Path):
    from nikki.agent.drivers import rust_ctl

    monkeypatch.setenv(rust_ctl.PATH_ENV, str(tmp_path / "absent.exe"))
    drv = drivers.make_driver("win32")
    assert isinstance(drv, RustControlDriver) and drv.name == "rust"
    assert drv.available is False
    for platform in ("darwin", "linux"):
        assert drivers.make_driver(platform).name != "rust"


def test_missing_binary_fails_loudly_without_silent_fallback(tmp_path: Path):
    missing = tmp_path / "does_not_exist.exe"
    drv = RustControlDriver(missing)
    assert drv.available is False
    with pytest.raises(AgentError) as exc:
        drv.list_windows()
    assert exc.value.code == "sidecar_missing"


def test_client_startup_multi_requests_and_shutdown(mock_script: Path):
    client = _ScriptedClient(mock_script)
    drv = RustControlDriver(client=client)
    try:
        assert drv.available is True
        pong = drv.ping()
        assert pong["pong"] is True
        assert client.is_running
        assert client.last_startup_ms is not None

        wins = drv.list_windows()
        assert wins["count"] == 1
        assert wins["windows"][0]["process"] == "notepad"

        obs = drv.observe("Notepad")
        assert isinstance(obs, Observation)
        assert obs.hwnd == 1234
        assert obs.elements[0]["is_protected"] is True

        qc = drv.query_controls("Notepad", roles=["btn"], name_hint="Save", limit=5)
        assert qc["count"] == 1

        qf = drv.query_focused()
        assert qf["focused"]["role"] == "edit"

        stopped = drv.stop_release_inputs()
        assert stopped["stopped"] is True
    finally:
        drv.shutdown()
    assert not client.is_running


def test_concurrent_calls_do_not_corrupt_protocol(mock_script: Path):
    client = _ScriptedClient(mock_script)
    results: list[dict] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            for _ in range(5):
                results.append(client.call("ping"))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)
        assert errors == []
        assert len(results) == 20
        assert all(r["pong"] is True for r in results)
    finally:
        client.close()


def test_malformed_response_raises_protocol_error(mock_script: Path):
    client = _ScriptedClient(mock_script, mode="malformed")
    try:
        with pytest.raises(AgentError) as exc:
            client.call("ping", timeout_s=1.0)
        assert exc.value.code == "sidecar_protocol_error"
        assert client.protocol_error_count >= 1
    finally:
        client.close()


def test_bad_protocol_version_raises_protocol_error(mock_script: Path):
    client = _ScriptedClient(mock_script, mode="bad_version")
    try:
        with pytest.raises(AgentError) as exc:
            client.call("ping", timeout_s=1.0)
        assert exc.value.code == "sidecar_protocol_error"
    finally:
        client.close()


def test_unknown_response_id_is_ignored_safely(mock_script: Path):
    client = _ScriptedClient(mock_script, mode="unknown_id")
    try:
        res = client.call("ping", timeout_s=1.0)
        assert res["pong"] is True
        assert client.unknown_id_count == 1
    finally:
        client.close()


def test_crash_propagates_sidecar_crashed(mock_script: Path):
    client = _ScriptedClient(mock_script, mode="crash")
    try:
        with pytest.raises(AgentError) as exc:
            client.call("ping", timeout_s=1.0)
        assert exc.value.code == "sidecar_crashed"
    finally:
        client.close()


def test_timeout_propagates_sidecar_timeout(mock_script: Path):
    client = _ScriptedClient(mock_script, mode="slow")
    try:
        with pytest.raises(AgentError) as exc:
            client.call("observe", {"hwnd": 1}, timeout_s=0.2)
        assert exc.value.code == "sidecar_timeout"
    finally:
        client.close()


def test_structured_error_propagation(mock_script: Path):
    client = _ScriptedClient(mock_script, mode="err")
    try:
        with pytest.raises(AgentError) as exc:
            client.call("observe", {"hwnd": 1})
        assert exc.value.code == "blocked_window"
    finally:
        client.close()


def test_client_rejects_invalid_ops_and_args_before_spawning(mock_script: Path):
    client = _ScriptedClient(mock_script)
    with pytest.raises(AgentError) as exc:
        client.call("shell_exec", {"command": "whoami"})
    assert exc.value.code == "invalid_request"
    assert not client.is_running

    with pytest.raises(AgentError) as exc2:
        client.call("query_controls", {"roles": ["arbitrary"]})
    assert exc2.value.code == "invalid_args"
    assert not client.is_running


def test_list_browser_tabs_valid_errors_and_invalid_args(mock_script: Path):
    client = _ScriptedClient(mock_script)
    drv = RustControlDriver(client=client)
    try:
        res = drv.list_browser_tabs("2468")
        assert res["count"] == 2
        assert len(res["tabs"]) == 2
        assert res["tabs"][0]["title"] == "Docs"
        assert res["tabs"][0]["is_selected"] is True
        assert res["window"]["hwnd"] == 2468
    finally:
        drv.shutdown()

    blocked_client = _ScriptedClient(mock_script, mode="blocked_tabs")
    blocked_drv = RustControlDriver(client=blocked_client)
    try:
        with pytest.raises(AgentError) as exc:
            blocked_drv.list_browser_tabs()
        assert exc.value.code == "blocked_window"
        assert "private" in exc.value.message
    finally:
        blocked_drv.shutdown()

    non_browser_drv = RustControlDriver(client=_ScriptedClient(mock_script, mode="not_a_browser"))
    try:
        with pytest.raises(AgentError) as exc:
            non_browser_drv.list_browser_tabs()
        assert exc.value.code == "not_a_browser"
    finally:
        non_browser_drv.shutdown()

    idle_client = _ScriptedClient(mock_script)
    for bad_args in (
        {"hwnd": -1},
        {"hwnd": True},
        {"hwnd": "2468"},
        {"extra": 1},
    ):
        with pytest.raises(AgentError) as exc:
            idle_client.call("list_browser_tabs", bad_args)
        assert exc.value.code == "invalid_args"
    assert not idle_client.is_running


def test_activate_browser_tab_valid_not_found_and_pre_spawn_validation(mock_script: Path):
    client = _ScriptedClient(mock_script)
    drv = RustControlDriver(client=client)
    try:
        res = drv.activate_browser_tab("2468", "  Inbox  ")
        assert res["activated"] is True
        assert res["tab"]["title"] == "Inbox"
        assert res["tab"]["hwnd"] == 2468
    finally:
        drv.shutdown()

    missing_drv = RustControlDriver(client=_ScriptedClient(mock_script, mode="tab_not_found"))
    try:
        with pytest.raises(AgentError) as exc:
            missing_drv.activate_browser_tab("2468", "Nonexistent")
        assert exc.value.code == "tab_not_found"
    finally:
        missing_drv.shutdown()

    blocked_drv = RustControlDriver(client=_ScriptedClient(mock_script, mode="blocked_tabs"))
    try:
        with pytest.raises(AgentError) as exc:
            blocked_drv.activate_browser_tab("2468", "Docs")
        assert exc.value.code == "blocked_window"
    finally:
        blocked_drv.shutdown()

    # Empty, oversized, control-char, and non-string queries must be rejected BEFORE spawning.
    idle_client = _ScriptedClient(mock_script)
    idle_drv = RustControlDriver(client=idle_client)
    for bad_query in ("", "   ", "a" * (MAX_TAB_QUERY_LEN + 1), "Docs\nNext", "Tab\x00", 123):
        with pytest.raises(AgentError) as exc:
            idle_drv.activate_browser_tab("Chrome", bad_query)  # type: ignore[arg-type]
        assert exc.value.code == "invalid_args"
    assert not idle_client.is_running

    for bad_args in (
        {"hwnd": -1, "query": "Docs"},
        {"hwnd": False, "query": "Docs"},
        {"hwnd": 0, "query": "Docs", "url": "https://example.com"},
    ):
        with pytest.raises(AgentError) as exc:
            idle_client.call("activate_browser_tab", bad_args)
        assert exc.value.code == "invalid_args"
    assert not idle_client.is_running


def test_verify_target_states_and_invalid_rect(mock_script: Path):
    drv = RustControlDriver(client=_ScriptedClient(mock_script))
    try:
        res = drv.verify_target("e1", expected_role="BTN", expected_name=" Save ", expected_rect=[10, 20, 110, 60])
        assert res == {"status": "matched", "center": [120, 45]}
    finally:
        drv.shutdown()

    # Wire normalization drops empty/None optionals and lowercases expected_role.
    assert _validate_args(
        "verify_target",
        {"element_id": "e1", "expected_role": "", "expected_name": "", "expected_rect": None},
    ) == {"element_id": "e1"}
    assert _validate_args(
        "verify_target",
        {"element_id": " e2 ", "expected_role": "Button", "expected_name": " Submit "},
    ) == {"element_id": "e2", "expected_role": "button", "expected_name": "Submit"}

    for mode, expected_status in (
        ("verify_stale", "stale"),
        ("verify_protected", "protected"),
        ("verify_not_cached", "not_cached"),
    ):
        d = RustControlDriver(client=_ScriptedClient(mock_script, mode=mode))
        try:
            r = d.verify_target("e1", expected_role="edit", expected_name="Password")
            assert r["status"] == expected_status
            if expected_status == "protected":
                assert "Password" not in r.get("reason", "")
        finally:
            d.shutdown()

    idle_client = _ScriptedClient(mock_script)
    idle_drv = RustControlDriver(client=idle_client)
    for bad_rect in (
        [1, 2, 3],
        [1, 2, 3, 4, 5],
        [100, 20, 50, 60],   # right < left
        [10, 80, 50, 60],    # bottom < top
        [0, 0, True, 10],    # bool not allowed
        [0, 0, 10.5, 10],    # float not allowed
        [0, 0, 2_147_483_648, 10],  # overflows i32
        "1,2,3,4",
    ):
        with pytest.raises(AgentError) as exc:
            idle_drv.verify_target("e1", expected_rect=bad_rect)
        assert exc.value.code == "invalid_args"

    for bad_args in (
        {"element_id": ""},
        {"element_id": "has space"},
        {"element_id": "x" * 33},
        {"element_id": "e1", "expected_role": "a" * (MAX_EXPECTED_ROLE_LEN + 1)},
        {"element_id": "e1", "expected_role": "bad role!"},
        {"element_id": "e1", "expected_name": "a" * (MAX_EXPECTED_NAME_LEN + 1)},
        {"element_id": "e1", "expected_name": "bad\x07name"},
        {"element_id": "e1", "unknown": 1},
    ):
        with pytest.raises(AgentError) as exc:
            idle_client.call("verify_target", bad_args)
        assert exc.value.code == "invalid_args"
    assert not idle_client.is_running


def test_invoke_control_verified_aborts_and_invalid_args(mock_script: Path):
    drv = RustControlDriver(client=_ScriptedClient(mock_script))
    try:
        res = drv.invoke_control(
            "e1",
            expected_role="btn",
            expected_name="Save",
            expected_rect=[10, 20, 100, 50],
        )
        assert res["used_pattern"] is True
        assert res["center"] == [120, 45]
        assert "verified" in res["message"]

        res_plain = drv.invoke_control("e2")
        assert res_plain["used_pattern"] is True
        assert res_plain["message"] == "Invoked target."
    finally:
        drv.shutdown()

    for mode, expected_code in (
        ("verify_stale", "stale_target"),
        ("verify_protected", "protected_field"),
        ("verify_not_cached", "target_not_cached"),
    ):
        d = RustControlDriver(client=_ScriptedClient(mock_script, mode=mode))
        try:
            with pytest.raises(AgentError) as exc:
                d.invoke_control("e1", expected_role="btn", expected_name="Secret")
            assert exc.value.code == expected_code
            assert "Secret" not in exc.value.message
        finally:
            d.shutdown()

    idle_client = _ScriptedClient(mock_script)
    for bad_args in (
        {},
        {"element_id": ""},
        {"element_id": "e1", "expected_rect": [50, 50, 10, 60]},
        {"element_id": "e1", "extra": True},
    ):
        with pytest.raises(AgentError) as exc:
            idle_client.call("invoke_control", bad_args)
        assert exc.value.code == "invalid_args"
    assert not idle_client.is_running


def test_cv_wait_transition_valid_and_bounds_rejected(mock_script: Path):
    drv = RustControlDriver(client=_ScriptedClient(mock_script))
    try:
        res = drv.cv_wait_transition(timeout_ms=1000, settle_ms=150)
        assert res["changed"] is True
        assert res["settled"] is True
        assert res["onset_ms"] == 140
        assert res["total_ms"] == 340
        assert res["changed_tiles"] == 7
        assert res["window_switched"] is False
        assert res["frames_sampled"] == 12
    finally:
        drv.shutdown()

    idle_client = _ScriptedClient(mock_script)
    idle_drv = RustControlDriver(client=idle_client)
    for bad_timeout in (0, 50, 99, 5001, True, "1500"):
        with pytest.raises(AgentError) as exc:
            idle_drv.cv_wait_transition(timeout_ms=bad_timeout)  # type: ignore[arg-type]
        assert exc.value.code == "invalid_args"
    for bad_settle in (0, 49, 1001, False, 200.5):
        with pytest.raises(AgentError) as exc:
            idle_drv.cv_wait_transition(settle_ms=bad_settle)  # type: ignore[arg-type]
        assert exc.value.code == "invalid_args"
    with pytest.raises(AgentError) as exc:
        idle_client.call("cv_wait_transition", {"timeout_ms": 500, "extra": 1})
    assert exc.value.code == "invalid_args"
    assert not idle_client.is_running


def test_no_foreground_window_error_propagation(mock_script: Path):
    drv = RustControlDriver(client=_ScriptedClient(mock_script, mode="no_foreground"))
    try:
        for fn in (
            lambda: drv.observe(),
            lambda: drv.query_controls(),
            lambda: drv.query_focused(),
            lambda: drv.list_browser_tabs(),
            lambda: drv.activate_browser_tab("", "Docs"),
            lambda: drv.cv_wait_transition(timeout_ms=100, settle_ms=50),
        ):
            with pytest.raises(AgentError) as exc:
                fn()
            assert exc.value.code == "no_foreground_window"
    finally:
        drv.shutdown()


def test_p3r1_type_into_and_set_value_validation_and_secret_safety(mock_script: Path):
    secret = "SUPER_SECRET_TEXT_9988"
    drv = RustControlDriver(client=_ScriptedClient(mock_script, mode="observe_fields"))
    try:
        # Empty field accepts replace=False; response never echoes text.
        res = drv.type_into("1234", "Search", secret, replace=False)
        assert res["used_pattern"] is True
        assert res["verified"] is True
        assert res["element_id"] == "e_empty"
        assert secret not in json.dumps(res)

        # Non-empty field refuses silent overwrite when replace=False.
        with pytest.raises(AgentError) as exc:
            drv.type_into("1234", "Draft", secret, replace=False)
        assert exc.value.code == "value_exists"
        assert secret not in exc.value.message

        # replace=True allows overwriting a filled field.
        res_rep = drv.type_into("1234", "Draft", secret, replace=True)
        assert res_rep["used_pattern"] is True
        assert res_rep["element_id"] == "e_filled"
        assert secret not in json.dumps(res_rep)

        # Protected node aborts without leaking field name or secret value.
        with pytest.raises(AgentError) as exc:
            drv.type_into("1234", "PasswordBox", secret, replace=True)
        assert exc.value.code == "protected_field"
        assert "PasswordBox" not in exc.value.message
        assert secret not in exc.value.message

        # Ambiguous / missing controls fail clearly.
        with pytest.raises(AgentError) as exc:
            drv.type_into("1234", "Notes", "abc")
        assert exc.value.code == "ambiguous_control"
        with pytest.raises(AgentError) as exc:
            drv.type_into("1234", "NoSuchField", "abc")
        assert exc.value.code == "control_not_found"
    finally:
        drv.shutdown()

    # Oversized (> 4000 chars), NUL-containing, and non-string values rejected pre-spawn without leaking value.
    idle_client = _ScriptedClient(mock_script)
    idle_drv = RustControlDriver(client=idle_client)
    oversized = "Z" * (MAX_VALUE_LEN + 1)
    for bad_val in (oversized, f"ok\x00{secret}", 12345):
        with pytest.raises(AgentError) as exc:
            idle_drv.type_into("1234", "Search", bad_val)  # type: ignore[arg-type]
        assert exc.value.code == "invalid_args"
        assert secret not in exc.value.message
        assert oversized[:20] not in exc.value.message
    with pytest.raises(AgentError) as exc:
        idle_client.call("set_value", {"element_id": "e1", "value": "hi", "extra": 1})
    assert exc.value.code == "invalid_args"
    assert not idle_client.is_running


def test_p3r1_pattern_ops_valid_validation_and_honest_errors(mock_script: Path):
    drv = RustControlDriver(client=_ScriptedClient(mock_script))
    try:
        assert drv.toggle_control("e1", expected_role="chk")["verified"] is True
        assert drv.select_control("e1", expected_role="tab")["verified"] is True
        assert drv.expand_control("e1", expand=True)["message"] == "Expanded element."
        assert drv.expand_control("e1", expand=False)["message"] == "Collapsed element."
        assert drv.focus_control("e1")["verified"] is True
        for direction in ("up", "down", "left", "right", " UP "):
            r = drv.scroll_control("e1", direction)
            assert r["used_pattern"] is True and r["verified"] is True
    finally:
        drv.shutdown()

    # Strict pre-spawn validation for expand bool and scroll direction allowlist.
    idle_client = _ScriptedClient(mock_script)
    idle_drv = RustControlDriver(client=idle_client)
    for bad_expand in ("true", 1, 0, None):
        with pytest.raises(AgentError) as exc:
            idle_drv.expand_control("e1", expand=bad_expand)  # type: ignore[arg-type]
        assert exc.value.code == "invalid_args"
    for bad_dir in ("", "diag", "diagonal", "north", 123):
        with pytest.raises(AgentError) as exc:
            idle_drv.scroll_control("e1", bad_dir)  # type: ignore[arg-type]
        assert exc.value.code == "invalid_args"
    assert not idle_client.is_running

    # pattern_unavailable, stale_target, and protected_field must fail honestly on all 6 ops.
    secret = "DO_NOT_ECHO_VALUE"
    for mode, expected_code in (
        ("pattern_unavailable", "pattern_unavailable"),
        ("pattern_stale", "stale_target"),
        ("pattern_protected", "protected_field"),
    ):
        d = RustControlDriver(client=_ScriptedClient(mock_script, mode=mode))
        try:
            calls = [
                lambda: d.client.call("set_value", {"element_id": "e1", "value": secret}),
                lambda: d.toggle_control("e1"),
                lambda: d.select_control("e1"),
                lambda: d.expand_control("e1", expand=True),
                lambda: d.focus_control("e1"),
                lambda: d.scroll_control("e1", "down"),
            ]
            for fn in calls:
                with pytest.raises(AgentError) as exc:
                    fn()
                assert exc.value.code == expected_code
                assert secret not in exc.value.message
        finally:
            d.shutdown()


def test_driver_implements_all_computer_driver_operations(mock_script: Path):
    drv = RustControlDriver(client=_ScriptedClient(mock_script))
    assert isinstance(drv, ComputerDriver)
    assert set(DRIVER_OPERATIONS) <= set(dir(drv))


def test_gateway_still_blocks_rust_driver_without_permission(monkeypatch, mock_script: Path):
    """Ensure RustControlDriver cannot bypass Nikki's Execution Gateway permission check."""
    from nikki.agent import gateway, policy_file
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.schemas import ActionRequest
    from nikki.core import permissions

    client = _ScriptedClient(mock_script)
    drv = RustControlDriver(client=client)
    drivers.set_driver(drv)

    monkeypatch.setattr(permissions, "is_granted", lambda _name: False)

    class _FakeStore:
        def add_event(self, *a, **k):
            return "ev1"

        def finish_event(self, *a, **k):
            pass

    class _FakeHost:
        task_id = "t1"
        adapters = {"windows": WindowsAdapter()}
        store = _FakeStore()
        _cancel = threading.Event()
        _pause = threading.Event()
        _interrupt = threading.Event()

    res = gateway.run_action(
        ActionRequest("list_windows", {}, "model"),
        _FakeHost(),
        policy=policy_file.AgentPolicy(),
        invoke=lambda ad, act: ad.call(act),
        interrupt=RuntimeError,
    )
    assert res.step == gateway.Step.REFUSED
    assert res.code == "permission_denied"
    assert not client.is_running


def test_draw_strokes_validation_and_skip_observe_when_pinned(mock_script: Path):
    from nikki.agent.drivers.rust_ctl import _validate_args

    valid = _validate_args("native_action", {
        "hwnd": 123,
        "pid": 456,
        "action": {"kind": "draw_strokes", "strokes": [{"points": [[10, 20], [30, 40]]}], "restore_cursor": False},
    })
    assert valid["action"]["kind"] == "draw_strokes"
    assert valid["action"]["strokes"] == [{"points": [[10, 20], [30, 40]]}]

    with pytest.raises(AgentError) as exc:
        _validate_args("native_action", {
            "hwnd": 123,
            "pid": 456,
            "action": {"kind": "draw_strokes", "strokes": []},
        })
    assert exc.value.code == "invalid_args"

    with pytest.raises(AgentError) as exc2:
        _validate_args("native_action", {
            "hwnd": 123,
            "pid": 456,
            "action": {"kind": "draw_strokes", "strokes": [{"points": [[10, 20]]}]},
        })
    assert exc2.value.code == "invalid_args"

    # P1.5: pinned _native() skips observe(max_nodes=1)
    ops = []

    class _FakeClient:
        restart_epoch = 1

        def call(self, op, args, **_kw):
            ops.append((op, args))
            return {"strokes_sent": 1, "points_sent": 2, "duration_ms": 5}

    drv = RustControlDriver(client=_FakeClient())
    res = drv.draw_strokes([{"points": [[10, 20], [30, 40]]}], "Paint", expected_hwnd=123, expected_pid=456)
    assert res["strokes_sent"] == 1
    assert [op for op, _ in ops] == ["native_action"]


def _need_live_sidecar():
    if sys.platform != "win32" or not default_sidecar_path().is_file():
        pytest.skip("needs the compiled nikki-ctl and NIKKI_UI_LIVE_TESTS=1")


def test_live_nikki_ctl_read_only_smoke():
    _need_live_sidecar()
    drv = RustControlDriver()
    try:
        pong = drv.ping(timeout_s=2.5)
        assert pong["pong"] is True
        assert pong["protocol_version"] == PROTOCOL_VERSION

        wins = drv.list_windows(limit=20)
        assert "windows" in wins
        assert isinstance(wins["windows"], list)

        # Ensure our own PID is excluded.
        import os
        assert all(w.get("pid") != os.getpid() for w in wins["windows"])

        # Phase 2/3 target verification, invoke, and pattern ops against an uncached ID must fail closed.
        with pytest.raises(AgentError) as exc:
            drv.verify_target("e1")
        assert exc.value.code == "target_not_cached"
        with pytest.raises(AgentError) as exc:
            drv.invoke_control("e1")
        assert exc.value.code == "target_not_cached"

        secret = "LIVE_SECRET_VAL_42"
        for fn in (
            lambda: drv.client.call("set_value", {"element_id": "e1", "value": secret}),
            lambda: drv.toggle_control("e1"),
            lambda: drv.select_control("e1"),
            lambda: drv.expand_control("e1", expand=True),
            lambda: drv.focus_control("e1"),
            lambda: drv.scroll_control("e1", "down"),
        ):
            with pytest.raises(AgentError) as exc:
                fn()
            assert exc.value.code == "target_not_cached"
            assert secret not in exc.value.message

        with pytest.raises(AgentError) as exc:
            drv.scroll_control("e1", "diag")
        assert exc.value.code == "invalid_args"
        with pytest.raises(AgentError) as exc:
            drv.client.call("set_value", {"element_id": "e1", "value": "x" * (MAX_VALUE_LEN + 1)})
        assert exc.value.code == "invalid_args"

        # Bounded read-only browser tab & CV transition probes must succeed or fail cleanly.
        try:
            tabs = drv.list_browser_tabs()
            assert isinstance(tabs.get("tabs"), list)
        except AgentError as exc:
            assert exc.code in ("no_foreground_window", "blocked_window", "not_a_browser", "target_not_found")

        try:
            cv = drv.cv_wait_transition(timeout_ms=100, settle_ms=50)
            assert isinstance(cv.get("changed"), bool)
            assert isinstance(cv.get("settled"), bool)
        except AgentError as exc:
            assert exc.code in ("no_foreground_window", "blocked_window")

        # Client-side bounds rejection before hitting sidecar.
        with pytest.raises(AgentError) as exc:
            drv.cv_wait_transition(timeout_ms=50)
        assert exc.value.code == "invalid_args"

        stopped = drv.stop_release_inputs(timeout_s=1.0)
        assert stopped["stopped"] is True
        assert stopped["released_keys"] == 0
        assert stopped["released_buttons"] == 0
    finally:
        drv.shutdown()
    assert not drv.client.is_running


def test_live_nikki_ctl_rejects_disallowed_ops():
    """Bypass Python validation to verify the compiled binary itself refuses shell_exec/run_steps."""
    _need_live_sidecar()
    import subprocess

    exe = default_sidecar_path()
    requests = "\n".join([
        json.dumps({"id": "r1", "op": "shell_exec", "args": {"command": "whoami"}, "timeout_ms": 1000}),
        json.dumps({"id": "r2", "op": "run_steps", "args": {"steps": []}, "timeout_ms": 1000}),
        json.dumps({"id": "r3", "op": "shutdown", "args": {}, "timeout_ms": 1000}),
    ]) + "\n"
    proc = subprocess.run(
        [str(exe)],
        input=requests,
        text=True,
        capture_output=True,
        timeout=5.0,
        check=False,
    )
    assert proc.returncode == 0
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 3
    assert lines[0]["id"] == "r1" and lines[0]["ok"] is False and lines[0]["error"]["code"] == "unknown_op"
    assert lines[1]["id"] == "r2" and lines[1]["ok"] is False and lines[1]["error"]["code"] == "unknown_op"
    assert lines[2]["id"] == "r3" and lines[2]["ok"] is True
