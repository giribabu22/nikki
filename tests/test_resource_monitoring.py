from __future__ import annotations

import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import resource_monitor as rm
from nikki.core.lifecycle import Lifecycle, State
from nikki.ui import ui_hub_runtime as rt

_GB = 2**30
_MB = 2**20


def _qt_app():
    return QApplication.instance() or QApplication([])


def _fake_psutil(
    *,
    sys_cpu_values=(12.5, 42.25),
    proc_cpu_values=(0.0, 100.0),
    cpu_count=4,
    ram_total=16 * _GB,
    ram_available=6 * _GB,
    rss=256 * _MB,
    sys_cpu_error=None,
    proc_cpu_error=None,
    mem_error=None,
    rss_error=None,
):
    sys_iter = iter(sys_cpu_values)
    proc_iter = iter(proc_cpu_values)

    class _FakeProc:
        def __init__(self, pid):
            self.pid = pid

        def cpu_percent(self, interval=None):
            if proc_cpu_error is not None:
                raise proc_cpu_error
            return next(proc_iter)

        def memory_info(self):
            if rss_error is not None:
                raise rss_error
            return SimpleNamespace(rss=rss)

    def cpu_percent(interval=None):
        if sys_cpu_error is not None:
            raise sys_cpu_error
        return next(sys_iter)

    def virtual_memory():
        if mem_error is not None:
            raise mem_error
        return SimpleNamespace(total=ram_total, available=ram_available)

    return SimpleNamespace(
        Process=_FakeProc,
        cpu_count=lambda logical=True: cpu_count,
        cpu_percent=cpu_percent,
        virtual_memory=virtual_memory,
    )


def _sample_dict(**overrides) -> dict:
    base = {
        "timestamp": 1000.0,
        "cpu_timestamp": 1000.0,
        "system_cpu_percent": 20.0,
        "process_cpu_percent": 2.5,
        "cpu_count": 4,
        "cpu_normalization": rm.CPU_NORMALIZATION,
        "cpu_available": True,
        "ram_total_bytes": 16 * _GB,
        "ram_available_bytes": 8 * _GB,
        "ram_used_percent": 50.0,
        "ram_available": True,
        "process_rss_bytes": 256 * _MB,
        "process_memory_percent": 1.56,
        "process_memory_available": True,
        "available": True,
        "backend": "mock",
        "error": None,
    }
    base.update(overrides)
    return base


# 1 & 2. System CPU and normalized process CPU collection
def test_system_and_process_cpu_collection_and_normalization():
    psutil_mod = _fake_psutil(sys_cpu_values=(0.0, 37.5), proc_cpu_values=(0.0, 100.0), cpu_count=4)
    backend = rm._PsutilBackend(psutil_mod=psutil_mod)
    sampler = rm.ResourceSampler(backend=backend)

    # First sample primes CPU baselines.
    first = sampler.sample()
    assert first.cpu_available is False
    assert first.system_cpu_percent is None
    assert first.process_cpu_percent is None
    assert first.cpu_timestamp is None

    # Second sample returns system CPU and process CPU normalized by 4 logical cores (100% / 4 = 25%).
    second = sampler.sample()
    assert second.cpu_available is True
    assert second.system_cpu_percent == 37.5
    assert second.process_cpu_percent == 25.0
    assert second.cpu_count == 4
    assert isinstance(second.cpu_timestamp, float)


def test_normalize_cpu_percent_clamps_and_handles_invalid_inputs():
    assert rm.normalize_cpu_percent(200.0, cpu_count=4) == 50.0
    assert rm.normalize_cpu_percent(800.0, cpu_count=4) == 100.0
    assert rm.normalize_cpu_percent(-5.0, cpu_count=4) == 0.0
    assert rm.normalize_cpu_percent(float("nan"), cpu_count=4) is None
    assert rm.normalize_cpu_percent(float("inf"), cpu_count=4) is None
    assert rm.normalize_cpu_percent(None, cpu_count=4) is None
    assert rm.normalize_cpu_percent(True, cpu_count=4) is None


