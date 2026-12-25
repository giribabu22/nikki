"""Tests for the unified ExecutionProfile policy in nikki.core.resources."""
from __future__ import annotations

import dataclasses
import subprocess
from types import SimpleNamespace

import pytest

from nikki.core import resources


@pytest.fixture(autouse=True)
def _reset_caches(monkeypatch):
    resources.profile.cache_clear()
    resources._cached_gpu_memory_mb.cache_clear()
    monkeypatch.delenv("NIKKI_PERFORMANCE_PROFILE", raising=False)
    monkeypatch.delenv("NIKKI_LOW_MEMORY", raising=False)
    yield
    resources.profile.cache_clear()
    resources._cached_gpu_memory_mb.cache_clear()


@pytest.mark.parametrize(
    "ram_gb, expected_name, expected_low_memory, expected_chat_ka, expected_tools_ka, "
    "expected_router_ka, expected_router_ctx, expected_cpu_router",
    [
        (2.0, "low", True, "2m", "1m", "0", 6144, False),
        (8.0, "low", True, "2m", "1m", "0", 6144, False),
        (10.0, "balanced", False, "5m", "3m", "3m", 8192, True),
        (16.0, "balanced", False, "5m", "3m", "3m", 8192, True),
        (32.0, "high", False, "15m", "5m", "5m", 8192, True),
        (0.0, "balanced", False, "5m", "3m", "3m", 8192, True),
    ],
)
def test_ram_tiers_and_policy_table(
    ram_gb,
    expected_name,
    expected_low_memory,
    expected_chat_ka,
    expected_tools_ka,
    expected_router_ka,
    expected_router_ctx,
    expected_cpu_router,
):
    ep = resources.execution_profile_for(ram_gb)
    assert ep.name == expected_name
    assert ep.low_memory is expected_low_memory
    assert ep.max_loaded_models == 1
    assert ep.chat_keep_alive == expected_chat_ka
    assert ep.tools_keep_alive == expected_tools_ka
    assert ep.router_keep_alive == expected_router_ka
    assert ep.router_num_ctx == expected_router_ctx
    assert ep.gpu_free_needed_mb == 5500
    assert ep.warm_router_on_startup is True
    assert ep.allow_cpu_router is expected_cpu_router
    assert ep.has_gpu is False
    assert ep.vram_total_mb == 0
    assert ep.vram_free_mb == 0


def test_unified_threshold_eliminates_10gb_contradiction():
    """10 GB is balanced (above LOW_RAM_GB=8.5), so low_memory must be False."""
    ep = resources.execution_profile_for(10.0, 6.0)
    assert ep.name == "balanced"
    assert ep.low_memory is False
    assert resources.profile_for(10.0, 6.0) == "balanced"


@pytest.mark.parametrize(
    "ram_gb, free_gb, expected_name, expected_low_memory",
    [
        (8.0, 1.0, "low", True),
        (10.0, 1.5, "low", True),
        (16.0, 1.5, "low", True),
        (32.0, 1.5, "balanced", False),
        (10.0, 2.0, "balanced", False),
        (10.0, 0.0, "balanced", False),
    ],
)
def test_pressure_downgrade(ram_gb, free_gb, expected_name, expected_low_memory):
    ep = resources.execution_profile_for(ram_gb, free_gb)
    assert ep.name == expected_name
    assert ep.low_memory is expected_low_memory
    assert ep.free_ram_gb == pytest.approx(free_gb)


def test_cpu_only_vs_gpu():
    cpu_ep = resources.execution_profile_for(16.0, 10.0)
    assert cpu_ep.has_gpu is False
    assert cpu_ep.vram_total_mb == 0
    assert cpu_ep.vram_free_mb == 0

    gpu_ep = resources.execution_profile_for(16.0, 10.0, vram_total_mb=8192, vram_free_mb=6200)
    assert gpu_ep.has_gpu is True
    assert gpu_ep.vram_total_mb == 8192
    assert gpu_ep.vram_free_mb == 6200


