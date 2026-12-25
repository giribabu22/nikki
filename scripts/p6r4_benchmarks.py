"""Reproducible offline P6-R4 performance & lifecycle benchmark script.

Measures (in isolated temp data directories, HF_HUB_OFFLINE=1, no model downloads):
  1. Kokoro TTS load, cold synthesis, 3 warm syntheses (leak drift check), and idle unload.
  2. Offscreen NikkiAppWindow lazy-tab build timings and RSS delta.
  3. ExecutionProfile policy matrix (clearly marking simulated vs. actual host).

Writes JSON to artifacts/perf/p6r4_benchmarks.json unless --out is passed.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "artifacts" / "perf" / "p6r4_benchmarks.json"

_VOICE_SCRIPT = r"""
import gc, json, os, sys, tempfile, time
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["NIKKI_DATA_DIR"] = tempfile.mkdtemp(prefix="nikki-p6r4-voice-")
os.environ["NIKKI_PERFORMANCE_PROFILE"] = "balanced"

import psutil
proc = psutil.Process()
rss = lambda: round(proc.memory_info().rss / (1024 ** 2), 2)

out = {"rss_start_mb": rss(), "kokoro_present": False}
models_dir = root / "data" / "models" / "kokoro"
if not models_dir.is_dir():
    print(json.dumps(out))
    raise SystemExit(0)

# Point tts at local kokoro directory read-only (never download).
from nikki.interaction import kokoro_voice, stt, tts
out["rss_after_imports_mb"] = rss()
out["faster_whisper_imported"] = "faster_whisper" in sys.modules
out["kokoro_present"] = (models_dir / "kokoro-v1.0.onnx").is_file() and (models_dir / "voices-v1.0.bin").is_file()
if not out["kokoro_present"]:
    print(json.dumps(out))
    raise SystemExit(0)

kokoro_voice.MODEL_DIR = models_dir
out["kokoro_present"] = bool(kokoro_voice.files_present())
if not out["kokoro_present"]:
    print(json.dumps(out))
    raise SystemExit(0)

t0 = time.perf_counter()
ok = tts._load_kokoro() is not None
load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
out["kokoro_loaded"] = bool(ok)
out["load_ms"] = load_ms
out["rss_after_load_mb"] = rss()
if not ok or tts._kokoro_model is None:
    print(json.dumps(out))
    raise SystemExit(0)

text = "Hello, I am ready to help you plan your afternoon."
synths = []
for i in range(4):
    t1 = time.perf_counter()
    parts = tts._kokoro_model.generate(text)
    dur_ms = round((time.perf_counter() - t1) * 1000.0, 1)
    samples = parts[0] if parts else []
    audio_s = round(len(samples) / float(kokoro_voice.SAMPLE_RATE), 3)
    rtf = round((dur_ms / 1000.0) / audio_s, 3) if audio_s > 0 else None
    synths.append({"iter": i, "ms": dur_ms, "audio_s": audio_s, "rtf": rtf, "rss_mb": rss()})
out["synths"] = synths
out["warm_drift_mb"] = round(synths[-1]["rss_mb"] - synths[1]["rss_mb"], 2)

unloaded = tts.unload_kokoro(idle_s=0.0)
gc.collect()
out["unloaded"] = bool(unloaded)
out["rss_after_unload_mb"] = rss()
out["released_mb"] = round(synths[-1]["rss_mb"] - out["rss_after_unload_mb"], 2)
out["released_pct"] = round(out["released_mb"] / synths[-1]["rss_mb"] * 100.0, 1) if synths[-1]["rss_mb"] else 0.0
print(json.dumps(out))
"""

_HUB_SCRIPT = r"""
import gc, json, os, sys, tempfile, time
from pathlib import Path
from unittest.mock import MagicMock

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["NIKKI_DATA_DIR"] = tempfile.mkdtemp(prefix="nikki-p6r4-hub-")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["NIKKI_PROACTIVE_VISION"] = "false"

import psutil
from PySide6.QtWidgets import QApplication
from nikki.core.bus import EventBus
from nikki.ui import ui_hub_shell
from nikki.ui.ui_app_window import NikkiAppWindow