# 3 & 4. System RAM and process RSS memory collection
def test_system_ram_and_process_rss_collection():
    psutil_mod = _fake_psutil(ram_total=16 * _GB, ram_available=6 * _GB, rss=512 * _MB)
    sampler = rm.ResourceSampler(backend=rm._PsutilBackend(psutil_mod=psutil_mod))

    snap = sampler.sample()
    assert snap.ram_available is True
    assert snap.ram_total_bytes == 16 * _GB
    assert snap.ram_available_bytes == 6 * _GB
    assert snap.process_memory_available is True
    assert snap.process_rss_bytes == 512 * _MB


# 5. Memory percentage calculations
def test_memory_percentage_calculations():
    assert rm.compute_memory_percent(10 * _GB, 16 * _GB) == 62.5
    assert rm.compute_memory_percent(512 * _MB, 16 * _GB) == round((512 / 16384) * 100.0, 2)
    assert rm.compute_memory_percent(20 * _GB, 16 * _GB) == 100.0
    assert rm.compute_memory_percent(0, 16 * _GB) == 0.0
    assert rm.compute_memory_percent(100, 0) is None
    assert rm.compute_memory_percent(-1, 100) is None
    assert rm.compute_memory_percent(None, 100) is None
    assert rm.compute_memory_percent(100, None) is None
    assert rm.compute_memory_percent(True, 100) is None

    psutil_mod = _fake_psutil(ram_total=16 * _GB, ram_available=4 * _GB, rss=1 * _GB)
    snap = rm.ResourceSampler(backend=rm._PsutilBackend(psutil_mod=psutil_mod)).sample()
    assert snap.ram_used_percent == 75.0
    assert snap.process_memory_percent == 6.25


# 6. Unavailable metrics
def test_unavailable_metrics_and_partial_availability():
    no_backend = rm.ResourceSampler(_auto_select=False)
    snap = no_backend.sample()
    assert snap.backend == "unavailable"
    assert snap.cpu_available is False
    assert snap.ram_available is False
    assert snap.process_memory_available is False
    data = snap.to_dict()
    assert data["available"] is False
    assert rt.resources_line(data) == "Resource usage unavailable"
    assert rt.resources_tone(data) == "grey"

    partial_psutil = _fake_psutil(
        sys_cpu_error=RuntimeError("no cpu"),
        proc_cpu_error=RuntimeError("no proc cpu"),
        mem_error=None,
        rss_error=RuntimeError("no rss"),
        ram_total=8 * _GB,
        ram_available=2 * _GB,
    )
    partial = rm.ResourceSampler(backend=rm._PsutilBackend(psutil_mod=partial_psutil)).sample()
    assert partial.cpu_available is False
    assert partial.ram_available is True
    assert partial.ram_used_percent == 75.0
    assert partial.process_memory_available is False
    line = rt.resources_line(partial.to_dict())
    assert "CPU unavailable" in line
    assert "RAM 75.0%" in line
    assert "Nikki memory unavailable" in line


# 7. Monitoring initialization
def test_monitoring_initialization_and_interval_config(monkeypatch):
    monkeypatch.setenv("NIKKI_RESOURCE_MONITOR_INTERVAL_S", "15")
    assert rm.configured_interval_s() == 15.0

    monkeypatch.setenv("NIKKI_RESOURCE_MONITOR_INTERVAL_S", "0.01")
    assert rm.configured_interval_s() == rm.MIN_INTERVAL_S

    monkeypatch.setenv("NIKKI_RESOURCE_MONITOR_INTERVAL_S", "9999")
    assert rm.configured_interval_s() == rm.MAX_INTERVAL_S

    monkeypatch.setenv("NIKKI_RESOURCE_MONITOR_INTERVAL_S", "not-a-number")
    assert rm.configured_interval_s() == rm.DEFAULT_INTERVAL_S

    monitor = rm.ResourceMonitor(sampler=lambda: rm.unavailable_snapshot())
    assert monitor.is_running() is False
    assert monitor.snapshot() is None


