"""Post-install AI dependency bootstrapper for Nikki (lightweight distribution).

Run automatically on first launch (or when deps are missing) to download:
  - torch + torchaudio (CUDA 12.8 if GPU available, else CPU-only)
  - ctranslate2 (CTranslate2 for faster-whisper)
  - faster-whisper (offline speech recognition)
  - transformers (optional, for local LLM brain)
  - omnivoice weights via huggingface_hub (voice synthesis)

This script is standalone: it only uses stdlib, packaging and pip, so it can run
before any ML packages are present.
"""
from __future__ import annotations

import os
import subprocess
import sys
import json
import tempfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    if _s is not None:
        try:
            _s.reconfigure(errors="replace")
        except Exception:
            pass


def _writable_root() -> Path:
    """Find a writable directory for downloaded packages with multi-tier fallback."""
    override = os.getenv("NIKKI_WRITABLE_ROOT")
    if override:
        return Path(override)
    local_app = os.getenv("LOCALAPPDATA")
    if local_app:
        candidate = Path(local_app) / "Nikki"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            test_file = candidate / ".perm_test"
            test_file.touch(exist_ok=True)
            test_file.unlink(missing_ok=True)
            return candidate
        except (OSError, PermissionError):
            pass
    home_candidate = Path.home() / ".nikki"
    try:
        home_candidate.mkdir(parents=True, exist_ok=True)
        test_file = home_candidate / ".perm_test"
        test_file.touch(exist_ok=True)
        test_file.unlink(missing_ok=True)
        return home_candidate
    except (OSError, PermissionError):
        pass
    temp_candidate = Path(tempfile.gettempdir()) / "Nikki"
    temp_candidate.mkdir(parents=True, exist_ok=True)
    return temp_candidate


AI_PACKAGES_DIR = _writable_root() / "packages"
STATE_FILE = _writable_root() / "bootstrap_done.json"


PACKAGES_CPU = [
    "torch==2.8.0",
    "torchaudio==2.8.0",
    "ctranslate2>=4.4.0",
    "faster-whisper>=1.0.0",
]
PACKAGES_CUDA = [
    "torch==2.8.0+cu128",
    "torchaudio==2.8.0+cu128",
    "ctranslate2>=4.4.0",
    "faster-whisper>=1.0.0",
]
CUDA_TORCH_INDEX = "https://download.pytorch.org/whl/cu128"

PACKAGES_LIGHT = [
    "ctranslate2>=4.4.0",
    "faster-whisper>=1.0.0",
    "onnxruntime>=1.20",
    "phonemizer>=3.3",
    "espeakng-loader>=0.2.4",
]
OPTIONAL_LIGHT = [
    "sounddevice>=0.4.6",
]
LOW_RAM_GB = 8.5


def _total_ram_gb() -> float:
    """Installed RAM without psutil (it may not be bundled yet); 0 if unknown."""
    try:
        import ctypes

        class _MemStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        status = _MemStatus()
        status.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.ullTotalPhys / float(2**30)
    except Exception:
        pass
    return 0.0


def light_install() -> bool:
    """Install the light stack -- Whisper on ctranslate2 and the Kokoro
    voice on onnxruntime, no torch? That's the default on every machine
    since Kokoro became her voice (2026-11-26): torch + OmniVoice are ~7 GB
    of download for a voice that needs 2-3 GB of RAM. Only
    NIKKI_TTS_BACKEND=omnivoice still asks for them."""
    return os.getenv("NIKKI_TTS_BACKEND", "").strip().lower() != "omnivoice"


def _key_imports() -> list[str]:
    if light_install():
        return ["faster_whisper", "sounddevice", "phonemizer", "espeakng_loader"]
    return ["torch", "faster_whisper", "sounddevice"]


WHEELS = {
    "phonemizer": "3.6.0",
    "espeakng-loader": "0.2.4",
}


def _base_name(spec: str) -> str:
    return spec.split(">=")[0].split("==")[0].split("[")[0].strip().lower().replace("_", "-")


def _supported_tags() -> list[str]:
    from packaging.tags import sys_tags

    return [str(tag) for tag in sys_tags()]


