"""Focused unit tests for universal Paint skill (P2.4)."""

from __future__ import annotations

import base64
import io
import math
import os
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from nikki.agent import files
from nikki.agent.nuace import Blocked, Pending
from nikki.agent.policy_file import DEFAULT
from nikki.agent.schemas import ToolOutcome
from nikki.agent.skills import paint as paint_mod
from nikki.agent.skills.paint import (
    MAX_CUSTOM_STROKES,
    MAX_TOTAL_STROKE_POINTS,
    SHAPES,
    Paint,
    _is_paint_window_title,
    _is_untitled_paint_title,
    _safe_image_name,
    _safe_png_name,
    crop_goal,
    custom_stroke_goal,
    image_format_for_path,
    map_normalized_stroke,
    map_polyline_screen_points,
    matches_image,
    matches_png,
    normalize_brush_size,
    normalize_strokes,
    plan_drawing_strokes_json,
    resize_goal,
    size_action,
    strokes_to_segments,
    understand,
    validate_crop_rect,
    validate_resize,
)


def _encode_png(image: Image.Image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _paint_scene(
    *,
    title: str = "Untitled - Paint",
    pid: int = 100,
    hwnd: int = 200,
    rect=(0, 0, 600, 500),
    image: Image.Image | None = None,
    elements: list[dict] | None = None,
    monitors: list[dict] | None = None,
    windows: list[dict] | None = None,
    filename: str = "",
    canvas_size: tuple[int, int] | None = None,
) -> dict:
    img = image or Image.new("RGB", (600, 500), "white")
    els = elements if elements is not None else [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (rect[0] + 20, rect[1] + 160, rect[2] - 20, rect[3] - 20)},
        {"name": "Pencil", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (10, 10, 40, 40), "states": ("checked",)},
        {"name": "Line", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (45, 10, 75, 40), "states": ("unchecked",)},
        {"name": "Oval", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (80, 10, 110, 40), "states": ("unchecked",)},
        {"name": "Color 1: Black", "control_type": "RadioButton", "automation_id": "", "enabled": True, "rect": (120, 10, 160, 40), "states": ("selected",)},
    ]
    mons = monitors or [{"native_rect": (0, 0, 1920, 1080), "logical_rect": (0, 0, 1920, 1080), "scale": 1.0}]
    wins = windows if windows is not None else [{"process": "mspaint.exe", "title": title, "hwnd": hwnd}]
    data = {
        "windows": wins,
        "active_window": {"pid": pid, "hwnd": hwnd, "title": title, "process": "mspaint.exe", "rect": rect},
        "elements": els,
        "monitors": mons,
        "screenshot_size": img.size,
        "screenshot_b64": _encode_png(img),
        "uia": True,
        "filename": filename,
    }
    if canvas_size is not None:
        data["canvas_size"] = canvas_size
    return data


# ---------------------------------------------------------------------------
# 1. Arbitrary normalized polylines / freehand strokes
# ---------------------------------------------------------------------------


def test_normalize_strokes_valid_and_rejects_bad_inputs():
    norm = normalize_strokes([[(0, 0), (0.5, 1.0), (1, 0.25)], [(0.1, 0.1), (0.9, 0.9)]])
    assert len(norm) == 2
    assert norm[0] == ((0.0, 0.0), (0.5, 1.0), (1.0, 0.25))
    assert len(strokes_to_segments(norm)) == 3

    bad_cases = [
        None,
        "not-strokes",
        [],
        [[(0.1, 0.1)]],  # fewer than 2 points
        [[(-0.1, 0.2), (0.5, 0.5)]],  # below 0
        [[(0.1, 1.2), (0.5, 0.5)]],  # above 1
        [[(float("nan"), 0.2), (0.5, 0.5)]],
        [[(float("inf"), 0.2), (0.5, 0.5)]],
        [[(True, 0.2), (0.5, 0.5)]],  # bool rejected
        [[(0.1, 0.2, 0.3), (0.5, 0.5)]],  # 3-tuple rejected
        [[(0.0, 0.0), (1.0, 1.0)]] * (MAX_CUSTOM_STROKES + 1),
        [[(i / 600, 0.5) for i in range(MAX_TOTAL_STROKE_POINTS + 1)]],
    ]
    for bad in bad_cases:
        with pytest.raises(Blocked):
            normalize_strokes(bad)


