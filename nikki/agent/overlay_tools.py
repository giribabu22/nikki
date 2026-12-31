"""On-screen coaching and text overlay tools for the task agent.

Publishes ``coaching_overlay_show``, ``coaching_overlay_clear``, and
``coaching_overlay_config`` events via the supplied ``bus_publisher`` so the
transparent click-through ``CoachingOverlay`` widget renders visual guidance
without blocking user input.
"""
from __future__ import annotations

import math
import os
import re
import uuid
from typing import Any, Callable, Iterable, Mapping, Optional

from nikki.agent.schemas import AgentAction, ToolOutcome

DEFAULT_COLOR = "#FF6B35"
DEFAULT_TEXT_COLOR = "#FFFFFF"
DEFAULT_BG_COLOR = "#0F172AD9"
DEFAULT_OPACITY = 0.9

MIN_COORD = -100_000
MAX_COORD = 100_000
MAX_RADIUS = 2000
MAX_DURATION_MS = 300_000
MAX_CHECKLIST_ITEMS = 20

HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _fn(name: str, description: str, properties: Optional[dict] = None, required: Iterable[str] = ()) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties or {}, "required": list(required)},
        },
    }


OVERLAY_SCHEMAS: dict[str, dict] = {
    "overlay_circle": _fn(
        "overlay_circle",
        "Draw a highlight circle/ring on screen around a target coordinate to guide the user.",
        {
            "x": {"type": "integer", "description": "Logical X center coordinate"},
            "y": {"type": "integer", "description": "Logical Y center coordinate"},
            "radius": {"type": "integer", "description": "Circle radius in pixels (default 36)"},
            "label": {"type": "string", "description": "Optional short label next to the circle"},
            "color": {"type": "string", "description": "Hex color string like #FF6B35"},
            "duration_ms": {"type": "integer", "description": "Auto-hide duration in milliseconds (default 5000)"},
            "id": {"type": "string", "description": "Optional stable identifier for updating/clearing"},
        },
        ["x", "y"],
    ),
    "overlay_arrow": _fn(
        "overlay_arrow",
        "Draw a directional arrow on screen from (x1, y1) to (x2, y2).",
        {
            "x1": {"type": "integer", "description": "Start logical X coordinate"},
            "y1": {"type": "integer", "description": "Start logical Y coordinate"},
            "x2": {"type": "integer", "description": "End logical X coordinate"},
            "y2": {"type": "integer", "description": "End logical Y coordinate"},
            "label": {"type": "string", "description": "Optional short label"},
            "color": {"type": "string", "description": "Hex color string like #FF6B35"},
            "duration_ms": {"type": "integer", "description": "Auto-hide duration in milliseconds (default 5000)"},
            "id": {"type": "string", "description": "Optional stable identifier for updating/clearing"},
        },
        ["x1", "y1", "x2", "y2"],
    ),
    "overlay_pointer": _fn(
        "overlay_pointer",
        "Show a spotlight pointer marker at (x, y) on screen.",
        {
            "x": {"type": "integer", "description": "Logical X coordinate"},
            "y": {"type": "integer", "description": "Logical Y coordinate"},
            "label": {"type": "string", "description": "Optional short label"},
            "color": {"type": "string", "description": "Hex color string like #FF6B35"},
            "duration_ms": {"type": "integer", "description": "Auto-hide duration in milliseconds (default 4000)"},
            "id": {"type": "string", "description": "Optional stable identifier for updating/clearing"},
        },
        ["x", "y"],
    ),
    "overlay_checklist": _fn(
        "overlay_checklist",
        "Display a floating step-by-step coaching checklist card on screen.",
        {
            "items": {
                "type": "array",
                "description": "Checklist steps as strings or {label/text, done} objects",
                "items": {
                    "anyOf": [
                        {"type": "string"},
                        {
                            "type": "object",
                            "properties": {
                                "text": {"type": "string"},
                                "label": {"type": "string"},
                                "done": {"type": "boolean"},
                            },
                        },
                    ]
                },
            },
            "title": {"type": "string", "description": "Optional checklist title"},
            "x": {"type": "integer", "description": "Logical X position (default 40)"},
            "y": {"type": "integer", "description": "Logical Y position (default 40)"},
            "text_color": {"type": "string", "description": "Optional hex text color"},
            "bg_color": {"type": "string", "description": "Optional hex background color"},
            "duration_ms": {"type": "integer", "description": "Auto-hide duration in milliseconds (default 15000)"},
            "id": {"type": "string", "description": "Checklist identifier (default 'checklist')"},
        },
        ["items"],
    ),
    "overlay_text": _fn(
        "overlay_text",
        "Display a customizable text overlay card on screen.",
        {
            "text": {"type": "string", "description": "Text to display"},
            "x": {"type": "integer", "description": "Logical X position (default 40)"},
            "y": {"type": "integer", "description": "Logical Y position (default 40)"},
            "text_color": {"type": "string", "description": "Optional hex text color"},
            "bg_color": {"type": "string", "description": "Optional hex background color"},
            "opacity": {"type": "number", "description": "Card opacity between 0.0 and 1.0 (default 0.9)"},
            "duration_ms": {"type": "integer", "description": "Auto-hide duration in milliseconds (default 5000)"},
            "id": {"type": "string", "description": "Optional stable identifier"},
        },
        ["text"],
    ),
    "overlay_style": _fn(
        "overlay_style",
        "Configure overlay visibility and default text/background colors and opacity.",
        {
            "enabled": {"type": "boolean", "description": "Enable or disable overlays"},
            "text_color": {"type": "string", "description": "Default hex text color"},
            "bg_color": {"type": "string", "description": "Default hex background color"},
            "opacity": {"type": "number", "description": "Default opacity between 0.0 and 1.0"},
        },
    ),
    "overlay_clear": _fn(
        "overlay_clear",
        "Clear one overlay by id, or clear all active overlays when id is empty.",
        {
            "id": {"type": "string", "description": "Optional overlay item id to clear"},
        },
    ),
}

