"""Ollama Manager: Utilities to detect, launch, query, manage and download models for Ollama.

Designed to give non-technical users a seamless, 1-click experience for running
local AI models on Windows without touching the command line or terminal.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import requests

from nikki.core import resources
from nikki.core.child_env import child_env

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_API_URL = "http://127.0.0.1:11434/v1"

RECOMMENDED_MODELS = [
    {
        "id": "smollm2:360m-instruct-q8_0",
        "name": "SmolLM2 (360M)",
        "tag": "smollm2:360m-instruct-q8_0",
        "size": "~390 MB",
        "min_ram_gb": 2.0,
        "desc": "Smallest & fastest local model. Minimal RAM and download size.",
        "badge": "🪶 Lightest",
    },
    {
        "id": "llama3.2:3b",
        "name": "Meta Llama 3.2 (3B)",
        "tag": "llama3.2:3b",
        "size": "~2.0 GB",
        "min_ram_gb": 6.0,
        "desc": "Recommended: Extremely fast, smart, lightweight. Perfect for most modern laptops and PCs.",
        "badge": "⭐ Recommended",
    },
    {
        "id": "qwen2.5:3b",
        "name": "Qwen 2.5 (3B)",
        "tag": "qwen2.5:3b",
        "size": "~1.9 GB",
        "min_ram_gb": 6.0,
        "desc": "Great reasoning, multilingual conversation, coding and thoughtful explanations.",
        "badge": "🧠 Smart & Witty",
    },
    {
        "id": "deepseek-r1:1.5b",
        "name": "DeepSeek R1 (1.5B)",
        "tag": "deepseek-r1:1.5b",
        "size": "~1.1 GB",
        "min_ram_gb": 4.0,
        "desc": "Ultra lightweight reasoning model. Lowest RAM usage and super snappy.",
        "badge": "⚡ Ultra Light",
    },
    {
        "id": "gemma2:2b",
        "name": "Google Gemma 2 (2B)",
        "tag": "gemma2:2b",
        "size": "~1.6 GB",
        "min_ram_gb": 4.0,
        "desc": "Google's snappy lightweight model with natural conversational banter.",
        "badge": "✨ Snappy",
    },
    {
        "id": "mistral:7b",
        "name": "Mistral (7B)",
        "tag": "mistral:7b",
        "size": "~4.1 GB",
        "min_ram_gb": 12.0,
        "desc": "High capacity flagship model for PCs with 16GB+ RAM or dedicated graphics card.",
        "badge": "🚀 Powerhouse",
    },
]


def _mac_app_dirs() -> list[Path]:
    return [Path("/Applications"), Path.home() / "Applications"]


def _linux_install_dir() -> Path:
    """Where Nikki unpacks Ollama on Linux: the user's own data folder, so
    no root password is needed."""
    return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Nikki" / "ollama"


def _posix_candidates() -> list[Path]:
    if sys.platform == "darwin":
        apps = [d / "Ollama.app" / "Contents" / "Resources" / "ollama" for d in _mac_app_dirs()]
        return apps + [Path("/opt/homebrew/bin/ollama"), Path("/usr/local/bin/ollama")]
    if sys.platform.startswith("linux"):
        return [_linux_install_dir() / "bin" / "ollama", Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama")]
    return []


def find_ollama_executable() -> Path | None:
    """Find ollama.exe or 'ollama app.exe' on Windows, or the ollama
    program on macOS (Ollama.app, Homebrew) and Linux."""
    which_ollama = shutil.which("ollama")
    if which_ollama:
        p = Path(which_ollama)
        if p.is_file():
            return p

    for candidate in _posix_candidates():
        if candidate.is_file():
            return candidate

    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        app_candidates = [
            Path(local_app_data) / "Programs" / "Ollama" / "ollama app.exe",
            Path(local_app_data) / "Programs" / "Ollama" / "ollama.exe",
        ]
        for c in app_candidates:
            if c.is_file():
                return c

    program_files = os.getenv("ProgramFiles")
    if program_files:
        candidate = Path(program_files) / "Ollama" / "ollama.exe"
        if candidate.is_file():
            return candidate

    return None


def is_installed() -> bool:
    """True if Ollama is installed on this PC."""
    return find_ollama_executable() is not None


def is_running(base_url: str = DEFAULT_OLLAMA_URL) -> bool:
    """True if the Ollama HTTP server is running and responding."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    clean = base_url.replace("/v1", "").rstrip("/")
    try:
        r = requests.get(f"{clean}/api/version", timeout=1.8)
        if r.status_code == 200:
            return True
    except Exception:
        pass
    try:
        r = requests.get(f"{clean}/api/tags", timeout=1.8)
        if r.status_code == 200:
            return True
    except Exception:
        pass
    return False


