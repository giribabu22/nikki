"""Local offline Windows screen OCR via WinRT OcrEngine (in-process or PowerShell fallback).

Runs entirely on-device in memory (never writes temp screenshots to disk and
never sends images off the PC). Exposes word-level bounding boxes via
``ocr_with_boxes`` so coordinate-based automation can target detected text,
while preserving ``ocr_image`` and ``ocr_jpeg`` flat-text helpers.
"""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import importlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from typing import Any, Callable

from PIL import Image

from nikki.core import debug_log

_OCR_TIMEOUT_S = 10.0
_MAX_OCR_DIM = (1600, 1600)
_ORIG_SUBPROCESS_RUN = subprocess.run

_PS_OCR_SCRIPT = r"""$ImgB64 = [Console]::In.ReadToEnd().Trim()
if ([string]::IsNullOrWhiteSpace($ImgB64)) { exit 0 }
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($t, $r) {
    $nt = $asTaskGeneric.MakeGenericMethod($r).Invoke($null, @($t))
    $nt.Wait(-1) | Out-Null
    $nt.Result
}
$bytes = [Convert]::FromBase64String($ImgB64)
$stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
$dw = New-Object Windows.Storage.Streams.DataWriter($stream)
$dw.WriteBytes($bytes)
$null = Await ($dw.StoreAsync()) ([System.UInt32])
$stream.Seek(0)
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -ne $eng) {
    $res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $boxes = @()
    if ($null -ne $res.Lines) {
        foreach ($line in $res.Lines) {
            if ($null -ne $line.Words) {
                foreach ($w in $line.Words) {
                    $r = $w.BoundingRect
                    $boxes += @{
                        text = [string]$w.Text
                        x = [int][Math]::Round($r.X)
                        y = [int][Math]::Round($r.Y)
                        w = [int][Math]::Round($r.Width)
                        h = [int][Math]::Round($r.Height)
                    }
                }
            }
        }
    }
    @{ text = [string]$res.Text; boxes = @($boxes) } | ConvertTo-Json -Compress -Depth 4
}
"""


@dataclass(frozen=True)
class OcrBox:
    """One recognized word/region and its pixel bounding box."""

    text: str
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.w // 2, self.y + self.h // 2)


@dataclass
class OcrResult:
    """Structured OCR output with flat normalized text and bounding boxes."""

    text: str = ""
    boxes: list[OcrBox] = field(default_factory=list)


# Clean mockable test seam: callable accepting a PIL Image and returning
# OcrResult | dict | str | None.
_backend: Callable[[Image.Image], OcrResult | dict[str, Any] | str | None] | None = None


def set_backend(fn: Callable[[Image.Image], OcrResult | dict[str, Any] | str | None] | None) -> None:
    """Install or clear a custom OCR backend hook (useful for tests or ONNX plugins)."""
    global _backend
    _backend = fn


def _in_process_available() -> bool:
    if sys.platform != "win32":
        return False
    for pkg in ("winrt.windows.media.ocr", "winsdk.windows.media.ocr"):
        try:
            if pkg in sys.modules or importlib.util.find_spec(pkg) is not None:
                return True
        except (ImportError, ValueError):
            continue
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("perception.ocr:117", _nikki_exc)
    return False


