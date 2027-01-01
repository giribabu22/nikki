"""Evidence and proposals for Paint drawings. No input or approval APIs."""

from __future__ import annotations

import base64
import io
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

from PIL import Image, ImageChops, ImageDraw

from nikki.agent import files, gateway
from nikki.agent.nuace import Blocked, Goal, Pending, Proposal, Subgoal
from nikki.core.app_log import step_log, step_log_enabled
from nikki.perception import dpi

log = logging.getLogger(__name__)

# Geometry in design space, independent of the screen, window and saved image.
_BOX = ((0, 45, 100, 45), (100, 45, 100, 100), (100, 100, 0, 100), (0, 100, 0, 45))
SHAPES = {
    "house": _BOX + ((0, 45, 50, 0), (50, 0, 100, 45), (40, 100, 40, 70), (40, 70, 60, 70), (60, 70, 60, 100)),
    "triangle": ((0, 100, 50, 0), (50, 0, 100, 100), (100, 100, 0, 100)),
    "line": ((0, 0, 100, 100),),
    "tree": (
        (45, 60, 45, 100), (55, 60, 55, 100), (45, 100, 55, 100),
        (15, 60, 50, 10), (50, 10, 85, 60), (85, 60, 15, 60),
    ),
}
_RECT = ((0, 0, 100, 0), (100, 0, 100, 100), (100, 100, 0, 100), (0, 100, 0, 0))
_RING = [(round(50 + 50 * math.cos(i * math.pi / 16)), round(50 + 50 * math.sin(i * math.pi / 16))) for i in range(32)]
_OVAL = tuple((*pt, *_RING[(i + 1) % len(_RING)]) for i, pt in enumerate(_RING))
_SUN_CORE = [(round(50 + 25 * math.cos(i * math.pi / 8)), round(50 + 25 * math.sin(i * math.pi / 8))) for i in range(16)]
_SUN_RING = tuple((*pt, *_SUN_CORE[(i + 1) % len(_SUN_CORE)]) for i, pt in enumerate(_SUN_CORE))
_SUN_RAYS = tuple(
    (
        round(50 + 33 * math.cos(i * math.pi / 4)),
        round(50 + 33 * math.sin(i * math.pi / 4)),
        round(50 + 48 * math.cos(i * math.pi / 4)),
        round(50 + 48 * math.sin(i * math.pi / 4)),
    )
    for i in range(8)
)
SHAPES.update(rectangle=_RECT, square=_RECT, circle=_OVAL, oval=_OVAL, sun=_SUN_RING + _SUN_RAYS)
_TOOLS = {
    "line": "Line",
    "circle": "Oval",
    "oval": "Oval",
    "triangle": "Triangle",
    "rectangle": "Rectangle",
    "square": "Rectangle",
    "house": "Pencil",
    "tree": "Pencil",
    "sun": "Pencil",
}
_COLOURS = {
    "red": "Red",
    "green": "Green",
    "blue": "Indigo",
    "yellow": "Yellow",
    "orange": "Orange",
    "black": "Black",
    "brown": "Brown",
}
_COLOUR_WORDS = "|".join(_COLOURS)
_SHAPE_WORDS = "house|tree|sun|triangle|line|square|rectangle|circle|oval"
_ELEMENT_POINTS = {
    # Relative anchor inside a house drawing box (0..100 design space).
    "roof": (50, 26),
    "house": (50, 62),
    "door": (50, 86),
    "tree": (50, 42),
    "sun": (50, 50),
}
MAX_CUSTOM_STROKES = 64
MAX_TOTAL_STROKE_POINTS = 512
BRUSH_SIZES = (1, 3, 5, 8)
_BRUSH_SIZE_WORDS = {
    "thin": 1,
    "small": 1,
    "fine": 1,
    "medium": 3,
    "normal": 3,
    "thick": 5,
    "large": 5,
    "bold": 8,
    "heavy": 8,
    "extra thick": 8,
    "extra-thick": 8,
}
_BRUSH_SIZE_WORD_PATTERN = r"extra[- ]thick|thin|small|fine|medium|normal|thick|large|bold|heavy"
MIN_CANVAS_DIM = 16
MAX_CANVAS_DIM = 8192
MAX_CANVAS_PIXELS = 24_000_000
SUPPORTED_IMAGE_FORMATS = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".bmp": "BMP",
}
_EXT_PATTERN = r"(?:png|jpe?g|bmp)"
_UNTITLED_STEMS = (
    "untitled",
    "sans titre",
    "unbenannt",
    "sin título",
    "sin titulo",
    "senza titolo",
    "sem título",
    "sem titulo",
    "naamloos",
    "bez tytułu",
    "bez tytulu",
    "безымянный",
    "無題",
    "제목 없음",
    "无标题",
    "未命名",
    "अनाम",
    "بلا عنوان",
)
_SAVE_AS_TITLES = {"save as"}
_RESIZE_DIALOG_TITLES = {"resize and skew", "resize"}


@dataclass(frozen=True)
class PaintGoal(Goal):
    shape: str
    tool: str
    colour: str
    existing: bool
    mode: str = "draw"
    element: str = ""
    text: str = ""
    strokes: tuple[tuple[tuple[float, float], ...], ...] = ()
    brush_size: int = 0
    resize: tuple[int, int] | None = None
    crop: tuple[float, float, float, float] | None = None
    image_format: str = ""
    prompt: str = ""


def _is_finite_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def normalize_strokes(raw_strokes: Any) -> tuple[tuple[tuple[float, float], ...], ...]:
    """Validate and normalize arbitrary polylines/freehand strokes in canvas [0.0..1.0] space."""
    if raw_strokes is None or isinstance(raw_strokes, (str, bytes)):
        raise Blocked("Strokes must be a non-empty sequence of polylines.")
    try:
        items = list(raw_strokes)
    except TypeError as exc:
        raise Blocked("Strokes must be a sequence of polylines.") from exc
    if not items:
        raise Blocked("At least one stroke polyline is required.")
    if len(items) > MAX_CUSTOM_STROKES:
        raise Blocked(f"At most {MAX_CUSTOM_STROKES} strokes are supported per drawing.")
    result: list[tuple[tuple[float, float], ...]] = []
    total_points = 0
    for poly in items:
        if isinstance(poly, (str, bytes)):
            raise Blocked("Each stroke must be a sequence of (x, y) points.")
        try:
            pts = list(poly)
        except TypeError as exc:
            raise Blocked("Each stroke must be a sequence of (x, y) points.") from exc
        if len(pts) < 2:
            raise Blocked("Each stroke polyline must contain at least 2 points.")
        total_points += len(pts)
        if total_points > MAX_TOTAL_STROKE_POINTS:
            raise Blocked(f"Total stroke points must not exceed {MAX_TOTAL_STROKE_POINTS}.")
        norm_pts: list[tuple[float, float]] = []
        for pt in pts:
            if isinstance(pt, (str, bytes)) or not hasattr(pt, "__len__") or len(pt) != 2:
                raise Blocked("Each stroke point must be an (x, y) pair.")
            ux, uy = pt[0], pt[1]
            if not (_is_finite_number(ux) and _is_finite_number(uy)):
                raise Blocked("Stroke coordinates must be finite numbers.")
            fx, fy = float(ux), float(uy)
            if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
                raise Blocked("Stroke coordinates must be normalized in [0.0, 1.0].")
            norm_pts.append((fx, fy))
        result.append(tuple(norm_pts))
    return tuple(result)


def strokes_to_segments(
    norm_strokes: tuple[tuple[tuple[float, float], ...], ...],
) -> tuple[tuple[int, int, int, int], ...]:
    """Flatten normalized [0..1] polylines into 0..100 design-space segments."""
    segments: list[tuple[int, int, int, int]] = []
    for poly in norm_strokes:
        for (x1, y1), (x2, y2) in zip(poly, poly[1:]):
            segments.append((round(x1 * 100), round(y1 * 100), round(x2 * 100), round(y2 * 100)))
    return tuple(segments)


def _clamp_unit(value: float) -> float:
    return 0.0 if value < 0.0 else (1.0 if value > 1.0 else value)


_COLOUR_ALIASES = {
    "grey": "black",
    "gray": "black",
    "dark": "black",
    "sky": "blue",
    "navy": "blue",
    "cyan": "blue",
    "gold": "yellow",
    "amber": "orange",
    "crimson": "red",
    "maroon": "brown",
    "lime": "green",
    "emerald": "green",
}


def _validate_planned_strokes(raw_plan: Any) -> list[dict[str, Any]]:
    """Validate & clamp normalized strokes returned by a stroke_planner callable."""
    if isinstance(raw_plan, dict):
        items = raw_plan.get("strokes")
    elif isinstance(raw_plan, list):
        items = raw_plan
    else:
        raise Blocked("Planned strokes must be a list or an object with a 'strokes' list.")
    if not isinstance(items, list) or not items:
        raise Blocked("Stroke planner returned no strokes.")
    if len(items) > MAX_CUSTOM_STROKES:
        items = items[:MAX_CUSTOM_STROKES]
    validated: list[dict[str, Any]] = []
    total_points = 0
    for entry in items:
        if not isinstance(entry, dict):
            # Also tolerate bare polyline list? Keep strict to dict schema with points.
            continue
        raw_pts = entry.get("points")
        if not isinstance(raw_pts, list) or len(raw_pts) < 2:
            continue
        remaining = MAX_TOTAL_STROKE_POINTS - total_points
        if remaining < 2:
            break
        if len(raw_pts) > remaining:
            raw_pts = raw_pts[:remaining]
        pts: list[tuple[float, float]] = []
        bad = False
        for pt in raw_pts:
            if isinstance(pt, dict) and "x" in pt and "y" in pt:
                ux, uy = pt["x"], pt["y"]
            elif isinstance(pt, (list, tuple)) and len(pt) == 2:
                ux, uy = pt[0], pt[1]
            else:
                bad = True
                break
            if not (_is_finite_number(ux) and _is_finite_number(uy)):
                bad = True
                break
            pts.append((_clamp_unit(float(ux)), _clamp_unit(float(uy))))
        if bad or len(pts) < 2:
            continue
        total_points += len(pts)
        raw_col = str(entry.get("colour") or entry.get("color") or "").strip().lower()
        if raw_col in _COLOURS:
            col = raw_col
        elif raw_col in _COLOUR_ALIASES:
            col = _COLOUR_ALIASES[raw_col]
        else:
            col = ""
        raw_tool = str(entry.get("tool") or "").strip().title()
        if raw_tool == "Brush":
            raw_tool = "Brushes"
        tool = raw_tool if raw_tool in {"Pencil", "Brushes"} else "Pencil"
        validated.append({"points": tuple(pts), "colour": col, "tool": tool})
    if not validated:
        raise Blocked("Stroke planner returned no valid normalized strokes.")
    return validated


_THINK_BLOCK_RE = re.compile(r"<think>[\s\S]*?</think>", re.I)
_FENCE_CLOSED_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)
_FENCE_UNCLOSED_RE = re.compile(r"```(?:json)?\s*([\s\S]*)$", re.I)
_JSON_COMMENT_RE = re.compile(r"//[^\n\r]*|/\*[\s\S]*?\*/")
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")
_STROKES_ARRAY_RE = re.compile(r'"strokes"\s*:\s*\[', re.I)
_MAX_STROKE_PLAN_ATTEMPTS = 2


def _strip_thinking_and_fences(raw: str) -> str:
    text = _THINK_BLOCK_RE.sub("", raw).strip()
    fence = _FENCE_CLOSED_RE.search(text)
    if fence:
        return fence.group(1).strip()
    unclosed = _FENCE_UNCLOSED_RE.search(text)
    if unclosed:
        return unclosed.group(1).strip()
    return text


def _clean_json_text(text: str) -> str:
    cleaned = _JSON_COMMENT_RE.sub("", text)
    cleaned = _TRAILING_COMMA_RE.sub(r"\1", cleaned)
    return cleaned.strip()


def _try_parse_json_candidates(text: str) -> Any | None:
    """Attempt strict JSON parse, then cleaned/embedded object or array decode."""
    variants = [v for v in dict.fromkeys((text, _clean_json_text(text))) if v]
    for variant in variants:
        try:
            return json.loads(variant)
        except ValueError:
            pass
    decoder = json.JSONDecoder()
    for variant in variants:
        pos = 0
        while True:
            idx = variant.find("{", pos)
            if idx == -1:
                break
            try:
                obj, _end = decoder.raw_decode(variant, idx)
                if isinstance(obj, dict) and "strokes" in obj:
                    return obj
            except ValueError:
                pass
            pos = idx + 1
    for variant in variants:
        pos = 0
        while True:
            idx = variant.find("[", pos)
            if idx == -1:
                break
            try:
                obj, _end = decoder.raw_decode(variant, idx)
                if isinstance(obj, list) and obj and all(isinstance(x, dict) and "points" in x for x in obj):
                    return obj
            except ValueError:
                pass
            pos = idx + 1
    return None


def _salvage_truncated_strokes(text: str) -> list[dict[str, Any]] | None:
    """Recover complete stroke objects from a truncated JSON array response."""
    for variant in (text, _clean_json_text(text)):
        match = _STROKES_ARRAY_RE.search(variant)
        if match:
            pos = match.end()
        elif variant.lstrip().startswith("["):
            pos = variant.find("[") + 1
        else:
            continue
        decoder = json.JSONDecoder()
        salvaged: list[dict[str, Any]] = []
        n = len(variant)
        while pos < n:
            while pos < n and variant[pos] in " \t\r\n,":
                pos += 1
            if pos >= n or variant[pos] == "]":
                break
            if variant[pos] != "{":
                break
            try:
                obj, end = decoder.raw_decode(variant, pos)
            except ValueError:
                break
            if isinstance(obj, dict):
                salvaged.append(obj)
            pos = end
        if salvaged:
            return salvaged
    return None