def test_map_polyline_universal_dpi_and_negative_monitor():
    poly = ((0.0, 0.0), (0.5, 0.5), (1.0, 1.0))
    box = (100, 200, 400, 200)
    assert map_normalized_stroke(poly, box) == [(100, 200), (300, 300), (500, 400)]

    # Secondary monitor placed left-of primary at native [-1920, 0, 0, 1080], scale 1.5
    data = {
        "active_window": {"rect": (-1500, 100, -500, 900)},
        "screenshot_size": (1000, 800),
        "monitors": [
            {"native_rect": (-1920, 0, 0, 1080), "logical_rect": (-1280, 0, 0, 720), "scale": 1.5},
            {"native_rect": (0, 0, 1920, 1080), "logical_rect": (0, 0, 1280, 720), "scale": 1.5},
        ],
    }
    native_pts = map_polyline_screen_points(data, poly, (100, 200, 400, 200), native=True)
    logical_pts = map_polyline_screen_points(data, poly, (100, 200, 400, 200), native=False)
    assert native_pts == [[-1400, 300], [-1200, 400], [-1000, 500]]
    # Verify negative coordinates scaled correctly (approx / 1.5 from origin on secondary monitor).
    assert all(p[0] < 0 for p in logical_pts)
    assert logical_pts[0][0] < logical_pts[1][0] < logical_pts[2][0]
    assert logical_pts[0][1] < logical_pts[1][1] < logical_pts[2][1]


def test_custom_strokes_batch_draw_and_single_decode_verify(monkeypatch):
    decodes = 0
    orig_open = paint_mod._open_capture

    def count_open(data):
        nonlocal decodes
        decodes += 1
        return orig_open(data)

    monkeypatch.setattr(paint_mod, "_open_capture", count_open)

    polylines = [
        [(0.1, 0.1), (0.5, 0.1), (0.9, 0.9)],
        [(0.1, 0.9), (0.9, 0.1)],
    ]
    goal = understand("draw a custom zigzag in Paint", strokes=polylines, colour="red", tool="Pencil")
    assert goal.strokes and len(goal.strokes) == 2

    skill = Paint(goal, DEFAULT)
    skill.started = True
    skill.main = (100, 200)
    skill.native_coords = True

    els = [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (20, 160, 580, 480)},
        {"name": "Pencil", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (10, 10, 40, 40), "states": ("checked",)},
        {"name": "Color 1: Red", "control_type": "RadioButton", "automation_id": "", "enabled": True, "rect": (50, 10, 90, 40), "states": ("selected",)},
    ]
    data = _paint_scene(elements=els)
    prop = skill.choose(data)
    assert prop.tool == "draw_strokes"
    # Multi-vertex polylines preserved verbatim (3 vertices + 2 vertices).
    assert [len(s["points"]) for s in prop.args["strokes"]] == [3, 2]
    assert decodes == 1

    # Draw matching red ink onto canvas and verify in a single decode.
    after_img = Image.new("RGB", (600, 500), "white")
    draw = ImageDraw.Draw(after_img)
    for poly in polylines:
        pts = map_normalized_stroke(poly, skill.box)
        draw.line(pts, fill="red", width=4)
    decodes = 0
    after_data = _paint_scene(image=after_img, elements=els)
    assert skill.verify(prop, after_data, ToolOutcome(True, "delivered", {"hwnd": 200})) is True
    assert decodes == 1


def test_custom_stroke_goal_tool_and_colour_validation():
    with pytest.raises(Blocked):
        custom_stroke_goal([[(0, 0), (1, 1)]], tool="Oval")
    with pytest.raises(Blocked):
        custom_stroke_goal([[(0, 0), (1, 1)]], colour="ultraviolet")
    g = custom_stroke_goal([[(0, 0), (1, 1)]], tool="Brush", brush_size="thick", save_as="sketch.jpg")
    assert g.tool == "Brushes"
    assert g.brush_size == 5
    assert g.outputs == ("sketch.jpg",)
    assert g.image_format == "JPEG"


def test_fixed_shapes_backward_compatible():
    for shape in ("house", "tree", "sun", "triangle", "line", "square", "rectangle", "circle", "oval"):
        g = understand(f"draw a {shape} in Paint")
        assert g.shape == shape
        assert g.strokes == ()
        assert g.mode == "draw"
    assert len(SHAPES["house"]) == 9


def test_trailing_in_colour_parses_for_paint():
    g = understand("open paint and draw a house in red")
    assert g.shape == "house" and g.colour == "red" and g.mode == "draw"
    g2 = understand("draw a city in blue in Paint")
    assert g2.shape == "freeform" and g2.colour == "blue" and g2.mode == "draw"


# ---------------------------------------------------------------------------
# 2. Brush / stroke size selection
# ---------------------------------------------------------------------------


def test_normalize_brush_size():
    assert normalize_brush_size(0) == 0
    assert normalize_brush_size("thin") == 1
    assert normalize_brush_size("medium") == 3
    assert normalize_brush_size("thick") == 5
    assert normalize_brush_size("extra thick") == 8
    assert normalize_brush_size("5px") == 5
    assert normalize_brush_size("4 px") == 3  # snaps to nearest Paint preset
    assert normalize_brush_size(8) == 8
    for bad in (True, -1, 25, "huge", 3.5):
        with pytest.raises(Blocked):
            normalize_brush_size(bad)


