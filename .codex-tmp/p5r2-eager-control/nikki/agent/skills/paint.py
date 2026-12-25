"""Evidence and proposals for Paint drawings. No input or approval APIs."""

from __future__ import annotations

import base64
import io
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from nikki.agent import files, gateway
from nikki.agent.nuace import Blocked, Goal, Pending, Proposal, Subgoal
from nikki.perception import dpi

# Geometry in design space, independent of the screen, window and saved image.
_BOX = ((0, 45, 100, 45), (100, 45, 100, 100), (100, 100, 0, 100), (0, 100, 0, 45))
SHAPES = {
    "house": _BOX + ((0, 45, 50, 0), (50, 0, 100, 45), (40, 100, 40, 70), (40, 70, 60, 70), (60, 70, 60, 100)),
    "triangle": ((0, 100, 50, 0), (50, 0, 100, 100), (100, 100, 0, 100)),
    "line": ((0, 0, 100, 100),),
}
_RECT = ((0, 0, 100, 0), (100, 0, 100, 100), (100, 100, 0, 100), (0, 100, 0, 0))
_RING = [(round(50 + 50 * math.cos(i * math.pi / 16)), round(50 + 50 * math.sin(i * math.pi / 16))) for i in range(32)]
_OVAL = tuple((*pt, *_RING[(i + 1) % len(_RING)]) for i, pt in enumerate(_RING))
SHAPES.update(rectangle=_RECT, square=_RECT, circle=_OVAL, oval=_OVAL)
_TOOLS = {
    "line": "Line",
    "circle": "Oval",
    "oval": "Oval",
    "triangle": "Triangle",
    "rectangle": "Rectangle",
    "square": "Rectangle",
    "house": "Pencil",
}
_COLOURS = {"red": "Red", "green": "Green", "blue": "Indigo", "black": "Black"}


@dataclass(frozen=True)
class PaintGoal(Goal):
    shape: str
    tool: str
    colour: str
    existing: bool


def understand(text: str) -> PaintGoal:
    text = " ".join(re.sub(r"[,;]|\bthen\b", " ", text, flags=re.I).split()).rstrip(".!?")
    text = re.sub(r"^(?:(?:hey )?nikki )?(?:(?:can|could|would) you )?(?:please )?", "", text, flags=re.I)
    text = re.sub(r"\s+dot\s+p\s*n\s*g$", ".png", text, flags=re.I)
    existing = re.fullmatch(
        r"save the existing (?P<shape>line|triangle|house) in paint as (?P<name>[a-z0-9][a-z0-9_-]{0,59}\.png)",
        text.strip(),
        re.I,
    )
    if not re.search(r"(?:^(?:open|launch|start|use)|\bin) (?:microsoft )?paint(?: |$)", text, re.I):
        raise Blocked("Please name Paint in the drawing request.")
    text = re.sub(r"\bin (?:microsoft )?paint\b", "", text, count=1, flags=re.I)
    text = " ".join(text.split())
    match = existing or re.fullmatch(
        r"(?:(?:open|launch|start|use) (?:microsoft )?paint (?:and |to )?)?"
        r"(?:use (?:the |a )?(?P<first>pencil|brush|line|rectangle|oval|triangle)(?: tool)? (?:to |and )?)?"
        r"draw (?:me )?(?:an? )?(?:simple )?(?:(?P<colour>red|green|blue|black) )?"
        r"(?P<shape>house|triangle|line|square|rectangle|circle|oval)"
        r"(?: (?:with|using) (?:the |a )?(?P<last>pencil|brush|line|rectangle|oval|triangle)(?: tool)?)?"
        r"(?P<save> (?:and )?save(?: it| the drawing)?(?: as (?P<name>[a-z0-9][a-z0-9_-]{0,59}(?:\.png)?))?"
        r"(?: (?:on|to) (?:the )?desktop)?)?",
        text,
        re.I,
    )
    if not match:
        raise Blocked(
            "I can draw a line, triangle, rectangle, square, oval, circle or house in Paint. "
            "Try 'Draw a red circle in Paint'."
        )
    shape = match["shape"].lower()
    colour = "" if existing else (match["colour"] or "").lower()
    tool = "" if existing else (match["first"] or match["last"] or "").title()
    if tool == "Brush":
        tool = "Brushes"
    if not existing and (match["first"] and match["last"] or tool and tool not in {_TOOLS[shape], "Pencil", "Brushes"}):
        raise Blocked("Please specify one compatible Paint tool.")
    if shape in {"oval", "circle"} and tool in {"Pencil", "Brushes"}:
        raise Blocked("I can draw that curve with Paint's Oval tool.")
    save = bool(existing or match["save"])
    name = match["name"] or f"nikki-{shape}.png"
    if not name.lower().endswith(".png"):
        name += ".png"
    if re.fullmatch(r"(?:con|prn|aux|nul|com\d|lpt\d)\.png", name, re.I):
        raise Blocked("Reserved filename.")
    return PaintGoal(
        f"save existing {shape}" if existing else f"draw {shape}",
        f"{'Saved' if save else 'Visible'} {colour + ' ' if colour else ''}{shape} drawing",
        ("one untitled drawing", "visible matching strokes")
        if existing
        else (("new document" if save else "untitled document"), "white canvas"),
        ("no overwrite", "Desktop only") if save else ("leave open",),
        (name,) if save else (),
        ("readable PNG", f"matches {shape}") if save else (f"visible {shape}",),
        "write" if save else "input",
        ("Paint",),
        shape,
        tool or ("" if existing else _TOOLS[shape]),
        colour,
        bool(existing),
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
    channels = list(image.convert("RGB").split())
    if colour == "black":
        return ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2])
    channel = channels.pop(("red", "green", "blue").index(colour))
    contrast = ImageChops.subtract(channel, ImageChops.lighter(*channels))
    return contrast.point(lambda v: 0 if v > 28 else 255)


