"""Tests for nikki/ui/ui_coaching_overlay.py (CoachingOverlay)."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from nikki.core.bus import EventBus
from nikki.ui.ui_coaching_overlay import CoachingOverlay, parse_color


def _app():
    return QApplication.instance() or QApplication([])


def _pump(seconds: float = 0.05) -> None:
    app = _app()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def test_parse_color_handles_css_rrggbbaa_and_opacity():
    c = parse_color("#0F172AD9")
    assert (c.red(), c.green(), c.blue(), c.alpha()) == (15, 23, 42, 217)

    c_rgb = parse_color("#FF6B35", opacity=0.5)
    assert (c_rgb.red(), c_rgb.green(), c_rgb.blue()) == (255, 107, 53)
    assert 126 <= c_rgb.alpha() <= 129

    c_short = parse_color("#0F8A")
    assert (c_short.red(), c_short.green(), c_short.blue(), c_short.alpha()) == (0, 255, 136, 170)

    c_bad = parse_color("not-a-color", fallback="#123456")
    assert c_bad == QColor(0x12, 0x34, 0x56)


def test_overlay_window_flags_and_click_through_attributes():
    _app()
    overlay = CoachingOverlay()
    try:
        flags = overlay.windowFlags()
        assert flags & Qt.FramelessWindowHint
        assert flags & Qt.WindowStaysOnTopHint
        assert flags & Qt.Tool
        assert flags & Qt.WindowDoesNotAcceptFocus
        assert overlay.testAttribute(Qt.WA_TranslucentBackground)
        assert overlay.testAttribute(Qt.WA_TransparentForMouseEvents)
        assert overlay.testAttribute(Qt.WA_ShowWithoutActivating)
        assert not overlay.isVisible()
        assert overlay.width() > 0 and overlay.height() > 0
    finally:
        overlay.close()


def test_overlay_renders_all_five_item_kinds_and_updates_by_id():
    _app()
    overlay = CoachingOverlay()
    try:
        overlay.show_item({"id": "c1", "kind": "circle", "x": 120, "y": 140, "radius": 32, "label": "Click here", "duration_ms": 0})
        overlay.show_item({"id": "a1", "kind": "arrow", "x": 80, "y": 80, "x2": 220, "y2": 180, "text": "Move here", "duration_ms": 0})
        overlay.show_item({"id": "p1", "kind": "pointer", "x": 300, "y": 240, "label": "Target", "duration_ms": 0})
        overlay.show_item({
            "id": "list1",
            "kind": "checklist",
            "x": 40,
            "y": 40,
            "title": "Next steps",
            "items": [{"label": "Open folder", "done": True}, {"text": "Click save", "done": False}, "Verify"],
            "duration_ms": 0,
        })
        overlay.show_item({
            "id": "t1",
            "kind": "text",
            "x": 360,
            "y": 60,
            "text": "Review changes before submitting",
            "text_color": "#F8FAFC",
            "bg_color": "#1E293BE6",
            "opacity": 0.9,
            "duration_ms": 0,
        })

        items = overlay.active_items()
        assert set(items) == {"c1", "a1", "p1", "list1", "t1"}
        assert items["list1"]["items"][0]["done"] is True
        assert items["list1"]["items"][1]["text"] == "Click save"
        assert items["list1"]["items"][2] == {"text": "Verify", "label": "Verify", "done": False}
        assert overlay.isVisible()

        # Replace existing id in place
        overlay.show_item({"id": "c1", "kind": "circle", "x": 180, "y": 180, "radius": 40, "duration_ms": 0})
        assert overlay.active_items()["c1"]["x"] == 180

        # Render onto an offscreen image to verify paintEvent draws without error
        img = QImage(min(overlay.width(), 600), min(overlay.height(), 400), QImage.Format_ARGB32_Premultiplied)
        img.fill(0)
        overlay.render(img)
        has_drawn_pixels = any(img.pixelColor(px, py).alpha() > 0 for px in range(40, 420, 8) for py in range(40, 280, 8))
        assert has_drawn_pixels
    finally:
        overlay.close()


def test_overlay_auto_expiry_and_selective_clear():
    _app()
    overlay = CoachingOverlay()
    try:
        overlay.show_item({"id": "ephemeral", "kind": "pointer", "x": 100, "y": 100, "duration_ms": 70})
        overlay.show_item({"id": "steady", "kind": "text", "x": 200, "y": 200, "text": "Stay", "duration_ms": 0})
        assert set(overlay.active_items()) == {"ephemeral", "steady"}

        _pump(0.22)
        assert set(overlay.active_items()) == {"steady"}
        assert overlay.isVisible()

        overlay.clear_items({"id": "steady"})
        assert overlay.active_items() == {}
        assert not overlay.isVisible()
    finally:
        overlay.close()


def test_overlay_bus_events_live_config_and_kill_switch(monkeypatch):
    _app()
    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "true")
    monkeypatch.setenv("NIKKI_OVERLAY_TEXT_COLOR", "#FFFFFF")
    monkeypatch.setenv("NIKKI_OVERLAY_BG_COLOR", "#0F172AD9")

    bus = EventBus()
    overlay = CoachingOverlay()
    bus.subscribe("coaching_overlay_show", overlay.show_item)
    bus.subscribe("coaching_overlay_clear", overlay.clear_items)
    bus.subscribe("coaching_overlay_config", overlay.apply_config)
    bus.subscribe("kill_switch_triggered", overlay.on_kill_switch)

    try:
        bus.publish("coaching_overlay_show", id="tip1", kind="text", x=50, y=50, text="Look here", duration_ms=0)
        _pump()
        assert "tip1" in overlay.active_items()
        assert overlay.active_items()["tip1"]["text_color"] == "#FFFFFF"

        bus.publish("coaching_overlay_config", text_color="#10B981", bg_color="#111827EE", opacity=0.8)
        _pump()
        assert overlay.config()["text_color"] == "#10B981"
        assert overlay.active_items()["tip1"]["text_color"] == "#10B981"
        assert overlay.active_items()["tip1"]["bg_color"] == "#111827EE"

        bus.publish("kill_switch_triggered", via="double_esc")
        _pump()
        assert overlay.active_items() == {}
        assert not overlay.isVisible()

        bus.publish("coaching_overlay_config", enabled=False)
        _pump()
        bus.publish("coaching_overlay_show", id="blocked", kind="circle", x=90, y=90, duration_ms=0)
        _pump()
        assert overlay.active_items() == {}
        assert not overlay.isVisible()

        bus.publish("coaching_overlay_config", enabled=True)
        bus.publish("coaching_overlay_show", id="restored", kind="circle", x=90, y=90, duration_ms=0)
        _pump()
        assert "restored" in overlay.active_items()
        assert overlay.isVisible()
    finally:
        overlay.close()


def test_overlay_respects_disabled_env_on_startup(monkeypatch):
    _app()
    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "false")
    overlay = CoachingOverlay()
    try:
        assert overlay.is_enabled() is False
        assert overlay.show_item({"id": "x", "kind": "text", "x": 10, "y": 10, "text": "Hi"}) is None
        assert overlay.active_items() == {}
        assert not overlay.isVisible()
    finally:
        overlay.close()


def test_virtual_desktop_geometry_uses_primary_screen_and_screens_fallback(monkeypatch):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    from nikki.ui import ui_coaching_overlay as mod

    class _FakeScreen:
        def __init__(self, geom: QRect, vgeom: QRect | None = None):
            self._geom = geom
            self._vgeom = vgeom if vgeom is not None else geom

        def virtualGeometry(self) -> QRect:
            return self._vgeom

        def geometry(self) -> QRect:
            return self._geom

    monkeypatch.setattr(
        QGuiApplication,
        "primaryScreen",
        staticmethod(lambda: _FakeScreen(QRect(0, 0, 1920, 1080), QRect(-1920, 0, 3840, 1080))),
    )
    assert mod._virtual_desktop_geometry() == QRect(-1920, 0, 3840, 1080)

    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: None))
    monkeypatch.setattr(
        QGuiApplication,
        "screens",
        staticmethod(lambda: [None, _FakeScreen(QRect(0, 0, 1280, 720)), _FakeScreen(QRect(1280, 0, 1920, 1080))]),
    )
    assert mod._virtual_desktop_geometry() == QRect(0, 0, 3200, 1080)