_SHOW_TOOLS = frozenset({
    "overlay_circle",
    "overlay_arrow",
    "overlay_pointer",
    "overlay_checklist",
    "overlay_text",
})
SHOW_TOOLS = _SHOW_TOOLS
MAX_SPOKEN_CHARS = 280

_GUIDANCE_RE = re.compile(
    r"\b(?:show me|guide me|walk me through|teach me|point (?:to|at|out)|highlight|where (?:is|are|do|can|should)|"
    r"how (?:do|can|should) i|which (?:button|menu|option|tab|setting)|step[- ]by[- ]step|tutorial|coach|"
    r"help me (?:find|learn|understand))\b",
    re.IGNORECASE,
)


def wants_guidance(goal: str) -> bool:
    return bool(_GUIDANCE_RE.search(str(goal or "")))


def _clip_spoken(text: str) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= MAX_SPOKEN_CHARS:
        return clean
    return clean[: MAX_SPOKEN_CHARS - 1].rsplit(" ", 1)[0] + "…"


def spoken_text(tool: str, args: Mapping[str, Any]) -> str:
    if tool not in _SHOW_TOOLS or not isinstance(args, Mapping):
        return ""
    if tool == "overlay_text":
        return _clip_spoken(str(args.get("text") or ""))
    if tool == "overlay_checklist":
        items = _normalize_checklist_items(args.get("items")) or []
        todo = [i["label"].rstrip(" .") for i in items if not i["done"]]
        if not todo:
            return ""
        title = str(args.get("title") or "").strip().rstrip(" .:")
        body = ". ".join(todo) + "."
        return _clip_spoken(f"{title}: {body}" if title else body)
    label = args.get("label")
    return _clip_spoken(label) if isinstance(label, str) else ""


def _setting_bool(name: str, default: bool) -> bool:
    try:
        from nikki.core import settings

        return bool(settings.get_bool(name))
    except Exception:
        raw = os.environ.get(name)
        if raw is None or not raw.strip():
            return default
        return raw.strip().lower() in {"1", "true", "yes", "on"}


def _setting_str(name: str, default: str) -> str:
    try:
        from nikki.core import settings

        val = settings.get_str(name)
        return val or default
    except Exception:
        raw = os.environ.get(name)
        if raw is None or not raw.strip():
            return default
        return raw.strip()


def is_valid_hex_color(value: Any, *, allow_empty: bool = True) -> bool:
    """Return True if value is a valid #RGB, #RRGGBB, or #RRGGBBAA hex color string."""
    if value is None:
        return allow_empty
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    if not stripped:
        return allow_empty
    return bool(HEX_COLOR_RE.match(stripped))


