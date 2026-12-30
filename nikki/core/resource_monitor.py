"""Lightweight live CPU and RAM monitoring (P7-R3-04).

Uses Windows standard-library ``ctypes`` APIs (``GlobalMemoryStatusEx``,
``K32GetProcessMemoryInfo`` / ``psapi.GetProcessMemoryInfo``,
``GetSystemTimes``, ``GetProcessTimes``) with an optional lazy ``psutil``
fallback for non-Windows hosts or when Win32 APIs are unavailable. Never
requires third-party packages and never raises out of sampling paths.

Process CPU normalization:
    ``process_cpu_percent`` is normalized to **0.0-100.0% of total system
    CPU capacity** (matching Windows Task Manager and directly comparable
    with ``system_cpu_percent``):

        process_cpu_percent = clamp(
            (process_cpu_delta_s / (wall_delta_s * logical_cpu_count)) * 100.0,
            0.0,
            100.0,
        )

    The first sample primes CPU baselines and reports ``None`` for CPU
    percentages until a subsequent sample establishes a delta.
"""
from __future__ import annotations

import atexit
import ctypes
import math
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

DEFAULT_INTERVAL_S = 10.0
MIN_INTERVAL_S = 1.0
MAX_INTERVAL_S = 300.0
CPU_NORMALIZATION = "total_system_capacity"
_FILETIME_TICKS_PER_SEC = 10_000_000.0


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    """Immutable, JSON-safe snapshot of system and Nikki process resources."""

    timestamp: float
    cpu_timestamp: float | None = None
    system_cpu_percent: float | None = None
    process_cpu_percent: float | None = None
    cpu_count: int | None = None
    cpu_available: bool = False
    ram_total_bytes: int | None = None
    ram_available_bytes: int | None = None
    ram_used_percent: float | None = None
    ram_available: bool = False
    process_rss_bytes: int | None = None
    process_memory_percent: float | None = None
    process_memory_available: bool = False
    backend: str = "unavailable"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "cpu_timestamp": self.cpu_timestamp,
            "system_cpu_percent": self.system_cpu_percent,
            "process_cpu_percent": self.process_cpu_percent,
            "cpu_count": self.cpu_count,
            "cpu_normalization": CPU_NORMALIZATION,
            "cpu_available": self.cpu_available,
            "ram_total_bytes": self.ram_total_bytes,
            "ram_available_bytes": self.ram_available_bytes,
            "ram_used_percent": self.ram_used_percent,
            "ram_available": self.ram_available,
            "process_rss_bytes": self.process_rss_bytes,
            "process_memory_percent": self.process_memory_percent,
            "process_memory_available": self.process_memory_available,
            "available": self.cpu_available or self.ram_available or self.process_memory_available,
            "backend": self.backend,
            "error": self.error,
        }


def _clamp_percent(value: float) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    val = float(value)
    if math.isnan(val) or math.isinf(val):
        return None
    return round(min(100.0, max(0.0, val)), 2)


def normalize_cpu_percent(raw_percent: float | None, cpu_count: int | None = None) -> float | None:
    """Normalize a raw (possibly multi-core >100%) CPU% to 0.0-100.0% total capacity."""
    if raw_percent is None or not isinstance(raw_percent, (int, float)) or isinstance(raw_percent, bool):
        return None
    val = float(raw_percent)
    if math.isnan(val) or math.isinf(val):
        return None
    if cpu_count is not None and cpu_count > 0:
        val = val / float(cpu_count)
    return _clamp_percent(val)


def compute_memory_percent(used_bytes: int | float | None, total_bytes: int | float | None) -> float | None:
    """Compute a clamped 0.0-100.0 memory percentage from byte counts."""
    if used_bytes is None or total_bytes is None:
        return None
    if isinstance(used_bytes, bool) or isinstance(total_bytes, bool):
        return None
    if not isinstance(used_bytes, (int, float)) or not isinstance(total_bytes, (int, float)):
        return None
    if math.isnan(used_bytes) or math.isnan(total_bytes) or math.isinf(used_bytes) or math.isinf(total_bytes):
        return None
    if total_bytes <= 0 or used_bytes < 0:
        return None
    return _clamp_percent((float(used_bytes) / float(total_bytes)) * 100.0)


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    val = int(value)
    return val if val >= 0 else None


def unavailable_snapshot(
    error: str | None = None,
    *,
    timestamp: float | None = None,
    backend: str = "unavailable",
) -> ResourceSnapshot:
    return ResourceSnapshot(
        timestamp=time.time() if timestamp is None else float(timestamp),
        backend=backend,
        error=error,
    )


