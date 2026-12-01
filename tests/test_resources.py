"""core/resources.py: one performance profile from installed RAM, and the
heavy defaults that follow it."""
from types import SimpleNamespace

import pytest

from nikki.ai import local_brain
from nikki.core import resources


@pytest.fixture(autouse=True)
def _fresh_profile():
    resources.profile.cache_clear()
    yield
    resources.profile.cache_clear()


@pytest.mark.parametrize("ram_gb, expected", [
    (3.9, "low"), (7.8, "low"), (15.8, "balanced"), (31.7, "high"), (0.0, "balanced"),
])
def test_profile_follows_installed_ram(ram_gb, expected):
    assert resources.profile_for(ram_gb) == expected


def test_the_setting_overrides_the_machine(monkeypatch):
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 64.0)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "low")
    assert resources.profile() == "low" and resources.is_low()


def test_an_unknown_setting_falls_back_to_the_machine(monkeypatch):
    monkeypatch.setattr(resources, "total_ram_gb", lambda: 7.8)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "turbo")
    assert resources.profile() == "low"


def test_pick_returns_the_value_for_the_profile(monkeypatch):
    for forced, expected in (("low", 1), ("balanced", 2), ("high", 3)):
        resources.profile.cache_clear()
        monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", forced)
        assert resources.pick(1, 2, 3) == expected
    assert resources.pick(1, 2) == 2  # high defaults to balanced


def _model(_tmp_path, size_bytes: int):
    """A model file of the given size -- only its size is ever read, so no
    real multi-GB file is written."""
    return SimpleNamespace(stat=lambda: SimpleNamespace(st_size=size_bytes))


def test_local_brain_refuses_a_cpu_load_that_would_swap(tmp_path, monkeypatch):
    path = _model(tmp_path, 3 * 2**30)
    monkeypatch.setattr(local_brain, "_device", lambda: "cpu")
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 1.5)
    problem = local_brain._not_enough_memory(path)
    assert problem and "not enough free memory" in problem and "1.5 GB free" in problem


def test_local_brain_loads_when_there_is_room_or_on_the_gpu(tmp_path, monkeypatch):
    path = _model(tmp_path, 3 * 2**30)
    monkeypatch.setattr(local_brain, "_device", lambda: "cpu")
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 12.0)
    assert local_brain._not_enough_memory(path) is None
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 1.5)
    monkeypatch.setattr(local_brain, "_device", lambda: "gpu")  # weights live in VRAM
    assert local_brain._not_enough_memory(path) is None


def test_unknown_free_memory_never_blocks_the_brain(tmp_path, monkeypatch):
    monkeypatch.setattr(local_brain, "_device", lambda: "cpu")
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 0.0)
    assert local_brain._not_enough_memory(_model(tmp_path, 3 * 2**30)) is None
    assert local_brain._not_enough_memory(SimpleNamespace()) is None  # nothing to measure