# 8. Duplicate thread prevention
def test_duplicate_thread_prevention():
    started = threading.Event()
    calls = 0

    def sampler():
        nonlocal calls
        calls += 1
        started.set()
        return rm.ResourceSnapshot(timestamp=100.0, ram_total_bytes=8 * _GB, ram_available_bytes=4 * _GB, ram_available=True)

    monitor = rm.ResourceMonitor(interval_s=10.0, sampler=sampler)
    try:
        assert monitor.start() is True
        assert started.wait(timeout=2.0)
        first_thread = monitor._thread
        assert monitor.start() is False
        assert monitor._thread is first_thread
        assert monitor.is_running() is True
    finally:
        monitor.stop(timeout=2.0)
    assert monitor.is_running() is False


# 9. Background sampling interval
def test_background_sampling_uses_configured_interval():
    waits: list[float] = []
    calls = 0
    done = threading.Event()

    class _FakeEvent:
        def __init__(self):
            self._set = False

        def clear(self):
            self._set = False

        def set(self):
            self._set = True

        def is_set(self):
            return self._set

        def wait(self, timeout):
            waits.append(timeout)
            if len(waits) >= 2:
                self._set = True
                done.set()
                return True
            return False

    def sampler():
        nonlocal calls
        calls += 1
        return rm.ResourceSnapshot(timestamp=float(calls), ram_total_bytes=8 * _GB, ram_available_bytes=4 * _GB, ram_available=True)

    fake_event = _FakeEvent()
    monitor = rm.ResourceMonitor(interval_s=12.5, sampler=sampler, stop_event=fake_event)
    try:
        assert monitor.start() is True
        assert done.wait(timeout=2.0)
    finally:
        monitor.stop(timeout=2.0)
    assert waits == [12.5, 12.5]
    assert calls == 2


# 10. Clean shutdown
def test_clean_shutdown_is_idempotent_and_releases_shared_refs(monkeypatch):
    monkeypatch.setattr(rm, "_SINGLETON", None)
    monkeypatch.setattr(rm, "_SINGLETON_REFS", 0)

    sample_ready = threading.Event()
    fake = rm.ResourceMonitor(
        interval_s=30.0,
        sampler=lambda: (sample_ready.set(), rm.unavailable_snapshot())[1],
    )
    monkeypatch.setattr(rm, "_SINGLETON", fake)

    rm.acquire_monitor()
    assert sample_ready.wait(timeout=2.0)
    assert fake.is_running() is True
    rm.acquire_monitor()
    rm.release_monitor(timeout=2.0)
    assert fake.is_running() is True  # still held by one consumer

    rm.release_monitor(timeout=2.0)
    assert fake.is_running() is False

    # Calling stop/shutdown again is safe and idempotent.
    fake.stop(timeout=1.0)
    rm.shutdown_monitor(timeout=1.0)
    assert fake.is_running() is False


# 11. Sampling failures
def test_sampling_failures_never_crash_monitor_or_expose_secret_text():
    def boom():
        raise RuntimeError("SECRET_PATH_TOKEN")

    sampler = rm.ResourceSampler(backend=SimpleNamespace(name="broken", sample=boom))
    snap = sampler.sample()
    assert snap.error == "RuntimeError"
    assert snap.cpu_available is False
    assert snap.ram_available is False
    assert "SECRET_PATH_TOKEN" not in repr(snap.to_dict())

    monitor = rm.ResourceMonitor(interval_s=10.0, sampler=boom)
    cached = monitor.sample_now()
    assert cached.error == "RuntimeError"
    assert monitor.snapshot() is cached
    assert "SECRET_PATH_TOKEN" not in repr(cached.to_dict())


# 12. UI Hub metric integration
def test_runtime_section_displays_live_cpu_ram_and_process_memory():
    _qt_app()
    stats = _sample_dict(
        system_cpu_percent=18.4,
        process_cpu_percent=2.1,
        ram_total_bytes=16 * _GB,
        ram_available_bytes=6 * _GB,
        ram_used_percent=62.5,
        process_rss_bytes=256 * _MB,
        process_memory_percent=1.56,
    )
    sec = rt.RuntimeSection(
        summary=lambda: {"chat": "tiny", "ram_gb": 16},
        servers=dict,
        resources=lambda: stats,
        background=False,
    )
    try:
        text = sec.resources_row.sub.text()
        assert "CPU 18.4% (Nikki 2.1%)" in text
        assert "RAM 62.5% (10.0 / 16.0 GB, 6.0 GB free)" in text
        assert "Nikki 256 MB (1.6%)" in text
        assert sec._resources_tone == "blue"

        # High RAM shifts badge tone to orange / red.
        sec.show_info({"chat": "tiny"}, {}, None, _sample_dict(ram_used_percent=88.0, ram_available_bytes=2 * _GB))
        assert sec._resources_tone == "orange"
        sec.show_info({"chat": "tiny"}, {}, None, _sample_dict(ram_used_percent=96.0, ram_available_bytes=1 * _GB))
        assert sec._resources_tone == "red"
    finally:
        sec._timer.stop()
        sec.deleteLater()