def configured_interval_s(default: float = DEFAULT_INTERVAL_S) -> float:
    """Read ``NIKKI_RESOURCE_MONITOR_INTERVAL_S`` clamped to safe bounds."""
    raw = os.getenv("NIKKI_RESOURCE_MONITOR_INTERVAL_S", "").strip()
    if not raw:
        return _clamp_interval(default)
    try:
        return _clamp_interval(float(raw))
    except ValueError:
        return _clamp_interval(default)


def _clamp_interval(value: float) -> float:
    try:
        val = float(value)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_S
    if math.isnan(val) or math.isinf(val) or val <= 0:
        return DEFAULT_INTERVAL_S
    return min(MAX_INTERVAL_S, max(MIN_INTERVAL_S, val))


def _filetime_to_int(ft: Any) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


class _Win32Backend:
    """Zero-dependency Windows resource collector backed by ``ctypes``."""

    name = "win32"

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("Win32 backend is only available on Windows")
        from ctypes import wintypes

        class _FILETIME(ctypes.Structure):
            _fields_ = [
                ("dwLowDateTime", wintypes.DWORD),
                ("dwHighDateTime", wintypes.DWORD),
            ]

        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", wintypes.DWORD),
                ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
        kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
        kernel32.GetSystemTimes.argtypes = [
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
        ]
        kernel32.GetSystemTimes.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL

        proc_mem_fn = getattr(kernel32, "K32GetProcessMemoryInfo", None)
        if proc_mem_fn is None:
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            proc_mem_fn = psapi.GetProcessMemoryInfo
        proc_mem_fn.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        proc_mem_fn.restype = wintypes.BOOL

        self._kernel32 = kernel32
        self._proc_mem_fn = proc_mem_fn
        self._proc_handle = kernel32.GetCurrentProcess()
        self._filetime_cls = _FILETIME
        self._mem_status_cls = _MEMORYSTATUSEX
        self._pmc_cls = _PROCESS_MEMORY_COUNTERS
        # Reusable structs avoid repeated per-sample allocations.
        self._mem_status = _MEMORYSTATUSEX()
        self._mem_status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        self._pmc = _PROCESS_MEMORY_COUNTERS()
        self._pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        self._sys_idle = _FILETIME()
        self._sys_kernel = _FILETIME()
        self._sys_user = _FILETIME()
        self._proc_create = _FILETIME()
        self._proc_exit = _FILETIME()
        self._proc_kernel = _FILETIME()
        self._proc_user = _FILETIME()

        self._prev_sys_times: tuple[int, int, int] | None = None
        self._prev_proc_time: int | None = None
        self._prev_proc_mono: float | None = None
        self._cpu_count = os.cpu_count() or 1

    def _read_system_ram(self) -> tuple[int | None, int | None]:
        self._mem_status.dwLength = ctypes.sizeof(self._mem_status_cls)
        if not self._kernel32.GlobalMemoryStatusEx(ctypes.byref(self._mem_status)):
            return None, None
        total = _positive_int(self._mem_status.ullTotalPhys)
        avail = _positive_int(self._mem_status.ullAvailPhys)
        if total is None or total <= 0 or avail is None:
            return None, None
        return total, min(avail, total)

    def _read_process_rss(self) -> int | None:
        self._pmc.cb = ctypes.sizeof(self._pmc_cls)
        if not self._proc_mem_fn(self._proc_handle, ctypes.byref(self._pmc), self._pmc.cb):
            return None
        return _positive_int(self._pmc.WorkingSetSize)

    def _read_system_cpu(self) -> float | None:
        if not self._kernel32.GetSystemTimes(
            ctypes.byref(self._sys_idle),
            ctypes.byref(self._sys_kernel),
            ctypes.byref(self._sys_user),
        ):
            return None
        curr = (
            _filetime_to_int(self._sys_idle),
            _filetime_to_int(self._sys_kernel),
            _filetime_to_int(self._sys_user),
        )
        prev = self._prev_sys_times
        self._prev_sys_times = curr
        if prev is None:
            return None
        idle_delta = curr[0] - prev[0]
        kernel_delta = curr[1] - prev[1]
        user_delta = curr[2] - prev[2]
        # On Windows, kernel time includes idle time.
        total_delta = kernel_delta + user_delta
        if total_delta <= 0:
            return None
        busy_delta = max(0, total_delta - max(0, idle_delta))
        return _clamp_percent((busy_delta / total_delta) * 100.0)

    def _read_process_cpu(self, mono_now: float) -> float | None:
        if not self._kernel32.GetProcessTimes(
            self._proc_handle,
            ctypes.byref(self._proc_create),
            ctypes.byref(self._proc_exit),
            ctypes.byref(self._proc_kernel),
            ctypes.byref(self._proc_user),
        ):
            return None
        curr_time = _filetime_to_int(self._proc_kernel) + _filetime_to_int(self._proc_user)
        prev_time = self._prev_proc_time
        prev_mono = self._prev_proc_mono
        self._prev_proc_time = curr_time
        self._prev_proc_mono = mono_now
        if prev_time is None or prev_mono is None:
            return None
        wall_delta = mono_now - prev_mono
        proc_delta_s = (curr_time - prev_time) / _FILETIME_TICKS_PER_SEC
        if wall_delta <= 0 or proc_delta_s < 0:
            return None
        raw_pct = (proc_delta_s / wall_delta) * 100.0
        return normalize_cpu_percent(raw_pct, self._cpu_count)

    def sample(self) -> ResourceSnapshot:
        now = time.time()
        mono = time.monotonic()
        sys_cpu: float | None = None
        proc_cpu: float | None = None
        ram_total: int | None = None
        ram_avail: int | None = None
        proc_rss: int | None = None
        first_err: str | None = None

        try:
            sys_cpu = self._read_system_cpu()
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        try:
            proc_cpu = self._read_process_cpu(mono)
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        try:
            ram_total, ram_avail = self._read_system_ram()
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        try:
            proc_rss = self._read_process_rss()
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        ram_ok = ram_total is not None and ram_avail is not None
        ram_used_pct = compute_memory_percent(ram_total - ram_avail, ram_total) if ram_ok else None
        proc_mem_pct = compute_memory_percent(proc_rss, ram_total) if (proc_rss is not None and ram_total) else None
        cpu_ok = sys_cpu is not None or proc_cpu is not None

        return ResourceSnapshot(
            timestamp=now,
            cpu_timestamp=now if cpu_ok else None,
            system_cpu_percent=sys_cpu,
            process_cpu_percent=proc_cpu,
            cpu_count=self._cpu_count,
            cpu_available=cpu_ok,
            ram_total_bytes=ram_total,
            ram_available_bytes=ram_avail,
            ram_used_percent=ram_used_pct,
            ram_available=ram_ok,
            process_rss_bytes=proc_rss,
            process_memory_percent=proc_mem_pct,
            process_memory_available=proc_rss is not None,
            backend=self.name,
            error=first_err,
        )