def _run_coro(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # Inside an already-running loop (e.g. async callers): run on a short worker thread.
    result_box: dict[str, Any] = {}
    exc_box: list[BaseException] = []
    import threading

    def _target() -> None:
        try:
            result_box["value"] = asyncio.run(coro)
        except BaseException as exc:
            exc_box.append(exc)

    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join(timeout=_OCR_TIMEOUT_S)
    if exc_box:
        raise exc_box[0]
    return result_box.get("value")


def _recognize_in_process(image: Image.Image) -> OcrResult | None:
    """Try in-process WinRT OCR via `winrt` or `winsdk` Python bindings."""
    if sys.platform != "win32" and not any(
        k in sys.modules for k in ("winrt.windows.media.ocr", "winsdk.windows.media.ocr")
    ):
        return None

    winrt_ocr = winrt_imaging = winrt_streams = None
    for prefix in ("winrt", "winsdk"):
        try:
            winrt_ocr = importlib.import_module(f"{prefix}.windows.media.ocr")
            winrt_imaging = importlib.import_module(f"{prefix}.windows.graphics.imaging")
            winrt_streams = importlib.import_module(f"{prefix}.windows.storage.streams")
            break
        except ImportError:
            winrt_ocr = winrt_imaging = winrt_streams = None

    if winrt_ocr is None or winrt_imaging is None or winrt_streams is None:
        return None

    try:
        buf = io.BytesIO()
        image.convert("RGB").save(buf, format="PNG")
        png_bytes = buf.getvalue()

        async def _run() -> OcrResult | None:
            engine = winrt_ocr.OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                return None
            stream = winrt_streams.InMemoryRandomAccessStream()
            writer = winrt_streams.DataWriter(stream)
            writer.write_bytes(png_bytes)
            await writer.store_async()
            stream.seek(0)
            decoder = await winrt_imaging.BitmapDecoder.create_async(stream)
            bmp = await decoder.get_software_bitmap_async()
            res = await engine.recognize_async(bmp)
            if res is None:
                return OcrResult()
            boxes: list[OcrBox] = []
            for line in getattr(res, "lines", ()) or ():
                for word in getattr(line, "words", ()) or ():
                    rect = getattr(word, "bounding_rect", None)
                    if rect is None:
                        continue
                    boxes.append(
                        OcrBox(
                            text=str(getattr(word, "text", "") or ""),
                            x=int(round(float(getattr(rect, "x", 0)))),
                            y=int(round(float(getattr(rect, "y", 0)))),
                            w=int(round(float(getattr(rect, "width", 0)))),
                            h=int(round(float(getattr(rect, "height", 0)))),
                        )
                    )
            return OcrResult(text=str(getattr(res, "text", "") or ""), boxes=boxes)

        return _run_coro(_run())
    except Exception as exc:
        debug_log.log("vision", action="inproc_ocr_failed", error=type(exc).__name__)
        return None


_ORIG_RECOGNIZE_IN_PROCESS = _recognize_in_process


def _coerce_boxes(raw_boxes: Any) -> list[OcrBox]:
    if isinstance(raw_boxes, dict):
        raw_boxes = [raw_boxes]
    if not isinstance(raw_boxes, list):
        return []
    out: list[OcrBox] = []
    for item in raw_boxes:
        if isinstance(item, OcrBox):
            out.append(item)
        elif isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            out.append(
                OcrBox(
                    text=text,
                    x=int(round(float(item.get("x", 0) or 0))),
                    y=int(round(float(item.get("y", 0) or 0))),
                    w=int(round(float(item.get("w", 0) or 0))),
                    h=int(round(float(item.get("h", 0) or 0))),
                )
            )
    return out


def _coerce_result(raw: OcrResult | dict[str, Any] | str | None) -> OcrResult | None:
    if raw is None:
        return None
    if isinstance(raw, OcrResult):
        return OcrResult(text=raw.text, boxes=list(raw.boxes))
    if isinstance(raw, dict):
        return OcrResult(text=str(raw.get("text") or ""), boxes=_coerce_boxes(raw.get("boxes")))
    if isinstance(raw, str):
        return OcrResult(text=raw, boxes=[])
    return None


def _parse_powershell_stdout(stdout: str) -> OcrResult:
    raw = (stdout or "").strip()
    if not raw:
        return OcrResult()
    if raw.startswith("{"):
        try:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                return OcrResult(
                    text=str(payload.get("text") or ""),
                    boxes=_coerce_boxes(payload.get("boxes")),
                )
        except ValueError:
            pass
    return OcrResult(text=raw, boxes=[])


def _recognize_powershell(image: Image.Image) -> OcrResult | None:
    """Fallback WinRT OCR via PowerShell subprocess (no temp files)."""
    allow_pytest = os.environ.get("NIKKI_OCR_ALLOW_PYTEST", "").strip().lower() in ("1", "true", "yes")
    ps_mocked = subprocess.run is not _ORIG_SUBPROCESS_RUN
    if os.environ.get("PYTEST_CURRENT_TEST") and not ps_mocked and not allow_pytest:
        return None
    if sys.platform != "win32" and not ps_mocked:
        return None

    try:
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _PS_OCR_SCRIPT,
            ],
            input=b64,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_OCR_TIMEOUT_S,
            **kwargs,
        )
        if proc.returncode != 0:
            debug_log.log("vision", action="local_ocr_failed", returncode=proc.returncode)
            return None
        return _parse_powershell_stdout(proc.stdout or "")
    except Exception as exc:
        debug_log.log("vision", action="local_ocr_failed", error=type(exc).__name__)
        return None