def plan_drawing_strokes_json(raw_text: str | dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    """Parse & validate strict JSON stroke plans from an LLM response.

    Expected schema:
      {"strokes": [{"colour": "black", "tool": "Pencil", "points": [[x, y], ...]}]}
    Coordinates are strictly validated finite numbers clamped to [0.0, 1.0].
    Thinking blocks, markdown code fences, minor trailing commas, and
    truncated trailing stroke items are handled safely.
    """
    if isinstance(raw_text, (dict, list)):
        return _validate_planned_strokes(raw_text)
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise Blocked("Stroke planner returned an empty response.")
    text = _strip_thinking_and_fences(raw_text.strip())
    if not text:
        raise Blocked("Stroke planner returned an empty response.")
    parsed = _try_parse_json_candidates(text)
    if parsed is not None:
        return _validate_planned_strokes(parsed)
    salvaged = _salvage_truncated_strokes(text)
    if salvaged is not None:
        validated = _validate_planned_strokes(salvaged)
        log.warning("Recovered %d complete stroke(s) from truncated stroke planner output.", len(validated))
        return validated
    raise Blocked("Stroke planner did not return valid JSON.")


def _format_stroke_planner_prompt(subject: str, aspect: float) -> str:
    return (
        f"Plan a clean, recognizable line drawing of '{subject}' for a canvas with aspect ratio {aspect:.2f}.\n"
        f"Return ONLY compact single-line JSON (no markdown, no explanation, no trailing commas).\n"
        f'Example format: {{"strokes":[{{"colour":"black","points":[[0.1,0.9],[0.1,0.4],[0.3,0.4],[0.3,0.9]]}}]}}\n'
        f"Rules:\n"
        f"- Use 4 to 16 strokes and at most {MAX_TOTAL_STROKE_POINTS} total points (<= {MAX_CUSTOM_STROKES} strokes).\n"
        f"- All x, y coordinates must be floats in [0.0, 1.0] rounded to 2 decimal places.\n"
        f"- Each stroke must have at least 2 [x, y] points.\n"
        f"- Allowed colours: {', '.join(sorted(_COLOURS))}."
    )


def map_normalized_stroke(
    polyline: tuple[tuple[float, float], ...],
    box: tuple[int, ...],
) -> list[tuple[int, int]]:
    """Map normalized [0.0..1.0] polyline vertices onto ANY canvas box (x, y, w[, h])."""
    x, y, width = box[:3]
    height = box[3] if len(box) > 3 else width
    return [(round(x + ux * width), round(y + uy * height)) for ux, uy in polyline]


def normalize_brush_size(size: int | str | None) -> int:
    """Normalize brush/stroke width to a supported Paint preset (1, 3, 5, 8 px)."""
    if size is None or size == 0 or size == "":
        return 0
    if isinstance(size, bool):
        raise Blocked("Brush size must be a positive number or preset name.")
    if isinstance(size, str):
        cleaned = " ".join(size.strip().lower().split())
        if cleaned in _BRUSH_SIZE_WORDS:
            return _BRUSH_SIZE_WORDS[cleaned]
        m = re.fullmatch(r"(\d{1,2})\s*(?:px|pixels?|pt)?", cleaned)
        if not m:
            raise Blocked("Unsupported brush size. Try 1px, 3px, 5px, 8px, thin, medium, or thick.")
        val = int(m.group(1))
    elif isinstance(size, (int, float)) and math.isfinite(size) and float(size).is_integer():
        val = int(size)
    else:
        raise Blocked("Brush size must be a positive integer or preset name.")
    if val < 1 or val > 20:
        raise Blocked("Brush size must be between 1 and 20 pixels.")
    return min(BRUSH_SIZES, key=lambda preset: (abs(preset - val), preset))


def validate_resize(width: Any, height: Any) -> tuple[int, int]:
    """Validate canvas resize dimensions (px)."""
    if isinstance(width, bool) or isinstance(height, bool):
        raise Blocked("Resize dimensions must be positive integers.")
    if not isinstance(width, int) or not isinstance(height, int):
        raise Blocked("Resize dimensions must be positive integers.")
    if width < MIN_CANVAS_DIM or height < MIN_CANVAS_DIM:
        raise Blocked(f"Resize dimensions must be at least {MIN_CANVAS_DIM}x{MIN_CANVAS_DIM} pixels.")
    if width > MAX_CANVAS_DIM or height > MAX_CANVAS_DIM:
        raise Blocked(f"Resize dimensions must not exceed {MAX_CANVAS_DIM}x{MAX_CANVAS_DIM} pixels.")
    if width * height > MAX_CANVAS_PIXELS:
        raise Blocked("Requested canvas size exceeds safety pixel limit.")
    return (width, height)


def validate_crop_rect(rect: Any) -> tuple[float, float, float, float]:
    """Validate normalized crop rectangle (x, y, w, h) in [0.0..1.0]."""
    if rect is None or isinstance(rect, (str, bytes)) or not hasattr(rect, "__len__") or len(rect) != 4:
        raise Blocked("Crop rectangle must be (x, y, width, height) in [0.0, 1.0].")
    if not all(_is_finite_number(v) for v in rect):
        raise Blocked("Crop rectangle values must be finite numbers.")
    x, y, w, h = (float(v) for v in rect)
    if x < 0.0 or y < 0.0 or w < 0.05 or h < 0.05 or x + w > 1.0 + 1e-9 or y + h > 1.0 + 1e-9:
        raise Blocked("Crop rectangle must lie within [0.0, 1.0] with width and height >= 0.05.")
    return (x, y, w, h)


def _safe_image_name(raw_name: str | None, fallback: str, *, default_ext: str = ".png") -> str:
    """Validate a simple basename with an allowed image extension (.png, .jpg, .jpeg, .bmp)."""
    ext = default_ext.lower()
    if ext not in SUPPORTED_IMAGE_FORMATS:
        raise Blocked("Unsupported default image format.")
    name = (raw_name or fallback).strip()
    if not name or any(ch in name for ch in ("/", "\\", ":", "\x00")):
        raise Blocked("Please use a simple image filename without folders or special characters.")
    if "." not in name:
        name += ext
    stem, dot_ext = os.path.splitext(name)
    low_ext = dot_ext.lower()
    if low_ext not in SUPPORTED_IMAGE_FORMATS:
        raise Blocked("Unsupported image format. Use .png, .jpg, .jpeg, or .bmp.")
    normalized = f"{stem}{low_ext}"
    if not re.fullmatch(rf"[a-z0-9][a-z0-9_-]{{0,59}}\.{_EXT_PATTERN}", normalized, re.I):
        raise Blocked("Please use a simple image filename without folders or special characters.")
    if re.fullmatch(r"(?:con|prn|aux|nul|com\d|lpt\d)", stem, re.I):
        raise Blocked("Reserved filename.")
    return normalized


def _safe_png_name(raw_name: str | None, fallback: str) -> str:
    name = _safe_image_name(raw_name, fallback, default_ext=".png")
    if not name.lower().endswith(".png"):
        raise Blocked("Please use a simple PNG filename without folders or special characters.")
    return name


def image_format_for_path(path: Path) -> str:
    fmt = SUPPORTED_IMAGE_FORMATS.get(path.suffix.lower())
    if not fmt:
        raise Blocked(f"Unsupported image format: {path.suffix or '(none)'}")
    return fmt


def _is_mspaint_process(process: str) -> bool:
    return str(process or "").strip().lower().removesuffix(".exe") == "mspaint"


def _is_popup_host_title(title: str) -> bool:
    return str(title or "").strip().lower() == "pop-uphost"


def _split_paint_title(title: str) -> tuple[str, str] | None:
    """Split '<document> - <app>' or '<document> — <app>' across locales."""
    raw = str(title or "").strip()
    if not raw or _is_popup_host_title(raw):
        return None
    for sep in (" - ", " — "):
        if sep in raw:
            doc, app = raw.rsplit(sep, 1)
            if doc.strip() and app.strip():
                return doc.strip(), app.strip()
    return None


def _is_paint_window_title(title: str, process: str = "") -> bool:
    if process and not _is_mspaint_process(process):
        return False
    raw = str(title or "").strip()
    if not raw or _is_popup_host_title(raw):
        return False
    if raw.lower() in _SAVE_AS_TITLES or raw.lower() in _RESIZE_DIALOG_TITLES:
        return False
    return _split_paint_title(raw) is not None


def _is_untitled_paint_title(title: str) -> bool:
    parts = _split_paint_title(title)
    if not parts:
        return False
    doc = parts[0].lstrip("*").strip().lower()
    return doc in _UNTITLED_STEMS


def custom_stroke_goal(
    strokes: Any,
    *,
    intent: str = "draw custom strokes",
    colour: str = "",
    tool: str = "Pencil",
    brush_size: int | str = 0,
    save_as: str | None = None,
    existing: bool = False,
) -> PaintGoal:
    """Build a PaintGoal for arbitrary normalized [0.0..1.0] polylines/freehand strokes."""
    norm = normalize_strokes(strokes)
    col = str(colour or "").strip().lower()
    if col and col not in _COLOURS:
        raise Blocked(f"Unsupported colour '{colour}'.")
    resolved_tool = (str(tool or "").strip().title() or "Pencil")
    if resolved_tool == "Brush":
        resolved_tool = "Brushes"
    if resolved_tool not in {"Pencil", "Brushes"}:
        raise Blocked("Custom freehand strokes require the Pencil or Brushes tool.")
    px = normalize_brush_size(brush_size)
    name = _safe_image_name(save_as, "nikki-drawing.png") if save_as else ""
    fmt = SUPPORTED_IMAGE_FORMATS[Path(name).suffix.lower()] if name else ""
    return PaintGoal(
        intent,
        f"{'Saved' if name else 'Visible'} custom stroke drawing",
        (("existing Paint window",) if existing else (("new document" if name else "untitled document"), "white canvas")),
        ("no overwrite", "Desktop only") if name else ("leave open",),
        (name,) if name else (),
        (f"readable {fmt}", "matches strokes") if name else ("visible strokes",),
        "write" if name else "input",
        ("Paint",),
        shape="custom",
        tool=resolved_tool,
        colour=col,
        existing=existing,
        mode="add" if existing else "draw",
        element="custom",
        strokes=norm,
        brush_size=px,
        image_format=fmt,
    )


def resize_goal(width: int, height: int, *, intent: str = "") -> PaintGoal:
    """Build a PaintGoal for resizing the Paint canvas via Ctrl+W."""
    w, h = validate_resize(width, height)
    return PaintGoal(
        intent or f"resize canvas to {w}x{h}",
        f"Paint canvas resized to {w}x{h}",
        ("existing Paint window",),
        ("verify bounds", "approval required"),
        (),
        (f"canvas {w}x{h}",),
        "input",
        ("Paint",),
        shape="canvas",
        tool="",
        colour="",
        existing=True,
        mode="resize",
        resize=(w, h),
    )


def crop_goal(rect: Any = None, *, intent: str = "crop canvas") -> PaintGoal:
    """Build a PaintGoal for cropping the active selection or a normalized region."""
    norm_rect = validate_crop_rect(rect) if rect is not None else None
    return PaintGoal(
        intent,
        "Paint canvas cropped",
        ("existing Paint window",),
        ("verify bounds", "approval required"),
        (),
        ("canvas cropped",),
        "input",
        ("Paint",),
        shape="canvas",
        tool="Select" if norm_rect is not None else "",
        colour="",
        existing=True,
        mode="crop",
        crop=norm_rect,
    )


def _paint_session_active(session: Any = None) -> bool:
    if session is not None:
        return bool(session)
    try:
        from nikki.agent import session_tracker

        s = session_tracker.shared().get("paint")
        return s is not None and s.status != "closed"
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.skills.paint:648", _nikki_exc)
        return False


def _colour_match_ratio(image: Image.Image, box: tuple[int, int, int, int], colour: str) -> float:
    """Fraction of pixels inside `box` that match the requested Paint colour."""
    x, y, w, h = box
    crop = image.convert("RGB").crop((max(0, x), max(0, y), min(image.width, x + w), min(image.height, y + h)))
    pixels = list(crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata())
    if not pixels:
        return 0.0
    hits = 0
    for r, g, b in pixels:
        if colour == "red" and r > 150 and r - max(g, b) > 40:
            hits += 1
        elif colour == "green" and g > 120 and g - max(r, b) > 25:
            hits += 1
        elif colour == "blue" and b > 120 and b - max(r, g) > 25:
            hits += 1
        elif colour == "yellow" and r > 180 and g > 160 and b < 110:
            hits += 1
        elif colour == "orange" and r > 180 and 70 <= g <= 185 and b < 90:
            hits += 1
        elif colour == "brown" and 80 <= r <= 180 and 40 <= g <= 120 and b < 80:
            hits += 1
        elif colour == "black" and r < 80 and g < 80 and b < 80:
            hits += 1
    return hits / len(pixels)


def _image_diff_fraction(before: Image.Image, after: Image.Image) -> float:
    if before.size != after.size:
        return 1.0
    diff = ImageChops.difference(before.convert("L"), after.convert("L"))
    hist = diff.histogram()
    total = sum(hist) or 1
    changed = sum(hist[12:])
    return changed / total


def understand(
    text: str,
    *,
    session: Any = None,
    strokes: Any = None,
    brush_size: int | str = 0,
    save_as: str | None = None,
    colour: str = "",
    tool: str = "",
) -> PaintGoal:
    raw = str(text or "").strip()
    cleaned = " ".join(re.sub(r"[,;]|\bthen\b", " ", raw, flags=re.I).split()).rstrip(".!?")
    cleaned = re.sub(r"^(?:(?:hey )?nikki )?(?:(?:can|could|would) you )?(?:please )?", "", cleaned, flags=re.I)
    after_return = re.sub(
        r"^(?:go back to|return to|switch back to|back to)\s+(?:the\s+|my\s+)?(?:microsoft\s+)?paint\s+(?:and\s+)?",
        "",
        cleaned,
        flags=re.I,
    )
    returned_to_paint = after_return != cleaned
    cleaned = after_return
    cleaned = re.sub(r"\s+dot\s+p\s*n\s*g$", ".png", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+dot\s+j\s*p\s*e?\s*g$", lambda m: ".jpeg" if "e" in m.group(0).lower() else ".jpg", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+dot\s+b\s*m\s*p$", ".bmp", cleaned, flags=re.I)
    has_paint_name = bool(
        returned_to_paint or re.search(r"(?:^(?:open|launch|start|use)|\bin) (?:microsoft )?paint(?: |$)", cleaned, re.I)
    )
    has_session = _paint_session_active(session)

    # 0. Explicit arbitrary normalized polylines / freehand strokes.
    if strokes is not None:
        return custom_stroke_goal(
            strokes,
            intent=raw or "draw custom strokes",
            colour=colour,
            tool=tool or "Pencil",
            brush_size=brush_size,
            save_as=save_as,
            existing=bool(has_session and not re.search(r"^(?:open|launch|start) ", cleaned, re.I)),
        )

    # 0b. Resize canvas ("resize canvas to 800x600 in Paint", "resize image to 1024 by 768").
    resize_m = re.fullmatch(
        r"resize(?: (?:the )?(?:canvas|image|drawing|picture))? to (?P<w>\d{1,5})\s*(?:x|by|×)\s*(?P<h>\d{1,5})(?: px| pixels)?(?: in (?:microsoft )?paint)?",
        cleaned,
        re.I,
    )
    if resize_m and (has_paint_name or has_session):
        return resize_goal(int(resize_m["w"]), int(resize_m["h"]), intent=f"resize canvas to {int(resize_m['w'])}x{int(resize_m['h'])}")

    # 0c. Crop canvas/selection ("crop canvas in Paint", "crop selection in Paint").
    crop_m = re.fullmatch(
        r"crop(?: (?:the )?(?:canvas|image|drawing|picture|selection))?(?: in (?:microsoft )?paint)?",
        cleaned,
        re.I,
    )
    if crop_m and (has_paint_name or has_session):
        return crop_goal()

    # 1. Undo / Redo inside active Paint session or explicitly in Paint.
    undo_m = re.fullmatch(
        r"(?P<verb>undo|redo)(?: (?:it|that|(?:the )?(?:last|previous) (?:change|action|stroke|step|edit)))?(?: in (?:microsoft )?paint)?",
        cleaned,
        re.I,
    )
    if undo_m and (has_paint_name or has_session):
        mode = undo_m["verb"].lower()
        return PaintGoal(
            f"{mode} in Paint",
            f"Previous canvas state after {mode}",
            ("existing Paint window",),
            ("verify canvas changed", "leave open"),
            (),
            ("canvas updated",),
            "input",
            ("Paint",),
            shape="house",
            tool="",
            colour="",
            existing=True,
            mode=mode,
        )

    # 2. Recolour an existing element ("change the roof to red", "make the roof blue").
    recolour_m = re.fullmatch(
        rf"(?:change|set|paint|colour|color|make) (?:the )?(?P<el>roof|house|door|tree|sun)"
        rf"(?: colou?r)? (?:to )?(?P<colour>{_COLOUR_WORDS})(?: in (?:microsoft )?paint)?",
        cleaned,
        re.I,
    )
    if recolour_m and (has_paint_name or has_session):
        el = recolour_m["el"].lower()
        colour_val = recolour_m["colour"].lower()
        return PaintGoal(
            f"change {el} to {colour_val}",
            f"{el.title()} filled with {colour_val}",
            ("existing Paint drawing",),
            ("reuse open Paint window", "verify colour pixels"),
            (),
            (f"{colour_val} pixels in {el}",),
            "input",
            ("Paint",),
            shape=el,
            tool="Fill with color",
            colour=colour_val,
            existing=True,
            mode="recolour",
            element=el,
        )

    # 3. Add text label to the existing drawing.
    text_m = re.fullmatch(
        r"(?:add|write|put) (?:the )?text [\"']?(?P<label>[^\"']{1,40}?)[\"']?"
        r"(?: (?:to|on|onto|below|above) (?:the |that |this )?(?:drawing|picture|house|canvas|it))?"
        r"(?: in (?:microsoft )?paint)?",
        cleaned,
        re.I,
    )
    if text_m and (has_paint_name or has_session):
        label = text_m["label"].strip()
        return PaintGoal(
            f"add text '{label}'",
            f"Visible text '{label}' in Paint",
            ("existing Paint window",),
            ("reuse open Paint window", "verify ink change"),
            (),
            ("canvas updated with text",),
            "input",
            ("Paint",),
            shape="text",
            tool="Text",
            colour="",
            existing=True,
            mode="text",
            text=label,
        )

    # 4. Save / Export existing drawing (.png, .jpg, .jpeg, .bmp).
    existing_save = re.fullmatch(
        rf"(?:save|export) the existing (?P<shape>line|triangle|house|tree|sun) in paint as (?P<name>[a-z0-9][a-z0-9_-]{{0,59}}\.{_EXT_PATTERN})",
        cleaned.strip(),
        re.I,
    )
    generic_save = re.fullmatch(
        rf"(?:save|export)(?: (?:it|the drawing|this drawing|my drawing|the picture|the work))?"
        rf"(?: as (?P<name>[a-z0-9][a-z0-9_-]{{0,59}}(?:\.{_EXT_PATTERN})?))?"
        rf"(?: (?:on|to) (?:the )?desktop)?(?: in (?:microsoft )?paint)?",
        cleaned,
        re.I,
    )
    if existing_save:
        shape = existing_save["shape"].lower()
        name = _safe_image_name(existing_save["name"], f"nikki-{shape}.png")
        fmt = SUPPORTED_IMAGE_FORMATS[Path(name).suffix.lower()]
        return PaintGoal(
            f"save existing {shape}",
            f"Saved {shape} drawing",
            ("one untitled drawing", "visible matching strokes"),
            ("no overwrite", "Desktop only"),
            (name,),
            (f"readable {fmt}", f"matches {shape}"),
            "write",
            ("Paint",),
            shape,
            "",
            "",
            True,
            mode="save",
            image_format=fmt,
        )
    if generic_save and (has_paint_name or has_session) and ("drawing" in cleaned.lower() or "picture" in cleaned.lower() or generic_save["name"] or has_paint_name or cleaned.lower() in ("save it", "export it")):
        name = _safe_image_name(generic_save["name"], "nikki-drawing.png")
        fmt = SUPPORTED_IMAGE_FORMATS[Path(name).suffix.lower()]
        return PaintGoal(
            "save drawing",
            "Saved Paint drawing",
            ("existing Paint window",),
            ("no overwrite", "Desktop only"),
            (name,),
            (f"readable {fmt}",),
            "write",
            ("Paint",),
            shape="house",
            tool="",
            colour="",
            existing=True,
            mode="save",
            image_format=fmt,
        )

    # 5. Add an element beside/to the existing drawing ("add a tree beside it", "add a sun").
    add_m = re.fullmatch(
        rf"(?:add|draw|put) (?:me )?(?:an? )?(?:small |little )?"
        rf"(?:(?P<size>{_BRUSH_SIZE_WORD_PATTERN}|\d{{1,2}}\s*px) )?"
        rf"(?:(?P<colour>{_COLOUR_WORDS}) )?"
        rf"(?P<shape>{_SHAPE_WORDS})"
        rf"(?: (?:beside|next to|near|by|above|on|to) (?:it|that|this|the (?:house|drawing|tree|picture)))?"
        rf"(?: in (?:microsoft )?paint)?",
        cleaned,
        re.I,
    )
    if add_m and (cleaned.lower().startswith(("add ", "put ")) or "beside" in cleaned.lower() or "next to" in cleaned.lower() or (not has_paint_name and has_session)) and (has_paint_name or has_session):
        shape = add_m["shape"].lower()
        colour_val = (add_m["colour"] or ("yellow" if shape == "sun" else "black")).lower()
        px = normalize_brush_size(brush_size or add_m["size"])
        return PaintGoal(
            f"add {shape}",
            f"Visible {colour_val + ' ' if colour_val else ''}{shape} added to existing Paint drawing",
            ("existing Paint window", "open canvas space"),
            ("reuse open Paint window", "leave open"),
            (),
            (f"visible {shape}",),
            "input",
            ("Paint",),
            shape=shape,
            tool=_TOOLS[shape],
            colour=colour_val,
            existing=True,
            mode="add",
            element=shape,
            brush_size=px,
        )

    # 6. Original draw/create command (including natural phrasings, optional brush size & export format).
    if not has_paint_name and not has_session and not re.search(r"\bhouse drawing\b", cleaned, re.I):
        raise Blocked("Please name Paint in the drawing request.")
    reuse_existing = bool(has_session and not re.search(r"^(?:open|launch|start) ", cleaned, re.I))
    stripped = re.sub(r"\bin (?:microsoft )?paint\b", "", cleaned, count=1, flags=re.I)
    stripped = " ".join(stripped.split())
    match = re.fullmatch(
        rf"(?:(?:open|launch|start|use) (?:microsoft )?paint (?:and |to )?)?"
        rf"(?:use (?:the |a )?(?:(?P<first_size>{_BRUSH_SIZE_WORD_PATTERN}|\d{{1,2}}\s*px) )?(?P<first>pencil|brush|line|rectangle|oval|triangle)(?: tool)? (?:to |and )?)?"
        rf"(?:draw|make|create) (?:me )?(?:an? )?(?:simple |small |little )?"
        rf"(?:(?P<size>{_BRUSH_SIZE_WORD_PATTERN}|\d{{1,2}}\s*px) )?"
        rf"(?:(?P<colour>{_COLOUR_WORDS}) )?"
        rf"(?P<shape>{_SHAPE_WORDS})(?: drawing)?"
        rf"(?: in (?P<tail_colour>{_COLOUR_WORDS}))?"
        rf"(?: (?:with|using) (?:the |a )?(?:(?P<last_size>{_BRUSH_SIZE_WORD_PATTERN}|\d{{1,2}}\s*px) )?(?P<last>pencil|brush|line|rectangle|oval|triangle)(?: tool)?)?"
        rf"(?P<save> (?:and )?(?:save|export)(?: it| the drawing)?(?: as (?P<name>[a-z0-9][a-z0-9_-]{{0,59}}(?:\.{_EXT_PATTERN})?))?"
        rf"(?: (?:on|to) (?:the )?desktop)?)?",
        stripped,
        re.I,
    )
    if not match:
        # 7. Freeform universal drawing request (e.g. "open Paint and draw a city").
        # Reject compound multi-app actions such as "then email it" or "and delete".
        if re.search(
            r"\bthen\b\s+(?:email|send|mail|delete|remove|upload|download|run|execute|post|message|open|close|browse|search)\b",
            raw,
            re.I,
        ):
            raise Blocked("Please give one Paint drawing request at a time.")
        freeform = re.fullmatch(
            rf"(?:(?:open|launch|start|use) (?:microsoft )?paint (?:and |to )?)?"
            rf"(?:use (?:the |a )?(?:(?P<first_size>{_BRUSH_SIZE_WORD_PATTERN}|\d{{1,2}}\s*px) )?(?P<first>pencil|brush)(?: tool)? (?:to |and )?)?"
            rf"(?:draw|make|create|sketch|paint) (?:me )?(?:an? )?(?:simple |small |little |quick )?"
            rf"(?:(?P<size>{_BRUSH_SIZE_WORD_PATTERN}|\d{{1,2}}\s*px) )?"
            rf"(?:(?P<colour>{_COLOUR_WORDS}) )?"
            rf"(?P<subject>[a-z0-9][a-z0-9 -]{{0,48}}?)"
            rf"(?: in (?P<tail_colour>{_COLOUR_WORDS}))?"
            rf"(?: (?:with|using) (?:the |a )?(?:(?P<last_size>{_BRUSH_SIZE_WORD_PATTERN}|\d{{1,2}}\s*px) )?(?P<last>pencil|brush)(?: tool)?)?"
            rf"(?P<save> (?:and )?(?:save|export)(?: it| the drawing)?(?: as (?P<name>[a-z0-9][a-z0-9_-]{{0,59}}(?:\.{_EXT_PATTERN})?))?"
            rf"(?: (?:on|to) (?:the )?desktop)?)?",
            stripped,
            re.I,
        )
        if not freeform:
            raise Blocked(
                "Please describe what to draw in Paint (for example, 'draw a city in Paint' or 'draw a red circle in Paint')."
            )
        subject = " ".join(freeform["subject"].strip().split())
        subject_words = subject.lower().split()
        forbidden_verbs = {
            "email", "send", "mail", "delete", "remove", "upload", "download",
            "run", "execute", "install", "click", "browse", "search", "message", "post",
        }
        if not subject or len(subject_words) > 6 or any(w in forbidden_verbs for w in subject_words):
            raise Blocked("Please give a single drawing subject for Paint.")
        if freeform["first"] and freeform["last"]:
            raise Blocked("Please specify one compatible Paint tool.")
        colour_val = (colour or freeform["colour"] or freeform["tail_colour"] or "").lower()
        resolved_tool = (tool or freeform["first"] or freeform["last"] or "Pencil").title()
        if resolved_tool == "Brush":
            resolved_tool = "Brushes"
        if resolved_tool not in {"Pencil", "Brushes"}:
            raise Blocked("Freeform drawings require the Pencil or Brushes tool.")
        px = normalize_brush_size(brush_size or freeform["size"] or freeform["first_size"] or freeform["last_size"])
        save = bool(freeform["save"] or save_as)
        slug = re.sub(r"[^a-z0-9]+", "-", subject.lower()).strip("-")[:40] or "drawing"
        name = _safe_image_name(save_as or freeform["name"], f"nikki-{slug}.png") if save else ""
        fmt = SUPPORTED_IMAGE_FORMATS[Path(name).suffix.lower()] if name else ""
        return PaintGoal(
            f"draw {subject}",
            f"{'Saved' if save else 'Visible'} {colour_val + ' ' if colour_val else ''}{subject} drawing",
            (("existing Paint window" if reuse_existing else ("new document" if save else "untitled document")), "white canvas"),
            ("no overwrite", "Desktop only") if save else ("leave open",),
            (name,) if save else (),
            (f"readable {fmt}", f"matches {subject}") if save else (f"visible {subject}",),
            "write" if save else "input",
            ("Paint",),
            shape="freeform",
            tool=resolved_tool,
            colour=colour_val,
            existing=reuse_existing,
            mode="draw",
            element="freeform",
            brush_size=px,
            image_format=fmt,
            prompt=raw,
        )
    shape = match["shape"].lower()
    colour_val = (colour or match["colour"] or match["tail_colour"] or "").lower()
    resolved_tool = (tool or match["first"] or match["last"] or "").title()
    if resolved_tool == "Brush":
        resolved_tool = "Brushes"
    if match["first"] and match["last"] or resolved_tool and resolved_tool not in {_TOOLS[shape], "Pencil", "Brushes"}:
        raise Blocked("Please specify one compatible Paint tool.")
    if shape in {"oval", "circle"} and resolved_tool in {"Pencil", "Brushes"}:
        raise Blocked("I can draw that curve with Paint's Oval tool.")
    px = normalize_brush_size(brush_size or match["size"] or match["first_size"] or match["last_size"])
    save = bool(match["save"] or save_as)
    name = _safe_image_name(save_as or match["name"], f"nikki-{shape}.png") if save else ""
    fmt = SUPPORTED_IMAGE_FORMATS[Path(name).suffix.lower()] if name else ""
    return PaintGoal(
        f"draw {shape}",
        f"{'Saved' if save else 'Visible'} {colour_val + ' ' if colour_val else ''}{shape} drawing",
        (("existing Paint window" if reuse_existing else ("new document" if save else "untitled document")), "white canvas"),
        ("no overwrite", "Desktop only") if save else ("leave open",),
        (name,) if save else (),
        (f"readable {fmt}", f"matches {shape}") if save else (f"visible {shape}",),
        "write" if save else "input",
        ("Paint",),
        shape,
        resolved_tool or _TOOLS[shape],
        colour_val,
        reuse_existing,
        mode="draw",
        element=shape,
        brush_size=px,
        image_format=fmt,
    )


def segment(line, box):
    x, y, width = box[:3]
    height = box[3] if len(box) > 3 else width
    return tuple(round(x + n * width / 100 if i % 2 == 0 else y + n * height / 100) for i, n in enumerate(line))


def ink_present(gray, line):
    x, y, end_x, end_y = line
    if not (0 <= min(x, end_x) <= max(x, end_x) < gray.width and 0 <= min(y, end_y) <= max(y, end_y) < gray.height):
        return False
    hits = 0
    for i in range(2, 19):
        a, b = round(x + (end_x - x) * i / 20), round(y + (end_y - y) * i / 20)
        region = gray.crop((max(0, a - 3), max(0, b - 3), min(gray.width, a + 4), min(gray.height, b + 4)))
        hits += region.getextrema()[0] < 150
    return hits >= 15


def ink_map(image, colour):
    """Only matching pixels count as ink when a colour was requested."""
    if not colour:
        return image.convert("L")
    rgb = image.convert("RGB")
    channels = list(rgb.split())
    if colour == "black":
        return ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2])
    if colour in ("red", "green", "blue"):
        channel = channels.pop(("red", "green", "blue").index(colour))
        contrast = ImageChops.subtract(channel, ImageChops.lighter(*channels))
        return contrast.point(lambda v: 0 if v > 28 else 255)
    r, g, b = channels
    if colour == "yellow":
        warm = ImageChops.darker(r, g)
        contrast = ImageChops.subtract(warm, b)
        return contrast.point(lambda v: 0 if v > 40 else 255)
    if colour == "orange":
        diff_rb = ImageChops.subtract(r, b)
        mask = ImageChops.darker(diff_rb, g)
        return mask.point(lambda v: 0 if v > 40 else 255)
    if colour == "brown":
        gray = rgb.convert("L")
        return gray.point(lambda v: 0 if 35 <= v <= 165 else 255)
    return rgb.convert("L")


