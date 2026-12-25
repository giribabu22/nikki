from __future__ import annotations

from types import SimpleNamespace

from PIL import Image

from nikki.agent.task_runner import _extract_coordinates
from nikki.perception import desktop_scene, yolo_controls


class _Values:
    def __init__(self, values):
        self._values = values

    def cpu(self):
        return self

    def tolist(self):
        return self._values


class _Model:
    def __init__(self):
        self.calls = []

    def predict(self, **kwargs):
        self.calls.append(kwargs)
        boxes = SimpleNamespace(
            xyxy=_Values([[10, 10, 50, 30], [0, 0, 5, 5]]),
            conf=_Values([0.91, 0.52]),
            cls=_Values([0, 1]),
        )
        return [SimpleNamespace(boxes=boxes, names={0: "save_button", 1: "menu_icon"})]


def _jpeg(width=200, height=100):
    return desktop_scene.capture.encode_jpeg(Image.new("RGB", (width, height), "white"))


def test_yolo_controls_are_disabled_and_network_free_by_default(monkeypatch):
    monkeypatch.delenv("NIKKI_YOLO_CONTROLS", raising=False)
    monkeypatch.delenv("NIKKI_YOLO_MODEL", raising=False)
    monkeypatch.setattr(yolo_controls, "_model_for", lambda _path: (_ for _ in ()).throw(AssertionError("loaded")))

    assert yolo_controls.status()["ready"] is False
    assert yolo_controls.detect_jpeg(_jpeg()) == []


def test_yolo_detection_maps_image_boxes_to_native_window_coordinates(monkeypatch, tmp_path):
    weights = tmp_path / "gui-controls.pt"
    weights.write_bytes(b"local weights placeholder")
    monkeypatch.setenv("NIKKI_YOLO_CONTROLS", "true")
    monkeypatch.setenv("NIKKI_YOLO_MODEL", str(weights))
    monkeypatch.setenv("NIKKI_YOLO_CONFIDENCE", "0.4")
    monkeypatch.setenv("NIKKI_YOLO_MAX_DETECTIONS", "10")
    model = _Model()
    monkeypatch.setattr(yolo_controls, "_model_for", lambda path: model if path == weights else None)

    found = yolo_controls.detect_jpeg(_jpeg(), target_rect=(100, 200, 500, 400))

    assert [item.label for item in found] == ["save_button", "menu_icon"]
    assert found[0].to_dict() == {
        "label": "save_button",
        "confidence": 0.91,
        "x": 120,
        "y": 220,
        "w": 80,
        "h": 40,
        "source": "yolo",
    }
    assert model.calls[0]["verbose"] is False
    assert model.calls[0]["conf"] == 0.4


def test_desktop_scene_exposes_yolo_candidates_to_coordinate_fallback(monkeypatch):
    win = SimpleNamespace(hwnd=42, title="Canvas App", process="canvas.exe", pid=7)
    detection = yolo_controls.ControlDetection("Save", 0.9, 140, 230, 40, 20)
    monkeypatch.setattr(desktop_scene.win32_windows, "visible_rect", lambda _hwnd: (100, 200, 500, 400))
    monkeypatch.setattr(desktop_scene.dpi, "screen_specs", lambda: [(0.0, 0.0, 1920.0, 1080.0, 1.0)])
    monkeypatch.setattr(yolo_controls, "detect_jpeg", lambda *_args, **_kwargs: [detection])

    scene = desktop_scene.build_scene(win=win, screenshot_jpeg=_jpeg())
    payload = scene.for_model(include_image=False)

    assert payload["detections"][0]["label"] == "Save"
    assert _extract_coordinates(payload, "", "Save") == [{"label": "Save", "x": 160, "y": 240}]