class _PsutilBackend:
    """Optional fallback collector using ``psutil`` when installed."""

    name = "psutil"

    def __init__(self, psutil_mod: Any | None = None) -> None:
        if psutil_mod is None:
            import psutil as psutil_mod
        self._psutil = psutil_mod
        self._process = psutil_mod.Process(os.getpid())
        self._cpu_count = int(psutil_mod.cpu_count(logical=True) or os.cpu_count() or 1)
        self._primed = False

    def sample(self) -> ResourceSnapshot:
        now = time.time()
        sys_cpu: float | None = None
        proc_cpu: float | None = None
        ram_total: int | None = None
        ram_avail: int | None = None
        proc_rss: int | None = None
        first_err: str | None = None

        try:
            raw_sys_cpu = self._psutil.cpu_percent(interval=None)
            if self._primed:
                sys_cpu = _clamp_percent(raw_sys_cpu)
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        try:
            raw_proc_cpu = self._process.cpu_percent(interval=None)
            if self._primed:
                proc_cpu = normalize_cpu_percent(raw_proc_cpu, self._cpu_count)
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        self._primed = True

        try:
            vm = self._psutil.virtual_memory()
            total = _positive_int(vm.total)
            avail = _positive_int(vm.available)
            if total is not None and total > 0 and avail is not None:
                ram_total = total
                ram_avail = min(avail, total)
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        try:
            proc_rss = _positive_int(self._process.memory_info().rss)
        except Exception as exc:
            first_err = first_err or type(exc).__name__

        ram_ok = ram_total is not None and ram_avail is not None
        ram_used_pct = compute_memory_percent(ram_total - ram_avail, ram_total) if ram_ok else None
        proc_mem_pct = compute_memory_percent(proc_rss, ram_total) if (proc_rss is not None and ram_total) else None
        cpu_ok = sys_cpu is not None or proc_cpu is not None

        return ResourceSnapshot(
            timestamp=now,
            cpu_timestamp=now if cpu_ok else None,
            system_cpu_percent=sys_cpu,
            process_cpu_percent=proc_cpu,
            cpu_count=self._cpu_count,
            cpu_available=cpu_ok,
            ram_total_bytes=ram_total,
            ram_available_bytes=ram_avail,
            ram_used_percent=ram_used_pct,
            ram_available=ram_ok,
            process_rss_bytes=proc_rss,
            process_memory_percent=proc_mem_pct,
            process_memory_available=proc_rss is not None,
            backend=self.name,
            error=first_err,
        )


def _create_default_backend() -> Any | None:
    if sys.platform == "win32":
        try:
            return _Win32Backend()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.resource_monitor:464", _nikki_exc)
    try:
        return _PsutilBackend()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.resource_monitor:468", _nikki_exc)
        return None