def matches_image(
    path: Path,
    lines,
    colour="",
    ratio=1.0,
    *,
    expected_format: str | None = None,
) -> bool:
    """Verify saved PNG/JPEG/BMP format, bounds, stroke coverage and negative space."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 32_000_000:
            return False
        fmt = (expected_format or SUPPORTED_IMAGE_FORMATS.get(path.suffix.lower()) or "").upper()
        if fmt not in ("PNG", "JPEG", "BMP"):
            return False
        with Image.open(path, formats=[fmt]) as image:
            if (image.format or "").upper() != fmt:
                return False
            if image.width * image.height > MAX_CANVAS_PIXELS or getattr(image, "is_animated", False):
                return False
            rgba = image.convert("RGBA")
            white = Image.new("RGB", image.size, "white")
            white.paste(rgba, mask=rgba.getchannel("A"))
            gray = ink_map(white, colour)
        bounds = gray.point(lambda v: 255 if v < 150 else 0).getbbox()
        if not bounds:
            return False
        crop = gray.crop(bounds)
        if min(crop.size) < 40 or not 0.85 < crop.width / crop.height / ratio < 1.15:
            return False
        # Check coverage at the saved resolution, preserving thin lines.
        ink = crop.point(lambda v: 255 if v < 150 else 0)
        mask = Image.new("L", (101, 101))
        draw = ImageDraw.Draw(mask)
        for line in lines:
            coords = tuple(
                round(v * ((crop.width if i % 2 == 0 else crop.height) - 1) / 100) for i, v in enumerate(line)
            )
            if not ink_present(crop, coords):
                return False
            draw.line(line, fill=255, width=15)
        extra = ImageChops.subtract(ink, mask.resize(ink.size))
        tolerance = 0.08 if fmt == "JPEG" else 0.04
        return extra.histogram()[255] < tolerance * ink.histogram()[255]
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def matches_png(path: Path, lines, colour="", ratio=1.0) -> bool:
    """Normalize by ink bounds and require both stroke coverage and clean negative space."""
    return matches_image(path, lines, colour, ratio, expected_format="PNG")


def control(data, name, kind, aid=None):
    found = {
        (e.get("automation_id"), tuple(e["rect"]))
        for e in data.get("elements", ())
        if e.get("control_type") == kind
        and e.get("name") == name
        and e.get("enabled")
        and e.get("rect")
        and (aid is None or e.get("automation_id") == aid)
    }
    if len(found) != 1:
        raise Pending(f"Cannot identify a unique {name} control.")
    return next(iter(found))


def _has_save_as_controls(data) -> bool:
    try:
        control(data, "File name:", "Edit", "1001")
        control(data, "Save", "Button", "1")
        return True
    except Pending:
        return False


def resize_controls(data):
    """Locate UIA controls in Paint's Resize and Skew (Ctrl+W) dialog."""
    elements = data.get("elements", ())

    def _find_one(pred, label):
        matches = {
            (e.get("name"), e.get("automation_id"), tuple(e["rect"])): e
            for e in elements
            if e.get("enabled") and e.get("rect") and pred(e)
        }
        if len(matches) != 1:
            raise Pending(f"Cannot identify a unique {label} control in Resize dialog.")
        return next(iter(matches.values()))

    pixels = _find_one(
        lambda e: e.get("control_type") == "RadioButton"
        and (str(e.get("name") or "").strip().lower() == "pixels" or "pixels" in str(e.get("automation_id") or "").lower()),
        "Pixels",
    )
    horiz = _find_one(
        lambda e: e.get("control_type") == "Edit"
        and (
            "horizontal" in str(e.get("name") or "").lower()
            or "horizontal" in str(e.get("automation_id") or "").lower()
        ),
        "Horizontal",
    )
    vert = _find_one(
        lambda e: e.get("control_type") == "Edit"
        and (
            "vertical" in str(e.get("name") or "").lower()
            or "vertical" in str(e.get("automation_id") or "").lower()
        ),
        "Vertical",
    )
    ok_btn = _find_one(
        lambda e: e.get("control_type") == "Button"
        and (str(e.get("name") or "").strip().upper() == "OK" or str(e.get("automation_id") or "") == "1"),
        "OK",
    )
    return pixels, horiz, vert, ok_btn