def test_size_action_and_missing_control_fallback():
    target = (100, 200, "Untitled - Paint", (0, 0, 600, 500))
    # Missing Size control raises Pending gracefully (never guesses coords).
    with pytest.raises(Pending, match="Size control"):
        size_action(_paint_scene(elements=[]), target, 5)

    # Closed menu proposes clicking Size button.
    els_closed = [{"name": "Size", "control_type": "Button", "automation_id": "Size", "enabled": True, "rect": (200, 10, 240, 40)}]
    prop = size_action(_paint_scene(elements=els_closed), target, 5)
    assert prop is not None and prop.tool == "app_click" and prop.args["control"] == "Size"

    # Open menu proposes selecting 5px.
    els_open = els_closed + [
        {"name": "1px", "control_type": "MenuItem", "automation_id": "", "enabled": True, "rect": (200, 50, 260, 70), "states": ("unchecked",)},
        {"name": "5px", "control_type": "MenuItem", "automation_id": "", "enabled": True, "rect": (200, 90, 260, 110), "states": ("unchecked",)},
    ]
    prop2 = size_action(_paint_scene(elements=els_open), target, 5, menu_open=True)
    assert prop2 is not None and prop2.args["control"] == "5px"

    # Already selected returns None.
    els_open[-1]["states"] = ("selected",)
    assert size_action(_paint_scene(elements=els_open), target, 5, menu_open=True) is None

    # Open menu missing requested option raises Pending.
    with pytest.raises(Pending, match="8px"):
        size_action(_paint_scene(elements=els_open), target, 8, menu_open=True)


def test_understand_parses_brush_size_and_paint_flows_through_size_menu():
    g = understand("draw a thick red line in Paint")
    assert g.brush_size == 5 and g.colour == "red" and g.shape == "line"
    g2 = understand("draw a 3px circle in Paint")
    assert g2.brush_size == 3 and g2.shape == "circle"

    skill = Paint(g, DEFAULT)
    skill.started = True
    skill.main = (100, 200)
    els = [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (20, 160, 580, 480)},
        {"name": "Line", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (10, 10, 40, 40), "states": ("checked",)},
        {"name": "Color 1: Red", "control_type": "RadioButton", "automation_id": "", "enabled": True, "rect": (50, 10, 90, 40), "states": ("selected",)},
        {"name": "Size", "control_type": "Button", "automation_id": "Size", "enabled": True, "rect": (100, 10, 140, 40)},
    ]
    data = _paint_scene(elements=els)
    open_menu = skill.choose(data)
    assert open_menu.args["control"] == "Size"
    skill.verify(open_menu, data, ToolOutcome(True, "delivered", {"hwnd": 200}))
    assert skill._size_menu_open is True

    els_with_opt = els + [{"name": "5px", "control_type": "MenuItem", "automation_id": "", "enabled": True, "rect": (100, 60, 160, 80), "states": ("unchecked",)}]
    data_opt = _paint_scene(elements=els_with_opt)
    pick_opt = skill.choose(data_opt)
    assert pick_opt.args["control"] == "5px"
    skill.verify(pick_opt, data_opt, ToolOutcome(True, "delivered", {"hwnd": 200}))
    assert skill._size_selected is True

    # Next proposal is the actual draw!
    draw_prop = skill.choose(data)
    assert draw_prop.tool == "mouse_drag"


# ---------------------------------------------------------------------------
# 3. Resize & crop plan support (always approval-gated)
# ---------------------------------------------------------------------------


def test_resize_and_crop_validation():
    assert validate_resize(800, 600) == (800, 600)
    for bad in ((True, 100), (10, 100), (9000, 100), (8000, 4000), (100.0, 100)):
        with pytest.raises(Blocked):
            validate_resize(*bad)

    assert validate_crop_rect((0.1, 0.2, 0.5, 0.6)) == (0.1, 0.2, 0.5, 0.6)
    for bad in ((0.0, 0.0, 0.01, 0.5), (-0.1, 0.0, 0.5, 0.5), (0.6, 0.0, 0.5, 0.5), (0.0, 0.0, float("nan"), 0.5), (0, 0, 1)):
        with pytest.raises(Blocked):
            validate_crop_rect(bad)


