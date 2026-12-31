from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Any, Iterable, Mapping, Optional, Sequence

import numpy as np
from PIL import ImageColor

from nikki.agent import app_surface

MAX_RUNS = 200_000
MIN_AREA = 60
MIN_CLEARANCE = 4
MAX_AREAS = 24

_CANVAS_RE = re.compile(r"\b(?:canvas|artboard|drawing (?:area|board|surface))\b", re.IGNORECASE)
_CANVAS_IDS = frozenset({"canvas", "image", "drawingcanvas", "inkcanvas", "artboard"})
_TOOLS = {
    "fill": re.compile(r"(?:colou?r |flood |bucket )?fill(?: (?:tool|bucket|with colou?r))?|(?:paint ?)?bucket(?: fill)?", re.IGNORECASE),
    "pen": re.compile(r"pencil|pen|freehand|draw", re.IGNORECASE),
    "brush": re.compile(r"(?:paint ?)?brush(?:es)?", re.IGNORECASE),
    "text": re.compile(r"(?:add |insert )?text(?: box)?|type", re.IGNORECASE),
    "undo": re.compile(r"undo(?:\b.{0,40})?", re.IGNORECASE),
}
_TOOL_TAIL_RE = re.compile(r"\s*(?:\((?:ctrl|alt|shift|cmd)\b[^)]*\)|tool)\s*$", re.IGNORECASE)
_PALETTE_RE = re.compile(r"\b(?:colou?rs?|palette|swatch(?:es)?)\b", re.IGNORECASE)
_NOT_SWATCH_RE = re.compile(r"\b(?:edit|custom|more|add|picker|colou?r \d|palette|wheel)\b", re.IGNORECASE)

_MORE_COLOURS = {
    "rose": (255, 174, 201), "sky": (135, 206, 235), "skin": (255, 219, 172), "peach": (255, 203, 164),
    "cream": (255, 253, 208), "mustard": (225, 173, 1), "wood": (160, 100, 60), "brick": (178, 34, 34),
    "golden": (255, 215, 0), "bluegrey": (112, 146, 190), "bluegray": (112, 146, 190), "lightyellow": (239, 228, 176),
    "lightturquoise": (153, 217, 234), "darkpink": (231, 84, 128), "lightpink": (255, 182, 193),
    "lightpurple": (200, 191, 231), "darkpurple": (75, 0, 110), "lightbrown": (185, 122, 87),
    "darkbrown": (92, 51, 23), "darkyellow": (204, 170, 0), "brightred": (255, 0, 0), "brightgreen": (0, 220, 60),
    "brightblue": (0, 90, 255), "lightred": (255, 110, 110), "lightorange": (255, 190, 110), "navyblue": (0, 0, 128),
    "royalblue": (65, 105, 225), "babyblue": (137, 207, 240), "babypink": (255, 182, 193), "hotpink": (255, 105, 180),
    "grassgreen": (76, 175, 80), "leafgreen": (60, 150, 60),
}
_EVERYDAY = (
    ("black", (0, 0, 0)), ("dark grey", (80, 80, 80)), ("grey", (127, 127, 127)), ("light grey", (195, 195, 195)),
    ("white", (255, 255, 255)), ("dark red", (136, 0, 21)), ("red", (237, 28, 36)), ("red", (255, 0, 0)),
    ("orange", (255, 127, 39)), ("orange", (255, 165, 0)), ("yellow", (255, 242, 0)), ("light yellow", (239, 228, 176)),
    ("gold", (255, 201, 14)), ("green", (34, 177, 76)), ("green", (0, 128, 0)), ("green", (0, 220, 60)),
    ("lime", (181, 230, 29)), ("sky blue", (0, 162, 232)), ("light blue", (153, 217, 234)), ("blue", (63, 72, 204)),
    ("blue", (0, 0, 255)), ("dark blue", (0, 0, 120)), ("blue-grey", (112, 146, 190)), ("purple", (163, 73, 164)),
    ("purple", (128, 0, 128)), ("lavender", (200, 191, 231)), ("pink", (255, 174, 201)), ("pink", (255, 105, 180)),
    ("brown", (185, 122, 87)), ("brown", (139, 69, 19)), ("beige", (245, 235, 215)),
)
_PARTS = {
    "house": {"roof": (50, 28), "walls": (20, 74), "door": (50, 86)},
    "tree": {"leaves": (50, 42), "trunk": (50, 82)},
    "moon": {"moon": (16, 50)},
    "flower": {"flower centre": (50, 32), "petal 1": (72, 32), "petal 2": (57, 53), "petal 3": (32, 45),
               "petal 4": (32, 19), "petal 5": (57, 11)},
}
_RING = [(50 + 50 * math.cos(i * math.pi / 16), 50 + 50 * math.sin(i * math.pi / 16)) for i in range(33)]
_BUMPS = ((25, 62, 22), (45, 42, 27), (72, 55, 24))