def _has_resize_controls(data) -> bool:
    try:
        resize_controls(data)
        return True
    except Pending:
        return False


def size_action(
    data,
    target,
    brush_size: int,
    stage: str = "draw",
    *,
    menu_open: bool = False,
) -> Proposal | None:
    """Return a Proposal to select Paint brush/stroke size, or None if already active.

    Falls back gracefully with Pending when the Size control or requested option is missing.
    """
    px = normalize_brush_size(brush_size)
    if not px:
        return None
    elements = data.get("elements", ())
    option_re = re.compile(rf"^\s*{px}\s*(?:px|pixels?|pt)?\s*$", re.I)
    option_matches = [
        e
        for e in elements
        if e.get("enabled")
        and e.get("rect")
        and e.get("control_type") in ("ListItem", "MenuItem", "RadioButton", "Button")
        and option_re.fullmatch(str(e.get("name") or ""))
    ]
    if len(option_matches) == 1:
        opt = option_matches[0]
        states = tuple(opt.get("states") or ())
        if "selected" in states or "checked" in states:
            return None
        identity = (opt.get("automation_id"), tuple(opt["rect"]))
        return Proposal(
            stage,
            "app_click",
            {"window": target[2], "control": opt["name"]},
            f"Brush size {px}px selected",
            target + (identity,),
        )
    if len(option_matches) > 1:
        raise Pending(f"Cannot identify a unique {px}px size option in Paint.")
    if menu_open:
        raise Pending(f"Paint Size option {px}px is not available.")
    size_buttons = [
        e
        for e in elements
        if e.get("enabled")
        and e.get("rect")
        and e.get("control_type") in ("Button", "MenuItem", "ComboBox", "SplitButton")
        and (
            str(e.get("name") or "").strip().lower() in {"size", "brush size", "stroke size", "width"}
            or str(e.get("automation_id") or "").strip().lower() in {"size", "brushsize", "strokesize"}
        )
    ]
    if len(size_buttons) != 1:
        raise Pending(f"Cannot identify a unique Paint Size control for {px}px.")
    btn = size_buttons[0]
    identity = (btn.get("automation_id"), tuple(btn["rect"]))
    return Proposal(
        stage,
        "app_click",
        {"window": target[2], "control": btn["name"]},
        "Paint Size menu opened",
        target + (identity,),
    )


def _open_capture(data) -> Image.Image:
    """Open capture directly from `screenshot_path` when available (zero base64 overhead)."""
    shot_path = data.get("screenshot_path")
    if shot_path:
        path = Path(str(shot_path))
        if path.is_file():
            with Image.open(path) as image:
                if tuple(data.get("screenshot_size") or ()) != image.size:
                    raise Pending("Screenshot dimensions changed.")
                return image.copy()
    if not data.get("screenshot_b64"):
        raise Pending("The Paint screenshot is missing.")
    with Image.open(io.BytesIO(base64.b64decode(data["screenshot_b64"], validate=True))) as image:
        if tuple(data.get("screenshot_size") or ()) != image.size:
            raise Pending("Screenshot dimensions changed.")
        return image.copy()


def frame(data, colour=""):
    try:
        image = _open_capture(data)
        try:
            return ink_map(image, colour)
        finally:
            image.close()
    except Pending:
        raise
    except (ValueError, OSError) as exc:
        raise Pending("Could not decode the Paint screenshot.") from exc


def _canvas_element_regions(data) -> set[tuple[int, ...]]:
    return {
        tuple(e["rect"])
        for e in data.get("elements", ())
        if e.get("enabled")
        and e.get("rect")
        and (
            str(e.get("name") or "").lower() in {"canvas", "drawing canvas"}
            or str(e.get("automation_id") or "").lower() in {"canvas", "drawingcanvas"}
        )
    }


def _canvas_is_blank(data) -> bool:
    """Best-effort blank canvas confirmation for locale-resilient Paint open checks."""
    try:
        gray = frame(data)
    except Pending:
        return False
    w, h = gray.size
    if w < 120 or h < 120:
        return False
    regions = _canvas_element_regions(data)
    if len(regions) > 1:
        return False
    if regions and data.get("active_window", {}).get("rect"):
        x, y, r, b = data["active_window"]["rect"]
        left, top, right, bottom = next(iter(regions))
        if r > x and b > y:
            left = max(0, round((left - x) * w / (r - x)))
            right = min(w, round((right - x) * w / (r - x)))
            top = max(0, round((top - y) * h / (b - y)))
            bottom = min(h, round((bottom - y) * h / (b - y)))
        else:
            left, top, right, bottom = w // 8, max(h // 3, 120), w * 7 // 8, h * 9 // 10
    else:
        left, top, right, bottom = w // 8, max(h // 3, 120), w * 7 // 8, h * 9 // 10
    if right - left < 80 or bottom - top < 80:
        return False
    return gray.crop((left + 8, top + 8, right - 8, bottom - 8)).getextrema()[0] > 235