def test_resize_plan_state_machine_and_approval_safety():
    g = understand("resize canvas to 800x600 in Paint")
    assert g.mode == "resize" and g.resize == (800, 600)
    skill = Paint(g, DEFAULT)
    skill.started = True
    skill.main = (100, 200)

    # Confirm task_runner canvas grant NEVER auto-approves resize stage or ctrl+w hotkey.
    from nikki.agent.task_runner import TaskRunner

    fake_runner = SimpleNamespace(_paint_canvas_approved=True, _paint_grant_hwnd=200, adaptive=SimpleNamespace(skill=skill))
    data_main = _paint_scene(canvas_size=(600, 500))
    hotkey_prop = skill.choose(data_main)
    assert hotkey_prop.stage == "resize" and hotkey_prop.tool == "app_hotkey" and hotkey_prop.args["keys"] == "ctrl+w"
    assert TaskRunner._paint_grant_covers(fake_runner, hotkey_prop) is False

    # Simulate Resize and Skew dialog opening on hwnd 201.
    resize_els = [
        {"name": "Pixels", "control_type": "RadioButton", "automation_id": "pixels", "enabled": True, "rect": (10, 10, 80, 30), "states": ("unchecked",)},
        {"name": "Horizontal:", "control_type": "Edit", "automation_id": "horizontal", "enabled": True, "rect": (90, 40, 160, 65)},
        {"name": "Vertical:", "control_type": "Edit", "automation_id": "vertical", "enabled": True, "rect": (90, 80, 160, 105)},
        {"name": "OK", "control_type": "Button", "automation_id": "1", "enabled": True, "rect": (90, 120, 160, 145)},
    ]
    dlg_data = _paint_scene(title="Resize and Skew", hwnd=201, elements=resize_els)
    assert skill.verify(hotkey_prop, dlg_data, ToolOutcome(True, "delivered", {"hwnd": 201})) is False

    p_pixels = skill.choose(dlg_data)
    assert p_pixels.args["control"] == "Pixels"
    assert TaskRunner._paint_grant_covers(fake_runner, p_pixels) is False
    assert skill.verify(p_pixels, dlg_data, ToolOutcome(True, "delivered", {"hwnd": 201})) is False

    p_horiz = skill.choose(dlg_data)
    assert p_horiz.tool == "app_type" and p_horiz.args["text"] == "800"
    assert skill.verify(p_horiz, dlg_data, ToolOutcome(True, "delivered", {"hwnd": 201})) is False

    p_vert = skill.choose(dlg_data)
    assert p_vert.tool == "app_type" and p_vert.args["text"] == "600"
    assert skill.verify(p_vert, dlg_data, ToolOutcome(True, "delivered", {"hwnd": 201})) is False

    p_ok = skill.choose(dlg_data)
    assert p_ok.args["control"] == "OK"

    # Mismatched size fails verification; matching size passes.
    with pytest.raises(Pending, match="Canvas size"):
        skill.verify(p_ok, _paint_scene(canvas_size=(600, 500)), ToolOutcome(True, "delivered", {"hwnd": 200}))
    assert skill.verify(p_ok, _paint_scene(canvas_size=(800, 600)), ToolOutcome(True, "delivered", {"hwnd": 200})) is True


def test_crop_plan_state_machine_and_approval_safety():
    g = crop_goal((0.1, 0.1, 0.5, 0.5))
    assert g.mode == "crop"
    skill = Paint(g, DEFAULT)
    skill.started = True
    skill.main = (100, 200)

    from nikki.agent.task_runner import TaskRunner

    fake_runner = SimpleNamespace(_paint_canvas_approved=True, _paint_grant_hwnd=200, adaptive=SimpleNamespace(skill=skill))
    els = [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (20, 160, 580, 480)},
        {"name": "Select", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (10, 10, 50, 40), "states": ("unchecked",)},
        {"name": "Crop", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (60, 10, 100, 40)},
    ]
    data = _paint_scene(elements=els, canvas_size=(600, 500))
    p_sel = skill.choose(data)
    assert p_sel.stage == "crop" and p_sel.args["control"] == "Select"
    assert TaskRunner._paint_grant_covers(fake_runner, p_sel) is False
    assert skill.verify(p_sel, data, ToolOutcome(True, "delivered", {"hwnd": 200})) is False

    els[1]["states"] = ("checked",)
    p_drag = skill.choose(_paint_scene(elements=els, canvas_size=(600, 500)))
    assert p_drag.tool == "mouse_drag" and p_drag.stage == "crop"
    assert skill.verify(p_drag, _paint_scene(elements=els, canvas_size=(600, 500)), ToolOutcome(True, "delivered", {"hwnd": 200})) is False

    p_crop = skill.choose(_paint_scene(elements=els, canvas_size=(600, 500)))
    assert p_crop.args["control"] == "Crop"
    assert skill.verify(p_crop, _paint_scene(elements=els, canvas_size=(280, 160)), ToolOutcome(True, "delivered", {"hwnd": 200})) is True


# ---------------------------------------------------------------------------
# 4. Multi-format save & export (.png, .jpg, .jpeg, .bmp)
# ---------------------------------------------------------------------------


