"""Tests for nikki/perception/capture.py and nikki/perception/ocr.py (Phase 3)."""
from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from nikki.perception import capture, ocr, win32_windows


@pytest.fixture(autouse=True)
def _reset_ocr_backend():
    ocr.set_backend(None)
    yield
    ocr.set_backend(None)


# ---------------------------------------------------------------------------
# capture.py tests
# ---------------------------------------------------------------------------


def test_capture_prefers_wgc_then_dxcam_then_mss_then_pil(monkeypatch):
    wgc_img = Image.new("RGB", (32, 24), "red")
    dxcam_img = Image.new("RGB", (32, 24), "green")
    mss_img = Image.new("RGB", (32, 24), "blue")
    pil_img = Image.new("RGB", (32, 24), "yellow")
    calls: list[str] = []

    monkeypatch.setattr(capture, "_grab_wgc", lambda hwnd=None, rect=None: calls.append("wgc") or wgc_img)
    monkeypatch.setattr(capture, "_grab_dxcam", lambda rect=None: calls.append("dxcam") or dxcam_img)
    monkeypatch.setattr(capture, "_grab_mss", lambda rect=None: calls.append("mss") or mss_img)
    monkeypatch.setattr(capture, "_grab_pil", lambda rect=None, image_grab=None: calls.append("pil") or pil_img)

    assert capture.capture_image() is wgc_img
    assert calls == ["wgc"]

    calls.clear()
    monkeypatch.setattr(capture, "_grab_wgc", lambda hwnd=None, rect=None: calls.append("wgc") or None)
    assert capture.capture_image() is dxcam_img
    assert calls == ["wgc", "dxcam"]

    calls.clear()
    monkeypatch.setattr(capture, "_grab_dxcam", lambda rect=None: calls.append("dxcam") or None)
    assert capture.capture_image() is mss_img
    assert calls == ["wgc", "dxcam", "mss"]

    calls.clear()
    monkeypatch.setattr(capture, "_grab_mss", lambda rect=None: calls.append("mss") or None)
    assert capture.capture_image() is pil_img
    assert calls == ["wgc", "dxcam", "mss", "pil"]


def test_capture_dxcam_backend_converts_array_and_respects_hwnd(monkeypatch):
    monkeypatch.setattr(capture, "_grab_wgc", lambda hwnd=None, rect=None: None)
    monkeypatch.setattr(capture, "_dxcam_camera", None)
    monkeypatch.setattr(capture, "_dxcam_failed", False)

    grabbed_regions: list[tuple[int, int, int, int] | None] = []

    class FakeCam:
        def grab(self, region=None):
            grabbed_regions.append(region)
            return np.zeros((100, 200, 3), dtype=np.uint8)

    fake_dxcam = SimpleNamespace(create=lambda output_color="RGB": FakeCam())
    monkeypatch.setitem(sys.modules, "dxcam", fake_dxcam)
    monkeypatch.setattr(win32_windows, "visible_rect", lambda hwnd: (10, 20, 210, 120) if hwnd == 42 else None)

    jpeg = capture.capture_region(hwnd=42, max_dim=120)
    assert jpeg[:2] == b"\xff\xd8"
    assert grabbed_regions == [(10, 20, 210, 120)]
    with Image.open(io.BytesIO(jpeg)) as out_img:
        assert max(out_img.size) == 120


def test_capture_mss_backend_fallback(monkeypatch):
    monkeypatch.setattr(capture, "_grab_wgc", lambda hwnd=None, rect=None: None)
    monkeypatch.setattr(capture, "_grab_dxcam", lambda rect=None: None)

    seen_monitors: list[dict] = []
    bgra = bytes([10, 20, 30, 255] * (40 * 20))

    class FakeSct:
        monitors = [
            {"left": 0, "top": 0, "width": 1920, "height": 1080},
            {"left": 0, "top": 0, "width": 1920, "height": 1080},
        ]

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def grab(self, monitor):
            seen_monitors.append(monitor)
            return SimpleNamespace(size=(40, 20), bgra=bgra)

    monkeypatch.setitem(sys.modules, "mss", SimpleNamespace(mss=lambda: FakeSct()))
    img = capture.capture_image(rect=(100, 50, 140, 70))
    assert img is not None
    assert img.size == (40, 20)
    assert seen_monitors == [{"left": 100, "top": 50, "width": 40, "height": 20}]
    assert img.getpixel((0, 0)) == (30, 20, 10)