def drawing_area(data, gray, expected=()):
    """Locate a white patch or re-identify an existing design in the same canvas."""
    x, y, r, b = data["active_window"]["rect"]
    regions = _canvas_element_regions(data)
    if len(regions) > 1:
        raise Pending("More than one canvas is visible.")
    w, h = gray.size
    if regions:
        left, top, right, bottom = regions.pop()
        left, right = max(0, round((left - x) * w / (r - x))), min(w, round((right - x) * w / (r - x)))
        top, bottom = max(0, round((top - y) * h / (b - y))), min(h, round((bottom - y) * h / (b - y)))
    else:
        left, top, right, bottom = w // 16, max(h // 3, 170), w * 15 // 16, h * 9 // 10
    size = min(right - left, bottom - top, 320)
    if size >= 120:
        for cx in ((left + right) // 2, left + size // 2):
            for cy in ((top + bottom) // 2, top + size // 2):
                half = size * 2 // 5
                box = cx - half + 10, cy - half + 10, 2 * half - 20
                if expected:
                    if all(ink_present(gray, segment(line, box)) for line in expected):
                        return box
                elif gray.crop((cx - half, cy - half, cx + half, cy + half)).getextrema()[0] > 235:
                    return box
        if not expected:
            # Slide a bounded grid across the canvas (and step down size if crowded)
            # to find an unobstructed white patch around prior strokes or overlays.
            sizes = [size]
            if size > 200:
                sizes.append(200)
            if size > 160:
                sizes.append(160)
            seen: set[tuple[int, int, int]] = set()
            for cand_size in sizes:
                half = cand_size * 2 // 5
                step = max(24, cand_size // 4)
                min_cx, max_cx = left + half, right - half
                min_cy, max_cy = top + half, bottom - half
                if min_cx > max_cx or min_cy > max_cy:
                    continue
                for cy in range(min_cy, max_cy + 1, step):
                    for cx in range(min_cx, max_cx + 1, step):
                        key = (cx, cy, half)
                        if key in seen:
                            continue
                        seen.add(key)
                        if gray.crop((cx - half, cy - half, cx + half, cy + half)).getextrema()[0] > 235:
                            return cx - half + 10, cy - half + 10, 2 * half - 20
    if expected:
        raise Pending("The expected drawing could not be identified. Nothing was redrawn.")
    raise Pending("No unobstructed white drawing area was found.")


def _point_to_screen(data, x: float, y: float, *, native: bool = False) -> tuple[int, int]:
    left, top, right, bottom = data["active_window"]["rect"]
    w, h = data["screenshot_size"]
    nx, ny = left + x * (right - left) / w, top + y * (bottom - top) / h
    monitors = [
        m
        for m in data["monitors"]
        if m["native_rect"][0] <= nx < m["native_rect"][2] and m["native_rect"][1] <= ny < m["native_rect"][3]
    ]
    if len(monitors) != 1:
        raise Pending("Ambiguous monitor scaling.")
    if native:
        return (round(nx), round(ny))
    m = monitors[0]
    gx, gy, rx, by = m["logical_rect"]
    lx, ly = dpi.native_to_logical(nx, ny, [(gx, gy, rx - gx, by - gy, m["scale"])])
    return (round(lx), round(ly))


def screen_points(data, stroke, *, native: bool = False):
    points = []
    for x, y in (stroke[:2], stroke[2:]):
        px, py = _point_to_screen(data, x, y, native=native)
        points.extend((px, py))
    return points


def map_polyline_screen_points(
    data,
    polyline: tuple[tuple[float, float], ...],
    box: tuple[int, ...],
    *,
    native: bool = False,
) -> list[list[int]]:
    """Map an arbitrary normalized [0..1] polyline onto native or logical screen points."""
    canvas_pts = map_normalized_stroke(polyline, box)
    return [list(_point_to_screen(data, cx, cy, native=native)) for cx, cy in canvas_pts]


def logical_points(data, stroke):
    return screen_points(data, stroke, native=False)


def _decode_rgb(data) -> Image.Image:
    try:
        image = _open_capture(data)
        try:
            return image.convert("RGB")
        finally:
            image.close()
    except Pending:
        raise
    except (ValueError, OSError) as exc:
        raise Pending("Could not decode the Paint screenshot.") from exc


def _open_beside_box(gray, existing_box, shape: str):
    """Find an unobstructed white area beside/above the existing drawing."""
    w, h = gray.size
    min_top = max(h // 4, 140)
    candidates = []
    if existing_box:
        ex, ey, ew = existing_box[:3]
        eh = existing_box[3] if len(existing_box) > 3 else ew
        side = max(72, min(140, round(ew * 0.65)))
        if shape == "sun":
            candidates.extend([
                (ex + ew + 24, max(min_top, ey - 20), side),
                (max(24, ex - side - 24), max(min_top, ey - 20), side),
                (ex + ew // 2, max(min_top, ey - side - 12), side),
            ])
        else:
            candidates.extend([
                (ex + ew + 20, ey + max(0, eh - side), side),
                (max(20, ex - side - 20), ey + max(0, eh - side), side),
            ])
    size = min(120, max(72, min(w, h) // 4))
    candidates.extend([
        (w * 3 // 4 - size // 2, h // 2 - size // 2, size),
        (w // 4 - size // 2, h // 2 - size // 2, size),
        (w * 3 // 4 - size // 2, min_top + 16, size),
    ])
    for x, y, s in candidates:
        if x >= 12 and y >= min_top and x + s < w - 12 and y + s < h - 12:
            if gray.crop((x, y, x + s, y + s)).getextrema()[0] > 230:
                return (x, y, s, s)
    return None


_LIVE_CORRECTION_COLOUR_RE = re.compile(
    rf"^(?:no[, ]+)?(?:please\s+)?(?:make|change|set|paint|fill|colou?r|use)\s+"
    rf"(?:the\s+(?P<element>roof|house|door|tree|sun)|it|this|that|the\s+colou?r|colou?r)?"
    rf"\s*(?:to\s+)?(?P<colour>{_COLOUR_WORDS})\s*(?:please|now)?$",
    re.IGNORECASE,
)
_LIVE_CORRECTION_SCALE_RE = re.compile(
    r"^(?:no[, ]+)?(?:please\s+)?(?:make\s+it|draw\s+it|scale\s+it)?\s*"
    r"(?:a\s+(?:little|bit)\s+)?(?P<dir>smaller|tiny|tinier|bigger|larger)\s*(?:please|now)?$",
    re.IGNORECASE,
)
_LIVE_CORRECTION_BRUSH_RE = re.compile(
    rf"^(?:no[, ]+)?(?:please\s+)?(?:make\s+(?:the\s+)?(?:lines?|brush|stroke)\s+|use\s+(?:a\s+)?)?"
    rf"(?P<word>thicker|thinner|{_BRUSH_SIZE_WORD_PATTERN})(?:\s+(?:brush|line|stroke))?\s*(?:please|now)?$",
    re.IGNORECASE,
)
_LIVE_CORRECTION_REJECT_RE = re.compile(
    r"\b(?:delete|erase|save|close|quit|open|browser|excel|word|file|password|pay|send|and|then)\b",
    re.IGNORECASE,
)


def parse_live_correction(text: str) -> Optional[dict[str, Any]]:
    """Parse a single safe, parameterized live correction for an active Paint task.

    Returns a structured delta dict (colour, scale, or brush_size), or None when
    the utterance is ambiguous, multi-step, destructive, or switches apps.
    """
    raw = " ".join(str(text or "").strip(" .!?").split())
    if not raw or len(raw) > 80 or _LIVE_CORRECTION_REJECT_RE.search(raw):
        return None
    m_col = _LIVE_CORRECTION_COLOUR_RE.fullmatch(raw)
    if m_col:
        colour = m_col.group("colour").lower()
        if colour in _COLOURS:
            out: dict[str, Any] = {"kind": "colour", "colour": colour}
            if m_col.group("element"):
                out["element"] = m_col.group("element").lower()
            return out
    m_scale = _LIVE_CORRECTION_SCALE_RE.fullmatch(raw)
    if m_scale:
        direction = m_scale.group("dir").lower()
        factor = 0.8 if direction in {"smaller", "tiny", "tinier"} else 1.2
        return {"kind": "scale", "factor": factor}
    m_brush = _LIVE_CORRECTION_BRUSH_RE.fullmatch(raw)
    if m_brush:
        word = m_brush.group("word").lower()
        size = 5 if word == "thicker" else 1 if word == "thinner" else _BRUSH_SIZE_WORDS.get(word, 0)
        if size in BRUSH_SIZES:
            return {"kind": "brush_size", "brush_size": size}
    return None


def sample_quadratic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    *,
    steps: int = 16,
) -> tuple[tuple[float, float], ...]:
    """Sample a quadratic Bezier curve in normalized canvas [0.0..1.0] space for `draw_strokes`."""
    n = max(2, min(64, int(steps)))
    pts: list[tuple[float, float]] = []
    for i in range(n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
        pts.append((round(max(0.0, min(1.0, x)), 4), round(max(0.0, min(1.0, y)), 4)))
    return tuple(pts)


def sample_circle_stroke(
    cx: float,
    cy: float,
    radius: float,
    *,
    steps: int = 24,
) -> tuple[tuple[float, float], ...]:
    """Sample a closed circular polyline in normalized canvas [0.0..1.0] space."""
    n = max(8, min(64, int(steps)))
    pts: list[tuple[float, float]] = []
    for i in range(n + 1):
        ang = (2.0 * math.pi * i) / n
        x = cx + radius * math.cos(ang)
        y = cy + radius * math.sin(ang)
        pts.append((round(max(0.0, min(1.0, x)), 4), round(max(0.0, min(1.0, y)), 4)))
    return tuple(pts)


def _scale_lines(lines: tuple, factor: float) -> tuple:
    if not lines:
        return lines
    xs = [x for seg in lines for x in (seg[0], seg[2])]
    ys = [y for seg in lines for y in (seg[1], seg[3])]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    out = []
    for x1, y1, x2, y2 in lines:
        pts = [
            round(max(5.0, min(95.0, cx + (x1 - cx) * factor))),
            round(max(5.0, min(95.0, cy + (y1 - cy) * factor))),
            round(max(5.0, min(95.0, cx + (x2 - cx) * factor))),
            round(max(5.0, min(95.0, cy + (y2 - cy) * factor))),
        ]
        out.append(tuple(pts))
    return tuple(out)


def _scale_strokes(groups: list[dict[str, Any]], factor: float) -> list[dict[str, Any]]:
    if not groups:
        return groups
    xs = [pt[0] for g in groups for pt in g.get("points") or ()]
    ys = [pt[1] for g in groups for pt in g.get("points") or ()]
    if not xs or not ys:
        return groups
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    updated: list[dict[str, Any]] = []
    for g in groups:
        pts = tuple(
            (
                round(max(0.05, min(0.95, cx + (float(px) - cx) * factor)), 4),
                round(max(0.05, min(0.95, cy + (float(py) - cy) * factor)), 4),
            )
            for px, py in (g.get("points") or ())
        )
        updated.append({**g, "points": pts})
    return updated


class Paint:
    process = "mspaint.exe"

    def __init__(self, goal, policy, vision=None, stroke_planner=None):
        self.goal, self.policy, self.vision = goal, policy, vision
        self.stroke_planner = stroke_planner
        self.mode = getattr(goal, "mode", "save" if goal.existing else "draw")
        self.started = self.typed = False
        self.main = self.dialog = self.box = self.hint = None
        self._before_image: Image.Image | None = None
        self._before_size: tuple[int, int] | None = None
        self._recolour_region: tuple[int, int, int, int] | None = None
        self._text_sent = False
        self._hotkey_sent = False
        self._size_menu_open = False
        self._size_selected = False
        self._resize_step = ""
        self._crop_selected = False
        self._stroke_groups: list[dict[str, Any]] = []
        self._active_colour = goal.colour
        self._planned = False
        self._live_scale = 1.0
        self.native_coords = False
        self.inference_s = 0.0
        self.path = files.home() / "Desktop" / goal.outputs[0] if goal.outputs else None
        self.image_format = image_format_for_path(self.path) if self.path else ""
        raw_strokes = getattr(goal, "strokes", ()) or ()
        self.custom_strokes = normalize_strokes(raw_strokes) if raw_strokes else ()
        if self.custom_strokes:
            self.lines = strokes_to_segments(self.custom_strokes)
            self.ratio = 1.0
            self._stroke_groups = [
                {"points": poly, "colour": goal.colour, "tool": goal.tool or "Pencil"}
                for poly in self.custom_strokes
            ]
            self._planned = True
        elif goal.shape == "freeform":
            if self.stroke_planner is None:
                subject = (goal.intent.removeprefix("draw ").strip() or "that")
                raise Blocked(
                    f"Drawing '{subject}' requires an active AI model to plan the strokes, "
                    "and no model is configured or available right now."
                )
            self.lines = ()
            self.ratio = 1.25
        else:
            self.lines = SHAPES.get(goal.shape, ())
            self.ratio = 1.5 if goal.shape in {"rectangle", "oval"} else 1.0
        self.tool = goal.tool
        self.single_shape = (
            (not self.custom_strokes)
            and goal.shape != "freeform"
            and self.tool not in {"Brushes", "Pencil", "Fill with color", "Text", "Select", ""}
        )
        self.confirmed = set()
        self.existing = goal.existing
        self._build_graph()
        self.destination()

    def apply_correction(self, correction: Mapping[str, Any]) -> str:
        """Apply a validated live correction delta in place without dropping the session."""
        kind = str(correction.get("kind") or "")
        if kind == "colour":
            colour = str(correction.get("colour") or "").lower()
            if colour not in _COLOURS:
                raise Blocked(f"Unsupported colour '{colour}'.")
            self._active_colour = colour
            element = str(correction.get("element") or "").lower()
            if element and element in _ELEMENT_POINTS:
                self.goal = replace(self.goal, colour=colour, element=element)
                return f"{element} set to {colour}"
            self.goal = replace(self.goal, colour=colour)
            for grp in self._stroke_groups:
                grp["colour"] = colour
            return f"colour set to {colour}"
        if kind == "scale":
            factor = float(correction.get("factor") or 1.0)
            if not (0.5 <= factor <= 1.5):
                raise Blocked("Scale factor out of safe bounds.")
            next_scale = max(0.5, min(1.5, self._live_scale * factor))
            applied = next_scale / self._live_scale if self._live_scale else factor
            self._live_scale = next_scale
            if self._stroke_groups:
                self._stroke_groups = _scale_strokes(self._stroke_groups, applied)
                self.lines = strokes_to_segments(tuple(g["points"] for g in self._stroke_groups))
            elif self.lines:
                self.lines = _scale_lines(self.lines, applied)
            return f"size adjusted ({round(self._live_scale * 100)}%)"
        if kind == "brush_size":
            size = int(correction.get("brush_size") or 0)
            if size not in BRUSH_SIZES:
                raise Blocked("Unsupported brush size.")
            self.goal = replace(self.goal, brush_size=size)
            self._size_selected = False
            self._size_menu_open = False
            return f"brush size {size}px"
        raise Blocked("Unsupported live Paint correction.")

    def _build_graph(self):
        if self.mode == "save" or (self.existing and self.mode not in ("draw", "add", "recolour", "text", "undo", "redo", "resize", "crop")):
            fmt = self.image_format or "PNG"
            self.graph = (
                Subgoal("focus", (), "One active Paint window", "Confirm existing drawing", 1),
                Subgoal("save", ("focus",), "All strokes visible", f"Verify saved {fmt} geometry", 3),
            )
            return
        if self.mode == "resize":
            w, h = self.goal.resize
            self.graph = (
                Subgoal("focus", (), "Existing Paint window", "Reuse existing Paint session", 1),
                Subgoal("resize", ("focus",), "Resize dialog via Ctrl+W", f"Resize canvas to {w}x{h}", 5),
            )
            return
        if self.mode == "crop":
            est = 4 if self.goal.crop is not None else 2
            self.graph = (
                Subgoal("focus", (), "Existing Paint window", "Reuse existing Paint session", 1),
                Subgoal("crop", ("focus",), "Active selection or crop region", "Crop Paint canvas", est),
            )
            return
        if self.mode == "add":
            strokes = (
            1
            if self.single_shape
            else (len(self.custom_strokes) if self.custom_strokes else (MAX_CUSTOM_STROKES if self.goal.shape == "freeform" else len(self.lines)))
        )
            extra = 1 if getattr(self.goal, "brush_size", 0) else 0
            self.graph = (
                Subgoal("focus", (), "Existing Paint window", "Reuse existing Paint session", 1),
                Subgoal("draw", ("focus",), "Open canvas beside existing drawing", f"Use {self.tool} to {self.goal.intent}", strokes + 2 + extra),
            )
            return
        if self.mode == "recolour":
            self.graph = (
                Subgoal("focus", (), "Existing Paint window", "Reuse existing Paint session", 1),
                Subgoal("edit", ("focus",), "Tracked element visible", f"Fill {self.goal.element} with {self.goal.colour}", 3),
            )
            return
        if self.mode == "text":
            self.graph = (
                Subgoal("focus", (), "Existing Paint window", "Reuse existing Paint session", 1),
                Subgoal("edit", ("focus",), "Open canvas space", f"Add text '{self.goal.text}'", 4),
            )
            return
        if self.mode in ("undo", "redo"):
            self.graph = (
                Subgoal("focus", (), "Existing Paint window", "Reuse existing Paint session", 1),
                Subgoal("edit", ("focus",), "Existing canvas", f"{self.mode.title()} last change", 1),
            )
            return
        strokes = (
            1
            if self.single_shape
            else (len(self.custom_strokes) if self.custom_strokes else (MAX_CUSTOM_STROKES if self.goal.shape == "freeform" else len(self.lines)))
        )
        extra = 1 if getattr(self.goal, "brush_size", 0) else 0
        self.graph = (
            Subgoal(
                "open",
                (),
                "Paint closed" if self.path else "At most one untitled Paint window",
                "Active blank Paint window visible",
                1,
            ),
            Subgoal("draw", ("open",), "Blank canvas", f"Use {self.tool} to {self.goal.intent}", strokes + 2 + extra),
        )
        if self.path:
            fmt = self.image_format or "PNG"
            self.graph += (Subgoal("save", ("draw",), "All strokes visible", f"Verify saved {fmt} geometry", 3),)

    @property
    def summary(self):
        if self.path:
            return f"Verified drawing at {self.path}"
        if self.mode == "resize" and self.goal.resize:
            return f"I resized the Paint canvas to {self.goal.resize[0]}x{self.goal.resize[1]} and verified the update."
        if self.mode == "crop":
            return "I cropped the Paint canvas and verified the change."
        if self.mode == "add":
            subject = " ".join(filter(None, (self.goal.colour, self.goal.shape)))
            return f"I added the {subject} to your existing Paint drawing and verified it."
        if self.mode == "recolour":
            return f"I changed the {self.goal.element} to {self.goal.colour} in Paint and verified the colour."
        if self.mode == "text":
            return f"I added '{self.goal.text}' to your Paint drawing and verified the change."
        if self.mode in ("undo", "redo"):
            return f"I ran {self.mode} in Paint and verified the canvas changed."
        subject = " ".join(filter(None, (self.goal.colour, self.goal.shape)))
        return f"I verified the {subject} and left it open in Paint."

    def _sync_session(self, pid: int, hwnd: int, title: str, step: str = "") -> None:
        try:
            from nikki.agent import session_tracker

            tracker = session_tracker.shared()
            tracker.record_window(
                "Paint",
                hwnd=hwnd,
                pid=pid,
                title=title,
                process=self.process,
                task=self.goal.intent,
                action=self.mode,
                document_hint=str(self.path) if self.path else title,
                step=step,
            )
            if self.box:
                existing_boxes = dict((tracker.get("paint").artifacts.get("boxes") or {}) if tracker.get("paint") else {})
                existing_boxes[self.goal.element or self.goal.shape] = tuple(self.box)
                tracker.record_artifact("paint", "boxes", existing_boxes)
                if self.mode == "draw":
                    tracker.record_artifact("paint", "drawing_box", tuple(self.box))
                elements = list((tracker.get("paint").artifacts.get("elements") or []) if tracker.get("paint") else [])
                label = self.goal.element or self.goal.shape
                if label and label not in ("text",) and label not in elements:
                    elements.append(label)
                tracker.record_artifact("paint", "elements", elements)
            if self.goal.colour and (self.goal.element or self.goal.shape):
                colours = dict((tracker.get("paint").artifacts.get("colours") or {}) if tracker.get("paint") else {})
                colours[self.goal.element or self.goal.shape] = self.goal.colour
                tracker.record_artifact("paint", "colours", colours)
            if self.path:
                tracker.record_artifact("paint", "saved_path", str(self.path))
            tracker.record_artifact("paint", "tool", self.tool)
            if self._active_colour:
                tracker.record_artifact("paint", "active_colour", self._active_colour)
            if getattr(self.goal, "brush_size", 0):
                tracker.record_artifact("paint", "brush_size", int(self.goal.brush_size))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.skills.paint:1834", _nikki_exc)

    def _remember_drawing(self, data: Any, pid: int, hwnd: int) -> None:
        from nikki.agent import app_work

        rect = (data.get("active_window") or {}).get("rect")
        shown = data.get("screenshot_size") or ()
        if not self.box or not isinstance(rect, (list, tuple)) or len(rect) != 4 or len(shown) != 2 or not shown[0]:
            return
        x, y, wide = self.box[:3]
        high = self.box[3] if len(self.box) > 3 else wide
        scale = (rect[2] - rect[0]) / shown[0]
        what = self.goal.shape
        mark = {"what": what, "box": [round(v * scale) for v in (x, y, x + wide, y + high)]}
        if what not in SHAPES:
            mark["lines"] = [[[px * 100, py * 100] for px, py in line] for line in getattr(self.goal, "strokes", None) or ()]
        app_work.add_mark(int(hwnd), int(pid), "Paint", mark, request=self.goal.intent, did=f"drew a {what}",
                          changes=max(1, len(self.lines) if not self.single_shape else 1))

    def _tracked_box(self, element: str):
        try:
            from nikki.agent import session_tracker

            session = session_tracker.shared().get("paint")
            if session is None:
                return None
            boxes = session.artifacts.get("boxes") or {}
            if element in boxes:
                return tuple(boxes[element])
            if element in ("roof", "house", "door"):
                return tuple(boxes.get("house") or session.artifacts.get("drawing_box") or ()) or None
            return tuple(session.artifacts.get("drawing_box") or ()) or None
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.skills.paint:1850", _nikki_exc)
            return None

    def destination(self):
        if not self.path:
            return
        denial = gateway.tool_denial("write_file")
        if denial:
            raise Blocked(denial.reason)
        allowed = files.allowed_roots(self.policy.allowed_folders)
        if (
            not self.policy.allowed_folders
            or self.path.parent.resolve() not in allowed
            or not self.path.parent.is_dir()
        ):
            raise Blocked("Desktop is unavailable or outside allowed folders.")
        if os.path.lexists(self.path):
            fmt = self.image_format or "image"
            raise Blocked(f"The destination already exists. Choose a new {fmt} filename.")

    def window(self, data):
        win = data.get("active_window") or {}
        if not _is_mspaint_process(win.get("process", "")) or not win.get("pid") or not win.get("hwnd"):
            raise Pending("Paint is not in front.", reason="not_foreground")
        if self.main and self.main[0] != win["pid"]:
            raise Blocked("The Paint process changed.")
        if not data.get("uia"):
            raise Blocked("Windows UI Automation is unavailable.")
        return win["pid"], win["hwnd"], win["title"]

    def save_controls(self, data):
        return control(data, "File name:", "Edit", "1001"), control(data, "Save", "Button", "1")

    def toolbar_action(self, data, target, stage="draw", *, colour_override: str | None = None, tool_override: str | None = None):
        """Use a unique operable control. Paint also exposes inert list items with identical names."""
        elements = data["elements"]
        tool_name = tool_override or self.tool
        wanted_colour = self.goal.colour if colour_override is None else colour_override
        kind = "RadioButton" if tool_name == "Brushes" else "Button"
        wanted = "selected" if tool_name == "Brushes" else "checked"
        candidates = (tool_name, "Fill") if tool_name == "Fill with color" else (tool_name,)
        tools = []
        for cand in candidates:
            matches = [
                e
                for e in elements
                if e.get("name") == cand
                and e.get("control_type") == kind
                and e.get("enabled")
                and e.get("rect")
                and e.get("states")
            ]
            if len(matches) == 1:
                tool_name = cand
                tools = matches
                break
        if len(tools) != 1:
            if step_log_enabled():
                diag = [
                    (e.get("name"), e.get("control_type"), e.get("enabled"), e.get("states"), e.get("rect"))
                    for e in elements
                    if e.get("name") in candidates
                ]
                step_log(
                    f"paint.toolbar_action: missing_tool wanted={tool_override or self.tool!r} "
                    f"kind={kind} candidates={diag[:6]}"
                )
            raise Pending(f"Cannot verify the {tool_override or self.tool} tool in Paint.")
        if step_log_enabled():
            step_log(
                f"paint.toolbar_action: tool={tool_name!r} kind={kind} wanted_state={wanted!r} "
                f"actual_states={tools[0].get('states')} id={tools[0].get('id')} colour={wanted_colour!r}"
            )
        if wanted not in tools[0]["states"]:
            name = tool_name
            expected = f"{name} selected"
        elif wanted_colour:
            name = _COLOURS[wanted_colour]
            if wanted_colour == "blue" and any(e.get("name") == "Blue" for e in elements):
                name = "Blue"
            primary = [
                e["name"]
                for e in elements
                if e.get("control_type") == "RadioButton"
                and re.match(r"Colou?r 1:", e.get("name", ""))
                and any(s in e.get("states", ()) for s in ("selected", "checked"))
            ]
            if len(primary) != 1:
                candidates_diag = [
                    (e.get("name"), e.get("control_type"), e.get("states"))
                    for e in elements
                    if re.search(r"colou?r\s*1", str(e.get("name", "")), re.I)
                ]
                log.warning(
                    "Paint primary colour check failed: matches=%d elements=%d candidates=%r",
                    len(primary),
                    len(elements),
                    candidates_diag[:6],
                )
                raise Pending("Paint's primary colour is not selected.")
            if primary[0].split(":", 1)[1].strip() == name:
                if getattr(self.goal, "brush_size", 0) and not self._size_selected:
                    return size_action(data, target, self.goal.brush_size, stage=stage, menu_open=self._size_menu_open)
                return None
            kind = "ListItem"
            expected = f"{name} is the primary colour"
        else:
            if getattr(self.goal, "brush_size", 0) and not self._size_selected:
                return size_action(data, target, self.goal.brush_size, stage=stage, menu_open=self._size_menu_open)
            return None
        identity = control(data, name, kind)
        if step_log_enabled():
            step_log(
                f"paint.toolbar_action: propose app_click window={target[2]!r} control={name!r} "
                f"kind={kind} expected={expected!r}"
            )
        return Proposal(stage, "app_click", {"window": target[2], "control": name}, expected, target + (identity,))

    def _is_continuing_session(self) -> bool:
        return self.mode in ("add", "recolour", "text", "undo", "redo", "resize", "crop") or (
            self.mode == "save" and self.goal.intent == "save drawing"
        )

    def _title_allowed(
        self,
        title: str,
        *,
        hwnd: int = 0,
        process: str = "",
        data: dict[str, Any] | None = None,
    ) -> bool:
        if process and not _is_mspaint_process(process):
            return False
        if _is_popup_host_title(title):
            return False
        if _is_untitled_paint_title(title):
            return True
        if self._is_continuing_session():
            try:
                from nikki.agent import session_tracker

                session = session_tracker.shared().get("paint")
                if session is not None and session.status != "closed":
                    if hwnd and session.hwnd and int(hwnd) == int(session.hwnd):
                        return True
                    saved = str(session.artifacts.get("saved_path") or "")
                    if saved:
                        parts = _split_paint_title(title)
                        if parts:
                            doc = parts[0].lstrip("*").strip().lower()
                            if doc in {Path(saved).stem.lower(), Path(saved).name.lower()}:
                                return True
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.skills.paint:1971", _nikki_exc)
        # Locale-resilient confirmation when process is mspaint and a single active canvas is verified.
        if data is not None and self.main and hwnd == self.main[1]:
            if len(_canvas_element_regions(data)) == 1:
                return True
        return False

    def choose(self, data):
        self.destination()
        if not self.started:
            windows = [
                w
                for w in data["windows"]
                if _is_mspaint_process(w.get("process", ""))
                and not _is_popup_host_title(w.get("title", ""))
                and _is_paint_window_title(w.get("title", ""), w.get("process", ""))
            ]
            if self.existing:
                picked = None
                if len(windows) > 1:
                    try:
                        from nikki.agent import session_tracker

                        sess = session_tracker.shared().get("paint")
                        if sess is not None and sess.hwnd:
                            picked = next(
                                (w for w in windows if int(w.get("hwnd") or 0) == int(sess.hwnd)
                                 and (not sess.pid or int(w.get("pid") or 0) == int(sess.pid))),
                                None,
                            )
                    except Exception:
                        picked = None
                elif len(windows) == 1:
                    picked = windows[0]
                if picked is None or not self._title_allowed(
                    picked["title"],
                    hwnd=picked["hwnd"],
                    process=picked.get("process", ""),
                ):
                    raise Blocked("Expected one active Paint window. No input sent.")
                return Proposal(
                    "focus", "app_focus", {"app": "mspaint"}, "Existing drawing visible", (picked["hwnd"],)
                )
            if not self.path and len(windows) == 1 and _is_untitled_paint_title(windows[0]["title"]):
                return Proposal(
                    "open", "app_focus", {"app": "mspaint"}, "Untitled Paint focused", (windows[0]["hwnd"],)
                )
            if windows:
                raise Blocked("Paint is already open. An existing drawing could be affected.")
            return Proposal("open", "app_open", {"app": "Paint"}, "Paint launched")
        pid, hwnd, title = self.window(data)
        target = (pid, hwnd, title, tuple(data["active_window"]["rect"]))
        if self.dialog == hwnd and (title == "Save As" or _has_save_as_controls(data)) and self.mode != "resize":
            target += self.save_controls(data)
            fmt = self.image_format or "PNG"
            if self.typed and data.get("filename") == str(self.path):
                return Proposal(
                    "save", "app_click", {"window": title, "control": "Save"}, f"Saved {fmt} matches drawing", target
                )
            if self.typed:
                raise Blocked("The destination changed after typing.")
            return Proposal(
                "save",
                "app_type",
                {"window": title, "control": "File name:", "text": str(self.path), "replace": True},
                "Destination read back",
                target,
            )
        if self.mode == "resize" and (self.dialog == hwnd or (title.strip().lower() in _RESIZE_DIALOG_TITLES or _has_resize_controls(data))):
            pixels, horiz, vert, ok_btn = resize_controls(data)
            req_w, req_h = self.goal.resize
            if self._resize_step == "":
                p_states = tuple(pixels.get("states") or ())
                if "selected" not in p_states and "checked" not in p_states:
                    return Proposal(
                        "resize",
                        "app_click",
                        {"window": title, "control": pixels["name"]},
                        "Pixels mode selected",
                        target + ((pixels.get("automation_id"), tuple(pixels["rect"])),),
                    )
                self._resize_step = "pixels"
            if self._resize_step == "pixels":
                return Proposal(
                    "resize",
                    "app_type",
                    {"window": title, "control": horiz["name"], "text": str(req_w), "replace": True},
                    f"Horizontal set to {req_w}",
                    target + ((horiz.get("automation_id"), tuple(horiz["rect"])),),
                )
            if self._resize_step == "horiz":
                return Proposal(
                    "resize",
                    "app_type",
                    {"window": title, "control": vert["name"], "text": str(req_h), "replace": True},
                    f"Vertical set to {req_h}",
                    target + ((vert.get("automation_id"), tuple(vert["rect"])),),
                )
            return Proposal(
                "resize",
                "app_click",
                {"window": title, "control": ok_btn["name"]},
                f"Canvas resized to {req_w}x{req_h}",
                target + ((ok_btn.get("automation_id"), tuple(ok_btn["rect"])),),
            )
        if self.dialog or (pid, hwnd) != self.main:
            raise Pending("Unexpected Paint dialog or window.")
        if not self._title_allowed(title, hwnd=hwnd, process="mspaint.exe", data=data):
            raise Pending("Expected an untitled Paint document.")
        names = {e.get("name") for e in data["elements"]}
        if "Welcome to Paint" in names and not self.confirmed:
            target += (control(data, "Not now", "Button"),)
            stage = "edit" if self.mode in ("recolour", "text", "undo", "redo") else (self.mode if self.mode in ("resize", "crop") else "draw")
            return Proposal(
                stage, "app_click", {"window": title, "control": "Not now"}, "Welcome dialog dismissed", target
            )
        if self.mode == "resize":
            rgb = _decode_rgb(data)
            self._before_image = rgb
            self._before_size = tuple(data.get("canvas_size") or rgb.size)
            return Proposal(
                "resize",
                "app_hotkey",
                {"window": title, "keys": "ctrl+w"},
                "Resize and Skew dialog opened",
                target,
            )
        if self.mode == "crop":
            if self.goal.crop is not None and not self._crop_selected:
                # Select rectangular region on the canvas before clicking Crop.
                sel_matches = [
                    e
                    for e in data.get("elements", ())
                    if e.get("control_type") == "Button"
                    and e.get("name") == "Select"
                    and e.get("enabled")
                    and e.get("rect")
                    and e.get("states")
                ]
                if len(sel_matches) == 1 and "checked" not in sel_matches[0]["states"]:
                    identity = control(data, "Select", "Button")
                    return Proposal("crop", "app_click", {"window": title, "control": "Select"}, "Select tool active", target + (identity,))
                x, y, r, b = data["active_window"]["rect"]
                regions = _canvas_element_regions(data)
                if len(regions) > 1:
                    raise Pending("More than one canvas is visible.")
                w, h = data["screenshot_size"]
                if regions:
                    cl, ct, cr, cb = next(iter(regions))
                    cl = max(0, round((cl - x) * w / (r - x)))
                    cr = min(w, round((cr - x) * w / (r - x)))
                    ct = max(0, round((ct - y) * h / (b - y)))
                    cb = min(h, round((cb - y) * h / (b - y)))
                else:
                    cl, ct, cr, cb = w // 16, max(h // 3, 170), w * 15 // 16, h * 9 // 10
                cx, cy, cw, ch = self.goal.crop
                sx1, sy1 = round(cl + cx * (cr - cl)), round(ct + cy * (cb - ct))
                sx2, sy2 = round(cl + (cx + cw) * (cr - cl)), round(ct + (cy + ch) * (cb - ct))
                a, b_pt, c, d = screen_points(data, (sx1, sy1, sx2, sy2), native=self.native_coords)
                return Proposal("crop", "mouse_drag", dict(window=title, x1=a, y1=b_pt, x2=c, y2=d), "Crop region selected", target + ((sx1, sy1, sx2, sy2),))
            self._before_image = _decode_rgb(data)
            self._before_size = tuple(data.get("canvas_size") or self._before_image.size)
            identity = control(data, "Crop", "Button")
            return Proposal("crop", "app_click", {"window": title, "control": "Crop"}, "Canvas cropped", target + (identity,))
        if self.mode in ("undo", "redo"):
            self._before_image = _decode_rgb(data)
            keys = "ctrl+z" if self.mode == "undo" else "ctrl+y"
            return Proposal("edit", "app_hotkey", {"window": title, "keys": keys}, f"Canvas changed after {self.mode}", target)
        if self.mode == "recolour":
            select = self.toolbar_action(data, target, stage="edit")
            if select:
                return select
            el_box = self.box or self._tracked_box(self.goal.element)
            if not el_box:
                raise Blocked(f"I don't know where the {self.goal.element} is in this drawing. Draw it first or clarify which element.")
            ax, ay = _ELEMENT_POINTS.get(self.goal.element, (50, 50))
            ex, ey, ew = el_box[:3]
            eh = el_box[3] if len(el_box) > 3 else ew
            px, py = round(ex + ax * ew / 100), round(ey + ay * eh / 100)
            self._recolour_region = (max(0, px - 14), max(0, py - 10), 28, 20)
            a, b, _, _ = screen_points(data, (px, py, px, py), native=self.native_coords)
            return Proposal(
                "edit",
                "mouse_click",
                dict(window=title, x=a, y=b, button="left", clicks=1),
                f"{self.goal.element} filled with {self.goal.colour}",
                target + (self._recolour_region,),
            )
        if self.mode == "text":
            if self._text_sent:
                return Proposal("edit", "app_hotkey", {"window": title, "keys": "Escape"}, "Text committed", target)
            select = self.toolbar_action(data, target, stage="edit")
            if select:
                return select
            rgb = _decode_rgb(data)
            self._before_image = rgb
            base_box = self._tracked_box("house")
            tx, ty = (base_box[0], max(150, base_box[1] - 42)) if base_box else (rgb.width // 3, max(160, rgb.height // 3))
            if not self._hotkey_sent:
                a, b, _, _ = screen_points(data, (tx, ty, tx, ty), native=self.native_coords)
                self._hotkey_sent = True
                return Proposal("edit", "mouse_click", dict(window=title, x=a, y=b, button="left", clicks=1), "Text box placed", target)
            return Proposal("edit", "app_send_keys", dict(window=title, text=self.goal.text, press_enter=False), f"Text '{self.goal.text}' typed", target)
        gray = None
        if self.goal.colour:
            rgb = _decode_rgb(data)
            gray = rgb.convert("L")
            ink = ink_map(rgb, self.goal.colour)
            rgb.close()
        else:
            gray = frame(data)
            ink = gray
        if self.vision and self.hint is None:
            start = time.monotonic()
            shot_b64 = data.get("screenshot_b64")
            if not shot_b64 and data.get("screenshot_path"):
                try:
                    shot_b64 = base64.b64encode(Path(str(data["screenshot_path"])).read_bytes()).decode("ascii")
                except OSError:
                    shot_b64 = ""
            label = self.vision(shot_b64)
            self.hint = label if label in ("dialog", "canvas") else "unknown"
            self.inference_s += time.monotonic() - start
            if self.hint == "dialog":
                raise Pending("Local vision flagged a possible dialog. Checking fresh UI evidence.")
        if not self.confirmed:
            if self.mode == "add":
                found = _open_beside_box(gray, self._tracked_box("house"), self.goal.shape)
                if found is None:
                    raise Pending("No open white space beside the existing drawing was found.")
                self.box = found
            else:
                x, y, size = drawing_area(data, gray)
                self.box = x, y, size, round(size / self.ratio)
        if self.goal.shape == "freeform" and not self._planned:
            aspect = self.box[2] / max(1, self.box[3])
            subject = self.goal.intent.removeprefix("draw ").strip() or "drawing"
            start = time.monotonic()
            groups: list[dict[str, Any]] | None = None
            last_error: Blocked | None = None
            try:
                for attempt in range(1, _MAX_STROKE_PLAN_ATTEMPTS + 1):
                    raw_plan = self.stroke_planner(subject, aspect)
                    try:
                        groups = plan_drawing_strokes_json(raw_plan)
                        break
                    except Blocked as exc:
                        last_error = exc
                        preview = raw_plan[:240] if isinstance(raw_plan, str) else repr(raw_plan)[:240]
                        size = len(raw_plan) if isinstance(raw_plan, str) else -1
                        log.warning(
                            "Stroke planner attempt %d/%d failed for %r: %s (len=%d, preview=%r)",
                            attempt, _MAX_STROKE_PLAN_ATTEMPTS, subject, exc, size, preview,
                        )
                if groups is None:
                    raise last_error or Blocked("Stroke planner did not return valid JSON.")
            except Blocked:
                raise
            except Exception as exc:
                raise Blocked(f"Could not plan strokes for '{subject}': {exc}") from exc
            self.inference_s += time.monotonic() - start
            # Honour explicit user colour override if given.
            if self.goal.colour:
                for g_item in groups:
                    g_item["colour"] = self.goal.colour
            self._stroke_groups = groups
            self.custom_strokes = tuple(g_item["points"] for g_item in groups)
            self.lines = strokes_to_segments(self.custom_strokes)
            self._planned = True
        observed = set()
        if self._stroke_groups and self.goal.shape == "freeform":
            ink_cache: dict[str, Image.Image] = {"": gray}
            rgb_for_groups: Image.Image | None = None
            try:
                if self.goal.colour:
                    ink_cache[self.goal.colour] = ink
                for g_item in self._stroke_groups:
                    g_col = g_item["colour"]
                    if g_col not in ink_cache:
                        if rgb_for_groups is None:
                            rgb_for_groups = _decode_rgb(data)
                        ink_cache[g_col] = ink_map(rgb_for_groups, g_col)
                    g_ink = ink_cache[g_col]
                    for s in strokes_to_segments((g_item["points"],)):
                        if ink_present(g_ink, segment(s, self.box)):
                            observed.add(s)
            finally:
                if rgb_for_groups is not None:
                    rgb_for_groups.close()
        else:
            observed = {line for line in self.lines if ink_present(ink, segment(line, self.box))}
        if observed != self.confirmed:
            raise Pending("The visible strokes no longer match the drawing.")
        missing = [s for s in self.lines if s not in observed]
        if not missing:
            return Proposal(
                "save", "app_hotkey", {"window": title, "keys": "f12"}, "Paint Save As dialog visible", target
            )
        if self.existing and self.mode == "save":
            raise Blocked("The save-only task cannot draw new strokes.")
        # Group consecutive missing custom/freeform strokes sharing (colour, tool).
        active_colour = self.goal.colour
        active_tool = self.tool
        if self.native_coords and self.custom_strokes and self._stroke_groups:
            missing_groups: list[dict[str, Any]] = []
            for g_item in self._stroke_groups:
                segs = strokes_to_segments((g_item["points"],))
                if any(s not in observed for s in segs):
                    if missing_groups and (g_item["colour"] != missing_groups[0]["colour"] or g_item["tool"] != missing_groups[0]["tool"]):
                        break
                    missing_groups.append(g_item)
            if missing_groups:
                active_colour = missing_groups[0]["colour"] or self.goal.colour
                active_tool = missing_groups[0]["tool"] or self.tool
                self._active_colour = active_colour
                select = self.toolbar_action(data, target, colour_override=active_colour, tool_override=active_tool)
                if select:
                    return select
                batch_groups = missing_groups[:MAX_CUSTOM_STROKES]
                batch_strokes = [
                    {"points": map_polyline_screen_points(data, g_item["points"], self.box, native=True)}
                    for g_item in batch_groups
                ]
                batch_segs = strokes_to_segments(tuple(g_item["points"] for g_item in batch_groups))
                return Proposal(
                    "draw",
                    "draw_strokes",
                    dict(window=title, strokes=batch_strokes, restore_cursor=False),
                    f"{len(batch_strokes)} stroke(s) visible for {self.goal.shape}",
                    target + (batch_segs, self.box),
                )
        select = self.toolbar_action(data, target)
        if select:
            return select
        # Custom normalized polylines / freehand strokes: batch full multi-vertex polylines on Rust.
        if self.native_coords and self.custom_strokes:
            missing_polys = []
            for poly in self.custom_strokes:
                segs = strokes_to_segments((poly,))
                if any(s not in observed for s in segs):
                    missing_polys.append(poly)
            if missing_polys:
                batch_strokes = [
                    {"points": map_polyline_screen_points(data, poly, self.box, native=True)}
                    for poly in missing_polys[:MAX_CUSTOM_STROKES]
                ]
                batch_segs = strokes_to_segments(tuple(missing_polys[:MAX_CUSTOM_STROKES]))
                return Proposal(
                    "draw",
                    "draw_strokes",
                    dict(window=title, strokes=batch_strokes, restore_cursor=False),
                    f"{len(batch_strokes)} custom stroke(s) visible",
                    target + (batch_segs, self.box),
                )
        # P0.2: Batch consecutive same-tool/same-colour strokes into one `draw_strokes` action on Rust driver
        if self.native_coords and not self.single_shape and len(missing) > 1:
            batch_strokes = []
            for seg_def in missing[:64]:
                seg = segment(seg_def, self.box)
                x1, y1, x2, y2 = screen_points(data, seg, native=True)
                batch_strokes.append({"points": [[int(x1), int(y1)], [int(x2), int(y2)]]})
            return Proposal(
                "draw",
                "draw_strokes",
                dict(window=title, strokes=batch_strokes, restore_cursor=False),
                f"{len(batch_strokes)} stroke(s) visible for {self.goal.shape}",
                target + (tuple(missing[:64]), self.box),
            )
        stroke = segment((0, 0, 100, 100) if self.single_shape else missing[0], self.box)
        a, b, c, d = screen_points(data, stroke, native=self.native_coords)
        return Proposal(
            "draw",
            "mouse_drag",
            dict(window=title, x1=a, y1=b, x2=c, y2=d),
            f"{self.goal.shape} outline visible" if self.single_shape else "Stroke visible along requested segment",
            target + (missing[0], self.box),
        )

    def verify(self, action, data, outcome):
        pid, hwnd, title = self.window(data)
        if step_log_enabled():
            step_log(
                f"paint.verify: stage={action.stage} tool={action.tool} "
                f"control={action.args.get('control')!r} outcome_ok={outcome.ok} "
                f"error={outcome.error!r} window={title!r}"
            )
        if action.stage == "focus":
            if (hwnd,) != action.target or not self._title_allowed(title, hwnd=hwnd, process="mspaint.exe", data=data):
                raise Blocked("Paint changed during focus.")
            if self.mode == "save" and self.goal.intent.startswith("save existing "):
                self.box = drawing_area(data, frame(data), self.lines)
                self.confirmed.update(self.lines)
            elif self.mode == "save":
                self.box = self._tracked_box("house")
                self.confirmed.update(self.lines)
            elif self.mode == "recolour":
                self.box = self._tracked_box(self.goal.element)
            self.main = (pid, hwnd)
            self._sync_session(pid, hwnd, title)
            return True
        if action.stage == "open":
            if action.tool == "app_focus" and action.target != (hwnd,):
                raise Blocked("The Paint window changed during focus.")
            if outcome.data.get("hwnd") not in (None, hwnd):
                raise Pending("A different window opened.")
            if not _is_untitled_paint_title(title):
                regions = _canvas_element_regions(data)
                if (
                    _is_popup_host_title(title)
                    or not _is_paint_window_title(title, "mspaint.exe")
                    or len(regions) != 1
                    or (self.mode == "draw" and not _canvas_is_blank(data))
                ):
                    raise Pending("Paint did not open a new untitled document.")
            self.main = (pid, hwnd)
            self._sync_session(pid, hwnd, title, step="Opened Paint")
            return True
        if action.stage == "resize":
            if action.tool == "app_hotkey":
                if (hwnd == self.main[1] and not _has_resize_controls(data)) or not _has_resize_controls(data):
                    raise Pending("Resize dialog did not appear.")
                self.dialog = hwnd if hwnd != self.main[1] else self.dialog
                self._resize_step = ""
                return False
            if action.tool == "app_click" and action.args.get("control") != "OK" and str(action.args.get("control") or "").upper() != "OK":
                if action.args.get("control") == "Not now":
                    if any(e.get("name") == "Welcome to Paint" for e in data["elements"]):
                        raise Pending("The welcome dialog is still visible.")
                    return False
                self._resize_step = "pixels"
                return False
            if action.tool == "app_type":
                ctrl_name = str(action.args.get("control") or "").lower()
                if "horizontal" in ctrl_name:
                    self._resize_step = "horiz"
                elif "vertical" in ctrl_name:
                    self._resize_step = "vert"
                return False
            # Clicked OK: must return to main window and reflect updated dimensions/canvas.
            if (pid, hwnd) != self.main or _has_resize_controls(data):
                raise Pending("Resize dialog is still open.")
            self.dialog = None
            req_w, req_h = self.goal.resize
            canvas_size = tuple(data.get("canvas_size") or ())
            if canvas_size:
                if canvas_size != (req_w, req_h):
                    raise Pending(f"Canvas size is {canvas_size}, expected {(req_w, req_h)}.")
            elif self._before_image is not None:
                after = _decode_rgb(data)
                if after.size == self._before_image.size and _image_diff_fraction(self._before_image, after) < 0.0001:
                    raise Pending("Could not verify canvas resize change.")
            self._sync_session(pid, hwnd, title, step=f"Resized canvas to {req_w}x{req_h}")
            return True
        if action.stage == "crop":
            if action.tool == "app_click" and action.args.get("control") == "Not now":
                if any(e.get("name") == "Welcome to Paint" for e in data["elements"]):
                    raise Pending("The welcome dialog is still visible.")
                return False
            if action.tool == "app_click" and action.args.get("control") == "Select":
                return False
            if action.tool == "mouse_drag":
                self._crop_selected = True
                return False
            if (pid, hwnd) != self.main:
                raise Pending("An unexpected window is covering Paint.")
            after = _decode_rgb(data)
            after_size = tuple(data.get("canvas_size") or after.size)
            changed = (
                (self._before_size is not None and after_size != self._before_size)
                or (self._before_image is not None and _image_diff_fraction(self._before_image, after) >= 0.0001)
            )
            if not changed:
                raise Pending("Could not verify canvas crop change.")
            self._sync_session(pid, hwnd, title, step="Cropped canvas")
            return True
        if action.tool == "app_hotkey" and self.mode not in ("undo", "redo", "text"):
            if hwnd == self.main[1] or (title != "Save As" and not _has_save_as_controls(data)):
                raise Pending("Save As did not appear.")
            self.save_controls(data)
            self.dialog, self.typed = hwnd, False
            return False
        if action.tool == "app_type":
            if hwnd != self.dialog or (title != "Save As" and not _has_save_as_controls(data)) or data.get("filename") != str(self.path):
                raise Pending("Could not read back the requested filename.")
            self.typed = True
            return False
        if (pid, hwnd) != self.main:
            raise Pending("An unexpected window is covering the drawing.")
        if action.stage == "save":
            fmt = self.image_format or image_format_for_path(self.path)
            if self.goal.intent == "save drawing":
                try:
                    if self.path.is_symlink() or not self.path.is_file() or self.path.stat().st_size > 32_000_000:
                        raise Pending(f"The saved {fmt} is missing or invalid.")
                    with Image.open(self.path, formats=[fmt]) as saved:
                        if (saved.format or "").upper() != fmt:
                            raise Pending(f"The saved file format does not match {fmt}.")
                        if saved.width < 16 or saved.height < 16 or saved.width * saved.height > MAX_CANVAS_PIXELS:
                            raise Pending(f"The saved {fmt} has invalid dimensions.")
                        if saved.convert("L").point(lambda v: 255 if v < 200 else 0).getbbox() is None:
                            raise Pending(f"The saved {fmt} appears blank.")
                except Pending:
                    raise
                except (OSError, ValueError, Image.DecompressionBombError) as exc:
                    raise Pending(f"The requested {fmt} could not be verified.") from exc
            elif not matches_image(self.path, self.lines, self.goal.colour, self.ratio, expected_format=fmt):
                raise Pending(f"The requested {fmt} is absent, unreadable or does not match the drawing.")
            self._sync_session(pid, hwnd, title, step=f"Saved drawing to {self.path.name}")
            return True
        if action.stage == "edit":
            if action.tool == "app_click" and action.args.get("control"):
                if action.args["control"] != "Not now":
                    ctrl = str(action.args["control"])
                    if getattr(self.goal, "brush_size", 0) and ctrl.strip().lower() in {"size", "brush size", "stroke size", "width"}:
                        self._size_menu_open = True
                        return False
                    if getattr(self.goal, "brush_size", 0) and re.fullmatch(rf"\s*{self.goal.brush_size}\s*(?:px|pixels?|pt)?\s*", ctrl, re.I):
                        self._size_selected = True
                        self._size_menu_open = False
                        return False
                    next_selection = self.toolbar_action(data, action.target[:4], stage="edit")
                    if next_selection and next_selection.args["control"] == ctrl:
                        raise Pending(f"Paint did not confirm {ctrl}.")
                    if ctrl != self.tool and ctrl != "Fill" and next_selection:
                        raise Pending("Paint did not retain the requested tool and colour.")
                    return False
                if any(e.get("name") == "Welcome to Paint" for e in data["elements"]):
                    raise Pending("The welcome dialog is still visible.")
                return False
            if self.mode in ("undo", "redo"):
                after = _decode_rgb(data)
                if self._before_image is None or _image_diff_fraction(self._before_image, after) < 0.00005:
                    raise Pending(f"Could not verify a canvas change after {self.mode}.")
                self._sync_session(pid, hwnd, title, step=f"Ran {self.mode} in Paint")
                return True
            if self.mode == "recolour":
                rgb = _decode_rgb(data)
                region = self._recolour_region or action.target[-1]
                ratio = _colour_match_ratio(rgb, region, self.goal.colour)
                if ratio < 0.35:
                    raise Pending(f"Could not confirm {self.goal.colour} fill in {self.goal.element}.")
                self._sync_session(pid, hwnd, title, step=f"Changed {self.goal.element} to {self.goal.colour}")
                return True
            if self.mode == "text":
                if action.tool == "mouse_click":
                    return False
                if action.tool == "app_send_keys":
                    self._text_sent = True
                    return False
                after = _decode_rgb(data)
                if self._before_image is None or _image_diff_fraction(self._before_image, after) < 0.0002:
                    raise Pending("Could not verify visible text on the Paint canvas.")
                self._sync_session(pid, hwnd, title, step=f"Added text '{self.goal.text}'")
                return True
        if action.tool == "app_click":
            ctrl = str(action.args["control"])
            if ctrl != "Not now":
                if getattr(self.goal, "brush_size", 0) and ctrl.strip().lower() in {"size", "brush size", "stroke size", "width"}:
                    self._size_menu_open = True
                    return False
                if getattr(self.goal, "brush_size", 0) and re.fullmatch(rf"\s*{self.goal.brush_size}\s*(?:px|pixels?|pt)?\s*", ctrl, re.I):
                    self._size_selected = True
                    self._size_menu_open = False
                    return False
                next_selection = self.toolbar_action(
                    data,
                    action.target[:4],
                    colour_override=(self._active_colour if self.goal.shape == "freeform" else None),
                )
                if next_selection and next_selection.args["control"] == ctrl:
                    raise Pending(f"Paint did not confirm {ctrl}.")
                if ctrl != self.tool and ctrl != "Fill" and next_selection:
                    raise Pending("Paint did not retain the requested tool and colour.")
                return False
            if any(e.get("name") == "Welcome to Paint" for e in data["elements"]):
                raise Pending("The welcome dialog is still visible.")
            drawing_area(data, frame(data))
            return False
        if action.tool == "draw_strokes":
            batch_lines, box = action.target[-2:]
            check_colour = self._active_colour if self.goal.shape == "freeform" else self.goal.colour
            gray = frame(data, check_colour)
            expected = set(batch_lines) if self.goal.shape == "freeform" else (self.confirmed | set(batch_lines))
            if not all(ink_present(gray, segment(s, box)) for s in expected):
                raise Pending("Could not confirm all batched strokes. Input will not be repeated.")
            self.confirmed.update(batch_lines)
            done = len(self.confirmed) == len(self.lines)
            if done:
                label = " ".join(filter(None, (self.goal.colour, self.goal.shape)))
                step_msg = f"Added {label}" if self.mode == "add" else f"Drew {label}"
                self._sync_session(pid, hwnd, title, step=step_msg)
                self._remember_drawing(data, pid, hwnd)
            return done
        line, box = action.target[-2:]
        gray = frame(data, self.goal.colour)
        expected = set(self.lines) if self.single_shape else self.confirmed | {line}
        if not all(ink_present(gray, segment(s, box)) for s in expected):
            raise Pending("Could not confirm the new stroke. Input will not be repeated.")
        self.confirmed.update(expected)
        done = len(self.confirmed) == len(self.lines)
        if done:
            label = " ".join(filter(None, (self.goal.colour, self.goal.shape)))
            step_msg = f"Added {label}" if self.mode == "add" else f"Drew {label}"
            self._sync_session(pid, hwnd, title, step=step_msg)
            self._remember_drawing(data, pid, hwnd)
        return done