def test_safe_image_name_and_format_validation():
    assert _safe_image_name("photo.jpg", "fallback.png") == "photo.jpg"
    assert _safe_image_name("photo.JPEG", "fallback.png") == "photo.jpeg"
    assert _safe_image_name("bitmap.BMP", "fallback.png") == "bitmap.bmp"
    assert _safe_image_name("noext", "fallback.png") == "noext.png"
    assert _safe_png_name("ok.png", "fallback.png") == "ok.png"

    with pytest.raises(Blocked):
        _safe_png_name("notpng.jpg", "fallback.png")

    for bad in ("../evil.jpg", "a/b.bmp", "a\\b.png", "CON.jpg", "NUL.bmp", "COM1.jpeg", "run.exe", "vec.svg", "anim.gif", "bad name.png"):
        with pytest.raises(Blocked):
            _safe_image_name(bad, "fallback.png")


def test_understand_multi_format_export_and_spoken_extensions():
    g_jpg = understand("draw a line in Paint and export as sketch.jpg")
    assert g_jpg.outputs == ("sketch.jpg",) and g_jpg.image_format == "JPEG" and g_jpg.risk == "write"
    g_bmp = understand("draw a red square in Paint and save it as box dot bmp")
    assert g_bmp.outputs == ("box.bmp",) and g_bmp.image_format == "BMP"
    g_jpeg = understand("save the existing triangle in paint as tri.jpeg")
    assert g_jpeg.outputs == ("tri.jpeg",) and g_jpeg.image_format == "JPEG"


def test_matches_image_verifies_format_and_rejects_spoofing(tmp_path):
    img = Image.new("RGB", (300, 300), "white")
    draw = ImageDraw.Draw(img)
    draw.line((40, 40, 260, 260), fill="black", width=5)

    for ext, fmt in ((".png", "PNG"), (".jpg", "JPEG"), (".jpeg", "JPEG"), (".bmp", "BMP")):
        p = tmp_path / f"line{ext}"
        img.save(p, format=fmt)
        assert image_format_for_path(p) == fmt
        assert matches_image(p, SHAPES["line"]), f"Failed for {ext}"
        if ext == ".png":
            assert matches_png(p, SHAPES["line"])

    # Spoofed extension: JPEG bytes saved at .png must FAIL PNG check!
    spoof = tmp_path / "spoof.png"
    img.save(spoof, format="JPEG")
    assert not matches_image(spoof, SHAPES["line"])
    assert not matches_png(spoof, SHAPES["line"])

    # Symlink rejection (when OS permits symlink creation).
    link = tmp_path / "link.bmp"
    try:
        os.symlink(tmp_path / "line.bmp", link)
    except (OSError, NotImplementedError):
        pass
    else:
        assert not matches_image(link, SHAPES["line"])


def test_paint_save_stage_verifies_chosen_format(tmp_path, monkeypatch):
    (tmp_path / "Desktop").mkdir()
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "allowed_roots", lambda folders: [tmp_path / "Desktop"])

    g = understand("draw a line in Paint and export as out.bmp")
    skill = Paint(g, DEFAULT)
    skill.main = (100, 200)
    skill.started = True
    out = tmp_path / "Desktop" / "out.bmp"

    img = Image.new("RGB", (300, 300), "white")
    ImageDraw.Draw(img).line((40, 40, 260, 260), fill="black", width=5)
    # Wrong format (PNG bytes at .bmp path) must stay Pending!
    img.save(out, format="PNG")
    save_prop = SimpleNamespace(stage="save", tool="app_click", args={"control": "Save"}, target=())
    with pytest.raises(Pending, match="BMP"):
        skill.verify(save_prop, _paint_scene(), ToolOutcome(True, "delivered", {"hwnd": 200}))

    # True BMP passes.
    img.save(out, format="BMP")
    assert skill.verify(save_prop, _paint_scene(), ToolOutcome(True, "delivered", {"hwnd": 200})) is True


# ---------------------------------------------------------------------------
# 5. Locale-resilient Paint window & dialog detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Untitled - Paint",
        "*Untitled - Paint",
        "Sans titre - Paint",
        "Unbenannt - Paint",
        "Sin título - Paint",
        "無題 - ペイント",
        "제목 없음 - 그림판",
        "无标题 - 画图",
        "अनाम - पेंट",
        "Безымянный - Paint",
    ],
)
def test_locale_untitled_titles_recognized(title):
    assert _is_untitled_paint_title(title) is True
    assert _is_paint_window_title(title, "mspaint.exe") is True


def test_popup_host_and_dialogs_rejected_as_paint_main():
    for bad in ("Pop-upHost", "Save As", "Resize and Skew", ""):
        assert _is_paint_window_title(bad, "mspaint.exe") is False
    assert _is_paint_window_title("Untitled - Paint", "notepad.exe") is False


