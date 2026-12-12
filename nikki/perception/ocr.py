"""Local offline Windows screen OCR via built-in WinRT OcrEngine.

Runs entirely on-device in memory (never writes temp screenshots to disk and
never sends images off the PC). Used as a text enrichment fallback when UI
Automation returns sparse text (e.g. Electron apps, browsers, images, or when
running a text-only local LLM).
"""
from __future__ import annotations

import base64
import io
import os
import subprocess
import sys

from PIL import Image

from nikki.core import debug_log

_OCR_TIMEOUT_S = 10.0

_PS_OCR_SCRIPT = r"""param([string]$ImgB64)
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
    Write-Output $res.Text
}
"""


def available() -> bool:
    """True on Windows desktop runtime (skipped automatically under unmocked pytest)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return sys.platform == "win32"


def ocr_image(image: Image.Image, max_chars: int = 1200) -> str:
    """Extract text from a PIL Image using offline Windows WinRT OCR."""
    if image is None or not available():
        return ""
    try:
        work = image.convert("RGB")
        work.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        work.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        kwargs: dict = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", _PS_OCR_SCRIPT.replace("param([string]$ImgB64)", f"$ImgB64 = '{b64}'", 1)],
            capture_output=True,
            text=True,
            timeout=_OCR_TIMEOUT_S,
            **kwargs,
        )
        if proc.returncode != 0:
            return ""
        text = " ".join((proc.stdout or "").split()).strip()
        return text[:max_chars]
    except Exception as exc:
        debug_log.log("vision", action="local_ocr_failed", error=type(exc).__name__)
        return ""


def ocr_jpeg(jpeg_bytes: bytes, max_chars: int = 1200) -> str:
    """Decode JPEG bytes and run offline Windows OCR."""
    if not jpeg_bytes or not available():
        return ""
    try:
        with Image.open(io.BytesIO(jpeg_bytes)) as img:
            return ocr_image(img, max_chars=max_chars)
    except Exception as exc:
        debug_log.log("vision", action="local_ocr_decode_failed", error=type(exc).__name__)
        return ""