def _pick_wheel(files: list[dict], supported: list[str]) -> dict | None:
    from packaging.utils import InvalidWheelFilename, parse_wheel_filename

    rank = {tag: i for i, tag in enumerate(supported)}
    best: tuple[int, dict] | None = None
    for f in files:
        if f.get("packagetype") != "bdist_wheel":
            continue
        try:
            tags = parse_wheel_filename(f["filename"])[3]
        except InvalidWheelFilename:
            continue
        fits = [rank[str(tag)] for tag in tags if str(tag) in rank]
        if fits and (best is None or min(fits) < best[0]):
            best = (min(fits), f)
    return best[1] if best else None


def _use_packages_dir() -> None:
    if AI_PACKAGES_DIR.is_dir() and str(AI_PACKAGES_DIR) not in sys.path:
        sys.path.insert(0, str(AI_PACKAGES_DIR))


def voice_library_ok() -> bool:
    """Is espeak-ng's library for this operating system in place? A
    download made for another one imports fine but cannot speak."""
    _use_packages_dir()
    try:
        import espeakng_loader

        return Path(espeakng_loader.get_library_path()).is_file()
    except Exception:
        return False


def fetch_wheel(name: str, version: str, log=print, opener=None) -> bool:
    import hashlib
    import urllib.request
    import zipfile

    opener = opener or (lambda url: urllib.request.urlopen(url, timeout=60))
    try:
        with opener(f"https://pypi.org/pypi/{name}/{version}/json") as resp:
            meta = json.load(resp)
        wheel = _pick_wheel(meta.get("urls", []), _supported_tags())
        if wheel is None:
            log(f"[FAIL] No download of {name} {version} fits this computer.")
            return False
        log(f"[*] Downloading {name} {version} ({wheel['size'] / 1e6:.1f} MB)...")
        digest = hashlib.sha256()
        AI_PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
        tmp = AI_PACKAGES_DIR / (wheel["filename"] + ".part")
        with opener(wheel["url"]) as resp, open(tmp, "wb") as out:
            while chunk := resp.read(1 << 16):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != wheel["digests"]["sha256"]:
            tmp.unlink(missing_ok=True)
            log(f"[FAIL] {name} did not download correctly (checksum mismatch).")
            return False
        root = AI_PACKAGES_DIR.resolve()
        with zipfile.ZipFile(tmp) as zf:
            for member in zf.namelist():
                if not (root / member).resolve().is_relative_to(root):
                    log(f"[FAIL] {name} contains an unsafe file path.")
                    return False
            zf.extractall(root)
        tmp.unlink(missing_ok=True)
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        log(f"[OK] {name} {version} ready.")
        return True
    except Exception as exc:
        log(f"[FAIL] Could not download {name}: {type(exc).__name__}: {exc}")
        return False


OPTIONAL_PACKAGES = [
    "transformers>=4.40.0",
    "omnivoice>=0.1.0",
    "sounddevice>=0.4.6",
]


SKIPPED_NOTE = "skipped by user"


def mark_skipped() -> None:
    """Record that the user chose to skip post-install AI downloads."""
    _save_state(False, SKIPPED_NOTE)


def skipped() -> bool:
    """Did the user skip the downloads? Startup then stops asking; the
    Hub's install button still fetches them."""
    return _load_state().get("notes") == SKIPPED_NOTE


def _find_real_python() -> str | None:
    """Find a concrete, non-trampoline Python interpreter matching our major.minor."""
    v = f"{sys.version_info.major}.{sys.version_info.minor}"

    if not getattr(sys, "frozen", False):
        if sys.executable and os.path.isfile(sys.executable):
            return os.path.realpath(sys.executable)

    appdata = os.environ.get("APPDATA", "")
    if appdata:
        uv_py = Path(appdata) / "uv" / "python"
        if uv_py.is_dir():
            for d in uv_py.glob(f"*{v}*"):
                exe = d / "python.exe"
                if exe.is_file():
                    return os.path.realpath(str(exe))
                exe_direct = d / "Scripts" / "python.exe"
                if exe_direct.is_file():
                    return os.path.realpath(str(exe_direct))

    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / f"Python{sys.version_info.major}{sys.version_info.minor}" / "python.exe",
        Path(f"C:/Python{sys.version_info.major}{sys.version_info.minor}/python.exe"),
        Path(f"C:/Python{sys.version_info.major}{sys.version_info.minor}-64/python.exe"),
    ]
    for c in candidates:
        if c.is_file():
            return os.path.realpath(str(c))

    import shutil
    for name in [f"python{v}", "python", "python3", "py"]:
        p = shutil.which(name)
        if p and "windowsapps" not in p.lower():
            real = os.path.realpath(p)
            if os.path.isfile(real):
                return real

    return None