def test_locale_resilient_open_and_multi_canvas_ambiguity():
    g = understand("draw a line in Paint")
    skill = Paint(g, DEFAULT)

    # Completely unknown locale title accepted when process=mspaint, 1 canvas, and blank!
    unknown_locale = "Rysunek - Malowanie"
    open_prop = SimpleNamespace(stage="open", tool="app_open", args={}, target=())
    ok_data = _paint_scene(title=unknown_locale, hwnd=301)
    assert skill.verify(open_prop, ok_data, ToolOutcome(True, "delivered", {"hwnd": 301})) is True
    assert skill.main == (100, 301)

    # Multi-canvas ambiguity MUST still fail Pending!
    skill2 = Paint(g, DEFAULT)
    two_canvases = [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (20, 160, 280, 480)},
        {"name": "Canvas", "control_type": "Pane", "automation_id": "DrawingCanvas", "enabled": True, "rect": (300, 160, 580, 480)},
    ]
    with pytest.raises(Pending):
        skill2.verify(open_prop, _paint_scene(title=unknown_locale, hwnd=302, elements=two_canvases), ToolOutcome(True, "delivered", {"hwnd": 302}))

    # Non-blank canvas on new draw task MUST still fail Pending for unknown locale title!
    dirty = Image.new("RGB", (600, 500), "white")
    ImageDraw.Draw(dirty).rectangle((200, 250, 350, 400), fill="black")
    with pytest.raises(Pending):
        skill2.verify(open_prop, _paint_scene(title=unknown_locale, hwnd=303, image=dirty), ToolOutcome(True, "delivered", {"hwnd": 303}))


def test_localized_save_as_dialog_recognized_by_controls(tmp_path, monkeypatch):
    (tmp_path / "Desktop").mkdir()
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "allowed_roots", lambda folders: [tmp_path / "Desktop"])

    g = understand("draw a line in Paint and save as test.png")
    skill = Paint(g, DEFAULT)
    skill.started = True
    skill.main = (100, 200)

    dlg_els = [
        {"name": "File name:", "control_type": "Edit", "automation_id": "1001", "enabled": True, "rect": (10, 10, 200, 30)},
        {"name": "Save", "control_type": "Button", "automation_id": "1", "enabled": True, "rect": (210, 10, 280, 30)},
    ]
    hotkey_prop = SimpleNamespace(stage="save", tool="app_hotkey", args={"keys": "f12"}, target=())
    dlg_data = _paint_scene(title="Enregistrer sous", hwnd=250, elements=dlg_els)
    assert skill.verify(hotkey_prop, dlg_data, ToolOutcome(True, "delivered", {"hwnd": 250})) is False
    assert skill.dialog == 250

    type_prop = skill.choose(dlg_data)
    assert type_prop.tool == "app_type" and type_prop.args["text"] == str(skill.path)
    typed_data = _paint_scene(title="Enregistrer sous", hwnd=250, elements=dlg_els, filename=str(skill.path))
    assert skill.verify(type_prop, typed_data, ToolOutcome(True, "delivered", {"hwnd": 250})) is False
    assert skill.typed is True

    click_save = skill.choose(typed_data)
    assert click_save.tool == "app_click" and click_save.args["control"] == "Save"


# ---------------------------------------------------------------------------
# 6. Universal freeform drawing + stroke_planner (e.g. "Open Paint and draw a city")
# ---------------------------------------------------------------------------


def test_plan_drawing_strokes_json_validates_clamps_and_rejects_bad():
    fenced = """Here is your drawing:
```json
{
  "strokes": [
    {"colour": "black", "points": [[-0.2, 0.8], [0.2, 0.3], [0.5, 1.4]]},
    {"colour": "grey", "tool": "brush", "points": [[0.6, 0.9], [0.9, 0.4]]},
    {"colour": "red", "points": [[float_bad]]},
    {"colour": "red", "points": [[0.1, 0.2]]}
  ]
}
```"""
    # Replace invalid literal with valid JSON NaN/string check separately
    fenced_valid = fenced.replace("[[float_bad]]", '[["bad", 0.2], [0.3, 0.4]]')
    planned = plan_drawing_strokes_json(fenced_valid)
    assert len(planned) == 2
    assert planned[0]["colour"] == "black"
    assert planned[0]["points"] == ((0.0, 0.8), (0.2, 0.3), (0.5, 1.0))  # clamped to [0, 1]
    assert planned[1]["colour"] == "black"  # alias grey -> black
    assert planned[1]["tool"] == "Brushes"

    for bad in ("", "not json", '{"strokes": []}', '{"strokes": [{"points": [[0.1, 0.2]]}]}', '{"strokes": [{"points": [[true, 0.2], [0.3, 0.4]]}]}'):
        with pytest.raises(Blocked):
            plan_drawing_strokes_json(bad)