_ORIG_RECOGNIZE_POWERSHELL = _recognize_powershell


def _scale_boxes(
    boxes: list[OcrBox],
    orig_size: tuple[int, int],
    work_size: tuple[int, int],
) -> list[OcrBox]:
    if not boxes or orig_size == work_size or work_size[0] <= 0 or work_size[1] <= 0:
        return boxes
    sx = orig_size[0] / work_size[0]
    sy = orig_size[1] / work_size[1]
    return [
        OcrBox(
            text=b.text,
            x=int(round(b.x * sx)),
            y=int(round(b.y * sy)),
            w=int(round(b.w * sx)),
            h=int(round(b.h * sy)),
        )
        for b in boxes
    ]


def _finalize_result(result: OcrResult | None, max_chars: int) -> OcrResult:
    if result is None:
        return OcrResult()
    normalized = " ".join((result.text or "").split()).strip()
    if not normalized and result.boxes:
        normalized = " ".join(b.text for b in result.boxes if b.text).strip()
    if max_chars > 0:
        normalized = normalized[:max_chars]
    return OcrResult(text=normalized, boxes=list(result.boxes))


def available() -> bool:
    """True when an offline OCR backend or test seam is ready to run."""
    if _backend is not None:
        return True
    if _recognize_in_process is not _ORIG_RECOGNIZE_IN_PROCESS:
        return True
    if _recognize_powershell is not _ORIG_RECOGNIZE_POWERSHELL:
        return True
    if _in_process_available():
        return True
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return os.environ.get("NIKKI_OCR_ALLOW_PYTEST", "").strip().lower() in ("1", "true", "yes")
    return sys.platform == "win32"


def ocr_with_boxes(image: Image.Image | bytes | None, max_chars: int = 1200) -> OcrResult:
    """Extract normalized text and word bounding boxes from an Image or image bytes."""
    if image is None:
        return OcrResult()
    if isinstance(image, (bytes, bytearray)):
        if not image:
            return OcrResult()
        try:
            with Image.open(io.BytesIO(image)) as decoded:
                return ocr_with_boxes(decoded, max_chars=max_chars)
        except Exception as exc:
            debug_log.log("vision", action="local_ocr_decode_failed", error=type(exc).__name__)
            return OcrResult()

    if _backend is not None:
        try:
            res = _coerce_result(_backend(image))
            if res is not None:
                return _finalize_result(res, max_chars)
        except Exception as exc:
            debug_log.log("vision", action="ocr_backend_failed", error=type(exc).__name__)
            return OcrResult()

    orig_size = image.size
    work = image.convert("RGB")
    work.thumbnail(_MAX_OCR_DIM, Image.Resampling.LANCZOS)
    work_size = work.size

    res = _coerce_result(_recognize_in_process(work))
    if res is None:
        res = _coerce_result(_recognize_powershell(work))
    if res is None:
        return OcrResult()
    res = OcrResult(
        text=res.text,
        boxes=_scale_boxes(res.boxes, orig_size, work_size),
    )
    return _finalize_result(res, max_chars)


def ocr_image(image: Image.Image | None, max_chars: int = 1200) -> str:
    """Extract text from a PIL Image using offline Windows WinRT OCR."""
    if image is None:
        return ""
    return ocr_with_boxes(image, max_chars=max_chars).text


def ocr_jpeg(jpeg_bytes: bytes, max_chars: int = 1200) -> str:
    """Decode JPEG bytes and run offline Windows OCR."""
    if not jpeg_bytes:
        return ""
    try:
        with Image.open(io.BytesIO(jpeg_bytes)) as img:
            return ocr_image(img, max_chars=max_chars)
    except Exception as exc:
        debug_log.log("vision", action="local_ocr_decode_failed", error=type(exc).__name__)
        return ""
