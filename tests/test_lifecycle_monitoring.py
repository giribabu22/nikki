from __future__ import annotations

import json
import sys
from collections.abc import Mapping

import pytest
from fastapi.testclient import TestClient
from PySide6.QtWidgets import QApplication

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.store import AgentStore
from nikki.api import create_app
from nikki.core import audit as audit_mod
from nikki.core.lifecycle import Lifecycle, State, health_summary, lifecycle, summarize_snapshot
from nikki.ui import ui_hub_runtime as rt


def _qt_app():
    return QApplication.instance() or QApplication([])


def _make_client(tmp_path, *, health_getter=None, lifecycle_getter=None):
    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = audit_mod.AuditLog(store.database, key=b"k" * 32)
    broker = ApprovalBroker(store)
    app = create_app(
        token="test-token",
        store_getter=lambda: store,
        runner_getter=lambda: None,
        broker_getter=lambda: broker,
        audit_getter=lambda: audit,
        control=object(),
        health_getter=health_getter,
        lifecycle_getter=lifecycle_getter,
    )
    return TestClient(app), store


# --- Shared lifecycle summary helper ---


def test_summary_fresh_lifecycle():
    fresh = Lifecycle()
    summary = health_summary(fresh.snapshot)
    assert summary == {
        "available": True,
        "overall": "not_initialized",
        "counts": {"total": 0, "running": 0, "degraded": 0, "failed": 0},
        "degraded": [],
        "failed": [],
    }


def test_summary_running_degraded_failed_without_leaking_text():
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    lc.set("worker", State.RUNNING, correlation="USER_PROMPT_SECRET")
    lc.set("local_model", State.DEGRADED, error=RuntimeError("API_KEY_SECRET"))
    lc.set("agent_browser", State.FAILED, error=ValueError("PASSWORD_SECRET"))
    lc.set("browser", State.BUSY)

    summary = health_summary(lc.snapshot)
    serialized = json.dumps(summary)
    assert summary["available"] is True
    assert summary["overall"] == "degraded"
    assert summary["counts"] == {"total": 5, "running": 3, "degraded": 1, "failed": 1}
    assert summary["degraded"] == ["local_model"]
    assert summary["failed"] == ["agent_browser"]
    for forbidden in ("events", "correlation", "USER_PROMPT_SECRET", "API_KEY_SECRET", "PASSWORD_SECRET", "ValueError"):
        assert forbidden not in serialized


def test_summary_sanitizes_unsafe_ids_and_overall_while_keeping_counts():
    raw = {
        "overall": "SECRET_OVERALL_MESSAGE",
        "components": {"worker": object(), "bad id": object(), "ok_comp": object()},
        "running": ("worker",),
        "degraded": ("local_model", "SECRET user text\nline2"),
        "failed": ("agent_browser", "token=abc123", {"nested": "dict"}),
    }
    summary = summarize_snapshot(raw)
    serialized = json.dumps(summary)
    assert summary["available"] is True
    assert summary["overall"] == "unknown"
    assert summary["counts"] == {"total": 3, "running": 1, "degraded": 2, "failed": 3}
    assert summary["degraded"] == ["local_model"]
    assert summary["failed"] == ["agent_browser"]
    for forbidden in ("SECRET", "line2", "token=abc123", "nested"):
        assert forbidden not in serialized


@pytest.mark.parametrize("bad_snapshot", [None, {}, [], "not-a-dict", 42, {"unrelated": True}])
def test_summary_handles_missing_or_malformed_data(bad_snapshot):
    summary = summarize_snapshot(bad_snapshot)
    assert summary == {
        "available": False,
        "overall": "unknown",
        "counts": {"total": 0, "running": 0, "degraded": 0, "failed": 0},
        "degraded": [],
        "failed": [],
    }


def test_summary_handles_string_instead_of_sequence_for_lists():
    summary = summarize_snapshot({"overall": State.RUNNING, "failed": "worker", "degraded": "model"})
    assert summary["available"] is True
    assert summary["overall"] == "running"
    assert summary["failed"] == []
    assert summary["degraded"] == []
    assert summary["counts"]["failed"] == 0
    assert summary["counts"]["degraded"] == 0