def test_freeform_city_drawing_via_stroke_planner_no_9shape_refusal():
    goal = understand("Open Paint and draw a city")
    assert goal.mode == "draw"
    assert goal.shape == "freeform"
    assert "city" in goal.intent.lower()
    assert goal.prompt == "Open Paint and draw a city"

    # Without stroke_planner: honest AI-model message, NOT the old 9-shape refusal!
    with pytest.raises(Blocked) as exc_info:
        Paint(goal, DEFAULT)
    msg = str(exc_info.value)
    assert "AI model" in msg
    assert "triangle, rectangle, square" not in msg

    # With stroke_planner returning a skyline JSON: executes via batched draw_strokes!
    planner_calls = []

    def fake_planner(prompt: str, aspect: float) -> str:
        planner_calls.append((prompt, aspect))
        return (
            '```json\n'
            '{"strokes": ['
            '{"colour": "black", "points": [[0.05, 0.9], [0.95, 0.9]]},'
            '{"colour": "black", "points": [[0.1, 0.9], [0.1, 0.4], [0.3, 0.4], [0.3, 0.9]]},'
            '{"colour": "black", "points": [[0.4, 0.9], [0.4, 0.2], [0.65, 0.2], [0.65, 0.9]]}'
            ']}\n```'
        )

    skill = Paint(goal, DEFAULT, stroke_planner=fake_planner)
    skill.started = True
    skill.main = (100, 200)
    skill.native_coords = True

    els = [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (20, 160, 580, 480)},
        {"name": "Pencil", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (10, 10, 40, 40), "states": ("checked",)},
        {"name": "Color 1: Black", "control_type": "RadioButton", "automation_id": "", "enabled": True, "rect": (50, 10, 90, 40), "states": ("selected",)},
    ]
    data = _paint_scene(elements=els)
    prop = skill.choose(data)
    assert len(planner_calls) == 1
    assert "city" in planner_calls[0][0].lower()
    assert planner_calls[0][1] > 0
    assert prop.tool == "draw_strokes"
    assert [len(s["points"]) for s in prop.args["strokes"]] == [2, 4, 4]

    # Verify all planned strokes landed on canvas.
    after_img = Image.new("RGB", (600, 500), "white")
    draw = ImageDraw.Draw(after_img)
    for g_item in skill._stroke_groups:
        draw.line(map_normalized_stroke(g_item["points"], skill.box), fill="black", width=4)
    assert skill.verify(prop, _paint_scene(image=after_img, elements=els), ToolOutcome(True, "delivered", {"hwnd": 200})) is True


def test_freeform_drawing_finishes_when_strokes_share_a_segment():
    plan = (
        '{"strokes": ['
        '{"colour": "black", "points": [[0.1, 0.9], [0.4, 0.4], [0.6, 0.4], [0.9, 0.9]]},'
        '{"colour": "black", "points": [[0.2, 0.2], [0.4, 0.4], [0.6, 0.4], [0.8, 0.2]]}'
        "]}"
    )
    skill = Paint(understand("open paint draw a forest"), DEFAULT, stroke_planner=lambda p, a: plan)
    skill.started = True
    skill.main = (100, 200)
    skill.native_coords = True

    prop = skill.choose(_paint_scene())
    assert prop.tool == "draw_strokes"
    assert len(set(skill.lines)) < len(skill.lines)

    after_img = Image.new("RGB", (600, 500), "white")
    draw = ImageDraw.Draw(after_img)
    for g_item in skill._stroke_groups:
        draw.line(map_normalized_stroke(g_item["points"], skill.box), fill="black", width=4)
    assert skill.verify(prop, _paint_scene(image=after_img), ToolOutcome(True, "delivered", {"hwnd": 200})) is True


def test_step_outside_the_task_graph_is_blocked_not_a_crash(monkeypatch):
    from types import SimpleNamespace

    from nikki.agent import nuace

    skill = Paint(understand("Draw a house in Paint"), DEFAULT)
    assert "save" not in {n.id for n in skill.graph}
    monkeypatch.setattr(skill, "choose", lambda data: nuace.Proposal("save", "app_hotkey", {}, "Saved"))
    driver = SimpleNamespace(name="rust", available=True, adaptive_scene=lambda process: None, check_target=lambda *a: None)
    runtime = nuace.AdaptiveTask(driver, lambda *a, **k: None)
    runtime.plan(skill)
    monkeypatch.setattr(runtime, "capture", _paint_scene)
    with pytest.raises(Blocked, match="isn't part of this task"):
        runtime.select()


def test_freeform_rejects_compound_multi_app_prompt():
    for bad in (
        "Draw a city in Paint then email it",
        "Draw a horse in Paint and delete files",
        "Draw a car in Paint and save as ../car.png",
        "Draw a cat in Paint and save as CON.png",
    ):
        with pytest.raises(Blocked):
            understand(bad)


