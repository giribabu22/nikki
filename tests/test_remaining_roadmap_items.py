"""Unit tests for remaining roadmap items: Issues 6.5, 6.6, opt-in bridge startup, and Tier 3 app_surface hook."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.agent import app_surface, browser_bridge, control
from nikki.agent.nuace import Blocked
from nikki.agent.skills import paint


def test_issue_6_5_active_paint_session_accepts_bare_draw_with_colour():
    with pytest.raises(Blocked):
        paint.understand("draw a house in red", session=False)

    reused = paint.understand("draw a house in red", session=True)
    assert reused.shape == "house"
    assert reused.colour == "red"
    assert reused.existing is True

    explicit_open = paint.understand("open paint and draw a house in red", session=True)
    assert explicit_open.shape == "house"
    assert explicit_open.colour == "red"
    assert explicit_open.existing is False

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(control, "_paint_session_active", lambda: False)
        assert control.paint_request("draw a house in red") is False
        mp.setattr(control, "_paint_session_active", lambda: True)
        assert control.paint_request("draw a house in red") is True


def test_issue_6_6_adaptive_scene_uses_rust_driver_readiness():
    src = Path("nikki/agent/drivers/rust_ctl.py").read_text(encoding="utf-8")
    assert 'data["uia"] = bool(self.available)' in src
    assert 'data["uia"] = ui_automation.available()' not in src


def test_opt_in_browser_bridge_startup_stays_off_by_default(tmp_path: Path, monkeypatch):
    browser_bridge.set_shared_server(None)
    monkeypatch.delenv("NIKKI_BROWSER_BRIDGE", raising=False)
    assert browser_bridge.env_bridge_enabled() is False
    assert browser_bridge.ensure_shared_server_started(tmp_path / "b.json") is None
    assert not (tmp_path / "b.json").exists()

    monkeypatch.setenv("NIKKI_BROWSER_BRIDGE", "true")
    srv = browser_bridge.ensure_shared_server_started(tmp_path / "b.json")
    try:
        assert srv is not None and srv.port > 0
        assert (tmp_path / "b.json").exists()
        assert browser_bridge.ensure_shared_server_started(tmp_path / "b.json") is srv
    finally:
        if srv is not None:
            srv.close()
        browser_bridge.set_shared_server(None)


def test_app_surface_augment_look_with_tier3_is_strictly_gated():
    calls = []

    class _FakeGrounder:
        def detect(self, image_bytes, *, width, height, query=""):
            calls.append((width, height, query))
            return [{"label": "Crop icon", "bbox": [12, 24, 48, 60], "confidence": 0.9}]

    rich = SimpleNamespace(sparse=False, window={"hwnd": 1}, nodes=[], ocr_lines=[], total=0, hidden_dialog=False, busy=False)
    assert app_surface.augment_look_with_tier3(rich, b"png", width=200, height=200, query="crop", grounder=_FakeGrounder(), pack_enabled=True) == []
    assert calls == []

    sparse_ocr_hit = SimpleNamespace(
        sparse=True, window={"hwnd": 1}, nodes=[], ocr_lines=[{"text": "Crop", "rect": [1, 2, 30, 20]}],
        total=0, hidden_dialog=False, busy=False,
    )
    assert app_surface.augment_look_with_tier3(sparse_ocr_hit, b"png", width=200, height=200, query="crop", grounder=_FakeGrounder(), pack_enabled=True) == []
    assert calls == []

    sparse_miss = SimpleNamespace(
        app="Canvas", title="Canvas", surfaces=[{"hwnd": 1, "kind": "main"}],
        in_the_way=lambda: (),
        sparse=True, window={"hwnd": 1, "title": "Canvas", "process": "custom.exe"}, nodes=[], ocr_lines=[],
        total=0, hidden_dialog=False, busy=False,
    )
    assert app_surface.augment_look_with_tier3(sparse_miss, b"png", width=200, height=200, query="crop", grounder=_FakeGrounder(), pack_enabled=False, cloud_escalate=False) == []
    assert calls == []

    hits = app_surface.augment_look_with_tier3(sparse_miss, b"png", width=200, height=200, query="crop", grounder=_FakeGrounder(), pack_enabled=True)
    assert len(hits) == 1 and hits[0]["label"] == "Crop icon"
    rendered = app_surface.describe(sparse_miss)
    assert 'Visual icons (VLM): "Crop icon" @(12,24,48,60)' in rendered


def test_sync_nikki_ctl_script_has_safety_checks():
    ps1 = Path("scripts/sync_nikki_ctl.ps1").read_text(encoding="utf-8")
    assert "cargo build --release" in ps1
    assert "Get-FileHash -Algorithm SHA256" in ps1
    assert '"read_text"' in ps1
    assert "CheckOnly" in ps1
