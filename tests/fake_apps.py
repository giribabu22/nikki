from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from nikki.agent import canvas
from nikki.agent.agent_common import AgentError

COLOURS = {
    "Black": (0, 0, 0), "Red": (237, 28, 36), "Green": (34, 177, 76), "Indigo": (63, 72, 204), "White": (255, 255, 255),
    "Rose": (255, 174, 201), "Yellow": (255, 242, 0), "Brown": (185, 122, 87), "Orange": (255, 127, 39),
}


class FakeWindow:
    kind = "app"
    process = "app"

    def __init__(self, hwnd, title, rect=(100, 100, 1100, 800)):
        self.hwnd, self.pid, self.title, self.rect = hwnd, hwnd + 7, title, list(rect)
        self.nodes, self.dialog, self.clicks, self.typed = {}, None, [], []

    def row(self, front):
        return {"hwnd": self.hwnd, "pid": self.pid, "title": self.title, "process": self.process, "process_name": f"{self.process}.exe",
                "rect": list(self.rect), "is_foreground": front, "is_minimized": False}

    def add(self, node_id, role, name, rect, actions=("inv",), surface=None, **more):
        self.nodes[node_id] = {"id": node_id, "role": role, "name": name, "rect": list(rect), "actions": list(actions), "state": None,
                               "is_enabled": True, "surface": surface or self.hwnd, **more}

    def surfaces(self):
        main = {"hwnd": self.hwnd, "kind": "main", "enabled": self.dialog is None, "front": self.dialog is None, "rect": self.rect,
                "title": self.title, "pid": self.pid}
        return [main] + ([{**self.dialog, "kind": "dialog", "enabled": True, "front": True, "pid": self.pid}] if self.dialog else [])

    def look(self):
        return list(self.nodes.values())

    def press(self, node, verb, options):
        self.clicks.append(node["name"])
        return {"effect": "state"}


class FakePaint(FakeWindow):
    process = "mspaint"

    def __init__(self, hwnd=500, title="Untitled - Paint"):
        super().__init__(hwnd, title, (191, 107, 1727, 971))
        self.tool, self.colour, self.leaky = "Pencil", "Black", False
        self.canvas = (382, 365, 1534, 915)
        self.image = Image.new("RGB", (1152, 550), "white")
        self.history = []
        self.add("e7", "btn", "Undo", (522, 150, 562, 190))
        for i, name in enumerate(("Pencil", "Fill", "Text")):
            self.add(f"t{i}", "btn", name, (506 + 50 * i, 207, 546 + 50 * i, 247), ("tog",))
        self.add("c0", "rad", "Colour 1: Black", (1064, 205, 1109, 250), ("sel",), state="selected")
        for i, name in enumerate(COLOURS):
            self.add(f"p{i}", "item", name, (1117 + 30 * i, 206, 1147 + 30 * i, 236))
        self.add("cv", "group", "Using Pencil tool on Canvas", self.canvas, (), automation_id="image")

    def look(self):
        for i, name in enumerate(("Pencil", "Fill", "Text")):
            self.nodes[f"t{i}"]["state"] = "on" if self.tool == name else "off"
        self.nodes["c0"]["name"] = f"Colour 1: {self.colour}"
        return list(self.nodes.values())

    def draw_house(self, box=(460, 150, 680, 370)):
        pen = ImageDraw.Draw(self.image)
        for line in canvas.fit_lines(canvas.shape_lines("house"), box):
            pen.line([tuple(p) for p in line], fill="black")
        left, top = self.canvas[0] - self.rect[0], self.canvas[1] - self.rect[1]
        return {"what": "house", "box": [box[0] + left, box[1] + top, box[2] + left, box[3] + top]}

    def press(self, node, verb, options):
        self.clicks.append(node["name"])
        if node["name"] in ("Pencil", "Fill", "Text"):
            self.tool = node["name"]
            return {"effect": "state", "state": "on"}
        if node["name"] in COLOURS:
            self.colour = node["name"]
            return {"effect": "changed"}
        if node["name"] == "Undo" and self.history:
            self.image = self.history.pop()
            return {"effect": "changed"}
        return {"effect": "none", "verified": False}

    def click_at(self, x, y):
        spot = x - self.canvas[0], y - self.canvas[1]
        if self.tool == "Fill":
            self.history.append(self.image.copy())
            if self.leaky:
                ImageDraw.floodfill(self.image, (3, 3), COLOURS[self.colour])
            ImageDraw.floodfill(self.image, spot, COLOURS[self.colour])

    def strokes(self, strokes):
        self.history.append(self.image.copy())
        pen = ImageDraw.Draw(self.image)
        for stroke in strokes:
            pen.line([(x - self.canvas[0], y - self.canvas[1]) for x, y in stroke["points"]], fill=COLOURS[self.colour])

    def picture(self):
        whole = Image.new("RGB", (self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]), (240, 240, 240))
        pen = ImageDraw.Draw(whole)
        for name, node in ((n["name"], n) for n in self.nodes.values() if n["name"] in COLOURS):
            pen.rectangle([node["rect"][0] - self.rect[0] + 4, node["rect"][1] - self.rect[1] + 4,
                           node["rect"][2] - self.rect[0] - 4, node["rect"][3] - self.rect[1] - 4], fill=COLOURS[name])
        whole.paste(self.image, (self.canvas[0] - self.rect[0], self.canvas[1] - self.rect[1]))
        return whole

    def colour_at(self, x, y):
        return self.image.getpixel((x, y))


