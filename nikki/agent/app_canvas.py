from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import numpy as np
from PIL import Image

from nikki.agent import app_surface, canvas
from nikki.agent.agent_common import AgentError
from nikki.agent.schemas import TaskStatus, ToolOutcome
from nikki.core.app_log import step_log, step_log_enabled

PATIENCE_S = 1.6
TEXT_HIGH = 34


class Easel:
    def __init__(self, worker: Any, look: app_surface.Look, node: Mapping[str, Any]) -> None:
        self.worker, self.look, self.node = worker, look, node
        self.picture: Optional[canvas.Picture] = None
        self.window_pixels: Optional[np.ndarray] = None
        self.swatches: list[canvas.Swatch] = []
        self.areas: list[canvas.Area] = []
        self.using = {kind: str(found.get("state") or "") in ("on", "selected")
                      for kind in ("fill", "pen", "brush", "text") if (found := canvas.tool(look, kind))}
        self.colour = ""

    def ready(self) -> bool:
        self.worker._to_front()
        if not self._see():
            return False
        self.swatches = canvas.palette(self.look, self.window_pixels)
        self._name_areas()
        if step_log_enabled():
            step_log(
                f"easel.ready: app={self.worker.app!r} swatches={len(self.swatches)} "
                f"areas={len(self.areas)} tools={self.using}"
            )
        return bool(self.swatches) or bool(self.using)

    def _shift(self) -> tuple[int, int]:
        left, top = self.look.window["rect"][:2]
        return left - self.picture.left, top - self.picture.top

    def _name_areas(self) -> None:
        self.areas = canvas.named_areas(self.picture, self.worker.marks, self._shift())

    def _capture(self) -> Optional[np.ndarray]:
        from nikki.agent import gateway
        from nikki.agent.drivers.rust_ctl import _cleanup_shot_file, default_shot_dir

        denied = gateway.tool_denial("app_screenshot")
        if denied is not None:
            raise self.worker_end(denied.reason)
        window = self.look.window
        shot = self.worker._driver().screenshot(
            str(window["hwnd"]), expected_hwnd=window["hwnd"], expected_pid=window["pid"], mode="full_png_file",
            out_dir=str(default_shot_dir()), max_edge=4096)
        path = str(shot.get("path") or "")
        try:
            with Image.open(Path(path)) as image:
                pixels = np.asarray(image.convert("RGB"))
        except OSError:
            return None
        finally:
            _cleanup_shot_file(path)
        left, top, right, bottom = window["rect"]
        return pixels if pixels.shape[:2] == (bottom - top, right - left) else None

    def worker_end(self, reason: str) -> Exception:
        from nikki.agent.app_worker import _End

        return _End(TaskStatus.FAILED, self.worker._so_far(reason))

    def _crop(self, pixels: np.ndarray) -> Optional[canvas.Picture]:
        wl, wt, wr, wb = self.look.window["rect"]
        left, top, right, bottom = self.node["rect"]
        left, top, right, bottom = max(left, wl), max(top, wt), min(right, wr), min(bottom, wb)
        if right - left < 40 or bottom - top < 40:
            return None
        return canvas.Picture(pixels[top - wt:bottom - wt, left - wl:right - wl], left, top)

    def _see(self) -> bool:
        try:
            pixels = self._capture()
        except AgentError:
            return False
        picture = self._crop(pixels) if pixels is not None else None
        if picture is None:
            return False
        picture.areas()
        if not picture.readable:
            return False
        self.window_pixels, self.picture = pixels, picture
        return True

    def _after(self, good: Any) -> tuple[canvas.Picture, Any]:
        deadline = time.monotonic() + PATIENCE_S
        driver = self.worker._driver() if callable(getattr(self.worker, "_driver", None)) else None
        wait_fn = getattr(driver, "cv_wait_transition", None)
        use_cv = callable(wait_fn)
        first = True
        picture: Optional[canvas.Picture] = None
        found: Any = None
        while True:
            if not first:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return picture, found
                if use_cv and remaining >= 0.1:
                    wait_ms = max(100, min(1500, int(remaining * 1000)))
                    try:
                        report = wait_fn(timeout_ms=wait_ms, settle_ms=100)
                        if isinstance(report, Mapping) and report.get("window_switched"):
                            return picture, found
                        if isinstance(report, Mapping) and not report.get("changed") and (deadline - time.monotonic()) <= 0.15:
                            return picture, found
                    except AgentError as exc:
                        if exc.code == "cancelled":
                            raise
                        use_cv = False
                        time.sleep(min(0.12, max(0.0, remaining)))
                else:
                    time.sleep(min(0.12, max(0.0, remaining)))
            first = False
            pixels = self._capture()
            picture = self._crop(pixels) if pixels is not None else None
            if picture is None:
                raise self.worker_end("I lost sight of the drawing.")
            found = good(picture)
            if found is not None or time.monotonic() >= deadline:
                return picture, found

    def _click_node(self, node: Mapping[str, Any], said: str) -> None:
        self.worker._act("app_click", {"window": str(self.look.hwnd), "control": str(node["id"])},
                         {"window": self.worker.app, "control": str(node.get("name") or "")}, said, self.look, support=True)

    def _use_tool(self, *kinds: str) -> bool:
        for kind in kinds:
            found = canvas.tool(self.look, kind)
            if found is None:
                continue
            if not self.using.get(kind):
                self._click_node(found, f"picked the {kind} tool")
                self.using = {k: k == kind for k in self.using}
            return True
        return False

    def _use_colour(self, wanted: str) -> Optional[canvas.Swatch]:
        swatch = canvas.pick_swatch(wanted, self.swatches)
        if swatch is None:
            return None
        if self.colour != swatch.name:
            from nikki.agent.app_worker import _FIRST_COLOUR_RE

            slot = next((n for n in self.look.nodes if n.get("role") in ("rad", "btn")
                         and _FIRST_COLOUR_RE.match(str(n.get("name") or ""))), None)
            if slot is not None and not self.colour and str(slot.get("state") or "") not in ("selected", "on"):
                self._click_node(slot, "picked the main colour")
            self._click_node(swatch.node, f"picked {swatch.name}")
            self.colour = swatch.name
        return swatch

    def _same(self, a: Sequence[int], b: Sequence[int]) -> bool:
        return canvas.colour_gap(a, b) <= 12

    def _press(self, spot: Sequence[float], said: str, check: Any) -> Any:
        x, y = self.picture.screen(spot)
        kept: dict[str, Any] = {}

        def observe(outcome: ToolOutcome) -> None:
            picture, found = self._after(check)
            kept.update(picture=picture, found=found)
            outcome.data.update(sent=True, verified=found is not None, changed=found is not None,
                                evidence=said if found is not None else "I clicked, but the drawing didn't change as expected.")

        result = self.worker._send("mouse_click", {"x": x, "y": y, "window": str(self.look.hwnd), "button": "left"},
                                   {"window": self.worker.app, "control": "canvas"}, observe)
        self.worker._settled(result, "checked the picture")
        if result.verification is None or "picture" not in kept:
            self.worker._missed(said, "I couldn't click on the drawing")
        return kept["picture"], kept["found"]

    def fill(self, step: Mapping[str, Any]) -> None:
        part, colour = str(step["part"]), str(step["colour"])
        area = canvas.find_area(self.areas, part)
        if area is None:
            raise self.worker_end(f"I can't find the {part} on the drawing any more.")
        swatch = canvas.pick_swatch(colour, self.swatches)
        now = canvas.colour_value(colour) if swatch is None else swatch.colour
        x, y = area.point
        if now is not None and self._same(tuple(int(v) for v in self.picture.pixels[y, x]), now):
            if step_log_enabled():
                step_log(
                    f"easel.fill: already_same part={part!r} colour={colour!r} (no click, changes={self.worker.changes})"
                )
            self._coloured(part, colour)
            return
        if not self._use_tool("fill"):
            raise self.worker_end(f"I don't see a fill tool in {self.worker.app}.")
        swatch = self._use_colour(colour)
        if swatch is None:
            raise self.worker_end(f"I don't see {colour} in {self.worker.app}'s colours.")
        before = self.picture

        def landed(picture: canvas.Picture) -> Optional[canvas.Fill]:
            found = canvas.fill_result(before, picture, area)
            good = found is not None and found.changed and found.share >= 0.9 and found.spilled <= max(40, area.size * 0.03)
            return found if good and (swatch.colour is None or self._same(found.colour, swatch.colour)) else None

        picture, found = self._press(area.point, f"Coloured the {part} {colour}.", landed)
        if found is None:
            if canvas.picture_change(before, picture) > 0:
                self.picture = picture
                self.worker._undo(self.look, 1)
                self.worker.said = [s for s in self.worker.said if s != "pressed Undo"]
                raise self.worker_end(f"The {colour} didn't stay inside the {part}, so I took it back.")
            raise self.worker_end(f"I tried to colour the {part} {colour}, but the drawing didn't change.")
        self.picture = picture
        self._coloured(part, colour)
        self.worker.changes += 1

    def _coloured(self, part: str, colour: str) -> None:
        self.worker.painted.append((part, colour))
        self.worker._note(f"coloured the {part} {colour}", None, True)

    def draw(self, step: Mapping[str, Any]) -> None:
        what, colour = str(step["what"]), str(step.get("colour") or "")
        if step_log_enabled():
            step_log(f"easel.draw: what={what!r} colour={colour!r}")
        lines, design, known = canvas.shape_lines(what), 100.0, True
        if not lines:
            lines, design, known = self._planned(what), 1.0, False
        if not lines:
            raise self.worker_end(f"I don't know how to draw a {what} yet.")
        from nikki.agent.app_worker import _ASPECT, _SIZES, LINE_SHARE

        high = min(self.picture.width, self.picture.height) * _SIZES.get(str(step.get("size") or ""), 0.24)
        wide = high * _ASPECT.get(what, 1.0)
        box = canvas.free_box(self.picture, wide, high, str(step.get("where") or ""), self.areas)
        if box is None:
            raise self.worker_end(f"There's no free space for the {what}.")
        if not self._use_tool("pen", "brush"):
            raise self.worker_end(f"I don't see a drawing tool in {self.worker.app}.")
        closed = known and what not in ("line", "arrow")
        self._use_colour("black" if closed or not colour else colour)
        strokes = canvas.fit_lines(lines, box, design=design)
        before = self.picture

        def landed(picture: canvas.Picture) -> Optional[bool]:
            return True if canvas.line_share(picture, strokes) >= LINE_SHARE else None

        kept: dict[str, Any] = {}

        def observe(outcome: ToolOutcome) -> None:
            picture, found = self._after(landed)
            kept.update(picture=picture, found=found)
            outcome.data.update(sent=True, verified=bool(found), changed=canvas.picture_change(before, picture) > 0,
                                evidence=f"Drew the {what}." if found else f"I drew, but the {what} doesn't look complete.")

        points = [{"points": [list(self.picture.screen(p)) for p in line[:512]]} for line in strokes[:64]]
        result = self.worker._send("draw_strokes", {"strokes": points, "window": str(self.look.hwnd)},
                                   {"window": self.worker.app, "control": "canvas"}, observe)
        self.worker._settled(result, "checked the picture")
        if not kept.get("found"):
            raise self.worker_end(f"I tried to draw the {what}, but it didn't come out right.")
        self.worker.changes += 1
        self.picture = kept["picture"]
        shift = self._shift()
        self.worker.marks.append({
            "what": what, "box": [box[0] - shift[0], box[1] - shift[1], box[2] - shift[0], box[3] - shift[1]],
            **({} if known else {"lines": [[[x * 100, y * 100] for x, y in line] for line in lines]})})
        self._name_areas()
        if colour and closed and colour != "black":
            inside = [a for a in self.areas if a.name != "background" and a.colour == before.background().colour
                      and box[0] - 3 <= a.point[0] <= box[2] + 3 and box[1] - 3 <= a.point[1] <= box[3] + 3]
            for area in inside:
                self._quiet_fill(area, colour)
        self.worker._note(f"drew a {colour + ' ' if colour else ''}{what}", None, True)

    def _quiet_fill(self, area: canvas.Area, colour: str) -> None:
        said, painted = list(self.worker.said), list(self.worker.painted)
        done = list(self.worker.done)
        self.fill({"part": area.name, "colour": colour})
        self.worker.said, self.worker.painted, self.worker.done = said, painted, done

    def _planned(self, what: str) -> list[list[tuple[float, float]]]:
        from nikki.agent.skills import paint

        prompt = paint._format_stroke_planner_prompt(what, 1.0)
        raw = self.worker._ask([{"role": "user", "content": prompt}], max_tokens=1600, shape={"type": "json_object"}, timeout=60.0)
        try:
            groups = paint.plan_drawing_strokes_json(raw or "")
        except Exception:
            return []
        return [[(float(x), float(y)) for x, y in group["points"]] for group in groups if len(group.get("points") or ()) >= 2]

    def write(self, step: Mapping[str, Any]) -> None:
        text, worker = str(step["text"]), self.worker
        colour = str(step.get("colour") or "") or "black"
        box = canvas.free_box(self.picture, min(self.picture.width * 0.8, 14 * len(text) + 40), TEXT_HIGH,
                              str(step.get("where") or "") or "bottom", self.areas)
        if box is None:
            raise self.worker_end("There's no free space for those words.")
        if not self._use_tool("text"):
            raise self.worker_end(f"I don't see a text tool in {worker.app}.")
        self._use_colour(colour)
        before = self.picture
        self._press((box[0] + 6, box[1] + TEXT_HIGH // 2), "Placed the text box.",
                    lambda picture: True if canvas.picture_change(before, picture) > 0 else None)
        look = worker._look()
        entry = next((n for n in look.nodes if n.get("role") in ("edit", "doc") and n.get("has_focus")
                      and app_surface._inside(n.get("rect"), self.node["rect"])), None)
        shown = {"window": worker.app, "control": "text box", "text": text}
        if entry is not None:
            worker._act("app_type", {"window": str(look.hwnd), "control": str(entry["id"]), "text": text}, shown,
                        "typed the words", look, support=True)
        else:
            worker._act("app_send_keys", {"window": str(look.hwnd), "text": text}, shown, "typed the words", look, support=True)
        self.look = worker._look()
        done = canvas.tool(self.look, "pen") or canvas.tool(self.look, "fill")
        if done is not None:
            self._click_node(done, "finished the text")
            self.using = {k: False for k in self.using}
        picture, found = self._after(lambda p: True if self._ink_in(before, p, box) else None)
        self.picture = picture
        self._name_areas()
        if not found:
            raise self.worker_end("I typed the words, but I can't see them on the drawing.")
        worker.changes += 1
        worker._note(f"wrote '{text[:40]}' on the drawing", None, True)

    @staticmethod
    def _ink_in(before: canvas.Picture, after: canvas.Picture, box: Sequence[int]) -> bool:
        if before.pixels.shape != after.pixels.shape:
            return False
        left, top = max(0, box[0] - 12), max(0, box[1] - 20)
        moved = before.codes[top:box[3] + 60, left:box[2] + 60] != after.codes[top:box[3] + 60, left:box[2] + 60]
        return int(np.count_nonzero(moved)) >= 25

    def undo(self, step: Mapping[str, Any]) -> None:
        worker, before = self.worker, self.picture
        times = max(1, worker.kept.changes if worker.kept is not None else 1)
        worker._undo(self.look, times)
        picture, found = self._after(lambda p: True if canvas.picture_change(before, p) > 0 else None)
        if not found:
            raise self.worker_end("I pressed Undo, but the drawing didn't change.")
        self.picture = picture
        worker.marks = [m for m in worker.marks if canvas._still_there(picture, m, canvas._mark_box(m, self._shift()) or (0, 0, 1, 1))]
        worker.said = [s for s in worker.said if s != "pressed Undo"]
        worker._note("took back the last change" if times == 1 else f"took back the last {times} changes", None, True)
        worker.kept = None
        self._name_areas()