@dataclass(frozen=True)
class Area:
    number: int
    name: str
    point: tuple[int, int]
    box: tuple[int, int, int, int]
    size: int
    colour: tuple[int, int, int]
    edge: bool
    look: str = ""


@dataclass(frozen=True)
class Swatch:
    node: Mapping[str, Any]
    name: str
    colour: Optional[tuple[int, int, int]]


def canvas_node(look: app_surface.Look) -> Optional[dict]:
    whole = max(app_surface._area(look.window.get("rect")), 1.0)
    found = []
    for node in look.nodes:
        if node.get("role") in ("btn", "menu", "text", "link", "tab", "rad", "chk", "slider"):
            continue
        named = _CANVAS_RE.search(str(node.get("name") or ""))
        if not named and str(node.get("automation_id") or "").lower() not in _CANVAS_IDS:
            continue
        size = app_surface._area(node.get("rect"))
        if size >= 20_000 and size >= whole * 0.05:
            found.append((size, node))
    if not found or not (tool(look, "pen") or tool(look, "brush") or tool(look, "fill")):
        return None
    return max(found, key=lambda item: item[0])[1]


def tool(look: app_surface.Look, kind: str) -> Optional[dict]:
    wanted, found = _TOOLS[kind], []
    for node in app_surface.usable(look):
        name = _TOOL_TAIL_RE.sub("", str(node.get("name") or "").strip())
        if node.get("is_enabled") is False or not name or not wanted.fullmatch(name):
            continue
        actions = set(node.get("actions") or ())
        if actions & {"tog", "sel", "inv"}:
            found.append((0 if actions & {"tog", "sel"} else 1, len(name), node))
    return min(found, key=lambda item: item[:2])[2] if found else None


def _plain(name: str) -> str:
    text = re.sub(r"[^a-z]", "", str(name or "").lower().replace("colour", "").replace("color", ""))
    return text.replace("gray", "grey")


def colour_value(name: str) -> Optional[tuple[int, int, int]]:
    key = _plain(name)
    if not key:
        return None
    if key in _MORE_COLOURS:
        return _MORE_COLOURS[key]
    raw = ImageColor.colormap.get(key) or ImageColor.colormap.get(key.replace("grey", "gray"))
    if raw is None:
        words = re.findall(r"[a-z]+", str(name or "").lower())
        return colour_value(words[-1]) if len(words) > 1 else None
    return tuple(ImageColor.getrgb(raw)[:3]) if isinstance(raw, str) else tuple(raw[:3])


def is_colour(name: str) -> bool:
    return colour_value(name) is not None