def valid_overlay_coord(value: Any) -> Optional[int]:
    """Return rounded int coordinate when finite and within [MIN_COORD, MAX_COORD], else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < MIN_COORD or num > MAX_COORD:
        return None
    return int(round(num))


def _valid_int_range(value: Any, low: int, high: int) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < low or num > high:
        return None
    return int(round(num))


def _valid_opacity(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0.0 or num > 1.0:
        return None
    return float(num)


def _normalize_checklist_items(raw_items: Any) -> Optional[list[dict[str, Any]]]:
    if not isinstance(raw_items, (list, tuple)) or not raw_items or len(raw_items) > MAX_CHECKLIST_ITEMS:
        return None
    normalized: list[dict[str, Any]] = []
    for item in raw_items:
        if isinstance(item, str):
            text = item.strip()[:200]
            if not text:
                return None
            normalized.append({"label": text, "text": text, "done": False})
        elif isinstance(item, Mapping):
            raw_text = item.get("label") or item.get("text") or item.get("title") or item.get("name") or ""
            if not isinstance(raw_text, str):
                return None
            text = raw_text.strip()[:200]
            if not text:
                return None
            done_val = item.get("done", False)
            if not isinstance(done_val, bool):
                return None
            normalized.append({"label": text, "text": text, "done": done_val})
        else:
            return None
    return normalized


def validate_overlay_args(tool: str, args: Mapping[str, Any]) -> tuple[bool, str, str]:
    """Validate overlay tool arguments for both policy classification and execution."""
    if tool not in OVERLAY_SCHEMAS:
        return False, "unknown_tool", f"'{tool}' isn't an overlay tool."
    if not isinstance(args, Mapping):
        return False, "invalid_args", f"{tool} arguments must be an object."

    if "id" in args and args.get("id") is not None and not isinstance(args.get("id"), str):
        return False, "invalid_args", "Overlay 'id' must be a string."
    if "label" in args and args.get("label") is not None and not isinstance(args.get("label"), str):
        return False, "invalid_args", "Overlay 'label' must be a string."
    if "title" in args and args.get("title") is not None and not isinstance(args.get("title"), str):
        return False, "invalid_args", "Overlay 'title' must be a string."

    for color_key in ("color", "text_color", "bg_color"):
        if color_key in args and not is_valid_hex_color(args.get(color_key), allow_empty=True):
            return False, "invalid_color", f"Invalid hex color for '{color_key}'."

    if "duration_ms" in args and args.get("duration_ms") is not None:
        if _valid_int_range(args.get("duration_ms"), 0, MAX_DURATION_MS) is None:
            return False, "invalid_args", f"duration_ms must be between 0 and {MAX_DURATION_MS}."

    if "opacity" in args and args.get("opacity") is not None:
        if _valid_opacity(args.get("opacity")) is None:
            return False, "invalid_args", "opacity must be a number between 0.0 and 1.0."

    if tool in ("overlay_circle", "overlay_pointer"):
        if valid_overlay_coord(args.get("x")) is None or valid_overlay_coord(args.get("y")) is None:
            return False, "invalid_coords", f"{tool} requires valid x and y coordinates between {MIN_COORD} and {MAX_COORD}."
        if tool == "overlay_circle" and "radius" in args and args.get("radius") is not None:
            if _valid_int_range(args.get("radius"), 1, MAX_RADIUS) is None:
                return False, "invalid_args", f"radius must be between 1 and {MAX_RADIUS}."
        return True, "", ""

    if tool == "overlay_arrow":
        coords = (
            valid_overlay_coord(args.get("x1")),
            valid_overlay_coord(args.get("y1")),
            valid_overlay_coord(args.get("x2")),
            valid_overlay_coord(args.get("y2")),
        )
        if any(c is None for c in coords):
            return (
                False,
                "invalid_coords",
                f"overlay_arrow requires valid x1, y1, x2, y2 coordinates between {MIN_COORD} and {MAX_COORD}.",
            )
        return True, "", ""

    if tool == "overlay_checklist":
        for coord_key in ("x", "y"):
            if coord_key in args and args.get(coord_key) is not None:
                if valid_overlay_coord(args.get(coord_key)) is None:
                    return False, "invalid_coords", f"overlay_checklist '{coord_key}' must be between {MIN_COORD} and {MAX_COORD}."
        if _normalize_checklist_items(args.get("items")) is None:
            return False, "invalid_args", "overlay_checklist requires a non-empty list of items."
        return True, "", ""

    if tool == "overlay_text":
        for coord_key in ("x", "y"):
            if coord_key in args and args.get(coord_key) is not None:
                if valid_overlay_coord(args.get(coord_key)) is None:
                    return False, "invalid_coords", f"overlay_text '{coord_key}' must be between {MIN_COORD} and {MAX_COORD}."
        text = args.get("text")
        if not isinstance(text, str) or not text.strip():
            return False, "invalid_args", "overlay_text requires non-empty text."
        return True, "", ""

    if tool == "overlay_style":
        if "enabled" in args and args.get("enabled") is not None and not isinstance(args.get("enabled"), bool):
            return False, "invalid_args", "overlay_style 'enabled' must be a boolean."
        return True, "", ""

    return True, "", ""


class OverlayAdapter:
    """Adapter exposing visual coaching overlay tools and publishing EventBus updates."""

    name = "overlay"

    def __init__(
        self,
        bus_publisher: Any = None,
        enabled_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._bus_publisher = bus_publisher
        self._enabled_fn = enabled_fn
        self._enabled_override: Optional[bool] = None
        self._text_color_override: Optional[str] = None
        self._bg_color_override: Optional[str] = None
        self._opacity_override: Optional[float] = None

    def is_enabled(self) -> bool:
        if self._enabled_fn is not None:
            return bool(self._enabled_fn())
        if self._enabled_override is not None:
            return bool(self._enabled_override)
        return _setting_bool("NIKKI_OVERLAY_ENABLED", True)

    def _default_text_color(self) -> str:
        if self._text_color_override:
            return self._text_color_override
        return _setting_str("NIKKI_OVERLAY_TEXT_COLOR", DEFAULT_TEXT_COLOR)

    def _default_bg_color(self) -> str:
        if self._bg_color_override:
            return self._bg_color_override
        return _setting_str("NIKKI_OVERLAY_BG_COLOR", DEFAULT_BG_COLOR)

    def _default_opacity(self) -> float:
        if self._opacity_override is not None:
            return self._opacity_override
        return DEFAULT_OPACITY

    def handles(self, tool_name: str) -> bool:
        return str(tool_name or "").startswith("overlay_")

    def tool_schemas(self, names: Optional[Iterable[str]] = None) -> list[dict]:
        wanted = list(names) if names is not None else list(OVERLAY_SCHEMAS)
        return [OVERLAY_SCHEMAS[n] for n in wanted if n in OVERLAY_SCHEMAS]

    def context(self) -> dict:
        return {"enabled": self.is_enabled()}

    def _publish(self, event_name: str, **payload: Any) -> None:
        if callable(self._bus_publisher):
            self._bus_publisher(event_name, **payload)
        elif self._bus_publisher is not None and callable(getattr(self._bus_publisher, "publish", None)):
            self._bus_publisher.publish(event_name, **payload)

    def clear(self, item_id: str = "") -> None:
        clean_id = str(item_id or "").strip()
        try:
            if clean_id:
                self._publish("coaching_overlay_clear", id=clean_id)
            else:
                self._publish("coaching_overlay_clear")
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.overlay_tools:435", _nikki_exc)

    def close(self) -> None:
        self.clear()

    def call(self, action_or_tool: AgentAction | str, args: Optional[Mapping[str, Any]] = None) -> ToolOutcome:
        if isinstance(action_or_tool, AgentAction):
            tool = action_or_tool.tool
            raw_args = dict(action_or_tool.args or {})
        else:
            tool = str(action_or_tool or "").strip()
            raw_args = dict(args or {})

        if not self.handles(tool) or tool not in OVERLAY_SCHEMAS:
            return ToolOutcome(False, f"{tool or 'unknown'} is not an overlay tool.", {}, "unknown_tool")

        ok, err_code, err_msg = validate_overlay_args(tool, raw_args)
        if not ok:
            return ToolOutcome(False, err_msg, {}, err_code)

        if tool in _SHOW_TOOLS and not self.is_enabled():
            return ToolOutcome(False, "Coaching overlay is disabled.", {}, "overlay_disabled")

        try:
            return self._execute(tool, raw_args)
        except Exception as exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.overlay_tools:461", exc)
            return ToolOutcome(False, f"{tool} failed ({type(exc).__name__}).", {}, "publish_failed")

    def _execute(self, tool: str, args: Mapping[str, Any]) -> ToolOutcome:
        if tool == "overlay_clear":
            item_id = str(args.get("id") or "").strip()
            if item_id:
                self._publish("coaching_overlay_clear", id=item_id)
                return ToolOutcome(
                    True,
                    f"Cleared overlay '{item_id}'.",
                    {"id": item_id, "event": "coaching_overlay_clear", "verified": True},
                )
            self._publish("coaching_overlay_clear")
            return ToolOutcome(
                True,
                "Cleared all overlays.",
                {"event": "coaching_overlay_clear", "verified": True},
            )

        if tool == "overlay_style":
            enabled = bool(args["enabled"]) if args.get("enabled") is not None else True
            text_color = str(args.get("text_color") or "").strip() or self._default_text_color()
            bg_color = str(args.get("bg_color") or "").strip() or self._default_bg_color()
            opacity = (
                _valid_opacity(args.get("opacity"))
                if args.get("opacity") is not None
                else self._default_opacity()
            )
            if opacity is None:
                opacity = DEFAULT_OPACITY
            self._enabled_override = enabled
            if args.get("text_color"):
                self._text_color_override = text_color
            if args.get("bg_color"):
                self._bg_color_override = bg_color
            if args.get("opacity") is not None:
                self._opacity_override = opacity
            payload = {
                "enabled": enabled,
                "text_color": text_color,
                "bg_color": bg_color,
                "opacity": opacity,
            }
            self._publish("coaching_overlay_config", **payload)
            return ToolOutcome(
                True,
                f"Updated overlay style (enabled={enabled}).",
                {**payload, "event": "coaching_overlay_config", "verified": True},
            )

        if tool == "overlay_circle":
            x = valid_overlay_coord(args.get("x"))
            y = valid_overlay_coord(args.get("y"))
            radius = _valid_int_range(args.get("radius"), 1, MAX_RADIUS) if args.get("radius") is not None else 36
            label = str(args.get("label") or "").strip()[:160]
            color = str(args.get("color") or "").strip() or DEFAULT_COLOR
            duration_ms = (
                _valid_int_range(args.get("duration_ms"), 0, MAX_DURATION_MS)
                if args.get("duration_ms") is not None
                else 5000
            )
            item_id = str(args.get("id") or "").strip() or f"circle_{uuid.uuid4().hex[:8]}"
            payload = {
                "id": item_id,
                "kind": "circle",
                "x": x,
                "y": y,
                "radius": radius,
                "label": label,
                "text": label,
                "color": color,
                "text_color": self._default_text_color(),
                "bg_color": self._default_bg_color(),
                "opacity": self._default_opacity(),
                "duration_ms": duration_ms,
            }
            self._publish("coaching_overlay_show", **payload)
            return ToolOutcome(
                True,
                f"Highlighted ({x}, {y}) with circle '{item_id}'.",
                {**payload, "event": "coaching_overlay_show", "verified": True},
            )

        if tool == "overlay_arrow":
            x1 = valid_overlay_coord(args.get("x1"))
            y1 = valid_overlay_coord(args.get("y1"))
            x2 = valid_overlay_coord(args.get("x2"))
            y2 = valid_overlay_coord(args.get("y2"))
            label = str(args.get("label") or "").strip()[:160]
            color = str(args.get("color") or "").strip() or DEFAULT_COLOR
            duration_ms = (
                _valid_int_range(args.get("duration_ms"), 0, MAX_DURATION_MS)
                if args.get("duration_ms") is not None
                else 5000
            )
            item_id = str(args.get("id") or "").strip() or f"arrow_{uuid.uuid4().hex[:8]}"
            payload = {
                "id": item_id,
                "kind": "arrow",
                "x": x1,
                "y": y1,
                "x2": x2,
                "y2": y2,
                "label": label,
                "text": label,
                "color": color,
                "text_color": self._default_text_color(),
                "bg_color": self._default_bg_color(),
                "opacity": self._default_opacity(),
                "duration_ms": duration_ms,
            }
            self._publish("coaching_overlay_show", **payload)
            return ToolOutcome(
                True,
                f"Drew arrow from ({x1}, {y1}) to ({x2}, {y2}) as '{item_id}'.",
                {**payload, "event": "coaching_overlay_show", "verified": True},
            )

        if tool == "overlay_pointer":
            x = valid_overlay_coord(args.get("x"))
            y = valid_overlay_coord(args.get("y"))
            label = str(args.get("label") or "").strip()[:160]
            color = str(args.get("color") or "").strip() or DEFAULT_COLOR
            duration_ms = (
                _valid_int_range(args.get("duration_ms"), 0, MAX_DURATION_MS)
                if args.get("duration_ms") is not None
                else 4000
            )
            item_id = str(args.get("id") or "").strip() or f"pointer_{uuid.uuid4().hex[:8]}"
            payload = {
                "id": item_id,
                "kind": "pointer",
                "x": x,
                "y": y,
                "label": label,
                "text": label,
                "color": color,
                "text_color": self._default_text_color(),
                "bg_color": self._default_bg_color(),
                "opacity": self._default_opacity(),
                "duration_ms": duration_ms,
            }
            self._publish("coaching_overlay_show", **payload)
            return ToolOutcome(
                True,
                f"Placed pointer at ({x}, {y}) as '{item_id}'.",
                {**payload, "event": "coaching_overlay_show", "verified": True},
            )

        if tool == "overlay_checklist":
            items = _normalize_checklist_items(args.get("items")) or []
            title = str(args.get("title") or "").strip()[:120]
            x = valid_overlay_coord(args.get("x")) if args.get("x") is not None else 40
            y = valid_overlay_coord(args.get("y")) if args.get("y") is not None else 40
            text_color = str(args.get("text_color") or "").strip() or self._default_text_color()
            bg_color = str(args.get("bg_color") or "").strip() or self._default_bg_color()
            duration_ms = (
                _valid_int_range(args.get("duration_ms"), 0, MAX_DURATION_MS)
                if args.get("duration_ms") is not None
                else 15000
            )
            item_id = str(args.get("id") or "").strip() or "checklist"
            payload = {
                "id": item_id,
                "kind": "checklist",
                "x": x,
                "y": y,
                "title": title,
                "items": items,
                "color": text_color,
                "text_color": text_color,
                "bg_color": bg_color,
                "opacity": self._default_opacity(),
                "duration_ms": duration_ms,
            }
            self._publish("coaching_overlay_show", **payload)
            shown = title or "; ".join(i["label"] for i in items[:3])
            return ToolOutcome(
                True,
                f"Showed a {len(items)}-step checklist on screen: {shown[:120]}",
                {**payload, "event": "coaching_overlay_show", "verified": True},
            )

        # overlay_text
        text = str(args.get("text") or "").strip()[:500]
        x = valid_overlay_coord(args.get("x")) if args.get("x") is not None else 40
        y = valid_overlay_coord(args.get("y")) if args.get("y") is not None else 40
        text_color = str(args.get("text_color") or "").strip() or self._default_text_color()
        bg_color = str(args.get("bg_color") or "").strip() or self._default_bg_color()
        opacity = (
            _valid_opacity(args.get("opacity"))
            if args.get("opacity") is not None
            else self._default_opacity()
        )
        if opacity is None:
            opacity = DEFAULT_OPACITY
        duration_ms = (
            _valid_int_range(args.get("duration_ms"), 0, MAX_DURATION_MS)
            if args.get("duration_ms") is not None
            else 5000
        )
        item_id = str(args.get("id") or "").strip() or f"text_{uuid.uuid4().hex[:8]}"
        payload = {
            "id": item_id,
            "kind": "text",
            "x": x,
            "y": y,
            "text": text,
            "label": text,
            "color": text_color,
            "text_color": text_color,
            "bg_color": bg_color,
            "opacity": opacity,
            "duration_ms": duration_ms,
        }
        self._publish("coaching_overlay_show", **payload)
        return ToolOutcome(
            True,
            f"Showed on screen: {text[:120]}",
            {**payload, "event": "coaching_overlay_show", "verified": True},
        )