def test_capture_region_invalid_rect_returns_empty(monkeypatch):
    assert capture.capture_region(rect=(100, 100, 100, 200)) == b""
    assert capture.capture_region(rect=(200, 100, 100, 200)) == b""


# ---------------------------------------------------------------------------
# ocr.py tests
# ---------------------------------------------------------------------------


def test_ocr_available_guard_and_custom_backend_seam():
    # Unmocked under pytest, available() stays False so unrelated tests never spawn PowerShell.
    assert ocr.available() is False

    ocr.set_backend(
        lambda img: ocr.OcrResult(
            text="  Hello   World  ",
            boxes=[ocr.OcrBox("Hello", 10, 20, 30, 14), ocr.OcrBox("World", 45, 20, 35, 14)],
        )
    )
    assert ocr.available() is True

    img = Image.new("RGB", (200, 100), "white")
    res = ocr.ocr_with_boxes(img)
    assert res.text == "Hello World"
    assert len(res.boxes) == 2
    assert res.boxes[0].center == (25, 27)
    assert ocr.ocr_image(img) == "Hello World"

    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    assert ocr.ocr_jpeg(buf.getvalue()) == "Hello World"
    assert ocr.ocr_with_boxes(buf.getvalue()).boxes[1].text == "World"


def test_ocr_in_process_runs_before_powershell_and_scales_boxes(monkeypatch):
    ps_called = []
    monkeypatch.setattr(ocr, "_recognize_powershell", lambda img: ps_called.append(1) or ocr.OcrResult("ps"))

    def fake_inproc(work_img):
        # 3200x1600 input is thumbnailed to 1600x800 (factor 2x)
        assert work_img.size == (1600, 800)
        return ocr.OcrResult(
            text="Submit",
            boxes=[ocr.OcrBox("Submit", 100, 50, 40, 20)],
        )

    monkeypatch.setattr(ocr, "_recognize_in_process", fake_inproc)
    assert ocr.available() is True

    big = Image.new("RGB", (3200, 1600), "white")
    res = ocr.ocr_with_boxes(big)
    assert res.text == "Submit"
    assert res.boxes == [ocr.OcrBox("Submit", 200, 100, 80, 40)]
    assert ps_called == []


def test_ocr_powershell_fallback_parses_json_boxes_and_plain_text(monkeypatch):
    monkeypatch.setattr(ocr, "_recognize_in_process", lambda img: None)

    payload = {
        "text": "Build failed\nExit code 1",
        "boxes": [
            {"text": "Build", "x": 12, "y": 8, "w": 30, "h": 14},
            {"text": "failed", "x": 46, "y": 8, "w": 36, "h": 14},
        ],
    }

    def fake_run(cmd, **kwargs):
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    img = Image.new("RGB", (200, 100), "white")
    res = ocr.ocr_with_boxes(img)
    assert res.text == "Build failed Exit code 1"
    assert res.boxes == [
        ocr.OcrBox("Build", 12, 8, 30, 14),
        ocr.OcrBox("failed", 46, 8, 36, 14),
    ]

    # Plain-text stdout fallback
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: SimpleNamespace(returncode=0, stdout="Plain  OCR\noutput", stderr=""),
    )
    res_plain = ocr.ocr_with_boxes(img)
    assert res_plain.text == "Plain OCR output"
    assert res_plain.boxes == []


def test_ocr_powershell_sends_base64_via_stdin_and_short_command(monkeypatch):
    monkeypatch.setattr(ocr, "_recognize_in_process", lambda img: None)

    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"text": "Hello", "boxes": [{"text": "Hello", "x": 1, "y": 2, "w": 20, "h": 10}]}),
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    img = Image.new("RGB", (120, 40), "white")
    res = ocr.ocr_with_boxes(img)

    cmd = captured["cmd"]
    kwargs = captured["kwargs"]
    assert cmd[0] == "powershell"
    assert "-NoProfile" in cmd
    assert "-NonInteractive" in cmd
    assert "-Command" in cmd

    script = cmd[-1]
    assert len(script) < 4096
    assert "[Console]::In.ReadToEnd()" in script

    b64_in = kwargs["input"]
    assert isinstance(b64_in, str) and len(b64_in) > 0
    assert b64_in not in script
    assert b64_in[:40] not in script
    decoded = base64.b64decode(b64_in)
    with Image.open(io.BytesIO(decoded)) as sent_img:
        assert sent_img.format == "PNG"
        assert sent_img.size == (120, 40)

    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["encoding"] == "utf-8"
    assert kwargs["errors"] == "replace"
    assert kwargs["timeout"] == ocr._OCR_TIMEOUT_S

    assert res.text == "Hello"
    assert res.boxes == [ocr.OcrBox("Hello", 1, 2, 20, 10)]