class ResourceSampler:
    """Thread-safe sampler with Windows stdlib-first backend selection."""

    def __init__(self, backend: Any | None = None, *, _auto_select: bool = True) -> None:
        self._lock = threading.Lock()
        self._backend = backend if backend is not None else (_create_default_backend() if _auto_select else None)

    @property
    def backend_name(self) -> str:
        if self._backend is None:
            return "unavailable"
        return str(getattr(self._backend, "name", type(self._backend).__name__))

    def sample(self) -> ResourceSnapshot:
        with self._lock:
            backend = self._backend
            if backend is None:
                return unavailable_snapshot()
            try:
                result = backend.sample()
                if isinstance(result, ResourceSnapshot):
                    return result
                return unavailable_snapshot(error="InvalidSampleResult", backend=self.backend_name)
            except Exception as exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.resource_monitor:495", exc)
                return unavailable_snapshot(error=type(exc).__name__, backend=self.backend_name)


class ResourceMonitor:
    """Lightweight background resource sampler with duplicate-thread prevention."""

    def __init__(
        self,
        *,
        interval_s: float | None = None,
        sampler: Callable[[], ResourceSnapshot] | None = None,
        stop_event: threading.Event | None = None,
    ) -> None:
        self._interval_s = configured_interval_s() if interval_s is None else _clamp_interval(interval_s)
        self._sampler_impl = ResourceSampler() if sampler is None else None
        self._sampler_fn = self._sampler_impl.sample if sampler is None else sampler
        self._stop_event = threading.Event() if stop_event is None else stop_event
        self._state_lock = threading.Lock()
        self._sample_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._latest: ResourceSnapshot | None = None

    @property
    def interval_s(self) -> float:
        return self._interval_s

    def is_running(self) -> bool:
        with self._state_lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        """Start the daemon sampling thread if not already running."""
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            thread = threading.Thread(
                target=self._loop,
                name="nikki-resource-monitor",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return True

    def stop(self, timeout: float = 2.0) -> None:
        """Signal the sampling thread to stop and wait cleanly for exit."""
        with self._state_lock:
            thread = self._thread
            self._stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, float(timeout)))
        with self._state_lock:
            if self._thread is thread and (thread is None or not thread.is_alive()):
                self._thread = None

    def snapshot(self) -> ResourceSnapshot | None:
        """Return the most recently cached snapshot without blocking or sampling."""
        with self._state_lock:
            return self._latest

    def sample_now(self) -> ResourceSnapshot:
        """Take one safe sample, cache it, and return it."""
        with self._sample_lock:
            try:
                snap = self._sampler_fn()
                if not isinstance(snap, ResourceSnapshot):
                    snap = unavailable_snapshot(error="InvalidSampleResult")
            except Exception as exc:
                snap = unavailable_snapshot(error=type(exc).__name__)
        with self._state_lock:
            self._latest = snap
        return snap

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self.sample_now()
            if self._stop_event.wait(self._interval_s):
                break


_SINGLETON_LOCK = threading.Lock()
_SINGLETON: ResourceMonitor | None = None
_SINGLETON_REFS = 0


def get_monitor() -> ResourceMonitor:
    """Return the process-wide shared ``ResourceMonitor`` (does not auto-start)."""
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = ResourceMonitor()
        return _SINGLETON


def acquire_monitor() -> ResourceMonitor:
    """Start (if needed) and reference-count the shared monitor."""
    global _SINGLETON_REFS
    monitor = get_monitor()
    with _SINGLETON_LOCK:
        _SINGLETON_REFS += 1
        monitor.start()
    return monitor


def release_monitor(timeout: float = 2.0) -> None:
    """Release a consumer reference; stops the shared monitor when unused."""
    global _SINGLETON_REFS
    with _SINGLETON_LOCK:
        if _SINGLETON_REFS > 0:
            _SINGLETON_REFS -= 1
        should_stop = _SINGLETON_REFS == 0 and _SINGLETON is not None
        monitor = _SINGLETON if should_stop else None
    if monitor is not None:
        monitor.stop(timeout=timeout)


def shutdown_monitor(timeout: float = 2.0) -> None:
    """Stop the shared monitor immediately (registered via ``atexit``)."""
    global _SINGLETON_REFS
    with _SINGLETON_LOCK:
        _SINGLETON_REFS = 0
        monitor = _SINGLETON
    if monitor is not None:
        monitor.stop(timeout=timeout)


def get_snapshot() -> dict[str, Any]:
    """Return a JSON-safe resource dict using cache if warm, else one sample."""
    monitor = get_monitor()
    snap = monitor.snapshot()
    if snap is None:
        snap = monitor.sample_now()
    return snap.to_dict()


atexit.register(shutdown_monitor)
