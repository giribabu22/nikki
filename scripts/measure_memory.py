"""Measures Nikki's memory against the low-RAM budget (2 GB laptop target).

    python scripts/measure_memory.py imports [--out FILE] [--json]
    python scripts/measure_memory.py features
    python scripts/measure_memory.py running

imports  imports each startup module in a fresh process and reports the
         working set it adds and which heavy libraries it pulls in.
features loads each optional feature (speech models, voice, embeddings,
         camera, browser driver) in a fresh process and reports what it adds.
running  sums the working set of the Nikki processes already running.

Budget: idle <= 250 MB, peak <= 450 MB for all Nikki processes together.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

IDLE_BUDGET_MB = 250
PEAK_BUDGET_MB = 450

HEAVY = (
    "cv2", "mediapipe", "onnxruntime", "faster_whisper", "ctranslate2", "av",
    "kokoro_onnx", "tokenizers", "huggingface_hub", "playwright", "numpy", "scipy",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml", "sounddevice",
    "speech_recognition", "psutil", "pyautogui", "uiautomation", "comtypes",
    "mcp", "pydantic", "anyio", "requests", "lxml", "bs4", "PIL", "sklearn",
)

STARTUP_MODULES = (
    "nikki.core.config",
    "nikki.core.settings",
    "nikki.ui.ui_splash",
    "nikki.ui.ui_toast",
    "nikki.ai.local_brain",
    "nikki.ai.request_router",
    "nikki.ui.bubble",
)

_PROBE = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[2])
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import psutil
proc = psutil.Process()
before = proc.memory_info().rss
start = time.perf_counter()
import importlib
error = ""
try:
    importlib.import_module(sys.argv[1])
except Exception as exc:
    error = f"{type(exc).__name__}: {exc}"[:200]
seconds = time.perf_counter() - start
heavy = [name for name in json.loads(sys.argv[3]) if name in sys.modules]
print(json.dumps({"module": sys.argv[1], "base_mb": before / 2**20,
                  "mb": proc.memory_info().rss / 2**20, "seconds": seconds,
                  "heavy": heavy, "error": error}))
"""


def probe(module: str) -> dict:
    out = subprocess.run(
        [sys.executable, "-c", _PROBE, module, str(ROOT), json.dumps(HEAVY)],
        capture_output=True, text=True, cwd=str(ROOT), timeout=300,
    )
    for line in reversed(out.stdout.splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return {"module": module, "mb": 0.0, "base_mb": 0.0, "seconds": 0.0, "heavy": [],
            "error": (out.stderr.strip().splitlines() or ["no output"])[-1][:200]}


FEATURES = {
    "whisper tiny (cpu int8)": "from faster_whisper import WhisperModel\n"
        "m = WhisperModel('tiny', device='cpu', compute_type='int8', local_files_only=True)\n"
        "list(m.transcribe(np.zeros(16000, dtype=np.float32), language='en')[0])",
    "whisper base (cpu int8)": "from faster_whisper import WhisperModel\n"
        "m = WhisperModel('base', device='cpu', compute_type='int8', local_files_only=True)\n"
        "list(m.transcribe(np.zeros(16000, dtype=np.float32), language='en')[0])",
    "whisper small (cpu int8)": "from faster_whisper import WhisperModel\n"
        "m = WhisperModel('small', device='cpu', compute_type='int8', local_files_only=True)\n"
        "list(m.transcribe(np.zeros(16000, dtype=np.float32), language='en')[0])",
    "kokoro voice": "from nikki.interaction import kokoro_voice\n"
        "v = kokoro_voice.load()\n"
        "v.synthesize('Hello there, this is a memory test.') if hasattr(v, 'synthesize') else None",
    "memory embeddings (MiniLM)": "from nikki.mind import embed_model\n"
        "assert embed_model._load() is not None, 'model files missing'",
    "camera + hand gestures (mediapipe)": "import cv2\n"
        "from nikki.perception import gestures\n"
        "h = gestures._make_hands(); f = gestures._make_face_mesh()\n"
        "img = np.zeros((480, 640, 3), dtype=np.uint8); h.process(img); f.process(img)",
    "playwright driver": "from playwright.sync_api import sync_playwright\n"
        "p = sync_playwright().start()",
}

_FEATURE_PROBE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[2])
os.chdir(sys.argv[2])
import numpy as np
import psutil
proc = psutil.Process()
def family():
    total = proc.memory_info().rss
    for child in proc.children(recursive=True):
        try:
            total += child.memory_info().rss
        except psutil.Error:
            pass
    return total / 2**20
