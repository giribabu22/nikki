from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ["P6R6_REPO"]).resolve()
SCHEMA = "nikki-perf-baseline/1"
OUT_DIR = ROOT / "artifacts" / "perf"
OLLAMA = "http://127.0.0.1:11434"

USAGE = """Repeatable performance measurements for Nikki.

  python scripts/perf_baseline.py imports [--runs 3] [--warmup 1] [--source DIR]
  python scripts/perf_baseline.py gpu
  python scripts/perf_baseline.py live [--profile user|lightweight] [--duration 120] [--runs 1]
  python scripts/perf_baseline.py compare BEFORE.json AFTER.json [--out FILE.md]
  python scripts/perf_baseline.py merge RUN1.json RUN2.json ... --out MERGED.json

imports  fresh interpreters import the start-up modules from an isolated copy
         of the tree: stage times, RSS, module count, heavy libraries loaded,
         and one -X importtime profile.
gpu      nvidia-smi, Windows power plan, battery and Ollama state; says
         whether the GPU was seen unthrottled under load.
live     starts the real app from an isolated copy of the tree (its own .env
         copy without secrets, its own data dir), samples the process tree
         once a second, probes the Qt event loop, then stops only the
         processes it started. Refuses while Nikki is running.
compare  a markdown table of every metric two result files share.
merge    one result whose metrics are the medians of several runs of a mode.

Results are JSON under artifacts/perf/ unless --out is given. Nothing is
written to the real .env or data/; live runs check both before and after.
"""

WATCHED_MODULES = (
    "mcp", "nikki.core.mcp.client", "nikki.core.mcp.connection_manager", "sounddevice", "onnxruntime",
    "faster_whisper", "kokoro_onnx", "cv2", "playwright", "fastapi", "uvicorn", "torch", "mediapipe",
)

IMPORTTIME_KEYS = (
    "nikki.ui.bubble", "nikki.automation.commands", "nikki.agent.gateway", "nikki.core.mcp.server_config",
    "nikki.core.mcp", "mcp", "mcp_types", "sounddevice", "requests", "nikki.interaction.tts", "numpy",
)

MILESTONES = (
    ("brain_status", r"Nikki: brain:"),
    ("local_brain_launch", r"loading the local brain|using the local brain already running|local brain not started"),
    ("local_api", r"local API listening"),
    ("window_init", r"Initializing companion window"),
    ("window_shown", r"Showing companion window"),
    ("local_brain_ready", r"local brain ready"),
    ("ready", r"anywhere to talk"),
    ("voice_prewarm", r"Pre-warming voice"),
    ("mic_calibrated", r"Nikki: listening on "),
    ("first_speech", r"Nikki: using the \w+ voice"),
)

GPU_DEPENDENT = (
    "live.local_brain_ready_s", "live.first_speech_s", "live.vram_used_mib.idle_mean", "live.vram_used_mib.peak",
    "live.ollama_runner_rss_mb.idle_mean", "live.local_llm_rss_mb.idle_mean",
)

PRIVACY_ENV = {"NIKKI_PROACTIVE_VISION": "false", "NIKKI_WAKE_WORD": "false", "NIKKI_CRASH_REPORTS": "false"}
MEASURE_ENV = {"NIKKI_AUTO_RESTART": "false", "NIKKI_DEBUG": "true", "PYTHONIOENCODING": "utf-8",
               "PYTHONUNBUFFERED": "1", "HF_HUB_OFFLINE": "1"}
LIGHTWEIGHT_ENV = {
    "NIKKI_PERFORMANCE_PROFILE": "low", "NIKKI_LLM_BACKEND": "cloud", "NIKKI_LLM_API_KEY": "",
    "NIKKI_LLM_BASE_URL": "", "NIKKI_AI_FIRST": "false", "NIKKI_SMOLLM": "false", "NIKKI_STT_DEVICE": "cpu",
    "NIKKI_OPEN_APP": "false", "NIKKI_UI_AUTOMATION": "false", "NIKKI_APP_AWARENESS": "false",
    "NIKKI_ACTIVITY_INSIGHTS": "false", "NIKKI_EMBED_RECALL": "false", "NIKKI_LOCAL_API": "false",
    "NIKKI_PASSIVE_MEMORY": "false", "NIKKI_PRESENCE_SCAN": "false", "NIKKI_VOICE_INTERRUPT": "false",
    "NIKKI_CONVERSATION_MODE": "false",
}
MARKERS = ("onboarding_done.json", "setup_done.json", "permissions.json", "appearance.json")
OWNER = "owner.json"
LEGACY_STALE_S = 3600.0
SECRET_KEY = re.compile(r"(PASSWORD|PASSPHRASE|SECRET|TOKEN|API_KEY|PRIVATE|CREDENTIAL)|_KEY$", re.IGNORECASE)
NIKKI_PORTS = {8765: "local API", 9379: "local brain server"}
THROTTLE_BITS = {0x4: "sw_power_cap", 0x8: "hw_slowdown", 0x20: "sw_thermal", 0x40: "hw_thermal",
                 0x80: "hw_power_brake"}
GPU_FIELDS = ("name", "memory.total", "memory.used", "memory.free", "pstate", "clocks.sm", "clocks.max.sm",
              "power.draw", "utilization.gpu", "temperature.gpu")

_IMPORT_PROBE = r"""
import json, os, sys, tempfile, time
from pathlib import Path
source = Path(sys.argv[1]).resolve()
watch = json.loads(sys.argv[2])
sys.path.insert(0, str(source))
data = tempfile.mkdtemp(prefix="nikki-perf-imports-", dir=source)
os.environ["NIKKI_DATA_DIR"] = data
import psutil
proc = psutil.Process()
t0 = time.perf_counter()
import nikki.core.config as config
assert Path(config.DATA_DIR).resolve() == Path(data).resolve(), "data dir not isolated"
assert Path(config.__file__).resolve().is_relative_to(source), "imported the wrong tree"
t1 = time.perf_counter()
import PySide6.QtWidgets
t2 = time.perf_counter()
import nikki.ai.local_brain
t3 = time.perf_counter()
import nikki.ui.bubble
t4 = time.perf_counter()
print(json.dumps({"config_s": t1 - t0, "qt_s": t2 - t1, "local_brain_s": t3 - t2, "bubble_s": t4 - t3,
                  "total_s": t4 - t0, "rss_mb": proc.memory_info().rss / 2**20, "modules": len(sys.modules),
                  "loaded": [name for name in watch if name in sys.modules]}))
"""

