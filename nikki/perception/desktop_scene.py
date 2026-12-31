"""Unified, coordinate-backed observation of the active Windows desktop."""
from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from nikki.automation import ui_policy
from nikki.automation.ui_automation import UIElementNode
from nikki.perception import capture, dpi, screen_inspector, win32_windows
from nikki.perception.ocr import OcrBox
from nikki.perception.yolo_controls import ControlDetection


@dataclass(frozen=True)
class MonitorInfo:
    logical_rect: tuple[int, int, int, int]
    native_rect: tuple[int, int, int, int]
    scale: float


@dataclass(frozen=True)
class WindowTarget:
    hwnd: int
    title: str
    process: str
    pid: int
    rect: tuple[int, int, int, int]


@dataclass
class DesktopScene:
    frame_id: str
    captured_at: float
    virtual_screen: tuple[int, int, int, int]
    monitors: list[MonitorInfo] = field(default_factory=list)
    active_window: WindowTarget | None = None
    elements: list[UIElementNode] = field(default_factory=list)
    ocr_boxes: list[OcrBox] = field(default_factory=list)
    detections: list[ControlDetection] = field(default_factory=list)
    ocr_text: str = ""
    screenshot_jpeg: bytes | None = None
    screenshot_origin: tuple[int, int] = (0, 0)

    def _model_window(self) -> dict[str, Any] | None:
        win = self.active_window
        if win is None:
            return None
        stem = win.process.lower().removesuffix(".exe")
        title = "Notepad" if stem == "notepad" else ui_policy.scrub_text(win.title)[:80]
        return {**asdict(win), "title": title}

    def _model_element(self, el: UIElementNode, title: str, process: str) -> dict[str, Any]:
        item = asdict(el)
        name = ui_policy.visible_name({"name": el.name, "control_type": el.control_type}, title, process)
        item["name"] = name or ""
        hide_id = name is None or (process.lower().startswith("notepad") and el.control_type == "TabItem")
        item["automation_id"] = "" if hide_id else ui_policy.scrub_text(el.automation_id, title)[:80]
        return item

    def for_model(self, *, include_image: bool = True) -> dict[str, Any]:
        title = self.active_window.title if self.active_window else ""
        process = self.active_window.process if self.active_window else ""
        return {
            "frame_id": self.frame_id,
            "captured_at": self.captured_at,
            "virtual_screen": list(self.virtual_screen),
            "monitors": [asdict(m) for m in self.monitors],
            "active_window": self._model_window(),
            "elements": [self._model_element(el, title, process) for el in self.elements],
            "ocr_boxes": [
                {**asdict(box), "text": ui_policy.scrub_text(box.text, title)[:80]} for box in self.ocr_boxes
            ],
            "detections": [asdict(item) for item in self.detections],
            "ocr_text": ui_policy.scrub_text(self.ocr_text, title),
            "screenshot_origin": list(self.screenshot_origin),
            "screenshot_b64": base64.b64encode(self.screenshot_jpeg).decode("ascii")
            if include_image and self.screenshot_jpeg else "",
        }

    def matches_window(self, hwnd: int, process: str = "") -> bool:
        if self.active_window is None or self.active_window.hwnd != int(hwnd):
            return False
        return not process or self.active_window.process.lower() == process.lower()


def monitor_info(specs: list[dpi.Screen] | None = None) -> list[MonitorInfo]:
    specs = dpi.screen_specs() if specs is None else specs
    out: list[MonitorInfo] = []
    for gx, gy, width, height, scale in specs:
        logical = (round(gx), round(gy), round(gx + width), round(gy + height))
        native = (round(gx), round(gy), round(gx + width * scale), round(gy + height * scale))
        out.append(MonitorInfo(logical, native, float(scale)))
    return out


def virtual_bounds(monitors: list[MonitorInfo]) -> tuple[int, int, int, int]:
    if not monitors:
        return (0, 0, 0, 0)
    return (
        min(m.native_rect[0] for m in monitors),
        min(m.native_rect[1] for m in monitors),
        max(m.native_rect[2] for m in monitors),
        max(m.native_rect[3] for m in monitors),
    )