before = family()
error = ""
try:
    exec(sys.argv[1])
except Exception as exc:
    error = f"{type(exc).__name__}: {exc}"[:200]
print(json.dumps({"base_mb": before, "mb": family(), "error": error}))
"""


def probe_feature(name: str, code: str) -> dict:
    out = subprocess.run(
        [sys.executable, "-c", _FEATURE_PROBE, code, str(ROOT)],
        capture_output=True, text=True, cwd=str(ROOT), timeout=600,
    )
    for line in reversed(out.stdout.splitlines()):
        if line.startswith("{"):
            row = json.loads(line)
            row["feature"] = name
            return row
    return {"feature": name, "mb": 0.0, "base_mb": 0.0,
            "error": (out.stderr.strip().splitlines() or ["no output"])[-1][:200]}


def features_report(rows: list[dict]) -> str:
    lines = ["| Feature | Adds (MB) | Process total (MB) | Note |", "|---|---|---|---|"]
    for row in rows:
        added = max(0.0, row["mb"] - row["base_mb"])
        note = f"error: {row['error']}" if row.get("error") else ""
        lines.append(f"| {row['feature']} | {added:.0f} | {row['mb']:.0f} | {note} |")
    return "\n".join(lines)


def imports_report(rows: list[dict]) -> str:
    lines = [
        "| Module | Working set after import (MB) | Import time (s) | Heavy libraries loaded |",
        "|---|---|---|---|",
    ]
    for row in rows:
        heavy = ", ".join(row["heavy"]) or "none"
        if row.get("error"):
            heavy = f"error: {row['error']}"
        lines.append(f"| {row['module']} | {row['mb']:.0f} | {row['seconds']:.1f} | {heavy} |")
    worst = max((row["mb"] for row in rows), default=0.0)
    verdict = "within" if worst <= IDLE_BUDGET_MB else "over"
    lines.append("")
    lines.append(f"Largest import footprint: {worst:.0f} MB, {verdict} the {IDLE_BUDGET_MB} MB idle budget.")
    return "\n".join(lines)


def _is_nikki(cmdline: list[str]) -> bool:
    text = " ".join(cmdline).lower().replace("\\", "/")
    return ("main.py" in text and "nikki" in text) or "nikki." in text or text.endswith("nikki.exe")


def running_report() -> str:
    import psutil

    total = 0.0
    rows = []
    for proc in psutil.process_iter(["pid", "name", "cmdline", "memory_info"]):
        try:
            cmdline = proc.info["cmdline"] or []
            if not cmdline or not _is_nikki(cmdline):
                continue
            mb = proc.info["memory_info"].rss / 2**20
        except (psutil.Error, TypeError, AttributeError):
            continue
        total += mb
        rows.append((mb, proc.info["pid"], " ".join(cmdline)[:90]))
    lines = ["| PID | Working set (MB) | Command |", "|---|---|---|"]
    for mb, pid, cmd in sorted(rows, reverse=True):
        lines.append(f"| {pid} | {mb:.0f} | {cmd} |")
    verdict = "within" if total <= IDLE_BUDGET_MB else "over"
    lines.append("")
    lines.append(f"Total: {total:.0f} MB, {verdict} the {IDLE_BUDGET_MB} MB idle budget.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("imports", "features", "running"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.mode == "imports":
        rows = [probe(module) for module in STARTUP_MODULES]
        text = json.dumps(rows, indent=2) if args.json else imports_report(rows)
    elif args.mode == "features":
        rows = [probe_feature(name, code) for name, code in FEATURES.items()]
        text = json.dumps(rows, indent=2) if args.json else features_report(rows)
    else:
        text = running_report()
    print(text)
    if args.out:
        with args.out.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