def _lab(rgb: Sequence[int]) -> tuple[float, float, float]:
    linear = []
    for value in rgb:
        v = value / 255.0
        linear.append(((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92)
    r, g, b = linear
    parts = []
    for v in ((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b,
              (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883):
        parts.append(v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116)
    x, y, z = parts
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def colour_gap(a: Sequence[int], b: Sequence[int]) -> float:
    return math.dist(_lab(a), _lab(b))


def colour_word(rgb: Sequence[int]) -> str:
    return min(_EVERYDAY, key=lambda item: colour_gap(item[1], rgb))[0]


def palette(look: app_surface.Look, window_pixels: Optional[np.ndarray] = None) -> list[Swatch]:
    homes = [n for n in look.nodes if n.get("role") in ("group", "list", "table")
             and _PALETTE_RE.search(str(n.get("name") or ""))]
    left, top = (look.window.get("rect") or [0, 0])[:2]
    out: dict[str, Swatch] = {}
    for node in look.nodes:
        name, rect = str(node.get("name") or "").strip(), node.get("rect") or ()
        if node.get("role") not in ("item", "btn", "rad") or not name or len(rect) != 4:
            continue
        if node.get("is_enabled") is False or not ({"inv", "sel", "tog"} & set(node.get("actions") or ())):
            continue
        wide, high = rect[2] - rect[0], rect[3] - rect[1]
        if not 6 <= wide <= 90 or not 6 <= high <= 90 or max(wide, high) > 2.5 * min(wide, high):
            continue
        if _NOT_SWATCH_RE.search(name) or not (
                colour_value(name) or any(app_surface._inside(rect, home.get("rect")) for home in homes)):
            continue
        sample = None
        if window_pixels is not None:
            x, y = (rect[0] + rect[2]) // 2 - left, (rect[1] + rect[3]) // 2 - top
            if 1 <= y < window_pixels.shape[0] - 1 and 1 <= x < window_pixels.shape[1] - 1:
                spot = window_pixels[y - 1:y + 2, x - 1:x + 2].reshape(-1, 3)
                sample = tuple(int(v) for v in np.median(spot, axis=0))
        key = name.lower()
        if key not in out or node.get("role") != "item":
            out[key] = Swatch(node, name, sample or colour_value(name))
    return list(out.values())


def pick_swatch(wanted: str, swatches: Iterable[Swatch]) -> Optional[Swatch]:
    choices, key = list(swatches), _plain(wanted)
    for swatch in choices:
        if key and _plain(swatch.name) == key:
            return swatch
    value = colour_value(wanted)
    known = [s for s in choices if s.colour is not None]
    if value is None or not known:
        return None
    return min(known, key=lambda s: colour_gap(s.colour, value))


class Picture:
    def __init__(self, pixels: np.ndarray, left: int = 0, top: int = 0) -> None:
        self.pixels = np.ascontiguousarray(pixels[..., :3]).astype(np.uint8, copy=False)
        self.left, self.top = int(left), int(top)
        self.height, self.width = self.pixels.shape[:2]
        p = self.pixels.astype(np.uint32)
        self.codes = (p[..., 0] << 16) | (p[..., 1] << 8) | p[..., 2]
        self._runs: Optional[np.ndarray] = None
        self._root: Optional[np.ndarray] = None
        self._areas: Optional[list[Area]] = None
        self.readable = True

    def screen(self, point: Sequence[float]) -> tuple[int, int]:
        return self.left + round(point[0]), self.top + round(point[1])

    def _segment(self) -> None:
        if self._runs is not None or not self.readable:
            return
        change = np.ones((self.height, self.width), dtype=bool)
        change[:, 1:] = self.codes[:, 1:] != self.codes[:, :-1]
        count = int(np.count_nonzero(change))
        if count > MAX_RUNS or self.width < 8 or self.height < 8:
            self.readable = False
            return
        runs = (np.cumsum(change.ravel(), dtype=np.int64) - 1).reshape(self.height, self.width)
        joined = self.codes[1:] == self.codes[:-1]
        joined &= change[1:] | change[:-1]
        upper, lower = runs[:-1][joined], runs[1:][joined]
        root = np.arange(count, dtype=np.int64)
        while True:
            a, b = root[upper], root[lower]
            split = a != b
            if not split.any():
                break
            low, high = np.minimum(a, b)[split], np.maximum(a, b)[split]
            np.minimum.at(root, high, low)
            while True:
                above = root[root]
                if np.array_equal(above, root):
                    break
                root = above
        self._runs, self._root = runs, root

    def mask(self, point: Sequence[int]) -> np.ndarray:
        self._segment()
        x, y = int(point[0]), int(point[1])
        if self._runs is None:
            return np.zeros((self.height, self.width), dtype=bool)
        return self._root[self._runs] == self._root[self._runs[y, x]]

    def _clearance(self, mask: np.ndarray, x: int, y: int) -> int:
        row, column = mask[y], mask[:, x]
        left = np.flatnonzero(~row[:x + 1])
        right = np.flatnonzero(~row[x:])
        up = np.flatnonzero(~column[:y + 1])
        down = np.flatnonzero(~column[y:])
        return int(min(
            x - left[-1] if left.size else x + 1, right[0] if right.size else row.size - x,
            y - up[-1] if up.size else y + 1, down[0] if down.size else column.size - y,
        ))

    def areas(self) -> list[Area]:
        if self._areas is not None:
            return self._areas
        self._segment()
        self._areas = []
        if self._runs is None:
            return self._areas
        starts = np.flatnonzero(np.diff(self._runs.ravel(), prepend=-1))
        lengths = np.diff(np.append(starts, self._runs.size))
        rows, first = starts // self.width, starts % self.width
        last = first + lengths - 1
        owner = self._root[np.arange(starts.size)]
        sizes = np.bincount(owner, weights=lengths, minlength=starts.size)
        found = []
        for root in np.argsort(-sizes)[:MAX_AREAS * 4]:
            size = int(sizes[root])
            if size < MIN_AREA or len(found) >= MAX_AREAS:
                break
            own = owner == root
            r, f, l, n = rows[own], first[own], last[own], lengths[own]
            box = int(f.min()), int(r.min()), int(l.max()) + 1, int(r.max()) + 1
            region = self._root[self._runs[box[1]:box[3], box[0]:box[2]]] == root
            order = np.argsort(-n)
            tries = np.unique(np.concatenate([order[:24], np.linspace(0, n.size - 1, min(n.size, 24)).astype(int)]))
            best = (-1, 0, 0)
            for i in tries:
                x, y = int((f[i] + l[i]) // 2) - box[0], int(r[i]) - box[1]
                best = max(best, (self._clearance(region, x, y), -x, -y))
            if best[0] < MIN_CLEARANCE:
                continue
            x, y = box[0] - best[1], box[1] - best[2]
            edge = box[0] <= 1 or box[1] <= 1 or box[2] >= self.width - 1 or box[3] >= self.height - 1
            found.append(Area(0, "", (x, y), box, size, tuple(int(v) for v in self.pixels[y, x]), edge))
        self._areas = found
        return found

    def background(self) -> Optional[Area]:
        edges = [a for a in self.areas() if a.edge]
        return max(edges, key=lambda a: a.size) if edges else None

    def ink(self) -> np.ndarray:
        ground = self.background()
        if ground is None:
            return np.ones((self.height, self.width), dtype=bool)
        r, g, b = ground.colour
        inked = self.codes != np.uint32((r << 16) | (g << 8) | b)
        inked[:3], inked[-3:], inked[:, :3], inked[:, -3:] = False, False, False, False
        return inked

    def drawing_box(self) -> Optional[tuple[int, int, int, int]]:
        inked = self.ink()
        rows, columns = np.flatnonzero(inked.any(axis=1)), np.flatnonzero(inked.any(axis=0))
        if rows.size == 0:
            return None
        return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


def _line_points(points: Sequence[Sequence[float]], gap: float = 3.0) -> list[tuple[float, float]]:
    out = []
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        steps = max(1, int(math.dist((x1, y1), (x2, y2)) / gap))
        out.extend((x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps) for i in range(steps + 1))
    return out


def line_share(picture: Picture, lines: Iterable[Sequence[Sequence[float]]]) -> float:
    inked, hits, total = picture.ink(), 0, 0
    for line in lines:
        for x, y in _line_points(line):
            total += 1
            left, top = max(0, round(x) - 2), max(0, round(y) - 2)
            hits += bool(inked[top:round(y) + 3, left:round(x) + 3].any())
    return hits / total if total else 0.0


def shape_lines(what: str) -> list[list[tuple[float, float]]]:
    from nikki.agent.skills.paint import SHAPES

    key = re.sub(r"[^a-z]", "", str(what or "").lower())
    key = {"home": "house", "box": "square", "rect": "rectangle", "ball": "circle", "ellipse": "oval", "sunshine": "sun",
           "hut": "house", "cottage": "house", "straightline": "line", "pinetree": "tree", "love": "heart",
           "hill": "mountain", "mountains": "mountain", "clouds": "cloud", "stars": "star"}.get(key, key)
    if key not in SHAPES and key.endswith("s") and key[:-1] in {*SHAPES, "star", "heart", "cloud", "flower"}:
        key = key[:-1]
    if key == "star":
        tips = [(50 + (50 if i % 2 == 0 else 20) * math.sin(i * math.pi / 5),
                 50 - (50 if i % 2 == 0 else 20) * math.cos(i * math.pi / 5)) for i in range(11)]
        return [tips]
    if key == "heart":
        turn = [i * math.pi / 20 for i in range(41)]
        curve = [(16 * math.sin(t) ** 3, 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) for t in turn]
        return [[(50 + x * 3.05, 41 - y * 3.05) for x, y in curve]]
    if key == "cloud":
        return [_cloud()]
    if key == "moon":
        outer = [(45 + 45 * math.cos(math.radians(a)), 50 + 48 * math.sin(math.radians(a))) for a in range(60, 301, 12)]
        inner = [(63 + 31 * math.cos(math.radians(a)), 50 + 41.6 * math.sin(math.radians(a))) for a in range(300, 59, -12)]
        return [[*outer, *inner, outer[0]]]
    if key == "mountain":
        return [[(0, 100), (35, 15), (58, 62), (72, 38), (100, 100), (0, 100)]]
    if key == "diamond":
        return [[(50, 0), (100, 50), (50, 100), (0, 50), (50, 0)]]
    if key == "flower":
        petals = [[(50 + 22 * math.cos(a) + 13 * math.cos(math.radians(t)), 32 + 22 * math.sin(a) + 13 * math.sin(math.radians(t)))
                   for t in range(0, 361, 30)] for a in (i * math.pi / 2.5 for i in range(5))]
        heart = [(50 + 9 * math.cos(math.radians(t)), 32 + 9 * math.sin(math.radians(t))) for t in range(0, 361, 30)]
        return [*petals, heart, [(50, 67), (50, 100)]]
    segments = SHAPES.get(key)
    if not segments:
        return []
    lines: list[list[tuple[float, float]]] = []
    for x1, y1, x2, y2 in segments:
        if lines and lines[-1][-1] == (x1, y1):
            lines[-1].append((x2, y2))
        else:
            lines.append([(x1, y1), (x2, y2)])
    return lines


def _cloud() -> list[tuple[float, float]]:
    outline = []
    for x in np.linspace(3, 96, 32):
        tops = [cy - math.sqrt(r * r - (x - cx) ** 2) for cx, cy, r in _BUMPS if abs(x - cx) < r]
        outline.append((float(x), float(min(tops)) if tops else 62.0))
    return [(3.0, 80.0), *outline, (96.0, 80.0), (3.0, 80.0)]


def fit_lines(lines: Iterable[Sequence[Sequence[float]]], box: Sequence[float], *, design: float = 100.0
              ) -> list[list[tuple[int, int]]]:
    left, top, right, bottom = box
    out = []
    for line in lines:
        points = []
        for x, y in line:
            spot = round(left + x * (right - left) / design), round(top + y * (bottom - top) / design)
            if not points or points[-1] != spot:
                points.append(spot)
        if len(points) == 1:
            points.append((points[0][0] + 1, points[0][1]))
        out.append(points)
    return out


def _part_points(mark: Mapping[str, Any]) -> dict[str, tuple[float, float]]:
    what = str(mark.get("what") or "").lower()
    given = mark.get("parts")
    return dict(given) if isinstance(given, Mapping) else _PARTS.get(what, {what: (50, 50)} if what else {})


def _mark_box(mark: Mapping[str, Any], shift: Sequence[int]) -> Optional[tuple[float, float, float, float]]:
    raw = mark.get("box")
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    return raw[0] + shift[0], raw[1] + shift[1], raw[2] + shift[0], raw[3] + shift[1]


def _still_there(picture: Picture, mark: Mapping[str, Any], box: Sequence[float]) -> bool:
    lines = shape_lines(str(mark.get("what") or "")) or mark.get("lines") or []
    if not lines:
        return False
    return line_share(picture, fit_lines(lines, box)) >= 0.8


def _shape_word(area: Area) -> str:
    wide, high = area.box[2] - area.box[0], area.box[3] - area.box[1]
    share = area.size / max(1, wide * high)
    if share >= 0.93:
        return "square" if 0.85 <= wide / max(1, high) <= 1.18 else "rectangle"
    if 0.74 <= share <= 0.82:
        return "circle" if 0.85 <= wide / max(1, high) <= 1.18 else "oval"
    return "triangle" if 0.44 <= share <= 0.56 else "shape"


def _place_word(area: Area, whole: Sequence[float]) -> str:
    x = ((area.box[0] + area.box[2]) / 2 - whole[0]) / max(1, whole[2] - whole[0])
    y = ((area.box[1] + area.box[3]) / 2 - whole[1]) / max(1, whole[3] - whole[1])
    down = "top" if y < 0.34 else "bottom" if y > 0.66 else "middle"
    across = "left" if x < 0.34 else "right" if x > 0.66 else ""
    return " ".join(part for part in (down, across) if part)


def named_areas(picture: Picture, marks: Iterable[Mapping[str, Any]] = (), shift: Sequence[int] = (0, 0)) -> list[Area]:
    found = picture.areas()
    ground = picture.background()
    names: dict[tuple[int, int], tuple[str, str]] = {}
    for mark in marks:
        box = _mark_box(mark, shift)
        if box is None or not _still_there(picture, mark, box):
            continue
        what, parts = str(mark.get("what") or "").lower(), _part_points(mark)
        for part, (px, py) in parts.items():
            x, y = round(box[0] + px * (box[2] - box[0]) / 100), round(box[1] + py * (box[3] - box[1]) / 100)
            if not (0 <= x < picture.width and 0 <= y < picture.height):
                continue
            region = picture.mask((x, y))
            area = next((a for a in found if region[a.point[1], a.point[0]]), None)
            if area is not None and area is not ground and area.point not in names:
                names[area.point] = part, f"part of the {what}" if part != what else ""
    whole = picture.drawing_box() or (0, 0, picture.width, picture.height)
    inner = sorted((a for a in found if a is not ground), key=lambda a: (a.box[1], a.box[0]))
    out: list[Area] = []
    used: dict[str, int] = {}
    for area in inner:
        words = f"{_shape_word(area)}, {_place_word(area, whole)}"
        name, about = names.get(area.point, ("", ""))
        name = name or f"{_place_word(area, whole)} {_shape_word(area)}"
        used[name] = used.get(name, 0) + 1
        if used[name] > 1:
            name = f"{name} {used[name]}"
        out.append(replace(area, number=len(out) + 1, name=name, look=", ".join(w for w in (words, about) if w)))
    if ground is not None:
        out.append(replace(ground, number=len(out) + 1, name="background", look="everything around the drawing"))
    return out


def paint_state(area: Area, ground: Optional[Area]) -> str:
    if ground is not None and area.name != "background" and area.colour == ground.colour:
        return "not coloured yet"
    return colour_word(area.colour)


def describe_areas(areas: Sequence[Area]) -> str:
    ground = next((a for a in areas if a.name == "background"), None)
    return "\n".join(f"{a.number}. {a.name} ({a.look}): {paint_state(a, ground)}" for a in areas)


def find_area(areas: Sequence[Area], wanted: Any) -> Optional[Area]:
    text = str(wanted if wanted is not None else "").strip().lower()
    if not text:
        return None
    number = re.fullmatch(r"(?:area |part |number |#)?(\d{1,2})\.?", text)
    if number:
        return next((a for a in areas if a.number == int(number.group(1))), None)
    text = re.sub(r"^(?:the|my|its|area|part)\s+", "", text)
    same = {"wall": "walls", "body": "walls", "house": "walls", "leaf": "leaves", "foliage": "leaves", "sky": "background",
            "bg": "background", "canvas": "background", "page": "background", "gate": "door", "top": "roof"}
    for want in (text, same.get(text, ""), text.rstrip("s"), f"{text}s"):
        hit = next((a for a in areas if want and a.name == want), None)
        if hit is not None:
            return hit
    words = set(re.findall(r"[a-z]+", text))
    scored = [(len(words & set(re.findall(r"[a-z]+", f"{a.name} {a.look}".lower()))), -i, a) for i, a in enumerate(areas)]
    best = max(scored, default=(0, 0, None), key=lambda item: item[:2])
    return best[2] if best[0] > 0 else None


_EVERY_PART_RE = re.compile(
    r"^(?:(?:the |my )?(?:whole|entire|complete|full)\b.*|every ?thing|every (?:part|area)|all(?: of (?:it|them))?|"
    r"all (?:the )?(?:parts|areas|things|shapes)|it|them|this|the (?:drawing|picture))$")


def find_areas(areas: Sequence[Area], wanted: Any) -> list[Area]:
    text = " ".join(str(wanted if wanted is not None else "").lower().split())
    inner = [a for a in areas if a.name != "background"]
    if _EVERY_PART_RE.match(text):
        return inner
    stem = re.sub(r"^(?:the|my|its|all|all the)\s+", "", text).rstrip("s")
    group = [a for a in inner if stem and re.fullmatch(rf"{re.escape(stem)} \d+", a.name)]
    if len(group) > 1 and text.endswith("s"):
        return group
    whole = [a for a in inner if stem and a.look.endswith(f"part of the {stem}")]
    if whole and stem != "house" and not any(a.name == stem for a in inner):
        return whole
    found = find_area(areas, text)
    return [found] if found is not None else []


@dataclass(frozen=True)
class Fill:
    colour: tuple[int, int, int]
    share: float
    spilled: int
    changed: bool


def fill_result(before: Picture, after: Picture, area: Area) -> Optional[Fill]:
    if before.pixels.shape != after.pixels.shape:
        return None
    region = before.mask(area.point)
    inside = after.codes[region]
    if inside.size == 0:
        return None
    values, counts = np.unique(inside, return_counts=True)
    top = int(np.argmax(counts))
    code = int(values[top])
    colour = (code >> 16) & 255, (code >> 8) & 255, code & 255
    moved = after.codes != before.codes
    return Fill(colour, float(counts[top] / inside.size), int(np.count_nonzero(moved & ~region)), colour != area.colour)


def picture_change(before: Picture, after: Picture) -> float:
    if before.pixels.shape != after.pixels.shape:
        return 1.0
    return float(np.count_nonzero(before.codes != after.codes) / before.codes.size)


_SPOTS = (
    (r"top[- ]?left|left (?:top|upper)|upper left", (0.13, 0.15)), (r"top[- ]?right|right (?:top|upper)|upper right|corner", (0.87, 0.15)),
    (r"bottom[- ]?left|lower left", (0.13, 0.85)), (r"bottom[- ]?right|lower right", (0.87, 0.85)),
    (r"top|sky|above everything", (0.5, 0.14)), (r"bottom|ground|floor", (0.5, 0.88)),
    (r"left", (0.14, 0.5)), (r"right", (0.86, 0.5)), (r"middle|cent(?:er|re)", (0.5, 0.5)),
)
_SIDES = re.compile(
    r"(?P<way>above|over|on top of|below|under(?:neath)?|beneath|left of|right of|next to|beside|near|by|around|inside|within|in|on)\s+"
    r"(?:the |my |a |that )?(?P<what>[a-z][a-z ]{1,30})$", re.IGNORECASE)


def _target(picture: Picture, where: str, areas: Sequence[Area]) -> tuple[tuple[float, float], Optional[Area], str]:
    text = " ".join(str(where or "").lower().split())
    side = _SIDES.search(text)
    if side:
        area = find_area(areas, side.group("what")) if areas else None
        area = None if area is not None and area.name == "background" else area
        whole = picture.drawing_box()
        parts = [a.box for a in areas if a.look.endswith(f"part of the {side.group('what').strip()}")]
        if parts:
            box = (min(b[0] for b in parts), min(b[1] for b in parts), max(b[2] for b in parts), max(b[3] for b in parts))
        else:
            box = area.box if area is not None else whole
        spot = any(re.search(rf"\b(?:{words})\b", side.group("what")) for words, _ in _SPOTS)
        if box is not None and not (area is None and not parts and spot):
            x, y, wide, high = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box[2] - box[0], box[3] - box[1]
            way = side.group("way")
            if way in ("above", "over", "on top of"):
                return (x, box[1] - high * 0.3), None, "above"
            if way in ("below", "under", "underneath", "beneath"):
                return (x, box[3] + high * 0.2), None, "below"
            if way == "left of":
                return (box[0] - wide * 0.5, y), None, "beside"
            if way in ("inside", "within", "in", "on") and area is not None:
                return (x, y), area, "inside"
            return (box[2] + wide * 0.5, y), None, "beside"
    for words, (u, v) in _SPOTS:
        if re.search(rf"\b(?:{words})\b", text):
            return (u * picture.width, v * picture.height), None, "spot"
    whole = picture.drawing_box()
    if whole is None:
        return (picture.width / 2, picture.height / 2), None, "spot"
    room_right, room_left = picture.width - whole[2], whole[0]
    x = whole[2] + room_right / 2 if room_right >= room_left else room_left / 2
    return (x, (whole[1] + whole[3]) / 2), None, "beside"


def free_box(picture: Picture, wide: float, high: float, where: str = "", areas: Sequence[Area] = (), *,
             margin: int = 8, smallest: float = 0.3) -> Optional[tuple[int, int, int, int]]:
    (cx, cy), inside, _way = _target(picture, where, areas)
    if inside is not None:
        busy = ~picture.mask(inside.point)
    else:
        busy = picture.ink()
        busy[:4], busy[-4:], busy[:, :4], busy[:, -4:] = True, True, True, True
    total = np.zeros((picture.height + 1, picture.width + 1), dtype=np.int64)
    total[1:, 1:] = np.cumsum(np.cumsum(busy, axis=0, dtype=np.int64), axis=1)
    scale = 1.0
    while scale >= smallest:
        w, h = max(8, round(wide * scale)), max(8, round(high * scale))
        pad = margin if inside is None else 3
        full_w, full_h = w + 2 * pad, h + 2 * pad
        if full_w <= picture.width and full_h <= picture.height:
            step = max(2, min(full_w, full_h) // 12)
            ys, xs = np.arange(0, picture.height - full_h + 1, step), np.arange(0, picture.width - full_w + 1, step)
            grid_y, grid_x = np.meshgrid(ys, xs, indexing="ij")
            taken = (total[grid_y + full_h, grid_x + full_w] - total[grid_y, grid_x + full_w]
                     - total[grid_y + full_h, grid_x] + total[grid_y, grid_x])
            open_ = taken == 0
            if open_.any():
                far = np.hypot(grid_x + full_w / 2 - cx, grid_y + full_h / 2 - cy)
                far[~open_] = np.inf
                i = int(np.argmin(far))
                near_enough = float(far.flat[i]) <= 0.35 * math.hypot(picture.width, picture.height) or scale * 0.8 < smallest
                if near_enough:
                    left, top = int(grid_x.flat[i]) + pad, int(grid_y.flat[i]) + pad
                    return left, top, left + w, top + h
        scale *= 0.8
    return None
