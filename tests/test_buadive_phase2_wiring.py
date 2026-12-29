"""End-to-end Phase 2 wiring tests for BUADive/Rust control integration.

Covers the full pipeline through `gateway.run_action()`, `policy.classify()`,
`approvals.ApprovalBroker`, `window_guard`, `UserBrowserAdapter` (`uia` vs
`extension`), `WindowsAdapter` (`rust` vs `python`), and clean importing of
`nikki.automation.command_intents` without `--noconftest`.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Optional

import pytest

from nikki.agent import drivers, gateway, user_browser, window_guard
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.approvals import ApprovalBroker, Outcome
from nikki.agent.browser_session import AgentError
from nikki.agent.drivers.base import Observation
from nikki.agent.gateway import Step
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionRequest, ToolOutcome
from nikki.agent.store import AgentStore
from nikki.agent.user_browser import UserBrowserAdapter
from nikki.agent.verifier import Verifier
from nikki.agent.window_guard import SensitiveStatus


class _Host:
    def __init__(self, tmp_path: Path, adapters: dict[str, Any], ttl_s: float = 120.0) -> None:
        self.store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
        self.broker = ApprovalBroker(self.store, ttl_s=ttl_s)
        self.verifier = Verifier(downloads=tmp_path)
        self.task_id = self.store.create_task("phase2 wiring test", "desktop")
        self.adapters = adapters
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._interrupt = threading.Event()
        self.pending_approval: Optional[str] = None
        self.statuses: list[tuple[Any, str]] = []
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[Any] = []

    def _set(self, status: Any, reason: str = "") -> None:
        self.statuses.append((status, reason))

    def _emit(self, kind: str, **data: Any) -> None:
        self.emitted.append((kind, data))

    def answer(self, yes: bool) -> None:
        def _present(req: Any) -> None:
            self.requests.append(req)
            self.broker.decide(req.approval_id, yes, "dialog")

        self.broker.add_presenter(_present)


class _FakeClient:
    def __init__(self, restart_epoch: int = 1) -> None:
        self.restart_epoch = restart_epoch
        self.is_running = True
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.call_result: dict[str, Any] = {
            "used_pattern": True,
            "verified": True,
            "message": "Set value on element via UIA ValuePattern.",
            "center": [60, 40],
        }

    def call(self, op: str, args: Optional[dict[str, Any]] = None, **kw: Any) -> dict[str, Any]:
        self.calls.append((op, dict(args or {})))
        if isinstance(self.call_result, Exception):
            raise self.call_result
        return dict(self.call_result)


class _FakeRustDriver:
    name = "rust"
    platform = "win32"

    def __init__(self, *, available: bool = True, windows: Optional[list[dict[str, Any]]] = None) -> None:
        self.available = available
        self.client = _FakeClient()
        self.windows = list(windows or [
            {
                "hwnd": 2468,
                "title": "Docs - Google Chrome",
                "process": "chrome",
                "process_name": "chrome.exe",
                "rect": [0, 0, 1280, 720],
            }
        ])
        self.nodes: list[dict[str, Any]] = [
            {
                "id": "e1",
                "role": "btn",
                "name": "Save",
                "rect": [10, 20, 110, 60],
                "is_protected": False,
                "has_value": False,
            },
            {
                "id": "e2",
                "role": "edit",
                "name": "[protected]",
                "rect": [10, 80, 200, 120],
                "is_protected": True,
                "has_value": True,
            },
        ]
        self.tabs_response: dict[str, Any] = {
            "window": self.windows[0],
            "count": 2,
            "tabs": [
                {"title": "Account 4111222233334444 - Bank", "is_selected": True, "hwnd": 2468, "process_name": "chrome.exe"},
                {"title": "Inbox", "is_selected": False, "hwnd": 2468, "process_name": "chrome.exe"},
            ],
        }
        self.activate_calls: list[tuple[str, str]] = []
        self.verify_calls: list[dict[str, Any]] = []
        self.invoke_calls: list[dict[str, Any]] = []
        self.cv_wait_calls: list[tuple[int, int]] = []
        self.verify_result: Any = {"status": "matched", "center": [60, 40]}
        self.invoke_result: Any = {"used_pattern": True, "message": "Invoked Save.", "center": [60, 40]}
        self.cv_wait_result: dict[str, Any] = {
            "changed": True,
            "settled": True,
            "onset_ms": 120,
            "total_ms": 300,
            "changed_tiles": 5,
            "window_switched": False,
            "frames_sampled": 9,
        }
        self.on_verify_side_effect: Optional[Any] = None

    def list_windows(self, limit: int = 50) -> dict[str, Any]:
        return {"count": len(self.windows), "windows": list(self.windows)}

    def observe(self, window: str = "", screenshot: bool = False) -> Observation:
        win = self.windows[0]
        raw = {
            "window": win,
            "window_title": win["title"],
            "hwnd": win["hwnd"],
            "elements": list(self.nodes),
            "nodes": list(self.nodes),
            "summary": f"Window: {win['title']}",
        }
        return Observation(
            window=win["title"],
            hwnd=win["hwnd"],
            summary=raw["summary"],
            elements=tuple(self.nodes),
            screenshot_b64="",
            taken_at=0.0,
            raw=raw,
        )

    def list_browser_tabs(self, window: str = "") -> dict[str, Any]:
        if not self.available:
            raise AgentError("sidecar_missing", "Rust sidecar executable not found.")
        return self.tabs_response

    def activate_browser_tab(self, window: str, query: str) -> dict[str, Any]:
        if not self.available:
            raise AgentError("sidecar_missing", "Rust sidecar executable not found.")
        self.activate_calls.append((window, query))
        return {
            "activated": True,
            "tab": {"title": query, "is_selected": True, "hwnd": 2468, "process_name": "chrome.exe"},
        }

    def verify_target(
        self,
        element_id: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        self.verify_calls.append({
            "element_id": element_id,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        })
        if self.on_verify_side_effect is not None:
            self.on_verify_side_effect()
        if isinstance(self.verify_result, Exception):
            raise self.verify_result
        return dict(self.verify_result)

    def invoke_control(
        self,
        element_id: str,
        expected_role: str = "",
        expected_name: str = "",
        expected_rect: Optional[Any] = None,
    ) -> dict[str, Any]:
        self.invoke_calls.append({
            "element_id": element_id,
            "expected_role": expected_role,
            "expected_name": expected_name,
            "expected_rect": expected_rect,
        })
        if isinstance(self.invoke_result, Exception):
            raise self.invoke_result
        return dict(self.invoke_result)

    def cv_wait_transition(self, timeout_ms: int = 1500, settle_ms: int = 200) -> dict[str, Any]:
        self.cv_wait_calls.append((timeout_ms, settle_ms))
        return dict(self.cv_wait_result)


class _FakePythonDriver:
    name = "windows"
    platform = "win32"
    available = True

    def __init__(self) -> None:
        self.wait_calls: list[tuple[str, Any]] = []

    def wait(self, window: str, timeout_s: float = 10.0) -> dict[str, Any]:
        self.wait_calls.append((window, timeout_s))
        return {"window": window, "ready": True}


class _FakeExtLink:
    status = "connected"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, tool: str, args: dict[str, Any], timeout_s: float = 150.0) -> dict[str, Any]:
        self.calls.append((tool, dict(args)))
        return {"ok": True, "for_model": "Page URL: https://example.com\n- tab 0: Example [current]"}

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _grant_perms_and_reset_driver(monkeypatch):
    from nikki.core import permissions

    granted = {
        **permissions.DEFAULT_PERMISSIONS,
        "browser_agent": True,
        "browser_tabs": True,
        "win_control": True,
        "screen_inspection": True,
    }
    monkeypatch.setattr(permissions, "_cache", granted)
    drivers.set_driver(None)
    yield
    drivers.set_driver(None)


def _run(host: _Host, tool: str, args: dict[str, Any], *, preflight=None, policy=None, **kw):
    return gateway.run_action(
        ActionRequest(tool, args, "model"),
        host,
        policy=policy or AgentPolicy(),
        invoke=lambda ad, act: ad.call(act),
        interrupt=RuntimeError,
        preflight=preflight,
        **kw,
    )


def test_command_intents_imports_cleanly_without_syntax_error():
    import importlib

    mod = importlib.import_module("nikki.automation.command_intents")
    assert mod is not None


def test_window_guard_backwards_compat_and_block_private():
    for win in (
        {"title": "New Tab - Google Chrome (Incognito)", "process": "chrome"},
        {"title": "InPrivate - Microsoft Edge", "process": "msedge"},
        {"title": "Private Browsing - Mozilla Firefox", "process": "firefox"},
        {"title": "Private Window - Brave", "process": "brave"},
        {"title": "Home - Tor Browser", "process": "tor"},
    ):
        default_status = window_guard.classify_window(win)
        assert default_status.sensitive is True
        assert default_status.category == "private_browsing"
        assert default_status.blocked is False

        strict_status = window_guard.classify_window(win, block_private=True)
        assert strict_status.blocked is True
        assert window_guard.is_uia_browser_blocked(win).blocked is True

    # Browser-only "(private)" / "- private" markers must block browsers, not Notepad.
    assert window_guard.is_uia_browser_blocked({"title": "Docs - Private", "process": "chrome"}).blocked is True
    assert window_guard.is_uia_browser_blocked({"title": "notes - private", "process": "notepad"}).blocked is False

    # Password managers and system/admin windows stay hard-blocked in both modes.
    for win in (
        {"title": "Bitwarden Vault", "process": "bitwarden"},
        {"title": "Task Manager", "process": "taskmgr"},
    ):
        assert window_guard.classify_window(win).blocked is True
        assert window_guard.is_uia_browser_blocked(win).blocked is True


def test_uia_mybrowser_tabs_list_requires_approval_and_masks_titles(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("NIKKI_USER_BROWSER", "uia")
    drv = _FakeRustDriver()
    drivers.set_driver(drv)
    adapter = UserBrowserAdapter(driver=drv)

    # Rejected approval must never execute driver.list_browser_tabs and remembers rejection.
    host_no = _Host(tmp_path / "no", {"user_browser": adapter})
    host_no.answer(False)
    res_no = _run(
        host_no,
        "mybrowser_tabs",
        {"action": "list", "window": "Docs"},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res_no.step == Step.REJECTED
    assert len(host_no.requests) == 1
    res_retry = _run(
        host_no,
        "mybrowser_tabs",
        {"action": "list", "window": "Docs"},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res_retry.step == Step.ALREADY_REJECTED

    # Approved call in a fresh task executes via Rust driver and masks digits in tab title.
    host_yes = _Host(tmp_path / "yes", {"user_browser": adapter})
    host_yes.answer(True)
    res_yes = _run(
        host_yes,
        "mybrowser_tabs",
        {"action": "list", "window": "Docs"},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res_yes.step == Step.EXECUTED
    assert res_yes.outcome is not None and res_yes.outcome.ok is True
    tabs = res_yes.outcome.data["tabs"]
    assert "4111222233334444" not in tabs[0]["title"]
    assert "4111222233334444" not in res_yes.outcome.for_model
    assert tabs[1]["title"] == "Inbox"


def test_uia_mybrowser_tabs_blocks_private_and_password_manager_windows(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("NIKKI_USER_BROWSER", "uia")
    drv = _FakeRustDriver(windows=[
        {"hwnd": 111, "title": "Docs - Google Chrome (Incognito)", "process": "chrome", "process_name": "chrome.exe"},
        {"hwnd": 222, "title": "Bitwarden", "process": "bitwarden", "process_name": "bitwarden.exe"},
        {"hwnd": 333, "title": "Tor Browser", "process": "tor", "process_name": "tor.exe"},
    ])
    drivers.set_driver(drv)
    adapter = UserBrowserAdapter(driver=drv)
    host = _Host(tmp_path, {"user_browser": adapter})
    host.answer(True)

    # Foreground private window hard-blocked even if preflight returned blocked=False.
    res_fg = _run(
        host,
        "mybrowser_tabs",
        {"action": "list"},
        preflight=lambda: SensitiveStatus(sensitive=True, category="private_browsing", app="Chrome", reason="Incognito", blocked=False),
    )
    assert res_fg.step == Step.BLOCKED
    assert res_fg.code == "sensitive_window"

    # Background/unfocused target windows blocked by gateway target inspection and adapter guard.
    for target in ("111", "Incognito", "Bitwarden", "Tor Browser"):
        monkeypatch.setattr(
            window_guard.win32_windows,
            "list_windows",
            lambda include_minimized=True: [],
        )
        res = _run(
            host,
            "mybrowser_tabs",
            {"action": "list", "window": target},
            preflight=lambda: SensitiveStatus(sensitive=False),
        )
        if res.step == Step.EXECUTED:
            assert res.outcome is not None and res.outcome.ok is False
            assert res.outcome.error == "blocked_window"
        else:
            assert res.step == Step.BLOCKED
            assert res.code == "sensitive_window"


def test_uia_mybrowser_tabs_select_approval_masking_and_validation(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("NIKKI_USER_BROWSER", "uia")
    drv = _FakeRustDriver()
    drivers.set_driver(drv)
    adapter = UserBrowserAdapter(driver=drv)
    host = _Host(tmp_path, {"user_browser": adapter})
    host.answer(True)

    res = _run(
        host,
        "mybrowser_tabs",
        {"action": "select", "window": "Docs", "query": "Order 9876543210"},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res.step == Step.EXECUTED
    assert res.outcome is not None and res.outcome.ok is True
    assert drv.activate_calls == [("Docs", "Order 9876543210")]
    # Approval details mask long digit sequences in tab query.
    req = host.requests[-1]
    assert "9876543210" not in str(req.details)
    assert "9876543210" not in res.outcome.for_model

    # Empty, oversized, and control-char queries refused by policy & adapter before calling driver.
    for bad_query in ("", "   ", "x" * 121, "Inbox\nEvil", "Tab\x00"):
        r_gw = _run(
            host,
            "mybrowser_tabs",
            {"action": "select", "window": "Docs", "query": bad_query},
            preflight=lambda: SensitiveStatus(sensitive=False),
        )
        assert r_gw.step == Step.REFUSED
        assert r_gw.code == "invalid_args"

        r_ad = adapter.call(gateway.AgentAction("user_browser", "mybrowser_tabs", {"action": "select", "query": bad_query}))
        assert r_ad.ok is False
        assert r_ad.error == "invalid_args"
    assert len(drv.activate_calls) == 1


def test_uia_unsupported_dom_tools_and_tab_actions_refuse_without_extension_fallback(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("NIKKI_USER_BROWSER", "uia")
    drv = _FakeRustDriver()
    drivers.set_driver(drv)
    adapter = UserBrowserAdapter(driver=drv)
    assert adapter._link is None
    host = _Host(tmp_path, {"user_browser": adapter})

    for tool, args in (
        ("mybrowser_snapshot", {}),
        ("mybrowser_click", {"ref": "e1"}),
        ("mybrowser_type", {"ref": "e1", "text": "hello"}),
        ("mybrowser_navigate", {"url": "https://example.com"}),
        ("mybrowser_tabs", {"action": "new", "url": "https://example.com"}),
        ("mybrowser_tabs", {"action": "close", "index": 0}),
    ):
        res_gw = _run(host, tool, args, preflight=lambda: SensitiveStatus(sensitive=False))
        if tool in user_browser.ELEMENT_TOOLS:
            # Gateway runs element inspection before policy classification; inspect fails closed.
            assert res_gw.step == Step.ELEMENT_MISSING
            assert res_gw.inspected is not None and res_gw.inspected.error == "not_supported"
        else:
            assert res_gw.step == Step.REFUSED
            assert res_gw.code == "not_supported"

        out = adapter.call(gateway.AgentAction("user_browser", tool, args))
        assert out.ok is False
        assert out.error == "not_supported"
    assert adapter._link is None


def test_extension_mode_unaffected_by_uia_wiring(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("NIKKI_USER_BROWSER", "extension")
    assert user_browser.mode() == "extension"
    assert user_browser.enabled() is True
    assert user_browser.uia_enabled() is False

    ext_link = _FakeExtLink()
    adapter = UserBrowserAdapter(link=ext_link)
    host = _Host(tmp_path, {"user_browser": adapter})
    host.answer(True)

    res = _run(host, "mybrowser_tabs", {"action": "list"})
    assert res.step == Step.EXECUTED
    assert ext_link.calls == [("browser_tabs", {"action": "list"})]


def test_uia_mode_fails_loudly_when_sidecar_missing_or_python_backend(monkeypatch):
    monkeypatch.setenv("NIKKI_USER_BROWSER", "uia")

    missing_drv = _FakeRustDriver(available=False)
    ad_missing = UserBrowserAdapter(driver=missing_drv)
    out_missing = ad_missing.call(gateway.AgentAction("user_browser", "mybrowser_tabs", {"action": "list"}))
    assert out_missing.ok is False
    assert out_missing.error == "sidecar_missing"

    py_drv = _FakePythonDriver()
    ad_py = UserBrowserAdapter(driver=py_drv)
    out_py = ad_py.call(gateway.AgentAction("user_browser", "mybrowser_tabs", {"action": "list"}))
    assert out_py.ok is False
    assert out_py.error == "not_supported"


def test_gateway_app_click_toctou_verify_control_target_outcomes(monkeypatch, tmp_path: Path):
    drv = _FakeRustDriver()
    drivers.set_driver(drv)
    adapter = WindowsAdapter()
    snap = adapter.snapshot("Docs")
    assert snap.ok is True
    assert len(adapter._observed_elements) == 2

    # 1. matched -> invokes Rust invoke_control with expected_role/name/rect.
    host = _Host(tmp_path, {"windows": adapter})
    host.answer(True)
    order: list[str] = []
    orig_consume = host.broker.consume

    def _spy_consume(*args, **kwargs):
        order.append("consume")
        return orig_consume(*args, **kwargs)

    drv.on_verify_side_effect = lambda: order.append("verify")
    monkeypatch.setattr(host.broker, "consume", _spy_consume)

    res_ok = _run(
        host,
        "app_click",
        {"window": "Docs", "control": "Save"},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res_ok.step == Step.EXECUTED
    assert order == ["verify", "consume"]
    assert drv.invoke_calls == [{
        "element_id": "e1",
        "expected_role": "btn",
        "expected_name": "Save",
        "expected_rect": [10, 20, 110, 60],
    }]

    # 2. stale / not_cached -> voids approval as Outcome.CHANGED, never invokes.
    for v_status in ("stale", "not_cached"):
        drv.verify_result = {"status": v_status, "reason": "Bounds shifted."}
        drv.invoke_calls.clear()
        res_ch = _run(
            host,
            "app_click",
            {"window": "Docs", "control": "Save"},
            preflight=lambda: SensitiveStatus(sensitive=False),
        )
        assert res_ch.step == Step.CHANGED
        assert res_ch.code == Outcome.CHANGED.value
        assert drv.invoke_calls == []

    # 3. protected -> voids approval as Outcome.REVOKED without leaking field name.
    drv.verify_result = {"status": "protected", "reason": "SuperSecretPasswordBox"}
    drv.invoke_calls.clear()
    res_prot = _run(
        host,
        "app_click",
        {"window": "Docs", "control": "Save"},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res_prot.step == Step.BLOCKED
    assert res_prot.code == Outcome.REVOKED.value
    assert "SuperSecretPasswordBox" not in res_prot.reason
    assert drv.invoke_calls == []


def test_app_wait_routes_cv_wait_transition_with_clamping_and_preserves_python_driver(monkeypatch, tmp_path: Path):
    rust_drv = _FakeRustDriver()
    drivers.set_driver(rust_drv)
    adapter = WindowsAdapter()

    out_clamp_low = adapter.call(gateway.AgentAction("windows", "app_wait", {"window": "Docs", "timeout_ms": 10, "settle_ms": 5}))
    assert out_clamp_low.ok is True
    assert rust_drv.cv_wait_calls[-1] == (100, 50)

    out_clamp_high = adapter.call(gateway.AgentAction("windows", "app_wait", {"window": "Docs", "timeout_ms": 99999, "settle_ms": 9999}))
    assert out_clamp_high.ok is True
    assert rust_drv.cv_wait_calls[-1] == (5000, 1000)

    rust_drv.cv_wait_result = {"changed": False, "settled": False, "total_ms": 100, "frames_sampled": 3}
    out_timeout = adapter.call(gateway.AgentAction("windows", "app_wait", {"window": "Docs", "timeout_ms": 200, "settle_ms": 100}))
    assert out_timeout.ok is False
    assert out_timeout.error == "window_timeout"

    # Python backend remains untouched.
    py_drv = _FakePythonDriver()
    drivers.set_driver(py_drv)
    out_py = adapter.call(gateway.AgentAction("windows", "app_wait", {"window": "Docs", "timeout_s": 3}))
    assert out_py.ok is True
    assert py_drv.wait_calls == [("Docs", 3)]


def test_sidecar_restart_and_crash_clear_observed_cache():
    drv = _FakeRustDriver()
    drivers.set_driver(drv)
    adapter = WindowsAdapter()

    assert adapter.snapshot("Docs").ok is True
    assert adapter._observed_hwnd == 2468
    assert len(adapter._observed_elements) == 2

    # Increment restart_epoch -> cache must clear on next verify_control_target and fail closed.
    drv.client.restart_epoch = 2
    res = adapter.verify_control_target(gateway.AgentAction("windows", "app_click", {"window": "Docs", "control": "Save"}))
    assert res == {"status": "not_cached"}
    assert adapter._observed_hwnd is None
    assert adapter._observed_elements == ()

    # Re-populate cache, then trigger sidecar_crashed during verify_target.
    assert adapter.snapshot("Docs").ok is True
    assert len(adapter._observed_elements) == 2
    drv.verify_result = AgentError("sidecar_crashed", "exited")
    res_crash = adapter.verify_control_target(gateway.AgentAction("windows", "app_click", {"window": "Docs", "control": "Save"}))
    assert res_crash["status"] == "stale"
    assert adapter._observed_hwnd is None
    assert adapter._observed_elements == ()


def test_gateway_app_type_rust_enforces_permissions_approvals_and_secret_safety(monkeypatch, tmp_path: Path):
    from nikki.core import permissions

    drv = _FakeRustDriver()
    drv.nodes = [
        {
            "id": "e_empty",
            "role": "edit",
            "name": "Search",
            "rect": [10, 20, 200, 50],
            "is_protected": False,
            "has_value": False,
        },
        {
            "id": "e_filled",
            "role": "edit",
            "name": "Draft",
            "rect": [10, 60, 200, 90],
            "is_protected": False,
            "has_value": True,
        },
        {
            "id": "e_secret",
            "role": "edit",
            "name": "PasswordBox",
            "rect": [10, 100, 200, 130],
            "is_protected": True,
            "has_value": False,
        },
    ]
    drivers.set_driver(drv)
    adapter = WindowsAdapter()
    assert adapter.snapshot("Docs").ok is True

    secret = "TOP_SECRET_INPUT_7744"

    # 1. Permission denied -> gateway blocks before touching sidecar.
    monkeypatch.setattr(
        permissions,
        "_cache",
        {**permissions.DEFAULT_PERMISSIONS, "win_control": False},
    )
    host_perm = _Host(tmp_path / "perm", {"windows": adapter})
    res_perm = _run(
        host_perm,
        "app_type",
        {"window": "Docs", "control": "Search", "text": secret},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res_perm.step == Step.REFUSED
    assert res_perm.code == "permission_denied"
    assert drv.client.calls == []

    # 2. Re-enable permission; rejected approval -> sidecar never invoked.
    monkeypatch.setattr(
        permissions,
        "_cache",
        {**permissions.DEFAULT_PERMISSIONS, "win_control": True},
    )
    host_no = _Host(tmp_path / "no", {"windows": adapter})
    host_no.answer(False)
    res_no = _run(
        host_no,
        "app_type",
        {"window": "Docs", "control": "Search", "text": secret},
        preflight=lambda: SensitiveStatus(sensitive=False),
    )
    assert res_no.step in (Step.REJECTED, Step.REFUSED)
    assert drv.client.calls == []

    # 3. Direct adapter cached checks: protected_field, value_exists, replace=True, zero secret echo.
    out_prot = adapter.call(gateway.AgentAction(
        "windows", "app_type", {"window": "Docs", "control": "PasswordBox", "text": secret, "replace": True},
    ))
    assert out_prot.ok is False
    assert out_prot.error == "protected_field"
    assert "PasswordBox" not in out_prot.for_model
    assert secret not in out_prot.for_model
    assert drv.client.calls == []

    out_exists = adapter.call(gateway.AgentAction(
        "windows", "app_type", {"window": "Docs", "control": "Draft", "text": secret, "replace": False},
    ))
    assert out_exists.ok is False
    assert out_exists.error == "value_exists"
    assert secret not in out_exists.for_model
    assert drv.client.calls == []

    out_ok = adapter.call(gateway.AgentAction(
        "windows", "app_type", {"window": "Docs", "control": "Draft", "text": secret, "replace": True},
    ))
    assert out_ok.ok is True
    assert secret not in out_ok.for_model
    assert secret not in str(out_ok.data)
    assert len(drv.client.calls) == 1
    assert drv.client.calls[0][0] == "set_value"
    assert drv.client.calls[0][1]["element_id"] == "e_filled"
    assert drv.client.calls[0][1]["expected_role"] == "edit"
    assert drv.client.calls[0][1]["expected_name"] == "Draft"
    assert drv.client.calls[0][1]["expected_rect"] == [10, 60, 200, 90]