_BOOT = r'''
import json, os, runpy, sys, threading, time
from pathlib import Path

T0 = float(os.environ["NIKKI_PERF_T0"])
OUT = os.environ["NIKKI_PERF_PROBE"]
ROOT = Path(__file__).resolve().parent
WATCH = frozenset(filter(None, os.environ.get("NIKKI_PERF_WATCH", "").split(",")))
_write = threading.Lock()


def emit(kind, **row):
    row["kind"] = kind
    row["t"] = round(time.time() - T0, 3)
    line = json.dumps(row)
    with _write:
        with open(OUT, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")


class _ImportWatch:
    def __init__(self):
        self.seen = set()

    def find_spec(self, name, path=None, target=None):
        if name in WATCH and name not in self.seen:
            self.seen.add(name)
            row = {"module": name, "thread": threading.current_thread().name}
            if name in ("mcp", "nikki.core.mcp.connection_manager", "uvicorn", "playwright", "cv2"):
                import traceback
                row["stack"] = [f"{_short(f.filename)}:{f.lineno}:{f.name}" for f in traceback.extract_stack()
                                if _short(f.filename).startswith("nikki/")][-14:]
            emit("import", **row)
        return None


def _short(filename):
    text = filename.replace("\\", "/")
    root = str(ROOT).replace("\\", "/") + "/"
    if text.startswith(root):
        return text[len(root):]
    if "site-packages/" in text:
        return text.split("site-packages/", 1)[1]
    return text.rsplit("/", 1)[-1]


def _stacks(interval, main_id):
    import traceback
    while True:
        time.sleep(interval)
        frame = sys._current_frames().get(main_id)
        if frame is None:
            continue
        names = [f"{_short(f.filename)}:{f.name}" for f in traceback.extract_stack(frame)]
        emit("stack", leaf=names[-1] if names else "", nikki=[n for n in names if n.startswith("nikki/")][-6:])


def _lag(interval):
    while "PySide6.QtWidgets" not in sys.modules:
        time.sleep(0.05)
    from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal
    app = QCoreApplication.instance()
    while app is None:
        time.sleep(0.05)
        app = QCoreApplication.instance()
    done = threading.Event()
    box = {}

    class _Pong(QObject):
        def pong(self, sent):
            box["lag"] = time.perf_counter() - sent
            done.set()

    class _Ping(QObject):
        ping = Signal(float)

    pong = _Pong()
    pong.moveToThread(app.thread())
    ping = _Ping()
    ping.ping.connect(pong.pong, Qt.QueuedConnection)
    emit("lag_ready")
    while True:
        done.clear()
        ping.ping.emit(time.perf_counter())
        done.wait()
        emit("lag", s=round(box["lag"], 4))
        time.sleep(interval)


def _guard():
    from nikki.core import config, keystore
    data = Path(os.environ["NIKKI_DATA_DIR"]).resolve()
    checks = {
        "package": Path(config.__file__).resolve().is_relative_to(ROOT),
        "writable_root": Path(config.WRITABLE_ROOT).resolve() == ROOT,
        "data_dir": Path(config.DATA_DIR).resolve() == data and data.parent == ROOT,
        "env_path": Path(keystore.ENV_PATH).resolve() == ROOT / ".env",
    }
    emit("guard", ok=all(checks.values()), checks=checks)
    if not all(checks.values()):
        sys.exit(97)


sys.meta_path.insert(0, _ImportWatch())
emit("boot")
_threads = 0
if float(os.environ.get("NIKKI_PERF_STACK_S") or 0) > 0:
    threading.Thread(target=_stacks, args=(float(os.environ["NIKKI_PERF_STACK_S"]), threading.main_thread().ident),
                     name="perf-stacks", daemon=True).start()
    _threads += 1
if float(os.environ.get("NIKKI_PERF_LAG_S") or 0) > 0:
    threading.Thread(target=_lag, args=(float(os.environ["NIKKI_PERF_LAG_S"]),), name="perf-lag", daemon=True).start()
    _threads += 1
emit("probe_threads", count=_threads)
_guard()
sys.argv = [str(ROOT / "main.py")]
runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
'''


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _python() -> str:
    venv = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv) if venv.is_file() else sys.executable


def _run(cmd: list[str], timeout: float = 15.0) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8",
                             errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout if out.returncode == 0 else ""


def median(values) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.fmean(values) if values else None


def percentile(values, q: float) -> float | None:
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    rank = max(0, min(len(values) - 1, int(round(q / 100 * len(values) + 0.5)) - 1))
    return values[rank]


def _round(value, digits: int = 3):
    return round(value, digits) if isinstance(value, float) else value


def git_info(source: Path = ROOT) -> dict:
    commit = _run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"]).strip()
    changed = _run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"]).splitlines()
    return {"commit": commit or None, "tracked_changes": len(changed),
            "source": "working tree" if source.resolve() == ROOT else "external copy"}


def system_info() -> dict:
    import psutil

    vm = psutil.virtual_memory()
    info = {
        "os": platform.platform(), "python": platform.python_version(), "cpu": platform.processor(),
        "cpu_physical": psutil.cpu_count(logical=False), "cpu_logical": psutil.cpu_count(),
        "ram_total_gb": round(vm.total / 2**30, 1), "ram_available_gb": round(vm.available / 2**30, 1),
        "power_plan": None, "battery": None,
    }
    try:
        battery = psutil.sensors_battery()
    except Exception:
        battery = None
    if battery is not None:
        info["battery"] = {"percent": battery.percent, "plugged": battery.power_plugged}
    if os.name == "nt":
        match = re.search(r"\(([^)]+)\)\s*$", _run(["powercfg", "/getactivescheme"]).strip())
        info["power_plan"] = match.group(1) if match else None
    return info


def throttle_reasons(mask: int) -> list[str]:
    return [name for bit, name in THROTTLE_BITS.items() if mask & bit]


def _parse_mask(text: str) -> int | None:
    try:
        return int(text.strip(), 16)
    except ValueError:
        return None