def test_summary_upgrades_running_to_degraded_when_partial_snapshot_has_failure():
    summary = summarize_snapshot({"overall": State.RUNNING, "failed": ("worker", "worker")})
    assert summary["available"] is True
    assert summary["overall"] == "degraded"
    assert summary["failed"] == ["worker"]
    assert summary["counts"]["failed"] == 1


def test_summary_handles_getter_and_mapping_runtime_errors():
    def boom():
        raise RuntimeError("PRIVATE_BOOM")

    class BrokenMapping(Mapping):
        def __getitem__(self, key):
            raise RuntimeError("PRIVATE_GETITEM")

        def __iter__(self):
            return iter(("overall",))

        def __len__(self):
            return 1

    for getter in (boom, BrokenMapping):
        res = health_summary(getter)
        assert res["available"] is False
        assert res["overall"] == "unknown"
        assert "PRIVATE" not in json.dumps(res)


# --- /v1/health endpoint integration ---


def test_health_endpoint_default_includes_runtime_and_lifecycle(tmp_path, monkeypatch):
    import nikki.ai.smol_brain as smol_brain

    monkeypatch.setattr(smol_brain, "runtime_summary", lambda: {"chat": "tiny", "ram_gb": 16})
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    lc.set("scheduler", State.RUNNING)
    monkeypatch.setattr(lifecycle, "snapshot", lc.snapshot)

    client, store = _make_client(tmp_path)
    try:
        assert client.get("/v1/health").status_code == 401
        r = client.get("/v1/health", headers={"Authorization": "Bearer test-token"})
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["runtime"] == {"chat": "tiny", "ram_gb": 16}
        assert data["lifecycle"] == {
            "available": True,
            "overall": "running",
            "counts": {"total": 2, "running": 2, "degraded": 0, "failed": 0},
            "degraded": [],
            "failed": [],
        }
    finally:
        store.close()


def test_health_endpoint_preserves_custom_health_getter_fields(tmp_path):
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    lc.set("worker", State.FAILED, error=RuntimeError("SECRET_ERR"))

    client, store = _make_client(
        tmp_path,
        health_getter=lambda: {"ok": True, "runtime": {"ram_gb": 8}, "custom_flag": "yes"},
        lifecycle_getter=lc.snapshot,
    )
    try:
        r = client.get("/v1/health", headers={"Authorization": "Bearer test-token"})
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["runtime"] == {"ram_gb": 8}
        assert data["custom_flag"] == "yes"
        assert data["lifecycle"]["overall"] == "degraded"
        assert data["lifecycle"]["failed"] == ["worker"]
        assert "SECRET_ERR" not in r.text
    finally:
        store.close()


def test_health_endpoint_does_not_override_explicit_lifecycle_field(tmp_path):
    explicit = {"available": True, "overall": "paused"}
    client, store = _make_client(
        tmp_path,
        health_getter=lambda: {"ok": True, "lifecycle": explicit},
        lifecycle_getter=lambda: (_ for _ in ()).throw(AssertionError("should not be called")),
    )
    try:
        r = client.get("/v1/health", headers={"Authorization": "Bearer test-token"})
        assert r.status_code == 200
        assert r.json()["lifecycle"] == explicit
    finally:
        store.close()


def test_health_endpoint_handles_runtime_error_and_unavailable_data(tmp_path):
    def fail_snap():
        raise RuntimeError("SECRET_RUNTIME_CRASH")

    client, store = _make_client(
        tmp_path,
        health_getter=lambda: {"ok": True, "runtime": {"ram_gb": 8}},
        lifecycle_getter=fail_snap,
    )
    try:
        r = client.get("/v1/health", headers={"Authorization": "Bearer test-token"})
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["lifecycle"]["available"] is False
        assert data["lifecycle"]["overall"] == "unknown"
        assert "SECRET_RUNTIME_CRASH" not in r.text
    finally:
        store.close()


def test_health_endpoint_survives_missing_lifecycle_module(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "nikki.core.lifecycle", None)
    client, store = _make_client(
        tmp_path,
        health_getter=lambda: {"ok": True, "mode": "smoke"},
    )
    try:
        r = client.get("/v1/health", headers={"Authorization": "Bearer test-token"})
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["mode"] == "smoke"
        assert data["lifecycle"]["available"] is False
        assert data["lifecycle"]["overall"] == "unknown"
    finally:
        store.close()


