from __future__ import annotations

from types import SimpleNamespace

from PIL import Image
import pytest

from nikki.automation.ui_automation import UIElementNode
from nikki.perception import desktop_scene, dpi


def test_windows_snapshot_feeds_scaled_ocr_target_to_runner(monkeypatch):
    from nikki.agent import apps
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.task_runner import _extract_coordinates
    from nikki.perception import ocr

    win = SimpleNamespace(hwnd=42, title="Fixture", process="fixture.exe", pid=7)
    monkeypatch.setattr(apps, "_resolve_observation_window", lambda _window: ("Fixture", win))
    monkeypatch.setattr(apps.win32_windows, "visible_rect", lambda _hwnd: (100, 200, 500, 400))
    monkeypatch.setattr(dpi, "screen_specs", lambda: [(0, 0, 1536, 864, 1.25)])
    monkeypatch.setattr(apps.ui_automation, "list_controls", lambda _win: SimpleNamespace(ok=True, data={}))
    jpeg = desktop_scene.capture.encode_jpeg(Image.new("RGB", (200, 100)))
    monkeypatch.setattr(apps, "_capture_screenshot_jpeg", lambda _win: jpeg)
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "ocr_with_boxes", lambda _image: ocr.OcrResult(
        "Save", [ocr.OcrBox("Save", 40, 25, 20, 10)],
    ))

    outcome = WindowsAdapter().snapshot("Fixture")

    assert outcome.ok
    assert outcome.data["active_window"]["hwnd"] == 42
    assert _extract_coordinates(outcome.data, "", "Save") == [{"label": "Save", "x": 160, "y": 208}]


@pytest.mark.parametrize("tool,args,needs_approval", [
    ("mouse_move", {"x": 10, "y": 20}, True),
    ("mouse_right_click", {"x": 10, "y": 20}, True),
    ("mouse_triple_click", {"x": 10, "y": 20}, True),
    ("app_scroll", {"window": "Calculator", "delta": -1}, True),
    ("app_wait", {"window": "Calculator"}, False),
    ("screen_info", {}, False),
])
def test_new_controls_are_offered_and_classified(tool, args, needs_approval):
    from nikki.agent.adapters import WindowsAdapter
    from nikki.agent.policy import classify
    from nikki.agent.schemas import AgentAction

    assert WindowsAdapter().handles(tool)
    decision = classify(AgentAction("windows", tool, args))
    assert decision.allowed
    assert decision.needs_approval is needs_approval


def test_native_rect_becomes_qt_compatible_screen_spec():
    assert dpi._screen_from_native_rect((-1920, 0, 0, 1080), 120) == (-1920.0, 0.0, 1536.0, 864.0, 1.25)


def test_monitor_info_and_virtual_bounds_preserve_negative_coordinates():
    monitors = desktop_scene.monitor_info([
        (-1920.0, 0.0, 1536.0, 864.0, 1.25),
        (0.0, 0.0, 1920.0, 1080.0, 1.0),
    ])
    assert monitors[0].native_rect == (-1920, 0, 0, 1080)
    assert desktop_scene.virtual_bounds(monitors) == (-1920, 0, 1920, 1080)


def test_capture_scene_binds_frame_window_elements_and_origin(monkeypatch):
    win = SimpleNamespace(hwnd=42, title="Fixture", process="fixture.exe", pid=7)
    element = UIElementNode("Save", "Button", "save", (110, 120, 170, 150), True, ("Invoke",))
    inspection = SimpleNamespace(active_window=win, elements=[element], ocr_text="")
    monkeypatch.setattr(desktop_scene.screen_inspector, "inspect_screen", lambda: inspection)
    monkeypatch.setattr(desktop_scene.win32_windows, "visible_rect", lambda _h: (100, 100, 500, 400))
    monkeypatch.setattr(desktop_scene.dpi, "screen_specs", lambda: [(0.0, 0.0, 1920.0, 1080.0, 1.0)])
    monkeypatch.setattr(desktop_scene.capture, "capture_image", lambda **_kw: Image.new("RGB", (400, 300), "white"))

    scene = desktop_scene.capture_scene()

    assert scene.active_window and scene.active_window.hwnd == 42
    assert scene.screenshot_origin == (100, 100)
    assert scene.virtual_screen == (0, 0, 1920, 1080)
    assert scene.elements == [element]
    assert len(scene.frame_id) == 24
    assert scene.matches_window(42, "fixture.exe")
    assert scene.for_model()["screenshot_b64"]