def _window_target(win: Any) -> WindowTarget | None:
    if win is None:
        return None
    rect = win32_windows.visible_rect(win.hwnd)
    if rect is None:
        return None
    return WindowTarget(int(win.hwnd), str(win.title), str(win.process), int(win.pid), tuple(map(int, rect)))


def coerce_elements(items: list[Any]) -> list[UIElementNode]:
    out: list[UIElementNode] = []
    for item in items:
        if isinstance(item, UIElementNode):
            out.append(item)
            continue
        if not isinstance(item, dict):
            continue
        raw_rect = item.get("rect")
        rect = tuple(int(v) for v in raw_rect) if isinstance(raw_rect, (list, tuple)) and len(raw_rect) == 4 else None
        out.append(UIElementNode(
            name=str(item.get("name") or ""),
            control_type=str(item.get("control_type") or ""),
            automation_id=str(item.get("automation_id") or ""),
            rect=rect,
            enabled=bool(item.get("enabled", True)),
            patterns=tuple(str(p) for p in (item.get("patterns") or ())),
        ))
    return out


def build_scene(
    *,
    win: Any = None,
    elements: list[Any] | None = None,
    screenshot_jpeg: bytes | None = None,
    ocr_text: str = "",
    ocr_boxes: list[OcrBox] | None = None,
    captured_at: float | None = None,
) -> DesktopScene:
    """Build a scene from an observation already captured by an adapter."""
    captured_at = time.time() if captured_at is None else float(captured_at)
    target = _window_target(win)
    monitors = monitor_info()
    bounds = virtual_bounds(monitors)
    origin = (target.rect[0], target.rect[1]) if target else (bounds[0], bounds[1])
    detections: list[ControlDetection] = []
    if screenshot_jpeg and len(elements or []) <= 1:
        try:
            from nikki.perception import yolo_controls

            detections = yolo_controls.detect_jpeg(
                screenshot_jpeg,
                target_rect=target.rect if target else bounds,
            )
        except Exception:
            detections = []
    identity = "|".join((
        str(target.hwnd if target else getattr(win, "hwnd", 0)),
        target.process if target else str(getattr(win, "process", "")),
        str(target.rect if target else bounds),
        hashlib.sha256(screenshot_jpeg or b"").hexdigest(),
    ))
    return DesktopScene(
        frame_id=hashlib.sha256(identity.encode("utf-8", errors="replace")).hexdigest()[:24],
        captured_at=captured_at,
        virtual_screen=bounds,
        monitors=monitors,
        active_window=target,
        elements=coerce_elements(list(elements or [])),
        ocr_boxes=list(ocr_boxes or []),
        detections=detections,
        ocr_text=str(ocr_text or ""),
        screenshot_jpeg=screenshot_jpeg,
        screenshot_origin=origin,
    )


def capture_scene(*, include_image: bool = True, include_ocr: bool = False) -> DesktopScene:
    """Capture one active-window scene with all coordinates in native pixels."""
    captured_at = time.time()
    inspection = screen_inspector.inspect_screen()
    target = _window_target(inspection.active_window)
    image = capture.capture_image(hwnd=target.hwnd if target else None) if (include_image or include_ocr) else None
    jpeg = capture.encode_jpeg(image) if include_image and image is not None else None
    boxes: list[OcrBox] = []
    ocr_text = ""
    if include_ocr and image is not None:
        try:
            from nikki.perception import ocr

            result = ocr.ocr_with_boxes(image)
            ocr_text = result.text
            boxes = [
                OcrBox(box.text, box.x + (target.rect[0] if target else 0), box.y + (target.rect[1] if target else 0), box.w, box.h)
                for box in result.boxes
            ]
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("perception.desktop_scene:206", _nikki_exc)
    return build_scene(
        win=inspection.active_window,
        elements=list(inspection.elements),
        screenshot_jpeg=jpeg,
        ocr_text=ocr_text or inspection.ocr_text,
        ocr_boxes=boxes,
        captured_at=captured_at,
    )