def test_forced_profile_and_invalid_fallback():
    ep = resources.execution_profile_for(32.0, 20.0, forced_profile=" LOW ")
    assert ep.name == "low"
    assert ep.low_memory is True
    assert ep.router_keep_alive == "0"
    assert ep.allow_cpu_router is False

    ep_invalid = resources.execution_profile_for(8.0, 4.0, forced_profile="turbo")
    assert ep_invalid.name == "low"
    assert ep_invalid.low_memory is True


def test_forced_low_memory_override():
    ep_force_on = resources.execution_profile_for(32.0, 24.0, forced_low_memory=True)
    assert ep_force_on.name == "high"
    assert ep_force_on.low_memory is True

    ep_force_off = resources.execution_profile_for(4.0, 2.5, forced_low_memory=False)
    assert ep_force_off.name == "low"
    assert ep_force_off.low_memory is False


def test_execution_profile_is_frozen():
    ep = resources.execution_profile_for(16.0, 10.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        ep.name = "high"  # type: ignore[misc]


def test_detect_gpu_memory_skips_subprocess_under_pytest(monkeypatch):
    monkeypatch.setattr(resources.shutil, "which", lambda _name: "/usr/bin/nvidia-smi")
    assert resources.detect_gpu_memory_mb() == (0, 0)


def test_detect_gpu_memory_missing_nvidia_smi(monkeypatch):
    monkeypatch.setattr(resources.shutil, "which", lambda _name: None)
    monkeypatch.setattr(resources.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not run")))
    assert resources.detect_gpu_memory_mb() == (0, 0)


def test_detect_gpu_memory_parses_single_and_multi_gpu(monkeypatch):
    monkeypatch.setattr(resources.shutil, "which", lambda _name: "nvidia-smi")
    captured_kwargs = {}

    def fake_run(cmd, **kwargs):
        captured_kwargs.update(kwargs)
        assert "--query-gpu=memory.total,memory.free" in cmd
        return SimpleNamespace(returncode=0, stdout="4096, 1200\n12288, 9500\n[N/A], [N/A]\n")

    monkeypatch.setattr(resources.subprocess, "run", fake_run)
    assert resources.detect_gpu_memory_mb() == (12288, 9500)
    assert captured_kwargs["timeout"] == 2
    assert captured_kwargs["capture_output"] is True
    assert captured_kwargs["text"] is True


@pytest.mark.parametrize(
    "result_factory",
    [
        lambda: SimpleNamespace(returncode=1, stdout="8192, 6000\n"),
        lambda: SimpleNamespace(returncode=0, stdout="bad, output\n"),
        lambda: (_ for _ in ()).throw(subprocess.TimeoutExpired("nvidia-smi", 2)),
        lambda: (_ for _ in ()).throw(OSError("no exec")),
    ],
)
def test_detect_gpu_memory_handles_errors_safely(monkeypatch, result_factory):
    monkeypatch.setattr(resources.shutil, "which", lambda _name: "nvidia-smi")
    monkeypatch.setattr(resources.subprocess, "run", lambda *a, **kw: result_factory())
    assert resources.detect_gpu_memory_mb() == (0, 0)


def test_execution_profile_reads_env_ram_and_cached_gpu(monkeypatch):
    calls = {"gpu": 0}

    def fake_gpu():
        calls["gpu"] += 1
        return (8192, 6000)

    monkeypatch.setattr(resources, "total_ram_gb", lambda: 10.0)
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 6.5)
    monkeypatch.setattr(resources, "detect_gpu_memory_mb", fake_gpu)

    ep1 = resources.execution_profile()
    assert ep1.name == "balanced"
    assert ep1.low_memory is False
    assert ep1.has_gpu is True
    assert ep1.vram_total_mb == 8192
    assert ep1.vram_free_mb == 6000
    assert calls["gpu"] == 1

    # Env changes take effect without clearing GPU cache.
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "low")
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "0")
    ep2 = resources.execution_profile()
    assert ep2.name == "low"
    assert ep2.low_memory is False
    assert calls["gpu"] == 1

    # Clearing GPU cache triggers a fresh probe.
    resources._cached_gpu_memory_mb.cache_clear()
    ep3 = resources.execution_profile()
    assert ep3.vram_total_mb == 8192
    assert calls["gpu"] == 2