def test_plan_drawing_strokes_json_handles_thinking_trailing_commas_and_truncation():
    # 1. Thinking block + trailing commas + comments
    messy = (
        "<think>Planning a skyline with two buildings.</think>\n"
        "```json\n"
        "{\n"
        '  "strokes": [\n'
        '    {"colour": "black", "points": [[0.1, 0.9], [0.1, 0.4], [0.3, 0.4], [0.3, 0.9],],}, // left tower\n'
        '    {"colour": "blue", "points": [[0.4, 0.9], [0.4, 0.2], [0.7, 0.2], [0.7, 0.9]]},\n'
        "  ]\n"
        "}\n"
        "```"
    )
    planned = plan_drawing_strokes_json(messy)
    assert len(planned) == 2
    assert planned[0]["colour"] == "black"
    assert planned[1]["colour"] == "blue"

    # 2. Unclosed fence + truncated mid-stroke JSON recovers complete strokes only
    truncated = (
        "```json\n"
        '{"strokes": ['
        '{"colour": "black", "points": [[0.05, 0.9], [0.95, 0.9]]}, '
        '{"colour": "black", "points": [[0.1, 0.9], [0.1, 0.3], [0.3, 0.3], [0.3, 0.9]]}, '
        '{"colour": "yellow", "points": [[0.8, 0.2], [0.8'
    )
    salvaged = plan_drawing_strokes_json(truncated)
    assert len(salvaged) == 2
    assert salvaged[0]["points"] == ((0.05, 0.9), (0.95, 0.9))
    assert salvaged[1]["points"] == ((0.1, 0.9), (0.1, 0.3), (0.3, 0.3), (0.3, 0.9))

    # 3. Unrelated earlier JSON object in prose does not mask the real strokes payload
    prose_with_brace = (
        'Note: {"canvas": "landscape"}. Here is the plan: '
        '{"strokes": [{"colour": "black", "points": [[0.1, 0.9], [0.9, 0.9]]}]}'
    )
    assert len(plan_drawing_strokes_json(prose_with_brace)) == 1

    # 4. Completely broken truncated output still fails loudly
    with pytest.raises(Blocked):
        plan_drawing_strokes_json('```json\n{"strokes": [{"colour": "black", "points": [[0.1')


def test_freeform_stroke_planner_retries_once_on_invalid_json():
    goal = understand("Open Paint and draw a city")
    attempts = []

    def flaky_planner(prompt: str, aspect: float) -> str:
        attempts.append((prompt, aspect))
        if len(attempts) == 1:
            return "Sorry, here are some ideas for a city skyline..."
        return '{"strokes": [{"colour": "black", "points": [[0.1, 0.9], [0.1, 0.4], [0.3, 0.4], [0.3, 0.9]]}]}'

    skill = Paint(goal, DEFAULT, stroke_planner=flaky_planner)
    skill.started = True
    skill.main = (100, 200)
    skill.native_coords = True

    els = [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (20, 160, 580, 480)},
        {"name": "Pencil", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (10, 10, 40, 40), "states": ("checked",)},
        {"name": "Color 1: Black", "control_type": "RadioButton", "automation_id": "", "enabled": True, "rect": (50, 10, 90, 40), "states": ("selected",)},
    ]
    prop = skill.choose(_paint_scene(elements=els))
    assert len(attempts) == 2
    assert attempts[0][0] == "city"
    assert prop.tool == "draw_strokes"


def test_stroke_planner_accepts_xy_object_points():
    raw = '{"strokes":[{"colour":"black","points":[[0.10,0.90],[0.10,0.35],{"x":0.40,"y":0.35},{"x":0.40,"y":0.80}]}]}'
    groups = plan_drawing_strokes_json(raw)
    assert len(groups) == 1
    assert groups[0]["colour"] == "black"
    assert groups[0]["points"] == ((0.10, 0.90), (0.10, 0.35), (0.40, 0.35), (0.40, 0.80))


def test_toolbar_action_accepts_checked_primary_colour_state():
    goal = understand("Open Paint and draw a city")
    skill = Paint(
        goal,
        DEFAULT,
        stroke_planner=lambda p, a: '{"strokes":[{"colour":"black","points":[[0.1,0.9],[0.4,0.4]]}]}',
    )
    skill.started = True
    skill.main = (100, 200)
    skill.native_coords = True

    els = [
        {"name": "Canvas", "control_type": "Pane", "automation_id": "Canvas", "enabled": True, "rect": (20, 160, 580, 480)},
        {"name": "Pencil", "control_type": "Button", "automation_id": "", "enabled": True, "rect": (10, 10, 40, 40), "states": ("checked",)},
        {"name": "Color 1: Black", "control_type": "RadioButton", "automation_id": "", "enabled": True, "rect": (50, 10, 90, 40), "states": ("checked",)},
    ]
    prop = skill.choose(_paint_scene(elements=els))
    assert prop.tool == "draw_strokes"