def test_runtime_section_handles_resource_provider_failure():
    _qt_app()
    sec = rt.RuntimeSection(
        summary=lambda: {"chat": "tiny"},
        servers=dict,
        resources=lambda: (_ for _ in ()).throw(RuntimeError("SECRET_RES_ERR")),
        background=False,
    )
    try:
        assert sec.resources_row.sub.text() == "Resource usage unavailable"
        assert "SECRET_RES_ERR" not in sec.resources_row.sub.text()
        assert sec._resources_tone == "grey"
    finally:
        sec._timer.stop()
        sec.deleteLater()


# 13. UI updates only when values meaningfully change
def test_ui_updates_only_on_meaningful_change():
    _qt_app()
    initial = _sample_dict(
        system_cpu_percent=20.0,
        process_cpu_percent=2.0,
        ram_used_percent=50.0,
        ram_available_bytes=8 * _GB,
        process_rss_bytes=200 * _MB,
        process_memory_percent=1.22,
    )
    sec = rt.RuntimeSection(
        summary=lambda: {"chat": "tiny"},
        servers=dict,
        resources=lambda: initial,
        background=False,
    )
    try:
        set_calls: list[str] = []
        orig_set_text = sec.resources_row.sub.setText

        def tracked_set_text(val: str) -> None:
            set_calls.append(val)
            orig_set_text(val)

        sec.resources_row.sub.setText = tracked_set_text

        # Minor jitter below all thresholds must NOT update the widget.
        jitter = dict(
            initial,
            system_cpu_percent=20.3,
            process_cpu_percent=2.2,
            ram_used_percent=50.2,
            ram_available_bytes=8 * _GB - 10 * _MB,
            process_rss_bytes=200 * _MB + 200_000,
            process_memory_percent=1.25,
        )
        sec.show_info({"chat": "tiny"}, {}, None, jitter)
        assert set_calls == []

        # Cumulative drift past the baseline threshold MUST update.
        drift = dict(initial, system_cpu_percent=20.7)
        sec.show_info({"chat": "tiny"}, {}, None, drift)
        assert len(set_calls) == 1
        assert "CPU 20.7%" in set_calls[0]

        # RSS jump >= 1 MB MUST update.
        rss_jump = dict(drift, process_rss_bytes=205 * _MB)
        sec.show_info({"chat": "tiny"}, {}, None, rss_jump)
        assert len(set_calls) == 2
        assert "Nikki 205 MB" in set_calls[1]
    finally:
        sec._timer.stop()
        sec.deleteLater()


# 14. Lifecycle health indicator compatibility
def test_lifecycle_health_indicator_remains_compatible():
    _qt_app()
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    lc.set("local_model", State.DEGRADED, error=RuntimeError("SECRET_LC"))

    sec = rt.RuntimeSection(
        summary=lambda: {"chat": "tiny", "ram_gb": 16},
        servers=dict,
        lifecycle=lc.snapshot,
        resources=lambda: _sample_dict(),
        background=False,
    )
    try:
        assert "Degraded: local_model" in sec.health_row.sub.text()
        assert sec._health_tone == "orange"
        assert "CPU 20.0%" in sec.resources_row.sub.text()

        # Legacy 2-arg and 3-arg show_info calls remain compatible.
        sec.show_info({"chat": "tiny"}, {})
        assert "Degraded: local_model" in sec.health_row.sub.text()
        assert "CPU 20.0%" in sec.resources_row.sub.text()

        lc.set("worker", State.FAILED, error=RuntimeError("SECRET_W"))
        sec.refresh()
        assert "Failed: worker" in sec.health_row.sub.text()
        assert sec._health_tone == "red"
    finally:
        sec._timer.stop()
        sec.deleteLater()


