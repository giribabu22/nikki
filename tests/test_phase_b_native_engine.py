"""Phase B unit & integration tests: Rust element_from_point, check_target, and benchmark smoke."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.agent import apps, window_guard
from nikki.agent.agent_common import AgentError
from nikki.agent.drivers.rust_ctl import RustControlDriver
from nikki.agent.nuace import Pending
from nikki.perception import dpi


def _bare_driver(monkeypatch, *, hwnd: int = 200, pid: int = 100):
    driver = RustControlDriver.__new__(RustControlDriver)
    monkeypatch.setattr(driver, "_resolve_hwnd", lambda window: hwnd, raising=False)
    monkeypatch.setattr(window_guard, "foreground_window", lambda: SimpleNamespace(hwnd=hwnd, pid=pid))
    monkeypatch.setattr(dpi, "native_to_logical", lambda x, y: (x, y))
    return driver


def test_b1_check_target_prefers_rust_element_from_point_and_dedups_points(monkeypatch):
    driver = _bare_driver(monkeypatch)
    seen: list[tuple[str, dict]] = []

    class FakeClient:
        def call(self, op, args):
            seen.append((op, dict(args)))
            return {
                "found": True,
                "hwnd": 200,
                "pid": 100,
                "control_type": "Pane",
                "role": "pane",
                "runtime_id": [42, 7],
                "rect": [0, 0, 500, 400],
                "is_enabled": True,
                "is_protected": False,
            }

    driver._client = FakeClient()
    monkeypatch.setattr(apps, "click_target", lambda *a, **k: pytest.fail("Python click_target must not be called"))

    driver.check_target("Untitled - Paint", 200, ((10, 20), (30, 40), (10, 20), (30, 40)))
    assert seen == [
        ("element_from_point", {"x": 10, "y": 20, "expected_hwnd": 200}),
        ("element_from_point", {"x": 30, "y": 40, "expected_hwnd": 200}),
    ]


def test_b1_check_target_rejects_protected_obstructed_and_stale(monkeypatch):
    driver = _bare_driver(monkeypatch)

    class ProtectedClient:
        def call(self, op, args):
            return {
                "found": True,
                "hwnd": 200,
                "control_type": "Pane",
                "runtime_id": [1],
                "rect": [0, 0, 100, 100],
                "is_protected": True,
            }

    driver._client = ProtectedClient()
    with pytest.raises(Pending, match="protected"):
        driver.check_target("Untitled - Paint", 200, ((5, 5),))

    class NotFoundClient:
        def call(self, op, args):
            return {"found": False}

    driver._client = NotFoundClient()
    with pytest.raises(Pending, match="obstructed"):
        driver.check_target("Untitled - Paint", 200, ((5, 5),))

    class StaleClient:
        def call(self, op, args):
            raise AgentError("stale_target", "wrong window")

    driver._client = StaleClient()
    with pytest.raises(Pending, match="obstructed"):
        driver.check_target("Untitled - Paint", 200, ((5, 5),))


def test_b1_check_target_falls_back_only_when_old_sidecar_lacks_op(monkeypatch):
    driver = _bare_driver(monkeypatch)
    py_calls = []

    class OldSidecar:
        def __init__(self):
            self.n = 0

        def call(self, op, args):
            self.n += 1
            raise AgentError("unknown_op", "unknown op")

    old = OldSidecar()
    driver._client = old

    def py_hit(window, x, y):
        py_calls.append((x, y))
        return {"hwnd": 200, "runtime_id": (1,), "rect": (0, 0, 50, 50), "control_type": "Pane"}

    monkeypatch.setattr(apps, "click_target", py_hit)
    driver.check_target("Untitled - Paint", 200, ((1, 2), (3, 4)))
    assert old.n == 1  # disabled Rust op after first unknown_op response
    assert py_calls == [(1, 2), (3, 4)]


def test_b4_benchmark_script_runs_validation_section():
    from scripts import bench_native_engine

    metrics = bench_native_engine._bench_validation_and_batching(10)
    names = {m["metric"] for m in metrics}
    assert "policy_single_click" in names
    assert "policy_batch_6_steps" in names
    assert "wire_payload_comparison_6_steps" in names


def test_b1_validate_args_element_from_point_bounds():
    from nikki.agent.drivers import rust_ctl

    assert rust_ctl._validate_args("element_from_point", {"x": 10, "y": -20}) == {"x": 10, "y": -20}
    assert rust_ctl._validate_args("element_from_point", {"x": 10, "y": 20, "expected_hwnd": 55}) == {
        "x": 10,
        "y": 20,
        "expected_hwnd": 55,
    }
    with pytest.raises(AgentError):
        rust_ctl._validate_args("element_from_point", {"x": 100_001, "y": 0})
    with pytest.raises(AgentError):
        rust_ctl._validate_args("element_from_point", {"x": 0, "y": 0, "expected_hwnd": -1})
    with pytest.raises(AgentError):
        rust_ctl._validate_args("element_from_point", {"x": 0, "y": 0, "extra": 1})