def ping(base_url: str = DEFAULT_OLLAMA_URL) -> tuple[bool, float]:
    """Measure ping latency to Ollama in milliseconds.

    Returns (is_alive, latency_ms).
    """
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False, 0.0
    clean = base_url.replace("/v1", "").rstrip("/")
    t0 = time.perf_counter()
    try:
        r = requests.get(f"{clean}/api/version", timeout=2.0)
        latency = (time.perf_counter() - t0) * 1000.0
        if r.status_code == 200:
            return True, round(latency, 1)
    except Exception:
        pass
    return False, 0.0


_started_by_nikki = False


def started_externally(base_url: str = DEFAULT_OLLAMA_URL) -> bool:
    """True when Ollama is running but was started outside Nikki."""
    return is_running(base_url) and not _started_by_nikki


def start_ollama(base_url: str = DEFAULT_OLLAMA_URL) -> tuple[bool, str]:
    """Launch Ollama in the background if installed.

    Returns (success, message).
    """
    global _started_by_nikki
    if is_running(base_url):
        return True, "Ollama is already running and ready."

    exe = find_ollama_executable()
    if not exe:
        return (
            False,
            "Ollama is not installed on this PC. You can download and install it for free from https://ollama.com",
        )

    try:
        app_exe = exe.parent / "ollama app.exe"
        detach: dict = {}
        if sys.platform == "win32":
            detach["creationflags"] = subprocess.CREATE_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        else:
            detach.update(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

        env = server_env()
        if app_exe.is_file():
            subprocess.Popen([str(app_exe)], env=env, **detach)
        else:
            subprocess.Popen([str(exe), "serve"], env=env, **detach)

        for _ in range(12):
            time.sleep(0.5)
            if is_running(base_url):
                _started_by_nikki = True
                return True, "✓ Ollama service started successfully!"

        return False, "Ollama process launched, but the server has not responded yet. Please wait a moment and retry."
    except Exception as exc:
        return False, f"Failed to start Ollama: {exc}"


def restart_ollama(base_url: str = DEFAULT_OLLAMA_URL) -> tuple[bool, str]:
    """Stop any running Ollama process and start it with Nikki's low-memory env."""
    global _started_by_nikki
    _started_by_nikki = False
    if sys.platform == "win32":
        for img in ("ollama app.exe", "ollama.exe"):
            try:
                subprocess.run(
                    ["taskkill", "/F", "/IM", img],
                    capture_output=True,
                    timeout=5,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception:
                pass
        time.sleep(0.5)
    return start_ollama(base_url)


def list_models(base_url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    """Return a list of model tags currently pulled/installed in Ollama."""
    detailed = list_models_detailed(base_url=base_url)
    return [m["name"] for m in detailed if "name" in m]


def list_models_detailed(base_url: str = DEFAULT_OLLAMA_URL) -> list[dict]:
    """Return detailed metadata for all installed models (size, format, family)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return []
    clean = base_url.replace("/v1", "").rstrip("/")
    try:
        r = requests.get(f"{clean}/api/tags", timeout=2.5)
        if r.status_code == 200:
            data = r.json()
            results = []
            for m in data.get("models", []):
                name = m.get("name", "")
                size_bytes = m.get("size", 0)
                size_gb = round(size_bytes / (1024 * 1024 * 1024), 2)
                details = m.get("details", {})
                results.append({
                    "name": name,
                    "size_bytes": size_bytes,
                    "size_str": f"{size_gb} GB" if size_gb > 0 else "Unknown size",
                    "parameter_size": details.get("parameter_size", ""),
                    "quantization": details.get("quantization_level", ""),
                    "family": details.get("family", ""),
                    "capabilities": m.get("capabilities"),
                })
            return results
    except Exception:
        pass
    return []


def delete_model(model_tag: str, base_url: str = DEFAULT_OLLAMA_URL) -> tuple[bool, str]:
    """Delete an installed model to free up PC disk space."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True, "Mock deleted"
    clean = base_url.replace("/v1", "").rstrip("/")
    url = f"{clean}/api/delete"
    try:
        r = requests.delete(url, json={"name": model_tag}, timeout=5.0)
        if r.status_code == 200:
            return True, f"✓ Deleted model '{model_tag}'."
        return False, f"Failed to delete model: HTTP {r.status_code} ({r.text[:80]})"
    except Exception as exc:
        return False, f"Delete failed: {exc}"


def pull_model(
    model_tag: str,
    progress_cb: Callable[[int, str], None] | None = None,
    base_url: str = DEFAULT_OLLAMA_URL,
) -> tuple[bool, str]:
    """Pull / download a model in Ollama via its streaming REST API.

    Calls progress_cb(percent, status_msg) as chunks are downloaded.
    """
    clean = base_url.replace("/v1", "").rstrip("/")
    url = f"{clean}/api/pull"
    payload = {"name": model_tag, "stream": True}

    try:
        with requests.post(url, json=payload, stream=True, timeout=1800) as response:
            if response.status_code != 200:
                return False, f"Server returned error code {response.status_code}: {response.text[:120]}"

            saw_success = False
            for line in response.iter_lines(decode_unicode=True):
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError:
                    continue

                if chunk.get("error"):
                    return False, f"Pull failed: {chunk['error']}"

                status = chunk.get("status", "")
                completed = chunk.get("completed", 0)
                total = chunk.get("total", 0)

                pct = 0
                if total and total > 0:
                    pct = int((completed / total) * 100)
                    pct = max(0, min(100, pct))
                    msg = f"{status}: {completed // (1024 * 1024)} MB / {total // (1024 * 1024)} MB ({pct}%)"
                else:
                    msg = status

                if progress_cb:
                    progress_cb(pct, msg)

                if status == "success":
                    saw_success = True
                    return True, f"✓ Model '{model_tag}' downloaded and ready!"

        if not saw_success:
            return False, f"Download stream ended before '{model_tag}' finished pulling."
        return True, f"✓ Model '{model_tag}' downloaded successfully!"
    except requests.exceptions.Timeout:
        return False, f"Download timed out while downloading '{model_tag}'."
    except Exception as exc:
        return False, f"Download failed: {exc}"


OLLAMA_SETUP_URL = "https://ollama.com/download/OllamaSetup.exe"
OLLAMA_MAC_URL = "https://ollama.com/download/Ollama-darwin.zip"
OLLAMA_LINUX_URL = "https://ollama.com/download/ollama-linux-{arch}.tar.zst"
OLLAMA_SUMS_URL = "https://github.com/ollama/ollama/releases/latest/download/sha256sum.txt"
_SUMS_MAX_BYTES = 1 << 20
_SIGNER_RE = re.compile(r"(?:^|,\s*)O=\"?Ollama,? Inc\.?\"?(?:,|$)", re.IGNORECASE)
_LINUX_ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
_SILENT_INSTALL_ARGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-")
_INSTALL_TIMEOUT_S = 900
_INSTALL_FREE_BYTES = 5 * 1024**3


def _unpack_tar_zst(archive: Path, dest: Path) -> None:
    """Unpack Ollama's Linux release (a zstd tarball) in-process, so the
    zstd tool doesn't have to be installed. The tar filter keeps every
    file inside `dest`."""
    import tarfile

    import zstandard

    dest.mkdir(parents=True, exist_ok=True)
    with open(archive, "rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as stream:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            tar.extractall(dest, filter="tar")


def published_sha256(name: str) -> str:
    with requests.get(OLLAMA_SUMS_URL, stream=True, timeout=(10, 30)) as response:
        response.raise_for_status()
        body = b""
        for chunk in response.iter_content(chunk_size=1 << 16):
            body += chunk
            if len(body) > _SUMS_MAX_BYTES:
                raise ValueError("the checksum list is too large")
    for line in body.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*").removeprefix("./") == name:
            if re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
                return parts[0].lower()
    raise ValueError(f"no checksum is published for {name}")


def windows_signature(path: Path) -> tuple[bool, str]:
    script = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:SIGNED_FILE_TO_CHECK; "
        "[Console]::Out.WriteLine([string]$s.Status); [Console]::Out.WriteLine([string]$s.SignerCertificate.Subject)"
    )
    root = os.getenv("SystemRoot") or r"C:\Windows"
    shell = str(Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    env = {k: v for k, v in child_env(nikki_settings=False).items() if k.upper() != "PSMODULEPATH"}
    env["SIGNED_FILE_TO_CHECK"] = str(path)
    try:
        result = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=120,
            env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"its signature couldn't be checked ({type(exc).__name__})"
    lines = (result.stdout or "").strip().splitlines()
    if not lines or lines[0].strip() != "Valid":
        return False, "its signature isn't valid"
    if len(lines) < 2 or not _SIGNER_RE.search(lines[1].strip()):
        return False, "it isn't signed by Ollama"
    return True, ""


def install_ollama(
    progress_cb: Callable[[int, str], None] | None = None,
    setup_url: str = OLLAMA_SETUP_URL,
) -> tuple[bool, str]:
    """Download Ollama and install it for this user, with no admin prompt:
    Windows runs the installer silently, macOS unpacks Ollama.app into
    ~/Applications, Linux unpacks the release into the user's data folder.
    Returns (installed, message); never raises."""
    if is_installed():
        return True, "Ollama is already installed."
    if sys.platform == "win32":
        url, name = setup_url, "OllamaSetup.exe"
    elif sys.platform == "darwin":
        url, name = OLLAMA_MAC_URL, "Ollama-darwin.zip"
    elif sys.platform.startswith("linux"):
        import platform

        arch = _LINUX_ARCH.get(platform.machine().lower())
        if arch is None:
            return False, f"there is no Ollama build for {platform.machine()}; see https://ollama.com/download"
        url, name = OLLAMA_LINUX_URL.format(arch=arch), f"ollama-linux-{arch}.tar.zst"
    else:
        return False, "automatic install isn't available here; get Ollama from https://ollama.com/download"
    from nikki.core.config import DATA_DIR
    from nikki.core.fetch import DownloadError, download_file

    target = DATA_DIR / "downloads" / name

    def _progress(done: int, total: int) -> None:
        if progress_cb and total:
            pct = int(done * 100 / total)
            progress_cb(pct, f"Downloading Ollama: {done >> 20} MB / {total >> 20} MB ({pct}%)")

    try:
        expected = published_sha256(name)
    except Exception as exc:
        return False, f"I couldn't get Ollama's published checksum, so I didn't install it ({type(exc).__name__}: {exc})"
    try:
        download_file(url, target, sha256=expected, progress=_progress, extra_free_bytes=_INSTALL_FREE_BYTES)
    except DownloadError as exc:
        return False, str(exc)
    try:
        if progress_cb:
            progress_cb(100, "Installing Ollama…")
        if sys.platform == "win32":
            signed, why = windows_signature(target)
            if not signed:
                return False, f"I didn't run the Ollama installer: {why}"
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            result = subprocess.run([str(target), *_SILENT_INSTALL_ARGS], timeout=_INSTALL_TIMEOUT_S, creationflags=flags)
            if result.returncode != 0:
                return False, f"the Ollama installer exited with code {result.returncode}"
        elif sys.platform == "darwin":
            dest = Path.home() / "Applications"
            dest.mkdir(parents=True, exist_ok=True)
            cmd = ["ditto", "-x", "-k", str(target), str(dest)]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=_INSTALL_TIMEOUT_S)
            if result.returncode != 0:
                detail = (result.stderr or "").strip().splitlines()[-1:] or [f"code {result.returncode}"]
                return False, f"unpacking Ollama failed ({detail[0]})"
        else:
            _unpack_tar_zst(target, _linux_install_dir())
    except subprocess.TimeoutExpired:
        return False, "the Ollama installer took too long"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
    if not is_installed():
        return False, "the installer finished but Ollama wasn't found"
    return True, "✓ Ollama installed."


def create_model(
    name: str,
    from_tag: str,
    parameters: dict,
    base_url: str = DEFAULT_OLLAMA_URL,
) -> tuple[bool, str]:
    """Make `name` in Ollama: `from_tag` with `parameters` (e.g. num_ctx)."""
    clean = base_url.replace("/v1", "").rstrip("/")
    try:
        r = requests.post(
            f"{clean}/api/create",
            json={"model": name, "from": from_tag, "parameters": parameters, "stream": False},
            timeout=120,
        )
        if r.status_code == 200:
            return True, f"✓ Created '{name}'."
        return False, f"HTTP {r.status_code} ({r.text[:80]})"
    except Exception as exc:
        return False, f"create failed: {exc}"


def get_hardware_recommendation() -> dict:
    """Analyze PC specs and return a friendly recommended AI brain configuration."""
    total_ram = resources.total_ram_gb()
    avail_ram = resources.available_ram_gb()
    prof = resources.profile()

    if total_ram < 7.0 or prof == "low":
        return {
            "type": "cloud_or_light",
            "recommended_tag": "deepseek-r1:1.5b",
            "cloud_recommended": True,
            "title": "Cloud Gemini or DeepSeek R1 1.5B Recommended",
            "reason": (
                f"Your PC has {total_ram:.1f} GB RAM ({avail_ram:.1f} GB free). "
                "We recommend Google Gemini Cloud (0% PC RAM used) or DeepSeek "
                "R1 1.5B for ultra-smooth performance."
            ),
        }
    elif total_ram < 15.0:
        return {
            "type": "local_3b",
            "recommended_tag": "llama3.2:3b",
            "cloud_recommended": False,
            "title": "Meta Llama 3.2 (3B) Recommended",
            "reason": (
                f"Your PC has {total_ram:.1f} GB RAM. Meta Llama 3.2 3B runs "
                "smoothly and gives Nikki sharp, witty personality and deep "
                "knowledge."
            ),
        }
    else:
        return {
            "type": "local_high",
            "recommended_tag": "llama3.2:3b",
            "cloud_recommended": False,
            "title": "High Performance PC Ready",
            "reason": (
                f"Your PC has {total_ram:.1f} GB RAM ({avail_ram:.1f} GB "
                "available). You can easily run Meta Llama 3.2, Qwen 2.5, or "
                "even Mistral 7B locally!"
            ),
        }


_EMBED_HINTS = ("embed", "bge-", "minilm", "nomic")
_FAST_MODEL_MAX_BYTES = int(5.5 * 1024**3)
_LOW_MEMORY_MODEL_SHARE = 0.3


def total_ram_bytes() -> int:
    try:
        import psutil

        return int(psutil.virtual_memory().total)
    except Exception:
        return 0


def low_memory() -> bool:
    forced = os.getenv("NIKKI_LOW_MEMORY", "").strip().lower()
    if forced in ("1", "true", "yes", "on"):
        return True
    if forced in ("0", "false", "no", "off"):
        return False
    return resources.execution_profile().low_memory


def tools_model_ceiling() -> int:
    if not low_memory():
        return _FAST_MODEL_MAX_BYTES
    total = total_ram_bytes() or 8 * 1024**3
    return min(_FAST_MODEL_MAX_BYTES, int(total * _LOW_MEMORY_MODEL_SHARE))


def server_env(base: dict | None = None) -> dict:
    env = child_env(nikki_settings=False, environ=base)
    env.setdefault("OLLAMA_NUM_PARALLEL", "1")
    max_loaded = 1 if low_memory() else resources.execution_profile().max_loaded_models
    env.setdefault("OLLAMA_MAX_LOADED_MODELS", str(max_loaded))
    return env


def unload_model(
    name: str,
    *,
    base_url: str = DEFAULT_OLLAMA_API_URL,
    timeout: float = 3.0,
) -> bool:
    """Ask Ollama to unload `name` immediately (keep_alive=0). Never raises."""
    model = (name or "").strip()
    if not model:
        return False
    clean = base_url.replace("/v1", "").rstrip("/")
    try:
        r = requests.post(
            f"{clean}/api/generate",
            json={"model": model, "keep_alive": 0},
            timeout=timeout,
        )
        return 200 <= r.status_code < 300
    except Exception:
        return False


_used_lock = threading.Lock()
_used_models: set[str] = set()


def note_used(url: str, model: str) -> None:
    if model and is_ollama_url(url):
        with _used_lock:
            _used_models.add(model.strip())


def unload_used_models(*, budget_s: float = 3.0) -> list[str]:
    with _used_lock:
        used = sorted(_used_models)
    if not used:
        return []
    deadline = time.monotonic() + budget_s
    try:
        r = requests.get(f"{DEFAULT_OLLAMA_URL}/api/ps", timeout=min(1.0, budget_s))
        loaded = [str(m.get("name") or "") for m in r.json().get("models", [])] if r.status_code == 200 else []
    except Exception:
        return []
    done = []
    for name in loaded:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        if any(_same_model(u, name) for u in used) and unload_model(name, timeout=min(1.0, left)):
            done.append(name)
            with _used_lock:
                _used_models.difference_update({u for u in used if _same_model(u, name)})
    return done


def is_ollama_url(url: str) -> bool:
    """True for an Ollama server on this machine (loopback, port 11434)."""
    parts = urlsplit(url.strip())
    return (parts.hostname or "") in ("localhost", "127.0.0.1", "::1") and parts.port == 11434


def _same_model(configured: str, installed: str) -> bool:
    if configured == installed:
        return True
    return ":" not in configured and installed == f"{configured}:latest"


def choose_models(configured: list[str], installed: list[dict]) -> list[str]:
    """The configured models that are installed, in the configured order.
    When none is, the best installed chat model instead: the largest one
    under _FAST_MODEL_MAX_BYTES, else the smallest. [] if nothing can chat."""
    chat = [m for m in installed if m.get("name") and not any(h in m["name"] for h in _EMBED_HINTS)]
    kept = [c for c in configured if any(_same_model(c, m["name"]) for m in chat)]
    if kept or not chat:
        return kept
    fast = [m for m in chat if m.get("size_bytes", 0) <= _FAST_MODEL_MAX_BYTES]
    pick = max(fast, key=lambda m: m.get("size_bytes", 0)) if fast else min(chat, key=lambda m: m.get("size_bytes", 0))
    return [pick["name"]]


_TOOL_FAMILY_PREFIXES = (
    "qwen2.5", "qwen3", "qwen2", "llama3.1", "llama3.2", "llama3.3", "mistral", "mixtral",
    "command-r", "granite3", "hermes3", "firefunction", "phi4-mini",
)


def can_call_tools(model: dict) -> bool:
    """Whether an installed model (list_models_detailed) accepts tool calls:
    Ollama's own capabilities list when it reports one, else the model's
    family name."""
    caps = model.get("capabilities")
    if isinstance(caps, list):
        return "tools" in caps
    name = str(model.get("name", "")).lower()
    return name.startswith(_TOOL_FAMILY_PREFIXES)


def choose_tools_model(installed: list[dict], preferred: str = "") -> str:
    """The Ollama model that does Nikki's tool calls (the planner and the
    browser agent): `preferred` when it's installed, else the largest
    installed tool-capable model under tools_model_ceiling(), else the
    smallest one. "" when none can call tools."""
    named = [m for m in installed if m.get("name") and not any(h in m["name"] for h in _EMBED_HINTS)]
    named = [m for m in named if not m["name"].startswith("nikki-") or _same_model(preferred, m["name"])]
    if preferred:
        for m in named:
            if _same_model(preferred, m["name"]):
                return m["name"]
    able = [m for m in named if can_call_tools(m)]
    if not able:
        return ""
    ceiling = tools_model_ceiling()
    fast = [m for m in able if m.get("size_bytes", 0) <= ceiling]
    pick = max(fast, key=lambda m: m.get("size_bytes", 0)) if fast else min(able, key=lambda m: m.get("size_bytes", 0))
    return pick["name"]


def prepare_brain() -> str:
    """Run once at startup, off the UI thread: make the default SmolLM brain
    ready (installing Ollama and the model when missing), then prepare a
    configured Ollama endpoint as below. Returns a one-line status; never
    raises."""
    from nikki.ai import smol_brain

    smol = smol_brain.ensure()
    rest = _prepare_configured_ollama()
    if smol_brain.ready():
        tools = smol_brain.tools_model()
        if not tools:
            try:
                from nikki.core import app_log

                app_log.get("brain").warning(
                    "no installed Ollama model can call tools, so the planner and web tasks can't act; "
                    "run `ollama pull qwen2.5:3b` or set NIKKI_TOOLS_MODEL"
                )
            except Exception:
                pass
        return f"brain: Ollama ready with {smol_brain.model_id()} first, tools on {tools or 'none'}; {rest}"
    if smol_brain.enabled() and smol != "smollm: setup skipped":
        try:
            from nikki.core import app_log

            app_log.get("brain").warning(smol)
        except Exception:
            pass
    return rest


def _prepare_configured_ollama() -> str:
    """When NIKKI_LLM_BASE_URL points
    at a local Ollama: start the server if it's down, and swap
    NIKKI_LLM_MODEL for installed models when the configured ones aren't
    pulled (llm.py reads the variable on every request). Returns a one-line
    status for the log; never raises."""
    url = os.getenv("NIKKI_LLM_BASE_URL", "").strip()
    if not is_ollama_url(url) or os.getenv("NIKKI_LLM_BACKEND", "cloud").strip().lower() == "local":
        return "brain: not using Ollama"
    base = url.replace("/v1", "").rstrip("/")
    try:
        ok, msg = start_ollama(base)
        if not ok:
            return f"brain: Ollama unavailable ({msg})"
        configured = [m.strip() for m in os.getenv("NIKKI_LLM_MODEL", "").split(",") if m.strip()]
        chosen = choose_models(configured, list_models_detailed(base))
        if not chosen:
            return "brain: Ollama is running but has no chat model -- run `ollama pull qwen2.5:3b`"
        if chosen != configured:
            os.environ["NIKKI_LLM_MODEL"] = ",".join(chosen)
            return f"brain: {','.join(configured) or '(none)'} not installed, using {chosen[0]}"
        return f"brain: Ollama ready with {chosen[0]}"
    except Exception as exc:
        return f"brain: Ollama check failed ({exc})"
