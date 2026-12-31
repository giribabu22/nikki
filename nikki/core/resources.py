"""How much machine there is, as one answer everything heavy can ask.

Nikki loads several models (speech recognition, her voice, optionally an
on-device brain) next to a 3D avatar and a camera. On a 32 GB desktop the
defaults are fine; on an 8 GB laptop the same defaults swap the machine to
a crawl. `profile()` is "low", "balanced" or "high", from installed RAM
unless NIKKI_PERFORMANCE_PROFILE says otherwise, and the heavy defaults
(config.py, main.py, the avatar, the local brain) read it.

Only defaults move: an explicit setting (NIKKI_STT_MODEL, NIKKI_CAMERA_FPS,
...) always wins over the profile.
"""
from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

_GB = float(2**30)
LOW_RAM_GB = 8.5
BALANCED_RAM_GB = 16.5
PROFILES = ("low", "balanced", "high")
GPU_FREE_NEEDED_MB = 5500
TWO_MODELS_GPU_FREE_MB = 6500
TWO_MODELS_FREE_RAM_GB = 8.0
TWO_MODELS_CPU_FREE_RAM_GB = 12.0
_ORIG_SUBPROCESS_RUN = subprocess.run

_POLICY_TABLE: dict[str, dict[str, object]] = {
    "low": {
        "max_loaded_models": 1,
        "chat_keep_alive": "2m",
        "tools_keep_alive": "1m",
        "router_keep_alive": "0",
        "router_num_ctx": 6144,
        "gpu_free_needed_mb": GPU_FREE_NEEDED_MB,
        "warm_router_on_startup": True,
        "allow_cpu_router": False,
    },
    "balanced": {
        "max_loaded_models": 1,
        "chat_keep_alive": "5m",
        "tools_keep_alive": "3m",
        "router_keep_alive": "3m",
        "router_num_ctx": 8192,
        "gpu_free_needed_mb": GPU_FREE_NEEDED_MB,
        "warm_router_on_startup": True,
        "allow_cpu_router": True,
    },
    "high": {
        "max_loaded_models": 1,
        "chat_keep_alive": "15m",
        "tools_keep_alive": "5m",
        "router_keep_alive": "5m",
        "router_num_ctx": 8192,
        "gpu_free_needed_mb": GPU_FREE_NEEDED_MB,
        "warm_router_on_startup": True,
        "allow_cpu_router": True,
    },
}


@dataclass(frozen=True)
class ExecutionProfile:
    """Unified hardware and model-residency policy for one machine."""

    name: str
    ram_gb: float
    free_ram_gb: float
    vram_total_mb: int
    vram_free_mb: int
    has_gpu: bool
    low_memory: bool
    max_loaded_models: int
    chat_keep_alive: str
    tools_keep_alive: str
    router_keep_alive: str
    router_num_ctx: int
    gpu_free_needed_mb: int
    warm_router_on_startup: bool
    allow_cpu_router: bool


def total_ram_gb() -> float:
    """Installed RAM in GB; 0.0 if it can't be read."""
    try:
        import psutil

        return psutil.virtual_memory().total / _GB
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.resources:93", _nikki_exc)
        return 0.0


def available_ram_gb() -> float:
    """RAM free for a new allocation right now, in GB; 0.0 if unknown."""
    try:
        import psutil

        return psutil.virtual_memory().available / _GB
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.resources:103", _nikki_exc)
        return 0.0


PRESSURE_FREE_GB = 2.0
TINY_RAM_GB = 6.0


def profile_for(ram_gb: float, free_gb: float | None = None) -> str:
    """The profile a machine with `ram_gb` of RAM gets (and `free_gb` free
    right now, if known). Unknown RAM (0) is "balanced": never assume the
    best machine, never cripple an unknown one."""
    if ram_gb <= 0:
        return "balanced"
    if ram_gb < LOW_RAM_GB:
        level = 0
    elif ram_gb < BALANCED_RAM_GB:
        level = 1
    else:
        level = 2
    if free_gb is not None and 0 < free_gb < PRESSURE_FREE_GB:
        level = max(0, level - 1)
    return PROFILES[level]


def tiny_machine() -> bool:
    """A machine under ~6 GB installed RAM: the smallest speech model and the
    2D avatar by default. Never true when the RAM can't be read."""
    if os.getenv("NIKKI_PERFORMANCE_PROFILE", "").strip().lower() in ("balanced", "high"):
        return False
    ram = total_ram_gb()
    return 0 < ram < TINY_RAM_GB


@functools.lru_cache(maxsize=1)
def profile() -> str:
    """ "low" | "balanced" | "high". NIKKI_PERFORMANCE_PROFILE forces one;
    empty or "auto" picks from installed RAM. Read once per process."""
    forced = os.getenv("NIKKI_PERFORMANCE_PROFILE", "").strip().lower()
    if forced in PROFILES:
        return forced
    return profile_for(total_ram_gb(), available_ram_gb())


