"""Optional local YOLO detection for visually rendered desktop controls.

The default Nikki install intentionally stays torch-free.  This module imports
Ultralytics only after the feature is enabled and a local weights file has been
configured.  It never downloads weights.  Detections are observations only;
the agent's normal policy, window checks, and verifier still govern actions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import io
from pathlib import Path
import threading
from typing import Any, Mapping


@dataclass(frozen=True)
class ControlDetection:
    label: str
    confidence: float
    x: int
    y: int
    w: int
    h: int
    source: str = "yolo"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_lock = threading.RLock()
_cached_path = ""
_cached_model: Any = None


def _config() -> tuple[bool, Path | None, float, int]:
    from nikki.core import settings

    enabled = settings.get_bool("NIKKI_YOLO_CONTROLS")
    raw_path = settings.get_str("NIKKI_YOLO_MODEL").strip()
    path = Path(raw_path).expanduser().resolve(strict=False) if raw_path else None
    confidence = settings.get_float("NIKKI_YOLO_CONFIDENCE")
    max_detections = settings.get_int("NIKKI_YOLO_MAX_DETECTIONS")
    return (
        enabled,
        path,
        min(1.0, max(0.05, float(confidence if confidence is not None else 0.45))),
        min(100, max(1, int(max_detections if max_detections is not None else 20))),
    )


def _model_for(path: Path) -> Any:
    global _cached_model, _cached_path
    key = str(path)
    with _lock:
        if _cached_model is not None and _cached_path == key:
            return _cached_model
        from ultralytics import YOLO  # type: ignore[import-not-found]

        model = YOLO(key, task="detect")
        _cached_path, _cached_model = key, model
        return model


def status() -> dict[str, Any]:
    """Return configuration readiness without importing Ultralytics."""
    enabled, path, confidence, max_detections = _config()
    exists = bool(path and path.is_file())
    return {
        "enabled": enabled,
        "ready": bool(enabled and exists),
        "model": str(path) if path else "",
        "model_exists": exists,
        "confidence": confidence,
        "max_detections": max_detections,
    }


def _name(names: Any, class_id: int) -> str:
    if isinstance(names, Mapping):
        return str(names.get(class_id) or names.get(str(class_id)) or f"control_{class_id}")
    if isinstance(names, (list, tuple)) and 0 <= class_id < len(names):
        return str(names[class_id])
    return f"control_{class_id}"


def detect_jpeg(
    jpeg: bytes,
    *,
    target_rect: tuple[int, int, int, int] | None = None,
) -> list[ControlDetection]:
    """Detect controls and return native/global coordinate boxes.

    ``target_rect`` maps image-local detections back to the captured window.
    Failures are deliberately soft so UIA/OCR and cloud-vision fallbacks keep
    working when optional weights or runtime dependencies are unavailable.
    """
    enabled, path, confidence, max_detections = _config()
    if not enabled or path is None or not path.is_file() or not jpeg:
        return []
    try:
        from PIL import Image

        with Image.open(io.BytesIO(jpeg)) as opened:
            image = opened.convert("RGB")
            width, height = image.size
            if width <= 0 or height <= 0:
                return []
            model = _model_for(path)
            with _lock:
                results = model.predict(
                    source=image,
                    conf=confidence,
                    max_det=max_detections,
                    verbose=False,
                )
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.yolo_controls:117", _nikki_exc)
        return []
    if not results:
        return []

    result = results[0]
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return []
    try:
        xyxy = boxes.xyxy.cpu().tolist()
        scores = boxes.conf.cpu().tolist()
        classes = boxes.cls.cpu().tolist()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.yolo_controls:130", _nikki_exc)
        return []

    left, top, right, bottom = target_rect or (0, 0, width, height)
    scale_x = (right - left) / width
    scale_y = (bottom - top) / height
    names = getattr(result, "names", None) or getattr(_cached_model, "names", None) or {}
    detections: list[ControlDetection] = []
    for coords, raw_score, raw_class in zip(xyxy, scores, classes):
        if not isinstance(coords, (list, tuple)) or len(coords) != 4:
            continue
        x1, y1, x2, y2 = (float(value) for value in coords)
        x1, y1 = max(0.0, x1), max(0.0, y1)
        x2, y2 = min(float(width), x2), min(float(height), y2)
        if x2 <= x1 or y2 <= y1:
            continue
        gx1 = round(left + x1 * scale_x)
        gy1 = round(top + y1 * scale_y)
        gx2 = round(left + x2 * scale_x)
        gy2 = round(top + y2 * scale_y)
        detections.append(
            ControlDetection(
                label=_name(names, int(raw_class)).strip()[:80],
                confidence=round(float(raw_score), 4),
                x=gx1,
                y=gy1,
                w=max(1, gx2 - gx1),
                h=max(1, gy2 - gy1),
            )
        )
    detections.sort(key=lambda item: item.confidence, reverse=True)
    return detections[:max_detections]


def reset_cache() -> None:
    """Release cached weights (also useful when the configured model changes)."""
    global _cached_model, _cached_path
    with _lock:
        _cached_model = None
        _cached_path = ""