def _find_installer() -> tuple[str, list[str]]:
    """Returns (installer_kind, base_install_cmd).

    installer_kind is 'uv' or 'pip'.
    """
    import shutil
    real_py = _find_real_python()

    uv = shutil.which("uv")
    if not uv:
        for p in [
            Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "uv.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "uv" / "uv.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "bin" / "uv.exe",
        ]:
            if p.is_file():
                uv = str(p)
                break
    if uv:
        cmd = [uv, "pip", "install"]
        if real_py:
            cmd += ["--python", real_py]
        else:
            cmd += ["--python", f"{sys.version_info.major}.{sys.version_info.minor}"]
        return ("uv", cmd)

    if real_py:
        return ("pip", [real_py, "-m", "pip", "install"])

    py = sys.executable if not getattr(sys, "frozen", False) else (shutil.which("python") or "python")
    return ("pip", [py, "-m", "pip", "install"])


def _pip(args: list[str], progress_cb=None) -> bool:
    """Run package installation with given args, streaming output to progress_cb(line)."""
    kind, base_cmd = _find_installer()
    target_args = []
    if getattr(sys, "frozen", False):
        AI_PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
        target_args = ["--target", str(AI_PACKAGES_DIR)]

    clean_args = []
    has_install = "install" in base_cmd
    for a in args:
        if a == "install" and has_install:
            continue
        clean_args.append(a)

    cmd = base_cmd + target_args + clean_args

    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        bundle_dir = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        clean_paths = [
            p for p in env.get("PATH", "").split(os.pathsep)
            if p and not p.startswith(bundle_dir)
        ]
        env["PATH"] = os.pathsep.join(clean_paths)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )
        for line in proc.stdout:
            line = line.rstrip()
            if line and progress_cb:
                progress_cb(line)
        proc.wait()
        return proc.returncode == 0
    except Exception as exc:
        if progress_cb:
            progress_cb(f"install error: {exc}")
        return False


def _has_package(name: str) -> bool:
    import importlib.util
    base = name.split(">=")[0].split("==")[0].split("[")[0].strip()
    mod_name = base.replace("-", "_")

    try:
        if importlib.util.find_spec(mod_name) is not None:
            return True
    except Exception:
        pass

    if AI_PACKAGES_DIR.is_dir():
        for item in AI_PACKAGES_DIR.iterdir():
            stem = item.name.lower().replace("-", "_")
            if stem == mod_name.lower() or stem.startswith(f"{mod_name.lower()}-") or stem.startswith(f"{mod_name.lower()}."):
                return True

    if getattr(sys, "frozen", False):
        return False
    real_py = _find_real_python()
    if real_py:
        try:
            result = subprocess.run(
                [real_py, "-m", "pip", "show", base],
                capture_output=True, text=True,
            )
            return result.returncode == 0
        except Exception:
            pass
    return False


def _cuda_available() -> bool:
    """Quick CUDA check without importing torch (which may not be installed yet)."""
    try:
        import ctypes
        ctypes.WinDLL("nvcuda.dll")
        return True
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5,
        )
        return result.returncode == 0
    except Exception:
        return False


def _save_state(done: bool, notes: str = "") -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps({"done": done, "notes": notes, "python": sys.version}, indent=2),
        encoding="utf-8",
    )


def _load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    except Exception:
        return {}


LOG_FILE = _writable_root() / "bootstrap.log"