# --- UI Hub RuntimeSection integration ---


def _make_section(lifecycle_fn):
    _qt_app()
    sec = rt.RuntimeSection(
        summary=lambda: {"chat": "tiny", "ram_gb": 8},
        servers=lambda: {"windows_automation": "idle"},
        save_env=lambda _k, _v: None,
        repick=lambda: None,
        lifecycle=lifecycle_fn,
        background=False,
    )
    return sec


def test_runtime_section_renders_healthy_state():
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    lc.set("scheduler", State.RUNNING)
    sec = _make_section(lc.snapshot)
    try:
        assert sec.health_row.sub.text() == "Running · 2 of 2 active"
        assert sec._health_tone == "green"
    finally:
        sec._timer.stop()
        sec.deleteLater()


def test_runtime_section_renders_degraded_and_failed_without_leaking_text():
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    lc.set("local_model", State.DEGRADED, error=RuntimeError("SECRET_LOCAL"))
    sec = _make_section(lc.snapshot)
    try:
        assert "Degraded: local_model" in sec.health_row.sub.text()
        assert "SECRET_LOCAL" not in sec.health_row.sub.text()
        assert sec._health_tone == "orange"

        lc.set("worker", State.FAILED, error=RuntimeError("SECRET_WORKER"))
        sec.refresh()
        text = sec.health_row.sub.text()
        assert "Failed: worker" in text
        assert "Degraded: local_model" in text
        assert "SECRET_WORKER" not in text
        assert sec._health_tone == "red"
    finally:
        sec._timer.stop()
        sec.deleteLater()


def test_runtime_section_caps_display_and_hides_unsafe_ids():
    raw = {
        "overall": State.DEGRADED,
        "components": {f"c{i}": object() for i in range(8)},
        "running": (),
        "degraded": (),
        "failed": ("c1", "c2", "c3", "c4", "c5", "c6", "PRIVATE secret text"),
    }
    sec = _make_section(lambda: raw)
    try:
        text = sec.health_row.sub.text()
        assert "(+2 more)" in text
        assert "PRIVATE secret text" not in text
        assert sec._health_tone == "red"
    finally:
        sec._timer.stop()
        sec.deleteLater()


def test_runtime_section_handles_unavailable_and_error_lifecycle():
    for getter in (lambda: None, lambda: {}, lambda: (_ for _ in ()).throw(RuntimeError("SECRET_UI_ERR"))):
        sec = _make_section(getter)
        try:
            assert sec.health_row.sub.text() == "Health status unavailable"
            assert "SECRET_UI_ERR" not in sec.health_row.sub.text()
            assert sec._health_tone == "grey"
        finally:
            sec._timer.stop()
            sec.deleteLater()


def test_runtime_section_survives_missing_lifecycle_module(monkeypatch):
    monkeypatch.setitem(sys.modules, "nikki.core.lifecycle", None)
    sec = _make_section(lambda: {"overall": State.RUNNING})
    try:
        assert sec.health_row.sub.text() == "Health status unavailable"
        assert sec._health_tone == "grey"
    finally:
        sec._timer.stop()
        sec.deleteLater()


def test_runtime_section_default_lifecycle_and_legacy_show_info(monkeypatch):
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    monkeypatch.setattr(lifecycle, "snapshot", lc.snapshot)

    _qt_app()
    sec = rt.RuntimeSection(
        summary=lambda: {"chat": "tiny", "ram_gb": 8},
        servers=dict,
        background=False,
    )
    try:
        assert sec.health_row.sub.text() == "Running · 1 of 1 active"
        # Legacy 2-argument call stays compatible and preserves health row.
        sec.show_info({"chat": "tiny", "ram_gb": 8}, {})
        assert sec.health_row.sub.text() == "Running · 1 of 1 active"
    finally:
        sec._timer.stop()
        sec.deleteLater()


def test_health_line_no_safe_ids_reports_count_only():
    summary = summarize_snapshot({"overall": State.RUNNING, "failed": ("bad secret id",)})
    assert rt.health_line(summary) == "Failed: 1 component"
    assert rt.health_tone(summary) == "red"
    assert rt.health_line({}) == "Health status unavailable"
    assert rt.health_tone({}) == "grey"