def is_low() -> bool:
    return profile() == "low"


def pick(low, balanced, high=None):
    """The value for this machine's profile (`high` defaults to `balanced`)."""
    current = profile()
    if current == "low":
        return low
    if current == "balanced" or high is None:
        return balanced
    return high


def describe() -> str:
    """One line for the startup log and Feature Status."""
    return f"{profile()} profile ({total_ram_gb():.0f} GB RAM, {available_ram_gb():.1f} GB free)"


def _parse_bool_env(name: str) -> bool | None:
    raw = os.getenv(name, "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return None


def detect_gpu_memory_mb() -> tuple[int, int]:
    """Return `(total_mb, free_mb)` from `nvidia-smi`, or `(0, 0)` safely.

    Skips launching `nvidia-smi` under pytest unless `subprocess.run` is mocked.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") and subprocess.run is _ORIG_SUBPROCESS_RUN:
        return (0, 0)
    exe = shutil.which("nvidia-smi")
    if not exe:
        return (0, 0)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        from nikki.core.child_env import child_env

        proc = subprocess.run(
            [exe, "--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2,
            creationflags=flags,
            env=child_env(nikki_settings=False),
        )
        if proc.returncode != 0:
            return (0, 0)
        gpus: list[tuple[int, int]] = []
        for line in proc.stdout.splitlines():
            parts = line.split(",")
            if len(parts) != 2:
                continue
            try:
                total_mb = int(parts[0].strip())
                free_mb = int(parts[1].strip())
            except ValueError:
                continue
            if total_mb < 0 or free_mb < 0:
                continue
            gpus.append((total_mb, free_mb))
        if not gpus:
            return (0, 0)
        return max(gpus, key=lambda pair: (pair[1], pair[0]))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.resources:215", _nikki_exc)
        return (0, 0)


@functools.lru_cache(maxsize=1)
def _cached_gpu_memory_mb() -> tuple[int, int]:
    """Cached GPU VRAM probe; clear with `_cached_gpu_memory_mb.cache_clear()`."""
    return detect_gpu_memory_mb()


def loaded_model_limit(name: str, low_memory: bool, free_gb: float | None, vram_total_mb: int, vram_free_mb: int) -> int:
    base = int(_POLICY_TABLE[name]["max_loaded_models"])
    if low_memory or name == "low" or not free_gb:
        return base
    if vram_total_mb > 0:
        roomy = vram_free_mb >= TWO_MODELS_GPU_FREE_MB and free_gb >= TWO_MODELS_FREE_RAM_GB
    else:
        roomy = free_gb >= TWO_MODELS_CPU_FREE_RAM_GB
    return max(base, 2) if roomy else base


def execution_profile_for(
    ram_gb: float,
    free_gb: float | None = None,
    *,
    vram_total_mb: int = 0,
    vram_free_mb: int = 0,
    forced_profile: str | None = None,
    forced_low_memory: bool | None = None,
) -> ExecutionProfile:
    """Build an `ExecutionProfile` from explicit hardware measurements and overrides."""
    normalized_forced = forced_profile.strip().lower() if forced_profile else None
    name = normalized_forced if normalized_forced in PROFILES else profile_for(ram_gb, free_gb)
    low_memory = forced_low_memory if forced_low_memory is not None else (name == "low")
    total_mb = max(0, int(vram_total_mb))
    free_mb = max(0, int(vram_free_mb))
    policy = {
        **_POLICY_TABLE[name],
        "max_loaded_models": loaded_model_limit(name, bool(low_memory), free_gb, total_mb, free_mb),
    }
    return ExecutionProfile(
        name=name,
        ram_gb=max(0.0, float(ram_gb)),
        free_ram_gb=0.0 if free_gb is None else max(0.0, float(free_gb)),
        vram_total_mb=total_mb,
        vram_free_mb=free_mb,
        has_gpu=total_mb > 0,
        low_memory=bool(low_memory),
        **policy,
    )


def execution_profile() -> ExecutionProfile:
    """Single detection pass combining env overrides, RAM, and cached GPU VRAM."""
    raw_forced = os.getenv("NIKKI_PERFORMANCE_PROFILE", "").strip().lower()
    forced_profile = raw_forced if raw_forced in PROFILES else None
    forced_low_memory = _parse_bool_env("NIKKI_LOW_MEMORY")
    vram_total_mb, vram_free_mb = _cached_gpu_memory_mb()
    return execution_profile_for(
        total_ram_gb(),
        available_ram_gb(),
        vram_total_mb=vram_total_mb,
        vram_free_mb=vram_free_mb,
        forced_profile=forced_profile,
        forced_low_memory=forced_low_memory,
    )