# 15. Windows compatibility and fallback behaviour
def test_win32_backend_delta_math_and_fallback_when_win32_fails():
    # Verify Win32 backend delta math directly using deterministic mocked kernel32 readings.
    if sys.platform == "win32":
        backend = rm._Win32Backend()
        sys_samples = iter([
            (1000, 2000, 1000),  # baseline: idle=1000, kernel=2000, user=1000
            (1500, 3000, 2000),  # delta: idle=500, kernel=1000, user=1000 -> total=2000, busy=1500 -> 75%
        ])
        proc_samples = iter([
            (0, 0),
            (5_000_000, 5_000_000),  # 1.0s CPU time total
        ])
        mono_samples = iter([10.0, 11.0])  # 1.0s wall time
        backend._cpu_count = 4

        def fake_sys_times(idle_p, kernel_p, user_p):
            i, k, u = next(sys_samples)
            backend._sys_idle.dwHighDateTime, backend._sys_idle.dwLowDateTime = i >> 32, i & 0xFFFFFFFF
            backend._sys_kernel.dwHighDateTime, backend._sys_kernel.dwLowDateTime = k >> 32, k & 0xFFFFFFFF
            backend._sys_user.dwHighDateTime, backend._sys_user.dwLowDateTime = u >> 32, u & 0xFFFFFFFF
            return 1

        def fake_proc_times(handle, create_p, exit_p, kernel_p, user_p):
            k, u = next(proc_samples)
            backend._proc_kernel.dwHighDateTime, backend._proc_kernel.dwLowDateTime = k >> 32, k & 0xFFFFFFFF
            backend._proc_user.dwHighDateTime, backend._proc_user.dwLowDateTime = u >> 32, u & 0xFFFFFFFF
            return 1

        def fake_mem_status(status_p):
            backend._mem_status.ullTotalPhys = 16 * _GB
            backend._mem_status.ullAvailPhys = 4 * _GB
            return 1

        def fake_proc_mem(handle, pmc_p, cb):
            backend._pmc.WorkingSetSize = 320 * _MB
            return 1

        with (
            patch.object(backend._kernel32, "GetSystemTimes", side_effect=fake_sys_times),
            patch.object(backend._kernel32, "GetProcessTimes", side_effect=fake_proc_times),
            patch.object(backend._kernel32, "GlobalMemoryStatusEx", side_effect=fake_mem_status),
            patch.object(backend, "_proc_mem_fn", side_effect=fake_proc_mem),
            patch.object(time, "monotonic", side_effect=lambda: next(mono_samples)),
        ):
            first = backend.sample()
            assert first.cpu_available is False
            assert first.ram_total_bytes == 16 * _GB
            assert first.ram_used_percent == 75.0
            assert first.process_rss_bytes == 320 * _MB

            second = backend.sample()
            assert second.cpu_available is True
            assert second.system_cpu_percent == 75.0
            # 1.0s CPU / (1.0s wall * 4 cores) = 25.0%
            assert second.process_cpu_percent == 25.0
            assert second.process_memory_percent == pytest.approx(round((320 / 16384) * 100.0, 2))

    # Fallback: when Win32 init fails, falls back to psutil; when psutil also fails, returns None (unavailable).
    fake_ps = _fake_psutil(ram_total=8 * _GB, ram_available=4 * _GB, rss=128 * _MB)
    with (
        patch.object(rm, "_Win32Backend", side_effect=OSError("win32 blocked")),
        patch.object(rm, "_PsutilBackend", return_value=rm._PsutilBackend(psutil_mod=fake_ps)),
    ):
        fallback = rm._create_default_backend()
        assert fallback is not None
        assert fallback.name == "psutil"

    with (
        patch.object(rm, "_Win32Backend", side_effect=OSError("win32 blocked")),
        patch.object(rm, "_PsutilBackend", side_effect=ImportError("no psutil")),
    ):
        assert rm._create_default_backend() is None