def test_ocr_powershell_nonzero_returncode_returns_empty_and_logs(monkeypatch):
    monkeypatch.setattr(ocr, "_recognize_in_process", lambda img: None)
    logged: list[tuple[str, dict]] = []
    monkeypatch.setattr(ocr.debug_log, "log", lambda category, **fields: logged.append((category, fields)))
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: SimpleNamespace(returncode=1, stdout="partial", stderr="boom"),
    )

    img = Image.new("RGB", (80, 40), "white")
    assert ocr._recognize_powershell(img) is None
    assert ocr.ocr_image(img) == ""
    assert ocr.ocr_with_boxes(img) == ocr.OcrResult()
    assert logged
    assert all(cat == "vision" and fields.get("action") == "local_ocr_failed" and fields.get("returncode") == 1 for cat, fields in logged)


def test_ocr_powershell_empty_whitespace_and_timeout_return_empty(monkeypatch):
    monkeypatch.setattr(ocr, "_recognize_in_process", lambda img: None)
    assert "IsNullOrWhiteSpace" in ocr._PS_OCR_SCRIPT
    assert "exit 0" in ocr._PS_OCR_SCRIPT

    seen_inputs: list[str] = []

    def fake_empty_stdout(cmd, **kwargs):
        seen_inputs.append(kwargs.get("input", ""))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_empty_stdout)
    img = Image.new("RGB", (80, 40), "white")

    # Empty and whitespace-only stdin payloads
    monkeypatch.setattr(base64, "b64encode", lambda _data: b"")
    assert ocr.ocr_image(img) == ""
    assert ocr.ocr_with_boxes(img) == ocr.OcrResult()

    monkeypatch.setattr(base64, "b64encode", lambda _data: b"   \r\n\t  ")
    assert ocr.ocr_image(img) == ""
    assert seen_inputs[-1] == "   \r\n\t  "

    # Whitespace-only stdout
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: SimpleNamespace(returncode=0, stdout="  \r\n\t ", stderr=""),
    )
    assert ocr.ocr_image(img) == ""
    assert ocr.ocr_with_boxes(img) == ocr.OcrResult()

    # Timeout exception
    logged: list[tuple[str, dict]] = []
    monkeypatch.setattr(ocr.debug_log, "log", lambda category, **fields: logged.append((category, fields)))

    def fake_timeout(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", fake_timeout)
    assert ocr._recognize_powershell(img) is None
    assert ocr.ocr_image(img) == ""
    assert any(cat == "vision" and fields.get("action") == "local_ocr_failed" and fields.get("error") == "TimeoutExpired" for cat, fields in logged)


def test_ocr_powershell_large_1920x1080_uses_stdin_without_cmd_overflow(monkeypatch):
    monkeypatch.setattr(ocr, "_recognize_in_process", lambda img: None)

    rng = np.random.default_rng(42)
    arr = rng.integers(0, 256, size=(1080, 1920, 3), dtype=np.uint8)
    big = Image.fromarray(arr, mode="RGB")

    captured: list[tuple[list[str], dict]] = []

    def fake_run(cmd, **kwargs):
        captured.append((cmd, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"text": "OK", "boxes": [{"text": "OK", "x": 100, "y": 50, "w": 40, "h": 20}]}),
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    # Full pipeline thumbnails 1920x1080 -> 1600x900 and scales boxes back (1.2x)
    res = ocr.ocr_with_boxes(big)
    cmd, kwargs = captured[-1]
    assert len(" ".join(cmd)) < 8192
    assert len(cmd[-1]) < 4096
    assert len(kwargs["input"]) > 100_000
    assert kwargs["input"][:40] not in cmd[-1]
    with Image.open(io.BytesIO(base64.b64decode(kwargs["input"]))) as sent:
        assert sent.size == (1600, 900)
    assert res.text == "OK"
    assert res.boxes == [ocr.OcrBox("OK", 120, 60, 48, 24)]

    # Direct _recognize_powershell call preserves full 1920x1080 PNG (>300 KB b64) on stdin
    direct_res = ocr._recognize_powershell(big)
    cmd_direct, kwargs_direct = captured[-1]
    assert len(" ".join(cmd_direct)) < 8192
    assert len(kwargs_direct["input"]) > 300_000
    assert direct_res is not None and direct_res.text == "OK"