def matches_png(path: Path, lines, colour="", ratio=1.0) -> bool:
    """Normalize by ink bounds and require both stroke coverage and clean negative space."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 32_000_000:
            return False
        with Image.open(path, formats=["PNG"]) as image:
            if image.width * image.height > 24_000_000 or getattr(image, "is_animated", False):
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
        return extra.histogram()[255] < 0.04 * ink.histogram()[255]
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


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


def frame(data, colour=""):
    if not data.get("screenshot_b64"):
        raise Pending("The Paint screenshot is missing.")
    try:
        with Image.open(io.BytesIO(base64.b64decode(data["screenshot_b64"], validate=True))) as image:
            if tuple(data.get("screenshot_size") or ()) != image.size:
                raise Pending("Screenshot dimensions changed.")
            return ink_map(image, colour)
    except (ValueError, OSError) as exc:
        raise Pending("Could not decode the Paint screenshot.") from exc


def drawing_area(data, gray, expected=()):
    """Locate a white patch or re-identify an existing design in the same canvas."""
    x, y, r, b = data["active_window"]["rect"]
    regions = {
        tuple(e["rect"])
        for e in data.get("elements", ())
        if e.get("enabled")
        and e.get("rect")
        and (
            e.get("name", "").lower() in {"canvas", "drawing canvas"}
            or e.get("automation_id", "").lower() in {"canvas", "drawingcanvas"}
        )
    }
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
    if expected:
        raise Pending("The expected drawing could not be identified. Nothing was redrawn.")
    raise Pending("No unobstructed white drawing area was found.")


def logical_points(data, stroke):
    left, top, right, bottom = data["active_window"]["rect"]
    w, h = data["screenshot_size"]
    points = []
    for x, y in (stroke[:2], stroke[2:]):
        nx, ny = left + x * (right - left) / w, top + y * (bottom - top) / h
        monitors = [
            m
            for m in data["monitors"]
            if m["native_rect"][0] <= nx < m["native_rect"][2] and m["native_rect"][1] <= ny < m["native_rect"][3]
        ]
        if len(monitors) != 1:
            raise Pending("Ambiguous monitor scaling.")
        m = monitors[0]
        gx, gy, rx, by = m["logical_rect"]
        points.extend(map(round, dpi.native_to_logical(nx, ny, [(gx, gy, rx - gx, by - gy, m["scale"])])))
    return points


class Paint:
    process = "mspaint.exe"

    def __init__(self, goal, policy, vision=None):
        self.goal, self.policy, self.vision = goal, policy, vision
        self.started = self.typed = False
        self.main = self.dialog = self.box = self.hint = None
        self.inference_s = 0.0
        self.path = files.home() / "Desktop" / goal.outputs[0] if goal.outputs else None
        self.lines = SHAPES[goal.shape]
        self.ratio = 1.5 if goal.shape in {"rectangle", "oval"} else 1.0
        self.tool = goal.tool
        self.single_shape = self.tool not in {"Brushes", "Pencil"}
        self.confirmed = set()
        self.existing = goal.existing
        strokes = 1 if self.single_shape else len(self.lines)
        self.graph = (
            Subgoal(
                "open",
                (),
                "Paint closed" if self.path else "At most one untitled Paint window",
                "Untitled Paint window visible",
                1,
            ),
            Subgoal("draw", ("open",), "Blank canvas", f"Use {self.tool} to {goal.intent}", strokes + 2),
        )
        if self.path:
            self.graph += (Subgoal("save", ("draw",), "All strokes visible", "Verify saved PNG geometry", 3),)
        if self.existing:
            self.graph = (
                Subgoal("focus", (), "One untitled Paint window", "Confirm existing drawing", 1),
                Subgoal("save", ("focus",), "All strokes visible", "Verify saved PNG geometry", 3),
            )
        self.destination()

    @property
    def summary(self):
        if self.path:
            return f"Verified drawing at {self.path}"
        subject = " ".join(filter(None, (self.goal.colour, self.goal.shape)))
        return f"I verified the {subject} and left it open in Paint."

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
            raise Blocked("The destination already exists. Choose a new PNG filename.")

    def window(self, data):
        win = data.get("active_window") or {}
        if win.get("process", "").lower() != self.process or not win.get("pid") or not win.get("hwnd"):
            raise Pending("Paint is not in front.")
        if self.main and self.main[0] != win["pid"]:
            raise Blocked("The Paint process changed.")
        if not data.get("uia"):
            raise Blocked("Windows UI Automation is unavailable.")
        return win["pid"], win["hwnd"], win["title"]

    def save_controls(self, data):
        return control(data, "File name:", "Edit", "1001"), control(data, "Save", "Button", "1")

    def toolbar_action(self, data, target):
        """Use a unique operable control. Paint also exposes inert list items with identical names."""
        elements = data["elements"]
        kind = "RadioButton" if self.tool == "Brushes" else "Button"
        wanted = "selected" if self.tool == "Brushes" else "checked"
        tools = [
            e
            for e in elements
            if e.get("name") == self.tool
            and e.get("control_type") == kind
            and e.get("enabled")
            and e.get("rect")
            and e.get("states")
        ]
        if len(tools) != 1:
            raise Pending(f"Cannot verify the {self.tool} tool in Paint.")
        if wanted not in tools[0]["states"]:
            name = self.tool
            expected = f"{name} selected"
        elif self.goal.colour:
            name = _COLOURS[self.goal.colour]
            if self.goal.colour == "blue" and any(e.get("name") == "Blue" for e in elements):
                name = "Blue"
            primary = [
                e["name"]
                for e in elements
                if e.get("control_type") == "RadioButton"
                and re.match(r"Colou?r 1:", e.get("name", ""))
                and "selected" in e.get("states", ())
            ]
            if len(primary) != 1:
                raise Pending("Paint's primary colour is not selected.")
            if primary[0].split(":", 1)[1].strip() == name:
                return None
            kind = "ListItem"
            expected = f"{name} is the primary colour"
        else:
            return None
        identity = control(data, name, kind)
        return Proposal("draw", "app_click", {"window": target[2], "control": name}, expected, target + (identity,))

    def choose(self, data):
        self.destination()
        if not self.started:
            windows = [w for w in data["windows"] if w["process"].lower().removesuffix(".exe") == "mspaint"]
            if self.existing:
                if len(windows) != 1 or not re.fullmatch(r"\*?Untitled - Paint", windows[0]["title"]):
                    raise Blocked("Expected one untitled Paint window. No input sent.")
                return Proposal(
                    "focus", "app_focus", {"app": "mspaint"}, "Existing drawing visible", (windows[0]["hwnd"],)
                )
            if not self.path and len(windows) == 1 and windows[0]["title"] == "Untitled - Paint":
                return Proposal(
                    "open", "app_focus", {"app": "mspaint"}, "Untitled Paint focused", (windows[0]["hwnd"],)
                )
            if windows:
                raise Blocked("Paint is already open. An existing drawing could be affected.")
            return Proposal("open", "app_open", {"app": "Paint"}, "Paint launched")
        pid, hwnd, title = self.window(data)
        target = (pid, hwnd, title, tuple(data["active_window"]["rect"]))
        if title == "Save As" and self.dialog == hwnd:
            target += self.save_controls(data)
            if self.typed and data.get("filename") == str(self.path):
                return Proposal(
                    "save", "app_click", {"window": title, "control": "Save"}, "Saved PNG matches drawing", target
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
        if self.dialog or (pid, hwnd) != self.main:
            raise Pending("Unexpected Paint dialog or window.")
        if not re.fullmatch(r"\*?Untitled - Paint", title):
            raise Pending("Expected an untitled Paint document.")
        names = {e.get("name") for e in data["elements"]}
        if "Welcome to Paint" in names and not self.confirmed:
            target += (control(data, "Not now", "Button"),)
            return Proposal(
                "draw", "app_click", {"window": title, "control": "Not now"}, "Welcome dialog dismissed", target
            )
        gray = frame(data)
        if self.vision and self.hint is None:
            start = time.monotonic()
            label = self.vision(data["screenshot_b64"])
            self.hint = label if label in ("dialog", "canvas") else "unknown"
            self.inference_s += time.monotonic() - start
            if self.hint == "dialog":
                raise Pending("Local vision flagged a possible dialog. Checking fresh UI evidence.")
        if not self.confirmed:
            x, y, size = drawing_area(data, gray)
            self.box = x, y, size, round(size / self.ratio)
        ink = frame(data, self.goal.colour) if self.goal.colour else gray
        observed = {line for line in self.lines if ink_present(ink, segment(line, self.box))}
        if observed != self.confirmed:
            raise Pending("The visible strokes no longer match the drawing.")
        missing = [s for s in self.lines if s not in observed]
        if not missing:
            return Proposal(
                "save", "app_hotkey", {"window": title, "keys": "f12"}, "Paint Save As dialog visible", target
            )
        if self.existing:
            raise Blocked("The save-only task cannot draw new strokes.")
        select = self.toolbar_action(data, target)
        if select:
            return select
        stroke = segment((0, 0, 100, 100) if self.single_shape else missing[0], self.box)
        a, b, c, d = logical_points(data, stroke)
        return Proposal(
            "draw",
            "mouse_drag",
            dict(window=title, x1=a, y1=b, x2=c, y2=d),
            f"{self.goal.shape} outline visible" if self.single_shape else "Stroke visible along requested segment",
            target + (missing[0], self.box),
        )

    def verify(self, action, data, outcome):
        pid, hwnd, title = self.window(data)
        if action.stage == "focus":
            if (hwnd,) != action.target or not re.fullmatch(r"\*?Untitled - Paint", title):
                raise Blocked("Paint changed during focus.")
            self.box = drawing_area(data, frame(data), self.lines)
            self.main = (pid, hwnd)
            self.confirmed.update(self.lines)
            return True
        if action.stage == "open":
            if action.tool == "app_focus" and action.target != (hwnd,):
                raise Blocked("The Paint window changed during focus.")
            if outcome.data.get("hwnd") not in (None, hwnd):
                raise Pending("A different window opened.")
            if title != "Untitled - Paint":
                raise Pending("Paint did not open a new untitled document.")
            self.main = (pid, hwnd)
            return True
        if action.tool == "app_hotkey":
            if title != "Save As" or hwnd == self.main[1]:
                raise Pending("Save As did not appear.")
            self.save_controls(data)
            self.dialog, self.typed = hwnd, False
            return False
        if action.tool == "app_type":
            if hwnd != self.dialog or title != "Save As" or data.get("filename") != str(self.path):
                raise Pending("Could not read back the requested filename.")
            self.typed = True
            return False
        if (pid, hwnd) != self.main:
            raise Pending("An unexpected window is covering the drawing.")
        if action.stage == "save":
            if not matches_png(self.path, self.lines, self.goal.colour, self.ratio):
                raise Pending("The requested PNG is absent, unreadable or does not match the drawing.")
            return True
        if action.tool == "app_click":
            if action.args["control"] != "Not now":
                next_selection = self.toolbar_action(data, action.target[:4])
                if next_selection and next_selection.args["control"] == action.args["control"]:
                    raise Pending(f"Paint did not confirm {action.args['control']}.")
                if action.args["control"] != self.tool and next_selection:
                    raise Pending("Paint did not retain the requested tool and colour.")
                return False
            if any(e.get("name") == "Welcome to Paint" for e in data["elements"]):
                raise Pending("The welcome dialog is still visible.")
            drawing_area(data, frame(data))
            return False
        line, box = action.target[-2:]
        gray = frame(data, self.goal.colour)
        expected = set(self.lines) if self.single_shape else self.confirmed | {line}
        if not all(ink_present(gray, segment(s, box)) for s in expected):
            raise Pending("Could not confirm the new stroke. Input will not be repeated.")
        self.confirmed.update(expected)
        return len(self.confirmed) == len(self.lines)