def _append_log(msg: str) -> None:
    try:
        import time

        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def bootstrap(progress_cb=None) -> bool:
    """Download and install all required AI dependencies.

    Args:
        progress_cb: Optional callable for progress messages (accepts (msg) or (pct, msg)).

    Returns:
        True if all required packages are ready, False otherwise.
    """
    def log(msg: str, pct: int | None = None) -> None:
        _append_log(msg)
        try:
            print(msg, flush=True)
        except Exception:
            try:
                print(msg.encode("ascii", errors="replace").decode("ascii"), flush=True)
            except Exception:
                pass
        if progress_cb:
            try:
                if pct is not None:
                    progress_cb(pct, msg)
                else:
                    progress_cb(msg)
            except TypeError:
                try:
                    progress_cb(msg)
                except TypeError:
                    try:
                        progress_cb(pct or 50, msg)
                    except Exception:
                        pass
                except Exception:
                    pass
            except Exception:
                pass

    light = light_install()
    voice_ok = not light or voice_library_ok()
    state = _load_state()
    if state.get("done") and voice_ok:
        log("[OK] AI dependencies already installed.", 100)
        return True

    use_cuda = False if light else _cuda_available()
    optional_pkgs = OPTIONAL_LIGHT if light else OPTIONAL_PACKAGES
    if light:
        core_pkgs = PACKAGES_LIGHT
        extra_index = None
    elif use_cuda:
        core_pkgs = PACKAGES_CUDA
        extra_index = CUDA_TORCH_INDEX
    else:
        core_pkgs = PACKAGES_CPU
        extra_index = None

    core_missing = [
        p for p in core_pkgs
        if not _has_package(p) or (not voice_ok and _base_name(p) == "espeakng-loader")
    ]
    opt_missing = [p for p in optional_pkgs if not _has_package(p)]

    if not core_missing and not opt_missing:
        log("[OK] All AI components are already installed and verified.", 100)
        _save_state(True, "already present and verified")
        return True

    log("[Nikki] Setting up AI components for the first time...", 5)
    log("   This runs once and may take a few minutes depending on your connection.", 5)
    if light:
        log("[LIGHT] Getting Nikki's natural voice ready (about 10 MB, no GPU needed).", 10)
    elif use_cuda:
        log("[GPU] NVIDIA GPU detected -- downloading CUDA-accelerated packages (faster AI).", 10)
    else:
        log("[CPU] No NVIDIA GPU -- downloading CPU-only packages.", 10)

    if getattr(sys, "frozen", False):
        for spec in [p for p in core_missing if _base_name(p) in WHEELS]:
            name = _base_name(spec)
            if not fetch_wheel(name, WHEELS[name], log=lambda m: log(m, 40)):
                log("[FAIL] Voice download failed. Check your internet connection and try again.", 0)
                _save_state(False, f"{name} download failed")
                return False
        core_missing = [p for p in core_missing if _base_name(p) not in WHEELS and not _has_package(p)]

    if core_missing:
        args = ["install", "--upgrade"] + core_missing
        if extra_index:
            args += ["--extra-index-url", extra_index]
        log(f"[*] Installing core AI packages: {', '.join(core_missing[:2])}...", 20)
        ok = _pip(args, progress_cb=lambda line: log(line, 40))
        if not ok:
            log("[FAIL] Core package installation failed. Check your internet connection and try again.", 0)
            _save_state(False, "core install failed")
            return False
        log("[OK] Core AI packages installed successfully.", 70)
    else:
        log("[OK] Core AI packages already present.", 70)

    for pkg in opt_missing:
        log(f"[*] Installing optional package: {pkg}...", 80)
        _pip(["install", pkg], progress_cb=lambda line: log(line, 85))

    if light and not voice_library_ok():
        log("[FAIL] Her voice library for this computer did not install. Try again.", 0)
        _save_state(False, "voice library missing")
        return False

    _save_state(True)
    log("[OK] All AI components ready! Nikki's voice and speech recognition are now fully enabled.", 100)
    return True


def needs_bootstrap() -> bool:
    """Returns True if bootstrapping hasn't completed successfully yet."""
    import importlib.util

    _use_packages_dir()
    try:
        present = all(importlib.util.find_spec(pkg) is not None for pkg in _key_imports())
    except (ImportError, ValueError):
        present = False
    ready = present and (not light_install() or voice_library_ok())
    if ready and not _load_state().get("done"):
        _save_state(True, "verified present")
    return not ready


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Nikki AI dependency bootstrapper")
    parser.add_argument("--check", action="store_true", help="Just check if setup is needed")
    parser.add_argument("--force", action="store_true", help="Force re-install even if already done")
    args = parser.parse_args()

    if args.force:
        STATE_FILE.unlink(missing_ok=True)

    if args.check:
        print("Needs bootstrap:", needs_bootstrap())
        sys.exit(0 if not needs_bootstrap() else 1)

    success = bootstrap()
    sys.exit(0 if success else 1)