def _number(text: str):
    text = text.strip()
    try:
        return float(text)
    except ValueError:
        return text or None


def gpu_query() -> dict:
    if not shutil.which("nvidia-smi"):
        return {"available": False, "reason": "nvidia-smi not found"}
    for reason_field in ("clocks_event_reasons.active", "clocks_throttle_reasons.active", None):
        fields = list(GPU_FIELDS) + ([reason_field] if reason_field else [])
        out = _run(["nvidia-smi", f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"])
        line = out.strip().splitlines()[0] if out.strip() else ""
        if not line:
            continue
        values = [part.strip() for part in line.split(",")]
        if len(values) != len(fields):
            continue
        row = {"available": True}
        for field, value in zip(GPU_FIELDS, values):
            row[field.replace(".", "_")] = value if field in ("name", "pstate") else _number(value)
        mask = _parse_mask(values[-1]) if reason_field else None
        row["reasons_mask"] = mask
        row["throttle"] = throttle_reasons(mask) if mask is not None else []
        return row
    return {"available": False, "reason": "nvidia-smi query failed"}


def gpu_performance_report() -> dict:
    out = _run(["nvidia-smi", "-q", "-d", "PERFORMANCE"])
    active = sorted({m.group(1).strip() for m in re.finditer(r"^\s*([A-Za-z][A-Za-z /]+?)\s*:\s*Active\s*$", out,
                                                             re.MULTILINE)})
    return {"active_reasons": active} if out else {}


def gpu_verdict(samples: list[dict], busy_pct: float = 50.0) -> dict:
    loaded = [s for s in samples if isinstance(s.get("utilization_gpu"), float) and s["utilization_gpu"] >= busy_pct]
    throttled = [s for s in loaded if s.get("throttle") or str(s.get("pstate", "")).upper() in
                 {f"P{n}" for n in range(5, 13)}]
    if not loaded:
        return {"state": "unverified", "provisional": True, "busy_samples": 0}
    if throttled:
        worst = throttled[0]
        return {"state": "throttled", "provisional": True, "busy_samples": len(loaded),
                "throttled_samples": len(throttled), "example": {k: worst.get(k) for k in (
                    "pstate", "clocks_sm", "clocks_max_sm", "power_draw", "utilization_gpu", "throttle")}}
    return {"state": "unthrottled", "provisional": False, "busy_samples": len(loaded)}


def _http_json(path: str, body: dict | None = None, timeout: float = 3.0):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(OLLAMA + path, data=data,
                                     headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except (OSError, ValueError):
        return None


def ollama_state() -> dict:
    version = _http_json("/api/version")
    if version is None:
        return {"running": False, "models": []}
    ps = _http_json("/api/ps") or {}
    models = [{"name": m.get("name"), "size_vram_mib": round((m.get("size_vram") or 0) / 2**20),
               "context_length": m.get("context_length")} for m in ps.get("models", [])]
    return {"running": True, "version": version.get("version"), "models": models}


def ollama_unload(names) -> list[str]:
    done = []
    for name in names:
        if _http_json("/api/generate", {"model": name, "keep_alive": 0}, timeout=30.0) is not None:
            done.append(name)
    return done


def parse_importtime(text: str) -> dict[str, dict]:
    rows = {}
    for line in text.splitlines():
        match = re.match(r"import time:\s+(\d+)\s+\|\s+(\d+)\s+\|(\s*)(\S+)", line)
        if match and match.group(4) not in rows:
            rows[match.group(4)] = {"self_s": int(match.group(1)) / 1e6, "cumulative_s": int(match.group(2)) / 1e6,
                                    "depth": len(match.group(3)) // 2}
    return rows


def filter_env(text: str) -> tuple[str, int]:
    kept, dropped = [], 0
    for line in text.splitlines():
        key = line.split("=", 1)[0].strip().removeprefix("export ").strip() if "=" in line else ""
        if key and not key.startswith("#") and SECRET_KEY.search(key):
            dropped += 1
            continue
        kept.append(line)
    return "\n".join(kept) + "\n", dropped


@dataclass
class Tree:
    scratch: Path
    root: Path
    link: Path | None
    env_dropped: int
    env_sha: str | None
    markers: list[str]


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def make_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        out = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
        if out.returncode != 0 or not os.path.lexists(link):
            raise OSError(f"could not link {link.name}: {out.stdout.strip()} {out.stderr.strip()}")
    else:
        link.symlink_to(target, target_is_directory=True)


def is_link(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse)


def remove_link(link: Path) -> None:
    if not os.path.lexists(link):
        return
    if not is_link(link):
        raise OSError(f"{link} is not a link; refusing to delete it")
    if os.name == "nt":
        os.rmdir(link)
    else:
        link.unlink()


def prepare_tree(source: Path, link_models: bool, env_file: Path | None = None, data_dir: Path | None = None) -> Tree:
    env_file = env_file or ROOT / ".env"
    data_dir = data_dir or ROOT / "data"
    scratch = Path(tempfile.mkdtemp(prefix="nikki-perf-"))
    (scratch / OWNER).write_text(json.dumps(_owner_record()), encoding="utf-8")
    root = scratch / "tree"
    root.mkdir()
    shutil.copytree(source / "nikki", root / "nikki", symlinks=True)
    for name in ("main.py", ".env.example", "pyproject.toml", "requirements.txt"):
        if (source / name).is_file():
            shutil.copy2(source / name, root / name)
    dropped = 0
    if env_file.is_file():
        text, dropped = filter_env(env_file.read_text(encoding="utf-8", errors="replace"))
        (root / ".env").write_text(text, encoding="utf-8")
    data = root / "data"
    data.mkdir()
    markers = []
    for name in MARKERS:
        if name in os.environ.get("P6R6_SKIP_MARKERS", "").split(","):
            continue
        if (data_dir / name).is_file():
            shutil.copy2(data_dir / name, data / name)
            markers.append(name)
    link = None
    if link_models and (data_dir / "models").is_dir():
        link = data / "models"
        make_link(link, (data_dir / "models").resolve())
    (root / "_perf_boot.py").write_text(_BOOT, encoding="utf-8")
    return Tree(scratch, root, link, dropped, _sha(root / ".env"), markers)


def cleanup_tree(tree: Tree, keep: bool) -> str:
    try:
        if tree.link is not None:
            remove_link(tree.link)
    except OSError as exc:
        return f"kept {tree.scratch} ({exc})"
    if keep:
        return f"kept {tree.scratch}"
    shutil.rmtree(tree.scratch, ignore_errors=True)
    return "removed"


def _owner_record(pid: int | None = None) -> dict:
    import psutil

    proc = psutil.Process(pid or os.getpid())
    return {"pid": proc.pid, "created": proc.create_time()}


def _owner_alive(scratch: Path) -> bool | None:
    import psutil

    try:
        owner = json.loads((scratch / OWNER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        return abs(psutil.Process(int(owner["pid"])).create_time() - float(owner["created"])) < 1.0
    except (KeyError, TypeError, ValueError, psutil.Error):
        return False


def stale_trees(temp: Path | None = None, now: float | None = None, processes=None) -> list[Path]:
    temp = temp or Path(tempfile.gettempdir())
    now = time.time() if now is None else now
    rows = processes if processes is not None else _process_rows()
    in_use = " ".join(" ".join(cmd) + " " + cwd for _pid, _name, cmd, cwd in rows).lower().replace("\\", "/")
    found = []
    for scratch in sorted(temp.glob("nikki-perf-*")):
        if not scratch.is_dir() or is_link(scratch):
            continue
        alive = _owner_alive(scratch)
        if alive is None:
            if not (scratch / "tree" / "_perf_boot.py").is_file():
                continue
            try:
                if now - scratch.stat().st_mtime < LEGACY_STALE_S:
                    continue
            except OSError:
                continue
        elif alive:
            continue
        if str(scratch).lower().replace("\\", "/") in in_use:
            continue
        found.append(scratch)
    return found


def sweep_stale_trees(temp: Path | None = None) -> list[str]:
    swept = []
    for scratch in stale_trees(temp):
        models = scratch / "tree" / "data" / "models"
        tree = Tree(scratch, scratch / "tree", models if os.path.lexists(models) else None, 0, None, [])
        swept.append(f"{scratch.name}: {cleanup_tree(tree, keep=False)}")
    return swept


def fingerprint_user_files(env_file: Path | None = None, data_dir: Path | None = None, limit: int = 50_000) -> dict:
    env_file = env_file or ROOT / ".env"
    data_dir = data_dir or ROOT / "data"
    files = {}
    if data_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(data_dir):
            if Path(dirpath) == data_dir and "models" in dirnames:
                dirnames.remove("models")
            for name in filenames:
                path = Path(dirpath) / name
                try:
                    info = path.stat()
                except OSError:
                    continue
                files[path.relative_to(data_dir).as_posix()] = (info.st_size, info.st_mtime_ns)
                if len(files) >= limit:
                    break
    try:
        env_mtime = env_file.stat().st_mtime_ns
    except OSError:
        env_mtime = None
    return {"env_sha": _sha(env_file), "env_mtime": env_mtime, "files": files}


def diff_fingerprints(before: dict, after: dict) -> dict:
    a, b = before["files"], after["files"]
    changed = sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
    added = sorted(b.keys() - a.keys())
    removed = sorted(a.keys() - b.keys())
    return {"env_unchanged": before["env_sha"] == after["env_sha"] and before["env_mtime"] == after["env_mtime"],
            "data_unchanged": not (changed or added or removed),
            "data_changed": changed[:10], "data_added": added[:10], "data_removed": removed[:10]}


def _is_nikki_process(name: str, cmdline: list[str], cwd: str = "") -> bool:
    exe = os.path.basename(cmdline[0]).lower() if cmdline else (name or "").lower()
    if exe in ("nikki.exe", "nikki"):
        return True
    text = " ".join(cmdline).lower().replace("\\", "/")
    if "nikki.ai.local_llm_server" in text or "--local-brain-server" in text or "_perf_boot.py" in text:
        return True
    runs_main = any(part.lower().replace("\\", "/").endswith("main.py") for part in cmdline[1:2] + cmdline[2:3])
    return runs_main and ("nikki" in text or "nikki" in cwd.lower())


def running_nikki(processes=None) -> list[int]:
    import psutil

    me = {os.getpid()} | {p.pid for p in psutil.Process().parents()}
    found = []
    rows = processes if processes is not None else _process_rows()
    for pid, name, cmdline, cwd in rows:
        if pid not in me and _is_nikki_process(name, cmdline, cwd):
            found.append(pid)
    return found


def _process_rows():
    import psutil

    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmdline = proc.info["cmdline"] or []
            if not cmdline:
                continue
            try:
                cwd = proc.cwd()
            except psutil.Error:
                cwd = ""
            yield proc.info["pid"], proc.info["name"] or "", cmdline, cwd
        except psutil.Error:
            continue


def port_open(port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def live_blockers() -> list[str]:
    problems = [f"Nikki is running (PID {pid})" for pid in running_nikki()]
    problems += [f"port {port} ({what}) is already in use" for port, what in NIKKI_PORTS.items() if port_open(port)]
    if not (ROOT / "data" / "setup_done.json").is_file():
        problems.append("data/setup_done.json is missing, so the Setup dialog would open")
    return problems


def milestones(lines: list[tuple[float, str]]) -> dict[str, float]:
    found = {}
    if lines:
        found["first_output"] = lines[0][0]
    for name, pattern in MILESTONES:
        regex = re.compile(pattern)
        for t, line in lines:
            if regex.search(line):
                found[name] = t
                break
    return found


def _cmdline(proc) -> str:
    try:
        return " ".join(proc.cmdline()).lower()
    except Exception:
        return ""


def _role(proc, main_pid: int, text: str) -> str:
    if proc.pid == main_pid:
        return "main"
    if "_perf_boot.py" in text:
        return "launcher"
    if "local_llm_server" in text or "--local-brain-server" in text:
        return "local_llm"
    if "nikki.core.mcp.servers" in text or "--mcp-server" in text:
        return "mcp_server"
    return "other"


def _ollama_runners() -> list:
    import psutil

    runners = []
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() in ("ollama.exe", "ollama"):
            try:
                runners.extend(proc.children(recursive=True))
            except psutil.Error:
                pass
    return runners


def sample_tree(root, prev: dict, with_uss: bool, t0: float, runners: list) -> dict:
    import psutil

    now = time.time()
    try:
        procs = [root] + root.children(recursive=True)
    except psutil.Error:
        procs = [root]
    texts = {proc.pid: _cmdline(proc) for proc in procs}
    main_pid = next((p.pid for p in procs[1:] if "_perf_boot.py" in texts[p.pid]), root.pid)
    roles: dict[str, dict] = {}
    for proc in procs:
        try:
            with proc.oneshot():
                times = proc.cpu_times()
                memory = proc.memory_info()
                rss = memory.rss / 2**20
                private = getattr(memory, "private", None)
                threads = proc.num_threads()
                uss = proc.memory_full_info().uss / 2**20 if with_uss else None
        except psutil.Error:
            continue
        total = times.user + times.system
        last = prev.get(proc.pid)
        cpu = max(0.0, (total - last[0]) / (now - last[1]) * 100) if last and now > last[1] else None
        prev[proc.pid] = (total, now)
        role = roles.setdefault(_role(proc, main_pid, texts[proc.pid]),
                               {"rss_mb": 0.0, "cpu_pct": None, "threads": 0, "uss_mb": None,
                                "private_mb": None})
        role["rss_mb"] += rss
        role["threads"] += threads
        if cpu is not None:
            role["cpu_pct"] = (role["cpu_pct"] or 0.0) + cpu
        if uss is not None:
            role["uss_mb"] = (role["uss_mb"] or 0.0) + uss
        if private is not None:
            role["private_mb"] = (role["private_mb"] or 0.0) + private / 2**20
    runner_rss = 0.0
    for proc in runners:
        try:
            runner_rss += proc.memory_info().rss / 2**20
        except psutil.Error:
            continue
    vm = psutil.virtual_memory()
    return {"t": round(now - t0, 2), "roles": roles, "ollama_runner_rss_mb": runner_rss,
            "sys_available_mb": vm.available / 2**20, "sys_cpu_pct": psutil.cpu_percent(None)}


def _gpu_loop(out: list, stop: threading.Event, t0: float, every: float) -> None:
    while not stop.is_set():
        row = gpu_query()
        if row.get("available"):
            row["t"] = round(time.time() - t0, 2)
            out.append(row)
        stop.wait(every)


def summarize_lag(rows: list[dict], ready: float | None) -> dict:
    lags = [(r["t"], r["s"]) for r in rows if r.get("kind") == "lag"]
    if not lags:
        return {}
    before = [s for t, s in lags if ready is None or t <= ready]
    after = [s for t, s in lags if ready is not None and t > ready + 5]
    return {"samples": len(lags), "startup_max_s": max(before) if before else None,
            "post_ready_p50_s": percentile(after, 50), "post_ready_p95_s": percentile(after, 95),
            "post_ready_max_s": max(after) if after else None,
            "post_ready_over_100ms": sum(1 for s in after if s > 0.1),
            "spikes": [[t, s] for t, s in lags if s > 0.05][:60]}


def summarize_stacks(rows: list[dict], ready: float | None, interval: float, top: int = 12) -> dict:
    stacks = [r for r in rows if r.get("kind") == "stack" and (ready is None or r["t"] <= ready)]
    if not stacks:
        return {}
    health = [r for r in stacks if any(n.endswith("local_brain.py:_healthy") for n in r.get("nikki", []))]
    counts: dict[str, int] = {}
    for row in stacks:
        key = (row.get("nikki") or [row.get("leaf", "")])[-1]
        counts[key] = counts.get(key, 0) + 1
    hot = sorted(counts.items(), key=lambda kv: -kv[1])[:top]
    return {"startup_samples": len(stacks), "interval_s": interval,
            "local_brain_health_on_main_samples": len(health),
            "local_brain_health_on_main_s": round(len(health) * interval, 2),
            "hot_frames": [{"frame": k, "samples": v} for k, v in hot]}


def analyze_live(lines, samples, gpu, probe_rows, idle_from: float, stack_s: float) -> dict:
    marks = milestones(lines)
    ready = marks.get("ready")
    probe_threads = next((r.get("count", 0) for r in probe_rows if r.get("kind") == "probe_threads"), 0)

    def series(role: str, field: str, rows):
        return [s["roles"].get(role, {}).get(field) for s in rows]

    startup = [s for s in samples if ready is None or s["t"] <= ready]
    idle = [s for s in samples if s["t"] >= idle_from]
    main_threads = [v - probe_threads if v is not None else None for v in series("main", "threads", samples)]
    idle_threads = [v - probe_threads if v is not None else None for v in series("main", "threads", idle)]
    tree_rss = [sum(r.get("rss_mb", 0.0) for r in s["roles"].values()) for s in idle]
    tree_cpu = [sum(r.get("cpu_pct") or 0.0 for r in s["roles"].values()) for s in idle]
    metrics = {f"live.{name}_s": value for name, value in marks.items()}
    metrics.update({
        "live.main_rss_mb.idle_mean": mean(series("main", "rss_mb", idle)),
        "live.main_rss_mb.peak": max(filter(None, series("main", "rss_mb", samples)), default=None),
        "live.main_uss_mb.idle_mean": mean(series("main", "uss_mb", idle)),
        "live.main_private_mb.idle_mean": mean(series("main", "private_mb", idle)),
        "live.main_cpu_pct.startup_mean": mean(series("main", "cpu_pct", startup)),
        "live.main_cpu_pct.idle_mean": mean(series("main", "cpu_pct", idle)),
        "live.main_cpu_pct.idle_p95": percentile(series("main", "cpu_pct", idle), 95),
        "live.main_cpu_pct.idle_max": max(filter(None, series("main", "cpu_pct", idle)), default=None),
        "live.main_threads.startup_max": max(filter(None, [v for v, s in zip(main_threads, samples)
                                                           if ready is None or s["t"] <= ready]), default=None),
        "live.main_threads.idle_max": max(filter(None, idle_threads), default=None),
        "live.tree_rss_mb.idle_mean": mean(tree_rss),
        "live.tree_cpu_pct.idle_mean": mean(tree_cpu),
        "live.local_llm_rss_mb.idle_mean": mean(series("local_llm", "rss_mb", idle)),
        "live.ollama_runner_rss_mb.idle_mean": mean([s["ollama_runner_rss_mb"] for s in idle]),
        "live.sys_available_mb.idle_min": min((s["sys_available_mb"] for s in idle), default=None),
        "live.vram_used_mib.idle_mean": mean([g.get("memory_used") for g in gpu if g["t"] >= idle_from]),
        "live.vram_used_mib.peak": max((g.get("memory_used") or 0 for g in gpu), default=None),
    })
    imports = {r["module"]: {"t": r["t"], "thread": r["thread"]} for r in probe_rows if r.get("kind") == "import"}
    mcp = imports.get("mcp")
    metrics["live.mcp_loaded_during_run"] = int(mcp is not None)
    metrics["live.mcp_loaded_by_ready"] = int(mcp is not None and ready is not None and mcp["t"] <= ready)
    if mcp is not None:
        metrics["live.mcp_first_import_s"] = mcp["t"]
        metrics["live.mcp_first_import_on_main"] = int(mcp["thread"] == "MainThread")
    lag = summarize_lag(probe_rows, ready)
    for key in ("startup_max_s", "post_ready_p95_s", "post_ready_max_s"):
        if lag.get(key) is not None:
            metrics[f"live.ui_lag.{key}"] = lag[key]
    stacks = summarize_stacks(probe_rows, ready, stack_s) if stack_s > 0 else {}
    if stacks:
        metrics["live.main_thread_health_probe_s"] = stacks["local_brain_health_on_main_s"]
    guard = next((r for r in probe_rows if r.get("kind") == "guard"), None)
    return {"milestones": marks, "metrics": {k: _round(v) for k, v in metrics.items() if v is not None},
            "imports": imports, "ui_lag": lag, "main_thread": stacks, "guard": guard,
            "probe_threads": probe_threads, "samples": len(samples), "gpu_samples": len(gpu)}


def _timeline(samples: list[dict]) -> list[dict]:
    rows = []
    for s in samples:
        roles = {name: {k: _round(v, 1) for k, v in values.items() if v is not None}
                 for name, values in s["roles"].items()}
        rows.append({"t": s["t"], "roles": roles, "ollama_rss": _round(s["ollama_runner_rss_mb"], 1),
                     "sys_avail": _round(s["sys_available_mb"], 0), "sys_cpu": _round(s["sys_cpu_pct"], 1)})
    return rows


def _kill_tree(pid: int) -> int:
    import psutil

    try:
        parent = psutil.Process(pid)
    except psutil.Error:
        return 0
    try:
        children = parent.children(recursive=True)
    except psutil.Error:
        children = []
    for child in reversed(children):
        try:
            child.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(children, timeout=10)
    try:
        parent.kill()
        parent.wait(10)
    except psutil.Error:
        pass
    return len(children) + 1


def live_once(source: Path, profile: str, duration: float, idle_from: float, lag_s: float, stack_s: float,
              extra_env: dict, keep: bool) -> dict:
    blockers = live_blockers()
    if blockers:
        raise SystemExit("live: refusing to start: " + "; ".join(blockers))
    tree = prepare_tree(source, link_models=True)
    seed = os.environ.get("P6R6_SEED")
    if seed:
        done = subprocess.run([_python(), seed, str(tree.root), "seed", os.environ.get("P6R6_SEED_DUE_S", "45")],
                              capture_output=True, text=True, cwd=tree.root, env=_clean_env())
        (tree.scratch / "seed.json").write_text(done.stdout + done.stderr, encoding="utf-8")
        print("seeded:", done.returncode, done.stdout.strip()[-300:], file=sys.stderr)
    try:
        result = _measure_live(tree, profile, duration, idle_from, lag_s, stack_s, extra_env)
    finally:
        cleanup = cleanup_tree(tree, keep)
    result["safety"]["scratch"] = cleanup
    return result


def _measure_live(tree: Tree, profile: str, duration: float, idle_from: float, lag_s: float,
                  stack_s: float, extra_env: dict) -> dict:
    import psutil

    user_before = fingerprint_user_files()
    ollama_before = ollama_state()
    probe = tree.scratch / "probe.jsonl"
    log_path = tree.scratch / "stdout.log"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NIKKI_", "PYTHONPATH"))}
    env.update(PRIVACY_ENV)
    env.update(MEASURE_ENV)
    if profile == "lightweight":
        env.update(LIGHTWEIGHT_ENV)
    env.update(extra_env)
    env.update({"NIKKI_DATA_DIR": str(tree.root / "data"), "NIKKI_PERF_PROBE": str(probe),
                "NIKKI_PERF_WATCH": ",".join(WATCHED_MODULES), "NIKKI_PERF_LAG_S": str(lag_s),
                "NIKKI_PERF_STACK_S": str(stack_s)})
    lines: list[tuple[float, str]] = []
    samples: list[dict] = []
    gpu: list[dict] = []
    stop = threading.Event()
    exit_code = None
    t0 = time.time()
    env["NIKKI_PERF_T0"] = repr(t0)
    proc = subprocess.Popen([_python(), str(tree.root / "_perf_boot.py")], cwd=tree.root, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def _read():
        with log_path.open("w", encoding="utf-8") as log:
            for raw in iter(proc.stdout.readline, b""):
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                lines.append((round(time.time() - t0, 3), text))
                log.write(f"{lines[-1][0]:8.3f} {text}\n")

    reader = threading.Thread(target=_read, name="perf-stdout", daemon=True)
    reader.start()
    gpu_thread = threading.Thread(target=_gpu_loop, args=(gpu, stop, t0, 5.0), name="perf-gpu", daemon=True)
    gpu_thread.start()
    psutil.cpu_percent(None)
    prev: dict = {}
    try:
        root = psutil.Process(proc.pid)
        runners = _ollama_runners()
        tick = 0
        while time.time() - t0 < duration:
            if proc.poll() is not None:
                exit_code = proc.returncode
                break
            if tick % 10 == 0:
                runners = _ollama_runners()
            samples.append(sample_tree(root, prev, tick % 10 == 0, t0, runners))
            tick += 1
            time.sleep(max(0.0, t0 + tick - time.time()))
    finally:
        stop.set()
        killed = _kill_tree(proc.pid)
        reader.join(10)
        gpu_thread.join(10)
    probe_rows = []
    if probe.is_file():
        for raw in probe.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                probe_rows.append(json.loads(raw))
            except ValueError:
                continue
    ollama_after = ollama_state()
    before_names = {m["name"] for m in ollama_before.get("models", [])}
    after_names = {m["name"] for m in ollama_after.get("models", [])}
    unloaded = ollama_unload(sorted(after_names - before_names))
    analysis = analyze_live(lines, samples, gpu, probe_rows, idle_from, stack_s)
    tail = [text for _t, text in lines[-25:]]
    scratch_env_written = _sha(tree.root / ".env") != tree.env_sha
    safety = diff_fingerprints(user_before, fingerprint_user_files())
    safety.update({"env_copy_secrets_dropped": tree.env_dropped, "markers_copied": tree.markers,
                   "app_wrote_isolated_env": scratch_env_written, "processes_stopped": killed,
                   "ollama_models_unloaded": unloaded,
                   "ollama_models_evicted": sorted(before_names - after_names)})
    if "ready" not in analysis["milestones"]:
        print("live: ready was not reached; last output lines:", file=sys.stderr)
        for text in tail:
            print("   ", text, file=sys.stderr)
    return {"profile": profile, "duration_s": duration, "idle_from_s": idle_from, "exit_code": exit_code,
            "ollama_before": ollama_before, "ollama_after": ollama_after, "gpu_verdict": gpu_verdict(gpu),
            "safety": safety, "timeline": _timeline(samples), **analysis}


def imports_once(tree_root: Path) -> dict:
    out = subprocess.run([_python(), "-c", _IMPORT_PROBE, str(tree_root), json.dumps(list(WATCHED_MODULES))],
                         capture_output=True, text=True, cwd=tree_root, timeout=600,
                         env={**_clean_env(), "HF_HUB_OFFLINE": "1"})
    if out.returncode:
        raise RuntimeError(f"import probe failed (exit {out.returncode})")
    for line in reversed(out.stdout.splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    raise RuntimeError((out.stderr.strip().splitlines() or ["import probe gave no output"])[-1])


def importtime_once(tree_root: Path) -> dict[str, dict]:
    code = (f"import os, sys, tempfile; sys.path.insert(0, {str(tree_root)!r}); "
            f"os.environ['NIKKI_DATA_DIR'] = tempfile.mkdtemp(prefix='nikki-perf-importtime-', dir={str(tree_root)!r}); "
            "import nikki.core.config, PySide6.QtWidgets, nikki.ai.local_brain, nikki.ui.bubble")
    out = subprocess.run([_python(), "-X", "importtime", "-c", code], capture_output=True, text=True, cwd=tree_root,
                         timeout=600, env={**_clean_env(), "HF_HUB_OFFLINE": "1"}, encoding="utf-8", errors="replace")
    if out.returncode:
        raise RuntimeError(f"importtime probe failed (exit {out.returncode})")
    return parse_importtime(out.stderr)


def _clean_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith(("NIKKI_", "PYTHONPATH"))}


def run_imports(source: Path, runs: int, top: int, with_importtime: bool, warmup: int = 1) -> dict:
    tree = prepare_tree(source, link_models=False)
    try:
        for _ in range(warmup):
            imports_once(tree.root)
        rows = [imports_once(tree.root) for _ in range(runs)]
        profile = importtime_once(tree.root) if with_importtime else {}
    finally:
        cleanup = cleanup_tree(tree, keep=False)
    metrics = {}
    for key in ("config_s", "qt_s", "local_brain_s", "bubble_s", "total_s", "rss_mb", "modules"):
        metrics[f"imports.{key}.median"] = _round(median(r[key] for r in rows))
        metrics[f"imports.{key}.min"] = _round(min(r[key] for r in rows))
    for name in WATCHED_MODULES:
        metrics[f"imports.loaded.{name}"] = int(all(name in r["loaded"] for r in rows))
    if profile:
        metrics["importtime.total_self_s"] = _round(sum(r["self_s"] for r in profile.values()))
        for name in IMPORTTIME_KEYS:
            metrics[f"importtime.{name}_s"] = _round(profile.get(name, {}).get("cumulative_s", 0.0))
    heaviest = sorted(profile.items(), key=lambda kv: -kv[1]["cumulative_s"])[:top]
    return {"runs": [{k: _round(v) for k, v in r.items()} for r in rows], "metrics": metrics,
            "importtime_top": [{"module": k, **{f: _round(v) for f, v in row.items()}} for k, row in heaviest],
            "warmup_runs": warmup, "scratch": cleanup}


def run_live(source: Path, args) -> dict:
    extra = {}
    for item in args.env or []:
        key, _, value = item.partition("=")
        if not key.startswith("NIKKI_") or key in ("NIKKI_DATA_DIR",) or key.startswith("NIKKI_PERF_"):
            raise SystemExit(f"live: --env {key} is not allowed")
        extra[key] = value
    runs = []
    for index in range(args.runs):
        if index:
            time.sleep(args.pause)
        runs.append(live_once(source, args.profile, args.duration, args.idle_from, args.lag_interval,
                              args.sample_main_thread, extra, args.keep_scratch))
    keys = sorted({k for r in runs for k in r["metrics"]})
    metrics = {k: _round(median(r["metrics"].get(k) for r in runs)) for k in keys}
    provisional = any(r["gpu_verdict"]["provisional"] for r in runs)
    return {"profile": args.profile, "runs": runs, "metrics": metrics, "provisional": provisional}


def result_envelope(mode: str, label: str | None, source: Path) -> dict:
    return {"schema": SCHEMA, "mode": mode, "label": label, "created": _now_iso(), "git": git_info(source),
            "system": system_info(), "gpu": gpu_query(), "gpu_performance": gpu_performance_report(),
            "ollama": ollama_state()}


def compare(before: dict, after: dict) -> str:
    a, b = before.get("metrics", {}), after.get("metrics", {})
    provisional = before.get("provisional", True) or after.get("provisional", True)
    head = [f"Before: {before.get('label') or before.get('mode')} ({before.get('created')}, "
            f"{before.get('git', {}).get('commit')})",
            f"After: {after.get('label') or after.get('mode')} ({after.get('created')}, "
            f"{after.get('git', {}).get('commit')})", ""]
    rows = ["| Metric | Before | After | Change | Change % |", "|---|---|---|---|---|"]
    for key in sorted(a.keys() & b.keys()):
        x, y = a[key], b[key]
        mark = " â€ " if provisional and key in GPU_DEPENDENT else ""
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            delta = y - x
            pct = f"{delta / x * 100:+.1f}%" if x else "n/a"
            rows.append(f"| {key}{mark} | {x:g} | {y:g} | {delta:+.3g} | {pct} |")
        else:
            rows.append(f"| {key}{mark} | {x} | {y} | | |")
    only = sorted((a.keys() ^ b.keys()))
    tail = [""]
    if provisional:
        tail.append("â€  GPU-dependent and provisional: the GPU was throttled or not verified unthrottled.")
    if only:
        tail.append("Only in one file: " + ", ".join(only))
    return "\n".join(head + rows + tail)


def merge(results: list[dict], label: str | None) -> dict:
    if not results:
        raise SystemExit("merge: no result files")
    modes = {r.get("mode") for r in results}
    if len(modes) != 1:
        raise SystemExit(f"merge: results mix modes {sorted(map(str, modes))}")
    if len({r.get("profile") for r in results}) > 1:
        raise SystemExit("merge: results mix profiles")
    keys = sorted({k for r in results for k in r.get("metrics", {})})
    merged = {k: v for k, v in results[0].items() if k not in ("metrics", "runs", "label")}
    merged.update({
        "label": label or results[0].get("label"), "created": _now_iso(), "merged_from": len(results),
        "metrics": {k: _round(median(r.get("metrics", {}).get(k) for r in results)) for k in keys},
        "spread": {k: [r.get("metrics", {}).get(k) for r in results] for k in keys},
        "runs": [run for r in results for run in r.get("runs", [])],
        "provisional": any(r.get("provisional", True) for r in results),
    })
    return merged


def save(result: dict, out: Path | None, mode: str, label: str | None) -> Path:
    path = out or OUT_DIR / f"{_stamp()}_{mode}{'_' + label if label else ''}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="mode", required=True)
    for name in ("imports", "gpu", "live"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--out", type=Path)
        cmd.add_argument("--label")
        cmd.add_argument("--source", type=Path, default=ROOT)
        if name == "imports":
            cmd.add_argument("--runs", type=int, default=3)
            cmd.add_argument("--warmup", type=int, default=1)
            cmd.add_argument("--top", type=int, default=25)
            cmd.add_argument("--no-importtime", action="store_true")
        if name == "live":
            cmd.add_argument("--profile", choices=("user", "lightweight"), default="user")
            cmd.add_argument("--duration", type=float, default=120.0)
            cmd.add_argument("--idle-from", type=float, default=69.0)
            cmd.add_argument("--runs", type=int, default=1)
            cmd.add_argument("--pause", type=float, default=20.0)
            cmd.add_argument("--lag-interval", type=float, default=0.25)
            cmd.add_argument("--sample-main-thread", type=float, default=0.0)
            cmd.add_argument("--env", action="append", metavar="NIKKI_KEY=VALUE")
            cmd.add_argument("--keep-scratch", action="store_true")
    cmp_cmd = sub.add_parser("compare")
    cmp_cmd.add_argument("before", type=Path)
    cmp_cmd.add_argument("after", type=Path)
    cmp_cmd.add_argument("--out", type=Path)
    merge_cmd = sub.add_parser("merge")
    merge_cmd.add_argument("inputs", type=Path, nargs="+")
    merge_cmd.add_argument("--out", type=Path, required=True)
    merge_cmd.add_argument("--label")
    args = parser.parse_args(argv)

    if args.mode in ("imports", "live") and args.runs < 1:
        parser.error("--runs must be at least 1")
    if args.mode == "imports" and args.warmup < 0:
        parser.error("--warmup must be nonnegative")
    if args.mode == "live":
        if args.duration <= 0 or not 0 <= args.idle_from < args.duration:
            parser.error("require 0 <= --idle-from < --duration")
        if min(args.pause, args.lag_interval, args.sample_main_thread) < 0:
            parser.error("sampling intervals and --pause must be nonnegative")

    if args.mode == "merge":
        merged = merge([json.loads(p.read_text(encoding="utf-8")) for p in args.inputs], args.label)
        path = save(merged, args.out, merged["mode"], merged["label"])
        print(f"merged {len(args.inputs)} files into {path.name}")
        return 0
    if args.mode == "compare":
        text = compare(json.loads(args.before.read_text(encoding="utf-8")),
                       json.loads(args.after.read_text(encoding="utf-8")))
        print(text)
        if args.out:
            args.out.write_text(text + "\n", encoding="utf-8")
        return 0

    source = args.source.resolve()
    if not (source / "nikki" / "core" / "config.py").is_file():
        raise SystemExit(f"{args.mode}: no Nikki source tree at --source")
    result = result_envelope(args.mode, args.label, source)
    if args.mode in ("imports", "live"):
        result["stale_trees_swept"] = sweep_stale_trees()
        for line in result["stale_trees_swept"]:
            print(f"swept stale scratch tree {line}")
    if args.mode == "imports":
        result.update(run_imports(source, args.runs, args.top, not args.no_importtime, args.warmup))
        result["provisional"] = False
    elif args.mode == "gpu":
        verdict = gpu_verdict([result["gpu"]] if result["gpu"].get("available") else [])
        result.update({"metrics": {k: v for k, v in {
            "gpu.vram_used_mib": result["gpu"].get("memory_used"),
            "gpu.vram_total_mib": result["gpu"].get("memory_total"),
            "gpu.clocks_sm_mhz": result["gpu"].get("clocks_sm"),
        }.items() if isinstance(v, (int, float))}, "gpu_verdict": verdict, "provisional": verdict["provisional"]})
    else:
        result.update(run_live(source, args))
    path = save(result, args.out, args.mode, args.label)
    for key, value in sorted(result.get("metrics", {}).items()):
        print(f"{key:48s} {value}")
    print(f"saved {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