class FakeNotepad(FakeWindow):
    process = "notepad"

    def __init__(self, hwnd=600, text=""):
        super().__init__(hwnd, "Untitled - Notepad")
        self.text = text
        self.add("m1", "menu", "File", (110, 130, 150, 150), ("inv", "exp"))
        self.add("nt", "btn", "Add New Tab", (300, 104, 330, 128))
        self.add("body", "doc", "Text editor", (110, 160, 1090, 780), ("val",))

    def look(self):
        self.nodes["body"]["has_value"] = bool(self.text)
        return list(self.nodes.values())

    def press(self, node, verb, options):
        self.clicks.append(node["name"])
        if node["name"] == "Add New Tab":
            self.kept, self.text = self.text, ""
            return {"effect": "changed"}
        if verb == "type":
            self.text = options["text"] if options.get("mode") == "replace" else self.text + options["text"]
            return {"effect": "text"}
        return {"effect": "none", "verified": False}


class FakeCalculator(FakeWindow):
    process = "calculatorapp"

    def __init__(self, hwnd=700):
        super().__init__(hwnd, "Calculator", (200, 200, 520, 740))
        self.sum = ""
        names = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Plus", "Minus", "Multiply by",
                 "Divide by", "Equals", "Clear", "Decimal separator"]
        for i, name in enumerate(names):
            self.add(f"k{i}", "btn", name, (210 + 60 * (i % 4), 400 + 50 * (i // 4), 260 + 60 * (i % 4), 440 + 50 * (i // 4)))
        self.add("out", "text", "Display is 0", (210, 250, 510, 300), ())

    def press(self, node, verb, options):
        self.clicks.append(node["name"])
        signs = {"Plus": "+", "Minus": "-", "Multiply by": "*", "Divide by": "/", "Decimal separator": "."}
        words = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
        if node["name"] == "Clear":
            self.sum = ""
        elif node["name"] == "Equals":
            self.sum = f"{eval(self.sum, {'__builtins__': {}}):g}"
        else:
            self.sum += signs.get(node["name"]) or str(words.index(node["name"]))
        self.nodes["out"]["name"] = f"Display is {self.sum or 0}"
        return {"effect": "changed"}


class FakeDriver:
    name = "rust"
    platform = "win32"
    available = True

    def __init__(self, *windows, installed=None):
        self.windows, self.installed = list(windows), installed or {}
        self.front = windows[0].hwnd if windows else 0
        self.calls, self.focus_works = [], True

    def supports(self, feature):
        return True

    def _find(self, key):
        found = next((w for w in self.windows if w.hwnd == key or str(w.hwnd) == str(key)), None)
        if found is None:
            raise AgentError("window_not_found", "I couldn't find that window.")
        return found

    def list_windows(self, limit=100):
        rows = sorted(self.windows, key=lambda w: w.hwnd != self.front)
        return {"windows": [w.row(w.hwnd == self.front) for w in rows]}

    def scene(self, hwnd=0, *, max_nodes=120, settle_ms=0):
        w = self._find(hwnd)
        nodes = [dict(n) for n in w.look()]
        return {"window": w.row(w.hwnd == self.front), "surfaces": w.surfaces(), "nodes": nodes, "total": len(nodes), "settled": True}

    def find_control(self, hwnd, text, *, role=None, purpose="", reveal=True):
        w = self._find(hwnd)
        hits = [dict(n) for n in w.look() if n["name"].lower() == text.lower()]
        return {"status": "found" if len(hits) == 1 else "ambiguous" if hits else "missing", "controls": hits,
                "window": w.row(True), "surfaces": w.surfaces()}

    def act(self, target, verb, **options):
        w = self._find(target["hwnd"])
        node = w.nodes.get(target["element_id"])
        if node is None:
            raise AgentError("stale_target", "That changed.")
        self.calls.append((verb, node["name"], dict(options)))
        return {"sent": True, "delivered": True, "verified": True, "state": "", **w.press(node, verb, options)}

    def focus(self, app, *, expected_hwnd=None, expected_pid=None):
        w = self._find(expected_hwnd or app)
        self.calls.append(("focus", w.title, {}))
        if self.focus_works:
            self.front = w.hwnd
        return {"app": w.title, "verified": self.focus_works, "sent": True, "changed": True, "evidence": f"{w.title} is in front."}

    def open_app(self, app, **_):
        self.calls.append(("open", app, {}))
        w = self.installed[app.lower()]
        self.windows.append(w)
        self.front = w.hwnd
        return {"app": app, "hwnd": w.hwnd, "pid": w.pid, "window": w.title, "window_ready": True, "in_front": True, "verified": True,
                "sent": True, "evidence": f"Opened {app}."}

    def verify_target(self, **_):
        return {"status": "matched"}

    def screenshot(self, window="", *, expected_hwnd=None, out_dir=None, **_):
        w = self._find(expected_hwnd)
        path = Path(out_dir) / f"shot_{len(self.calls)}_{w.hwnd}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        image = w.picture()
        image.save(path)
        return {"path": str(path), "width": image.width, "height": image.height}

    def click_point(self, x, y, **options):
        w = self._find(options["expected_hwnd"])
        self.calls.append(("point", (x, y), {}))
        w.click_at(x, y)
        return {"x": x, "y": y, "button": "left", "sent": True, "window": w.title}

    def draw_strokes(self, strokes, **options):
        w = self._find(options["expected_hwnd"])
        self.calls.append(("strokes", len(strokes), {}))
        w.strokes(strokes)
        return {"strokes_sent": len(strokes), "sent": True}

    def screen_info(self):
        return {"monitors": [{"rect": [0, 0, 1920, 1080]}]}


class Brain:
    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def __call__(self, messages, **_):
        self.seen.append("\n".join(m["content"] for m in messages))
        if not self.answers:
            return None
        answer = self.answers.pop(0)
        return answer if isinstance(answer, str) else json.dumps(answer)