proc = psutil.Process()
rss = lambda: round(proc.memory_info().rss / (1024 ** 2), 2)

app = QApplication.instance() or QApplication([])
worker = MagicMock()
worker.bus = EventBus()
worker.state.appearance.avatar_3d_model = "robot"
worker.state.appearance.skin_name = "nikki"
worker.state.appearance.size_scale = 1.0
worker.state.muted = False
worker.state.gestures.running = False
worker.conversation_mode = True

out = {"rss_before_mb": rss()}
t0 = time.perf_counter()
win = NikkiAppWindow(worker=worker)
out["shell_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
out["rss_after_shell_mb"] = rss()
out["tabs_initially_unbuilt"] = all(
    isinstance(win.tabs.widget(i), ui_hub_shell.LazyPage) and win.tabs.widget(i).page is None
    for i in range(4)
)
tab_ms = {}
for i in range(4):
    ts = time.perf_counter()
    win.tabs.setCurrentIndex(i)
    tab_ms[str(i)] = round((time.perf_counter() - ts) * 1000.0, 1)
out["tab_open_ms"] = tab_ms
out["rss_after_tabs_mb"] = rss()
win.close()
win.deleteLater()
app.processEvents()
gc.collect()
out["rss_after_close_mb"] = rss()
print(json.dumps(out))
"""

_PROFILE_SCRIPT = r"""
import json, sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
from nikki.core import resources

scenarios = [
    {"label": "2 GB RAM / 0.8 GB free (no GPU)", "source": "simulated", "ram_gb": 2.0, "free_gb": 0.8, "gpu_mb": 0},
    {"label": "8 GB RAM / 3.0 GB free (no GPU)", "source": "simulated", "ram_gb": 8.0, "free_gb": 3.0, "gpu_mb": 0},
    {"label": "10 GB RAM / 5.0 GB free (no GPU)", "source": "simulated", "ram_gb": 10.0, "free_gb": 5.0, "gpu_mb": 0},
    {"label": "16 GB RAM / 8.0 GB free (no GPU)", "source": "simulated", "ram_gb": 16.0, "free_gb": 8.0, "gpu_mb": 0},
    {"label": "16 GB RAM / 1.5 GB free pressure", "source": "simulated", "ram_gb": 16.0, "free_gb": 1.5, "gpu_mb": 0},
]
rows = []
for s in scenarios:
    p = resources.execution_profile_for(
        s["ram_gb"],
        s["free_gb"],
        vram_total_mb=s["gpu_mb"],
        vram_free_mb=s["gpu_mb"],
    )
    rows.append({
        "label": s["label"],
        "source": s["source"],
        "profile": p.name,
        "low_memory": p.low_memory,
        "max_loaded_models": p.max_loaded_models,
        "router_num_ctx": p.router_num_ctx,
        "router_keep_alive": p.router_keep_alive,
        "allow_cpu_router": p.allow_cpu_router,
        "warm_router_on_startup": p.warm_router_on_startup,
    })

actual = resources.execution_profile()
rows.append({
    "label": "Actual host (measured)",
    "source": "actual_host",
    "profile": actual.name,
    "low_memory": actual.low_memory,
    "max_loaded_models": actual.max_loaded_models,
    "router_num_ctx": actual.router_num_ctx,
    "router_keep_alive": actual.router_keep_alive,
    "allow_cpu_router": actual.allow_cpu_router,
    "warm_router_on_startup": actual.warm_router_on_startup,
})
print(json.dumps(rows))
"""


def _run_child(script: str, timeout_s: float = 120.0) -> dict | list:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["HF_HUB_OFFLINE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", script, str(ROOT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"benchmark subprocess failed ({proc.returncode}): {proc.stderr[-500:]}")
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith(("{", "[")):
            return json.loads(line)
    raise RuntimeError(f"benchmark subprocess produced no JSON: {proc.stdout[-500:]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run reproducible offline P6-R4 benchmarks.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    result = {
        "schema": "nikki-p6r4-benchmarks/1",
        "voice_kokoro": _run_child(_VOICE_SCRIPT),
        "hub_lazy_tabs": _run_child(_HUB_SCRIPT),
        "execution_profiles": _run_child(_PROFILE_SCRIPT),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"saved {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
